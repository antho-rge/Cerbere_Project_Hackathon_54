from __future__ import annotations

from dataclasses import dataclass, field

from noeud.drones_wifi import channel_to_hz

SOCIAL_CHANNEL = 6
DEFAULT_2G = (1, 11)
DEFAULT_5G = (149, 153, 157, 161, 165, 36, 40, 44, 48)
DWELL_MS = 250
SOCIAL_DWELL_MS = 400
LOCKED_SOCIAL_EVERY = 8
CHANNELS_24 = tuple(range(1, 14))
CHANNELS_5 = tuple(range(36, 65, 4)) + tuple(range(100, 145, 4)) + tuple(range(149, 166, 4))


@dataclass(frozen=True)
class Hop:
    channel: int
    dwell_ms: int


def build_cycle(channels_2g: tuple[int, ...] = DEFAULT_2G, channels_5g: tuple[int, ...] = DEFAULT_5G,
                dwell_ms: int = DWELL_MS, social_dwell_ms: int = SOCIAL_DWELL_MS) -> list[Hop]:
    others = [channel for channel in channels_2g + channels_5g if channel != SOCIAL_CHANNEL]
    cycle: list[Hop] = []
    for index, channel in enumerate(others):
        if index % 2 == 0:
            cycle.append(Hop(SOCIAL_CHANNEL, social_dwell_ms))
        cycle.append(Hop(channel, dwell_ms))
    return cycle or [Hop(SOCIAL_CHANNEL, social_dwell_ms)]


@dataclass
class PlanDeSauts:
    cycle: list[Hop] = field(default_factory=build_cycle)
    locked_channel: int | None = None
    position: int = 0
    locked_count: int = 0
    override: tuple[int, ...] | None = None
    override_position: int = 0
    refused: set[int] = field(default_factory=set)

    def override_with(self, channels: tuple[int, ...]) -> None:
        self.override = channels
        self.override_position = 0

    def clear_override(self) -> None:
        self.override = None

    def lock(self, channel: int | None) -> None:
        if channel != self.locked_channel:
            self.locked_count = 0
        self.locked_channel = channel

    def next_hop(self) -> Hop:
        if self.override:
            channel = self.override[self.override_position % len(self.override)]
            self.override_position += 1
            return Hop(channel, DWELL_MS)
        if self.locked_channel is not None:
            self.locked_count += 1
            if self.locked_channel != SOCIAL_CHANNEL and self.locked_count % LOCKED_SOCIAL_EVERY == 0:
                return Hop(SOCIAL_CHANNEL, DWELL_MS)
            return Hop(self.locked_channel, SOCIAL_DWELL_MS)
        hop = self.cycle[self.position % len(self.cycle)]
        self.position += 1
        return hop

    @property
    def channels(self) -> list[int]:
        return sorted({hop.channel for hop in self.cycle})


def parse_channels(text: str | None) -> tuple[int, ...] | None:
    if not text:
        return None
    return tuple(int(part) for part in text.replace(";", ",").split(",") if part.strip())


def channels_between(low_hz: int, high_hz: int) -> tuple[int, ...]:
    return tuple(channel for channel in CHANNELS_24 + CHANNELS_5 if low_hz <= channel_to_hz(channel) <= high_hz)
