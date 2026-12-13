from __future__ import annotations

import math
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

CADENCE_MAX_HZ = 5.0
CASES_MAX = 1024
REPERES_MAX = 16
TOLERANCE_CADENCE = 0.9
NOMS_DE_BANDES = (
    ("433", 430e6, 440e6),
    ("868", 860e6, 872e6),
    ("915", 900e6, 930e6),
    ("1g2", 1.1e9, 1.4e9),
    ("2g4", 2.3e9, 2.6e9),
    ("5g2", 5.1e9, 5.5e9),
    ("5g8", 5.5e9, 6.3e9),
)


def nom_de_bande(bas_hz: float, haut_hz: float) -> str:
    centre = (bas_hz + haut_hz) / 2
    for nom, bas, haut in NOMS_DE_BANDES:
        if bas <= centre <= haut:
            return nom
    return f"{centre / 1e6:.0f}"


def arrondi_demi_db(valeur: float) -> float:
    return round(float(valeur) * 2) / 2


def cases_reduites(valeurs: list[float], maximum: int = CASES_MAX) -> list[float]:
    groupe = max(1, math.ceil(len(valeurs) / maximum))
    return [arrondi_demi_db(max(valeurs[debut:debut + groupe])) for debut in range(0, len(valeurs), groupe)]


def repere(frequence_hz: float, largeur_hz: float | None, etiquette: str) -> dict[str, Any]:
    marque: dict[str, Any] = {"freqHz": int(round(frequence_hz)), "label": etiquette}
    if largeur_hz is not None and largeur_hz > 0:
        marque["bwHz"] = int(round(largeur_hz))
    return marque


def cadence_effective(reglage_hz: float | None) -> float:
    if reglage_hz is None:
        return CADENCE_MAX_HZ
    return min(max(float(reglage_hz), 0.0), CADENCE_MAX_HZ)


@dataclass
class CadenceParBande:
    cadence_hz: float
    horloge: Callable[[], float] = time.monotonic
    envoyes: Counter = field(default_factory=Counter)
    _derniers: dict[str, float] = field(default_factory=dict)

    @property
    def est_actif(self) -> bool:
        return self.cadence_hz > 0

    def accepte(self, bande: str) -> bool:
        if not self.est_actif:
            return False
        maintenant = self.horloge()
        if maintenant - self._derniers.get(bande, -math.inf) < TOLERANCE_CADENCE / self.cadence_hz:
            return False
        self._derniers[bande] = maintenant
        return True

    def noter_envoi(self, bande: str) -> None:
        self.envoyes[bande] += 1

    def decrire(self) -> str:
        if not self.est_actif:
            return "flux de spectre coupé"
        detail = ", ".join(f"{bande} {nombre}" for bande, nombre in sorted(self.envoyes.items())) or "aucun"
        return f"spectres ({self.cadence_hz:g}/s max par bande) : {detail}"


def reperes_limites(reperes: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return list(reperes)[:REPERES_MAX]
