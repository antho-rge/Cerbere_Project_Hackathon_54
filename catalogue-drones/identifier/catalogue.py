import json
from functools import cache
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
CHEMIN_CATALOGUE = RACINE / "catalogue.json"
CHEMIN_SCHEMA = RACINE / "catalogue.schema.json"
CHEMIN_OUIS = RACINE / "ouis.json"


@cache
def charger_catalogue(chemin: Path = CHEMIN_CATALOGUE) -> dict:
    return json.loads(chemin.read_text(encoding="utf-8"))


def fiches(chemin: Path = CHEMIN_CATALOGUE) -> list[dict]:
    return charger_catalogue(chemin)["fiches"]


def fiche_par_id(identifiant: str, chemin: Path = CHEMIN_CATALOGUE) -> dict | None:
    return next((fiche for fiche in fiches(chemin) if fiche["id"] == identifiant), None)


@cache
def prefixes_constructeurs() -> dict[str, str]:
    return json.loads(CHEMIN_OUIS.read_text(encoding="utf-8"))["prefixes"]


def constructeur_de_mac(mac: str) -> str | None:
    valeur = int(mac.replace(":", "").replace("-", "")[:12].ljust(12, "0"), 16)
    meilleur: tuple[int, str] | None = None
    for prefixe, nom in prefixes_constructeurs().items():
        adresse, _, longueur = prefixe.partition("/")
        bits = int(longueur) if longueur else 24
        base = int(adresse.replace(":", "").ljust(12, "0"), 16)
        if valeur >> (48 - bits) == base >> (48 - bits) and (meilleur is None or bits > meilleur[0]):
            meilleur = (bits, nom)
    return meilleur[1] if meilleur else None
