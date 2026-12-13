from __future__ import annotations

from dataclasses import dataclass, field

from noeud import protocole
from noeud.drones_wifi import WIFI_SIGNATURE, DroneWifiMatch, channel_to_hz, classify_access_point, vendor_of_mac
from remoteid.dji_wifi import DjiFlightRegInfo
from remoteid.astm import Location, RemoteIdRecord
from remoteid.transports import Frame

DETECTION_PERIOD_MS = 1000
REMOTEID_PERIOD_MS = 500


@dataclass
class Emitter:
    record: RemoteIdRecord = field(default_factory=RemoteIdRecord)
    last_detection_ms: int = -10**12
    last_remoteid_ms: int = -10**12


@dataclass
class FrameCounter:
    window_start: int = -10**12
    count: int = 0
    strongest: float = -200.0


class Agregateur:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.emitters: dict[str, Emitter] = {}
        self.access_points: dict[str, int] = {}
        self.drone_macs: dict[str, DroneWifiMatch] = {}
        self.frame_counters: dict[str, FrameCounter] = {}
        self.dji_emitters: dict[str, int] = {}

    def remote_id_frame(self, frame: Frame, rssi_dbm: float, t: int) -> list[dict]:
        key = frame.mac or "inconnu"
        if frame.mac:
            self.remember_drone(frame.mac, DroneWifiMatch("inconnu", "Remote ID Wi-Fi", "Remote ID", 0.99, WIFI_SIGNATURE))
        emitter = self.emitters.setdefault(key, Emitter())
        emitter.record.absorb_all(frame.messages)
        outgoing = []
        if t - emitter.last_detection_ms >= DETECTION_PERIOD_MS:
            emitter.last_detection_ms = t
            freq_hz, bw_hz = protocole.frequency_of(frame.transport, frame.channel, channel_to_hz)
            outgoing.append(protocole.remoteid_detection(
                self.node_id, t, frame.transport, rssi_dbm, freq_hz, bw_hz, frame.mac, emitter.record.primary_id))
        carries_position = any(isinstance(m, Location) for m in frame.messages)
        if carries_position and emitter.record.location and t - emitter.last_remoteid_ms >= REMOTEID_PERIOD_MS:
            emitter.last_remoteid_ms = t
            outgoing.append(protocole.remoteid(self.node_id, t, emitter.record, frame.transport, rssi_dbm, frame.mac))
        return outgoing

    def access_point(self, bssid: str, ssid: str | None, channel: int | None, rssi_dbm: float, t: int,
                     freq_hz: int | None = None) -> list[dict]:
        match = classify_access_point(ssid, bssid)
        if match is None:
            return []
        self.drone_macs[bssid.lower()] = match
        if t - self.access_points.get(bssid, -10**12) < DETECTION_PERIOD_MS:
            return []
        self.access_points[bssid] = t
        freq = freq_hz or channel_to_hz(channel)
        return [protocole.access_point_detection(self.node_id, t, rssi_dbm, freq, bssid, ssid, match)]

    def remember_drone(self, mac: str, match: DroneWifiMatch) -> None:
        self.drone_macs.setdefault(mac.lower(), match)

    def drone_match(self, mac: str | None) -> DroneWifiMatch | None:
        if not mac:
            return None
        known = self.drone_macs.get(mac.lower())
        if known:
            return known
        vendor = vendor_of_mac(mac)
        return DroneWifiMatch(vendor, "inconnu", f"OUI {mac.lower()[:8]}", 0.6, WIFI_SIGNATURE) if vendor else None

    def wifi_frame(self, mac: str, freq_hz: int, rssi_dbm: float, t: int) -> list[dict]:
        match = self.drone_match(mac)
        if match is None:
            return []
        counter = self.frame_counters.setdefault(mac, FrameCounter())
        counter.count += 1
        counter.strongest = max(counter.strongest, rssi_dbm)
        if t - counter.window_start < DETECTION_PERIOD_MS:
            return []
        message = protocole.wifi_frame_detection(self.node_id, t, counter.strongest, freq_hz, mac, match, counter.count)
        self.frame_counters[mac] = FrameCounter(window_start=t)
        return [message]

    def dji_droneid(self, info: DjiFlightRegInfo, mac: str, freq_hz: int, rssi_dbm: float, t: int) -> list[dict]:
        self.remember_drone(mac, DroneWifiMatch("DJI", "DroneID Wi-Fi", f"DroneID {info.serial}", 0.95, WIFI_SIGNATURE))
        last = self.dji_emitters.get(mac, -10**12)
        if t - last < DETECTION_PERIOD_MS:
            return []
        self.dji_emitters[mac] = t
        return [protocole.dji_droneid_detection(self.node_id, t, rssi_dbm, freq_hz, mac, info.serial),
                protocole.dji_droneid_remoteid(self.node_id, t, rssi_dbm, mac, info)]
