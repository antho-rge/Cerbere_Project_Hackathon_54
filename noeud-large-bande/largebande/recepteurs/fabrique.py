from __future__ import annotations

from largebande.config import Config, TypeSource
from largebande.recepteurs.base import Recepteur


def creer_recepteur(config: Config) -> Recepteur:
    if config.source is TypeSource.SYNTHETIQUE:
        from largebande.recepteurs.synthetique import RecepteurSynthetique
        return RecepteurSynthetique(config)
    if config.source is TypeSource.HACKRF:
        from largebande.recepteurs.hackrf import RecepteurHackrf
        return RecepteurHackrf(config)
    if config.source is TypeSource.RSA:
        from largebande.recepteurs.rsa import RecepteurRsa
        return RecepteurRsa(config)
    from largebande.recepteurs.rejeu import RecepteurRejeu
    return RecepteurRejeu(config)
