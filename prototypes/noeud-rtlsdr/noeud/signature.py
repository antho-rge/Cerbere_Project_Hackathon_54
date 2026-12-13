from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import StrEnum

import numpy as np

from noeud.dsp import Rafale

DUREE_MAX_RAFALE_COURTE_MS = 35.0
CANAUX_DISTINCTS_MIN_SAUT = 3
LARGEUR_MIN_LORA_ELRS_HZ = 300_000
PAS_QUANTIFICATION_FREQ_HZ = 100_000
PAS_REGROUPEMENT_SAUT_HZ = 20_000_000
TOLERANCE_LORAWAN_HZ = 60_000
LORAWAN_CANAUX_HZ = (868_100_000, 868_300_000, 868_500_000)
ECART_MAX_PERIODE_MS = 60.0
RAFALES_MIN_SIGNATURE = 3
DUREE_MIN_RAFALE_MS = 1.0
FRACTION_LARGEUR_ENTRE_CANAUX = 0.4


class Signature(StrEnum):
    ELRS = "elrs"
    CROSSFIRE = "crossfire"
    DJI = "dji"
    WIFI = "wifi"
    VIDEO_ANALOGIQUE = "analog-video"
    INCONNUE = "unknown"


class Indice(StrEnum):
    SAUT_LARGE = "saut-large"
    SAUT_ETROIT = "saut-etroit"
    LORAWAN = "lorawan"
    PORTEUSE = "porteuse"
    FIXE = "fixe"


@dataclass(frozen=True)
class Candidat:
    signature: Signature
    indice: Indice
    confiance: float
    freq_hz: float
    largeur_hz: float
    rssi_db: float
    snr_db: float
    saut_de_frequence: bool
    canaux: int
    duree_rafale_ms: float
    periode_ms: float | None
    nombre_rafales: int

    @property
    def cle(self) -> tuple[str, int]:
        pas = PAS_REGROUPEMENT_SAUT_HZ if self.saut_de_frequence else PAS_QUANTIFICATION_FREQ_HZ
        return self.indice.value, int(round(self.freq_hz / pas))


class HistoriqueRafales:
    def __init__(self, fenetre_s: float) -> None:
        self.fenetre_ms = fenetre_s * 1000
        self._rafales: deque[Rafale] = deque()

    def ajouter(self, rafales: list[Rafale], maintenant_ms: float) -> None:
        self._rafales.extend(rafales)
        while self._rafales and self._rafales[0].t_ms < maintenant_ms - self.fenetre_ms:
            self._rafales.popleft()

    def contenu(self) -> list[Rafale]:
        return list(self._rafales)


def classer(rafales: list[Rafale]) -> list[Candidat]:
    rafales = [r for r in rafales if r.duree_ms >= DUREE_MIN_RAFALE_MS or r.tronquee]
    courtes = [r for r in rafales if r.duree_ms <= DUREE_MAX_RAFALE_COURTE_MS and not r.tronquee]
    longues = [r for r in rafales if r.duree_ms > DUREE_MAX_RAFALE_COURTE_MS]
    candidats = [c for c in (candidat_saut(groupe) for groupe in grouper_par_largeur(courtes)) if c]
    candidats += [candidat_fixe(groupe) for groupe in grouper_par_frequence(longues)]
    return candidats


def grouper_par_largeur(rafales: list[Rafale]) -> list[list[Rafale]]:
    groupes: dict[int, list[Rafale]] = {}
    for rafale in rafales:
        classe = int(round(np.log2(max(rafale.largeur_hz, 1) / 25_000)))
        groupes.setdefault(classe, []).append(rafale)
    return list(groupes.values())


def grouper_par_frequence(rafales: list[Rafale]) -> list[list[Rafale]]:
    groupes: dict[int, list[Rafale]] = {}
    for rafale in rafales:
        groupes.setdefault(int(round(rafale.freq_hz / PAS_QUANTIFICATION_FREQ_HZ)), []).append(rafale)
    return list(groupes.values())


def canaux_distincts(rafales: list[Rafale], largeur_hz: float) -> int:
    ecart_min = max(largeur_hz * FRACTION_LARGEUR_ENTRE_CANAUX, PAS_QUANTIFICATION_FREQ_HZ)
    frequences = np.sort([r.freq_hz for r in rafales])
    return 1 + int(np.count_nonzero(np.diff(frequences) > ecart_min))


def estimer_periode_ms(rafales: list[Rafale]) -> float | None:
    instants = np.sort([r.t_ms for r in rafales])
    ecarts = np.diff(instants)
    utiles = ecarts[(ecarts > 0.5) & (ecarts <= ECART_MAX_PERIODE_MS)]
    return float(np.median(utiles)) if len(utiles) else None


def etendue(rafales: list[Rafale]) -> tuple[float, float]:
    bas = min(r.freq_hz - r.largeur_hz / 2 for r in rafales)
    haut = max(r.freq_hz + r.largeur_hz / 2 for r in rafales)
    return (bas + haut) / 2, haut - bas


def candidat_saut(groupe: list[Rafale]) -> Candidat | None:
    if len(groupe) < RAFALES_MIN_SIGNATURE:
        return None
    largeur = float(np.median([r.largeur_hz for r in groupe]))
    canaux = canaux_distincts(groupe, largeur)
    if canaux < CANAUX_DISTINCTS_MIN_SAUT:
        return None
    centre, etendue_hz = etendue(groupe)
    est_large = largeur >= LARGEUR_MIN_LORA_ELRS_HZ
    regularite = min(canaux / 8, 1.0)
    return Candidat(
        signature=Signature.ELRS if est_large else Signature.CROSSFIRE,
        indice=Indice.SAUT_LARGE if est_large else Indice.SAUT_ETROIT,
        confiance=round((0.55 if est_large else 0.35) + 0.3 * regularite, 2),
        freq_hz=centre,
        largeur_hz=etendue_hz,
        rssi_db=max(r.puissance_db for r in groupe),
        snr_db=max(r.snr_db for r in groupe),
        saut_de_frequence=True,
        canaux=canaux,
        duree_rafale_ms=float(np.median([r.duree_ms for r in groupe if not r.tronquee] or [r.duree_ms for r in groupe])),
        periode_ms=estimer_periode_ms(groupe),
        nombre_rafales=len(groupe),
    )


def est_lorawan(freq_hz: float, largeur_hz: float) -> bool:
    return largeur_hz <= 250_000 and any(abs(freq_hz - c) <= TOLERANCE_LORAWAN_HZ for c in LORAWAN_CANAUX_HZ)


def candidat_fixe(groupe: list[Rafale]) -> Candidat:
    freq = float(np.median([r.freq_hz for r in groupe]))
    largeur = float(np.median([r.largeur_hz for r in groupe]))
    toujours_tronquee = all(r.tronquee for r in groupe)
    indice = Indice.PORTEUSE if toujours_tronquee and largeur <= 50_000 else (
        Indice.LORAWAN if est_lorawan(freq, largeur) else Indice.FIXE)
    return Candidat(
        signature=Signature.INCONNUE,
        indice=indice,
        confiance=0.5 if indice is Indice.LORAWAN else 0.3,
        freq_hz=freq,
        largeur_hz=largeur,
        rssi_db=max(r.puissance_db for r in groupe),
        snr_db=max(r.snr_db for r in groupe),
        saut_de_frequence=False,
        canaux=1,
        duree_rafale_ms=float(np.median([r.duree_ms for r in groupe])),
        periode_ms=None,
        nombre_rafales=len(groupe),
    )
