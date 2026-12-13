from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time

import websockets

ANSWER_TIMEOUT_S = 5.0


async def round_trip_ms(url: str, token: str | None, node_id: str) -> float:
    hello = {"type": "hello", "nodeId": f"{node_id}-diag", "name": "diagnostic", "kind": "ui"}
    if token:
        hello["token"] = token
    async with asyncio.timeout(ANSWER_TIMEOUT_S):
        async with websockets.connect(url, open_timeout=ANSWER_TIMEOUT_S) as socket:
            await socket.send(json.dumps(hello))
            sent = time.time() * 1000
            await socket.send(json.dumps({"type": "ping", "t0": round(sent)}))
            async for raw in socket:
                message = json.loads(raw)
                if message.get("type") == "pong":
                    return time.time() * 1000 - sent
                if message.get("type") == "error":
                    raise ConnectionRefusedError(message.get("reason", "erreur du serveur"))
    raise ConnectionError("connexion fermée sans réponse (jeton refusé ?)")


def principal() -> None:
    arguments = argparse.ArgumentParser(description="Vérifie que le serveur répond à un ping WebSocket")
    arguments.add_argument("url")
    arguments.add_argument("--jeton")
    arguments.add_argument("--node-id", default="pi")
    options = arguments.parse_args()
    try:
        delay = asyncio.run(round_trip_ms(options.url, options.jeton, options.node_id))
    except Exception as error:
        print(f"{type(error).__name__} : {error}")
        sys.exit(1)
    print(f"pong en {delay:.0f} ms")


if __name__ == "__main__":
    principal()
