"""B1: M-of-N confirmation (tracker.py) and its wiring in the pipeline."""

from __future__ import annotations

import argparse
from dataclasses import replace

import pytest

from radar.config import RadarConfig
from radar.messages import detection_to_message
from radar.pipeline import format_detection, main_replay, run_pipeline
from radar.sim import IQSimulator, scenario
from radar.tracker import MOfNConfirmer, parse_confirm
from radar.types import Detection

T_UNIX = 1765500000.0


def _det(t: float, doppler: float | None, sign: str = "mt", snr: float = 12.0) -> Detection:
    if doppler is None:
        return Detection(t, False, 0.0, 0.0, snr, None, None, sign_source="none", reason="below_threshold")
    return Detection(t, True, doppler, -doppler * 0.17, snr, 20.0, 1.5, sign_source=sign)


def _run(conf: MOfNConfirmer, dopplers, signs=None) -> list[Detection]:
    signs = signs or ["mt"] * len(dopplers)
    return [conf(_det(0.128 * i, d, s)) for i, (d, s) in enumerate(zip(dopplers, signs))]


# ---- parsing -----------------------------------------------------------------------

def test_parse_confirm_ok():
    assert parse_confirm("3/5") == (3, 5)
    assert parse_confirm(" 1/1 ") == (1, 1)


@pytest.mark.parametrize("bad", ["3", "3/", "a/5", "0/5", "3/0", "6/5", "-1/5", "3.5/5", ""])
def test_parse_confirm_rejects(bad):
    with pytest.raises(argparse.ArgumentTypeError):
        parse_confirm(bad)


def test_constructor_rejects_bad_values():
    with pytest.raises(ValueError):
        MOfNConfirmer(4, 3)
    with pytest.raises(ValueError):
        MOfNConfirmer(0, 3)


# ---- synthetic sequences -------------------------------------------------------------

def test_isolated_false_alarm_suppressed():
    out = _run(MOfNConfirmer(3, 5), [None, None, 42.0, None, None, None])
    assert not any(d.detected for d in out)
    fa = out[2]
    assert fa.reason == "unconfirmed"
    assert fa.doppler_hz == 0.0 and fa.v_radial_mps == 0.0
    assert fa.range_m is None and fa.range_sigma_m is None
    assert fa.sign_source == "none"  # review F10: as every other non-detection
    assert fa.snr_db == 12.0
    msg = detection_to_message(fa)
    assert msg["detected"] is False and "reason" not in msg
    assert "non confirmé" in format_detection(fa)


def test_stable_target_confirmed_from_mth_frame():
    out = _run(MOfNConfirmer(3, 5), [None, 30.0, 31.0, 32.5, 33.0, 34.0, 35.0])
    assert [d.detected for d in out] == [False, False, False, True, True, True, True]
    assert out[3].doppler_hz == 32.5 and out[3].range_m == 20.0
    assert out[3].reason == ""


def test_confirmation_survives_a_gap_within_window():
    out = _run(MOfNConfirmer(3, 5), [30.0, 30.0, 30.0, None, 30.0, None, 30.0])
    assert [d.detected for d in out] == [False, False, True, False, True, False, True]


def test_window_forgets_old_frames():
    # 2 hits, 4 misses, then 1 hit: the old hits are outside the 5-frame window
    out = _run(MOfNConfirmer(3, 5), [30.0, 30.0, None, None, None, None, 30.0])
    assert not any(d.detected for d in out)


def test_doppler_jump_over_15hz_not_confirmed():
    out = _run(MOfNConfirmer(3, 5), [30.0, 30.0, 30.0, 50.0, 70.0])
    assert [d.detected for d in out] == [False, False, True, False, False]
    # exactly 15 Hz is still the same Doppler
    out = _run(MOfNConfirmer(3, 5), [30.0, 30.0, 45.0])
    assert out[2].detected


def test_sign_flip_needs_weak_sign():
    # strong signs on both sides: +30 and -30 are different targets
    out = _run(MOfNConfirmer(3, 5), [30.0, 30.0, -30.0])
    assert not out[2].detected
    # a guessed sign ("prev"/"default") on either frame: magnitude equality is enough
    out = _run(MOfNConfirmer(3, 5), [30.0, 30.0, -30.0], ["mt", "mt", "default"])
    assert out[2].detected
    out = _run(MOfNConfirmer(3, 5), [-30.0, 30.0, 31.0], ["prev", "iq", "mt"])
    assert out[2].detected


def test_one_of_one_is_transparent():
    seq = [None, 30.0, -80.0, None, 5.0]
    out = _run(MOfNConfirmer(1, 1), seq)
    assert [d.detected for d in out] == [d is not None for d in seq]


def test_non_detection_passes_unchanged():
    det = _det(1.0, None)
    assert MOfNConfirmer(3, 5)(det) is det


# ---- end to end -------------------------------------------------------------------

class _BoundedSim:
    def __init__(self, sim: IQSimulator, seconds: float):
        self.sim = sim
        self.sample_rate = sim.sample_rate
        self._left = int(round(seconds * sim.sample_rate))

    def read(self, n: int):
        n = min(int(n), self._left)
        if n <= 0:
            return None
        self._left -= n
        return self.sim.read(n)

    def close(self) -> None:
        pass


def _run_scenario(name: str, confirm, echo_dbc: float | None = None):
    cfg = RadarConfig.from_profile("wide")
    params, targets, duration = scenario(name)
    params = replace(params, seed=0)
    if echo_dbc is not None:
        params = replace(params, echo_dbc_override=echo_dbc)
    dets: list[Detection] = []
    st = run_pipeline(cfg, _BoundedSim(IQSimulator(cfg, params, targets), duration), [dets.append],
                      t0=T_UNIX, confirm=confirm)
    return cfg, dets, st


def test_e2e_approach_confirm_3_of_5():
    # same -60 dBc echo as the L10 approach criterion (test_e2e.test_approach_m60): with the
    # default link budget the raw chain itself only detects ~75 % of the frames after 2 s
    cfg, dets, st = _run_scenario("approach", (3, 5), echo_dbc=-60.0)
    half = cfg.frame_len / 2 / cfg.slow_rate
    late = [d for d in dets if d.t - T_UNIX - half >= 2.0 - 1e-9]
    n_det = sum(d.detected for d in late)
    assert n_det >= 0.85 * len(late), f"{n_det}/{len(late)} trames détectées"
    assert all(d.doppler_hz > 0 for d in late if d.detected)  # approaching
    assert st["detections"] == sum(d.detected for d in dets)
    assert st["unconfirmed"] == sum(d.reason == "unconfirmed" for d in dets)


def test_e2e_empty_confirm_3_of_5():
    _, dets, st = _run_scenario("empty", (3, 5))
    assert len(dets) > 50
    assert not any(d.detected for d in dets)
    assert st["detections"] == 0


def test_cli_replay_rejects_bad_confirm(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        main_replay([str(tmp_path), "--confirm", "6/5"])
    assert e.value.code == 2
    assert "M doit être ≤ N" in capsys.readouterr().err


def test_unconfirmed_resets_sign_source_but_history_keeps_raw_sign():
    """Review F10: the published unconfirmed frame says sign_source="none"; the history still
    holds the raw detection (with its weak sign), so it can confirm the next frames."""
    c = MOfNConfirmer(2, 3)
    first = c(Detection(0.0, True, 29.0, -5.0, 20.0, 25.0, 1.5, sign_source="prev"))
    assert not first.detected and first.sign_source == "none" and first.reason == "unconfirmed"
    second = c(Detection(0.128, True, -29.5, 5.0, 20.0, 25.0, 1.5, sign_source="mt"))
    assert second.detected and second.sign_source == "mt"  # matched in magnitude via the weak sign
