from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

from noeud.drones_wifi import channel_to_hz

NETSH_COMMAND = ["netsh", "wlan", "show", "networks", "mode=bssid"]
FIELD_LINE = re.compile(r"^\s*(?P<key>[^:]+?)\s*:\s?(?P<value>.*?)\s*$")
NUMBERED_KEY = re.compile(r"^(?P<name>SSID|BSSID)\s+\d+$", re.I)
PERCENT = re.compile(r"(\d{1,3})\s*%")
INTEGER = re.compile(r"\d+")
BAND_VALUE = re.compile(r"(\d+(?:[.,]\d+)?)\s*GHz", re.I)
MAC_ADDRESS = re.compile(r"^([0-9a-f]{2}[:-]){5}[0-9a-f]{2}$", re.I)
INTERFACE_HEADER = re.compile(r"^\s*(Interface name|Nom de l.interface|Schnittstellenname|Nombre de interfaz)\s*:", re.I | re.M)

SIGNAL_KEYS = {"signal", "señal", "segnale", "sinal"}
CHANNEL_KEYS = {"channel", "canal", "kanal", "canale"}
BAND_KEYS = {"band", "bande", "banda", "frequenzband"}
RADIO_KEYS = {"radio type", "type de radio", "funktyp", "tipo de radio", "tipo di radio"}
CONSOLE_ENCODINGS = ("utf-8", "oem", "cp850", "cp437", "cp1252")


@dataclass(frozen=True)
class NetshBss:
    ssid: str | None
    bssid: str
    signal_percent: int
    channel: int | None
    band_ghz: float | None
    radio: str | None

    @property
    def rssi_dbm(self) -> float:
        return quality_to_dbm(self.signal_percent)

    @property
    def freq_hz(self) -> int:
        return channel_to_hz(self.channel, self.band_ghz)


def quality_to_dbm(percent: int) -> float:
    return round(min(100, max(0, percent)) / 2 - 100, 1)


def decode_console(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    for encoding in CONSOLE_ENCODINGS:
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("latin-1")


def canonical_key(key: str) -> str:
    return " ".join(key.replace(" ", " ").split()).lower()


def parse_netsh(text: str) -> list[NetshBss]:
    found: list[NetshBss] = []
    ssid: str | None = None
    current: dict | None = None

    def close_current() -> None:
        if current and current.get("bssid"):
            found.append(NetshBss(
                ssid=current["ssid"],
                bssid=current["bssid"],
                signal_percent=current.get("signal", 0),
                channel=current.get("channel"),
                band_ghz=current.get("band"),
                radio=current.get("radio"),
            ))

    for line in text.splitlines():
        match = FIELD_LINE.match(line)
        if not match:
            continue
        key, value = canonical_key(match["key"]), match["value"].strip()
        numbered = NUMBERED_KEY.match(key)
        if numbered and numbered["name"].lower() == "ssid":
            close_current()
            current = None
            ssid = value or None
        elif numbered and numbered["name"].lower() == "bssid":
            close_current()
            current = {"ssid": ssid, "bssid": value.lower().replace("-", ":") if MAC_ADDRESS.match(value) else None}
        elif current is not None:
            absorb_field(current, key, value)
    close_current()
    return found


def absorb_field(current: dict, key: str, value: str) -> None:
    if key in SIGNAL_KEYS and (percent := PERCENT.search(value)):
        current["signal"] = int(percent.group(1))
    elif key in CHANNEL_KEYS and (number := INTEGER.search(value)):
        current["channel"] = int(number.group(0))
    elif key in BAND_KEYS and (band := BAND_VALUE.search(value)):
        current["band"] = float(band.group(1).replace(",", "."))
    elif key in RADIO_KEYS:
        current["radio"] = value


def split_rounds(text: str) -> list[str]:
    starts = [match.start() for match in INTERFACE_HEADER.finditer(text)]
    if not starts:
        return [text] if text.strip() else []
    bounds = starts + [len(text)]
    return [text[bounds[i]:bounds[i + 1]] for i in range(len(starts))]


def run_netsh(timeout_s: float = 15.0) -> str:
    try:
        completed = subprocess.run(NETSH_COMMAND, capture_output=True, timeout=timeout_s, check=False)
    except FileNotFoundError:
        raise SystemExit("netsh introuvable : le mode windows ne tourne que sous Windows (sinon rejeu-netsh)")
    return decode_console(completed.stdout)
