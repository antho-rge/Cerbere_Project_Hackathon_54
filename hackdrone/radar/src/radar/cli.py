"""Frozen sub-command dispatcher: lazy `module:function` import."""

from __future__ import annotations

import importlib
import sys

# name -> (target "module:function", one-line description)
COMMANDS: dict[str, tuple[str, str]] = {
    "fake": ("radar.fake_udp:main", "émet des messages radar simulés en UDP"),
    "listen": ("radar.listen:main", "écoute et affiche (ou valide) les messages UDP"),
    "budget": ("radar.link:main", "bilan de liaison et portée attendue"),
    "sim": ("radar.sim:main", "génère un fichier IQ simulé (cu8)"),
    "txgen": ("radar.txgen:main", "fabrique le fichier d'émission cs8 du HackRF"),
    "tx": ("radar.hackrf_tx:main", "lance l'émission HackRF (accord des organisateurs requis)"),
    "run": ("radar.pipeline:main", "chaîne temps réel : réception, traitement, sortie UDP"),
    "replay": ("radar.pipeline:main_replay", "rejoue un enregistrement (slow_*.npz)"),
    "gain-scan": ("radar.diag:main_gain_scan", "balaye le gain RTL-SDR et recommande une valeur"),
    "check": ("radar.diag:main_check", "vérifie l'accrochage des tons et le plancher de bruit"),
    "calibrate": ("radar.calibrate:main", "calibre le biais de distance (radar_calib.json)"),
    "plot": ("radar.plot:main", "figures (spectrogramme) ; nécessite l'extra plot"),
}


def _usage() -> str:
    width = max(len(n) for n in COMMANDS)
    lines = [
        "usage : radar <sous-commande> [options]",
        "",
        "Radar CW deux tons (HackRF TX + RTL-SDR RX), sortie UDP JSON.",
        "",
        "sous-commandes :",
    ]
    lines += [f"  {name:<{width}}  {desc}" for name, (_, desc) in COMMANDS.items()]
    lines += ["", "« radar <sous-commande> --help » pour les options de chaque sous-commande."]
    return "\n".join(lines)


def _not_implemented(name: str) -> int:
    print(f"radar {name} : sous-commande pas encore implémentée", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    argv = list(argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(_usage())
        return 0 if argv else 0
    name, rest = argv[0], argv[1:]
    if name not in COMMANDS:
        print(f"radar : sous-commande inconnue : {name!r}\n", file=sys.stderr)
        print(_usage(), file=sys.stderr)
        return 2
    target = COMMANDS[name][0]
    module_name, func_name = target.split(":")
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as e:
        # Only swallow "the target module itself does not exist"; a missing import
        # inside an existing module is a real bug and must propagate.
        if e.name is not None and (module_name == e.name or module_name.startswith(e.name + ".")):
            return _not_implemented(name)
        raise
    func = getattr(module, func_name, None)
    if func is None:
        return _not_implemented(name)
    rc = func(rest)
    return int(rc) if rc is not None else 0
