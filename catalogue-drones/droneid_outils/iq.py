from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy import signal

FORMATS = ("cs8", "cu8", "cs16", "cf32")
PLEINE_ECHELLE = {"cs8": 127.0, "cu8": 127.5, "cs16": 32767.0, "cf32": 1.0}


def lire_iq(chemin: Path, format_iq: str) -> np.ndarray:
    if format_iq == "cf32":
        return np.fromfile(chemin, dtype="<f4").view(np.complex64)
    if format_iq == "cs8":
        brut = np.fromfile(chemin, dtype=np.int8).astype(np.float32)
    elif format_iq == "cu8":
        brut = np.fromfile(chemin, dtype=np.uint8).astype(np.float32) - 127.5
    elif format_iq == "cs16":
        brut = np.fromfile(chemin, dtype="<i2").astype(np.float32)
    else:
        raise ValueError(f"format inconnu : {format_iq}")
    brut = brut[: len(brut) // 2 * 2] / PLEINE_ECHELLE[format_iq]
    return (brut[0::2] + 1j * brut[1::2]).astype(np.complex64)


def ecrire_cf32(echantillons: np.ndarray, chemin: Path) -> None:
    echantillons.astype(np.complex64).view("<f4").tofile(chemin)


def decaler(echantillons: np.ndarray, decalage_hz: float, debit_hz: float) -> np.ndarray:
    temps = np.arange(len(echantillons)) / debit_hz
    return (echantillons * np.exp(-2j * np.pi * decalage_hz * temps)).astype(np.complex64)


def reechantillonner(echantillons: np.ndarray, debit_entree_hz: float, debit_sortie_hz: float) -> np.ndarray:
    rapport = Fraction(debit_sortie_hz / debit_entree_hz).limit_denominator(1000)
    return signal.resample_poly(echantillons, rapport.numerator, rapport.denominator).astype(np.complex64)


def puissance_rafales(echantillons: np.ndarray, quantile: float = 0.98) -> float:
    puissance = np.abs(echantillons) ** 2
    return float(np.mean(puissance[puissance >= np.quantile(puissance, quantile)]))


def ajouter_bruit(echantillons: np.ndarray, snr_db: float, graine: int = 0) -> np.ndarray:
    generateur = np.random.default_rng(graine)
    puissance_bruit = puissance_rafales(echantillons) / 10 ** (snr_db / 10)
    bruit = generateur.normal(0, np.sqrt(puissance_bruit / 2), (2, len(echantillons)))
    return (echantillons + bruit[0] + 1j * bruit[1]).astype(np.complex64)


def quantifier(echantillons: np.ndarray, bits: int, crete_dbfs: float) -> np.ndarray:
    niveaux = 2 ** (bits - 1) - 1
    crete = np.max(np.abs(np.concatenate([echantillons.real, echantillons.imag])))
    gain = 10 ** (crete_dbfs / 20) / crete
    reel = np.clip(np.round(echantillons.real * gain * niveaux), -niveaux, niveaux)
    imaginaire = np.clip(np.round(echantillons.imag * gain * niveaux), -niveaux, niveaux)
    return ((reel + 1j * imaginaire) / niveaux).astype(np.complex64)
