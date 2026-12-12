"""pf-report: replay of a simulated demo log (SPEC §9.4 B4)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pf.cli import report
from pf.cli.sim import truth_to_dict
from pf.contract import encode
from pf.scenario import SCENARIOS
from pf.sim_msgs import Truth, generate

T0 = 1765500000.0
DEMO = SCENARIOS["demo"]


def demo_lines() -> list[str]:
    lines = []
    for t, item in generate(DEMO, t0=T0):
        if isinstance(item, Truth):
            raw = json.dumps(truth_to_dict(item, t)) + "\n"
            lines.append(json.dumps({"t_rx": t, "port": 5006, "raw": raw}))
        else:
            lines.append(json.dumps({"t_rx": t, "port": 5005, "raw": encode(item).decode()}))
    return lines


@pytest.fixture(scope="module")
def demo_log(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("report") / "msgs-demo.jsonl"
    lines = demo_lines()
    # A few bad entries: invalid contract line, invalid annex line, unreadable log line.
    lines.insert(10, json.dumps({"t_rx": T0 + 1.0, "port": 5005, "raw": '{"src":"radar","t":1.0}\n'}))
    lines.insert(11, json.dumps({"t_rx": T0 + 1.1, "port": 5006, "raw": "pas du json\n"}))
    lines.insert(12, "ceci n'est pas une ligne de journal")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def demo_report(demo_log: Path) -> report.Report:
    with demo_log.open(encoding="utf-8") as f:
        return report.make_report(f, path=str(demo_log))


def test_counts_and_errors(demo_report: report.Report) -> None:
    r = demo_report
    assert r.duration == pytest.approx(DEMO.duration_s, abs=0.01)
    assert r.counts["rsa"] > 200 and r.counts["radar"] > 500 and r.counts["truth"] > 600
    assert r.contract_errors == {"radar": 1}
    assert r.annex_errors == 1
    assert r.log_errors == 1


def test_detection_period_matches_scenario(demo_report: report.Report) -> None:
    periods = demo_report.periods
    assert len(periods) == 1, periods
    p = periods[0]
    start, end = p.start - T0, p.end - T0
    # rsa latency 1 s at switch-on; at switch-off, latency 1 s + freshness 2 s.
    assert DEMO.t_on_s <= start <= DEMO.t_on_s + 2.0
    assert DEMO.t_off_s <= end <= DEMO.t_off_s + 4.0
    assert p.verdict in ("passive", "confirmed")
    vt = demo_report.verdict_time
    assert vt["confirmed"] > 5.0 and vt["passive"] > 30.0
    assert vt["confirmed"] + vt["passive"] + vt.get("radar_only", 0.0) == pytest.approx(p.duration, abs=1.0)


def test_track_and_p0(demo_report: report.Report) -> None:
    r = demo_report
    assert r.min_range is not None
    t_min, r_min, _ = r.min_range
    assert 5.0 <= r_min <= 20.0  # truth: 10 m at t = 72 s
    assert 66.0 <= t_min - T0 <= 78.0
    assert r.max_approach is not None and 1.5 <= r.max_approach[1] <= 6.0  # truth: 4 then 2.5 m/s
    assert r.p0 is not None
    off, sigma, n = r.p0
    assert off == pytest.approx(-4.0, abs=2.0)
    assert sigma < 3.0 and n > 0
    assert set(r.skew) == {"rsa", "radar"}
    assert all(abs(v) < 0.01 for v in r.skew.values())
    assert r.truth_errors
    # Mostly passive-only tracking out to 200 m: tens of % is expected, not tens of metres.
    assert report.statistics.median(r.truth_rel_errors) < 0.6


def test_markdown_sections(demo_report: report.Report) -> None:
    md = report.render(demo_report)
    for heading in ("# Rapport de vol", "## Journal", "## Messages", "## Périodes de détection",
                    "## Temps par verdict", "## Piste", "## Recalage P0", "## Horloges", "## Vérité terrain"):
        assert heading in md, heading
    assert "Décalage P0 final : −" in md
    assert "Erreur médiane de distance" in md


def test_main_stdout_and_out(demo_log: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert report.main([str(demo_log)]) == 0
    stdout = capsys.readouterr().out
    assert "## Recalage P0" in stdout
    out = tmp_path / "sub" / "rapport.md"
    assert report.main([str(demo_log), "--out", str(out), "--radar-v-sign", "1"]) == 0
    assert out.read_text(encoding="utf-8") == stdout


def test_cal_option_changes_offset(demo_log: Path, tmp_path: Path) -> None:
    """A calibration that already absorbs the −4 dB error leaves a small learned offset."""
    cal = tmp_path / "calibration.json"
    cal.write_text(json.dumps({"version": 1, "bands": {"5g8": {
        "p0_dbm": -36.0, "n": 2.0, "d0_m": 1.0, "sigma_db": 4.0}}}), encoding="utf-8")
    from pf import calibration
    with demo_log.open(encoding="utf-8") as f:
        r = report.make_report(f, models=calibration.load(cal))
    assert r.p0 is not None and abs(r.p0[0]) < 2.0


def test_empty_and_missing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    assert report.main([str(empty)]) == 0
    md = capsys.readouterr().out
    assert "Journal vide" in md and "Aucune détection." in md
    assert report.main([str(tmp_path / "absent.jsonl")]) == 1
    assert "Erreur" in capsys.readouterr().err


def test_help() -> None:
    with pytest.raises(SystemExit) as e:
        report.main(["--help"])
    assert e.value.code == 0


def test_normal_log_has_no_skipped_gap(demo_report: report.Report) -> None:
    assert demo_report.gaps == []
    assert "Trou" not in report.render(demo_report)


def test_clock_jump_is_skipped_not_sampled() -> None:
    """Review #20: one line at t_rx = 0 before a 2025 log must not make the 5 Hz grid span 55 years."""
    import threading

    lines = [json.dumps({"t_rx": 0.0, "port": 5005, "raw": '{"src":"rsa","t":0,"detected":false}\n'}),
             *demo_lines()]  # fmt: skip
    result: list = []
    th = threading.Thread(target=lambda: result.append(report.make_report(lines, path="saut.jsonl")), daemon=True)
    th.start()
    th.join(20)
    assert not th.is_alive(), "pf-report samples the whole clock jump"
    r = result[0]
    assert r.n_samples < 2 * report.SAMPLE_HZ * (DEMO.duration_s + 120)
    assert len(r.gaps) == 1 and r.gaps[0][1] - r.gaps[0][0] > 1e9
    assert len(r.periods) == 1 and r.periods[0].verdict in ("passive", "confirmed")
    assert "Trou" in report.render(r)
