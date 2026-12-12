from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from pf.contract import RadarMsg, RsaMsg, encode
from pf.ui.server import ServerConfig, create_app

VALID = b'{"src":"rsa","t":1765500000.12,"detected":true,"f_center_hz":2.44e9,"bw_hz":1.0e7,"p_dbm":-62.5,"range_m":85.0,"range_sigma_m":40.0}\n'
INVALID = b'{"src":"radar","t":1765500000.0,"detected":true,"range_m":"12"}\n'


@dataclass(frozen=True, slots=True)
class StubState:
    t: float
    status: str = "tracking"
    verdict: str = "passive"
    range_m: float | None = 85.0
    range_sigma_m: float | None = 40.0
    passive_range_m: float | None = 85.0
    radar_range_m: float | None = None
    eta_s: float | None = float("nan")  # must come out as null


@dataclass
class StubEngine:
    messages: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    resets: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)
    fail: bool = False

    def on_message(self, msg, t: float) -> None:
        if self.fail:
            raise RuntimeError("boom")
        with self.lock:
            self.messages.append((msg, t))

    def on_error(self, src) -> None:
        with self.lock:
            self.errors.append(src)

    def state(self, t: float) -> StubState:
        return StubState(t=t)

    def reset(self) -> None:
        self.resets += 1


def _cfg(tmp_path: Path | None, **kw) -> ServerConfig:
    base = {'bind': "127.0.0.1", 'port': 0, 'telemetry_port': 0, 'http_port': 0, 'log_dir': tmp_path, 'push_hz': 20.0}
    base.update(kw)
    return ServerConfig(**base)


def _send(port: int, data: bytes) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(data, ("127.0.0.1", port))


def _wait(pred, timeout: float = 1.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.005)
    return pred()


@pytest.fixture
def engine() -> StubEngine:
    return StubEngine()


def test_index_html(engine, tmp_path):
    with TestClient(create_app(engine, _cfg(tmp_path))) as client:
        r = client.get("/")
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]
        assert 'id="root"' in r.text and 'lang="fr"' in r.text
        for name in ("assets/app.js", "assets/app.css", "fft_plugins.js"):
            assert client.get(f"/static/{name}").status_code == 200





def test_udp_valid_and_invalid_reach_engine_and_log(engine, tmp_path):
    app = create_app(engine, _cfg(tmp_path))
    with TestClient(app):
        port = app.state.udp_port
        assert isinstance(port, int) and port > 0
        assert app.state.telemetry_port > 0 and app.state.telemetry_port != port
        t0 = time.time()
        _send(port, VALID)
        assert _wait(lambda: len(engine.messages) == 1, 1.0)
        msg, t = engine.messages[0]
        assert isinstance(msg, RsaMsg) and msg.p_dbm == -62.5
        assert t0 - 0.01 <= t <= time.time() + 0.01  # arrival time, not msg.t
        _send(port, INVALID)
        _send(port, b"ceci n'est pas du JSON\n")
        assert _wait(lambda: len(engine.errors) == 2, 1.0)
        assert engine.errors == ["radar", None]
        assert len(app.state.recent_rsa) == 1 and app.state.recent_rsa[0][1] == msg
    logs = list(tmp_path.glob("msgs-*.jsonl"))
    assert len(logs) == 1
    lines = [json.loads(x) for x in logs[0].read_text().splitlines()]
    assert len(lines) == 3
    assert all(set(x) == {"t_rx", "port", "raw"} and x["port"] == port for x in lines)
    assert lines[0]["raw"] == VALID.decode()
    assert lines[1]["raw"] == INVALID.decode()


def test_multiline_datagram_and_use_msg_time(engine, tmp_path):
    app = create_app(engine, _cfg(None, use_msg_time=True))
    radar_no_t = b'{"src":"radar","detected":true,"range_m":17.5}\n'
    with TestClient(app):
        _send(app.state.udp_port, VALID + b"[1,2,3]\n" + encode(RadarMsg(t=1765500000.5, detected=False))
              + radar_no_t)
        assert _wait(lambda: len(engine.messages) == 3 and len(engine.errors) == 1, 1.0)
        ts = [t for _, t in engine.messages]
        assert ts[0] == pytest.approx(1765500000.12)
        assert ts[1] == pytest.approx(1765500000.5)
        assert abs(ts[2] - time.time()) < 2.0  # no t -> arrival time
    assert not list(tmp_path.glob("*.jsonl"))  # log_dir=None -> no log


def test_engine_exception_does_not_kill_loop(tmp_path):
    engine = StubEngine(fail=True)
    app = create_app(engine, _cfg(tmp_path))
    with TestClient(app) as client:
        _send(app.state.udp_port, VALID)
        assert _wait(lambda: app.state.hub.engine_errors >= 1, 1.0)
        engine.fail = False
        _send(app.state.udp_port, VALID)
        assert _wait(lambda: len(engine.messages) == 1, 1.0)
        assert client.get("/api/state").json()["server"]["engine_errors"] >= 1


def test_api_state_and_history(engine, tmp_path):
    app = create_app(engine, _cfg(tmp_path))
    with TestClient(app) as client:
        assert _wait(lambda: len(app.state.hub.history) >= 3, 2.0)
        body = client.get("/api/state").json()
        assert set(body) >= {"state", "spectrum", "truth"}
        assert body["spectrum"] is None and body["truth"] is None
        st = body["state"]
        assert st["verdict"] == "passive" and st["range_m"] == 85.0 and st["eta_s"] is None
        hist = client.get("/api/history", params={"seconds": 120}).json()
        assert isinstance(hist, list) and len(hist) >= 3
        keys = {"t", "range_m", "range_sigma_m", "passive_range_m", "radar_range_m", "truth_range_m", "verdict"}
        for h in hist:
            assert set(h) == keys
        assert [h["t"] for h in hist] == sorted(h["t"] for h in hist)
        assert client.get("/api/history", params={"seconds": 0}).json() == []
        # strict JSON (no NaN) on the wire
        json.loads(client.get("/api/state").text, parse_constant=lambda c: pytest.fail(c))


def test_custom_state_to_dict(engine, tmp_path):
    def to_dict(s: StubState) -> dict:
        return {"t": s.t, "verdict": "confirmed", "range_m": 12.0, "custom": True}

    with TestClient(create_app(engine, _cfg(tmp_path), state_to_dict=to_dict)) as client:
        st = client.get("/api/state").json()["state"]
        assert st["custom"] is True and st["verdict"] == "confirmed"


def test_websocket_history_then_states(engine, tmp_path):
    app = create_app(engine, _cfg(tmp_path))
    with TestClient(app) as client:
        assert _wait(lambda: len(app.state.hub.history) >= 2, 2.0)
        with client.websocket_connect("/ws") as ws:
            first = ws.receive_json()
            assert first["type"] == "history"
            assert isinstance(first["items"], list) and len(first["items"]) >= 2
            states = [ws.receive_json() for _ in range(3)]
            for s in states:
                assert s["type"] == "state"
                assert set(s) >= {"state", "spectrum", "truth"}
                assert s["state"]["verdict"] == "passive"
            assert states[-1]["state"]["t"] > states[0]["state"]["t"]


def test_side_channel_spectrum_and_truth(engine, tmp_path):
    app = create_app(engine, _cfg(tmp_path))
    spectrum = {"src": "rsa_spectrum", "t": 1765500000.1, "backend": "sim", "state": "armed",
                "baseline_progress": 1.0, "calibrated": True, "overrange": False,
                "f_hz": [2.4001e9, 2.4003e9], "p_dbm": [-104.2, -103.8], "ref_dbm": [-101.0, -100.7],
                "band_hz": [5.795e9, 5.805e9], "kind": "continuous", "excess_db": 18.3}
    truth = {"src": "truth", "t": 1765500000.1, "present": True, "range_m": 84.0, "v_radial_mps": -3.8}
    with TestClient(app) as client:
        tp = app.state.telemetry_port
        _send(tp, (json.dumps(spectrum) + "\n").encode())
        _send(tp, (json.dumps(truth) + "\n").encode())
        assert _wait(lambda: app.state.hub.truth is not None and app.state.hub.spectrum is not None, 1.0)
        body = client.get("/api/state").json()
        for k, v in spectrum.items():
            assert body["spectrum"][k] == v
        for k, v in truth.items():
            assert body["truth"][k] == v
        # truth flows into the light history
        assert _wait(lambda: any(h["truth_range_m"] == 84.0 for h in app.state.hub.history), 1.0)
        hist = client.get("/api/history").json()
        assert hist[-1]["truth_range_m"] == 84.0
        # side channel is not passed to the engine
        assert engine.messages == [] and engine.errors == []
    logs = list(tmp_path.glob("msgs-*.jsonl"))
    lines = [json.loads(x) for x in logs[0].read_text().splitlines()]
    assert [x["port"] for x in lines] == [tp, tp]


def test_reset_and_app_state_and_extra_router(engine, tmp_path):
    router = APIRouter()

    @router.get("/api/extra")
    def extra() -> dict:
        return {"ok": True}

    cfg = _cfg(tmp_path)
    app = create_app(engine, cfg, extra_routers=[router])
    with TestClient(app) as client:
        assert app.state.engine is engine and app.state.cfg is cfg
        assert client.post("/api/track/reset").status_code == 200
        assert engine.resets == 1
        assert client.get("/api/extra").json() == {"ok": True}


def test_recent_rsa_covers_longest_calibration_collection(engine, tmp_path):
    """Review #5: a point may collect seconds (<= 120) + lookback_s (<= 60) of messages: keep 180 s."""
    app = create_app(engine, _cfg(None))
    hub = app.state.hub
    hub.on_contract(VALID, 1000.0, 1)
    hub.on_contract(VALID, 1030.0, 1)
    hub.on_contract(VALID, 1180.0, 1)  # 180 s after the first: all kept
    assert [t for t, _ in app.state.recent_rsa] == [1000.0, 1030.0, 1180.0]
    hub.on_contract(VALID, 1200.0, 1)
    assert [t for t, _ in app.state.recent_rsa] == [1030.0, 1180.0, 1200.0]


# ---------------------------------------------------------------------------------------------------- review #3
def test_shutdown_delivers_sentinel_to_full_websocket_queue(engine, tmp_path):
    app = create_app(engine, _cfg(tmp_path))
    q: asyncio.Queue = asyncio.Queue(maxsize=16)  # a slow client whose queue is full
    for k in range(16):
        q.put_nowait({"k": k})
    app.state.hub.subscribers.add(q)
    with TestClient(app):
        pass
    items = []
    while not q.empty():
        items.append(q.get_nowait())
    assert items and items[-1] is None  # the ws handler stops instead of waiting forever on q.get()


# ---------------------------------------------------------------------------------------------------- review #15.1
def test_log_not_left_open_when_udp_bind_fails(engine, tmp_path):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as busy:
        busy.bind(("127.0.0.1", 0))
        port = busy.getsockname()[1]
        for kw in ({"port": port}, {"telemetry_port": port}):
            app = create_app(engine, _cfg(tmp_path, **kw))
            with pytest.raises(OSError), TestClient(app):
                pass
            assert app.state.hub.log_file is None
            assert list(tmp_path.glob("msgs-*.jsonl")) == []


# ---------------------------------------------------------------------------------------------------- review #19
@dataclass
class ResettableEngine(StubEngine):
    def state(self, t: float) -> StubState:
        return StubState(t=t, status="no_drone" if self.resets else "tracking")


def test_reset_refreshes_served_state(tmp_path):
    eng = ResettableEngine()
    app = create_app(eng, _cfg(tmp_path, push_hz=0.1))  # next push loop tick in 10 s
    with TestClient(app) as client:
        assert client.get("/api/state").json()["state"]["status"] == "tracking"
        assert client.post("/api/track/reset").status_code == 200
        assert client.get("/api/state").json()["state"]["status"] == "no_drone"


def test_empty_journal_removed_at_shutdown_but_not_a_used_one(engine, tmp_path):
    """A run that received nothing leaves no empty msgs-*.jsonl in runs/ (HTTP port taken, no sender)."""
    with TestClient(create_app(engine, _cfg(tmp_path))):
        pass
    assert list(tmp_path.glob("msgs-*.jsonl")) == []
    app = create_app(engine, _cfg(tmp_path))
    with TestClient(app):
        app.state.hub.on_contract(b'{"src":"radar"}', 1.0, 5005)
    logs = list(tmp_path.glob("msgs-*.jsonl"))
    assert len(logs) == 1 and logs[0].stat().st_size > 0
