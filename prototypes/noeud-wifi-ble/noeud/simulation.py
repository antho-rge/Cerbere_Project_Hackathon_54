from __future__ import annotations

import math
import random
from dataclasses import dataclass

from remoteid.astm import (
    BasicId,
    IdType,
    Location,
    OperatorId,
    OperatorLocationType,
    SelfId,
    Status,
    System,
)
from remoteid.encode import encode_message, encode_pack
from remoteid.transports import Frame, Transport, build_ble_service_data, build_vendor_element, decode_ble_service_data, decode_information_elements

EARTH_RADIUS_M = 6371000.0
REFERENCE_RSSI_DBM = -40.0
PATH_LOSS_EXPONENT = 2.0


def offset(lat: float, lon: float, north_m: float, east_m: float) -> tuple[float, float]:
    d_lat = math.degrees(north_m / EARTH_RADIUS_M)
    d_lon = math.degrees(east_m / (EARTH_RADIUS_M * math.cos(math.radians(lat))))
    return lat + d_lat, lon + d_lon


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    north = math.radians(lat2 - lat1) * EARTH_RADIUS_M
    east = math.radians(lon2 - lon1) * EARTH_RADIUS_M * math.cos(math.radians(lat1))
    return math.hypot(north, east)


def rssi_at(distance: float, rng: random.Random) -> float:
    return round(REFERENCE_RSSI_DBM - 10 * PATH_LOSS_EXPONENT * math.log10(max(distance, 1.0)) + rng.gauss(0, 3), 1)


@dataclass
class DroneSimule:
    serial: str
    mac: str
    transport: Transport
    pilot_lat: float
    pilot_lon: float
    radius_m: float
    period_s: float
    height_m: float
    announced_shift_m: tuple[float, float] = (0.0, 0.0)

    def true_position(self, elapsed_s: float) -> tuple[float, float, float]:
        angle = 2 * math.pi * elapsed_s / self.period_s
        lat, lon = offset(self.pilot_lat, self.pilot_lon, self.radius_m * math.cos(angle), self.radius_m * math.sin(angle))
        track = (math.degrees(angle) + 90) % 360
        return lat, lon, track

    def messages(self, elapsed_s: float, unix_s: int) -> list:
        lat, lon, track = self.true_position(elapsed_s)
        lat, lon = offset(lat, lon, *self.announced_shift_m)
        speed = 2 * math.pi * self.radius_m / self.period_s
        return [
            BasicId(IdType.SERIAL_NUMBER, 2, self.serial),
            Location(
                status=Status.AIRBORNE, direction_deg=track, speed_horizontal_ms=speed, speed_vertical_ms=0.0,
                latitude=lat, longitude=lon, altitude_baro_m=200 + self.height_m, altitude_geo_m=250 + self.height_m,
                height_m=self.height_m, height_over_ground=False, timestamp_s=(unix_s % 3600) + 0.0,
                horizontal_accuracy=10, vertical_accuracy=4, timestamp_accuracy=1,
            ),
            SelfId(0, "Simulation noeud-wifi-ble"),
            System(
                operator_location_type=OperatorLocationType.LIVE_GNSS, classification_type=1,
                operator_latitude=self.pilot_lat, operator_longitude=self.pilot_lon, area_count=1, area_radius_m=0,
                category_eu=1, class_eu=2, operator_altitude_geo_m=250.0, timestamp_unix_s=unix_s,
            ),
            OperatorId(0, "FRAsimulation0001"),
        ]

    def frames(self, elapsed_s: float, unix_s: int, counter: int) -> list[Frame]:
        messages = self.messages(elapsed_s, unix_s)
        if self.transport == Transport.WIFI_BEACON:
            element = build_vendor_element(counter, encode_pack(messages))
            ssid = f"RID-{self.serial[:16]}".encode()
            frame = decode_information_elements(bytes([0, len(ssid)]) + ssid + bytes([3, 1, 6]) + element, self.mac)
            return [frame]
        return [
            with_mac(decode_ble_service_data(build_ble_service_data(counter, encode_message(m)), self.transport), self.mac)
            for m in messages
        ]


def with_mac(frame: Frame, mac: str) -> Frame:
    return Frame(frame.transport, frame.counter, frame.messages, mac, frame.ssid, frame.channel)


@dataclass(frozen=True)
class PointAccesSimule:
    bssid: str
    ssid: str
    channel: int
    north_m: float
    east_m: float


def scenario(center_lat: float, center_lon: float, spoof: bool) -> tuple[list[DroneSimule], list[PointAccesSimule]]:
    pilot_lat, pilot_lon = offset(center_lat, center_lon, -120, 40)
    drones = [
        DroneSimule("1581F5FJD239C00DW22E", "60:60:1f:aa:bb:01", Transport.BLE_LEGACY, pilot_lat, pilot_lon, 150, 90, 80),
        DroneSimule("PA0123456789ANAFI", "90:03:b7:11:22:33", Transport.WIFI_BEACON, *offset(center_lat, center_lon, 200, -150), 60, 60, 50),
    ]
    if spoof:
        drones.append(DroneSimule("FAKE0000000000000001", "de:ad:be:ef:00:01", Transport.BLE_LEGACY,
                                  pilot_lat, pilot_lon, 40, 45, 30, announced_shift_m=(600.0, 600.0)))
    access_points = [PointAccesSimule("60:60:1f:12:34:56", "TELLO-5A1B2C", 6, 80, 260)]
    return drones, access_points
