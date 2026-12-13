from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from largebande.config import Config, ScenarioSynthetique
from largebande.mesures import Balayage, BlocIq, Capacites, en_db
from largebande.recepteurs.base import Plages, Recepteur

BRUIT_DB_MHZ = -100.0
ECART_TYPE_MESURE_DB = 0.8
GAIN_IQ_DB = 42.0
TAILLE_MORCEAU_IQ = 2048
FRACTION_PLATE = 0.45
FRACTION_FLANC = 0.1
PENTE_FLANC_DB = 40.0
ATTENUATION_MAX_DB = 60.0
AVANT_ARRIERE_DB = 20.0
OUVERTURE_SIMULEE_DEG = 60.0
PERIODE_FONDU_S = 7.0
AMPLITUDE_FONDU_DB = 2.0

CANAUX_DJI_24_HZ = (2_414_500_000.0, 2_429_500_000.0, 2_444_500_000.0, 2_459_500_000.0, 2_474_500_000.0)
CANAUX_DJI_58_HZ = (5_756_500_000.0, 5_776_500_000.0, 5_796_500_000.0, 5_816_500_000.0, 5_836_500_000.0)


@dataclass(frozen=True)
class EmetteurSynthetique:
    nom: str
    centres_hz: tuple[float, ...]
    largeur_hz: float
    densite_db_mhz: float
    occupation: float
    periode_saut_s: float = 0.0
    est_cible: bool = False

    def centre(self, t_s: float) -> float:
        if self.periode_saut_s <= 0 or len(self.centres_hz) == 1:
            return self.centres_hz[0]
        rang = int(t_s // self.periode_saut_s)
        ordre = (rang * 3) % len(self.centres_hz)
        return self.centres_hz[ordre]

    def gabarit_db(self, frequences_hz: np.ndarray, t_s: float) -> np.ndarray:
        ecart = np.abs(frequences_hz - self.centre(t_s))
        hors_plat = np.maximum(ecart - FRACTION_PLATE * self.largeur_hz, 0.0)
        return -np.minimum(PENTE_FLANC_DB * hors_plat / (FRACTION_FLANC * self.largeur_hz), ATTENUATION_MAX_DB)


def wifi_ambiant() -> list[EmetteurSynthetique]:
    return [
        EmetteurSynthetique("wifi-ch1", (2_412_000_000.0,), 18_000_000.0, -72.0, 0.12),
        EmetteurSynthetique("wifi-ch6", (2_437_000_000.0,), 18_000_000.0, -80.0, 0.08),
        EmetteurSynthetique("wifi-ch11", (2_462_000_000.0,), 18_000_000.0, -68.0, 0.25),
        EmetteurSynthetique("wifi-ch149", (5_745_000_000.0,), 18_000_000.0, -82.0, 0.10),
        EmetteurSynthetique("wifi-ch157-40", (5_795_000_000.0,), 36_000_000.0, -85.0, 0.06),
    ]


def construire_scenario(scenario: ScenarioSynthetique) -> list[EmetteurSynthetique]:
    if scenario is ScenarioSynthetique.CALME:
        return []
    emetteurs = wifi_ambiant()
    if scenario is ScenarioSynthetique.DJI_24:
        emetteurs.append(EmetteurSynthetique("dji-video", CANAUX_DJI_24_HZ, 9_000_000.0, -70.0, 0.97, 6.0, True))
    if scenario is ScenarioSynthetique.DJI_58:
        emetteurs.append(EmetteurSynthetique("dji-o4", CANAUX_DJI_58_HZ, 18_000_000.0, -74.0, 0.97, 6.0, True))
    return emetteurs


def azimut_rotation(rotation_deg_s: float, instant_s: float) -> float:
    return (rotation_deg_s * instant_s) % 360.0


def gain_antenne_db(ecart_deg: float, ouverture_deg: float = OUVERTURE_SIMULEE_DEG) -> float:
    ecart = abs((ecart_deg + 180.0) % 360.0 - 180.0)
    return -min(12.0 * (ecart / ouverture_deg) ** 2, AVANT_ARRIERE_DB)


class Monde:
    def __init__(self, emetteurs: list[EmetteurSynthetique], graine: int, rotation_deg_s: float,
                 azimut_cible_deg: float) -> None:
        self.emetteurs = emetteurs
        self.rotation_deg_s = rotation_deg_s
        self.azimut_cible_deg = azimut_cible_deg
        self._aleatoire = np.random.default_rng(graine)

    def azimut_antenne(self) -> float | None:
        if self.rotation_deg_s == 0:
            return None
        return azimut_rotation(self.rotation_deg_s, time.time())

    def gain_cible_db(self, t_s: float) -> float:
        fondu = AMPLITUDE_FONDU_DB * np.sin(2 * np.pi * t_s / PERIODE_FONDU_S)
        azimut = self.azimut_antenne()
        if azimut is None:
            return float(fondu)
        return float(fondu + gain_antenne_db(azimut - self.azimut_cible_deg))

    def densite_lineaire(self, frequences_hz: np.ndarray, t_s: float) -> np.ndarray:
        densite_db = np.full(frequences_hz.shape, BRUIT_DB_MHZ)
        densite = np.power(10.0, densite_db / 10.0)
        for emetteur in self.emetteurs:
            if self._aleatoire.random() > emetteur.occupation:
                continue
            niveau = emetteur.densite_db_mhz + (self.gain_cible_db(t_s) if emetteur.est_cible else 0.0)
            densite += np.power(10.0, (niveau + emetteur.gabarit_db(frequences_hz, t_s)) / 10.0)
        return densite

    def bruit_mesure_db(self, taille: int) -> np.ndarray:
        return self._aleatoire.normal(0.0, ECART_TYPE_MESURE_DB, taille)

    def complexe_gaussien(self, taille: int) -> np.ndarray:
        return (self._aleatoire.standard_normal(taille) + 1j * self._aleatoire.standard_normal(taille)) / np.sqrt(2)


def grille_plages(plages: Plages, rbw_hz: float) -> np.ndarray:
    return np.concatenate([np.arange(bas + rbw_hz / 2, haut, rbw_hz) for bas, haut in plages])


class RecepteurSynthetique(Recepteur):
    def __init__(self, config: Config) -> None:
        graine = config.graine if config.graine is not None else int(time.time())
        self.monde = Monde(construire_scenario(config.scenario), graine, config.rotation_deg_s,
                           config.azimut_drone_deg)
        self.rbw_hz = config.largeur_bin_hz
        self.periode_s = 1.0 / config.balayages_par_s_synthetique
        self.capacites = Capacites("synthetique", 1_000_000.0, 6_000_000_000.0, 20_000_000.0, 20_000_000.0,
                                   True, "cs8", None)
        self._depart_s = time.time()
        self._prochain_s = time.monotonic()

    def temps_monde_s(self) -> float:
        return time.time() - self._depart_s

    def balayer(self, plages: Plages) -> Balayage:
        attente = self._prochain_s - time.monotonic()
        if attente > 0:
            time.sleep(attente)
        self._prochain_s = max(self._prochain_s + self.periode_s, time.monotonic())
        t_s = self.temps_monde_s()
        frequences = grille_plages(plages, self.rbw_hz)
        densite = self.monde.densite_lineaire(frequences, t_s)
        niveaux = en_db(densite * self.rbw_hz / 1e6) + self.monde.bruit_mesure_db(len(frequences))
        return Balayage(time.time() * 1000.0, frequences, niveaux, self.rbw_hz)

    def capturer_iq(self, centre_hz: float, debit_hz: float, nombre: int) -> BlocIq:
        debut_s = self.temps_monde_s()
        frequences = centre_hz + np.fft.fftshift(np.fft.fftfreq(TAILLE_MORCEAU_IQ, 1.0 / debit_hz))
        largeur_bin_mhz = debit_hz / TAILLE_MORCEAU_IQ / 1e6
        morceaux = []
        for rang in range(int(np.ceil(nombre / TAILLE_MORCEAU_IQ))):
            t_s = debut_s + rang * TAILLE_MORCEAU_IQ / debit_hz
            puissance_bins = self.monde.densite_lineaire(frequences, t_s) * largeur_bin_mhz * 10 ** (GAIN_IQ_DB / 10)
            spectre = np.sqrt(puissance_bins) * self.monde.complexe_gaussien(TAILLE_MORCEAU_IQ)
            morceaux.append(np.fft.ifft(np.fft.ifftshift(spectre)) * np.sqrt(TAILLE_MORCEAU_IQ))
        echantillons = np.concatenate(morceaux)[:nombre].astype(np.complex64)
        return BlocIq(time.time() * 1000.0, centre_hz, debit_hz, echantillons)
