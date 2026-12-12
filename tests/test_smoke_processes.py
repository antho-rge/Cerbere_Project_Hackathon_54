"""L12 smoke test: pf-fusion + pf-sim as real subprocesses on ephemeral ports (SPEC §9.3)."""

from __future__ import annotations

import json
import os
import queue
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import pytest

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
FIXED_PORTS = {5005, 5006, 8000}


def _cmd(name: str, module: str) -> list[str]:
    """Installed console script next to the interpreter if present, else `python -m module`."""
    script = Path(sys.executable).parent / name
    return [str(script)] if script.exists() else [sys.executable, "-m", module]


def _env() -> dict[str, str]:
    path = os.environ.get("PYTHONPATH")
    return {**os.environ, "PYTHONUNBUFFERED": "1",
            "PYTHONPATH": str(SRC_DIR) + (os.pathsep + path if path else "")}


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
        return json.loads(r.read())


def _start_fusion(tmp_path: Path, procs: list[subprocess.Popen]) -> tuple[subprocess.Popen, list[str], str, int, int]:
    """pf-fusion on ephemeral ports; returns (proc, output lines so far, url, contract port, annex port)."""
    fusion = subprocess.Popen(
        [*_cmd("pf-fusion", "pf.cli.fusion"), "--bind", "127.0.0.1", "--port", "0", "--telemetry-port", "0",
         "--http-port", "0", "--cal", str(tmp_path / "calibration.json"), "--log-dir", str(tmp_path / "runs"),
         "--max-seconds", "120"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=_env(),
    )  # fmt: skip
    procs.append(fusion)
    q: queue.Queue = queue.Queue()
    threading.Thread(target=_reader, args=(fusion.stdout, q), daemon=True).start()

    lines: list[str] = []
    url = udp = tel = None
    deadline = time.monotonic() + 20
    while (url is None or udp is None) and time.monotonic() < deadline:
        try:
            line = q.get(timeout=0.5)
        except queue.Empty:
            continue
        assert line is not None, "pf-fusion s'est arrêté :\n" + "".join(lines)
        lines.append(line)
        if m := re.search(r"Tableau de bord : (http://\S+?)/?$", line.strip()):
            url = m.group(1).replace("localhost", "127.0.0.1")
        if m := re.search(r"contrat [\d.]+:(\d+), annexe [\d.]+:(\d+)", line):
            udp, tel = int(m.group(1)), int(m.group(2))
    assert url and udp and tel, "".join(lines)
    http_port = int(url.rsplit(":", 1)[1])
    assert not {udp, tel, http_port} & FIXED_PORTS
    return fusion, lines, url, udp, tel


def _wait_detection(url: str, timeout: float, *, with_range: bool = False) -> dict:
    t_start = time.monotonic()
    while time.monotonic() - t_start < timeout:
        st = _get_state(url)["state"]
        if st["detected"] and (not with_range or st["range_m"] is not None):
            return st
        time.sleep(0.2)
    raise AssertionError(f"pas de détection en {timeout:.0f} s : {_get_state(url)}")


def _close_all(procs: list[subprocess.Popen]) -> None:
    for p in procs:
        _stop(p)
        for stream in (p.stdout, p.stderr):
            if stream is not None:
                stream.close()


def _check_fusion_and_sim(tmp_path: Path) -> None:
    procs: list[subprocess.Popen] = []
    try:
        fusion, lines, url, udp, tel = _start_fusion(tmp_path, procs)
        sim = subprocess.Popen(
            [*_cmd("pf-sim", "pf.cli.sim"), "--scenario", "approach", "--speed", "10",
             "--port", str(udp), "--telemetry-port", str(tel)],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, env=_env(),
        )  # fmt: skip
        procs.append(sim)

        detected = _wait_detection(url, 15)
        # the passive chain speaks first (150 m, radar range 30 m): never radar alone
        assert detected["verdict"] in ("passive", "confirmed"), detected

        # the server logs what it received
        logs = list((tmp_path / "runs").glob("msgs-*.jsonl"))
        assert len(logs) == 1 and logs[0].stat().st_size > 0

        assert sim.poll() is None, "pf-sim s'est arrêté trop tôt"
        assert _stop(sim) == 0, sim.stderr.read() if sim.stderr else ""  # SIGTERM: clean exit 0
        assert _stop(fusion) == 0, "".join(lines)
    finally:
        _close_all(procs)
    assert all(p.poll() is not None for p in procs)


def _check_fusion_and_detect_sim(tmp_path: Path) -> None:
    """pf-detect --source sim (spectra -> detector -> contract) into a real pf-fusion (review #16.5)."""
    procs: list[subprocess.Popen] = []
    try:
        fusion, lines, url, udp, tel = _start_fusion(tmp_path, procs)
        # demo: drone on at t = 10 s. With t0 12 s in the past, the 2 s reference and the first drone
        # frames are processed at once (elapsed frames are processed but not sent): the drone is
        # reported as soon as pf-detect reaches real time, instead of after a fixed wait.
        t0 = time.time() - 12.0
        detect = subprocess.Popen(
            [*_cmd("pf-detect", "pf.cli.detect"), "--source", "sim", "--scenario", "demo", "--baseline", "2",
             "--t0", f"{t0:.3f}", "--cal", str(tmp_path / "calibration.json"),
             "--port", str(udp), "--telemetry-port", str(tel)],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, env=_env(),
        )  # fmt: skip
        procs.append(detect)

        detected = _wait_detection(url, 20, with_range=True)
        assert detected["verdict"] == "passive", detected
        assert 50 < detected["range_m"] < 800, detected

        assert detect.poll() is None, "pf-detect s'est arrêté trop tôt"
        rc = _stop(detect)
        err = detect.stderr.read() if detect.stderr else ""
        assert rc == 0, err
        assert "DRONE" in err and "Traceback" not in err
        assert _stop(fusion) == 0, "".join(lines)
    finally:
        _close_all(procs)
    assert all(p.poll() is not None for p in procs)


# --------------------------------------------------------------------------- scripts (review #1, #14)

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"


def _bash(snippet: str, timeout: float = 20) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", snippet], check=False, capture_output=True, text=True, timeout=timeout)


def _extract(script: str, func: str) -> str:
    """Source of one shell function of `script` (from `name() {` to the closing `}` line)."""
    lines = (SCRIPTS_DIR / script).read_text().splitlines()
    start = lines.index(f"{func}() {{")
    end = lines.index("}", start)
    return "\n".join(lines[start : end + 1])


def _check_stop_children(script: str) -> None:
    """A child that ignores SIGTERM is SIGKILLed after STOP_WAIT_S; a polite one exits on TERM."""
    snippet = _extract(script, "stop_children") + """
STOP_WAIT_S=1
READY=$(mktemp -u)
bash -c 'trap "" TERM; : > "$1"; while true; do sleep 0.05; done' _ "$READY" & STUCK=$!
sleep 30 & POLITE=$!
PIDS=("$STUCK" "$POLITE")
until [[ -e $READY ]]; do sleep 0.01; done  # TERM trap installed (condition, not a fixed wait)
rm -f "$READY"
start=$SECONDS
stop_children
if kill -0 "$STUCK" 2>/dev/null || kill -0 "$POLITE" 2>/dev/null; then echo ALIVE; exit 1; fi
echo "took $((SECONDS - start))"
"""
    r = _bash(snippet)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "kill -9" in r.stderr
    assert int(r.stdout.split()[-1]) <= 2


def _check_script_error_code(script: str) -> None:
    """HTTP port already taken: pf-fusion exits 1 and so must the script (not 0), without pf-detect."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        # UDP port 0: pf-fusion binds ephemeral ports itself (no free-port probe, no TOCTOU race)
        env = {**_env(), "PF_PORT": "0", "PF_TELEMETRY_PORT": "0",
               "PF_HTTP_PORT": str(busy.getsockname()[1]),
               "PF_SOURCE": "replay"}  # never a real receiver, even if the script went on  # fmt: skip
        r = subprocess.run(["bash", str(SCRIPTS_DIR / script)], check=False, capture_output=True,
                           text=True, timeout=30, env=env, stdin=subprocess.DEVNULL)  # fmt: skip
    out = r.stdout + r.stderr
    assert r.returncode == 1, out
    assert "pf-fusion n'a pas démarré" in out
    assert "pf-detect s'est arrêté" not in out


def _free_ports() -> tuple[int, int, int]:
    """Two UDP ports and one TCP port, all bound at once (so distinct), released just before use."""
    socks = [socket.socket(socket.AF_INET, t) for t in (socket.SOCK_DGRAM, socket.SOCK_DGRAM, socket.SOCK_STREAM)]
    try:
        for s in socks:
            s.bind(("127.0.0.1", 0))
        return tuple(s.getsockname()[1] for s in socks)  # type: ignore[return-value]
    finally:
        for s in socks:
            s.close()


def _check_demo_sim_isolated_calibration(tmp_path: Path) -> None:
    """Final review #8: demo_sim.sh uses a temporary calibration file (never runs/calibration.json), removed on stop."""
    udp, tel, http = _free_ports()
    env = {**_env(), "PF_PORT": str(udp), "PF_TELEMETRY_PORT": str(tel), "PF_HTTP_PORT": str(http),
           "TMPDIR": str(tmp_path)}  # fmt: skip
    proc = subprocess.Popen(["bash", str(SCRIPTS_DIR / "demo_sim.sh")], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, env=env, stdin=subprocess.DEVNULL,
                            start_new_session=True)  # fmt: skip
    try:
        data = None
        deadline = time.monotonic() + 20
        while data is None and time.monotonic() < deadline and proc.poll() is None:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{http}/api/calibration", timeout=1) as r:
                    data = json.loads(r.read())
            except OSError:
                time.sleep(0.1)
        assert data is not None, f"demo_sim.sh n'a pas démarré (code {proc.poll()})"
        path = Path(data["path"])
        assert path.parent.parent == tmp_path and path.parent.name.startswith("pf-demo-sim."), path
        proc.send_signal(signal.SIGTERM)
        out, _ = proc.communicate(timeout=15)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)  # the script and all its children
            proc.communicate(timeout=10)
    assert proc.returncode == 0, out
    assert not path.parent.exists()


def _check_sim_scripts_never_use_field_calibration(_arg: str) -> None:
    for script in ("demo_sim.sh", "demo_full.sh"):
        text = (SCRIPTS_DIR / script).read_text()
        assert "runs/calibration.json\"" not in text and "--cal runs/" not in text, script
        for line in text.splitlines():
            if line.lstrip().startswith(('"$BIN/pf-fusion"', '"$BIN/pf-detect"')):
                assert '--cal "$CAL"' in line, (script, line)
    tmux = (SCRIPTS_DIR / "demo_tmux.sh").read_text()
    sim = tmux[tmux.index("    sim)"): tmux.index("    live)")]
    assert "mktemp" in sim and "--cal $CAL" in sim
    assert '"$BIN/pf-fusion --cal $CAL ' in tmux


# --------------------------------------------------------------------------- tests
#
# These checks spend most of their time waiting on other processes (start-up, detection, shell
# timeouts), not on CPU. The module fixture starts every selected check at once in a thread; each
# test then waits for its own check, which re-raises its assertion error, if any, unchanged.

SCRIPTS = ["demo_sim.sh", "run_live.sh"]
_CHECKS: dict[str, tuple] = {
    "test_fusion_and_sim_processes_detect_and_stop_cleanly": (_check_fusion_and_sim, "tmp"),
    "test_fusion_and_detect_sim_processes_detect_and_stop_cleanly": (_check_fusion_and_detect_sim, "tmp"),
    **{f"test_stop_children_kills_survivors_after_wait[{s}]": (_check_stop_children, s) for s in SCRIPTS},
    **{f"test_script_keeps_error_code_when_fusion_cannot_start[{s}]": (_check_script_error_code, s) for s in SCRIPTS},
    "test_demo_sim_uses_isolated_calibration": (_check_demo_sim_isolated_calibration, "tmp"),
    "test_sim_scripts_never_use_field_calibration": (_check_sim_scripts_never_use_field_calibration, ""),
}  # fmt: skip


@pytest.fixture(scope="module")
def checks(request, tmp_path_factory):
    names = [it.name for it in request.session.items if it.module is sys.modules[__name__] and it.name in _CHECKS]
    with ThreadPoolExecutor(max_workers=max(1, len(names))) as pool:
        futures: dict[str, Future] = {}
        for name in names:
            fn, arg = _CHECKS[name]
            futures[name] = pool.submit(fn, tmp_path_factory.mktemp("smoke") if arg == "tmp" else arg)
        yield futures


def _wait_check(checks: dict[str, Future], name: str) -> None:
    checks[name].result(timeout=90)


def test_fusion_and_sim_processes_detect_and_stop_cleanly(checks, request):
    _wait_check(checks, request.node.name)


def test_fusion_and_detect_sim_processes_detect_and_stop_cleanly(checks, request):
    _wait_check(checks, request.node.name)


@pytest.mark.parametrize("script", SCRIPTS)
def test_stop_children_kills_survivors_after_wait(checks, request, script):
    _wait_check(checks, request.node.name)


@pytest.mark.parametrize("script", SCRIPTS)
def test_script_keeps_error_code_when_fusion_cannot_start(checks, request, script):
    _wait_check(checks, request.node.name)


# --------------------------------------------------------------------------- final review #4.1: rsa extra

_FAKE_PYTHON = """#!/bin/sh
# import rsa_api succeeds only once the fake `uv sync --extra rsa` has run
[ "$1" = "-c" ] && [ ! -e "$(dirname "$0")/rsa_ok" ] && exit 1
exit 0
"""
_FAKE_UV = """#!/bin/sh
echo "$@" >> "$PWD/uv.log"
[ -n "$UV_FAIL" ] && exit 1
mkdir -p .venv/bin && : > .venv/bin/pf-fusion && chmod +x .venv/bin/pf-fusion
[ -e .venv/bin/python ] || { printf '#!/bin/sh\\nexit 0\\n' > .venv/bin/python; chmod +x .venv/bin/python; }
case " $* " in *" --extra rsa "*) [ -z "$UV_NO_RSA" ] && : > .venv/bin/rsa_ok ;; esac
exit 0
"""


def _ensure_venv(tmp_path: Path, script: str, need_rsa: str, *, venv: bool, rsa: bool,
                 env: dict[str, str] | None = None) -> tuple[subprocess.CompletedProcess, str]:  # fmt: skip
    root, bindir = tmp_path / "root", tmp_path / "fakebin"
    (root / ".venv" / "bin").mkdir(parents=True) if venv else root.mkdir()
    bindir.mkdir()
    (bindir / "uv").write_text(_FAKE_UV)
    (bindir / "uv").chmod(0o755)
    if venv:
        for name, text in (("pf-fusion", ""), ("python", _FAKE_PYTHON)):
            (root / ".venv" / "bin" / name).write_text(text)
            (root / ".venv" / "bin" / name).chmod(0o755)
        if rsa:
            (root / ".venv" / "bin" / "rsa_ok").write_text("")
    snippet = _extract(script, "ensure_venv") + f'\ncd "{root}"\nensure_venv {need_rsa}\n'
    r = subprocess.run(["bash", "-c", snippet], check=False, capture_output=True, text=True, timeout=10,
                       env={**os.environ, "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}", **(env or {})})  # fmt: skip
    log = root / "uv.log"
    return r, log.read_text() if log.exists() else ""


LIVE_SCRIPTS = ["run_live.sh", "demo_tmux.sh"]


@pytest.mark.parametrize("script", LIVE_SCRIPTS)
def test_live_venv_without_rsa_api_installs_rsa_extra(tmp_path, script):
    """.venv from a plain `uv sync` (tests, demo_sim.sh): rsa_api absent -> `uv sync --extra rsa`."""
    r, log = _ensure_venv(tmp_path, script, "1", venv=True, rsa=False)
    assert r.returncode == 0, r.stderr
    assert log.split() == ["sync", "-q", "--extra", "rsa"]


@pytest.mark.parametrize("script", LIVE_SCRIPTS)
def test_live_venv_with_rsa_api_does_not_sync(tmp_path, script):
    r, log = _ensure_venv(tmp_path, script, "1", venv=True, rsa=True)
    assert r.returncode == 0 and log == "", r.stderr + log


@pytest.mark.parametrize("script", LIVE_SCRIPTS)
def test_missing_venv_is_created(tmp_path, script):
    r, log = _ensure_venv(tmp_path, script, "1", venv=False, rsa=False)
    assert r.returncode == 0 and "sync" in log and "--extra rsa" in log, r.stderr + log


@pytest.mark.parametrize("script", LIVE_SCRIPTS)
def test_live_venv_failed_sync_is_reported(tmp_path, script):
    r, _ = _ensure_venv(tmp_path, script, "1", venv=True, rsa=False, env={"UV_FAIL": "1"})
    assert r.returncode == 1 and "ÉCHEC" in r.stderr and "uv sync" in r.stderr
    r, _ = _ensure_venv(tmp_path / "b", script, "1", venv=True, rsa=False, env={"UV_NO_RSA": "1"})
    assert r.returncode == 1 and "rsa_api" in r.stderr


def test_sim_venv_does_not_need_rsa_api(tmp_path):
    """demo_tmux.sh sim (and run_live.sh with PF_SOURCE != rsa): no rsa_api check, no sync."""
    r, log = _ensure_venv(tmp_path, "demo_tmux.sh", "0", venv=True, rsa=False)
    assert r.returncode == 0 and log == "", r.stderr + log


def test_live_scripts_call_ensure_venv_with_rsa_for_the_rsa_source():
    live = (SCRIPTS_DIR / "run_live.sh").read_text()
    assert 'ensure_venv "$([[ "$SOURCE" == rsa ]] && echo 1 || echo 0)"' in live
    tmux = (SCRIPTS_DIR / "demo_tmux.sh").read_text()
    assert 'ensure_venv "$([[ "$MODE" == live && "${PF_SOURCE:-rsa}" == rsa ]] && echo 1 || echo 0)"' in tmux


def test_demo_sim_uses_isolated_calibration(checks, request):
    _wait_check(checks, request.node.name)


def test_sim_scripts_never_use_field_calibration(checks, request):
    _wait_check(checks, request.node.name)


# --------------------------------------------------------------------------- final review #9: run_live.sh


@pytest.mark.parametrize(("args", "new_ref", "rest"), [
    (["--new-ref"], 1, []),
    (["--margin", "8", "--new-ref"], 1, ["--margin", "8"]),
    (["--margin", "8", "--new-ref", "--ignore", "2400:2480"], 1, ["--margin", "8", "--ignore", "2400:2480"]),
    (["--margin", "8"], 0, ["--margin", "8"]),
    ([], 0, []),
])  # fmt: skip
def test_run_live_new_ref_at_any_position(args, new_ref, rest):
    snippet = _extract("run_live.sh", "parse_args") + """
parse_args "$@"
echo "NEW_REF=$NEW_REF"
printf '[%s]\\n' "${ARGS[@]}"
"""
    r = subprocess.run(["bash", "-uc", snippet, "_", *args], check=False, capture_output=True, text=True, timeout=10)
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert lines[0] == f"NEW_REF={new_ref}"
    assert [x[1:-1] for x in lines[1:] if x != "[]"] == rest


def test_live_scripts_reference_per_source_and_second_timestamps():
    live = (SCRIPTS_DIR / "run_live.sh").read_text()
    assert 'REF="runs/reference-${SOURCE}.npz"' in live
    assert 'RECORD="runs/spectra-$(date +%Y%m%d-%H%M%S).npz"' in live
    assert '"${ARGS[@]}" &' in live and '"$@" &' not in live
    tmux = (SCRIPTS_DIR / "demo_tmux.sh").read_text()
    assert 'REF_FILE="runs/reference-${PF_SOURCE:-rsa}.npz"' in tmux
    assert "spectra-$(date +%Y%m%d-%H%M%S).npz" in tmux and "%H%M)" not in tmux


# --------------------------------------------------------------------------- final review #11: demo_full.sh


def test_demo_full_reference_learning_sends_nothing(tmp_path):
    """The reference is learned in process: no datagram on the demo ports (a pf-fusion may already listen)."""
    socks = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2)]
    try:
        for s in socks:
            s.bind(("127.0.0.1", 0))
            s.setblocking(False)
        ref = tmp_path / "reference.npz"
        snippet = _extract("demo_full.sh", "learn_reference") + f"""
BIN="{Path(sys.executable).parent}" BASELINE=10 REF="{ref}" CAL="{tmp_path / "calibration.json"}"
PORT={socks[0].getsockname()[1]} TELEMETRY_PORT={socks[1].getsockname()[1]}
learn_reference
"""
        r = subprocess.run(["bash", "-c", snippet], check=False, capture_output=True, text=True, timeout=30,
                           env=_env())  # fmt: skip
        assert r.returncode == 0, r.stdout + r.stderr
        assert ref.is_file() and ref.stat().st_size > 0
        for s in socks:
            with pytest.raises(BlockingIOError):
                s.recv(65535)
    finally:
        for s in socks:
            s.close()


def test_demo_full_radar_fake_env_drops_uv_project_environment():
    text = (SCRIPTS_DIR / "demo_full.sh").read_text()
    assert "env -u VIRTUAL_ENV -u PYTHONPATH -u UV_PROJECT_ENVIRONMENT uv run --no-sync radar fake" in text
