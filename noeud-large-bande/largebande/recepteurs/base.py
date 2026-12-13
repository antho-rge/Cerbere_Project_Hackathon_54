from __future__ import annotations

from abc import ABC, abstractmethod

from largebande.mesures import Balayage, BlocIq, Capacites

Plages = tuple[tuple[float, float], ...]


class IqIndisponible(RuntimeError):
    pass


class Recepteur(ABC):
    capacites: Capacites

    @abstractmethod
    def balayer(self, plages: Plages) -> Balayage: ...

    def capturer_iq(self, centre_hz: float, debit_hz: float, nombre: int) -> BlocIq:
        raise IqIndisponible(f"{self.capacites.nom_sdr} ne fournit pas d'I/Q")

    def fermer(self) -> None:
        return None
