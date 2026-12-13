from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

MAX_ADDRESSES = 5000
KEPT_AFTER_EVICTION = 0.9
MAX_SSIDS = 4


@dataclass(frozen=True, slots=True)
class Observation:
    mac: str
    channel: int | None
    freq_hz: int
    rssi_dbm: float | None
    t: int
    frame_type: str
    ssid: str | None = None


@dataclass
class FicheMac:
    first_t: int
    last_t: int
    frames: int = 0
    frame_types: Counter = field(default_factory=Counter)
    ssids: list[str] = field(default_factory=list)
    channels: set[int] = field(default_factory=set)
    last_rssi_dbm: float | None = None
    max_rssi_dbm: float | None = None

    def absorb(self, observation: Observation) -> None:
        self.last_t = observation.t
        self.frames += 1
        self.frame_types[observation.frame_type] += 1
        if observation.ssid and observation.ssid not in self.ssids and len(self.ssids) < MAX_SSIDS:
            self.ssids.append(observation.ssid)
        if observation.channel:
            self.channels.add(observation.channel)
        if observation.rssi_dbm is not None:
            self.last_rssi_dbm = observation.rssi_dbm
            self.max_rssi_dbm = max(self.max_rssi_dbm if self.max_rssi_dbm is not None else -200.0,
                                    observation.rssi_dbm)


class Annuaire:
    def __init__(self, capacity: int = MAX_ADDRESSES):
        self.capacity = capacity
        self.fiches: dict[str, FicheMac] = {}

    def record(self, observation: Observation) -> None:
        mac = observation.mac.lower()
        fiche = self.fiches.get(mac)
        if fiche is None:
            fiche = self.fiches[mac] = FicheMac(observation.t, observation.t)
            self.evict_if_full()
        fiche.absorb(observation)

    def get(self, mac: str) -> FicheMac | None:
        return self.fiches.get(mac.lower())

    def evict_if_full(self) -> None:
        if len(self.fiches) <= self.capacity:
            return
        kept = int(self.capacity * KEPT_AFTER_EVICTION)
        newest = sorted(self.fiches.items(), key=lambda item: item[1].last_t, reverse=True)[:kept]
        self.fiches = dict(newest)
