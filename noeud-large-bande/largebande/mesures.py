from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass

import numpy as np

PLANCHER_LINEAIRE = 1e-30


def en_db(puissance):
    return 10.0 * np.log10(np.maximum(puissance, PLANCHER_LINEAIRE))


def en_lineaire(niveaux_db):
    return np.power(10.0, np.asarray(niveaux_db, dtype=np.float64) / 10.0)


def maintenant_local_ms() -> float:
    return time.time() * 1000.0


@dataclass(frozen=True)
class Balayage:
    t_ms: float
    frequences_hz: np.ndarray
    niveaux_db: np.ndarray
    rbw_hz: float

    def extraire(self, bas_hz: float, haut_hz: float) -> "Balayage":
        dedans = (self.frequences_hz >= bas_hz) & (self.frequences_hz <= haut_hz)
        return Balayage(self.t_ms, self.frequences_hz[dedans], self.niveaux_db[dedans], self.rbw_hz)

    @property
    def est_vide(self) -> bool:
        return len(self.frequences_hz) == 0


@dataclass(frozen=True)
class BlocIq:
    t_ms: float
    centre_hz: float
    debit_hz: float
    echantillons: np.ndarray


@dataclass(frozen=True)
class Capacites:
    nom_sdr: str
    freq_min_hz: float
    freq_max_hz: float
    debit_iq_max_hz: float
    bande_instantanee_hz: float
    iq: bool
    format_iq: str
    cal_dbm: float | None

    def peut_accorder(self, frequence_hz: float) -> bool:
        return self.freq_min_hz <= frequence_hz <= self.freq_max_hz


def puissance_bloc_db(balayage: Balayage, bas_hz: float, haut_hz: float) -> float:
    dedans = (balayage.frequences_hz >= bas_hz) & (balayage.frequences_hz <= haut_hz)
    if not dedans.any():
        return float("nan")
    return float(en_db(en_lineaire(balayage.niveaux_db[dedans]).sum()))


def reduire(frequences_hz: np.ndarray, niveaux_db: np.ndarray, points: int) -> tuple[np.ndarray, np.ndarray]:
    groupe = max(int(np.ceil(len(niveaux_db) / max(points, 1))), 1)
    nombre = len(niveaux_db) // groupe
    if nombre == 0:
        return frequences_hz, niveaux_db
    lineaire = en_lineaire(niveaux_db[: nombre * groupe]).reshape(nombre, groupe)
    centres = frequences_hz[: nombre * groupe].reshape(nombre, groupe).mean(axis=1)
    return centres, en_db(lineaire.mean(axis=1))


def reduire_max(niveaux_db: np.ndarray, points: int) -> np.ndarray:
    groupe = max(int(np.ceil(len(niveaux_db) / max(points, 1))), 1)
    nombre = len(niveaux_db) // groupe
    if nombre == 0:
        return niveaux_db
    return niveaux_db[: nombre * groupe].reshape(nombre, groupe).max(axis=1)


def spectre_iq(echantillons: np.ndarray, taille_fft: int) -> np.ndarray:
    nombre = len(echantillons) // taille_fft
    if nombre == 0:
        return np.zeros((0, taille_fft))
    fenetre = np.hanning(taille_fft).astype(np.float32)
    trames = echantillons[: nombre * taille_fft].reshape(nombre, taille_fft) * fenetre
    puissance = np.abs(np.fft.fftshift(np.fft.fft(trames, axis=1), axes=1)) ** 2
    return puissance / (taille_fft * np.sum(fenetre**2))


def frequences_fft(centre_hz: float, debit_hz: float, taille_fft: int) -> np.ndarray:
    return centre_hz + (np.arange(taille_fft) - taille_fft // 2) * debit_hz / taille_fft


def encoder_cs8(echantillons: np.ndarray) -> bytes:
    entrelace = np.empty(2 * len(echantillons), dtype=np.float32)
    entrelace[0::2] = echantillons.real
    entrelace[1::2] = echantillons.imag
    return np.clip(np.round(entrelace * 128.0), -128, 127).astype(np.int8).tobytes()


def encoder_cs16(echantillons: np.ndarray) -> bytes:
    entrelace = np.empty(2 * len(echantillons), dtype=np.float32)
    entrelace[0::2] = echantillons.real
    entrelace[1::2] = echantillons.imag
    return np.clip(np.round(entrelace * 32767.0), -32768, 32767).astype("<i2").tobytes()


def decoder_cs8(octets: bytes) -> np.ndarray:
    brut = np.frombuffer(octets, dtype=np.int8).astype(np.float32) / 128.0
    return (brut[0::2] + 1j * brut[1::2]).astype(np.complex64)


ENCODEURS_IQ = {"cs8": encoder_cs8, "cs16": encoder_cs16}


class Cadence:
    def __init__(self, taille: int = 50) -> None:
        self._instants: deque[float] = deque(maxlen=taille)

    def noter(self, t_ms: float) -> None:
        self._instants.append(t_ms)

    @property
    def par_seconde(self) -> float:
        if len(self._instants) < 2:
            return 0.0
        duree = self._instants[-1] - self._instants[0]
        return (len(self._instants) - 1) * 1000.0 / duree if duree > 0 else 0.0
