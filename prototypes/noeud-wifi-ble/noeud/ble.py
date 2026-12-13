from __future__ import annotations

import asyncio
import sys
from dataclasses import replace

from noeud.agregateur import Agregateur
from noeud.lignes import ble_transport
from remoteid.astm import DecodeError
from remoteid.transports import ASTM_SERVICE_UUID128, decode_ble_service_data


async def scan_ble(agregateur: Agregateur, output, duration_s: float | None) -> None:
    try:
        from bleak import BleakScanner
    except ImportError:
        sys.exit("bleak manquant : uv pip install -e '.[ble]'")

    pending: asyncio.Queue = asyncio.Queue()

    def on_advertisement(device, advertisement) -> None:
        payload = advertisement.service_data.get(ASTM_SERVICE_UUID128)
        if payload is None:
            return
        try:
            frame = decode_ble_service_data(bytes(payload), ble_transport(bytes(payload)))
        except DecodeError:
            return
        pending.put_nowait((replace(frame, mac=device.address), advertisement.rssi))

    scanner = BleakScanner(detection_callback=on_advertisement)
    await scanner.start()
    sys.stderr.write("scan BLE Remote ID (service 0xFFFA) démarré\n")
    try:
        loop = asyncio.get_running_loop()
        deadline = None if duration_s is None else loop.time() + duration_s
        while deadline is None or loop.time() < deadline:
            try:
                frame, rssi = await asyncio.wait_for(pending.get(), timeout=1.0)
            except TimeoutError:
                continue
            for message in agregateur.remote_id_frame(frame, float(rssi), output.clock()):
                await output.send(message)
    finally:
        await scanner.stop()
