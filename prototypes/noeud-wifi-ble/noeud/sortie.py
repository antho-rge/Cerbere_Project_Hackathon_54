from __future__ import annotations

import asyncio
import json
import sys
import time
from dataclasses import dataclass

from noeud.ordres import order_status

AMPLITUDE_TOLERANCE_HZ = 1_000_000
DRAIN_TIMEOUT_S = 5.0


def now_ms() -> int:
    return int(time.time() * 1000)


@dataclass
class AmplitudeTask:
    center_hz: int
    span_hz: int
    until_ms: int
    mac: str | None = None

    def matches(self, detection: dict, t: int) -> bool:
        if self.mac:
            return t <= self.until_ms and (detection.get("mac") or "").lower() == self.mac
        half_width = max(self.span_hz, detection.get("bwHz", 0)) / 2 + AMPLITUDE_TOLERANCE_HZ
        return t <= self.until_ms and abs(detection.get("freqHz", 0) - self.center_hz) <= half_width


def amplitude_from(detection: dict) -> dict:
    return {
        "type": "amplitude",
        "nodeId": detection["nodeId"],
        "t0": detection["t"],
        "dtMs": 1000,
        "freqHz": detection["freqHz"],
        "bwHz": detection["bwHz"],
        "samplesDb": [detection["rssiDb"]],
    }


class SortieConsole:
    def __init__(self, stream=None):
        self.stream = stream or sys.stdout
        self.offset_ms = 0
        self.amplitude_task: AmplitudeTask | None = None
        self.derives_amplitude = True
        self.order_handler = None
        self.task_handler = None

    def active_amplitude_task(self) -> AmplitudeTask | None:
        return None

    def clock(self) -> int:
        return now_ms()

    async def start(self, hello: dict) -> None:
        self.emit(hello)

    async def send(self, message: dict) -> None:
        self.emit(message)

    def emit(self, message: dict) -> None:
        self.stream.write(json.dumps(message, ensure_ascii=False) + "\n")
        self.stream.flush()

    async def close(self) -> None:
        return None


class SortieWebSocket:
    def __init__(self, url: str, echo: bool = False):
        self.url = url
        self.echo = SortieConsole(sys.stderr) if echo else None
        self.offset_ms = 0
        self.socket = None
        self.hello: dict | None = None
        self.queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=1000)
        self.task: asyncio.Task | None = None
        self.errors: dict[str, int] = {}
        self.amplitude_task: AmplitudeTask | None = None
        self.derives_amplitude = True
        self.order_handler = None
        self.task_handler = None

    def clock(self) -> int:
        return now_ms() + self.offset_ms

    def active_amplitude_task(self) -> AmplitudeTask | None:
        task = self.amplitude_task
        return task if task and self.clock() <= task.until_ms else None

    async def start(self, hello: dict) -> None:
        self.hello = hello
        self.task = asyncio.create_task(self.run())

    async def send(self, message: dict) -> None:
        self.enqueue(message)
        task = self.amplitude_task
        if self.derives_amplitude and message.get("type") == "detection" and task and task.matches(message, message["t"]):
            self.enqueue(amplitude_from(message))

    def enqueue(self, message: dict) -> None:
        if self.echo:
            self.echo.emit(message)
        if self.queue.full():
            self.queue.get_nowait()
        self.queue.put_nowait(message)

    def accept_task(self, task: dict) -> None:
        if self.task_handler:
            self.task_handler(task)
        if task.get("mode") != "amplitude":
            self.amplitude_task = None
            return
        duration = task.get("durationMs") or 10**9
        mac = (task.get("mac") or "").lower() or None
        self.amplitude_task = AmplitudeTask(task.get("centerHz", 0), task.get("spanHz", 0), self.clock() + duration, mac)

    def accept_order(self, order: dict) -> None:
        if not self.order_handler:
            self.enqueue(order_status(order.get("orderId", "?"), self.hello["nodeId"], "refused",
                                      reason="ce mode n'exécute aucun ordre"))
            return
        for message in self.order_handler(order):
            self.enqueue(message)

    async def run(self) -> None:
        import websockets

        while True:
            try:
                async with websockets.connect(self.url, max_size=2**22) as socket:
                    self.socket = socket
                    await socket.send(json.dumps(self.hello))
                    await self.synchronise(socket)
                    await asyncio.gather(self.pump(socket), self.drain(socket))
            except asyncio.CancelledError:
                raise
            except Exception as error:
                sys.stderr.write(f"websocket {self.url} : {error}, nouvel essai dans 2 s\n")
                await asyncio.sleep(2)

    async def synchronise(self, socket) -> None:
        t0 = now_ms()
        await socket.send(json.dumps({"type": "ping", "t0": t0}))
        try:
            async with asyncio.timeout(3):
                while True:
                    reply = json.loads(await socket.recv())
                    if reply.get("type") == "pong" and reply.get("t0") == t0:
                        t3 = now_ms()
                        self.offset_ms = round(((reply["t1"] - t0) + (reply["t2"] - t3)) / 2)
                        return
        except TimeoutError:
            sys.stderr.write("pas de pong, horloge locale utilisée\n")

    async def pump(self, socket) -> None:
        while True:
            message = await self.queue.get()
            await socket.send(json.dumps(message, ensure_ascii=False))

    async def drain(self, socket) -> None:
        async for raw in socket:
            message = json.loads(raw)
            kind = message.get("type")
            if kind == "task":
                self.accept_task(message)
            elif kind == "order":
                self.accept_order(message)
            elif kind == "error":
                reason = message.get("reason", "?")
                self.errors[reason] = self.errors.get(reason, 0) + 1
                if self.errors[reason] == 1:
                    sys.stderr.write(f"serveur : {reason}\n")

    async def close(self) -> None:
        if not self.task:
            return
        deadline = time.monotonic() + DRAIN_TIMEOUT_S
        while not self.queue.empty() and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        if not self.queue.empty():
            sys.stderr.write(f"{self.queue.qsize()} messages non envoyés : serveur injoignable\n")
        self.task.cancel()


def make_output(url: str | None, echo: bool):
    return SortieWebSocket(url, echo) if url else SortieConsole()
