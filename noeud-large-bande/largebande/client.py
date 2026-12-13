from __future__ import annotations

import asyncio
import json
import logging
import ssl
import threading
from pathlib import Path
from typing import Any

import websockets

from largebande import protocole
from largebande.acces import masquer
from largebande.config import Config, TypeSource
from largebande.entrees import ouvrir_entree
from largebande.horloge import Horloge, maintenant_local_ms
from largebande.moteur import Moteur
from largebande.position import INTERVALLE_ANNONCE_S, PositionFixe
from largebande.point_capture import MagasinPoint, PointDuPoste, PointIllisible, chemin_par_defaut
from largebande.protocole import MessageInvalide, TypeMessage
from largebande.recepteurs.fabrique import creer_recepteur
from largebande.relais import RelaisExterne
from largebande.releve import CollecteurReleve

TAILLE_FILE_ENVOI = 64
TYPES_SACRIFIABLES = {TypeMessage.SPECTRUM.value, TypeMessage.IQ.value, TypeMessage.AMPLITUDE.value,
                      TypeMessage.CAPTURE.value}
PINGS_INITIAUX = 5
INTERVALLE_PING_INITIAL_S = 0.2
INTERVALLE_PING_S = 3.0
ATTENTE_MIN_RECONNEXION_S = 1.0
ATTENTE_MAX_RECONNEXION_S = 10.0
DELAI_CONNEXION_S = 10.0
INTERVALLE_BILAN_S = 5.0
INTERVALLE_SURVEILLANCE_ARRET_S = 0.3
BILANS_ENTRE_RAPPELS_POINT = 6
TYPES_SERVEUR_TRAITES = {TypeMessage.PONG, TypeMessage.TASK, TypeMessage.ERROR, TypeMessage.CAPTURE_POINT}
PREFIXE_REFUS_JETON = "jeton"

CAPACITES_PAR_SOURCE = {
    TypeSource.SYNTHETIQUE: ("synthetique", 1_000_000, 6_000_000_000, 20_000_000, "cs8", None),
    TypeSource.HACKRF: ("hackrf", 1_000_000, 6_000_000_000, 20_000_000, "cs8", None),
    TypeSource.RSA: ("rsa306b", 9_000, 6_200_000_000, 40_000_000, "cs16", 0.0),
    TypeSource.REJEU: ("rejeu", 1_000_000, 6_000_000_000, 20_000_000, "cs8", None),
    TypeSource.EXTERNE: ("externe", 1_000_000, 6_000_000_000, 20_000_000, None, None),
}

journal = logging.getLogger("largebande.client")


class FileEnvoi:
    def __init__(self, boucle: asyncio.AbstractEventLoop) -> None:
        self._boucle = boucle
        self._file: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.est_connecte = False
        self.perdus = 0

    def deposer_depuis_thread(self, message: dict[str, Any]) -> None:
        self._boucle.call_soon_threadsafe(self.deposer, message)

    def deposer(self, message: dict[str, Any]) -> None:
        if not self.est_connecte:
            self.perdus += 1
            return
        if self._file.qsize() >= TAILLE_FILE_ENVOI and message["type"] in TYPES_SACRIFIABLES:
            self.perdus += 1
            return
        self._file.put_nowait(message)

    async def prendre(self) -> dict[str, Any]:
        return await self._file.get()

    def est_vide(self) -> bool:
        return self._file.empty()

    def vider(self) -> None:
        while not self._file.empty():
            self._file.get_nowait()


def contexte_tls(config: Config) -> ssl.SSLContext | None:
    if not config.serveur.startswith("wss://"):
        return None
    contexte = ssl.create_default_context()
    if config.tls_non_verifie:
        contexte.check_hostname = False
        contexte.verify_mode = ssl.CERT_NONE
    return contexte


def capacites(config: Config, antenne_du_point: dict[str, Any] | None = None) -> dict[str, Any]:
    nom, freq_min, freq_max, bande, format_iq, cal = CAPACITES_PAR_SOURCE[config.source]
    return {
        "sdr": nom,
        "fMinHz": freq_min,
        "fMaxHz": freq_max,
        "maxRateHz": bande,
        "iq": format_iq is not None,
        "iqFormat": format_iq,
        "calDbm": config.cal_dbm if config.cal_dbm is not None else cal,
        "antenna": antenne_du_point or config.antenne.en_protocole(),
        "radios": ["sdr"],
        "remoteId": False,
        "bandsHz": [[int(bas), int(haut)] for bas, haut in config.plages_hz],
        "rbwHz": int(config.largeur_bin_hz),
        "gainDb": {"lna": config.hackrf_lna_db, "vga": config.hackrf_vga_db, "amp": config.hackrf_ampli}
        if config.source is TypeSource.HACKRF else None,
        "refLevelDbm": config.niveau_reference_rsa_dbm if config.source is TypeSource.RSA else None,
        "bearingMode": config.en_releve,
        "external": config.est_externe,
    }


def creer_point_du_poste(config: Config, chemin_config: str | None) -> PointDuPoste:
    chemin = (Path(config.fichier_point_capture) if config.fichier_point_capture
              else chemin_par_defaut(chemin_config, config.identifiant))
    return PointDuPoste(MagasinPoint(chemin, config.identifiant), config.nom)


def creer_moteur(config: Config, emettre, horloge: Horloge, collecteur: CollecteurReleve | None):
    if config.est_externe:
        return RelaisExterne(config, lambda: ouvrir_entree(config.entree_externe, config.entree_depuis_debut,
                                                           config.iq_budget_octets_s, config.flux_spectre_hz),
                             emettre, horloge)
    return Moteur(config, lambda: creer_recepteur(config), emettre, horloge, collecteur)


class Client:
    def __init__(self, config: Config, chemin_config: str | None = None) -> None:
        self.config = config
        self.horloge = Horloge()
        self.arret = threading.Event()
        self.file: FileEnvoi | None = None
        self.moteur: Moteur | RelaisExterne | None = None
        self.collecteur = (CollecteurReleve() if config.releve_observateur and config.apparie
                           and not config.est_externe else None)
        self.poste = creer_point_du_poste(config, chemin_config)
        self.releves_envoyes = 0
        self.bilans = 0
        self.refus: str | None = None

    @property
    def attend_point(self) -> bool:
        return not self.poste.est_connu and not self.config.apparie and self.config.position_fixe is None

    def annoncer_position(self) -> None:
        if self.poste.point is not None:
            journal.info("point de capture connu : %s", self.poste.point.decrire())
        elif self.config.position_fixe is not None:
            journal.info("position fixe du poste : %s", self.config.position_fixe.decrire())
        elif self.config.apparie:
            journal.info("position et cap fournis par le téléphone apparié %s", self.config.apparie)
        else:
            journal.warning("%s", self.poste.consigne_attente())

    async def executer(self) -> None:
        self.file = FileEnvoi(asyncio.get_running_loop())
        self.moteur = creer_moteur(self.config, self.file.deposer_depuis_thread, self.horloge, self.collecteur)
        self.annoncer_position()
        fil = threading.Thread(target=self.moteur.tourner, args=(self.arret,), name="moteur", daemon=True)
        fil.start()
        annexes = [asyncio.create_task(self._bilan_periodique())]
        if self.collecteur is not None:
            annexes.append(asyncio.create_task(self._observer()))
        try:
            await self._boucle_connexion()
        finally:
            for tache in annexes:
                tache.cancel()
            self.arret.set()
            await asyncio.to_thread(fil.join, 5)

    async def _boucle_connexion(self) -> None:
        attente = ATTENTE_MIN_RECONNEXION_S
        while not self.arret.is_set():
            try:
                async with websockets.connect(self.config.serveur, ssl=contexte_tls(self.config),
                                              open_timeout=DELAI_CONNEXION_S, max_size=None,
                                              ping_interval=20, ping_timeout=20) as prise:
                    attente = ATTENTE_MIN_RECONNEXION_S
                    await self._dialoguer(prise)
            except (OSError, asyncio.TimeoutError, websockets.WebSocketException) as erreur:
                journal.warning("serveur injoignable ou perdu (%s), nouvel essai dans %.0f s", erreur, attente)
            if self.file:
                self.file.est_connecte = False
                self.file.vider()
            if self.arret.is_set():
                break
            if self.refus:
                attente = ATTENTE_MAX_RECONNEXION_S
            await asyncio.sleep(attente)
            attente = min(attente * 2, ATTENTE_MAX_RECONNEXION_S)

    async def _dialoguer(self, prise) -> None:
        journal.info("connecté à %s (jeton %s)", self.config.serveur, masquer(self.config.jeton))
        await prise.send(protocole.encoder(protocole.hello(
            self.config.identifiant, self.config.nom, self.config.apparie,
            capacites(self.config, self.poste.antenne), self.config.jeton)))
        self.file.est_connecte = True
        taches = [
            asyncio.create_task(self._envoyer(prise)),
            asyncio.create_task(self._recevoir(prise)),
            asyncio.create_task(self._pinguer(prise)),
            asyncio.create_task(self._surveiller_arret()),
        ]
        if self.config.position_fixe is not None:
            taches.append(asyncio.create_task(self._annoncer_pose(prise, self.config.position_fixe)))
        termine, en_cours = await asyncio.wait(taches, return_when=asyncio.FIRST_COMPLETED)
        for tache in en_cours:
            tache.cancel()
        for tache in termine:
            tache.result()

    async def _envoyer(self, prise) -> None:
        while True:
            message = await self.file.prendre()
            await prise.send(protocole.encoder(message))

    async def _recevoir(self, prise) -> None:
        async for texte in prise:
            try:
                message = json.loads(texte)
            except ValueError:
                continue
            if not isinstance(message, dict) or message.get("type") not in TYPES_SERVEUR_TRAITES:
                continue
            try:
                self._traiter(protocole.valider(message))
            except (MessageInvalide, PointIllisible, ValueError) as erreur:
                journal.warning("message serveur ignoré : %s", erreur)

    def _traiter(self, message: dict[str, Any]) -> None:
        type_message = message["type"]
        if type_message == TypeMessage.PONG:
            self.refus = None
            mesure = self.horloge.enregistrer_pong(message["t0"], message["t1"], message["t2"], maintenant_local_ms())
            journal.debug("pong : aller-retour %.0f ms, décalage %.0f ms", mesure.aller_retour_ms, mesure.decalage_ms)
            self.file.deposer(protocole.horloge(self.config.identifiant, self.horloge.decalage_ms,
                                                self.horloge.aller_retour_ms))
        elif type_message == TypeMessage.TASK:
            self.moteur.definir_tache(message)
        elif type_message == TypeMessage.CAPTURE_POINT:
            self.poste.recevoir(message.get("point"))
        elif type_message == TypeMessage.ERROR:
            self._signaler_erreur(str(message.get("reason")))

    def _signaler_erreur(self, raison: str) -> None:
        if not raison.startswith(PREFIXE_REFUS_JETON):
            journal.warning("le serveur signale : %s", raison)
            return
        self.refus = raison
        journal.error("CONNEXION REFUSÉE : %s. Jeton envoyé : %s. Recopier l'adresse de la carte depuis le navigateur "
                      "(https://hote/?jeton=...) dans --serveur, ou donner --jeton.", raison, masquer(self.config.jeton))

    async def _pinguer(self, prise) -> None:
        for _ in range(PINGS_INITIAUX):
            await prise.send(protocole.encoder(protocole.ping(maintenant_local_ms())))
            await asyncio.sleep(INTERVALLE_PING_INITIAL_S)
        while True:
            await asyncio.sleep(INTERVALLE_PING_S)
            await prise.send(protocole.encoder(protocole.ping(maintenant_local_ms())))

    async def _annoncer_pose(self, prise, position: PositionFixe) -> None:
        while True:
            await prise.send(protocole.encoder(position.en_pose(self.config.identifiant,
                                                                 self.horloge.maintenant_ms())))
            await asyncio.sleep(INTERVALLE_ANNONCE_S)

    async def _surveiller_arret(self) -> None:
        while not self.arret.is_set():
            await asyncio.sleep(INTERVALLE_SURVEILLANCE_ARRET_S)
        await asyncio.sleep(INTERVALLE_SURVEILLANCE_ARRET_S)
        while not self.file.est_vide():
            await asyncio.sleep(INTERVALLE_SURVEILLANCE_ARRET_S)

    async def _observer(self) -> None:
        identifiant = f"{self.config.identifiant}-obs"
        while not self.arret.is_set():
            try:
                async with websockets.connect(self.config.serveur, ssl=contexte_tls(self.config),
                                              open_timeout=DELAI_CONNEXION_S, max_size=None) as prise:
                    await prise.send(json.dumps({"type": "hello", "nodeId": identifiant,
                                                 "name": f"{self.config.nom} (relèvement)", "kind": "ui", "caps": {}}))
                    journal.info("observateur de cap connecté, téléphone suivi : %s", self.config.apparie)
                    async for texte in prise:
                        self._lire_etat(texte)
            except (OSError, asyncio.TimeoutError, websockets.WebSocketException) as erreur:
                journal.warning("observateur de cap perdu (%s)", erreur)
            await asyncio.sleep(ATTENTE_MAX_RECONNEXION_S / 2)

    def _lire_etat(self, texte: str) -> None:
        try:
            message = json.loads(texte)
        except ValueError:
            return
        if not isinstance(message, dict) or message.get("type") != TypeMessage.STATE:
            return
        for noeud in message.get("nodes") or []:
            if noeud.get("nodeId") != self.config.apparie:
                continue
            azimut = noeud.get("aimAzimuthDeg")
            if azimut is None:
                azimut = noeud.get("headingDeg")
            if azimut is None:
                return
            age = noeud.get("lastPoseMs") or 0
            self.collecteur.ajouter_pose(float(message["t"]) - float(age), float(azimut))
        resultat = self.collecteur.tenter()
        if resultat is None or self.collecteur.frequence_hz is None:
            return
        details = {"beamwidth3dBDeg": round(resultat.largeur_3db_deg, 1), "coverage": round(resultat.couverture, 2),
                   "dynamicDb": round(resultat.dynamique_db, 1), "leftDeg": round(resultat.gauche_deg, 1),
                   "rightDeg": round(resultat.droite_deg, 1), "peakDeg": round(resultat.crete_deg, 1)}
        self.file.deposer(protocole.relevement(self.config.identifiant, self.horloge.maintenant_ms(),
                                               self.collecteur.frequence_hz, resultat.azimut_deg,
                                               resultat.sigma_deg, details))
        self.releves_envoyes += 1
        journal.info("RELÈVEMENT %.0f° ± %.0f° (−3 dB à %.0f° et %.0f°, dynamique %.0f dB, tour couvert à %.0f %%)",
                     resultat.azimut_deg, resultat.sigma_deg, resultat.gauche_deg, resultat.droite_deg,
                     resultat.dynamique_db, resultat.couverture * 100)

    async def _bilan_periodique(self) -> None:
        while True:
            await asyncio.sleep(INTERVALLE_BILAN_S)
            self.bilans += 1
            moteur = self.moteur
            envoyes = ", ".join(f"{cle} {nombre}" for cle, nombre in sorted(moteur.compteurs.items())) or "rien"
            derniere = moteur.derniere_detection
            resume = (f"{derniere['signature']} {derniere['freqHz'] / 1e6:.1f} MHz SNR {derniere['snrDb']:.0f} dB "
                      f"conf {derniere['confidence']}" if derniere else "aucune")
            journal.info("%s | envoyés : %s | perdus %d | horloge %+.0f ms | détection : %s",
                         moteur.decrire_activite(), envoyes, self.file.perdus, self.horloge.decalage_ms, resume)
            if self.attend_point and self.bilans % BILANS_ENTRE_RAPPELS_POINT == 1:
                journal.warning("%s (les mesures partent quand même)", self.poste.consigne_attente())
            if self.collecteur is not None:
                mesures, poses, couverture = self.collecteur.etat()
                journal.info("relèvement : %d mesures, %d caps reçus, tour couvert à %.0f %% (déclenchement à 85 %%), "
                             "%d relèvement(s) envoyé(s)", mesures, poses, couverture * 100, self.releves_envoyes)
