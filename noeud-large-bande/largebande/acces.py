from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

PARAMETRE_JETON = "jeton"
CHEMIN_WEBSOCKET = "/ws"
SCHEMAS_WEBSOCKET = {"http": "ws", "https": "wss", "ws": "ws", "wss": "wss"}
SCHEMAS_PAGE = {"ws": "http", "wss": "https", "http": "http", "https": "https"}
SCHEMA_PAR_DEFAUT = "https"
VISIBLES_PAR_BOUT = 2
LONGUEUR_MIN_POUR_APERCU = 8


class AdresseInvalide(ValueError):
    pass


@dataclass(frozen=True)
class Acces:
    serveur_ws: str
    jeton: str | None

    @property
    def adresse_carte(self) -> str:
        morceaux = urlsplit(self.serveur_ws)
        requete = urlencode({PARAMETRE_JETON: self.jeton}) if self.jeton else ""
        return urlunsplit((SCHEMAS_PAGE[morceaux.scheme], morceaux.netloc, "/", requete, ""))


def avec_schema(adresse: str) -> str:
    return adresse if "://" in adresse else f"{SCHEMA_PAR_DEFAUT}://{adresse}"


def dossier_de_page(chemin: str) -> str:
    dossier, _, dernier = chemin.rstrip("/").rpartition("/")
    return dossier if "." in dernier else chemin.rstrip("/")


def chemin_websocket(chemin: str) -> str:
    dossier = dossier_de_page(chemin)
    return dossier if dossier.endswith(CHEMIN_WEBSOCKET) else dossier + CHEMIN_WEBSOCKET


def analyser_adresse(adresse: str) -> Acces:
    morceaux = urlsplit(avec_schema(adresse.strip()))
    schema = SCHEMAS_WEBSOCKET.get(morceaux.scheme.lower())
    if schema is None or not morceaux.netloc:
        raise AdresseInvalide(f"adresse du serveur illisible : {masquer_adresse(adresse)}")
    parametres = parse_qsl(morceaux.query, keep_blank_values=True)
    jeton = next((valeur.strip() for cle, valeur in parametres if cle == PARAMETRE_JETON and valeur.strip()), None)
    restants = urlencode([(cle, valeur) for cle, valeur in parametres if cle != PARAMETRE_JETON])
    serveur = urlunsplit((schema, morceaux.netloc, chemin_websocket(morceaux.path), restants, ""))
    return Acces(serveur, jeton)


def resoudre_acces(adresse: str, jeton_explicite: str | None) -> Acces:
    acces = analyser_adresse(adresse)
    jeton = (jeton_explicite or "").strip() or acces.jeton
    return Acces(acces.serveur_ws, jeton)


def masquer(jeton: str | None) -> str:
    if not jeton:
        return "aucun"
    if len(jeton) < LONGUEUR_MIN_POUR_APERCU:
        return "•" * len(jeton)
    return f"{jeton[:VISIBLES_PAR_BOUT]}…{jeton[-VISIBLES_PAR_BOUT:]} ({len(jeton)} caractères)"


def masquer_adresse(adresse: str) -> str:
    morceaux = urlsplit(adresse)
    if not morceaux.query:
        return adresse
    parametres = [(cle, "…" if cle == PARAMETRE_JETON else valeur)
                  for cle, valeur in parse_qsl(morceaux.query, keep_blank_values=True)]
    return urlunsplit((morceaux.scheme, morceaux.netloc, morceaux.path, urlencode(parametres, safe="…"),
                       morceaux.fragment))
