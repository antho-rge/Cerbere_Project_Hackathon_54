from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path

from noeud.drones_wifi import channel_to_hz
from noeud.ieee80211 import ManagementSubtype, build_beacon, build_control, build_data
from noeud.netsh import NetshBss
from noeud.pcap import PcapWriter
from noeud.radiotap import build_radiotap
from noeud.simulation import DroneSimule, offset
from remoteid.dji_wifi import build_dji_element
from remoteid.encode import encode_pack
from remoteid.transports import Transport, build_vendor_element

START_MS = 1_765_530_000_000.0
DURATION_S = 20.0
ANAFI_MAC = "90:03:b7:4a:11:22"
ANAFI_PHONE = "a4:5e:60:01:02:03"
ANAFI_CHANNEL = 149
TELLO_MAC = "60:60:1f:12:34:56"
TELLO_CHANNEL = 6
RID_MAC = "60:60:1f:aa:bb:01"
DJI_MAC = "60:60:1f:ab:cd:ef"
DJI_CHANNEL = 157
HOME_MAC = "3c:90:66:55:44:33"
ANAFI_AZIMUTH_DEG = 120.0
FRONT_BACK_DB = 18.0
BEAMWIDTH_DEG = 60.0
CENTER_LAT = 48.6921
CENTER_LON = 6.1844
VECTORS_PATH = Path(__file__).resolve().parent.parent / "vecteurs" / "vectors.json"


def ssid_element(ssid: str) -> bytes:
    raw = ssid.encode()
    return bytes([0, len(raw)]) + raw


def channel_element(channel: int) -> bytes:
    return bytes([3, 1, channel])


def mhz(channel: int) -> int:
    return channel_to_hz(channel) // 1_000_000


def directive_gain_db(antenna_azimuth_deg: float, target_azimuth_deg: float) -> float:
    difference = (antenna_azimuth_deg - target_azimuth_deg + 180) % 360 - 180
    return max(-FRONT_BACK_DB, -12 * (difference / BEAMWIDTH_DEG) ** 2)


@dataclass
class Trame:
    t_ms: float
    packet: bytes


def build_frames(seed: int = 54) -> list[Trame]:
    rng = random.Random(seed)
    frames: list[Trame] = []
    pilot_lat, pilot_lon = offset(CENTER_LAT, CENTER_LON, -120, 40)
    rid_drone = DroneSimule("1581F5FJD239C00DW22E", RID_MAC, Transport.WIFI_BEACON, pilot_lat, pilot_lon, 150, 90, 80)
    nan_frame = bytes.fromhex(json.loads(VECTORS_PATH.read_text())["wifi_nan_action_frame"])
    dji_lat, dji_lon = offset(CENTER_LAT, CENTER_LON, 300, 200)
    home_lat, home_lon = offset(CENTER_LAT, CENTER_LON, 250, 150)
    steps = int(DURATION_S * 10)
    for step in range(steps):
        t = START_MS + step * 100
        elapsed = step / 10
        frames.append(Trame(t, build_radiotap(
            build_beacon(TELLO_MAC, ssid_element("TELLO-5A1B2C") + channel_element(TELLO_CHANNEL)),
            mhz(TELLO_CHANNEL), round(-62 + rng.gauss(0, 2)))))
        frames.append(Trame(t + 3, build_radiotap(
            build_beacon(HOME_MAC, ssid_element("Livebox-1234") + channel_element(TELLO_CHANNEL)),
            mhz(TELLO_CHANNEL), round(-70 + rng.gauss(0, 2)))))
        frames.append(Trame(t + 7, build_radiotap(
            build_beacon(ANAFI_MAC, ssid_element("ANAFI-G-4A1122") + channel_element(ANAFI_CHANNEL)),
            mhz(ANAFI_CHANNEL), round(-58 + rng.gauss(0, 2)), with_tsft=True)))
        if step % 3 == 0:
            pack = encode_pack(rid_drone.messages(elapsed, int(t / 1000)))
            elements = ssid_element("RID-1581F5FJD239C00D") + channel_element(6) + build_vendor_element(step % 256, pack)
            frames.append(Trame(t + 11, build_radiotap(build_beacon(RID_MAC, elements), mhz(6), round(-66 + rng.gauss(0, 2)))))
        if step % 5 == 0:
            frames.append(Trame(t + 13, build_radiotap(nan_frame, mhz(6), round(-71 + rng.gauss(0, 2)))))
        if step % 2 == 0:
            element = build_dji_element("08QDE6P0012345", dji_lat, dji_lon, home_lat, home_lon, 120, 85, step)
            elements = ssid_element("Mavic-Air-ab12cd") + channel_element(DJI_CHANNEL) + element
            frames.append(Trame(t + 17, build_radiotap(build_beacon(DJI_MAC, elements), mhz(DJI_CHANNEL),
                                                       round(-74 + rng.gauss(0, 2)))))
        antenna_azimuth = 360.0 * elapsed / DURATION_S
        for burst in range(5):
            gain = directive_gain_db(antenna_azimuth + burst * 0.36, ANAFI_AZIMUTH_DEG)
            rssi = round(-52 + gain + rng.gauss(0, 1.5))
            frames.append(Trame(t + 20 + burst * 15, build_radiotap(
                build_data(ANAFI_MAC, ANAFI_PHONE, bytes(rng.randrange(256) for _ in range(64))),
                mhz(ANAFI_CHANNEL), rssi)))
        frames.append(Trame(t + 95, build_radiotap(build_control(11, ANAFI_PHONE, ANAFI_MAC), mhz(ANAFI_CHANNEL),
                                                   round(-52 + directive_gain_db(antenna_azimuth, ANAFI_AZIMUTH_DEG)))))
        frames.append(Trame(t + 96, build_radiotap(build_control(13, ANAFI_MAC, None), mhz(ANAFI_CHANNEL), -60)))
    return sorted(frames, key=lambda frame: frame.t_ms)


def write_pcap(path: Path) -> int:
    frames = build_frames()
    with path.open("wb") as stream:
        writer = PcapWriter(stream)
        for frame in frames:
            writer.write(frame.t_ms, frame.packet)
    return len(frames)


EXAMPLE_NETWORKS = [
    NetshBss("TELLO-5A1B2C", TELLO_MAC, 76, 6, 2.4, "802.11n"),
    NetshBss("ANAFI-G-4A1122", ANAFI_MAC, 64, 149, 5.0, "802.11ac"),
    NetshBss("Livebox-1234", HOME_MAC, 88, 11, 2.4, "802.11ax"),
    NetshBss("Livebox-1234", "3c:90:66:55:44:34", 70, 36, 5.0, "802.11ax"),
    NetshBss(None, "60:60:1f:77:88:99", 40, 1, 2.4, "802.11n"),
]

LABELS = {
    "fr": {
        "interface": "Nom de l'interface", "visible": "Il existe actuellement {n} réseaux visibles.",
        "network_type": "Type de réseau", "authentication": "Authentification", "encryption": "Chiffrement",
        "radio": "Type de radio", "band": "Bande", "channel": "Canal", "basic": "Taux de base (Mbits/s)",
        "other": "Autres taux (Mbits/s)", "open": "Ouvert", "none": "Aucun", "wpa2": "WPA2 - Personnel",
        "percent": "{p} %", "decimal": ",",
    },
    "en": {
        "interface": "Interface name", "visible": "There are {n} networks currently visible.",
        "network_type": "Network type", "authentication": "Authentication", "encryption": "Encryption",
        "radio": "Radio type", "band": "Band", "channel": "Channel", "basic": "Basic rates (Mbps)",
        "other": "Other rates (Mbps)", "open": "Open", "none": "None", "wpa2": "WPA2-Personal",
        "percent": "{p}%", "decimal": ".",
    },
}


def render_netsh(networks: list[NetshBss], language: str) -> str:
    labels = LABELS[language]
    groups: dict[str | None, list[NetshBss]] = {}
    for network in networks:
        groups.setdefault(network.ssid, []).append(network)
    lines = [f"{labels['interface']} : Wi-Fi", labels["visible"].format(n=len(groups)), ""]
    for index, (ssid, members) in enumerate(groups.items(), start=1):
        is_open = bool(ssid and ssid.startswith(("TELLO", "ANAFI")))
        lines += [
            f"SSID {index} : {ssid or ''}",
            f"    {labels['network_type']:<24}: Infrastructure",
            f"    {labels['authentication']:<24}: {labels['open'] if is_open else labels['wpa2']}",
            f"    {labels['encryption']:<24}: {labels['none'] if is_open else 'CCMP'}",
        ]
        for number, network in enumerate(members, start=1):
            band = f"{network.band_ghz:g}".replace(".", labels["decimal"])
            lines += [
                f"    BSSID {number:<18}: {network.bssid}",
                f"         {'Signal':<19}: {labels['percent'].format(p=network.signal_percent)}",
                f"         {labels['radio']:<19}: {network.radio}",
                f"         {labels['band']:<19}: {band} GHz",
                f"         {labels['channel']:<19}: {network.channel}",
                f"         {labels['basic']:<19}: 1 2 5.5 11",
                f"         {labels['other']:<19}: 6 9 12 18 24 36 48 54",
            ]
        lines.append("")
    return "\r\n".join(lines) + "\r\n"


def write_netsh(path: Path, language: str, rounds: int = 3) -> None:
    text = ""
    for round_index in range(rounds):
        varied = [NetshBss(n.ssid, n.bssid, max(1, n.signal_percent - 4 * round_index), n.channel, n.band_ghz, n.radio)
                  for n in EXAMPLE_NETWORKS]
        text += render_netsh(varied, language)
    path.write_bytes(text.encode("utf-8"))


def write_examples(folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    pcap_path = folder / "exemple_moniteur.pcap"
    write_pcap(pcap_path)
    written = [pcap_path]
    for language in ("fr", "en"):
        path = folder / f"exemple_netsh_{language}.txt"
        write_netsh(path, language)
        written.append(path)
    return written
