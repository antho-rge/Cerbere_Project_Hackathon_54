from __future__ import annotations

import argparse

from noeud.config import Config, ScenarioSynthetique
from noeud.dsp import ENCODEURS
from noeud.sources import SourceSynthetique

ECHANTILLONS_PAR_BLOC = 262_144


def enregistrer(chemin: str, duree_s: float, centre_hz: float, debit_hz: float, format_iq: str,
                scenario: ScenarioSynthetique, graine: int) -> int:
    config = Config(temps_reel=False, debit_hz=debit_hz, scan_centre_hz=centre_hz, scenario=scenario, graine=graine)
    source = SourceSynthetique(config)
    restant = int(duree_s * debit_hz)
    with open(chemin, "wb") as fichier:
        while restant > 0:
            nombre = min(restant, ECHANTILLONS_PAR_BLOC)
            fichier.write(ENCODEURS[format_iq](source.lire(nombre)))
            restant -= nombre
    return int(duree_s * debit_hz)


def principal() -> None:
    analyseur = argparse.ArgumentParser(description="Écrit un fichier I/Q synthétique (pour tester la source fichier)")
    analyseur.add_argument("sortie")
    analyseur.add_argument("--duree", type=float, default=5.0)
    analyseur.add_argument("--centre", type=float, default=868_000_000)
    analyseur.add_argument("--debit", type=float, default=2_400_000)
    analyseur.add_argument("--format", default="cu8", choices=sorted(ENCODEURS))
    analyseur.add_argument("--scenario", default=ScenarioSynthetique.ELRS.value,
                           choices=[s.value for s in ScenarioSynthetique])
    analyseur.add_argument("--graine", type=int, default=1)
    options = analyseur.parse_args()
    nombre = enregistrer(options.sortie, options.duree, options.centre, options.debit, options.format,
                         ScenarioSynthetique(options.scenario), options.graine)
    print(f"{nombre} échantillons écrits dans {options.sortie}")


if __name__ == "__main__":
    principal()
