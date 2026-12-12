"""L8: Pi shell scripts (syntax, shellcheck, launcher without uv)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO / "scripts"
SCRIPTS = ["radar", "pi_bundle.sh", "pi_setup.sh", "deploy_pi.sh"]
SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"


def _system_python_with_numpy() -> str | None:
    """System python3 (outside any uv venv), or None if it lacks numpy."""
    py = shutil.which("python3", path=SYSTEM_PATH)
    if py is None:
        return None
    r = subprocess.run([py, "-c", "import numpy"], capture_output=True, env={"PATH": SYSTEM_PATH})
    return py if r.returncode == 0 else None


def _clean_env(**extra: str) -> dict[str, str]:
    """Environment without uv/venv: only the system PATH."""
    env = {k: v for k, v in os.environ.items() if k not in {"VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "UV_PROJECT_ENVIRONMENT"}}
    env["PATH"] = SYSTEM_PATH
    env.update(extra)
    return env


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_exists_and_executable(name: str) -> None:
    path = SCRIPTS_DIR / name
    assert path.is_file()
    assert os.access(path, os.X_OK), f"{name} n'est pas exécutable"
    first = path.read_text(encoding="utf-8").splitlines()
    assert first[0].startswith("#!") and "bash" in first[0]
    assert any(line.strip() == "set -u" for line in first), f"{name} : 'set -u' manquant"


@pytest.mark.parametrize("name", SCRIPTS)
def test_bash_syntax(name: str) -> None:
    r = subprocess.run(["bash", "-n", str(SCRIPTS_DIR / name)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_shellcheck() -> None:
    sc = shutil.which("shellcheck")
    if sc is None:
        pytest.skip("shellcheck absent")
    r = subprocess.run([sc, *(str(SCRIPTS_DIR / n) for n in SCRIPTS)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_radar_launcher_help_without_uv(tmp_path: Path) -> None:
    if _system_python_with_numpy() is None:
        pytest.skip("python3 du système sans numpy sur cette machine")
    r = subprocess.run(
        [str(SCRIPTS_DIR / "radar"), "--help"],
        capture_output=True, text=True, cwd=tmp_path, env=_clean_env(), timeout=60,
    )
    assert r.returncode == 0, r.stderr
    assert "listen" in r.stdout and "run" in r.stdout


def test_radar_launcher_through_symlink(tmp_path: Path) -> None:
    if _system_python_with_numpy() is None:
        pytest.skip("python3 du système sans numpy sur cette machine")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    link = bindir / "radar"
    link.symlink_to(SCRIPTS_DIR / "radar")
    r = subprocess.run(
        [str(link), "--help"], capture_output=True, text=True, cwd=tmp_path, env=_clean_env(), timeout=60,
    )
    assert r.returncode == 0, r.stderr


def test_deploy_help() -> None:
    r = subprocess.run([str(SCRIPTS_DIR / "deploy_pi.sh"), "--help"], capture_output=True, text=True, timeout=10)
    assert r.returncode == 0
    assert "radar-pi.local" in r.stdout


def test_pi_bundle_survives_failed_downloads(tmp_path: Path) -> None:
    """Without network (fake curl/uv that fail), the script warns, writes MANIFEST.txt and exits 0."""
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    for tool in ("curl", "wget", "uv"):
        f = fakebin / tool
        f.write_text("#!/bin/sh\nexit 7\n")
        f.chmod(0o755)
    bundle = tmp_path / "bundle"
    r = subprocess.run(
        [str(SCRIPTS_DIR / "pi_bundle.sh")],
        capture_output=True, text=True, timeout=60,
        env=_clean_env(PATH=f"{fakebin}:{SYSTEM_PATH}", RADAR_BUNDLE_DIR=str(bundle)),
    )
    assert r.returncode == 0, r.stderr
    assert "ÉCHEC" in r.stderr
    assert (bundle / "MANIFEST.txt").is_file()
    assert not (bundle / "rtl-sdr-blog-master.tar.gz").exists()
