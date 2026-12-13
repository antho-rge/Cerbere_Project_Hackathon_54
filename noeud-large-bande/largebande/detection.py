from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np

from largebande.mesures import Balayage, en_db, en_lineaire

PERCENTILE_TEMPS = 20
PERCENTILE_BANDE = 10
OCCUPATION_CONTINUE = 0.5
TROU_MAX_HZ = 1_000_000.0
LARGEUR_SOUS_CRETE_DB = 12.0
HISTORIQUE_SAUTS_MS = 30_000.0
TOLERANCE_CENTRE_HZ = 3_000_000.0
TOLERANCE_LARGEUR = 0.3
SEUIL_SIGNATURE = 0.45

CONFIANCE_MAX_DJI = 0.75
CONFIANCE_MAX_WIFI = 0.6
CONFIANCE_MAX_ANALOGIQUE = 0.55
CONFIANCE_INCONNU = 0.3

GRILLE_WIFI_24_HZ = tuple(2_412_000_000.0 + 5_000_000.0 * rang for rang in range(13)) + (2_484_000_000.0,)
GRILLE_WIFI_5_20_HZ = tuple(5_000_000_000.0 + 5_000_000.0 * canal for canal in range(149, 178, 4))
GRILLE_WIFI_5_40_HZ = tuple(5_000_000_000.0 + 5_000_000.0 * canal for canal in (151, 159, 167, 175))
GRILLE_WIFI_5_80_HZ = tuple(5_000_000_000.0 + 5_000_000.0 * canal for canal in (155, 171))
BANDES = {"2400": (2_400_000_000.0, 2_483_500_000.0), "5800": (5_725_000_000.0, 5_875_000_000.0)}
RACEBAND_HZ = (5_658_000_000.0, 5_917_000_000.0)


class Signature(StrEnum):
    DJI = "dji"
    WIFI = "wifi"
    VIDEO_ANALOGIQUE = "analog-video"
    INCONNU = "unknown"


@dataclass(frozen=True)
class Bloc:
    centre_hz: float
    largeur_hz: float
    puissance_db: float
    crete_db: float
    plancher_bin_db: float
    occupation: float
    nombre_bins: int

    @property
    def snr_db(self) -> float:
        return self.puissance_db - (self.plancher_bin_db + float(en_db(max(self.nombre_bins, 1))))

    @property
    def bas_hz(self) -> float:
        return self.centre_hz - self.largeur_hz / 2

    @property
    def haut_hz(self) -> float:
        return self.centre_hz + self.largeur_hz / 2


@dataclass(frozen=True)
class Classement:
    bloc: Bloc
    bande: str
    signature: Signature
    confiance: float
    indice: str
    sauts: int
    ecart_grille_hz: float
    classe_largeur_mhz: int
    scores: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class AnalyseBande:
    t_ms: float
    plancher_bin_db: float
    classements: list[Classement]
    balayages: int


def bande_de(frequence_hz: float) -> str:
    for nom, (bas, haut) in BANDES.items():
        if bas <= frequence_hz <= haut:
            return nom
    return "autre"


def classe_largeur_mhz(largeur_hz: float) -> int:
    mhz = largeur_hz / 1e6
    for classe, bas, haut in ((5, 3.5, 7.5), (10, 7.5, 13.0), (20, 15.0, 23.0), (40, 32.0, 45.0), (80, 65.0, 90.0)):
        if bas <= mhz < haut:
            return classe
    return 0


def ecart_grille_wifi(centre_hz: float, classe_mhz: int) -> float:
    if bande_de(centre_hz) == "2400":
        grille = GRILLE_WIFI_24_HZ
    elif classe_mhz == 40:
        grille = GRILLE_WIFI_5_40_HZ
    elif classe_mhz == 80:
        grille = GRILLE_WIFI_5_80_HZ
    else:
        grille = GRILLE_WIFI_5_20_HZ
    return float(min(abs(centre_hz - canal) for canal in grille))


def tolerance_grille_hz(centre_hz: float) -> float:
    return 1_200_000.0 if bande_de(centre_hz) == "2400" else 2_500_000.0


def regions(masque: np.ndarray, trou_bins: int, largeur_min_bins: int) -> list[tuple[int, int]]:
    indices = np.flatnonzero(masque)
    if len(indices) == 0:
        return []
    coupures = np.flatnonzero(np.diff(indices) > trou_bins + 1)
    debuts = np.concatenate(([indices[0]], indices[coupures + 1]))
    fins = np.concatenate((indices[coupures], [indices[-1]])) + 1
    return [(int(d), int(f)) for d, f in zip(debuts, fins) if f - d >= largeur_min_bins]


def mesurer_bloc(frequences: np.ndarray, niveaux: np.ndarray, actif: np.ndarray, debut: int, fin: int,
                 plancher_bin_db: float, seuil_db: float, rbw_hz: float) -> Bloc | None:
    lineaire = en_lineaire(niveaux[:, debut:fin])
    actif_temps = actif[:, debut:fin].mean(axis=1) >= 0.5
    retenus = lineaire[actif_temps] if actif_temps.any() else lineaire
    profil = retenus.mean(axis=0)
    seuil_profil = max(profil.max() * 10 ** (-LARGEUR_SOUS_CRETE_DB / 10), 10 ** ((plancher_bin_db + seuil_db / 2) / 10))
    occupes = np.flatnonzero(profil >= seuil_profil)
    if len(occupes) == 0:
        return None
    premier, dernier = debut + occupes[0], debut + occupes[-1]
    puissance_temps = retenus.sum(axis=1)
    return Bloc(
        centre_hz=float((frequences[premier] + frequences[dernier]) / 2),
        largeur_hz=float((dernier - premier + 1) * rbw_hz),
        puissance_db=float(en_db(np.median(puissance_temps))),
        crete_db=float(en_db(lineaire.sum(axis=1).max())),
        plancher_bin_db=plancher_bin_db,
        occupation=float(actif_temps.mean()),
        nombre_bins=int(dernier - premier + 1),
    )


def extraire_blocs(frequences: np.ndarray, niveaux: np.ndarray, rbw_hz: float, seuil_db: float,
                   largeur_min_hz: float) -> tuple[list[Bloc], float]:
    plancher = float(np.percentile(np.percentile(niveaux, PERCENTILE_TEMPS, axis=0), PERCENTILE_BANDE))
    actif = niveaux > plancher + seuil_db
    occupation = actif.mean(axis=0)
    maxi = niveaux.max(axis=0)
    continu = occupation >= OCCUPATION_CONTINUE
    rafales = (maxi > plancher + seuil_db) & ~continu
    trou = int(round(TROU_MAX_HZ / rbw_hz))
    largeur_min = max(int(round(largeur_min_hz / rbw_hz)), 1)
    blocs = []
    for masque in (continu, rafales):
        for debut, fin in regions(masque, trou, largeur_min):
            bloc = mesurer_bloc(frequences, niveaux, actif, debut, fin, plancher, seuil_db, rbw_hz)
            if bloc is not None and bloc.largeur_hz >= largeur_min_hz:
                blocs.append(bloc)
    return sorted(blocs, key=lambda b: b.centre_hz), plancher


def noter_signature(bloc: Bloc, sauts: int) -> tuple[dict[str, float], int, float]:
    classe = classe_largeur_mhz(bloc.largeur_hz)
    ecart = ecart_grille_wifi(bloc.centre_hz, classe)
    sur_grille = ecart <= tolerance_grille_hz(bloc.centre_hz)
    continu = bloc.occupation >= 0.6
    dji = (0.35 if continu else 0.15 if bloc.occupation >= 0.4 else 0.0)
    dji += {10: 0.25, 20: 0.10, 40: 0.05}.get(classe, 0.0)
    dji += 0.0 if sur_grille else 0.15
    dji += 0.15 if sauts >= 1 else 0.0
    wifi = (0.25 if classe in (20, 40, 80) else 0.0) + (0.25 if sur_grille else 0.0)
    wifi += 0.3 if bloc.occupation < 0.4 else 0.1 if bloc.occupation < 0.6 else 0.0
    analogique = 0.0
    if RACEBAND_HZ[0] <= bloc.centre_hz <= RACEBAND_HZ[1] and classe == 5 and bloc.occupation >= 0.8:
        analogique = 0.6
    return {"dji": round(dji, 2), "wifi": round(wifi, 2), "analog-video": analogique}, classe, ecart


def indice_pour(signature: Signature, bloc: Bloc, sur_grille: bool) -> str:
    if signature is Signature.DJI:
        return "video-continue" + ("" if sur_grille else "-hors-grille")
    if signature is Signature.WIFI:
        return "wifi-continu" if bloc.occupation >= 0.6 else "wifi-rafales"
    if signature is Signature.VIDEO_ANALOGIQUE:
        return "fm-analogique"
    return "bloc-continu" if bloc.occupation >= 0.6 else "bloc-rafales"


def classer_bloc(bloc: Bloc, sauts: int) -> Classement:
    scores, classe, ecart = noter_signature(bloc, sauts)
    meilleur = max(scores, key=scores.get)
    plafonds = {"dji": CONFIANCE_MAX_DJI, "wifi": CONFIANCE_MAX_WIFI, "analog-video": CONFIANCE_MAX_ANALOGIQUE}
    if scores[meilleur] >= SEUIL_SIGNATURE:
        signature = Signature(meilleur)
        confiance = min(scores[meilleur], plafonds[meilleur])
    else:
        signature = Signature.INCONNU
        confiance = CONFIANCE_INCONNU
    sur_grille = ecart <= tolerance_grille_hz(bloc.centre_hz)
    return Classement(bloc, bande_de(bloc.centre_hz), signature, round(confiance, 2),
                      indice_pour(signature, bloc, sur_grille), sauts, ecart, classe, scores)


class MemoireSauts:
    def __init__(self) -> None:
        self._vus: deque[tuple[float, float, float]] = deque()

    def mettre_a_jour(self, t_ms: float, continus: list[Bloc]) -> None:
        for bloc in continus:
            self._vus.append((t_ms, bloc.centre_hz, bloc.largeur_hz))
        while self._vus and t_ms - self._vus[0][0] > HISTORIQUE_SAUTS_MS:
            self._vus.popleft()

    def sauts(self, bloc: Bloc, presents: list[Bloc]) -> int:
        semblables = [(c, l) for _, c, l in self._vus if abs(l - bloc.largeur_hz) <= TOLERANCE_LARGEUR * bloc.largeur_hz]
        centres_distincts: list[float] = []
        for centre, _ in semblables:
            if all(abs(centre - autre) > TOLERANCE_CENTRE_HZ for autre in centres_distincts):
                centres_distincts.append(centre)
        presents_semblables = [p for p in presents
                               if abs(p.largeur_hz - bloc.largeur_hz) <= TOLERANCE_LARGEUR * bloc.largeur_hz]
        return max(len(centres_distincts) - len(presents_semblables), 0)


class AnalyseurBande:
    def __init__(self, fenetre_s: float, seuil_db: float, largeur_min_hz: float) -> None:
        self.fenetre_ms = fenetre_s * 1000.0
        self.seuil_db = seuil_db
        self.largeur_min_hz = largeur_min_hz
        self._historique: deque[Balayage] = deque()
        self._sauts = MemoireSauts()
        self.dernier: AnalyseBande | None = None

    def ajouter(self, balayage: Balayage) -> AnalyseBande | None:
        if balayage.est_vide:
            return self.dernier
        if self._historique and len(self._historique[-1].frequences_hz) != len(balayage.frequences_hz):
            self._historique.clear()
        self._historique.append(balayage)
        while balayage.t_ms - self._historique[0].t_ms > self.fenetre_ms:
            self._historique.popleft()
        niveaux = np.vstack([b.niveaux_db for b in self._historique])
        blocs, plancher = extraire_blocs(balayage.frequences_hz, niveaux, balayage.rbw_hz, self.seuil_db,
                                         self.largeur_min_hz)
        continus = [b for b in blocs if b.occupation >= 0.6]
        if len(self._historique) >= 3:
            self._sauts.mettre_a_jour(balayage.t_ms, continus)
        classements = [classer_bloc(bloc, self._sauts.sauts(bloc, continus) if bloc.occupation >= 0.6 else 0)
                       for bloc in blocs]
        self.dernier = AnalyseBande(balayage.t_ms, plancher, classements, len(self._historique))
        return self.dernier


class Detecteur:
    def __init__(self, fenetre_s: float, seuil_db: float, largeur_min_hz: float) -> None:
        self._parametres = (fenetre_s, seuil_db, largeur_min_hz)
        self.analyseurs: dict[tuple[float, float], AnalyseurBande] = {}

    def ajouter(self, balayage: Balayage, plages) -> dict[tuple[float, float], AnalyseBande]:
        resultats = {}
        for plage in plages:
            analyseur = self.analyseurs.setdefault(plage, AnalyseurBande(*self._parametres))
            analyse = analyseur.ajouter(balayage.extraire(*plage))
            if analyse is not None:
                resultats[plage] = analyse
        return resultats

    def derniere_analyse(self, frequence_hz: float) -> AnalyseBande | None:
        for (bas, haut), analyseur in self.analyseurs.items():
            if bas <= frequence_hz <= haut and analyseur.dernier is not None:
                return analyseur.dernier
        return None
