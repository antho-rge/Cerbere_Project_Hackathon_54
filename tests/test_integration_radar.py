"""I1 — live integration with the real radar simulator (`radar fake` of the radar chain repository).

Unlike `test_radar_compat.py` (frozen captures), this test runs the radar chain's own simulator as a subprocess:
`uv run --no-sync radar fake --scenario flyby` (cwd = radar repository, read only: never `uv sync` there) sends real
contract messages to a real `pf-fusion` on ephemeral ports, while `pf-detect --source sim --scenario radar_flyby --loop`
plays the passive chain on the same drone and the same time origin (the `t` of radar fake's first stdout line), with a
reference learned beforehand on scenario "none" (no drone), as `scripts/demo_full.sh` does.

`radar fake flyby` starts at 45 m and closes at 5 m/s; with its default threshold (13 dB, SNR model 16 dB at 22 m,
-40 dB/decade) it detects below about 26 m, i.e. from t ≈ 3.8 s, and needs 2 detections within 1 s for presence.
So "confirmed" arrives about 4–6 s after start (uv start-up included); the fused range must then agree with the
radar range (median relative gap < 30 %). Skipped when the radar repository or its
`.venv` is missing. Repository location: `PF_RADAR_DIR`, default `../radar` next to the passive-fusion checkout.
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src"
FIXED_PORTS = {5005, 5006, 8000}
CONFIRM_TIMEOUT_S = 11.0


def _radar_dir() -> Path | None:
    """The radar chain repository: PF_RADAR_DIR, else the `radar` sibling of the main passive-fusion checkout."""
    env = os.environ.get("PF_RADAR_DIR")
    candidates = [Path(env)] if env else []
    # ROOT may be a worktree (.../passive-fusion/.claude/worktrees/<name>): also look next to the main checkout.
    for parent in (ROOT, *ROOT.parents):
        candidates.append(parent.parent / "radar")
        if parent.name == "passive-fusion":
            break
    for c in candidates:
        if (c / "pyproject.toml").is_file() and (c / ".venv").is_dir():
            return c
    return None


RADAR_DIR = _radar_dir()


def _cmd(name: str, module: str) -> list[str]:
    script = Path(sys.executable).parent / name
    return [str(script)] if script.exists() else [sys.executable, "-m", module]


def _env() -> dict[str, str]:
    path = os.environ.get("PYTHONPATH")
    return {**os.environ, "PYTHONUNBUFFERED": "1",
            "PYTHONPATH": str(SRC_DIR) + (os.pathsep + path if path else "")}


def _radar_env() -> dict[str, str]:
    """Environment for the radar repository: no passive-fusion virtualenv or PYTHONPATH leaking into it."""
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH", "UV_PROJECT_ENVIRONMENT")}
    return {**env, "PYTHONUNBUFFERED": "1"}


def _reader(stream, q: queue.Queue) -> None:
    for line in stream:
        q.put(line)
    q.put(None)


def _stop(proc: subprocess.Popen) -> int | None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    return proc.returncode


def _get_state(url: str) -> dict:
    with urllib.request.urlopen(url + "/api/state", timeout=2) as r:
        return json.loads(r.read())["state"]


def _start_fusion(tmp_path: Path, procs: list[subprocess.Popen]) -> tuple[str, int, int, list[str]]:
    fusion = subprocess.Popen(
        [*_cmd("pf-fusion", "pf.cli.fusion"), "--bind", "127.0.0.1", "--port", "0", "--telemetry-port", "0",
         "--http-port", "0", "--cal", str(tmp_path / "calibration.json"), "--log-dir", str(tmp_path / "runs"),
         "--max-seconds", "30"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=_env(),
    )  # fmt: skip
    procs.append(fusion)
    q: queue.Queue = queue.Queue()
    threading.Thread(target=_reader, args=(fusion.stdout, q), daemon=True).start()
    lines: list[str] = []
    url = udp = tel = None
    deadline = time.monotonic() + 10
    while (url is None or udp is None) and time.monotonic() < deadline:
        try:
            line = q.get(timeout=0.2)
        except queue.Empty:
            continue
        assert line is not None, "pf-fusion s'est arrêté :\n" + "".join(lines)
        lines.append(line)
        if m := re.search(r"Tableau de bord : (http://\S+?)/?$", line.strip()):
            url = m.group(1).replace("localhost", "127.0.0.1")
        if m := re.search(r"contrat [\d.]+:(\d+), annexe [\d.]+:(\d+)", line):
            udp, tel = int(m.group(1)), int(m.group(2))
    assert url and udp and tel, "".join(lines)
    assert not {udp, tel, int(url.rsplit(":", 1)[1])} & FIXED_PORTS
    return url, udp, tel, lines


def _reference(tmp_path: Path) -> Path:
    """Detector reference learned without any drone (scenario "none"), offline, like scripts/demo_full.sh."""
    from pf.cli.detect import build_parser, run

    ref = tmp_path / "reference.npz"
    args = build_parser().parse_args(
        ["--source", "sim", "--scenario", "none", "--no-realtime", "--t0", "0", "--baseline", "10",
         "--max-seconds", "11", "--save-ref", str(ref), "--cal", str(tmp_path / "calibration.json")]
    )  # fmt: skip
    assert run(args, [], [], log=lambda _: None) == 0 and ref.is_file()
    return ref


@pytest.mark.skipif(RADAR_DIR is None, reason="dépôt radar (ou son .venv) absent : PF_RADAR_DIR ou ../radar")
@pytest.mark.skipif(shutil.which("uv") is None, reason="uv introuvable")
def test_real_radar_fake_and_passive_reach_confirmed_and_agree_on_range(tmp_path):
    """radar fake flyby + pf-detect radar_flyby on the radar's time origin, as scripts/demo_full.sh does."""
    assert RADAR_DIR is not None
    procs: list[subprocess.Popen] = []
    t_start = time.monotonic()
    try:
        ref = _reference(tmp_path)
        url, udp, tel, lines = _start_fusion(tmp_path, procs)
        radar = subprocess.Popen(
            ["uv", "run", "--no-sync", "radar", "fake", "--scenario", "flyby", "--seed", "1", "--duration", "15",
             "--stdout", "--host", "127.0.0.1", "--port", str(udp)],
            cwd=RADAR_DIR, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_radar_env(),
        )  # fmt: skip
        procs.append(radar)
        rq: queue.Queue = queue.Queue()
        threading.Thread(target=_reader, args=(radar.stdout, rq), daemon=True).start()  # also drains the pipe
        first = rq.get(timeout=8)
        assert first is not None, radar.stderr.read() if radar.stderr else ""
        t0 = json.loads(first)["t"]  # radar fake scenario time 0
        passive = subprocess.Popen(
            [*_cmd("pf-detect", "pf.cli.detect"), "--source", "sim", "--scenario", "radar_flyby", "--loop",
             "--t0", f"{t0:.3f}", "--ref", str(ref), "--cal", str(tmp_path / "calibration.json"),
             "--port", str(udp), "--telemetry-port", str(tel)],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, env=_env(),
        )  # fmt: skip
        procs.append(passive)

        seen: set[str] = set()
        confirmed: list[dict] = []
        st: dict = {}
        while time.monotonic() - t_start < CONFIRM_TIMEOUT_S and len(confirmed) < 6:
            st = _get_state(url)
            seen.add(st["verdict"])
            radar_h = st["health"].get("radar") or {}
            if st["verdict"] == "confirmed" and radar_h.get("age_s") is not None and st["radar_range_m"]:
                confirmed.append(st)
            assert radar.poll() is None, "radar fake s'est arrêté :\n" + (radar.stderr.read() if radar.stderr else "")
            assert passive.poll() is None, "pf-detect s'est arrêté :\n" + (passive.stderr.read() if passive.stderr else "")
            time.sleep(0.2)
        assert confirmed, f"pas de verdict « confirmé » en {CONFIRM_TIMEOUT_S:.0f} s (vus : {seen}) : {st}"

        last = confirmed[-1]
        health = last["health"]
        assert health["radar"]["errors"] == 0, health
        assert health["rsa"]["errors"] == 0, health
        assert "unknown" not in health, health
        # radar pill alive: the dashboard shows it green when age_s <= 2 s (app.js SILENT_S)
        assert health["radar"]["age_s"] <= 2.0 and health["radar"]["rate_hz"] > 3.0, health
        assert set(last["sources"]) == {"rsa", "radar"}, last
        # same drone for both chains: the fused range agrees with the radar range (radar sigma up to ~5 m at 26 m)
        rel = sorted(abs(s["range_m"] - s["radar_range_m"]) / s["radar_range_m"] for s in confirmed)
        assert rel[len(rel) // 2] < 0.3, [(s["range_m"], s["radar_range_m"]) for s in confirmed]

        _stop(radar)  # radar fake has no SIGTERM handler (uv forwards it): exit code not checked
        assert radar.returncode is not None
        assert _stop(passive) == 0, passive.stderr.read() if passive.stderr else ""
        assert _stop(procs[0]) == 0, "".join(lines)
    finally:
        for p in procs:
            _stop(p)
            for stream in (p.stdout, p.stderr):
                if stream is not None:
                    stream.close()
    assert all(p.poll() is not None for p in procs)
    assert time.monotonic() - t_start < 15.0
