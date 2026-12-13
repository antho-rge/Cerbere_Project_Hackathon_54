from __future__ import annotations

import argparse
import json
import socket
import sys
from pathlib import Path
from typing import Callable

from largebande.acces import AdresseInvalide, analyser_adresse, masquer
from largebande.config import TypeSource, charger, identifiant_par_defaut
from largebande.hackdrone import PREFIXE_HACKDRONE
from largebande.position import PositionIllisible, lire_coordonnees
from largebande.recepteurs.hackrf import OutilIntrouvable, trouver_outil
from largebande.recepteurs.rsa import candidats_bibliotheque

FICHIER_PAR_DEFAUT = "poste.toml"
SOURCES_PROPOSEES = (TypeSource.HACKRF.value, TypeSource.RSA.value, TypeSource.EXTERNE.value)
ENTREE_EXTERNE_PAR_DEFAUT = "udp:9870"
DOSSIERS_HACKRF_PROBABLES = (Path.home() / "radioconda" / "Library" / "bin",
                             Path.home() / "miniforge3" / "Library" / "bin",
                             Path("C:/radioconda/Library/bin"))
REPONSES_OUI = {"o", "oui", "y", "yes"}

Demander = Callable[[str], str]


class Abandon(RuntimeError):
    pass


def chaine_toml(valeur: str) -> str:
    return json.dumps(valeur, ensure_ascii=False)


def demander_texte(demander: Demander, question: str, defaut: str = "") -> str:
    suffixe = f" [{defaut}]" if defaut else ""
    try:
        reponse = demander(f"{question}{suffixe} : ").strip()
    except EOFError as erreur:
        raise Abandon("saisie interrompue") from erreur
    return reponse or defaut


def demander_adresse(demander: Demander) -> tuple[str, str | None]:
    while True:
        adresse = demander_texte(demander, "Adresse de la carte, copiée du navigateur (https://hote/?jeton=...)")
        if not adresse:
            print("  L'adresse est obligatoire.")
            continue
        try:
            acces = analyser_adresse(adresse)
        except AdresseInvalide as erreur:
            print(f"  {erreur}")
            continue
        if acces.jeton:
            print(f"  Serveur {acces.serveur_ws}, jeton {masquer(acces.jeton)}")
            return adresse, None
        jeton = demander_texte(demander, "Aucun jeton dans l'adresse. Jeton (Entrée si le serveur n'en demande pas)")
        return adresse, jeton or None


def demander_source(demander: Demander) -> str:
    while True:
        source = demander_texte(demander, f"Source ({', '.join(SOURCES_PROPOSEES)})", SOURCES_PROPOSEES[0]).lower()
        if source in SOURCES_PROPOSEES:
            return source
        print(f"  Répondre {', '.join(SOURCES_PROPOSEES)}.")


def hackrf_trouve(dossier: str) -> bool:
    try:
        trouver_outil("hackrf_sweep", dossier)
    except OutilIntrouvable:
        return False
    return True


def reglages_hackrf(demander: Demander) -> dict[str, str]:
    if hackrf_trouve(""):
        print("  hackrf_sweep trouvé dans le PATH.")
        return {}
    for dossier in DOSSIERS_HACKRF_PROBABLES:
        if hackrf_trouve(str(dossier)):
            print(f"  hackrf_sweep trouvé dans {dossier}.")
            return {"dossier_hackrf": str(dossier)}
    dossier = demander_texte(demander, "Dossier qui contient hackrf_sweep.exe (Entrée pour régler plus tard)")
    return {"dossier_hackrf": dossier} if dossier else {}


def reglages_rsa(demander: Demander) -> dict[str, str]:
    if any(candidat.exists() for candidat in candidats_bibliotheque("")):
        print("  API RSA trouvée à l'emplacement habituel.")
        return {}
    dossier = demander_texte(demander, "Dossier qui contient RSA_API.dll (Entrée pour régler plus tard)")
    return {"dossier_rsa": dossier} if dossier else {}


def demander_position(demander: Demander) -> str:
    while True:
        position = demander_texte(demander, "Position fixe du poste, latitude,longitude (Entrée pour la marquer "
                                            "plus tard au téléphone)")
        if not position:
            return ""
        try:
            lat, lon = lire_coordonnees(position)
        except PositionIllisible as erreur:
            print(f"  {erreur}")
            continue
        return f"{lat}, {lon}"


def reglages_externe(demander: Demander) -> dict[str, str]:
    entree = demander_texte(demander, f"Entrée du logiciel de détection ({PREFIXE_HACKDRONE}, udp:PORT, - ou "
                                      f"fichier)", ENTREE_EXTERNE_PAR_DEFAUT)
    if entree.lower().startswith(PREFIXE_HACKDRONE):
        print("  Le poste lira le tableau de bord pf-fusion de hackdrone (à lancer avant ou après, peu importe).")
    else:
        print(f"  Le logiciel de détection devra envoyer une ligne JSON par détection sur {entree}.")
    return {"entree_externe": entree}


REGLAGES_PAR_SOURCE = {
    TypeSource.HACKRF.value: reglages_hackrf,
    TypeSource.RSA.value: reglages_rsa,
    TypeSource.EXTERNE.value: reglages_externe,
}


def composer_toml(valeurs: dict[str, str]) -> str:
    return "".join(f"{cle} = {chaine_toml(valeur)}\n" for cle, valeur in valeurs.items())


def questionner(demander: Demander) -> dict[str, str]:
    adresse, jeton = demander_adresse(demander)
    nom = demander_texte(demander, "Nom du poste (celui qu'on choisira sur le téléphone)",
                         f"PC {socket.gethostname().split('.')[0]}")
    position = demander_position(demander)
    source = demander_source(demander)
    valeurs = {"serveur": adresse, "nom": nom, "noeud_id": identifiant_par_defaut(), "source": source}
    if position:
        valeurs["position"] = position
    if jeton:
        valeurs["jeton"] = jeton
    valeurs.update(REGLAGES_PAR_SOURCE[source](demander))
    return valeurs


def preparer(chemin: Path, demander: Demander = input) -> dict[str, str]:
    print("Premier lancement : quelques questions, les réponses seront gardées dans", chemin.name)
    valeurs = questionner(demander)
    provisoire = chemin.with_suffix(".tmp")
    provisoire.write_text(composer_toml(valeurs), encoding="utf-8")
    charger(str(provisoire), {})
    provisoire.replace(chemin)
    print(f"Configuration gardée dans {chemin} (contient le jeton : ne pas la partager).")
    print(f"Pour tout changer : supprimer {chemin.name}, ou relancer avec --forcer.")
    return valeurs


def principal(arguments: list[str] | None = None) -> None:
    analyseur = argparse.ArgumentParser(prog="preparer-poste",
                                        description="Prépare le fichier de configuration d'un poste au premier lancement")
    analyseur.add_argument("chemin", nargs="?", default=FICHIER_PAR_DEFAUT)
    analyseur.add_argument("--forcer", action="store_true", help="repose les questions même si le fichier existe")
    options = analyseur.parse_args(arguments)
    chemin = Path(options.chemin)
    if chemin.exists() and not options.forcer:
        print(f"{chemin} existe déjà : rien à faire.")
        return
    try:
        preparer(chemin)
    except Abandon as erreur:
        sys.exit(f"Préparation abandonnée : {erreur}")
    except (ValueError, OSError) as erreur:
        sys.exit(f"Configuration refusée : {erreur}")


if __name__ == "__main__":
    principal()
