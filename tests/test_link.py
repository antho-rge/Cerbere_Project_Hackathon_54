import math

import pytest

from radar import link


def test_echo_reference_point():
    assert link.echo_to_direct_db(10, coupling_db=-40) == pytest.approx(-57.9, abs=0.3)


def test_echo_scaling():
    e10 = link.echo_to_direct_db(10)
    assert link.echo_to_direct_db(20) == pytest.approx(e10 - 40 * math.log10(2))
    assert link.echo_to_direct_db(10, rcs_m2=0.1) == pytest.approx(e10 + 10)
    assert link.echo_to_direct_db(10, coupling_db=-50) == pytest.approx(e10 + 10)


@pytest.mark.parametrize("coupling,expected", [(-27, 10.0), (-40, 20.0), (-50, 35.0)])
def test_detection_ranges_match_spec_table(coupling, expected):
    r = link.detection_range_m(-70.0, coupling_db=coupling)
    assert r == pytest.approx(expected, rel=0.15)


def test_detection_range_inverts_echo():
    for c in (-27, -30, -40, -50):
        r = link.detection_range_m(-72.5, rcs_m2=0.02, coupling_db=c)
        assert link.echo_to_direct_db(r, rcs_m2=0.02, coupling_db=c) == pytest.approx(-72.5)


def test_range_sigma_spec_table():
    assert link.range_sigma_m(13, 13, 1e6) == pytest.approx(5.0, rel=0.15)
    assert link.range_sigma_m(20, 20, 1e6) == pytest.approx(2.4, rel=0.15)
    assert link.range_sigma_m(30, 30, 1e6) == pytest.approx(0.8, rel=0.15)
    assert link.range_sigma_m(20, 20, 240e3) == pytest.approx(10.0, rel=0.15)
    assert math.isinf(link.range_sigma_m(20, 20, 0.0))


def test_budget_main(capsys):
    assert link.main(["--profile", "wide"]) == 0
    out = capsys.readouterr().out
    assert "-27" in out and "-50" in out and "20.0" in out
    assert link.main(["--profile", "cw", "--floor", "-73", "--rcs", "0.02"]) == 0


def test_budget_missing_config_is_usage_error(tmp_path, capsys):
    from radar.link import main

    assert main(["--config", str(tmp_path / "absent.json")]) == 2
    assert "absent.json" in capsys.readouterr().err
