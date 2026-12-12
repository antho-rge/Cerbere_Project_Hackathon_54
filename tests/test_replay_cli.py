"""pf-replay (SPEC §7.14, L12)."""

from __future__ import annotations

import io
import json
import socket
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from pf.cli import replay
from pf.cli.fusion import build
from pf.cli.fusion import build_parser as fusion_parser
from pf.contract import RadarMsg, RsaMsg, encode
from pf.scenario import SCENARIOS
from pf.sim_msgs import generate


class FakeClock:
    def __init__(self, t: float = 100.0) -> None:
        self.t = t
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.t

    def sleep(self, dt: float) -> None:
        self.sleeps.append(dt)
        self.t += dt


def _write(path: Path, rows: list) -> Path:
    path.write_text("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in rows), encoding="utf-8")
    return path


RSA = '{"src":"rsa","t":1.0,"detected":false}\n'
TRUTH = '{"src":"truth","t":1.0,"present":false}\n'
SPEC = '{"src":"rsa_spectrum","t":1.0}\n'


def _run(path: Path, *argv: str, clock: FakeClock | None = None):
    clock = clock or FakeClock()
    sink: list = []
    err = io.StringIO()
    args = replay.build_parser().parse_args([str(path), *argv])
    code = replay.run(args, sink, clock=clock, sleep=clock.sleep, err=err)
    return code, sink, clock, err.getvalue()


def test_parser_defaults():
    a = replay.build_parser().parse_args(["x.jsonl"])
    assert (a.host, a.speed, a.loop, a.port, a.telemetry_port) == ("127.0.0.1", 1.0, False, None, None)


def test_keeps_gaps_ports_and_skips_bad_lines(tmp_path):
    log = _write(tmp_path / "m.jsonl", [
        {"t_rx": 10.0, "port": 5005, "raw": RSA},
        "not json",
        {"t_rx": 10.5, "port": 5006, "raw": TRUTH},
        {"t_rx": 11.5, "port": 5005, "raw": "garbage\n"},  # invalid contract line: replayed as is
        {"t_rx": 11.5, "port": 5006, "raw": SPEC},
    ])
    code, sink, clock, err = _run(log)
    assert code == 0
    assert sink == [(5005, RSA.encode()), (5006, TRUTH.encode()), (5005, b"garbage\n"), (5006, SPEC.encode())]
    assert clock.t == 101.5 and "1 ligne(s) illisible(s)" in err


def test_speed_and_port_remapping(tmp_path):
    # ephemeral ports in the log: classification by content, not by port number
    log = _write(tmp_path / "m.jsonl", [
        {"t_rx": 0.0, "port": 41000, "raw": RSA},
        {"t_rx": 2.0, "port": 41001, "raw": TRUTH},
        {"t_rx": 4.0, "port": 41000, "raw": RSA},
    ])
    code, sink, clock, _ = _run(log, "--speed", "4", "--port", "6000", "--telemetry-port", "6001")
    assert code == 0 and [p for p, _ in sink] == [6000, 6001, 6000]
    assert clock.t == 101.0
    code, sink, _, _ = _run(log, "--port", "6000", "--no-telemetry")
    assert [p for p, _ in sink] == [6000, 6000]
    code, sink, _, _ = _run(log)
    assert [p for p, _ in sink] == [41000, 41001, 41000]


def test_loop_and_max_seconds(tmp_path):
    log = _write(tmp_path / "m.jsonl", [{"t_rx": float(i), "port": 5005, "raw": RSA} for i in range(3)])
    code, sink, clock, _ = _run(log, "--loop", "--max-seconds", "10")
    assert code == 0
    # period = span 2 s + median gap 1 s: sends at 0,1,2,3,...,10 s
    assert len(sink) == 11 and clock.t == 110.0


def test_errors(tmp_path):
    assert _run(tmp_path / "absent.jsonl")[0] == 1
    assert _run(_write(tmp_path / "empty.jsonl", ["nope"]))[0] == 1
    assert _run(_write(tmp_path / "m.jsonl", [{"t_rx": 0, "port": 5005, "raw": RSA}]), "--speed", "0")[0] == 2


def _send(port: int, data: bytes) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(data, ("127.0.0.1", port))


def _fusion_args(tmp_path: Path, name: str):
    return fusion_parser().parse_args(
        ["--bind", "127.0.0.1", "--port", "0", "--telemetry-port", "0", "--http-port", "0",
         "--cal", str(tmp_path / "calibration.json"), "--log-dir", str(tmp_path / name)])


def _final_state(client: TestClient, log_dir: Path, n_datagrams: int) -> dict:
    """State once the server has received (and logged, one line each) every datagram sent."""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        logs = list(log_dir.glob("msgs-*.jsonl"))
        if logs and len(logs[0].read_text().splitlines()) >= n_datagrams:
            break
        time.sleep(0.02)
    return client.get("/api/state").json()["state"]


def test_replay_of_server_log_gives_same_verdict(tmp_path):
    """Server A logs a generated flight; pf-replay sends that log to server B; same final verdict."""
    speed = 10.0
    events = [(tv, it) for tv, it in generate(SCENARIOS["approach"], seed=0)
              if tv <= 20.0 and isinstance(it, (RsaMsg, RadarMsg))]

    _engine_a, _, app_a = build(_fusion_args(tmp_path, "a"))
    with TestClient(app_a) as client:
        port = app_a.state.udp_port
        t0 = time.monotonic()
        for tv, msg in events:
            delay = t0 + tv / speed - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            _send(port, encode(msg))
        state_a = _final_state(client, tmp_path / "a", len(events))
    log = next((tmp_path / "a").glob("msgs-*.jsonl"))
    assert state_a["verdict"] == "passive" and state_a["range_m"] is not None

    _engine_b, _, app_b = build(_fusion_args(tmp_path, "b"))
    with TestClient(app_b) as client:
        args = replay.build_parser().parse_args(
            [str(log), "--port", str(app_b.state.udp_port), "--telemetry-port", str(app_b.state.telemetry_port)])
        err = io.StringIO()
        th = threading.Thread(target=lambda: replay.run(args, err=err))
        th.start()
        th.join(timeout=15)
        assert not th.is_alive()
        state_b = _final_state(client, tmp_path / "b", len(log.read_text().splitlines()))
    assert "terminé" in err.getvalue()
    assert state_b["verdict"] == state_a["verdict"]
    assert state_b["detected"] == state_a["detected"]
    assert abs(state_b["range_m"] - state_a["range_m"]) < 0.25 * state_a["range_m"]
    replayed = next((tmp_path / "b").glob("msgs-*.jsonl"))
    raws = [json.loads(x)["raw"] for x in log.read_text().splitlines()]
    assert [json.loads(x)["raw"] for x in replayed.read_text().splitlines()] == raws
