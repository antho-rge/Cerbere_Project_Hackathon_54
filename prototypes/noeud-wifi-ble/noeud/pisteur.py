from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from statistics import median

NOISE_FLOOR_DBM = -97.0
BIN_MS = 100
FLUSH_MS = 500
HOLD_MS = 300
MEMORY_MS = 5000
CHOICE_WINDOW_MS = 2000
WIFI_BANDS_MHZ = ((2400, 2500), (5150, 5725), (5725, 5875), (5925, 7125))


def wifi_band_of(freq_hz: int | None) -> tuple[int, int] | None:
    if not freq_hz:
        return None
    mhz = freq_hz / 1_000_000
    return next((band for band in WIFI_BANDS_MHZ if band[0] <= mhz < band[1]), None)


@dataclass
class MacHistory:
    freq_hz: int
    samples: deque = field(default_factory=deque)

    def add(self, t: int, rssi_dbm: float, freq_hz: int, memory_ms: int) -> None:
        self.freq_hz = freq_hz or self.freq_hz
        self.samples.append((t, rssi_dbm))
        while self.samples and t - self.samples[0][0] > memory_ms:
            self.samples.popleft()

    def recent(self, since: int) -> list[float]:
        return [rssi for t, rssi in self.samples if t >= since]


@dataclass(frozen=True)
class AmplitudeRequest:
    center_hz: int | None
    span_hz: int
    mac: str | None = None


class Pisteur:
    def __init__(self, node_id: str, forced_target: str | None = None, bin_ms: int = BIN_MS, flush_ms: int = FLUSH_MS,
                 noise_floor_dbm: float = NOISE_FLOOR_DBM):
        self.node_id = node_id
        self.forced_target = forced_target.lower() if forced_target else None
        self.bin_ms = bin_ms
        self.flush_ms = flush_ms
        self.noise_floor_dbm = noise_floor_dbm
        self.histories: dict[str, MacHistory] = {}
        self.window_start: int | None = None
        self.last_target: str | None = None
        self.requested_mac: str | None = None

    def observe(self, mac: str, freq_hz: int, rssi_dbm: float, t: int) -> None:
        history = self.histories.setdefault(mac.lower(), MacHistory(freq_hz))
        history.add(t, rssi_dbm, freq_hz, MEMORY_MS)

    def is_followed(self, mac: str) -> bool:
        return mac.lower() in (self.forced_target, self.requested_mac)

    def target(self, request: AmplitudeRequest | None, t: int) -> str | None:
        self.requested_mac = request.mac.lower() if request and request.mac else None
        if self.forced_target:
            return self.forced_target
        if self.requested_mac:
            return self.requested_mac
        wanted_band = wifi_band_of(request.center_hz) if request else None
        candidates = []
        for mac, history in self.histories.items():
            recent = history.recent(t - CHOICE_WINDOW_MS)
            if recent and (wanted_band is None or wifi_band_of(history.freq_hz) == wanted_band):
                candidates.append((median(recent), mac))
        return max(candidates)[1] if candidates else None

    def flush(self, request: AmplitudeRequest | None, t: int) -> list[dict]:
        if request is None and not self.forced_target:
            self.window_start = None
            return []
        if self.window_start is None:
            self.window_start = t
            return []
        if t - self.window_start < self.flush_ms:
            return []
        mac = self.target(request, t)
        start = self.window_start
        end = start + (t - start) // self.bin_ms * self.bin_ms
        self.window_start = end
        if mac is None:
            return []
        self.last_target = mac
        history = self.histories.get(mac)
        freq_hz = (request.center_hz if request and request.center_hz else None) or (history.freq_hz if history else 0)
        return [{
            "type": "amplitude",
            "nodeId": self.node_id,
            "t0": start,
            "dtMs": self.bin_ms,
            "freqHz": freq_hz,
            "bwHz": request.span_hz if request and request.span_hz else 20_000_000,
            "samplesDb": self.binned(history, start, end),
            "noiseFloorDb": self.noise_floor_dbm,
            "mac": mac,
            "source": "wifi-frame",
        }]

    def binned(self, history: MacHistory | None, start: int, end: int) -> list[float]:
        samples = list(history.samples) if history else []
        values = []
        held: tuple[int, float] | None = next(((t, r) for t, r in reversed(samples) if t < start), None)
        for bin_start in range(start, end - self.bin_ms + 1, self.bin_ms):
            inside = [rssi for t, rssi in samples if bin_start <= t < bin_start + self.bin_ms]
            if inside:
                held = (bin_start + self.bin_ms, max(inside))
                values.append(round(max(inside), 1))
            elif held and bin_start - held[0] <= HOLD_MS:
                values.append(round(held[1], 1))
            else:
                values.append(self.noise_floor_dbm)
        return values
