from __future__ import annotations

import hashlib
import socket
import tomllib
from dataclasses import dataclass, fields, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from largebande.acces import Acces, resoudre_acces
from largebande.position import PositionFixe, position_fixe


class TypeSource(StrEnum):
    SYNTHETIQUE = "synthetique"
    HACKRF = "hackrf"
    RSA = "rsa"
    REJEU = "rejeu"
    EXTERNE = "externe"


class ScenarioSynthetique(StrEnum):
    DJI_24 = "dji24"
    DJI_58 = "dji58"
    WIFI = "wifi"
    CALME = "calme"


class ModeIqHackrf(StrEnum):
    TRANSFER = "transfer"
    SOAPY = "soapy"


PLAGE_24 = (2_400_000_000.0, 2_483_500_000.0)
PLAGE_58 = (5_725_000_000.0, 5_875_000_000.0)
FREQUENCE_MIN_LARGE_BANDE_HZ = 2_000_000_000.0


@dataclass(frozen=True)
class Antenne:
    type: str = "omni"
    gain_dbi: float = 3.0
    ouverture_deg: float = 360.0
    avant_arriere_db: float = 0.0

    def en_protocole(self) -> dict[str, Any]:
        return {"kind": "directive" if self.type == "directive" else "omni", "gainDbi": self.gain_dbi,
                "beamwidthDeg": self.ouverture_deg, "frontBackDb": self.avant_arriere_db}


@dataclass(frozen=True)
class Config:
    serveur: str = "ws://127.0.0.1:8780/ws"
    jeton: str | None = None
    noeud_id: str = ""
    nom: str = "Large bande"
    apparie: str | None = None
    tls_non_verifie: bool = False
    position: str = ""
    altitude_m: float | None = None
    azimut_deg: float | None = None

    source: TypeSource = TypeSource.SYNTHETIQUE
    scenario: ScenarioSynthetique = ScenarioSynthetique.DJI_24
    graine: int | None = None
    balayages_par_s_synthetique: float = 10.0
    rotation_deg_s: float = 0.0
    azimut_drone_deg: float = 60.0
    fichier_rejeu: str = ""
    rejeu_en_boucle: bool = True
    rejeu_rapide: bool = False

    dossier_hackrf: str = ""
    numero_serie_hackrf: str = ""
    hackrf_lna_db: int = 24
    hackrf_vga_db: int = 20
    hackrf_ampli: bool = False
    hackrf_plage_unique: bool = False
    mode_iq_hackrf: ModeIqHackrf = ModeIqHackrf.TRANSFER
    dossier_rsa: str = ""
    niveau_reference_rsa_dbm: float = -30.0

    largeur_bin_hz: float = 250_000.0
    plages_hz: tuple[tuple[float, float], ...] = (PLAGE_24, PLAGE_58)
    toutes_bandes: bool = False
    cal_dbm: float | None = None
    antenne_type: str = "omni"
    antenne_gain_dbi: float = 3.0
    antenne_ouverture_deg: float = 360.0
    antenne_avant_arriere_db: float = 0.0

    seuil_db: float = 8.0
    fenetre_detection_s: float = 2.0
    largeur_min_bloc_hz: float = 4_000_000.0
    points_par_bande: int = 300
    flux_spectre_hz: float | None = None
    detections_par_s: float = 1.0
    envoyer_wifi: bool = False

    amplitude_envoi_ms: float = 250.0
    amplitude_par_iq: bool = False
    debit_iq_hz: float = 20_000_000.0
    iq_extrait_ms: float = 2.0
    iq_budget_octets_s: int = 150_000

    releve_hz: float | None = None
    releve_auto: bool = False
    releve_envoi_ms: float = 100.0
    releve_observateur: bool = False

    enregistrer: str = ""

    entree_externe: str = "udp:9870"
    entree_depuis_debut: bool = False
    fichier_point_capture: str = ""

    def __post_init__(self) -> None:
        position_fixe(self.position, self.altitude_m, self.azimut_deg)

    @property
    def identifiant(self) -> str:
        return self.noeud_id or identifiant_par_defaut()

    @property
    def antenne(self) -> Antenne:
        return Antenne(self.antenne_type, self.antenne_gain_dbi, self.antenne_ouverture_deg,
                       self.antenne_avant_arriere_db)

    @property
    def position_fixe(self) -> PositionFixe | None:
        return position_fixe(self.position, self.altitude_m, self.azimut_deg)

    @property
    def acces(self) -> Acces:
        return Acces(self.serveur, self.jeton)

    @property
    def est_externe(self) -> bool:
        return self.source is TypeSource.EXTERNE

    @property
    def en_releve(self) -> bool:
        return self.releve_hz is not None or self.releve_auto


def identifiant_par_defaut() -> str:
    empreinte = hashlib.sha1(f"large-bande-{socket.gethostname()}".encode()).hexdigest()
    return f"n-{empreinte[:4]}"


CONVERTISSEURS = {
    "source": TypeSource,
    "scenario": ScenarioSynthetique,
    "mode_iq_hackrf": ModeIqHackrf,
    "plages_hz": lambda valeur: tuple((float(bas), float(haut)) for bas, haut in valeur),
}


def convertir(nom: str, valeur: Any) -> Any:
    convertisseur = CONVERTISSEURS.get(nom)
    return convertisseur(valeur) if convertisseur and valeur is not None else valeur


def charger(chemin: str | None, surcharges: dict[str, Any]) -> Config:
    valeurs: dict[str, Any] = {}
    if chemin:
        valeurs.update(tomllib.loads(Path(chemin).read_text(encoding="utf-8")))
    valeurs.update({cle: valeur for cle, valeur in surcharges.items() if valeur is not None})
    connus = {champ.name for champ in fields(Config)}
    inconnus = set(valeurs) - connus
    if inconnus:
        raise ValueError(f"Clés de configuration inconnues : {', '.join(sorted(inconnus))}")
    config = replace(Config(), **{cle: convertir(cle, valeur) for cle, valeur in valeurs.items()})
    return avec_acces_resolu(config)


def avec_acces_resolu(config: Config) -> Config:
    acces = resoudre_acces(config.serveur, config.jeton)
    return replace(config, serveur=acces.serveur_ws, jeton=acces.jeton)
