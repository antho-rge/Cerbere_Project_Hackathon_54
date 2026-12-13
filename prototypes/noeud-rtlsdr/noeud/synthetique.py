from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np

from noeud.config import ScenarioSynthetique

ELRS_EU868_PREMIER_CANAL_HZ = 863_275_000
ELRS_EU868_DERNIER_CANAL_HZ = 869_575_000
ELRS_EU868_NOMBRE_CANAUX = 13
LORAWAN_CANAUX_HZ = (868_100_000, 868_300_000, 868_500_000)


class Modulation(StrEnum):
    LORA = "lora"
    FSK = "fsk"
    PORTEUSE = "porteuse"


@dataclass(frozen=True)
class Rafale:
    debut_s: float
    duree_s: float
    freq_hz: float
    largeur_hz: float
    puissance_db: float
    modulation: Modulation
    facteur_etalement: int = 7


class Emetteur:
    def rafales_entre(self, debut_s: float, fin_s: float) -> list[Rafale]:
        raise NotImplementedError


@dataclass
class EmetteurSaut(Emetteur):
    canaux_hz: np.ndarray
    periode_s: float
    duree_rafale_s: float
    paquets_par_saut: int
    largeur_hz: float
    puissance_db: float
    modulation: Modulation
    facteur_etalement: int
    graine: int
    evanouissement_db: float = 6.0
    periode_evanouissement_s: float = 20.0
    sequence: np.ndarray = field(init=False)

    def __post_init__(self) -> None:
        generateur = np.random.default_rng(self.graine)
        self.sequence = np.concatenate([generateur.permutation(len(self.canaux_hz)) for _ in range(16)])

    def puissance_a(self, instant_s: float) -> float:
        return self.puissance_db + self.evanouissement_db * np.sin(2 * np.pi * instant_s / self.periode_evanouissement_s)

    def rafales_entre(self, debut_s: float, fin_s: float) -> list[Rafale]:
        premier = int(np.floor((debut_s - self.duree_rafale_s) / self.periode_s))
        dernier = int(np.ceil(fin_s / self.periode_s))
        rafales = []
        for numero in range(max(premier, 0), dernier + 1):
            depart = numero * self.periode_s
            if depart + self.duree_rafale_s <= debut_s or depart >= fin_s:
                continue
            canal = self.sequence[(numero // self.paquets_par_saut) % len(self.sequence)]
            rafales.append(
                Rafale(depart, self.duree_rafale_s, float(self.canaux_hz[canal]), self.largeur_hz,
                       self.puissance_a(depart), self.modulation, self.facteur_etalement)
            )
        return rafales


@dataclass
class EmetteurSporadique(Emetteur):
    canaux_hz: tuple[float, ...]
    largeur_hz: float
    duree_min_s: float
    duree_max_s: float
    intervalle_moyen_s: float
    puissance_min_db: float
    puissance_max_db: float
    graine: int
    horizon_s: float = 3600.0
    rafales: list[Rafale] = field(init=False)

    def __post_init__(self) -> None:
        generateur = np.random.default_rng(self.graine)
        instant = generateur.exponential(self.intervalle_moyen_s)
        self.rafales = []
        while instant < self.horizon_s:
            duree = generateur.uniform(self.duree_min_s, self.duree_max_s)
            self.rafales.append(
                Rafale(instant, duree, float(generateur.choice(self.canaux_hz)), self.largeur_hz,
                       float(generateur.uniform(self.puissance_min_db, self.puissance_max_db)), Modulation.LORA, 9)
            )
            instant += duree + generateur.exponential(self.intervalle_moyen_s)

    def rafales_entre(self, debut_s: float, fin_s: float) -> list[Rafale]:
        return [r for r in self.rafales if r.debut_s < fin_s and r.debut_s + r.duree_s > debut_s]


@dataclass
class EmetteurContinu(Emetteur):
    freq_hz: float
    puissance_db: float

    def rafales_entre(self, debut_s: float, fin_s: float) -> list[Rafale]:
        return [Rafale(debut_s, fin_s - debut_s, self.freq_hz, 0.0, self.puissance_db, Modulation.PORTEUSE)]


def emetteur_elrs(graine: int, puissance_db: float = -30.0) -> EmetteurSaut:
    return EmetteurSaut(
        canaux_hz=np.linspace(ELRS_EU868_PREMIER_CANAL_HZ, ELRS_EU868_DERNIER_CANAL_HZ, ELRS_EU868_NOMBRE_CANAUX),
        periode_s=0.010,
        duree_rafale_s=0.00877,
        paquets_par_saut=4,
        largeur_hz=500_000,
        puissance_db=puissance_db,
        modulation=Modulation.LORA,
        facteur_etalement=7,
        graine=graine,
    )


def emetteur_lorawan(graine: int) -> EmetteurSporadique:
    return EmetteurSporadique(
        canaux_hz=LORAWAN_CANAUX_HZ,
        largeur_hz=125_000,
        duree_min_s=0.06,
        duree_max_s=0.4,
        intervalle_moyen_s=4.0,
        puissance_min_db=-45.0,
        puissance_max_db=-30.0,
        graine=graine + 1,
    )


def construire_scenario(scenario: ScenarioSynthetique, graine: int) -> list[Emetteur]:
    if scenario is ScenarioSynthetique.ELRS:
        return [emetteur_elrs(graine), emetteur_lorawan(graine)]
    if scenario is ScenarioSynthetique.BALISE:
        return [EmetteurContinu(868_300_000, -35.0)]
    return []


def chirp_lora(nombre: int, debit_hz: float, largeur_hz: float, facteur_etalement: int, generateur: np.random.Generator) -> np.ndarray:
    duree_symbole_s = 2**facteur_etalement / largeur_hz
    temps = np.arange(nombre) / debit_hz
    numero_symbole = np.floor(temps / duree_symbole_s).astype(np.int64)
    decalages = generateur.integers(0, 2**facteur_etalement, numero_symbole.max() + 1 if nombre else 1)
    tau = temps - numero_symbole * duree_symbole_s
    tau = (tau + decalages[numero_symbole] * duree_symbole_s / 2**facteur_etalement) % duree_symbole_s
    pente = largeur_hz / duree_symbole_s
    phase = 2 * np.pi * (-largeur_hz / 2 * tau + pente * tau**2 / 2)
    return np.exp(1j * phase)


def fsk(nombre: int, debit_hz: float, largeur_hz: float, generateur: np.random.Generator) -> np.ndarray:
    debit_symboles = largeur_hz / 2
    echantillons_par_symbole = max(int(debit_hz / debit_symboles), 1)
    bits = generateur.integers(0, 2, nombre // echantillons_par_symbole + 1) * 2 - 1
    frequence = np.repeat(bits, echantillons_par_symbole)[:nombre] * largeur_hz / 4
    return np.exp(1j * 2 * np.pi * np.cumsum(frequence) / debit_hz)


def forme_onde(rafale: Rafale, nombre: int, debit_hz: float, generateur: np.random.Generator) -> np.ndarray:
    if rafale.modulation is Modulation.LORA:
        return chirp_lora(nombre, debit_hz, rafale.largeur_hz, rafale.facteur_etalement, generateur)
    if rafale.modulation is Modulation.FSK:
        return fsk(nombre, debit_hz, rafale.largeur_hz, generateur)
    return np.ones(nombre, dtype=np.complex128)


class Monde:
    def __init__(self, emetteurs: list[Emetteur], bruit_db: float, graine: int) -> None:
        self.emetteurs = emetteurs
        self.bruit_db = bruit_db
        self._generateur = np.random.default_rng(graine)

    def echantillons(self, debut_s: float, nombre: int, centre_hz: float, debit_hz: float) -> np.ndarray:
        ecart_type = np.sqrt(10 ** (self.bruit_db / 10) / 2)
        sortie = ecart_type * (self._generateur.standard_normal(nombre) + 1j * self._generateur.standard_normal(nombre))
        fin_s = debut_s + nombre / debit_hz
        for emetteur in self.emetteurs:
            for rafale in emetteur.rafales_entre(debut_s, fin_s):
                self._ajouter(sortie, rafale, debut_s, centre_hz, debit_hz)
        return sortie.astype(np.complex64)

    def _ajouter(self, sortie: np.ndarray, rafale: Rafale, debut_s: float, centre_hz: float, debit_hz: float) -> None:
        ecart_hz = rafale.freq_hz - centre_hz
        if abs(ecart_hz) + rafale.largeur_hz / 2 > debit_hz / 2:
            return
        premier = max(int(np.ceil((rafale.debut_s - debut_s) * debit_hz)), 0)
        dernier = min(int(np.floor((rafale.debut_s + rafale.duree_s - debut_s) * debit_hz)), len(sortie))
        if dernier <= premier:
            return
        nombre = dernier - premier
        temps_absolu = debut_s + (premier + np.arange(nombre)) / debit_hz
        amplitude = np.sqrt(10 ** (rafale.puissance_db / 10))
        porteuse = np.exp(1j * 2 * np.pi * ecart_hz * temps_absolu)
        sortie[premier:dernier] += amplitude * porteuse * forme_onde(rafale, nombre, debit_hz, self._generateur)
