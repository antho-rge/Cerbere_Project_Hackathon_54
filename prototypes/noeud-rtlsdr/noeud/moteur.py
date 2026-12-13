from __future__ import annotations

import csv
import logging
import math
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from noeud import protocole
from noeud.config import Config
from noeud.dsp import (
    Decimateur,
    PlancherBruit,
    Rafale,
    en_db,
    extraire_rafales,
    frequences_bins,
    max_par_paquet,
    puissance_bande,
    regrouper_en_canaux,
    spectre_par_trame,
    ENCODEURS,
)
from noeud.horloge import Horloge
from noeud.protocole import ModeTache
from noeud.signature import Candidat, HistoriqueRafales, classer
from noeud.sources import SourceEchantillons

FRACTION_UTILE = 0.8
MARGE_DECALAGE = 0.45
FACTEUR_SURECHANTILLONNAGE_IQ = 1.25
ATTENTE_RECONNEXION_SOURCE_S = 2.0
FORMAT_IQ = "cu8"
PERCENTILE_PLANCHER_BANDE = 25
VITESSE_PLANCHER_BANDE = 0.1

journal = logging.getLogger("noeud.moteur")

Emettre = Callable[[dict[str, Any]], None]
FabriqueSource = Callable[[], SourceEchantillons]


@dataclass(frozen=True)
class Tache:
    identifiant: str
    mode: ModeTache
    centre_hz: float
    largeur_hz: float
    duree_ms: float
    recue_s: float = field(default_factory=time.monotonic)

    def est_expiree(self) -> bool:
        return self.duree_ms > 0 and (time.monotonic() - self.recue_s) * 1000 >= self.duree_ms


def tache_depuis_message(message: dict[str, Any]) -> Tache:
    return Tache(
        identifiant=str(message["taskId"]),
        mode=ModeTache(message["mode"]),
        centre_hz=float(message["centerHz"]),
        largeur_hz=float(message["spanHz"]),
        duree_ms=float(message.get("durationMs") or 0),
    )


def tache_scan_par_defaut(config: Config) -> Tache:
    return Tache("defaut", ModeTache.SCAN, config.scan_centre_hz, config.scan_largeur_hz, 0)


def plan_accords(centre_hz: float, largeur_hz: float, debit_hz: float) -> list[float]:
    utile = debit_hz * FRACTION_UTILE
    if largeur_hz <= utile:
        return [centre_hz]
    nombre = math.ceil(largeur_hz / utile)
    pas = (largeur_hz - utile) / (nombre - 1)
    premier = centre_hz - (largeur_hz - utile) / 2
    return [premier + i * pas for i in range(nombre)]


@dataclass
class Palier:
    accord_hz: float
    puissance: np.ndarray
    frequences: np.ndarray
    t_debut_ms: float
    duree_trame_ms: float


class GrilleSpectre:
    def __init__(self, centre_hz: float, largeur_hz: float, bin_hz: float) -> None:
        self.debut_hz = centre_hz - largeur_hz / 2
        self.bin_hz = bin_hz
        taille = max(int(largeur_hz / bin_hz), 1)
        self.somme = np.zeros(taille)
        self.compte = np.zeros(taille)
        self.maxi = np.zeros(taille)

    def cumuler(self, palier: Palier, demi_utile_hz: float) -> None:
        indices = np.floor((palier.frequences - self.debut_hz) / self.bin_hz).astype(np.int64)
        retenus = (indices >= 0) & (indices < len(self.somme)) & (
            np.abs(palier.frequences - palier.accord_hz) <= demi_utile_hz)
        cibles = indices[retenus]
        self.somme[cibles] += palier.puissance.mean(axis=0)[retenus]
        self.compte[cibles] += 1
        self.maxi[cibles] = np.maximum(self.maxi[cibles], palier.puissance.max(axis=0)[retenus])

    def reduire(self, points: int) -> tuple[np.ndarray, np.ndarray, float]:
        couverts = self.compte > 0
        moyenne = np.where(couverts, self.somme / np.maximum(self.compte, 1), np.nan)
        plancher = float(np.nanmedian(moyenne)) if couverts.any() else 1e-12
        moyenne = np.where(couverts, moyenne, plancher)
        maxi = np.where(couverts, self.maxi, plancher)
        groupe = max(len(moyenne) // points, 1)
        nombre = len(moyenne) // groupe
        moyenne_reduite = moyenne[: nombre * groupe].reshape(nombre, groupe).mean(axis=1)
        maxi_reduit = maxi[: nombre * groupe].reshape(nombre, groupe).max(axis=1)
        return en_db(moyenne_reduite), en_db(maxi_reduit), float(en_db(plancher))


@dataclass
class EtatIq:
    tache_id: str
    accord_hz: float
    decimateur: Decimateur
    jetons: float
    dernier_s: float
    sequence: int = 0


class Moteur:
    def __init__(self, config: Config, fabrique_source: FabriqueSource, emettre: Emettre, horloge: Horloge) -> None:
        self.config = config
        self._fabrique_source = fabrique_source
        self.source: SourceEchantillons | None = None
        self._emettre_brut = emettre
        self.horloge = horloge
        self._verrou = threading.Lock()
        self._tache_scan = tache_scan_par_defaut(config)
        self._tache = self._tache_scan
        self._plancher = PlancherBruit()
        self._plancher_bande: dict[str, float] = {}
        self._historique = HistoriqueRafales(config.fenetre_signature_s)
        self._dernieres_detections: dict[tuple[str, int], float] = {}
        self._dernier_spectre_ms = -math.inf
        self._temps_flux_ms = 0.0
        self._index_palier = 0
        self._etat_iq: EtatIq | None = None
        self._journal_rafales = ouvrir_journal_rafales(config.journal_rafales)
        self.compteurs: Counter[str] = Counter()
        self.derniere_detection: Candidat | None = None
        self.traitements = {
            ModeTache.SCAN: self._balayer,
            ModeTache.AMPLITUDE: self._mesurer_amplitude,
            ModeTache.IQ: self._diffuser_iq,
        }

    def definir_tache(self, message: dict[str, Any]) -> Tache:
        tache = tache_depuis_message(message)
        with self._verrou:
            self._tache = tache
            if tache.mode is ModeTache.SCAN:
                self._tache_scan = tache
        journal.info("tâche %s : %s %.3f MHz ± %.0f kHz pendant %s ms", tache.identifiant, tache.mode.value,
                     tache.centre_hz / 1e6, tache.largeur_hz / 2e3, int(tache.duree_ms) or "∞")
        return tache

    def tache_courante(self) -> Tache:
        with self._verrou:
            if self._tache.est_expiree():
                journal.info("tâche %s terminée, retour au balayage", self._tache.identifiant)
                self._tache = self._tache_scan
            return self._tache

    def _tache_a_change(self, tache: Tache) -> bool:
        with self._verrou:
            return self._tache is not tache or tache.est_expiree()

    def tourner(self, arret: threading.Event) -> None:
        while not arret.is_set():
            try:
                self._assurer_source()
                tache = self.tache_courante()
                self.traitements[tache.mode](tache)
            except EOFError:
                journal.info("fin de la source, arrêt du moteur")
                arret.set()
            except Exception as erreur:
                journal.warning("source perdue (%s), nouvelle tentative dans %.0f s", erreur,
                                ATTENTE_RECONNEXION_SOURCE_S)
                self._fermer_source()
                arret.wait(ATTENTE_RECONNEXION_SOURCE_S)
        self._fermer_source()

    def _assurer_source(self) -> None:
        if self.source is None:
            try:
                self.source = self._fabrique_source()
            except ValueError:
                raise
            except Exception as erreur:
                raise ConnectionError(f"ouverture de la source impossible : {erreur}") from erreur
            journal.info("source %s prête, %.2f MS/s", self.source.capacites.nom_sdr, self.source.debit_hz / 1e6)

    def _fermer_source(self) -> None:
        if self.source is not None:
            try:
                self.source.fermer()
            finally:
                self.source = None

    def _emettre(self, message: dict[str, Any]) -> None:
        self.compteurs[message["type"]] += 1
        self._emettre_brut(message)

    @property
    def bin_hz(self) -> float:
        return self.source.debit_hz / self.config.taille_fft

    @property
    def demi_utile_hz(self) -> float:
        return self.source.debit_hz * FRACTION_UTILE / 2

    def _accords_possibles(self, centre_hz: float, largeur_hz: float) -> list[float]:
        if not self.source.capacites.accordable:
            return [self.source.centre_hz]
        return plan_accords(centre_hz, largeur_hz, self.source.debit_hz)

    def _lire(self, accord_hz: float, duree_ms: float) -> tuple[np.ndarray, float]:
        source = self.source
        if source.capacites.accordable and accord_hz != source.centre_hz:
            source.accorder(accord_hz)
            source.lire(max(int(source.debit_hz * self.config.stabilisation_ms / 1000), 1))
        taille = self.config.taille_fft
        nombre = max(int(source.debit_hz * duree_ms / 1000) // taille, 1) * taille
        echantillons = source.lire(nombre)
        duree_ms = nombre / source.debit_hz * 1000
        instant_s = source.instant_dernier_bloc_s()
        t_debut_ms = (self.horloge.maintenant_ms() - duree_ms if instant_s is None
                      else instant_s * 1000 + self.horloge.decalage_ms)
        self._temps_flux_ms = t_debut_ms + duree_ms
        return echantillons, t_debut_ms

    def _mesurer_palier(self, accord_hz: float, duree_ms: float) -> Palier:
        echantillons, t_debut_ms = self._lire(accord_hz, duree_ms)
        taille = self.config.taille_fft
        return Palier(
            accord_hz=self.source.centre_hz,
            puissance=spectre_par_trame(echantillons, taille),
            frequences=frequences_bins(self.source.centre_hz, self.source.debit_hz, taille),
            t_debut_ms=t_debut_ms,
            duree_trame_ms=taille / self.source.debit_hz * 1000,
        )

    def _balayer(self, tache: Tache) -> None:
        grille = GrilleSpectre(tache.centre_hz, tache.largeur_hz, self.bin_hz)
        for accord in self._accords_possibles(tache.centre_hz, tache.largeur_hz):
            if self._tache_a_change(tache):
                return
            palier = self._mesurer_palier(accord, self.config.palier_ms)
            grille.cumuler(palier, self.demi_utile_hz)
            self._chercher_rafales(palier, tache)
        self._publier_spectre(grille, tache)
        self._publier_detections()

    def _chercher_rafales(self, palier: Palier, tache: Tache) -> None:
        bins_par_canal = max(int(round(self.config.canal_hz / self.bin_hz)), 1)
        canaux = regrouper_en_canaux(palier.puissance, bins_par_canal)
        frequences_canaux = regrouper_en_canaux(palier.frequences[None, :], bins_par_canal)[0] / bins_par_canal
        plancher = self._plancher.mettre_a_jour(palier.accord_hz, canaux)
        rafales = extraire_rafales(canaux, plancher, self.config.seuil_db, frequences_canaux,
                                   bins_par_canal * self.bin_hz, palier.duree_trame_ms, palier.t_debut_ms)
        bas, haut = tache.centre_hz - tache.largeur_hz / 2, tache.centre_hz + tache.largeur_hz / 2
        retenues = [r for r in rafales
                    if abs(r.freq_hz - palier.accord_hz) <= self.demi_utile_hz and bas <= r.freq_hz <= haut]
        self._historique.ajouter(retenues, self._temps_flux_ms)
        noter_rafales(self._journal_rafales, retenues)

    def _publier_spectre(self, grille: GrilleSpectre, tache: Tache) -> None:
        if self._temps_flux_ms - self._dernier_spectre_ms < 1000 / self.config.spectres_par_s:
            return
        self._dernier_spectre_ms = self._temps_flux_ms
        moyenne_db, maxi_db, plancher_db = grille.reduire(self.config.points_spectre)
        message = protocole.spectre(self.config.identifiant, self.horloge.maintenant_ms(), tache.centre_hz,
                                    tache.largeur_hz, moyenne_db, plancher_db, maxi_db)
        message["rbwHz"] = round(self.bin_hz, 1)
        self._emettre(message)

    def _publier_detections(self) -> None:
        maintenant = self._temps_flux_ms
        for candidat in classer(self._historique.contenu()):
            if maintenant - self._dernieres_detections.get(candidat.cle, -math.inf) < 1000 / self.config.detections_par_s:
                continue
            self._dernieres_detections[candidat.cle] = maintenant
            self.derniere_detection = candidat
            self._emettre(protocole.detection(self.config.identifiant, self.horloge.maintenant_ms(), candidat))

    def _mesurer_amplitude(self, tache: Tache) -> None:
        accords = self._accords_possibles(tache.centre_hz, tache.largeur_hz)
        self._index_palier = (self._index_palier + 1) % len(accords)
        accord = accords[self._index_palier]
        palier = self._mesurer_palier(accord, self.config.amplitude_envoi_ms)
        bas = max(tache.centre_hz - tache.largeur_hz / 2, palier.accord_hz - self.demi_utile_hz)
        haut = min(tache.centre_hz + tache.largeur_hz / 2, palier.accord_hz + self.demi_utile_hz)
        par_trame = puissance_bande(palier.puissance, palier.frequences, bas, haut)
        trames_par_pas = max(int(round(self.config.amplitude_dt_ms / palier.duree_trame_ms)), 1)
        echantillons_db = en_db(max_par_paquet(par_trame, trames_par_pas))
        plancher_db = self._suivre_plancher_bande(tache.identifiant, par_trame)
        message = protocole.amplitude(self.config.identifiant, int(palier.t_debut_ms),
                                      round(trames_par_pas * palier.duree_trame_ms, 3), tache.centre_hz,
                                      tache.largeur_hz, echantillons_db, plancher_db)
        message["coveredHz"] = [int(bas), int(haut)]
        self._emettre(message)

    def _suivre_plancher_bande(self, cle: str, par_trame: np.ndarray) -> float:
        mesure = float(en_db(np.percentile(par_trame, PERCENTILE_PLANCHER_BANDE)))
        precedent = self._plancher_bande.get(cle, mesure)
        nouveau = min(mesure, precedent + VITESSE_PLANCHER_BANDE * (mesure - precedent))
        self._plancher_bande[cle] = nouveau
        return nouveau

    def _preparer_iq(self, tache: Tache) -> EtatIq:
        debit = self.source.debit_hz
        facteur = max(int(debit // (tache.largeur_hz * FACTEUR_SURECHANTILLONNAGE_IQ)), 1)
        peut_decaler = self.source.capacites.accordable and facteur >= 2 and (
            debit / 4 + tache.largeur_hz / 2 <= MARGE_DECALAGE * debit)
        accord = tache.centre_hz + debit / 4 if peut_decaler else tache.centre_hz
        if not self.source.capacites.accordable:
            accord = self.source.centre_hz
        return EtatIq(tache.identifiant, accord, Decimateur(debit, tache.centre_hz - accord, facteur),
                      jetons=float(self.config.iq_budget_octets_s), dernier_s=time.monotonic())

    def _diffuser_iq(self, tache: Tache) -> None:
        if self._etat_iq is None or self._etat_iq.tache_id != tache.identifiant:
            self._etat_iq = self._preparer_iq(tache)
        etat = self._etat_iq
        echantillons, t_debut_ms = self._lire(etat.accord_hz, self.config.iq_bloc_ms)
        octets = ENCODEURS[FORMAT_IQ](etat.decimateur.traiter(echantillons))
        maintenant = time.monotonic()
        budget = self.config.iq_budget_octets_s
        etat.jetons = min(etat.jetons + budget * (maintenant - etat.dernier_s), max(budget, len(octets)))
        etat.dernier_s = maintenant
        if etat.jetons < len(octets):
            return
        etat.jetons -= len(octets)
        self._emettre(protocole.iq(self.config.identifiant, int(t_debut_ms), tache.centre_hz,
                                   etat.decimateur.debit_sortie_hz, FORMAT_IQ, octets, etat.sequence))
        etat.sequence += 1


def ouvrir_journal_rafales(chemin: str):
    if not chemin:
        return None
    fichier = open(chemin, "a", newline="", encoding="utf-8")
    ecrivain = csv.writer(fichier)
    if fichier.tell() == 0:
        ecrivain.writerow(["t_ms", "duree_ms", "freq_hz", "largeur_hz", "puissance_db", "snr_db", "tronquee"])
    return fichier, ecrivain


def noter_rafales(journal_csv, rafales: list[Rafale]) -> None:
    if journal_csv is None or not rafales:
        return
    fichier, ecrivain = journal_csv
    for r in rafales:
        ecrivain.writerow([int(r.t_ms), round(r.duree_ms, 2), int(r.freq_hz), int(r.largeur_hz),
                           round(r.puissance_db, 1), round(r.snr_db, 1), int(r.tronquee)])
    fichier.flush()
