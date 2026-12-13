from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass

ECHANTILLONS_GARDES = 8


@dataclass(frozen=True)
class MesureHorloge:
    aller_retour_ms: float
    decalage_ms: float


def mesurer(t0: float, t1: float, t2: float, t3: float) -> MesureHorloge:
    return MesureHorloge(
        aller_retour_ms=(t3 - t0) - (t2 - t1),
        decalage_ms=((t1 - t0) + (t2 - t3)) / 2,
    )


def maintenant_local_ms() -> int:
    return int(time.time() * 1000)


class Horloge:
    def __init__(self) -> None:
        self._mesures: deque[MesureHorloge] = deque(maxlen=ECHANTILLONS_GARDES)

    def enregistrer_pong(self, t0: float, t1: float, t2: float, t3: float) -> MesureHorloge:
        mesure = mesurer(t0, t1, t2, t3)
        self._mesures.append(mesure)
        return mesure

    @property
    def decalage_ms(self) -> float:
        if not self._mesures:
            return 0.0
        return min(self._mesures, key=lambda m: m.aller_retour_ms).decalage_ms

    @property
    def aller_retour_ms(self) -> float | None:
        if not self._mesures:
            return None
        return min(m.aller_retour_ms for m in self._mesures)

    def maintenant_ms(self) -> int:
        return int(time.time() * 1000 + self.decalage_ms)
