from __future__ import annotations

import re
from dataclasses import dataclass

WIFI_SIGNATURE = "wifi"


@dataclass(frozen=True)
class DroneWifiMatch:
    vendor: str
    model: str
    reason: str
    confidence: float
    signature: str


SSID_PATTERNS = [
    (re.compile(r"^RID-[0-9A-Z]{8,20}$"), "inconnu", "Remote ID (SSID RID-<série>)", 0.9),
    (re.compile(r"^TELLO-[0-9A-F]{6}$", re.I), "Ryze/DJI", "Tello", 0.95),
    (re.compile(r"^ANAFI", re.I), "Parrot", "Anafi", 0.9),
    (re.compile(r"^(Bebop|BebopDrone|Disco|SkyController)", re.I), "Parrot", "Bebop/Disco", 0.9),
    (re.compile(r"^(Spark|Mavic[-_ ]?(Air|Pro)|Mini[-_ ]?SE|Phantom)[-_ ]", re.I), "DJI", "DJI Wi-Fi", 0.85),
    (re.compile(r"^(DJI|dji)[-_ ]"), "DJI", "DJI", 0.7),
    (re.compile(r"(drone|fpv|uav|quadcopter|wifi[-_ ]?uav)", re.I), "générique", "drone jouet Wi-Fi", 0.5),
]

OUI_VENDORS = {
    "00:12:1c": "Parrot",
    "00:26:7e": "Parrot",
    "90:03:b7": "Parrot",
    "90:3a:e6": "Parrot",
    "a0:14:3d": "Parrot",
    "04:a8:5a": "DJI",
    "0c:9a:e6": "DJI",
    "34:d2:62": "DJI",
    "48:1c:b9": "DJI",
    "4c:43:f6": "DJI",
    "58:b8:58": "DJI",
    "60:60:1f": "DJI",
    "88:29:85": "DJI",
    "8c:58:23": "DJI",
    "e4:7a:2c": "DJI",
    "38:1d:14": "Skydio",
}

OUI28_VENDORS = {
    "e0:b6:f5:8": "Yuneec",
    "ec:5b:cd:e": "Autel",
    "18:d7:93:6": "Autel",
}


def vendor_of_mac(mac: str | None) -> str | None:
    normalized = (mac or "").lower().replace("-", ":")
    return OUI_VENDORS.get(normalized[:8]) or OUI28_VENDORS.get(normalized[:10])


def classify_access_point(ssid: str | None, bssid: str | None) -> DroneWifiMatch | None:
    by_oui = vendor_of_mac(bssid)
    for pattern, vendor, model, confidence in SSID_PATTERNS:
        if ssid and pattern.search(ssid):
            boost = 0.05 if by_oui else 0.0
            return DroneWifiMatch(vendor, model, f"SSID {ssid}", min(0.99, confidence + boost), WIFI_SIGNATURE)
    if by_oui:
        return DroneWifiMatch(by_oui, "inconnu", f"OUI {(bssid or '').lower()[:8]}", 0.6, WIFI_SIGNATURE)
    return None


def channel_to_hz(channel: int | None, band_ghz: float | None = None) -> int:
    if not channel:
        return 2437000000
    if band_ghz is not None and band_ghz >= 5.9:
        return (5950 + 5 * channel) * 1_000_000
    if channel == 14:
        return 2484000000
    if channel < 14:
        return (2407 + 5 * channel) * 1_000_000
    return (5000 + 5 * channel) * 1_000_000


def hz_to_channel(freq_hz: int | None) -> int | None:
    if not freq_hz:
        return None
    mhz = round(freq_hz / 1_000_000)
    if mhz == 2484:
        return 14
    if 2412 <= mhz <= 2472:
        return (mhz - 2407) // 5
    if 5000 < mhz < 5900:
        return (mhz - 5000) // 5
    if 5950 < mhz <= 7125:
        return (mhz - 5950) // 5
    return None
