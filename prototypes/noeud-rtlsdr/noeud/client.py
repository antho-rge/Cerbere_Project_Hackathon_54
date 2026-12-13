from __future__ import annotations

import asyncio
import logging
import ssl
import threading
from typing import Any

import websockets

from noeud import protocole
from noeud.config import Config
from noeud.horloge import Horloge, maintenant_local_ms
from noeud.moteur import Moteur
from noeud.protocole import MessageInvalide, TypeMessage
from noeud.sources import creer_source

TAILLE_FILE_ENVOI = 64
TYPES_SACRIFIABLES = {TypeMessage.SPECTRUM.value, TypeMessage.IQ.value, TypeMessage.AMPLITUDE.value}
PINGS_INITIAUX = 5
INTERVALLE_PING_INITIAL_S = 0.2
INTERVALLE_PING_S = 10.0
ATTENTE_MIN_RECONNEXION_S = 1.0
ATTENTE_MAX_RECONNEXION_S = 10.0
DELAI_CONNEXION_S = 10.0
INTERVALLE_BILAN_S = 5.0
INTERVALLE_SURVEILLANCE_ARRET_S = 0.3

journal = logging.getLogger("noeud.client")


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


def capacites(config: Config, moteur: Moteur) -> dict[str, Any]:
    source = moteur.source
    nom = source.capacites.nom_sdr if source else config.source.value
    return {
        "sdr": nom,
        "fMinHz": source.capacites.freq_min_hz if source else None,
        "fMaxHz": source.capacites.freq_max_hz if source else None,
        "maxRateHz": int(source.debit_hz) if source else int(config.debit_hz),
        "iq": True,
        "calDbm": config.cal_dbm,
        "gainDb": config.gain_db,
        "ppm": config.ppm,
    }


class Client:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.horloge = Horloge()
        self.arret = threading.Event()
        self.file: FileEnvoi | None = None
        self.moteur: Moteur | None = None

    async def executer(self) -> None:
        self.file = FileEnvoi(asyncio.get_running_loop())
        self.moteur = Moteur(self.config, lambda: creer_source(self.config), self.file.deposer_depuis_thread,
                             self.horloge)
        fil = threading.Thread(target=self.moteur.tourner, args=(self.arret,), name="moteur", daemon=True)
        fil.start()
        bilan = asyncio.create_task(self._bilan_periodique())
        try:
            await self._boucle_connexion()
        finally:
            bilan.cancel()
            self.arret.set()
            await asyncio.to_thread(fil.join, 3)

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
            await asyncio.sleep(attente)
            attente = min(attente * 2, ATTENTE_MAX_RECONNEXION_S)

    async def _dialoguer(self, prise) -> None:
        journal.info("connecté à %s", self.config.serveur)
        await prise.send(protocole.encoder(protocole.hello(
            self.config.identifiant, self.config.nom, self.config.apparie, capacites(self.config, self.moteur))))
        self.file.est_connecte = True
        taches = [
            asyncio.create_task(self._envoyer(prise)),
            asyncio.create_task(self._recevoir(prise)),
            asyncio.create_task(self._pinguer(prise)),
            asyncio.create_task(self._surveiller_arret()),
        ]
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
                message = protocole.decoder(texte)
            except (MessageInvalide, ValueError) as erreur:
                journal.warning("message serveur ignoré : %s", erreur)
                continue
            self._traiter(message)

    def _traiter(self, message: dict[str, Any]) -> None:
        type_message = message["type"]
        if type_message == TypeMessage.PONG:
            mesure = self.horloge.enregistrer_pong(message["t0"], message["t1"], message["t2"], maintenant_local_ms())
            journal.debug("pong : aller-retour %.0f ms, décalage %.0f ms", mesure.aller_retour_ms, mesure.decalage_ms)
            self.file.deposer(protocole.horloge(self.config.identifiant, self.horloge.decalage_ms,
                                                self.horloge.aller_retour_ms))
        elif type_message == TypeMessage.TASK:
            self.moteur.definir_tache(message)

    async def _pinguer(self, prise) -> None:
        for _ in range(PINGS_INITIAUX):
            await prise.send(protocole.encoder(protocole.ping(maintenant_local_ms())))
            await asyncio.sleep(INTERVALLE_PING_INITIAL_S)
        while True:
            await asyncio.sleep(INTERVALLE_PING_S)
            await prise.send(protocole.encoder(protocole.ping(maintenant_local_ms())))

    async def _surveiller_arret(self) -> None:
        while not self.arret.is_set():
            await asyncio.sleep(INTERVALLE_SURVEILLANCE_ARRET_S)
        await asyncio.sleep(INTERVALLE_SURVEILLANCE_ARRET_S)
        while not self.file.est_vide():
            await asyncio.sleep(INTERVALLE_SURVEILLANCE_ARRET_S)

    async def _bilan_periodique(self) -> None:
        while True:
            await asyncio.sleep(INTERVALLE_BILAN_S)
            moteur = self.moteur
            tache = moteur.tache_courante()
            envoyes = ", ".join(f"{cle} {nombre}" for cle, nombre in sorted(moteur.compteurs.items())) or "rien"
            derniere = moteur.derniere_detection
            resume = (f"{derniere.signature.value} {derniere.freq_hz / 1e6:.3f} MHz SNR {derniere.snr_db:.0f} dB"
                      if derniere else "aucune")
            journal.info("mode %s | envoyés : %s | perdus %d | décalage horloge %.0f ms | dernière détection : %s",
                         tache.mode.value, envoyes, self.file.perdus, self.horloge.decalage_ms, resume)
