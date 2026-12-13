from __future__ import annotations

import asyncio
import sys

from noeud.agregateur import Agregateur
from noeud.lignes import handle_line

BAUD_RATE = 115200


async def bridge_serial(agregateur: Agregateur, output, port: str) -> None:
    try:
        import serial
    except ImportError:
        sys.exit("pyserial manquant : uv pip install -e '.[serie]'")
    link = serial.Serial(port, BAUD_RATE, timeout=1)
    sys.stderr.write(f"pont série {port} à {BAUD_RATE} bauds\n")
    while True:
        raw = await asyncio.to_thread(link.readline)
        if not raw:
            continue
        for message in handle_line(agregateur, raw.decode("utf-8", errors="replace"), output.clock()):
            await output.send(message)


async def replay_file(agregateur: Agregateur, output, path: str, pace_s: float) -> None:
    with open(path, encoding="utf-8") as lines:
        for line in lines:
            for message in handle_line(agregateur, line, output.clock()):
                await output.send(message)
            await asyncio.sleep(pace_s)
