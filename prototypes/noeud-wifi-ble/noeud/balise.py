from __future__ import annotations

import asyncio
import sys
import time

from noeud.simulation import DroneSimule
from remoteid.encode import encode_message
from remoteid.transports import Transport

TEST_SERIAL = "TEST54HACKATHON00001"


def beacon_lines(drone: DroneSimule, elapsed_s: float, unix_s: int) -> list[str]:
    messages = drone.messages(elapsed_s, unix_s)
    chosen = [messages[0], messages[1], messages[3], messages[4]]
    return [encode_message(message).hex() for message in chosen] + ["commit"]


def test_drone(lat: float, lon: float, north_m: float, east_m: float, radius_m: float) -> DroneSimule:
    return DroneSimule(TEST_SERIAL, "", Transport.BLE_LEGACY, lat, lon, radius_m, 60, 30,
                       announced_shift_m=(north_m, east_m))


async def drive_beacon(port: str | None, lat: float, lon: float, north_m: float, east_m: float, radius_m: float,
                       duration_s: float | None) -> None:
    drone = test_drone(lat, lon, north_m, east_m, radius_m)
    link = open_link(port)
    start = time.time()
    while duration_s is None or time.time() - start < duration_s:
        lines = beacon_lines(drone, time.time() - start, int(time.time()))
        payload = "\n".join(lines) + "\n"
        if link is None:
            sys.stdout.write(payload)
            sys.stdout.flush()
        else:
            link.write(payload.encode())
        await asyncio.sleep(1.0)


def open_link(port: str | None):
    if port is None:
        return None
    try:
        import serial
    except ImportError:
        sys.exit("pyserial manquant : uv pip install -e '.[serie]'")
    return serial.Serial(port, 115200, timeout=1)

