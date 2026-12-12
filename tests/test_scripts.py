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


# --- F1: pi_setup.sh step 2 (RTL-SDR Blog V4 driver), sourced with fakes -----

_PI_TOOLS = ("bash", "awk", "grep", "cat", "env", "rm", "mkdir", "touch", "sed", "dirname", "chmod", "sort")

_FAKE_APT = r"""#!/bin/bash
# Fake apt-get: logs its args, purge/install edit the fake dpkg database.
echo "apt-get $*" >> "$STATE/log"
op="$1"; shift
pkgs=()
for a in "$@"; do [ "$a" = "-y" ] || pkgs+=("$a"); done
case "$op" in
  purge)
    for p in "${pkgs[@]}"; do
      sed -i "/^$p\$/d" "$STATE/installed"
      [ "$p" = rtl-sdr ] && rm -f "$SYSBIN/rtl_sdr"
    done
    if [ -e "$STATE/purge_takes_hackrf" ]; then
      sed -i '/^hackrf$/d' "$STATE/installed"; rm -f "$SYSBIN/hackrf_transfer"
    fi ;;
  install)
    for p in "${pkgs[@]}"; do
      echo "$p" >> "$STATE/installed"
      case "$p" in
        rtl-sdr) printf '#!/bin/sh\n' > "$SYSBIN/rtl_sdr"; chmod +x "$SYSBIN/rtl_sdr" ;;
        hackrf) printf '#!/bin/sh\n' > "$SYSBIN/hackrf_transfer"; chmod +x "$SYSBIN/hackrf_transfer" ;;
      esac
    done ;;
esac
exit 0
"""

_FAKE_DPKG_QUERY = r"""#!/bin/bash
pkg="${!#}"
grep -qx "$pkg" "$STATE/installed" && printf 'install ok installed'
exit 0
"""

# ldd: the library depends on which rtl_sdr is asked (system or /usr/local).
_FAKE_LDD = r"""#!/bin/bash
case "$1" in
  "$LOCALBIN"/*) lib="$(cat "$STATE/local_lib" 2>/dev/null)" ;;
  *) lib="$(cat "$STATE/sys_lib" 2>/dev/null)" ;;
esac
echo "	linux-vdso.so.1 (0x0000)"
if [ -n "$lib" ]; then echo "	librtlsdr.so.0 => $lib (0x0001)"; else echo "	librtlsdr.so.2 => not found"; fi
echo "	libc.so.6 => /lib/libc.so.6 (0x0002)"
"""

# ldconfig -p lists a V4 library first: has_v4_driver must NOT trust it.
_FAKE_LDCONFIG = r"""#!/bin/bash
echo "ldconfig $*" >> "$STATE/log"
[ "${1:-}" = "-p" ] && echo "	librtlsdr.so.0 (libc6,AArch64) => $STATE/v4.so"
exit 0
"""


def _pi_env(tmp_path: Path, *, sys_v4: bool, installed: list[str]) -> tuple[dict[str, str], Path]:
    """Isolated PATH (no real rtl_sdr/hackrf_transfer of the dev machine) with fake system tools."""
    state, tools, fakebin, sysbin, localbin = (tmp_path / d for d in ("state", "tools", "fakebin", "sysbin", "localbin"))
    for d in (state, tools, fakebin, sysbin):
        d.mkdir()
    for t in _PI_TOOLS:
        src = shutil.which(t, path=SYSTEM_PATH)
        assert src is not None, t
        (tools / t).symlink_to(src)
    for name, body in (("apt-get", _FAKE_APT), ("dpkg-query", _FAKE_DPKG_QUERY), ("ldd", _FAKE_LDD), ("ldconfig", _FAKE_LDCONFIG)):
        (fakebin / name).write_text(body)
        (fakebin / name).chmod(0o755)
    (state / "v4.so").write_bytes(b"\x7fELF...Found Rafael Micro R828D tuner\x00RTL-SDR Blog V4 Detected\x00")
    (state / "old.so").write_bytes(b"\x7fELF...Found Rafael Micro R828D tuner\x00")
    (state / "sys_lib").write_text(str(state / ("v4.so" if sys_v4 else "old.so")))
    (state / "installed").write_text("".join(p + "\n" for p in installed))
    (state / "log").write_text("")
    for pkg, b in (("rtl-sdr", "rtl_sdr"), ("hackrf", "hackrf_transfer")):
        if pkg in installed:
            (sysbin / b).write_text("#!/bin/sh\n")
            (sysbin / b).chmod(0o755)
    env = {
        "PATH": f"{localbin}:{fakebin}:{sysbin}:{tools}",
        "STATE": str(state), "SYSBIN": str(sysbin), "LOCALBIN": str(localbin),
        "PI_SETUP_LOCAL_BIN": str(localbin), "SUDO": "", "LC_ALL": "C.UTF-8",
    }
    return env, state


# Replacement for build_v4_driver: "make install" into the fake /usr/local.
_FAKE_BUILD_OK = r"""
build_v4_driver() {
    echo "build" >> "$STATE/log"
    mkdir -p "$LOCALBIN" && printf '#!/bin/sh\n' > "$LOCALBIN/rtl_sdr" && chmod +x "$LOCALBIN/rtl_sdr"
    echo "$STATE/v4.so" > "$STATE/local_lib"
}
"""
_FAKE_BUILD_FAIL = 'build_v4_driver() { echo "build" >> "$STATE/log"; return 1; }\n'


def _bash(env: dict[str, str], script: str) -> subprocess.CompletedProcess[str]:
    bash = shutil.which("bash", path=SYSTEM_PATH)
    assert bash is not None
    return subprocess.run([bash], input=script, capture_output=True, text=True, timeout=30, env=env)


def _run_step2(env: dict[str, str], build: str) -> subprocess.CompletedProcess[str]:
    return _bash(env, (
        f'source "{SCRIPTS_DIR / "pi_setup.sh"}"\n{build}'
        'setup_v4_driver; rc=$?\n'
        'echo "RC=$rc"; echo "RTL=$(command -v rtl_sdr)"; printf "%s\\n" "${results[@]}"\n'
    ))


def test_pi_setup_sourcing_does_not_run_main(tmp_path: Path) -> None:
    env, state = _pi_env(tmp_path, sys_v4=False, installed=["rtl-sdr", "librtlsdr0"])
    r = _bash(env, f'source "{SCRIPTS_DIR / "pi_setup.sh"}"; echo SOURCED\n')
    assert r.stdout.strip() == "SOURCED", r.stdout + r.stderr
    assert (state / "log").read_text() == ""


def test_pi_setup_has_v4_driver_uses_ldd_of_rtl_sdr(tmp_path: Path) -> None:
    env, state = _pi_env(tmp_path, sys_v4=False, installed=["rtl-sdr", "librtlsdr0"])
    check = f'source "{SCRIPTS_DIR / "pi_setup.sh"}"; has_v4_driver && echo YES || echo NO\n'
    # ldconfig -p puts a V4 library first, but rtl_sdr really loads the old one.
    assert _bash(env, check).stdout.strip() == "NO"
    (state / "sys_lib").write_text(str(state / "v4.so"))
    assert _bash(env, check).stdout.strip() == "YES"
    (state / "sys_lib").write_text("")  # "librtlsdr.so.2 => not found"
    assert _bash(env, check).stdout.strip() == "NO"


def test_pi_setup_bookworm_purges_then_builds(tmp_path: Path) -> None:
    env, state = _pi_env(tmp_path, sys_v4=False, installed=["hackrf", "rtl-sdr", "librtlsdr0"])
    r = _run_step2(env, _FAKE_BUILD_OK)
    assert "RC=0" in r.stdout, r.stdout + r.stderr
    assert f"RTL={tmp_path / 'localbin' / 'rtl_sdr'}" in r.stdout
    assert "ÉCHEC" not in r.stdout + r.stderr
    log = (state / "log").read_text().splitlines()
    purge = [ln for ln in log if " purge " in ln]
    assert len(purge) == 1 and purge[0].endswith("purge -y rtl-sdr librtlsdr0"), log  # only installed packages
    assert log.index(purge[0]) < log.index("build") < log.index("ldconfig ")
    assert not any("install -y hackrf" in ln for ln in log)  # hackrf survived the purge
    assert "Blog V4" in r.stdout


def test_pi_setup_reinstalls_hackrf_removed_by_purge(tmp_path: Path) -> None:
    env, state = _pi_env(tmp_path, sys_v4=False, installed=["hackrf", "rtl-sdr", "librtlsdr0", "librtlsdr-dev"])
    (state / "purge_takes_hackrf").touch()
    r = _run_step2(env, _FAKE_BUILD_OK)
    assert "RC=0" in r.stdout, r.stdout + r.stderr
    log = (state / "log").read_text()
    assert "purge -y rtl-sdr librtlsdr0 librtlsdr-dev" in log
    assert "install -y hackrf" in log
    assert "OK     : hackrf réinstallé après la purge" in r.stdout


def test_pi_setup_trixie_with_v4_package_builds_nothing(tmp_path: Path) -> None:
    env, state = _pi_env(tmp_path, sys_v4=True, installed=["hackrf", "rtl-sdr", "librtlsdr2"])
    r = _run_step2(env, _FAKE_BUILD_OK)
    assert "RC=0" in r.stdout, r.stdout + r.stderr
    assert "rien à compiler" in r.stdout
    assert (state / "log").read_text() == ""  # no purge, no build, no ldconfig


def test_pi_setup_build_failure_reports_and_falls_back(tmp_path: Path) -> None:
    env, state = _pi_env(tmp_path, sys_v4=False, installed=["hackrf", "rtl-sdr", "librtlsdr0"])
    r = _run_step2(env, _FAKE_BUILD_FAIL)
    assert "RC=1" in r.stdout, r.stdout + r.stderr
    assert "ÉCHEC  : compilation/installation de rtl-sdr-blog" in r.stdout
    assert "ÉCHEC  : pilote V4" in r.stdout
    assert "OK     : ldconfig" in r.stdout  # later sub-steps still ran
    assert "install -y rtl-sdr" in (state / "log").read_text()  # fallback: an rtl_sdr again
    assert f"RTL={tmp_path / 'sysbin' / 'rtl_sdr'}" in r.stdout


def test_pi_setup_rerun_does_not_reinstall_debian_rtl_sdr() -> None:
    text = (SCRIPTS_DIR / "pi_setup.sh").read_text(encoding="utf-8")
    assert 'if [ -x "$local_bin/rtl_sdr" ]' in text and "pkgs+=(rtl-sdr)" in text
