from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

import numpy as np

PAS_DEG = 5.0
CHUTE_DB = 3.0
DYNAMIQUE_MIN_DB = 6.0
COUVERTURE_MIN = 0.6
SIGMA_MIN_DEG = 5.0
TROUS_TOLERES = 2
LISSAGE_CASES = 3
FENETRE_RELEVE_MS = 45_000.0
ECART_POSE_MAX_MS = 600.0
COUVERTURE_DECLENCHEMENT = 0.85


@dataclass(frozen=True)
class ResultatReleve:
    azimut_deg: float
    sigma_deg: float
    largeur_3db_deg: float
    couverture: float
    dynamique_db: float
    gauche_deg: float
    droite_deg: float
    crete_deg: float


def distance_angulaire(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def milieu_angulaire(gauche: float, droite: float) -> float:
    etendue = (droite - gauche) % 360.0
    return (gauche + etendue / 2.0) % 360.0


def diagramme(azimuts_deg, niveaux_db, pas_deg: float = PAS_DEG) -> np.ndarray:
    cases = int(round(360.0 / pas_deg))
    par_case: list[list[float]] = [[] for _ in range(cases)]
    for azimut, niveau in zip(azimuts_deg, niveaux_db):
        if math.isfinite(azimut) and math.isfinite(niveau):
            par_case[int((azimut % 360.0) // pas_deg) % cases].append(float(niveau))
    return np.array([float(np.median(liste)) if liste else np.nan for liste in par_case])


def lisser(valeurs: np.ndarray) -> np.ndarray:
    cases = len(valeurs)
    demi = LISSAGE_CASES // 2
    resultat = np.full(cases, np.nan)
    for rang in range(cases):
        voisins = [valeurs[(rang + d) % cases] for d in range(-demi, demi + 1)]
        voisins = [v for v in voisins if not np.isnan(v)]
        if voisins and not np.isnan(valeurs[rang]):
            resultat[rang] = float(np.mean(voisins))
    return resultat


def chercher_croisement(valeurs: np.ndarray, depart: int, sens: int, seuil: float, pas_deg: float) -> float | None:
    cases = len(valeurs)
    precedente_etape, precedente_valeur = 0, valeurs[depart]
    trous = 0
    for etape in range(1, cases):
        valeur = valeurs[(depart + sens * etape) % cases]
        if np.isnan(valeur):
            trous += 1
            if trous > TROUS_TOLERES:
                return None
            continue
        trous = 0
        if valeur < seuil:
            fraction = (precedente_valeur - seuil) / max(precedente_valeur - valeur, 1e-9)
            position = depart + sens * (precedente_etape + fraction * (etape - precedente_etape))
            return ((position + 0.5) * pas_deg) % 360.0
        precedente_etape, precedente_valeur = etape, valeur
    return None


def estimer_relevement(azimuts_deg, niveaux_db, pas_deg: float = PAS_DEG) -> ResultatReleve | None:
    brut = diagramme(azimuts_deg, niveaux_db, pas_deg)
    couverture = float(np.mean(~np.isnan(brut)))
    if couverture < COUVERTURE_MIN:
        return None
    valeurs = lisser(brut)
    crete_rang = int(np.nanargmax(valeurs))
    crete = valeurs[crete_rang]
    dynamique = float(crete - np.nanmin(valeurs))
    if dynamique < DYNAMIQUE_MIN_DB:
        return None
    seuil = crete - CHUTE_DB
    gauche = chercher_croisement(valeurs, crete_rang, -1, seuil, pas_deg)
    droite = chercher_croisement(valeurs, crete_rang, +1, seuil, pas_deg)
    if gauche is None or droite is None:
        return None
    largeur = (droite - gauche) % 360.0
    azimut = milieu_angulaire(gauche, droite)
    sigma = max(largeur / 4.0, SIGMA_MIN_DEG) / max(couverture, 0.5)
    return ResultatReleve(azimut, sigma, largeur, couverture, dynamique, gauche, droite,
                          ((crete_rang + 0.5) * pas_deg) % 360.0)


class CollecteurReleve:
    def __init__(self) -> None:
        self._poses: deque[tuple[float, float]] = deque()
        self._mesures: deque[tuple[float, float]] = deque()
        self.frequence_hz: float | None = None

    def ajouter_pose(self, t_ms: float, azimut_deg: float) -> None:
        self._poses.append((t_ms, azimut_deg % 360.0))
        self._purger(t_ms)

    def ajouter_amplitude(self, t0_ms: float, dt_ms: float, niveaux_db, frequence_hz: float) -> None:
        if self.frequence_hz is not None and abs(frequence_hz - self.frequence_hz) > 50e6:
            self.reinitialiser()
        self.frequence_hz = frequence_hz
        for rang, niveau in enumerate(niveaux_db):
            self._mesures.append((t0_ms + rang * dt_ms, float(niveau)))

    def _purger(self, maintenant_ms: float) -> None:
        for file in (self._poses, self._mesures):
            while file and maintenant_ms - file[0][0] > FENETRE_RELEVE_MS:
                file.popleft()

    def azimut_a(self, t_ms: float) -> float | None:
        if not self._poses:
            return None
        instants = np.array([t for t, _ in self._poses])
        rang = int(np.argmin(np.abs(instants - t_ms)))
        if abs(instants[rang] - t_ms) > ECART_POSE_MAX_MS:
            return None
        return self._poses[rang][1]

    def paires(self) -> tuple[list[float], list[float]]:
        azimuts, niveaux = [], []
        for t, niveau in self._mesures:
            azimut = self.azimut_a(t)
            if azimut is not None:
                azimuts.append(azimut)
                niveaux.append(niveau)
        return azimuts, niveaux

    def tenter(self) -> ResultatReleve | None:
        azimuts, niveaux = self.paires()
        if not azimuts:
            return None
        couverture = float(np.mean(~np.isnan(diagramme(azimuts, niveaux))))
        if couverture < COUVERTURE_DECLENCHEMENT:
            return None
        resultat = estimer_relevement(azimuts, niveaux)
        if resultat is not None:
            self.reinitialiser()
        return resultat

    def etat(self) -> tuple[int, int, float]:
        azimuts, niveaux = self.paires()
        couverture = float(np.mean(~np.isnan(diagramme(azimuts, niveaux)))) if azimuts else 0.0
        return len(self._mesures), len(self._poses), couverture

    def reinitialiser(self) -> None:
        self._mesures.clear()
