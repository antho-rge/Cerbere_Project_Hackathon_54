from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from statistics import median
from typing import Protocol

from noeud.agregateur import Agregateur
from noeud.annuaire import Annuaire, Observation
from noeud.drones_wifi import hz_to_channel, vendor_of_mac
from noeud.pisteur import Pisteur
from noeud.sauts import PlanDeSauts, channels_between

LOCK_CHANNEL = "lockChannel"
FOLLOW_MAC = "followMac"
WATCH_BAND = "watchBand"
IDENTIFY = "identify"

DEFAULT_DURATION_MS = 30_000
MAX_DURATION_MS = 600_000
PROGRESS_PERIOD_MS = 1000
REMEMBERED_ORDER_IDS = 500
RADIO = "radio"
TARGET = "cible"
MAC_PATTERN = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")
LOCALLY_ADMINISTERED_BIT = 0x02


class RefusOrdre(Exception):
    pass


def order_status(order_id: str, node_id: str, status: str, progress: float | None = None,
                 result: dict | None = None, reason: str | None = None) -> dict:
    return {"type": "orderStatus", "orderId": order_id, "nodeId": node_id, "status": status,
            "progress": progress, "result": result, "reason": reason}


@dataclass
class Contexte:
    node_id: str
    agregateur: Agregateur
    annuaire: Annuaire = field(default_factory=Annuaire)
    radio: PlanDeSauts | None = None
    pisteur: Pisteur | None = None
    track_macs: dict[str, str] = field(default_factory=dict)


class Ordre(Protocol):
    resources: frozenset[str]
    duration_ms: int

    def start(self, contexte: Contexte) -> None: ...

    def observe(self, observation: Observation) -> None: ...

    def failure(self, contexte: Contexte) -> str | None: ...

    def summary(self, contexte: Contexte, t: int) -> dict: ...

    def stop(self, contexte: Contexte) -> None: ...


def duration_of(params: dict, default_ms: int = DEFAULT_DURATION_MS) -> int:
    value = params.get("durationMs")
    duration = default_ms if value is None else value
    if not isinstance(duration, (int, float)) or duration < 0 or duration > MAX_DURATION_MS:
        raise RefusOrdre(f"durationMs doit être entre 0 et {MAX_DURATION_MS}")
    return int(duration)


def mac_of(params: dict, contexte: Contexte) -> str:
    mac = params.get("mac")
    if not mac and params.get("trackId"):
        mac = contexte.track_macs.get(params["trackId"])
        if not mac:
            raise RefusOrdre(f"piste {params['trackId']} inconnue du nœud : passez params.mac")
    if not isinstance(mac, str) or not MAC_PATTERN.match(mac.lower().replace("-", ":")):
        raise RefusOrdre("params.mac manquant ou mal formé (aa:bb:cc:dd:ee:ff)")
    return mac.lower().replace("-", ":")


def rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


@dataclass
class ChannelTally:
    frames: int = 0
    strongest_dbm: float | None = None
    transmitters: set[str] = field(default_factory=set)

    def add(self, observation: Observation) -> None:
        self.frames += 1
        self.transmitters.add(observation.mac)
        if observation.rssi_dbm is not None:
            self.strongest_dbm = max(self.strongest_dbm if self.strongest_dbm is not None else -200.0,
                                     observation.rssi_dbm)


class LockChannel:
    resources = frozenset({RADIO})

    def __init__(self, channel: int, duration_ms: int):
        self.channel = channel
        self.duration_ms = duration_ms
        self.tally = ChannelTally()

    @classmethod
    def from_params(cls, params: dict, contexte: Contexte) -> LockChannel:
        if contexte.radio is None:
            raise RefusOrdre("ce mode ne commande pas la radio")
        channel = hz_to_channel(params.get("freqHz"))
        if channel is None:
            raise RefusOrdre("params.freqHz ne correspond à aucun canal Wi-Fi")
        return cls(channel, duration_of(params))

    def start(self, contexte: Contexte) -> None:
        contexte.radio.override_with((self.channel,))

    def observe(self, observation: Observation) -> None:
        if observation.channel == self.channel:
            self.tally.add(observation)

    def failure(self, contexte: Contexte) -> str | None:
        if self.channel in contexte.radio.refused:
            return f"canal {self.channel} refusé par iw (régulation ?)"
        return None

    def summary(self, contexte: Contexte, t: int) -> dict:
        return {"canal": self.channel, "trames": self.tally.frames, "emetteurs": len(self.tally.transmitters),
                "niveauMaxDbm": rounded(self.tally.strongest_dbm)}

    def stop(self, contexte: Contexte) -> None:
        contexte.radio.clear_override()


class FollowMac:
    resources = frozenset({TARGET})

    def __init__(self, mac: str, duration_ms: int):
        self.mac = mac
        self.duration_ms = duration_ms
        self.levels: list[float] = []
        self.frames = 0
        self.channels: set[int] = set()
        self.previous_target: str | None = None

    @classmethod
    def from_params(cls, params: dict, contexte: Contexte) -> FollowMac:
        return cls(mac_of(params, contexte), duration_of(params))

    def start(self, contexte: Contexte) -> None:
        if contexte.pisteur:
            self.previous_target = contexte.pisteur.forced_target
            contexte.pisteur.forced_target = self.mac

    def observe(self, observation: Observation) -> None:
        if observation.mac.lower() != self.mac:
            return
        self.frames += 1
        if observation.channel:
            self.channels.add(observation.channel)
        if observation.rssi_dbm is not None:
            self.levels.append(observation.rssi_dbm)

    def failure(self, contexte: Contexte) -> str | None:
        return None

    def summary(self, contexte: Contexte, t: int) -> dict:
        return {"mac": self.mac, "trames": self.frames,
                "niveauMedianDbm": rounded(median(self.levels)) if self.levels else None,
                "niveauMaxDbm": rounded(max(self.levels)) if self.levels else None,
                "canaux": ",".join(str(channel) for channel in sorted(self.channels)) or None}

    def stop(self, contexte: Contexte) -> None:
        if contexte.pisteur and contexte.pisteur.forced_target == self.mac:
            contexte.pisteur.forced_target = self.previous_target


class WatchBand:
    resources = frozenset({RADIO})

    def __init__(self, channels: tuple[int, ...], duration_ms: int):
        self.channels = channels
        self.duration_ms = duration_ms
        self.tallies: dict[int, ChannelTally] = {}

    @classmethod
    def from_params(cls, params: dict, contexte: Contexte) -> WatchBand:
        low, high = params.get("lowHz"), params.get("highHz")
        if not isinstance(low, (int, float)) or not isinstance(high, (int, float)) or low >= high:
            raise RefusOrdre("params.lowHz et params.highHz requis, lowHz < highHz")
        channels = channels_between(int(low), int(high))
        if not channels:
            raise RefusOrdre("aucun canal Wi-Fi dans cette bande")
        return cls(channels, duration_of(params, DEFAULT_DURATION_MS // 2))

    def start(self, contexte: Contexte) -> None:
        if contexte.radio:
            contexte.radio.override_with(self.channels)

    def observe(self, observation: Observation) -> None:
        if observation.channel in self.channels:
            self.tallies.setdefault(observation.channel, ChannelTally()).add(observation)

    def failure(self, contexte: Contexte) -> str | None:
        if contexte.radio and contexte.radio.refused.issuperset(self.channels):
            return "tous les canaux de la bande sont refusés par iw"
        return None

    def summary(self, contexte: Contexte, t: int) -> dict:
        occupied = sorted(self.tallies)
        levels = " ".join(f"{channel}:{rounded(self.tallies[channel].strongest_dbm)}" for channel in occupied)
        return {"canauxParcourus": ",".join(str(channel) for channel in self.channels),
                "canauxOccupes": ",".join(str(channel) for channel in occupied),
                "niveauxDbm": levels,
                "trames": sum(tally.frames for tally in self.tallies.values()),
                "emetteurs": len(set().union(*(tally.transmitters for tally in self.tallies.values())))}

    def stop(self, contexte: Contexte) -> None:
        if contexte.radio:
            contexte.radio.clear_override()


class Identify:
    resources = frozenset()

    def __init__(self, mac: str, duration_ms: int):
        self.mac = mac
        self.duration_ms = duration_ms

    @classmethod
    def from_params(cls, params: dict, contexte: Contexte) -> Identify:
        return cls(mac_of(params, contexte), duration_of(params, 0))

    def start(self, contexte: Contexte) -> None:
        return None

    def observe(self, observation: Observation) -> None:
        return None

    def failure(self, contexte: Contexte) -> str | None:
        return None

    def summary(self, contexte: Contexte, t: int) -> dict:
        return identify_mac(self.mac, contexte, t)

    def stop(self, contexte: Contexte) -> None:
        return None


def identify_mac(mac: str, contexte: Contexte, t: int) -> dict:
    fiche = contexte.annuaire.get(mac)
    match = contexte.agregateur.drone_match(mac)
    emitter = contexte.agregateur.emitters.get(mac) or contexte.agregateur.emitters.get(mac.upper())
    record = emitter.record if emitter else None
    result = {
        "mac": mac,
        "connue": fiche is not None or emitter is not None,
        "adresseAleatoire": bool(int(mac[:2], 16) & LOCALLY_ADMINISTERED_BIT),
        "oui": vendor_of_mac(mac),
        "constructeur": match.vendor if match else None,
        "modele": match.model if match else None,
        "raison": match.reason if match else None,
        "uasId": record.primary_id if record else None,
        "positionAnnoncee": bool(record and record.location),
        "operateur": record.operator_id.operator_id if record and record.operator_id else None,
    }
    if fiche:
        result |= {
            "trames": fiche.frames,
            "types": " ".join(f"{kind}:{count}" for kind, count in fiche.frame_types.most_common()),
            "ssid": ",".join(fiche.ssids) or None,
            "canaux": ",".join(str(channel) for channel in sorted(fiche.channels)),
            "dernierNiveauDbm": rounded(fiche.last_rssi_dbm),
            "niveauMaxDbm": rounded(fiche.max_rssi_dbm),
            "vuIlYaS": round((t - fiche.last_t) / 1000, 1),
        }
    return result


ORDER_TYPES = {LOCK_CHANNEL: LockChannel, FOLLOW_MAC: FollowMac, WATCH_BAND: WatchBand, IDENTIFY: Identify}


@dataclass
class EnCours:
    order_id: str
    ordre: Ordre
    started_t: int
    last_progress_t: int

    def progress(self, t: int) -> float:
        if self.ordre.duration_ms <= 0:
            return 1.0
        return round(min(1.0, (t - self.started_t) / self.ordre.duration_ms), 2)

    def is_over(self, t: int) -> bool:
        return t - self.started_t >= self.ordre.duration_ms


class Executant:
    def __init__(self, contexte: Contexte, supported: tuple[str, ...]):
        self.contexte = contexte
        self.supported = supported
        self.running: dict[str, EnCours] = {}
        self.seen_ids: deque[str] = deque(maxlen=REMEMBERED_ORDER_IDS)

    def status(self, order_id: str, status: str, **fields) -> dict:
        return order_status(order_id, self.contexte.node_id, status, **fields)

    def receive(self, message: dict, t: int) -> list[dict]:
        order_id = message.get("orderId")
        if not order_id or order_id in self.seen_ids:
            return []
        self.seen_ids.append(order_id)
        try:
            ordre = self.build(message.get("order"), message.get("params") or {})
        except RefusOrdre as refusal:
            return [self.status(order_id, "refused", reason=str(refusal))]
        ordre.start(self.contexte)
        running = EnCours(order_id, ordre, t, t)
        self.running[order_id] = running
        return [self.status(order_id, "accepted"), self.status(order_id, "running", progress=0.0)] + self.tick(t)

    def build(self, kind: str | None, params: dict) -> Ordre:
        if kind not in self.supported or kind not in ORDER_TYPES:
            raise RefusOrdre(f"ordre {kind} non pris en charge par ce nœud")
        ordre = ORDER_TYPES[kind].from_params(params, self.contexte)
        busy = next((other for other in self.running.values() if other.ordre.resources & ordre.resources), None)
        if busy:
            raise RefusOrdre(f"déjà occupé par l'ordre {busy.order_id}")
        return ordre

    def observe(self, observation: Observation) -> None:
        self.contexte.annuaire.record(observation)
        for running in self.running.values():
            running.ordre.observe(observation)

    def remember_task(self, task: dict) -> None:
        if task.get("trackId") and task.get("mac"):
            self.contexte.track_macs[task["trackId"]] = task["mac"].lower()

    def tick(self, t: int) -> list[dict]:
        outgoing = []
        for order_id, running in list(self.running.items()):
            failure = running.ordre.failure(self.contexte)
            if failure:
                outgoing.append(self.finish(order_id, "failed", reason=failure))
            elif running.is_over(t):
                outgoing.append(self.finish(order_id, "done", progress=1.0,
                                            result=running.ordre.summary(self.contexte, t)))
            elif t - running.last_progress_t >= PROGRESS_PERIOD_MS:
                running.last_progress_t = t
                outgoing.append(self.status(order_id, "running", progress=running.progress(t),
                                            result=running.ordre.summary(self.contexte, t)))
        return outgoing

    def finish(self, order_id: str, status: str, **fields) -> dict:
        running = self.running.pop(order_id)
        running.ordre.stop(self.contexte)
        return self.status(order_id, status, **fields)

    def stop_all(self) -> list[dict]:
        return [self.finish(order_id, "failed", reason="nœud arrêté") for order_id in list(self.running)]
