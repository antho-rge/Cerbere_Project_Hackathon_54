from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

from pf.config import BANDS_HZ
from pf.spectrum import hackrf
from pf.spectrum.hackrf import (
    FLOOR_DB,
    HackrfError,
    HackrfSweepSource,
    group_sweeps,
    parse_sweep_line,
    sweep_command,
)

FIXTURE = Path(__file__).parent / "fixtures" / "hackrf_sweep_sample.csv"


def _line(hz_low: int, values: list[str], bin_hz: float = 200e3, hz_high: int | None = None) -> str:
    hz_high = hz_high if hz_high is not None else hz_low + round(len(values) * bin_hz)
    return f"2026-12-12, 03:14:15.123456, {hz_low}, {hz_high}, {bin_hz:.2f}, 20, " + ", ".join(values)


def _fixture_lines() -> list[str]:
    return FIXTURE.read_text().splitlines()


def _counter():
    t = [1000.0]

    def clock() -> float:
        t[0] += 0.25
        return t[0]

    return clock


# --- parse_sweep_line -----------------------------------------------------------------


def test_parse_valid_line():
    vals = [f"{-70 - i * 0.5:.2f}" for i in range(25)]
    parsed = parse_sweep_line(_line(2_400_000_000, vals))
    assert parsed is not None
    hz_low, bin_hz, db = parsed
    assert hz_low == 2.4e9
    assert bin_hz == 200e3
    assert db.dtype == np.float32
    assert db.shape == (25,)
    assert db[0] == pytest.approx(-70.0)
    assert db[-1] == pytest.approx(-82.0)


def test_parse_truncated_line_is_none():
    vals = [f"{-70.0:.2f}"] * 25
    full = _line(2_400_000_000, vals)
    assert parse_sweep_line(full[: len(full) // 2].rstrip(", ")) is None
    assert parse_sweep_line(full[:40]) is None  # cut inside the header
    assert parse_sweep_line(full.rsplit(",", 1)[0] + ", -7") is not None  # same count, still a number


def test_parse_garbage_is_none():
    assert parse_sweep_line("") is None
    assert parse_sweep_line("hackrf_sweep version 2026.01.3") is None
    assert parse_sweep_line("a, b, c, d, e, f, g") is None
    assert parse_sweep_line(_line(2_400_000_000, ["-70"], bin_hz=0.0, hz_high=2_400_200_000)) is None


def test_parse_inf_and_absurd_values_replaced():
    vals = ["-70.00"] * 25
    vals[2] = "-inf"
    vals[3] = "nan"
    vals[4] = "inf"
    vals[5] = "-999"
    vals[6] = "120"
    parsed = parse_sweep_line(_line(2_400_000_000, vals))
    assert parsed is not None
    db = parsed[2]
    assert np.all(np.isfinite(db))
    assert list(db[2:7]) == [FLOOR_DB] * 5
    assert db[0] == pytest.approx(-70.0)


# --- group_sweeps ---------------------------------------------------------------------


def test_fixture_shape():
    lines = _fixture_lines()
    assert len(lines) == 3 * 54
    assert any("-inf" in line for line in lines)
    assert sum(parse_sweep_line(line) is None for line in lines) == 1  # one truncated line
    lows = [float(line.split(",")[2]) for line in lines[:54]]
    assert lows != sorted(lows)  # unsorted within a sweep


def test_group_sweeps_on_fixture():
    frames = list(group_sweeps(_fixture_lines(), clock=_counter()))
    assert len(frames) >= 2
    grid = frames[0].freqs_hz
    for f in frames:
        assert f.freqs_hz.dtype == np.float64
        assert f.power_dbm.dtype == np.float32
        assert f.freqs_hz.shape == f.power_dbm.shape
        assert np.array_equal(f.freqs_hz, grid)  # constant grid
        assert np.all(np.diff(f.freqs_hz) > 0)  # strictly increasing
        in_band = np.zeros(f.freqs_hz.shape, dtype=bool)
        for lo, hi in BANDS_HZ:
            in_band |= (f.freqs_hz >= lo) & (f.freqs_hz <= hi)
        assert in_band.all()  # out-of-band bins removed
        assert f.calibrated is False
        assert f.bin_hz == 200e3
        assert f.rbw_hz == f.bin_hz
        assert np.all(np.isfinite(f.power_dbm))
        assert f.overrange is False
    # 80 MHz + 160 MHz at 200 kHz
    assert grid.size == 400 + 800
    assert grid[0] == pytest.approx(2.4001e9)
    assert grid[-1] == pytest.approx(5.8849e9)
    # bins of the 5720-5725 and 2480-2485 slices are out of band
    assert not np.any((grid > 2.48e9) & (grid < 5.725e9))
    # timestamps from the injected clock, increasing
    ts = [f.t for f in frames]
    assert ts == sorted(ts) and ts[0] == pytest.approx(1000.25)


def test_group_sweeps_values_follow_frequency_sort():
    frames = list(group_sweeps(_fixture_lines(), clock=_counter()))
    f = frames[0]
    strong = (f.freqs_hz >= 5.795e9) & (f.freqs_hz <= 5.805e9)
    assert strong.sum() == 50
    assert np.all(f.power_dbm[strong] > -52)
    assert np.all(f.power_dbm[~strong & (f.power_dbm > FLOOR_DB)] < -72)
    # the -inf of sweep 1 (slice 2440 MHz, 4th bin) became the floor
    idx = np.argmin(np.abs(f.freqs_hz - (2.440e9 + 3.5 * 200e3)))
    assert f.power_dbm[idx] == FLOOR_DB
    assert np.sum(f.power_dbm == FLOOR_DB) == 1


def test_group_sweeps_missing_slice_reuses_previous_values():
    frames = list(group_sweeps(_fixture_lines(), clock=_counter()))
    assert len(frames) == 3
    f0, f1 = frames[0], frames[1]
    sl = (f1.freqs_hz > 2.460e9) & (f1.freqs_hz < 2.465e9)  # truncated in sweep 2
    assert sl.sum() == 25
    assert np.array_equal(f1.power_dbm[sl], f0.power_dbm[sl])
    other = (f1.freqs_hz > 2.465e9) & (f1.freqs_hz < 2.470e9)
    assert not np.array_equal(f1.power_dbm[other], f0.power_dbm[other])


def test_group_sweeps_incomplete_tail_not_emitted():
    lines = _fixture_lines()
    frames = list(group_sweeps(lines[: 2 * 54 + 10], clock=_counter()))
    assert len(frames) == 2


def test_group_sweeps_custom_bands():
    frames = list(group_sweeps(_fixture_lines(), bands_hz=((2.41e9, 2.42e9),)))
    assert frames[0].freqs_hz.size == 50
    with pytest.raises(HackrfError):
        list(group_sweeps(_fixture_lines(), bands_hz=((1.0e9, 1.1e9),)))


# --- sweep_command --------------------------------------------------------------------


def _has_pair(cmd: list[str], flag: str, value: str) -> bool:
    return any(cmd[i] == flag and cmd[i + 1] == value for i in range(len(cmd) - 1))


def test_sweep_command_defaults():
    cmd = sweep_command()
    assert "hackrf_sweep" in cmd
    assert _has_pair(cmd, "-f", "2400:2480")
    assert _has_pair(cmd, "-f", "5720:5900")
    assert _has_pair(cmd, "-w", "200000")
    assert _has_pair(cmd, "-l", "24")
    assert _has_pair(cmd, "-g", "20")
    assert _has_pair(cmd, "-a", "0")
    assert all(isinstance(a, str) for a in cmd)


def test_sweep_command_stdbuf_prefix(monkeypatch):
    monkeypatch.setattr(hackrf.shutil, "which", lambda name: "/usr/bin/stdbuf")
    assert sweep_command()[:3] == ["stdbuf", "-oL", "hackrf_sweep"]
    monkeypatch.setattr(hackrf.shutil, "which", lambda name: None)
    assert sweep_command()[0] == "hackrf_sweep"


def test_sweep_command_gains_and_validation():
    cmd = sweep_command(lna_db=32, vga_db=40, amp=True)
    assert _has_pair(cmd, "-l", "32") and _has_pair(cmd, "-g", "40") and _has_pair(cmd, "-a", "1")
    with pytest.raises(ValueError):
        sweep_command(lna_db=25)
    with pytest.raises(ValueError):
        sweep_command(vga_db=63)


# --- HackrfSweepSource ----------------------------------------------------------------


def test_source_with_lines_starts_no_subprocess(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("subprocess started")

    monkeypatch.setattr(hackrf.subprocess, "Popen", boom)
    src = HackrfSweepSource(lines=_fixture_lines(), lna_db=16, vga_db=30, amp=True)
    assert src.name == "hackrf"
    assert src.meta["lna_db"] == 16 and src.meta["vga_db"] == 30 and src.meta["amp"] is True
    assert src.meta["backend"] == "hackrf"
    frames = list(src.frames())
    assert len(frames) >= 2
    src.close()


def test_source_constructor_starts_no_subprocess(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("subprocess started")

    monkeypatch.setattr(hackrf.subprocess, "Popen", boom)
    src = HackrfSweepSource()
    src.close()


def _py_command(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_source_subprocess_reads_stdout(tmp_path):
    code = (
        "import sys\n"
        f"sys.stdout.write(open({str(FIXTURE)!r}).read())\n"
        "sys.stdout.flush()\n"
        "import time; time.sleep(30)\n"
    )
    src = HackrfSweepSource(command=_py_command(code))
    it = src.frames()
    first = next(it)
    second = next(it)
    assert first.freqs_hz.size == 1200 and np.array_equal(first.freqs_hz, second.freqs_hz)
    proc = src._proc
    assert proc is not None and proc.poll() is None
    src.close()
    assert proc.poll() is not None
    src.close()  # idempotent


def test_source_subprocess_death_reports_stderr_tail():
    code = (
        "import sys\n"
        "for i in range(30): print(f'err line {i}', file=sys.stderr)\n"
        "print('hackrf_open() failed: HACKRF_ERROR_NOT_FOUND (-5)', file=sys.stderr)\n"
        "sys.exit(1)\n"
    )
    src = HackrfSweepSource(command=_py_command(code))
    with pytest.raises(HackrfError) as exc:
        list(src.frames())
    msg = str(exc.value)
    assert "exit code 1" in msg
    assert "HACKRF_ERROR_NOT_FOUND" in msg
    assert "err line 29" in msg and "err line 10" not in msg  # only the last 20 lines
    assert len(src.stderr_tail) == 20


def test_source_missing_binary():
    src = HackrfSweepSource(command=["/nonexistent/hackrf_sweep_for_tests"])
    with pytest.raises(HackrfError, match="cannot start"):
        next(src.frames())


def test_close_after_process_exited_closes_pipes_and_joins_stderr_thread():
    """Review #15.2: close() must release the pipes even if hackrf_sweep already exited."""
    src = HackrfSweepSource(command=_py_command("import sys; print('bye', file=sys.stderr)"))
    proc = src._start()
    proc.wait(timeout=10)
    src.close()
    assert proc.stdout is not None and proc.stdout.closed
    assert proc.stderr is not None and proc.stderr.closed
    assert src._stderr_thread is not None and not src._stderr_thread.is_alive()
    src.close()  # idempotent
