from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage, signal

PLANCHER_LINEAIRE = 1e-20
DEMI_LARGEUR_DC_BINS = 1
PERCENTILE_PLANCHER = 25
VITESSE_DESCENTE_PLANCHER = 0.5
VITESSE_MONTEE_PLANCHER = 0.05
AIRE_MIN_RAFALE = 3
MARGE_PLANCHER_SUR_MEDIANE_DB = 3.0
CANAUX_FERMETURE = 5
LARGEUR_SOUS_CRETE_DB = 10.0


def en_db(puissance: np.ndarray | float) -> np.ndarray | float:
    return 10.0 * np.log10(np.maximum(puissance, PLANCHER_LINEAIRE))


def decoder_cu8(octets: bytes | np.ndarray) -> np.ndarray:
    brut = np.frombuffer(octets, dtype=np.uint8).astype(np.float32)
    brut = (brut - 127.5) / 127.5
    return (brut[0::2] + 1j * brut[1::2]).astype(np.complex64)


def decoder_cs8(octets: bytes | np.ndarray) -> np.ndarray:
    brut = np.frombuffer(octets, dtype=np.int8).astype(np.float32) / 128.0
    return (brut[0::2] + 1j * brut[1::2]).astype(np.complex64)


def encoder_cu8(echantillons: np.ndarray) -> bytes:
    entrelace = np.empty(2 * len(echantillons), dtype=np.float32)
    entrelace[0::2] = echantillons.real
    entrelace[1::2] = echantillons.imag
    return np.clip(np.round(entrelace * 127.5 + 127.5), 0, 255).astype(np.uint8).tobytes()


def encoder_cs8(echantillons: np.ndarray) -> bytes:
    entrelace = np.empty(2 * len(echantillons), dtype=np.float32)
    entrelace[0::2] = echantillons.real
    entrelace[1::2] = echantillons.imag
    return np.clip(np.round(entrelace * 128.0), -128, 127).astype(np.int8).tobytes()


DECODEURS = {"cu8": decoder_cu8, "cs8": decoder_cs8}
ENCODEURS = {"cu8": encoder_cu8, "cs8": encoder_cs8}


def spectre_par_trame(echantillons: np.ndarray, taille_fft: int) -> np.ndarray:
    nombre_trames = len(echantillons) // taille_fft
    if nombre_trames == 0:
        return np.zeros((0, taille_fft))
    centres = echantillons - echantillons.mean()
    fenetre = np.hanning(taille_fft).astype(np.float32)
    trames = centres[: nombre_trames * taille_fft].reshape(nombre_trames, taille_fft) * fenetre
    puissance = np.abs(np.fft.fftshift(np.fft.fft(trames, axis=1), axes=1)) ** 2
    puissance /= taille_fft * np.sum(fenetre**2)
    return masquer_composante_continue(puissance)


def masquer_composante_continue(puissance: np.ndarray) -> np.ndarray:
    centre = puissance.shape[1] // 2
    gauche = centre - DEMI_LARGEUR_DC_BINS - 1
    droite = centre + DEMI_LARGEUR_DC_BINS + 1
    remplacement = 0.5 * (puissance[:, gauche] + puissance[:, droite])
    puissance[:, gauche + 1 : droite] = remplacement[:, None]
    return puissance


def frequences_bins(centre_hz: float, debit_hz: float, taille_fft: int) -> np.ndarray:
    return centre_hz + (np.arange(taille_fft) - taille_fft // 2) * debit_hz / taille_fft


def regrouper_en_canaux(puissance: np.ndarray, bins_par_canal: int) -> np.ndarray:
    nombre_canaux = puissance.shape[1] // bins_par_canal
    utile = puissance[:, : nombre_canaux * bins_par_canal]
    return utile.reshape(puissance.shape[0], nombre_canaux, bins_par_canal).sum(axis=2)


def puissance_bande(puissance: np.ndarray, frequences: np.ndarray, bas_hz: float, haut_hz: float) -> np.ndarray:
    dans_bande = (frequences >= bas_hz) & (frequences <= haut_hz)
    if not dans_bande.any():
        return np.full(puissance.shape[0], PLANCHER_LINEAIRE)
    return puissance[:, dans_bande].sum(axis=1)


def max_par_paquet(valeurs: np.ndarray, taille_paquet: int) -> np.ndarray:
    nombre = len(valeurs) // taille_paquet
    if nombre == 0:
        return valeurs[:1] if len(valeurs) else valeurs
    return valeurs[: nombre * taille_paquet].reshape(nombre, taille_paquet).max(axis=1)


class PlancherBruit:
    def __init__(self) -> None:
        self._par_accord: dict[float, np.ndarray] = {}

    def mettre_a_jour(self, accord_hz: float, puissance_canaux: np.ndarray) -> np.ndarray:
        mesure = np.percentile(puissance_canaux, PERCENTILE_PLANCHER, axis=0)
        precedent = self._par_accord.get(accord_hz)
        if precedent is None or precedent.shape != mesure.shape:
            nouveau = mesure
        else:
            vitesse = np.where(mesure < precedent, VITESSE_DESCENTE_PLANCHER, VITESSE_MONTEE_PLANCHER)
            nouveau = precedent + vitesse * (mesure - precedent)
        nouveau = plafonner_par_la_mediane(nouveau)
        self._par_accord[accord_hz] = nouveau
        return nouveau


def plafonner_par_la_mediane(plancher_canaux: np.ndarray) -> np.ndarray:
    plafond = np.median(plancher_canaux) * 10 ** (MARGE_PLANCHER_SUR_MEDIANE_DB / 10)
    return np.minimum(plancher_canaux, plafond)


@dataclass(frozen=True)
class Rafale:
    t_ms: float
    duree_ms: float
    freq_hz: float
    largeur_hz: float
    puissance_db: float
    snr_db: float
    tronquee: bool


def extraire_rafales(
    puissance_canaux: np.ndarray,
    plancher_canaux: np.ndarray,
    seuil_db: float,
    frequences_canaux: np.ndarray,
    canal_hz: float,
    duree_trame_ms: float,
    t_debut_ms: float,
) -> list[Rafale]:
    masque = puissance_canaux > plancher_canaux[None, :] * 10 ** (seuil_db / 10)
    masque = ndimage.binary_closing(masque, structure=np.ones((1, CANAUX_FERMETURE)))
    etiquettes, nombre = ndimage.label(masque)
    if nombre == 0:
        return []
    rafales = []
    derniere_trame = masque.shape[0] - 1
    for index, (tranche_t, tranche_f) in enumerate(ndimage.find_objects(etiquettes), start=1):
        zone = etiquettes[tranche_t, tranche_f] == index
        if zone.sum() < AIRE_MIN_RAFALE:
            continue
        bloc = puissance_canaux[tranche_t, tranche_f] * zone
        puissance_par_trame = bloc.sum(axis=1)
        plancher_zone = plancher_canaux[tranche_f].sum()
        crete = puissance_par_trame.max()
        profil = bloc.mean(axis=0)
        occupes = profil >= profil.max() * 10 ** (-LARGEUR_SOUS_CRETE_DB / 10)
        frequences_zone = frequences_canaux[tranche_f]
        rafales.append(
            Rafale(
                t_ms=t_debut_ms + tranche_t.start * duree_trame_ms,
                duree_ms=(tranche_t.stop - tranche_t.start) * duree_trame_ms,
                freq_hz=float(np.average(frequences_zone[occupes], weights=profil[occupes])),
                largeur_hz=float(occupes.sum() * canal_hz),
                puissance_db=float(en_db(crete)),
                snr_db=float(en_db(crete) - en_db(plancher_zone)),
                tronquee=tranche_t.start == 0 or tranche_t.stop - 1 == derniere_trame,
            )
        )
    return rafales


class Decimateur:
    def __init__(self, debit_hz: float, decalage_hz: float, facteur: int) -> None:
        self.facteur = facteur
        self.debit_sortie_hz = debit_hz / facteur
        self._pas_phase = -2 * np.pi * decalage_hz / debit_hz
        self._phase = 0.0
        self._filtre = signal.firwin(8 * facteur + 1, 0.8 / facteur).astype(np.float32)
        self._etat = np.zeros(len(self._filtre) - 1, dtype=np.complex64)
        self._reste = 0

    def traiter(self, echantillons: np.ndarray) -> np.ndarray:
        indices = np.arange(len(echantillons))
        oscillateur = np.exp(1j * (self._phase + self._pas_phase * indices)).astype(np.complex64)
        self._phase = float((self._phase + self._pas_phase * len(echantillons)) % (2 * np.pi))
        filtre, self._etat = signal.lfilter(self._filtre, 1.0, echantillons * oscillateur, zi=self._etat)
        sortie = filtre[self._reste :: self.facteur]
        self._reste = (self._reste - len(echantillons)) % self.facteur
        return sortie.astype(np.complex64)
