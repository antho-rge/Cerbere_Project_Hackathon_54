from __future__ import annotations

import argparse
import asyncio
import json
import time

import websockets

ANAFI_MAC = "90:03:b7:4a:11:22"
TELLO_MAC = "60:60:1f:12:34:56"
SCRIPT = [
    (1.0, {"type": "order", "orderId": "o-1", "order": "identify", "params": {"mac": ANAFI_MAC}}),
    (1.0, {"type": "order", "orderId": "o-2", "order": "followMac", "params": {"mac": ANAFI_MAC, "durationMs": 5000}}),
    (1.0, {"type": "order", "orderId": "o-3", "order": "lockChannel", "params": {"freqHz": 5745000000, "durationMs": 3000}}),
    (1.0, {"type": "order", "orderId": "o-4", "order": "watchBand",
           "params": {"lowHz": 2400000000, "highHz": 2500000000, "durationMs": 3000}}),
    (1.0, {"type": "order", "orderId": "o-5", "order": "captureIq",
           "params": {"centerHz": 5785000000, "rateHz": 20000000, "durationMs": 500}}),
    (5.0, {"type": "order", "orderId": "o-6", "order": "watchBand",
           "params": {"lowHz": 5725000000, "highHz": 5875000000, "durationMs": 4000}}),
    (5.0, {"type": "task", "taskId": "t-1", "mode": "amplitude", "centerHz": 2437000000, "spanHz": 20000000,
           "durationMs": 4000, "trackId": "m-1", "mac": TELLO_MAC}),
    (0.5, {"type": "order", "orderId": "o-7", "order": "identify", "params": {"trackId": "m-1"}}),
]


class Banc:
    def __init__(self, token: str | None):
        self.token = token
        self.statuses: list[dict] = []
        self.amplitude_macs: dict[str, int] = {}
        self.hello: dict | None = None
        self.finished = asyncio.Event()

    async def serve(self, socket) -> None:
        hello = json.loads(await socket.recv())
        if self.token and hello.get("token") != self.token:
            await socket.send(json.dumps({"type": "error", "reason": "jeton refusé"}))
            await socket.close()
            print("hello refusé : mauvais jeton")
            return
        self.hello = hello
        print("hello", hello["nodeId"], hello.get("agentClass"), hello["caps"].get("orders"), "jeton", hello.get("token"))
        receiver = asyncio.create_task(self.receive(socket))
        for pause, message in SCRIPT:
            await asyncio.sleep(pause)
            message = {**message, "issuedBy": "banc", "t": int(time.time() * 1000)} if message["type"] == "order" else message
            await socket.send(json.dumps(message))
        await asyncio.sleep(6)
        receiver.cancel()
        self.finished.set()

    async def receive(self, socket) -> None:
        async for raw in socket:
            message = json.loads(raw)
            if message["type"] == "ping":
                now = int(time.time() * 1000)
                await socket.send(json.dumps({"type": "pong", "t0": message["t0"], "t1": now, "t2": now}))
            elif message["type"] == "orderStatus":
                self.statuses.append(message)
                print("orderStatus", message["orderId"], message["status"], message.get("progress"),
                      json.dumps(message.get("result"), ensure_ascii=False), message.get("reason") or "")
            elif message["type"] == "amplitude" and message.get("mac"):
                self.amplitude_macs[message["mac"]] = self.amplitude_macs.get(message["mac"], 0) + 1

    def report(self) -> None:
        final = {}
        for status in self.statuses:
            final[status["orderId"]] = status["status"]
        print("bilan des ordres", final)
        print("flux amplitude par mac", self.amplitude_macs)


async def principal(port: int, token: str | None) -> None:
    banc = Banc(token)
    async with websockets.serve(banc.serve, "0.0.0.0", port):
        print(f"banc d'ordres sur ws://localhost:{port}/ws")
        await banc.finished.wait()
    banc.report()


if __name__ == "__main__":
    arguments = argparse.ArgumentParser(description="Faux serveur qui envoie des ordres à un nœud et note ses réponses")
    arguments.add_argument("--port", type=int, default=8799)
    arguments.add_argument("--jeton")
    options = arguments.parse_args()
    asyncio.run(principal(options.port, options.jeton))
