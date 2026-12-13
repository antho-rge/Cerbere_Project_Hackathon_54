from __future__ import annotations

import hashlib
import socket
import tomllib
from dataclasses import dataclass, fields, replace
from enum import StrEnum
from pathlib import Path
from typing import Any


class TypeSource(StrEnum):
    RTLSDR = "rtlsdr"
    RTLTCP = "rtltcp"
    FICHIER = "fichier"
    SYNTHETIQUE = "synthetique"
    HACKRF = "hackrf"


class ScenarioSynthetique(StrEnum):
    ELRS = "elrs"
    BALISE = "balise"
    CALME = "calme"


@dataclass(frozen=True)
class Config:
    serveur: str = "ws://127.0.0.1:8765/ws"
    noeud_id: str = ""
    nom: str = "Noeud"
    apparie: str | None = None
    tls_non_verifie: bool = False

    source: TypeSource = TypeSource.SYNTHETIQUE
    index_rtlsdr: int = 0
    hote_rtltcp: str = "127.0.0.1"
    port_rtltcp: int = 1234
    fichier: str = ""
    format_fichier: str = "cu8"
    centre_fichier_hz: float = 866_500_000
    lecture_en_boucle: bool = True
    temps_reel: bool = True

    gain_db: float = 30.0
    ppm: int = 0
    debit_hz: float = 2_400_000
    hackrf_lna_db: int = 16
    hackrf_vga_db: int = 20
    cal_dbm: float | None = None

    scan_centre_hz: float = 866_500_000
    scan_largeur_hz: float = 7_000_000
    taille_fft: int = 1024
    palier_ms: float = 100
    stabilisation_ms: float = 10
    seuil_db: float = 8.0
    canal_hz: float = 25_000
    points_spectre: int = 512
    spectres_par_s: float = 3.0
    fenetre_signature_s: float = 3.0
    detections_par_s: float = 1.0

    amplitude_dt_ms: float = 20
    amplitude_envoi_ms: float = 250
    iq_budget_octets_s: int = 250_000
    iq_bloc_ms: float = 50

    scenario: ScenarioSynthetique = ScenarioSynthetique.ELRS
    graine: int | None = None
    journal_rafales: str = ""

    @property
    def identifiant(self) -> str:
        return self.noeud_id or identifiant_par_defaut()


def identifiant_par_defaut() -> str:
    empreinte = hashlib.sha1(socket.gethostname().encode()).hexdigest()
    return f"n-{empreinte[:4]}"


CONVERTISSEURS = {
    "source": TypeSource,
    "scenario": ScenarioSynthetique,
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
    return replace(Config(), **{cle: convertir(cle, valeur) for cle, valeur in valeurs.items()})
