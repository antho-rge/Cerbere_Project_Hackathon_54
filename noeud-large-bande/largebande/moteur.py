from __future__ import annotations

import logging
import math
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from largebande import protocole
from largebande.config import FREQUENCE_MIN_LARGE_BANDE_HZ, Config
from largebande.detection import AnalyseBande, Classement, Detecteur, Signature
from largebande.flux_spectre import (CASES_MAX, CadenceParBande, cadence_effective, nom_de_bande, repere,
                                     reperes_limites)
from largebande.horloge import Horloge
from largebande.mesures import (
    ENCODEURS_IQ,
    Balayage,
    Cadence,
    en_db,
    frequences_fft,
    puissance_bloc_db,
    reduire,
    reduire_max,
    spectre_iq,
)
from largebande.protocole import ModeTache
from largebande.recepteurs.base import IqIndisponible, Plages, Recepteur
from largebande.recepteurs.rejeu import EnregistreurBalayages
from largebande.releve import CollecteurReleve

ATTENTE_RECONNEXION_S = 2.0
LARGEUR_SUIVI_DEFAUT_HZ = 20_000_000.0
BALAYAGES_AVANT_DETECTION = 5
INTERVALLE_INCONNU_S = 5.0
INTERVALLE_JOURNAL_S = 5.0
INTERVALLE_IQ_MIN_S = 3.0
TAILLE_FFT_IQ = 1024
PAS_AMPLITUDE_IQ_MS = 20.0
CAPTURE_AMPLITUDE_IQ_MAX_MS = 100.0
SURECHANTILLONNAGE_IQ = 1.25
PLEINE_ECHELLE = 0.95
SIGNATURES_ENVOYEES = {Signature.DJI, Signature.VIDEO_ANALOGIQUE}

journal = logging.getLogger("largebande.moteur")

Emettre = Callable[[dict[str, Any]], None]
FabriqueRecepteur = Callable[[], Recepteur]


@dataclass(frozen=True)
class Tache:
    identifiant: str
    mode: ModeTache
    centre_hz: float
    largeur_hz: float
    duree_ms: float
    plan_hz: Plages = ()
    recue_s: float = field(default_factory=time.monotonic)

    def est_expiree(self) -> bool:
        return self.duree_ms > 0 and (time.monotonic() - self.recue_s) * 1000 >= self.duree_ms


@dataclass(frozen=True)
class Suivi:
    bas_hz: float
    haut_hz: float
    centre_hz: float
    signature: str | None


def tache_depuis_message(message: dict[str, Any]) -> Tache:
    plan = tuple((float(bas), float(haut)) for bas, haut in message.get("scanPlanHz") or ())
    return Tache(str(message["taskId"]), ModeTache(message["mode"]), float(message["centerHz"]),
                 float(message["spanHz"]), float(message.get("durationMs") or 0), plan)


def plages_utiles(plan: Plages, config: Config, recepteur: Recepteur | None) -> Plages:
    candidates = plan or config.plages_hz
    retenues = tuple(
        (bas, haut) for bas, haut in candidates
        if (config.toutes_bandes or bas >= FREQUENCE_MIN_LARGE_BANDE_HZ)
        and (recepteur is None or recepteur.capacites.peut_accorder((bas + haut) / 2))
    )
    return retenues or config.plages_hz


def plage_de(frequence_hz: float, plages: Plages) -> tuple[float, float] | None:
    for bas, haut in plages:
        if bas <= frequence_hz <= haut:
            return (bas, haut)
    return None


def choisir_suivi(analyse: AnalyseBande | None, centre_hz: float, largeur_hz: float,
                  precedent: Suivi | None) -> Suivi:
    classements = analyse.classements if analyse else []
    dji = [c for c in classements if c.signature is Signature.DJI]
    if dji:
        if precedent and precedent.signature == Signature.DJI.value:
            proche = min(dji, key=lambda c: abs(c.bloc.centre_hz - precedent.centre_hz))
            if abs(proche.bloc.centre_hz - precedent.centre_hz) < 1e6:
                return suivi_de(proche)
        return suivi_de(max(dji, key=lambda c: c.bloc.snr_db))
    if precedent and precedent.signature == Signature.DJI.value:
        return precedent
    contenant = [c for c in classements if c.bloc.bas_hz <= centre_hz <= c.bloc.haut_hz]
    if contenant:
        return suivi_de(max(contenant, key=lambda c: c.bloc.snr_db))
    demi = min(largeur_hz, LARGEUR_SUIVI_DEFAUT_HZ) / 2
    return Suivi(centre_hz - demi, centre_hz + demi, centre_hz, None)


def suivi_de(classement: Classement) -> Suivi:
    bloc = classement.bloc
    return Suivi(bloc.bas_hz, bloc.haut_hz, bloc.centre_hz, classement.signature.value)


def plancher_integre_db(plancher_bin_db: float, largeur_hz: float, rbw_hz: float) -> float:
    return plancher_bin_db + float(en_db(max(largeur_hz / rbw_hz, 1.0)))


class Moteur:
    def __init__(self, config: Config, fabrique: FabriqueRecepteur, emettre: Emettre, horloge: Horloge,
                 collecteur: CollecteurReleve | None = None) -> None:
        self.config = config
        self._fabrique = fabrique
        self._emettre_brut = emettre
        self.horloge = horloge
        self.collecteur = collecteur
        self.recepteur: Recepteur | None = None
        self.detecteur = Detecteur(config.fenetre_detection_s, config.seuil_db, config.largeur_min_bloc_hz)
        self.cadence = Cadence()
        self.compteurs: Counter[str] = Counter()
        self.derniere_detection: dict[str, Any] | None = None
        self.suivi: Suivi | None = None
        self._verrou = threading.Lock()
        self._tache_scan = Tache("defaut", ModeTache.SCAN, 0.0, 0.0, 0.0)
        self._tache = self._tache_scan
        self._max_hold: dict[tuple[float, float], np.ndarray] = {}
        self.flux_spectre = CadenceParBande(cadence_effective(config.flux_spectre_hz))
        self._derniers_envois: dict[tuple, float] = {}
        self._derniers_journaux: dict[tuple, float] = {}
        self._jetons_iq = float(config.iq_budget_octets_s)
        self._dernier_jeton_s = time.monotonic()
        self._dernier_iq_s = -math.inf
        self._sequence_iq = 0
        self._iq_absent_signale = False
        self._enregistreur = EnregistreurBalayages(config.enregistrer) if config.enregistrer else None
        self.traitements = {
            ModeTache.SCAN: self._balayer,
            ModeTache.AMPLITUDE: self._mesurer_amplitude,
            ModeTache.IQ: self._extraire_iq,
        }

    def definir_tache(self, message: dict[str, Any]) -> Tache:
        tache = tache_depuis_message(message)
        with self._verrou:
            self._tache = tache
            if tache.mode is ModeTache.SCAN:
                self._tache_scan = tache
        if self.config.en_releve:
            journal.info("tâche %s (%s) notée mais ignorée : mode relèvement actif", tache.identifiant,
                         tache.mode.value)
        else:
            journal.info("tâche %s : %s %.3f MHz ± %.1f MHz pendant %s ms", tache.identifiant, tache.mode.value,
                         tache.centre_hz / 1e6, tache.largeur_hz / 2e6, int(tache.duree_ms) or "∞")
        return tache

    def tache_courante(self) -> Tache:
        with self._verrou:
            if self._tache.est_expiree():
                journal.info("tâche %s terminée, retour au balayage", self._tache.identifiant)
                self._tache = self._tache_scan
            return self._tache

    def decrire_activite(self) -> str:
        mode = "relèvement" if self.config.en_releve else self.tache_courante().mode.value
        return f"mode {mode} | {self.cadence.par_seconde:.1f} balayages/s | {self.flux_spectre.decrire()}"

    def tourner(self, arret: threading.Event) -> None:
        while not arret.is_set():
            try:
                self._assurer_recepteur()
                if self.config.en_releve:
                    self._relever()
                else:
                    tache = self.tache_courante()
                    self.traitements[tache.mode](tache)
            except EOFError:
                journal.info("fin de la source, arrêt du moteur")
                arret.set()
            except Exception as erreur:
                journal.warning("récepteur en erreur (%s), nouvel essai dans %.0f s", erreur, ATTENTE_RECONNEXION_S)
                self._fermer_recepteur()
                arret.wait(ATTENTE_RECONNEXION_S)
        self._fermer_recepteur()
        if self._enregistreur:
            self._enregistreur.fermer()

    def _assurer_recepteur(self) -> None:
        if self.recepteur is None:
            self.recepteur = self._fabrique()
            journal.info("récepteur %s prêt", self.recepteur.capacites.nom_sdr)

    def _fermer_recepteur(self) -> None:
        if self.recepteur is not None:
            try:
                self.recepteur.fermer()
            finally:
                self.recepteur = None

    def _emettre(self, message: dict[str, Any]) -> None:
        self.compteurs[message["type"]] += 1
        self._emettre_brut(message)

    def _t_serveur(self, t_local_ms: float) -> int:
        return int(t_local_ms + self.horloge.decalage_ms)

    def _plages_scan(self) -> Plages:
        return plages_utiles(self._tache_scan.plan_hz, self.config, self.recepteur)

    def _prendre_balayage(self, plages: Plages) -> Balayage:
        balayage = self.recepteur.balayer(plages)
        self.cadence.noter(balayage.t_ms)
        if self._enregistreur:
            self._enregistreur.noter(balayage)
        return balayage

    def _balayer(self, tache: Tache) -> None:
        plages = self._plages_scan()
        balayage = self._prendre_balayage(plages)
        analyses = self.detecteur.ajouter(balayage, plages)
        self._cumuler_max_hold(balayage, plages)
        self._publier_spectre(balayage, plages, analyses)
        self._publier_detections(analyses)

    def _cumuler_max_hold(self, balayage: Balayage, plages: Plages) -> None:
        for plage in plages:
            niveaux = balayage.extraire(*plage).niveaux_db
            precedent = self._max_hold.get(plage)
            self._max_hold[plage] = niveaux if precedent is None or precedent.shape != niveaux.shape else np.maximum(
                precedent, niveaux)

    def _publier_spectre(self, balayage: Balayage, plages: Plages, analyses: dict) -> None:
        for plage in plages:
            partie = balayage.extraire(*plage)
            analyse = analyses.get(plage)
            bande = nom_de_bande(*plage)
            if partie.est_vide or analyse is None or not self.flux_spectre.accepte(bande):
                continue
            points = min(self.config.points_par_bande, CASES_MAX)
            _, moyenne = reduire(partie.frequences_hz, partie.niveaux_db, points)
            maxi = reduire_max(self._max_hold.pop(plage, partie.niveaux_db), points)
            longueur = min(len(moyenne), len(maxi))
            reperes = [repere(classement.bloc.centre_hz, classement.bloc.largeur_hz, classement.signature.value)
                       for classement in analyse.classements]
            self._emettre(protocole.spectre(self.config.identifiant, self._t_serveur(balayage.t_ms), plage[0],
                                            plage[1], moyenne[:longueur], analyse.plancher_bin_db, maxi[:longueur],
                                            partie.rbw_hz * len(partie.niveaux_db) / longueur, bande,
                                            reperes_limites(reperes)))
            self.flux_spectre.noter_envoi(bande)

    def _publier_detections(self, analyses: dict) -> None:
        for analyse in analyses.values():
            if analyse.balayages < BALAYAGES_AVANT_DETECTION:
                continue
            for classement in analyse.classements:
                self._publier_detection(classement, analyse)

    def _publier_detection(self, classement: Classement, analyse: AnalyseBande) -> None:
        signature = classement.signature
        cle = (signature.value, round(classement.bloc.centre_hz / 5e6))
        self._journaliser(cle, classement)
        envoyee = signature in SIGNATURES_ENVOYEES or (signature is Signature.WIFI and self.config.envoyer_wifi)
        intervalle = 1.0 / self.config.detections_par_s
        if signature is Signature.INCONNU:
            envoyee, intervalle = True, INTERVALLE_INCONNU_S
        if not envoyee:
            return
        maintenant = time.monotonic()
        if maintenant - self._derniers_envois.get(cle, -math.inf) < intervalle:
            return
        self._derniers_envois[cle] = maintenant
        message = protocole.detection(self.config.identifiant, self._t_serveur(analyse.t_ms), classement)
        self.derniere_detection = message
        self._emettre(message)

    def _journaliser(self, cle: tuple, classement: Classement) -> None:
        maintenant = time.monotonic()
        if maintenant - self._derniers_journaux.get(cle, -math.inf) < INTERVALLE_JOURNAL_S:
            return
        self._derniers_journaux[cle] = maintenant
        bloc = classement.bloc
        journal.info("bloc %.1f MHz, %.1f MHz de large, occupation %.0f %%, SNR %.0f dB, sauts %d → %s (%.2f, %s)",
                     bloc.centre_hz / 1e6, bloc.largeur_hz / 1e6, bloc.occupation * 100, bloc.snr_db,
                     classement.sauts, classement.signature.value, classement.confiance, classement.indice)

    def _plage_suivi(self, centre_hz: float, largeur_hz: float) -> tuple[float, float]:
        plage = plage_de(centre_hz, plages_utiles((), self.config, self.recepteur))
        if plage is not None:
            return plage
        demi = max(largeur_hz, LARGEUR_SUIVI_DEFAUT_HZ) / 2
        return (centre_hz - demi, centre_hz + demi)

    def _mesurer_amplitude(self, tache: Tache, duree_ms: float | None = None) -> None:
        duree_ms = duree_ms or self.config.amplitude_envoi_ms
        if self.config.amplitude_par_iq and self.recepteur.capacites.iq:
            try:
                self._amplitude_par_iq(tache, duree_ms)
                return
            except IqIndisponible:
                pass
        self._amplitude_par_balayage(tache.centre_hz, tache.largeur_hz, duree_ms)

    def _amplitude_par_balayage(self, centre_hz: float, largeur_hz: float, duree_ms: float) -> None:
        plage = self._plage_suivi(centre_hz, largeur_hz)
        debut = time.monotonic()
        instants, niveaux = [], []
        analyse = None
        while True:
            balayage = self._prendre_balayage((plage,))
            analyse = self.detecteur.ajouter(balayage, (plage,)).get(plage)
            self.suivi = choisir_suivi(analyse, centre_hz, largeur_hz, self.suivi)
            niveau = puissance_bloc_db(balayage, self.suivi.bas_hz, self.suivi.haut_hz)
            if math.isfinite(niveau):
                instants.append(balayage.t_ms)
                niveaux.append(niveau)
            if (time.monotonic() - debut) * 1000 >= duree_ms:
                break
        if not niveaux:
            return
        pas_ms = float(np.mean(np.diff(instants))) if len(instants) > 1 else duree_ms
        plancher = None
        if analyse is not None:
            plancher = plancher_integre_db(analyse.plancher_bin_db, self.suivi.haut_hz - self.suivi.bas_hz,
                                           balayage.rbw_hz)
        self._envoyer_amplitude(instants[0], pas_ms, centre_hz, largeur_hz, niveaux, plancher)

    def _envoyer_amplitude(self, t0_ms: float, pas_ms: float, centre_hz: float, largeur_hz: float,
                           niveaux: list[float], plancher: float | None) -> None:
        suivi = self.suivi
        frequence = suivi.centre_hz if suivi and suivi.signature else centre_hz
        if plage_de(frequence, self.config.plages_hz) is None and plage_de(centre_hz, self.config.plages_hz):
            frequence = centre_hz
        message = protocole.amplitude(self.config.identifiant, self._t_serveur(t0_ms), pas_ms, frequence,
                                      (suivi.haut_hz - suivi.bas_hz) if suivi else largeur_hz, niveaux, plancher,
                                      suivi.centre_hz if suivi else None, suivi.signature if suivi else None)
        self._emettre(message)
        if self.collecteur is not None:
            self.collecteur.ajouter_amplitude(message["t0"], pas_ms, niveaux, frequence)

    def _amplitude_par_iq(self, tache: Tache, duree_ms: float) -> None:
        capacites = self.recepteur.capacites
        debit = min(self.config.debit_iq_hz, capacites.debit_iq_max_hz)
        suivi = self.suivi or Suivi(tache.centre_hz - tache.largeur_hz / 2, tache.centre_hz + tache.largeur_hz / 2,
                                    tache.centre_hz, None)
        centre = suivi.centre_hz
        nombre = int(debit * min(duree_ms, CAPTURE_AMPLITUDE_IQ_MAX_MS) / 1000)
        bloc = self.recepteur.capturer_iq(centre, debit, nombre)
        puissance = spectre_iq(bloc.echantillons, TAILLE_FFT_IQ)
        frequences = frequences_fft(centre, bloc.debit_hz, TAILLE_FFT_IQ)
        dedans = (frequences >= suivi.bas_hz) & (frequences <= suivi.haut_hz)
        par_trame = puissance[:, dedans].sum(axis=1) if dedans.any() else puissance.sum(axis=1)
        trame_ms = TAILLE_FFT_IQ / bloc.debit_hz * 1000
        par_pas = max(int(round(PAS_AMPLITUDE_IQ_MS / trame_ms)), 1)
        nombre_pas = len(par_trame) // par_pas
        if nombre_pas == 0:
            return
        maxi = par_trame[: nombre_pas * par_pas].reshape(nombre_pas, par_pas).max(axis=1)
        plancher = float(en_db(np.percentile(par_trame, 10)))
        self._envoyer_amplitude(bloc.t_ms, par_pas * trame_ms, tache.centre_hz, tache.largeur_hz, list(en_db(maxi)),
                                plancher)

    def _extraire_iq(self, tache: Tache) -> None:
        self._mesurer_amplitude(tache)
        if not self.recepteur.capacites.iq:
            self._signaler_iq_absent()
            return
        maintenant = time.monotonic()
        budget = self.config.iq_budget_octets_s
        self._jetons_iq = min(self._jetons_iq + budget * (maintenant - self._dernier_jeton_s), 4 * budget)
        self._dernier_jeton_s = maintenant
        if maintenant - self._dernier_iq_s < INTERVALLE_IQ_MIN_S:
            return
        capacites = self.recepteur.capacites
        suivi = self.suivi
        centre = suivi.centre_hz if suivi and suivi.signature else tache.centre_hz
        largeur = (suivi.haut_hz - suivi.bas_hz) if suivi and suivi.signature else tache.largeur_hz
        debit = min(self.config.debit_iq_hz, capacites.debit_iq_max_hz, max(largeur * SURECHANTILLONNAGE_IQ, 2e6))
        nombre = int(debit * self.config.iq_extrait_ms / 1000)
        octets_prevus = nombre * (2 if capacites.format_iq == "cs8" else 4)
        if self._jetons_iq < octets_prevus:
            return
        try:
            bloc = self.recepteur.capturer_iq(centre, debit, nombre)
        except IqIndisponible:
            self._signaler_iq_absent()
            return
        self._dernier_iq_s = time.monotonic()
        echantillons = bloc.echantillons
        crete = float(max(np.abs(echantillons.real).max(initial=0), np.abs(echantillons.imag).max(initial=0)))
        echelle = 1.0 if capacites.format_iq == "cs8" or crete == 0 else crete / PLEINE_ECHELLE
        octets = ENCODEURS_IQ[capacites.format_iq](echantillons / echelle)
        self._jetons_iq -= len(octets)
        self._emettre(protocole.iq(self.config.identifiant, self._t_serveur(bloc.t_ms), bloc.centre_hz, bloc.debit_hz,
                                   capacites.format_iq, octets, self._sequence_iq, echelle))
        self._sequence_iq += 1

    def _signaler_iq_absent(self) -> None:
        if not self._iq_absent_signale:
            journal.warning("I/Q demandé mais indisponible sur ce récepteur : amplitude seulement")
            self._iq_absent_signale = True

    def _relever(self) -> None:
        if self.config.releve_hz is not None:
            self._amplitude_par_balayage(self.config.releve_hz, LARGEUR_SUIVI_DEFAUT_HZ, self.config.releve_envoi_ms)
            return
        if self.suivi is None or self.suivi.signature != Signature.DJI.value:
            self._balayer(self._tache_scan)
            cible = self._meilleure_cible()
            if cible is None:
                return
            self.suivi = suivi_de(cible)
            journal.info("relèvement automatique : suivi du bloc %s à %.1f MHz", cible.signature.value,
                         cible.bloc.centre_hz / 1e6)
        self._amplitude_par_balayage(self.suivi.centre_hz, LARGEUR_SUIVI_DEFAUT_HZ, self.config.releve_envoi_ms)

    def _meilleure_cible(self) -> Classement | None:
        candidats = []
        for analyseur in self.detecteur.analyseurs.values():
            if analyseur.dernier and analyseur.dernier.balayages >= BALAYAGES_AVANT_DETECTION:
                candidats += [c for c in analyseur.dernier.classements if c.signature is Signature.DJI]
        return max(candidats, key=lambda c: c.bloc.snr_db) if candidats else None
