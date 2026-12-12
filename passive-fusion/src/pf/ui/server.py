"""Fusion server (SPEC §7.13): UDP listeners, JSONL log, state push loop, HTTP API, WebSocket, dashboard."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import logging
import math
import time
from collections import deque
from collections.abc import AsyncGenerator, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, TextIO

from fastapi import APIRouter, FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from pf.contract import ContractError, Msg, RsaMsg, decode
from pf.ui.fft_api import channel_snapshot, make_fft_router

log = logging.getLogger("pf.server")

STATIC_DIR = Path(__file__).parent / "static"
# Must cover the longest calibration collection (calibration_api: seconds <= 120 + lookback_s <= 60), or the
# start of a long collection is silently evicted while it waits (review #5). ~360 messages at 2 Hz.
RECENT_RSA_S = 180.0
WS_HISTORY_S = 120.0
TRUTH_FRESH_S = 2.0
_QUEUE_MAX = 16


@dataclass(frozen=True, slots=True)
class ServerConfig:
    bind: str = "0.0.0.0"
    port: int = 5005
    telemetry_port: int = 5006
    http_host: str = "127.0.0.1"
    http_port: int = 8000
    log_dir: Path | None = Path("runs")
    use_msg_time: bool = False
    history_s: float = 600.0
    push_hz: float = 5.0


class EngineLike(Protocol):
    def on_message(self, msg: Msg, t: float) -> None: ...
    def on_error(self, src: str | None) -> None: ...
    def state(self, t: float): ...
    def reset(self) -> None: ...


# Telemetry (side channel, §5.3) is local-only.
TELEMETRY_BIND = "127.0.0.1"


def _sanitize(obj: Any) -> Any:
    """Make a value strictly JSON-serialisable: NaN/Inf -> None, tuples -> lists, unknown -> str."""
    if obj is None or isinstance(obj, (bool, int, str)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return _sanitize(dataclasses.asdict(obj))
    try:
        f = float(obj)  # numpy scalars
    except (TypeError, ValueError):
        return str(obj)
    return f if math.isfinite(f) else None


def _guess_src(raw: bytes) -> str | None:
    """Best-effort source of an invalid line, for per-source error counters."""
    try:
        obj = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if isinstance(obj, dict) and obj.get("src") in ("rsa", "radar"):
        return obj["src"]
    return None


def _num(d: dict, key: str) -> float | None:
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


class _Hub:
    """Mutable server state shared by the UDP protocols, the push loop and the routes."""

    def __init__(self, engine: EngineLike, cfg: ServerConfig, state_to_dict: Callable[[Any], dict]) -> None:
        self.engine = engine
        self.cfg = cfg
        self.state_to_dict = state_to_dict
        self.recent_rsa: deque[tuple[float, RsaMsg]] = deque()
        self.max_msg_t = -math.inf  # --use-msg-time: latest filtering time fed to the engine (final review #14)
        self.history: deque[dict] = deque()
        self.last_state: dict | None = None
        self.spectrum: dict | None = None
        self.truth: dict | None = None
        self.channel: dict[str, Any] = {"listen_hz": None, "channel_id": None}
        self.roi: dict[str, Any] | None = None
        self.engine_errors = 0
        self.invalid_lines = 0
        self.datagrams = 0
        self.subscribers: set[asyncio.Queue] = set()
        self.fft_subscribers: set[asyncio.Queue] = set()
        self.log_file: TextIO | None = None
        self.log_path: Path | None = None

    # --- journal -------------------------------------------------------------------------------
    def open_log(self) -> None:
        if self.cfg.log_dir is None:
            return
        try:
            self.cfg.log_dir.mkdir(parents=True, exist_ok=True)
            path = self.cfg.log_dir / time.strftime("msgs-%Y%m%d-%H%M%S.jsonl")
            self.log_file = path.open("a", encoding="utf-8")
            self.log_path = path
        except OSError as e:
            log.warning("cannot open message log in %s: %s", self.cfg.log_dir, e)

    def close_log(self, *, remove_if_empty: bool = False) -> None:
        if self.log_file is not None:
            self.log_file.close()
            self.log_file = None
            if remove_if_empty and self.log_path is not None:
                with contextlib.suppress(OSError):
                    if self.log_path.stat().st_size == 0:
                        self.log_path.unlink()
                        self.log_path = None

    def close_subscribers(self) -> None:
        """Wake every WebSocket handler with the None sentinel, even if its queue is full (review #3)."""
        for q in (*list(self.subscribers), *list(self.fft_subscribers)):
            while True:
                try:
                    q.put_nowait(None)
                    break
                except asyncio.QueueFull:
                    with contextlib.suppress(asyncio.QueueEmpty):
                        q.get_nowait()  # drop the oldest pending state: the client is leaving anyway

    def write_log(self, t_rx: float, port: int, data: bytes) -> None:
        if self.log_file is None:
            return
        try:
            raw = data.decode("utf-8", errors="replace")
            self.log_file.write(json.dumps({"t_rx": round(t_rx, 6), "port": port, "raw": raw}) + "\n")
            self.log_file.flush()
        except (OSError, ValueError) as e:
            log.warning("message log write failed: %s", e)

    # --- UDP -----------------------------------------------------------------------------------
    def on_contract(self, data: bytes, t_rx: float, port: int) -> None:
        self.datagrams += 1
        self.write_log(t_rx, port, data)
        for raw in data.split(b"\n"):
            if not raw.strip():
                continue
            try:
                msg = decode(raw)
            except ContractError:
                self.invalid_lines += 1
                self._call(self.engine.on_error, _guess_src(raw))
                continue
            if isinstance(msg, RsaMsg):
                self.recent_rsa.append((t_rx, msg))
                while self.recent_rsa and self.recent_rsa[0][0] < t_rx - RECENT_RSA_S:
                    self.recent_rsa.popleft()
            t = msg.t if (self.cfg.use_msg_time and msg.t is not None) else t_rx
            if self.cfg.use_msg_time and math.isfinite(t):
                self.max_msg_t = max(self.max_msg_t, t)
            self._call(self.engine.on_message, msg, t)

    def on_telemetry(self, data: bytes, t_rx: float, port: int) -> None:
        self.datagrams += 1
        self.write_log(t_rx, port, data)
        for raw in data.split(b"\n"):
            if not raw.strip():
                continue
            try:
                obj = json.loads(raw)
            except (ValueError, RecursionError):
                self.invalid_lines += 1
                continue
            if not isinstance(obj, dict):
                self.invalid_lines += 1
                continue
            obj = _sanitize(obj)
            obj["t_rx"] = t_rx
            if obj.get("src") == "rsa_spectrum":
                self.spectrum = obj
                self.broadcast_fft()
            elif obj.get("src") == "truth":
                self.truth = obj
            else:
                self.invalid_lines += 1

    def _call(self, fn: Callable[..., Any], *args: Any) -> Any:
        try:
            return fn(*args)
        except Exception:  # the engine must never bring the loop down
            self.engine_errors += 1
            log.exception("engine error in %s", getattr(fn, "__name__", fn))
            return None

    # --- state ---------------------------------------------------------------------------------
    def eval_time(self, now: float) -> float:
        """Time at which the state is evaluated. With --use-msg-time, a sender clock slightly ahead of this PC would
        otherwise put every recent message "in the future" (no radar presence, no P0 recalibration): use
        max(now, latest message time) (final review #14)."""
        return max(now, self.max_msg_t) if self.cfg.use_msg_time else now

    def compute_state(self, now: float) -> dict | None:
        st = self._call(self.engine.state, self.eval_time(now))
        if st is None:
            return None
        d = self._call(self.state_to_dict, st)
        if not isinstance(d, dict):
            return None
        return _sanitize(d)

    def truth_range(self, now: float) -> float | None:
        tr = self.truth
        if tr is None or now - float(tr.get("t_rx", 0.0)) > TRUTH_FRESH_S:
            return None
        if tr.get("present") is False:
            return None
        return _num(tr, "range_m")

    def light(self, state: dict, now: float) -> dict:
        t = _num(state, "t")
        return {
            "t": t if t is not None else now,
            "range_m": _num(state, "range_m"),
            "range_sigma_m": _num(state, "range_sigma_m"),
            "passive_range_m": _num(state, "passive_range_m"),
            "radar_range_m": _num(state, "radar_range_m"),
            "truth_range_m": self.truth_range(now),
            "verdict": state.get("verdict"),
        }

    def tick(self, now: float) -> dict:
        state = self.compute_state(now)
        if state is not None:
            self.last_state = state
            self.history.append(self.light(state, now))
            while self.history and self.history[0]["t"] < now - self.cfg.history_s:
                self.history.popleft()
        payload = self.payload(now)
        for q in list(self.subscribers):
            if q.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    q.get_nowait()
            q.put_nowait(payload)
        return payload

    def fft_payload(self, now: float | None = None) -> dict:
        """Payload for /ws/fft (extensible live-decoding / data-exfiltration stream)."""
        return {
            "type": "fft",
            "t": time.time() if now is None else now,
            "spectrum": self.spectrum,
            "channel": channel_snapshot(self),
            "roi": self.roi,
        }

    def broadcast_fft(self) -> None:
        if not self.fft_subscribers:
            return
        item = self.fft_payload()
        for q in list(self.fft_subscribers):
            if q.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    q.get_nowait()
            q.put_nowait(item)

    def payload(self, now: float) -> dict:
        return {
            "type": "state",
            "state": self.last_state,
            "spectrum": self.spectrum,
            "truth": self.truth,
            "channel": channel_snapshot(self),
            "roi": self.roi,
            "server": {
                "t": now,
                "datagrams": self.datagrams,
                "invalid_lines": self.invalid_lines,
                "engine_errors": self.engine_errors,
            },
        }

    def history_since(self, seconds: float, now: float) -> list[dict]:
        cutoff = now - seconds
        return [h for h in self.history if h["t"] >= cutoff]


class _UdpProtocol(asyncio.DatagramProtocol):
    def __init__(self, handler: Callable[[bytes, float, int], None]) -> None:
        self.handler = handler
        self.port = 0

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.port = transport.get_extra_info("sockname")[1]

    def datagram_received(self, data: bytes, addr: Any) -> None:
        try:
            self.handler(data, time.time(), self.port)
        except Exception:
            log.exception("datagram handling failed")

    def error_received(self, exc: Exception) -> None:
        log.warning("UDP error: %s", exc)


async def _push_loop(hub: _Hub) -> None:
    period = 1.0 / max(hub.cfg.push_hz, 0.1)
    while True:
        try:
            hub.tick(time.time())
        except Exception:
            log.exception("push loop error")
        await asyncio.sleep(period)


def create_app(
    engine: EngineLike,
    cfg: ServerConfig,
    *,
    state_to_dict: Callable[[Any], dict] = dataclasses.asdict,
    extra_routers: Sequence[APIRouter] = (),
) -> FastAPI:
    hub = _Hub(engine, cfg, state_to_dict)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        loop = asyncio.get_running_loop()
        hub.open_log()  # before the binds, so that no datagram escapes the journal
        contract = _UdpProtocol(hub.on_contract)
        telemetry = _UdpProtocol(hub.on_telemetry)
        try:
            t1, _ = await loop.create_datagram_endpoint(lambda: contract, local_addr=(cfg.bind, cfg.port))
        except OSError:
            hub.close_log(remove_if_empty=True)  # review #15.1: no open descriptor, no empty journal left
            raise
        try:
            t2, _ = await loop.create_datagram_endpoint(
                lambda: telemetry, local_addr=(TELEMETRY_BIND, cfg.telemetry_port)
            )
        except OSError:
            t1.close()
            hub.close_log(remove_if_empty=True)
            raise
        app.state.udp_port = contract.port
        app.state.telemetry_port = telemetry.port
        app.state.log_path = hub.log_path
        hub.tick(time.time())
        task = asyncio.create_task(_push_loop(hub))
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            hub.close_subscribers()
            t1.close()
            t2.close()
            # A run that received nothing (HTTP port already taken, stopped before any sender) leaves no empty
            # journal behind: runs/ then only holds real sessions.
            hub.close_log(remove_if_empty=True)

    app = FastAPI(title="pf-fusion", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.engine = engine
    app.state.cfg = cfg
    app.state.hub = hub
    app.state.recent_rsa = hub.recent_rsa
    app.state.udp_port = None
    app.state.telemetry_port = None
    app.state.log_path = None

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html")

    @app.get("/api/state")
    async def api_state() -> JSONResponse:
        now = time.time()
        if hub.last_state is None:
            hub.last_state = hub.compute_state(now)
        p = hub.payload(now)
        del p["type"]
        return JSONResponse(p)

    @app.get("/api/history")
    async def api_history(seconds: float = 120.0) -> JSONResponse:
        seconds = min(max(seconds, 0.0), cfg.history_s)
        return JSONResponse(hub.history_since(seconds, time.time()))

    @app.post("/api/track/reset")
    async def api_reset() -> JSONResponse:
        hub._call(engine.reset)
        hub.tick(time.time())  # review #19: serve (and push) the post-reset state now, not at the next tick
        return JSONResponse({"ok": True})

    @app.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        await websocket.accept()
        q: asyncio.Queue = asyncio.Queue(maxsize=_QUEUE_MAX)
        hub.subscribers.add(q)
        try:
            now = time.time()
            await websocket.send_json({"type": "history", "items": hub.history_since(WS_HISTORY_S, now)})
            p = hub.payload(now)
            await websocket.send_json(p)
            while True:
                item = await q.get()
                if item is None:
                    break
                await websocket.send_json(item)
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass
        finally:
            hub.subscribers.discard(q)
            with contextlib.suppress(Exception):
                await websocket.close()

    @app.websocket("/ws/fft")
    async def ws_fft(websocket: WebSocket) -> None:
        """Dedicated live FFT + channel + ROI WebSocket stream for decoders & exfiltration tools."""
        await websocket.accept()
        q: asyncio.Queue = asyncio.Queue(maxsize=_QUEUE_MAX)
        hub.fft_subscribers.add(q)
        try:
            await websocket.send_json(hub.fft_payload())
            while True:
                item = await q.get()
                if item is None:
                    break
                await websocket.send_json(item)
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass
        finally:
            hub.fft_subscribers.discard(q)
            with contextlib.suppress(Exception):
                await websocket.close()

    @app.middleware("http")
    async def no_cache(request: Request, call_next):  # the page must pick up new static files on reload
        response = await call_next(request)
        if not request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    for router in extra_routers:
        app.include_router(router)
    app.include_router(make_fft_router())

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


async def serve(engine: EngineLike, cfg: ServerConfig, *, state_to_dict: Callable[[Any], dict] | None = None,
                extra_routers: Sequence[APIRouter] = ()) -> None:
    """Run UDP listeners + HTTP server until SIGINT/SIGTERM (handled by uvicorn)."""
    import uvicorn

    app = create_app(engine, cfg, state_to_dict=state_to_dict or dataclasses.asdict, extra_routers=extra_routers)
    server = uvicorn.Server(uvicorn.Config(app, host=cfg.http_host, port=cfg.http_port, log_level="warning"))
    await server.serve()
