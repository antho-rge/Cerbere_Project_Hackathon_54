from __future__ import annotations

import ctypes
from ctypes import POINTER, Structure, byref, c_int32, c_uint8, c_uint16, c_uint32, c_uint64, c_void_p, c_wchar
from dataclasses import dataclass

from noeud.drones_wifi import hz_to_channel
from remoteid.transports import format_mac

CLIENT_VERSION_VISTA = 2
BSS_TYPE_ANY = 3
BSS_LIST_HEADER_SIZE = 8
INTERFACE_LIST_HEADER_SIZE = 8


class Dot11Ssid(Structure):
    _fields_ = [("length", c_uint32), ("ssid", c_uint8 * 32)]


class WlanRateSet(Structure):
    _fields_ = [("length", c_uint32), ("rates", c_uint16 * 126)]


class WlanBssEntry(Structure):
    _fields_ = [
        ("ssid", Dot11Ssid),
        ("phy_id", c_uint32),
        ("bssid", c_uint8 * 6),
        ("bss_type", c_int32),
        ("phy_type", c_int32),
        ("rssi_dbm", c_int32),
        ("link_quality", c_uint32),
        ("in_reg_domain", c_uint8),
        ("beacon_period", c_uint16),
        ("timestamp", c_uint64),
        ("host_timestamp", c_uint64),
        ("capability", c_uint16),
        ("center_frequency_khz", c_uint32),
        ("rate_set", WlanRateSet),
        ("ie_offset", c_uint32),
        ("ie_size", c_uint32),
    ]


class Guid(Structure):
    _fields_ = [("data1", c_uint32), ("data2", c_uint16), ("data3", c_uint16), ("data4", c_uint8 * 8)]


class WlanInterfaceInfo(Structure):
    _fields_ = [("guid", Guid), ("description", c_wchar * 256), ("state", c_int32)]


@dataclass(frozen=True)
class WlanBss:
    ssid: str | None
    bssid: str
    rssi_dbm: float
    link_quality: int
    freq_hz: int
    channel: int | None
    information_elements: bytes


def parse_bss_list(buffer: bytes) -> list[WlanBss]:
    if len(buffer) < BSS_LIST_HEADER_SIZE:
        return []
    count = int.from_bytes(buffer[4:8], "little")
    entry_size = ctypes.sizeof(WlanBssEntry)
    found = []
    for index in range(count):
        start = BSS_LIST_HEADER_SIZE + index * entry_size
        if start + entry_size > len(buffer):
            break
        entry = WlanBssEntry.from_buffer_copy(buffer, start)
        ie_start = start + entry.ie_offset
        ssid_length = min(entry.ssid.length, 32)
        freq_hz = entry.center_frequency_khz * 1000
        found.append(WlanBss(
            ssid=bytes(entry.ssid.ssid[:ssid_length]).decode("utf-8", errors="replace") or None,
            bssid=format_mac(bytes(entry.bssid)),
            rssi_dbm=float(entry.rssi_dbm),
            link_quality=entry.link_quality,
            freq_hz=freq_hz,
            channel=hz_to_channel(freq_hz),
            information_elements=bytes(buffer[ie_start:ie_start + entry.ie_size]),
        ))
    return found


class WlanClient:
    def __init__(self):
        self.library = ctypes.WinDLL("wlanapi.dll")
        self.library.WlanOpenHandle.argtypes = [c_uint32, c_void_p, POINTER(c_uint32), POINTER(c_void_p)]
        self.library.WlanEnumInterfaces.argtypes = [c_void_p, c_void_p, POINTER(c_void_p)]
        self.library.WlanScan.argtypes = [c_void_p, POINTER(Guid), c_void_p, c_void_p, c_void_p]
        self.library.WlanGetNetworkBssList.argtypes = [c_void_p, POINTER(Guid), c_void_p, c_int32, c_int32, c_void_p,
                                                       POINTER(c_void_p)]
        self.library.WlanFreeMemory.argtypes = [c_void_p]
        self.library.WlanCloseHandle.argtypes = [c_void_p, c_void_p]
        self.handle = c_void_p()
        negotiated = c_uint32()
        self.check(self.library.WlanOpenHandle(CLIENT_VERSION_VISTA, None, byref(negotiated), byref(self.handle)),
                   "WlanOpenHandle")

    @staticmethod
    def check(code: int, name: str) -> None:
        if code != 0:
            raise OSError(code, f"{name} a échoué (code {code})")

    def interfaces(self) -> list[Guid]:
        pointer = c_void_p()
        self.check(self.library.WlanEnumInterfaces(self.handle, None, byref(pointer)), "WlanEnumInterfaces")
        try:
            count = ctypes.cast(pointer, POINTER(c_uint32))[0]
            entry_size = ctypes.sizeof(WlanInterfaceInfo)
            return [
                WlanInterfaceInfo.from_address(pointer.value + INTERFACE_LIST_HEADER_SIZE + i * entry_size).guid
                for i in range(count)
            ]
        finally:
            self.library.WlanFreeMemory(pointer)

    def trigger_scan(self) -> int:
        started = 0
        for guid in self.interfaces():
            if self.library.WlanScan(self.handle, byref(guid), None, None, None) == 0:
                started += 1
        return started

    def bss_list(self) -> list[WlanBss]:
        found = []
        for guid in self.interfaces():
            pointer = c_void_p()
            code = self.library.WlanGetNetworkBssList(self.handle, byref(guid), None, BSS_TYPE_ANY, 0, None,
                                                      byref(pointer))
            if code != 0:
                continue
            try:
                total = ctypes.cast(pointer, POINTER(c_uint32))[0]
                found += parse_bss_list(ctypes.string_at(pointer, total))
            finally:
                self.library.WlanFreeMemory(pointer)
        return found

    def close(self) -> None:
        self.library.WlanCloseHandle(self.handle, None)


def open_client() -> WlanClient | None:
    try:
        return WlanClient()
    except (AttributeError, OSError):
        return None
