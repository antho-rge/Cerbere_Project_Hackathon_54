from __future__ import annotations

import asyncio
import contextlib
import io
import json
import math
import os
import queue
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pf import calibration
from pf.cli import calibrate
from pf.cli import fusion as fusion_cli
from pf.cli.fusion import CalWatcher, build, build_parser, status_line
from pf.contract import RadarMsg, RsaMsg, encode
from pf.fusion.tracker import FusionEngine, SourceHealth
from pf.model import DEFAULT_MODELS
from pf.scenario import SCENARIOS
from pf.sim_msgs import generate

SRC_DIR = Path(__file__).resolve().parents[1] / "src"


def _send(port: int, data: bytes) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(data, ("127.0.0.1", port))


def _wait(pred, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


def _args(tmp_path: Path, *extra: str):
    return build_parser().parse_args(
        ["--bind", "127.0.0.1", "--port", "0", "--telemetry-port", "0", "--http-port", "0",
         "--cal", str(tmp_path / "calibration.json"), "--log-dir", str(tmp_path / "runs"), *extra]
    )


def _play(port: int, events: list, speed: float) -> None:
    """Send generated messages over UDP, time-compressed by `speed`."""
    prev = None
    for tv, item in events:
        if not isinstance(item, (RsaMsg, RadarMsg)):
            continue
        if prev is not None:
            time.sleep(max(0.0, (tv - prev) / speed))
        prev = tv
        _send(port, encode(item))


# --- pure helpers -------------------------------------------------------------------------------


def test_parser_defaults():
    a = build_parser().parse_args([])
    assert (a.bind, a.port, a.telemetry_port, a.http_port, a.http_host) == ("0.0.0.0", 5005, 5006, 8000, "127.0.0.1")
    assert a.cal == Path("runs/calibration.json") and a.log_dir == Path("runs")
    assert a.radar_v_sign == 1.0 and not a.no_http and not a.use_msg_time
    assert build_parser().parse_args(["--radar-v-sign", "-1"]).radar_v_sign == -1.0


def test_status_line_contents():
    st = FusionEngine().state(1000.0)
    line = status_line(st)
    assert "RAS" in line and "passif —" in line and "radar —" in line
    import dataclasses

    st2 = dataclasses.replace(
        st, verdict="confirmed", status="tracking", range_m=85.2, range_sigma_m=12.0, v_radial_mps=-3.8,
        approaching=True, eta_s=22.4,
        health={"rsa": SourceHealth(0.3, 2.0, 0.0, 0), "radar": SourceHealth(None, 0.0, None, 0)},
    )
    line2 = status_line(st2)
    assert "DRONE CONFIRMÉ" in line2
    assert "85 m ± 12 m" in line2
    assert "−3,8 m/s en approche" in line2 and "arrivée ≈ 22 s" in line2
    assert "passif 0,3 s" in line2 and "radar —" in line2
    st3 = dataclasses.replace(st2, status="coasting", approaching=False, v_radial_mps=2.0)
    assert "sans mesure récente" in status_line(st3) and "s'éloigne" in status_line(st3)


def test_build_uses_calibration_file_and_radar_sign(tmp_path):
    cal = tmp_path / "calibration.json"
    calibration.add_point(cal, "5g8", calibration.CalPoint(20.0, -60.0, 1.0, 10, 0.0))
    engine, cfg, _app = build(_args(tmp_path, "--radar-v-sign", "-1", "--use-msg-time"))
    assert engine.cfg.radar_v_sign == -1.0
    assert engine._models["5g8"] == calibration.load(cal)["5g8"] != DEFAULT_MODELS["5g8"]
    assert cfg.use_msg_time and cfg.port == 0 and cfg.log_dir == tmp_path / "runs"
    assert build(_args(tmp_path, "--no-log"))[1].log_dir is None


@dataclass
class _ModelSpy:
    calls: list = field(default_factory=list)

    def set_models(self, models):
        self.calls.append(models)


def test_cal_watcher_reloads_on_mtime_change(tmp_path):
    cal = tmp_path / "calibration.json"
    spy = _ModelSpy()
    w = CalWatcher(spy, cal)  # type: ignore[arg-type]
    assert not w.poll()
    calibration.add_point(cal, "5g8", calibration.CalPoint(20.0, -60.0, 1.0, 10, 0.0))
    assert w.poll() and len(spy.calls) == 1
    assert spy.calls[0]["5g8"].p0_dbm == pytest.approx(-60.0 + 20 * math.log10(20.0))
    assert not w.poll()
    os.utime(cal, ns=(0, w.mtime + 1_000_000_000))
    assert w.poll() and len(spy.calls) == 2
    cal.unlink()  # deleted file: back to defaults
    assert w.poll() and spy.calls[-1] == DEFAULT_MODELS


# --- pf-fusion with the real engine, in-process -------------------------------------------------


def test_fusion_app_verdicts_from_generated_messages(tmp_path):
    engine, _cfg, app = build(_args(tmp_path))
    assert isinstance(engine, FusionEngine)
    events = list(generate(SCENARIOS["demo"], seed=0))

    def window(a, b):
        return [(tv, it) for tv, it in events if a <= tv <= b]

    def verdict(client):
        return client.get("/api/state").json()["state"]["verdict"]

    with TestClient(app) as client:
        port = app.state.udp_port
        assert port and port not in (5005, 5006, 8000)
        _play(port, window(0.0, 4.0), speed=20.0)
        assert _wait(lambda: engine.state(time.time()).health["rsa"].age_s is not None)
        time.sleep(0.3)
        assert verdict(client) == "none"

        _play(port, window(30.0, 34.0), speed=20.0)
        assert _wait(lambda: verdict(client) == "passive"), client.get("/api/state").json()

        _play(port, window(66.0, 70.0), speed=20.0)
        assert _wait(lambda: verdict(client) == "confirmed"), client.get("/api/state").json()
        state = client.get("/api/state").json()["state"]
        # radar at ~15-25 m: the fused range must follow it (review #16.6; < 100 m passed even without the radar)
        assert state["range_m"] is not None and 0 < state["range_m"] < 35, state
        assert state["range_sigma_m"] is not None and state["range_sigma_m"] < 5, state
        assert state["health"]["radar"]["age_s"] is not None
        assert client.get("/api/calibration").status_code == 200
    logs = list((tmp_path / "runs").glob("msgs-*.jsonl"))
    assert len(logs) == 1 and logs[0].stat().st_size > 0


# --- pf-calibrate fit-log (no server) -----------------------------------------------------------


def _write_log(path: Path, t0: float, powers: list[float]) -> None:
    lines = []
    for i, p in enumerate(powers):
        msg = RsaMsg(t=t0 + i, detected=True, f_center_hz=5.8e9, bw_hz=1e7, p_dbm=p, range_m=50.0, range_sigma_m=30.0)
        lines.append({"t_rx": t0 + i, "port": 5005, "raw": encode(msg).decode()})
    lines.append({"t_rx": t0 + 1.5, "port": 5005, "raw": '{"src":"rsa","t":1,"detected":false}\n'})
    lines.append({"t_rx": t0 + 2.5, "port": 5006, "raw": '{"src":"truth","t":1,"present":true}\n'})
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\nnot json\n", encoding="utf-8")


def test_fit_log_adds_point_to_cal_file(tmp_path):
    log = tmp_path / "msgs-x.jsonl"
    cal = tmp_path / "cal.json"
    t0 = 1_797_066_000.0
    _write_log(log, t0, [-50.0] * 3 + [-60.0, -61.0, -59.0, -60.0, -62.0, -60.5] + [-40.0] * 3)
    out = io.StringIO()
    rc = calibrate.main(["fit-log", str(log), "--ground", "20", "--alt", "10", "--from", str(t0 + 3),
                         "--to", str(t0 + 8), "--cal", str(cal)], out=out)
    assert rc == 0, out.getvalue()
    pts = calibration.load_points(cal)["5g8"]
    assert len(pts) == 1 and pts[0].n_samples == 6 and pts[0].p_dbm == -60.25
    assert pts[0].range_m == pytest.approx(math.hypot(20, 10))
    assert "Point ajouté (5g8)" in out.getvalue()


def test_fit_log_local_clock_times_and_errors(tmp_path, capsys):
    log = tmp_path / "msgs-x.jsonl"
    cal = tmp_path / "cal.json"
    t0 = float(int(time.time()) - 3600)
    _write_log(log, t0, [-60.0] * 8)
    hms = time.strftime("%H:%M:%S", time.localtime(t0 + 2))
    assert calibrate.parse_time(hms, t0) == pytest.approx(t0 + 2)
    # too few detected messages in the window
    rc = calibrate.main(["fit-log", str(log), "--ground", "20", "--alt", "10", "--from", str(t0),
                         "--to", str(t0 + 2), "--cal", str(cal)])
    assert rc == 1 and not cal.exists()
    assert "pas assez de mesures" in capsys.readouterr().err
    assert calibrate.main(["fit-log", str(tmp_path / "absent.jsonl"), "--ground", "1", "--alt", "1",
                           "--from", "0", "--to", "1", "--cal", str(cal)]) == 1
    assert calibrate.main(["fit-log", str(log), "--ground", "1", "--alt", "1",
                           "--from", "midi", "--to", "1", "--cal", str(cal)]) == 1


def test_calibrate_unreachable_server_exits_1(capsys):
    with socket.socket() as s:  # a closed local port
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert calibrate.main(["--url", f"http://127.0.0.1:{port}", "show"]) == 1
    assert "injoignable" in capsys.readouterr().err


# --- real server process + pf-calibrate show/add/reset --------------------------------------------


def _reader(stream, q: queue.Queue) -> None:
    for line in stream:
        q.put(line)
    q.put(None)


def _fusion_cmd(*extra: str) -> list[str]:
    return [sys.executable, "-m", "pf.cli.fusion", "--bind", "127.0.0.1", "--port", "0", "--telemetry-port", "0",
            "--http-port", "0", *extra]  # fmt: skip


@pytest.fixture(scope="module", autouse=True)
def fusion_procs(request, tmp_path_factory):
    """pf-fusion subprocesses of the process tests below, started with the module.

    Their start-up (interpreter, imports, sockets) then overlaps the in-process tests instead of being
    waited for one after the other; each test still drives and checks its own process.
    """
    selected = {it.name for it in request.session.items if it.module is sys.modules[__name__]}
    env = {**os.environ, "PYTHONPATH": str(SRC_DIR), "PYTHONUNBUFFERED": "1"}
    procs: dict = {}
    if "test_real_server_with_pf_calibrate" in selected:
        tmp = tmp_path_factory.mktemp("real_server")
        proc = subprocess.Popen(
            _fusion_cmd("--cal", str(tmp / "calibration.json"), "--log-dir", str(tmp / "runs"), "--max-seconds", "120"),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env,
        )  # fmt: skip
        q: queue.Queue = queue.Queue()
        threading.Thread(target=_reader, args=(proc.stdout, q), daemon=True).start()
        procs["real_server"] = (proc, q, tmp / "calibration.json")
    if "test_process_max_seconds_zero_exit_0" in selected:
        tmp = tmp_path_factory.mktemp("max_seconds_zero")
        procs["max_seconds_zero"] = subprocess.Popen(
            _fusion_cmd("--no-log", "--cal", str(tmp / "c.json"), "--max-seconds", "0"),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
        )  # fmt: skip
    yield procs
    for entry in procs.values():
        proc = entry[0] if isinstance(entry, tuple) else entry
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.stderr is not None:
            proc.stderr.close()


def test_real_server_with_pf_calibrate(fusion_procs, capsys):
    proc, q, cal = fusion_procs["real_server"]
    lines: list[str] = []
    stop = threading.Event()
    try:
        url = udp = None
        deadline = time.monotonic() + 20
        while (url is None or udp is None) and time.monotonic() < deadline:
            try:
                line = q.get(timeout=0.5)
            except queue.Empty:
                continue
            assert line is not None, "".join(lines)
            lines.append(line)
            if m := re.search(r"Tableau de bord : (http://\S+?)/?$", line.strip()):
                url = m.group(1)
            if m := re.search(r"contrat [\d.]+:(\d+)", line):
                udp = int(m.group(1))
        assert url and udp, "".join(lines)
        url = url.replace("localhost", "127.0.0.1")

        def feed():
            i = 0
            while not stop.is_set():
                p = -60.0 + (i % 5) * 0.5
                _send(udp, encode(RsaMsg(t=time.time(), detected=True, f_center_hz=5.8e9, bw_hz=1e7, p_dbm=p)))
                i += 1
                time.sleep(0.05)

        th = threading.Thread(target=feed, daemon=True)
        th.start()

        assert calibrate.main(["--url", url, "show"]) == 0
        out = capsys.readouterr().out
        assert "5g8 : P0 = −32,0 dBm" in out and "défaut" in out

        assert calibrate.main(["--url", url, "add", "--ground", "20", "--alt", "10", "--seconds", "1"]) == 0
        out = capsys.readouterr().out
        assert "Point ajouté (5g8)" in out
        assert cal.exists() and len(calibration.load_points(cal)["5g8"]) == 1

        assert calibrate.main(["--url", url, "show"]) == 0
        out = capsys.readouterr().out
        assert "calibré" in out and "1 point(s)" in out

        assert calibrate.main(["--url", url, "reset", "--band", "5g8"]) == 0
        assert "5g8" not in calibration.load_points(cal)

        stop.set()
        th.join()
        # the collection window starts at the request (lookback 0): only datagrams already in flight
        # could land in it, so a short pause is enough (no need to wait for any freshness timeout)
        time.sleep(0.3)
        assert calibrate.main(["--url", url, "add", "--ground", "20", "--alt", "10", "--seconds", "0.2"]) == 1
        assert "409" in capsys.readouterr().err

        proc.send_signal(signal.SIGINT)
        assert proc.wait(timeout=10) == 0
    finally:
        stop.set()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    while (line := q.get(timeout=2)) is not None:
        lines.append(line)
    text = "".join(lines)
    assert "DRONE DÉTECTÉ" in text  # console status lines
    assert "pf-fusion arrêté." in text
    assert "Traceback" not in text


# --- start-up / shutdown races (review #2) --------------------------------------------------------


def _run_fusion(args, during=None) -> tuple[int, str, list]:
    """asyncio.run(fusion.run(args)); `during(loop)` is called once the loop runs. Returns rc, output,
    and the tasks still pending when run() returned (must be none)."""
    out = io.StringIO()
    leftovers: list = []

    async def main() -> int:
        if during is not None:
            during(asyncio.get_running_loop())
        rc = await fusion_cli.run(args, out)
        leftovers.extend(t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done())
        return rc

    rc = asyncio.run(asyncio.wait_for(main(), 15))
    return rc, out.getvalue(), leftovers


@pytest.mark.parametrize("extra", [(), ("--no-http",)])
def test_max_seconds_zero_stops_cleanly(tmp_path, extra):
    rc, text, leftovers = _run_fusion(_args(tmp_path, "--no-log", "--max-seconds", "0", *extra))
    assert rc == 0, text
    assert "pf-fusion arrêté." in text
    assert leftovers == []


@pytest.mark.parametrize("delay", [0.0, 0.01, 0.05, 0.2])
def test_sigint_during_startup_stops_cleanly(tmp_path, delay):
    def during(loop):
        loop.call_later(delay, os.kill, os.getpid(), signal.SIGINT)

    rc, text, leftovers = _run_fusion(_args(tmp_path, "--no-log", "--max-seconds", "30"), during)
    assert rc == 0, text
    assert "pf-fusion arrêté." in text
    assert leftovers == []


@pytest.mark.parametrize("delay", [0.0, 0.01, 0.05])
def test_cancel_during_startup_leaves_no_task(tmp_path, delay):
    args = _args(tmp_path, "--no-log", "--max-seconds", "30")
    leftovers: list = []

    async def main() -> None:
        task = asyncio.create_task(fusion_cli.run(args, io.StringIO()))
        await asyncio.sleep(delay)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await asyncio.sleep(0)
        leftovers.extend(t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done())

    asyncio.run(asyncio.wait_for(main(), 15))
    assert leftovers == []


def test_max_seconds_timer_cancelled(tmp_path, monkeypatch):
    handles: list = []
    real = asyncio.BaseEventLoop.call_later

    def spy(self, delay, cb, *a, **kw):
        h = real(self, delay, cb, *a, **kw)
        if delay == 30:
            handles.append(h)
            # SIGINT as soon as the timer exists (condition, not a fixed 0.3 s wait)
            real(self, 0.0, os.kill, os.getpid(), signal.SIGINT)
        return h

    monkeypatch.setattr(asyncio.BaseEventLoop, "call_later", spy)

    rc, _, _ = _run_fusion(_args(tmp_path, "--no-log", "--max-seconds", "30"))
    assert rc == 0
    assert len(handles) == 1 and handles[0].cancelled()


def test_http_port_busy_exits_1_without_traceback(tmp_path):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        args = _args(tmp_path, "--no-log", "--max-seconds", "10")
        args.http_port = busy.getsockname()[1]
        rc, text, leftovers = _run_fusion(args)
    assert rc == 1
    assert "Erreur" in text
    assert leftovers == []


def test_process_max_seconds_zero_exit_0(fusion_procs):
    proc = fusion_procs["max_seconds_zero"]
    out, err = proc.communicate(timeout=30)
    assert proc.returncode == 0, out + err
    assert "Traceback" not in out + err
    assert "pf-fusion arrêté." in out
