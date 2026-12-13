from __future__ import annotations

from dataclasses import dataclass, field, replace

from noeud.agregateur import Agregateur
from noeud.annuaire import Observation
from noeud.drones_wifi import hz_to_channel
from noeud.ieee80211 import FrameHeader, FrameKind, ManagementSubtype, beacon_elements, parse_header
from noeud.pcap import LINKTYPE_IEEE802_11, LINKTYPE_RADIOTAP
from noeud.pisteur import Pisteur
from noeud.radiotap import RadiotapError, RadiotapPacket, parse_radiotap
from remoteid.astm import DecodeError
from remoteid.dji_wifi import find_dji_droneid
from remoteid.transports import SSID_IE, decode_information_elements, decode_wifi_frame, iter_information_elements

UNKNOWN_RSSI_DBM = -100.0
DEFAULT_FREQ_HZ = 2_437_000_000
PROBE_REQUEST_SUBTYPE = 4
MANAGEMENT_TYPE_NAMES = {
    ManagementSubtype.BEACON: "balise",
    ManagementSubtype.PROBE_RESPONSE: "reponse-sonde",
    PROBE_REQUEST_SUBTYPE: "sonde",
    ManagementSubtype.ACTION: "action",
}
KIND_NAMES = {FrameKind.CONTROL: "controle", FrameKind.DATA: "donnees"}


def frame_type_of(header: FrameHeader) -> str:
    if header.kind == FrameKind.MANAGEMENT:
        return MANAGEMENT_TYPE_NAMES.get(header.subtype, "gestion")
    return KIND_NAMES.get(header.kind, "autre")


@dataclass
class Statistiques:
    packets: int = 0
    unreadable: int = 0
    bad_fcs: int = 0
    beacons: int = 0
    drone_frames: int = 0
    by_channel: dict[int, int] = field(default_factory=dict)

    def summary(self) -> str:
        channels = ", ".join(f"{channel}:{count}" for channel, count in sorted(self.by_channel.items()))
        return (f"{self.packets} trames, {self.beacons} balises, {self.drone_frames} trames de drones, "
                f"{self.unreadable} illisibles, {self.bad_fcs} FCS faux, par canal [{channels}]")


class AnalyseurTrames:
    def __init__(self, agregateur: Agregateur, pisteur: Pisteur):
        self.agregateur = agregateur
        self.pisteur = pisteur
        self.statistiques = Statistiques()
        self.fallback_freq_hz = DEFAULT_FREQ_HZ
        self.observers: list = []

    def handle_packet(self, data: bytes, linktype: int, t: int) -> list[dict]:
        self.statistiques.packets += 1
        try:
            packet = unwrap(data, linktype, self.fallback_freq_hz)
        except RadiotapError:
            self.statistiques.unreadable += 1
            return []
        if packet.is_fcs_bad:
            self.statistiques.bad_fcs += 1
            return []
        header = parse_header(packet.frame)
        if header is None:
            self.statistiques.unreadable += 1
            return []
        freq_hz = packet.freq_mhz * 1_000_000 if packet.freq_mhz else self.fallback_freq_hz
        channel = hz_to_channel(freq_hz)
        if channel:
            self.statistiques.by_channel[channel] = self.statistiques.by_channel.get(channel, 0) + 1
        rssi = packet.rssi_dbm if packet.rssi_dbm is not None else UNKNOWN_RSSI_DBM
        self.notify(header, packet.frame, channel, freq_hz, packet.rssi_dbm, t)
        try:
            outgoing = self.decode_payload(packet.frame, header, channel, freq_hz, rssi, t)
        except (DecodeError, ValueError, IndexError):
            outgoing = []
        return outgoing + self.track_transmitter(header, freq_hz, rssi, t)

    def notify(self, header: FrameHeader, frame: bytes, channel: int | None, freq_hz: int, rssi: float | None,
               t: int) -> None:
        if header.transmitter is None or not self.observers:
            return
        ssid = ssid_of(beacon_elements(frame)) if header.carries_beacon_elements else None
        observation = Observation(header.transmitter, channel, freq_hz, rssi, t, frame_type_of(header), ssid)
        for observer in self.observers:
            observer(observation)

    def decode_payload(self, frame: bytes, header: FrameHeader, channel: int | None, freq_hz: int, rssi: float,
                       t: int) -> list[dict]:
        if header.carries_beacon_elements:
            self.statistiques.beacons += 1
            return self.beacon(beacon_elements(frame), header.transmitter, channel, freq_hz, rssi, t)
        if header.is_action:
            remote = decode_wifi_frame(frame)
            if remote is not None:
                return self.agregateur.remote_id_frame(replace(remote, channel=channel), rssi, t)
        return []

    def beacon(self, elements: bytes, transmitter: str, channel: int | None, freq_hz: int, rssi: float,
               t: int) -> list[dict]:
        outgoing = []
        remote = decode_information_elements(elements, transmitter)
        if remote is not None:
            outgoing += self.agregateur.remote_id_frame(replace(remote, channel=channel), rssi, t)
        dji = find_dji_droneid(elements)
        if dji is not None:
            outgoing += self.agregateur.dji_droneid(dji, transmitter, freq_hz, rssi, t)
        outgoing += self.agregateur.access_point(transmitter, ssid_of(elements), channel, rssi, t, freq_hz)
        return outgoing

    def track_transmitter(self, header: FrameHeader, freq_hz: int, rssi: float, t: int) -> list[dict]:
        mac = header.transmitter
        if mac is None:
            return []
        is_drone = self.agregateur.drone_match(mac) is not None
        if rssi > UNKNOWN_RSSI_DBM and (is_drone or self.pisteur.is_followed(mac)):
            self.pisteur.observe(mac, freq_hz, rssi, t)
        if not is_drone:
            return []
        self.statistiques.drone_frames += 1
        return self.agregateur.wifi_frame(mac, freq_hz, rssi, t)

    def channel_of_target(self, mac: str | None) -> int | None:
        history = self.pisteur.histories.get(mac or "")
        return hz_to_channel(history.freq_hz) if history else None


def ssid_of(elements: bytes) -> str | None:
    for element_id, body in iter_information_elements(elements):
        if element_id == SSID_IE:
            text = body.decode("utf-8", errors="replace").strip("\0")
            return text or None
    return None


def unwrap(data: bytes, linktype: int, fallback_freq_hz: int) -> RadiotapPacket:
    if linktype == LINKTYPE_RADIOTAP:
        return parse_radiotap(data)
    if linktype == LINKTYPE_IEEE802_11:
        return RadiotapPacket(data, round(fallback_freq_hz / 1_000_000), None, None, False)
    raise RadiotapError(f"type de lien {linktype} non géré (attendu 127 radiotap ou 105)")
