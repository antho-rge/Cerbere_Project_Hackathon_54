from __future__ import annotations

import json
import math

import numpy as np
import pytest

from pf.contract import RadarMsg, RsaMsg
from pf.fusion.tracker import FusionConfig, FusionEngine, FusionState, SourceHealth, state_to_dict
from pf.model import DEFAULT_MODELS, LogDistanceModel

T0 = 1_765_500_000.0
F_5G8 = 5.8e9
MODEL = DEFAULT_MODELS["5g8"]


def rsa(t: float, p_dbm: float | None, *, detected: bool = True, f_hz: float | None = F_5G8,
        range_m: float | None = None, t_msg: float | None = -1.0) -> RsaMsg:
    if not detected:
        return RsaMsg(t=t if t_msg == -1.0 else t_msg, detected=False)
    return RsaMsg(t=t if t_msg == -1.0 else t_msg, detected=True, f_center_hz=f_hz, bw_hz=1e7,
                  p_dbm=p_dbm, range_m=range_m, range_sigma_m=None)


def radar(t: float, range_m: float | None, v: float | None = None, *, sigma: float | None = 2.5,
          detected: bool = True) -> RadarMsg:
    doppler = None if v is None else -2.0 * v / (299_792_458.0 / 869.85e6)
    return RadarMsg(t=t, detected=detected, range_m=range_m, range_sigma_m=sigma, doppler_hz=doppler,
                    v_radial_mps=v, snr_db=12.0)


def feed_radar(eng: FusionEngine, t_start: float, t_end: float, r_of_t, v: float | None,
               rng: np.random.Generator | None = None, rate_hz: float = 5.0, sigma: float = 2.5) -> float:
    t = t_start
    while t < t_end - 1e-9:
        noise = 0.0 if rng is None else float(rng.normal(0.0, sigma))
        eng.on_message(radar(t, r_of_t(t) + noise, v), t)
        t += 1.0 / rate_hz
    return t


def feed_rsa(eng: FusionEngine, t_start: float, t_end: float, r_of_t, rng: np.random.Generator,
             p0_error_db: float = 0.0, fast_db: float = 2.0, model: LogDistanceModel = MODEL) -> float:
    t = t_start
    while t < t_end - 1e-9:
        p = model.power_at(r_of_t(t)) + p0_error_db + float(rng.normal(0.0, fast_db))
        eng.on_message(rsa(t, p), t)
        t += 0.5
    return t


# ---------------------------------------------------------------------------------------------------- basics
def test_no_message_no_drone() -> None:
    s = FusionEngine().state(T0)
    assert s.status == "no_drone" and s.verdict == "none" and not s.detected
    assert s.range_m is None and s.range_sigma_m is None and s.sources == ()
    assert s.p0_offset_db is None and s.p0_updates == 0
    assert set(s.health) == {"rsa", "radar"}
    assert s.health["rsa"] == SourceHealth(age_s=None, rate_hz=0.0, clock_skew_s=None, errors=0)


def test_state_is_pure_and_json_serialisable(rng: np.random.Generator) -> None:
    eng = FusionEngine()
    feed_rsa(eng, T0, T0 + 6, lambda t: 80.0, rng)
    feed_radar(eng, T0 + 6, T0 + 8, lambda t: 20.0 - (t - T0 - 6), -1.0)
    eng.on_error("radar")
    eng.on_error(None)
    t = T0 + 9.3
    a = eng.state(t)
    b = eng.state(t)
    assert a == b
    assert eng.state(t + 20.0).status == "no_drone"
    assert eng.state(t) == a  # a far-future read did not drop the track
    d = state_to_dict(a)
    text = json.dumps(d, allow_nan=False)
    back = json.loads(text)
    assert back["health"]["radar"]["errors"] == 1
    assert back["health"]["unknown"]["errors"] == 1
    assert back["sources"] == list(a.sources)
    assert back["status"] == a.status
    assert isinstance(back["health"]["rsa"], dict)
    empty = json.loads(json.dumps(state_to_dict(FusionEngine().state(T0)), allow_nan=False))
    assert empty["range_m"] is None and empty["health"]["rsa"]["age_s"] is None


# ---------------------------------------------------------------------------------------------------- rule 3
def _radar_track(eng: FusionEngine) -> float:
    return feed_radar(eng, T0, T0 + 4, lambda t: 25.0 - 3.0 * (t - T0), -3.0)


def test_radar_non_detection_carries_no_measurement() -> None:
    eng = FusionEngine()
    t = _radar_track(eng)
    before = eng.state(t)
    assert before.v_radial_mps == pytest.approx(-3.0, abs=0.3)
    # the radar chain puts doppler = 0.0 and v = 0.0 in its non-detections: must not be read as v = 0
    eng.on_message(RadarMsg(t=t, detected=False, range_m=None, range_sigma_m=None, doppler_hz=0.0,
                            v_radial_mps=0.0, snr_db=4.2), t)
    eng.on_message(RadarMsg(t=t, detected=False, range_m=3.0, range_sigma_m=0.5, doppler_hz=0.0,
                            v_radial_mps=0.0, snr_db=4.2), t)
    after = eng.state(t)
    assert after.range_m == before.range_m
    assert after.v_radial_mps == before.v_radial_mps
    assert after.range_sigma_m == before.range_sigma_m
    assert after.v_sigma_mps == before.v_sigma_mps


def test_rsa_non_detection_carries_no_measurement(rng: np.random.Generator) -> None:
    eng = FusionEngine()
    t = feed_rsa(eng, T0, T0 + 3, lambda t: 100.0, rng)
    r_before = eng.state(t).range_m
    for k in range(4):
        eng.on_message(RsaMsg(t=t + 0.5 * k, detected=False, p_dbm=-20.0, range_m=1.0), t + 0.5 * k)
    s = eng.state(t + 1.6)
    assert s.verdict == "none" and s.status == "tracking"
    assert s.range_m == pytest.approx(r_before, rel=0.05)


def test_doppler_only_without_track() -> None:
    eng = FusionEngine()
    for k in range(5):
        eng.on_message(radar(T0 + 0.2 * k, None, -2.0, sigma=None), T0 + 0.2 * k)
    s = eng.state(T0 + 1.0)
    assert s.verdict == "radar_only" and s.detected
    assert s.status == "no_drone" and s.range_m is None and s.v_radial_mps is None


def test_doppler_only_updates_existing_track_velocity() -> None:
    eng = FusionEngine()
    t = feed_radar(eng, T0, T0 + 2, lambda t: 20.0, None)  # no velocity info: v stays ~0
    assert eng.state(t).v_radial_mps == pytest.approx(0.0, abs=0.5)
    for k in range(5):
        eng.on_message(radar(t + 0.2 * k, None, -2.0, sigma=None), t + 0.2 * k)
    assert eng.state(t + 1.0).v_radial_mps == pytest.approx(-2.0, abs=0.3)


def test_radar_v_sign() -> None:
    eng = FusionEngine(FusionConfig(radar_v_sign=-1.0))
    t = feed_radar(eng, T0, T0 + 4, lambda t: 25.0 - 3.0 * (t - T0), +3.0)  # radar counts the other way
    s = eng.state(t)
    assert s.v_radial_mps == pytest.approx(-3.0, abs=0.3)
    assert s.approaching is True


def test_radar_default_and_min_sigma() -> None:
    one = FusionConfig(radar_confirm=1)  # a single detection is presence: the track is born from it (review #8)
    eng = FusionEngine(one)
    eng.on_message(radar(T0, 18.0, None, sigma=None), T0)
    assert eng.state(T0).range_sigma_m == pytest.approx(2.5)
    assert eng.state(T0).radar_range_sigma_m == pytest.approx(2.5)
    eng2 = FusionEngine(one)
    eng2.on_message(radar(T0, 18.0, None, sigma=0.2), T0)
    assert eng2.state(T0).range_sigma_m == pytest.approx(1.0)


# ---------------------------------------------------------------------------------------------------- verdicts
def test_rsa_only_passive_within_two_sigma() -> None:
    true_r = 120.0
    for seed in range(5):
        rng = np.random.default_rng(seed)
        eng = FusionEngine()
        # real P0 is 4 dB below the model, plus a constant shadowing of -2..+2 dB: correlated errors
        t = feed_rsa(eng, T0, T0 + 30, lambda _: true_r, rng, p0_error_db=-4.0 + (seed - 2))
        s = eng.state(t)
        assert s.verdict == "passive" and s.sources == ("rsa",) and s.detected
        assert s.status == "tracking"
        assert abs(s.range_m - true_r) < 2.0 * s.range_sigma_m
        assert s.f_center_hz == F_5G8 and s.bw_hz == 1e7 and s.p_dbm is not None
        assert s.passive_range_m is not None and s.passive_range_sigma_m is not None
        assert s.radar_range_m is None
        assert s.p0_updates == 0 and s.p0_offset_db == 0.0


def test_radar_only() -> None:
    eng = FusionEngine()
    t = _radar_track(eng)
    s = eng.state(t)
    assert s.verdict == "radar_only" and s.sources == ("radar",)
    assert s.status == "tracking"
    assert s.radar_range_m is not None and s.passive_range_m is None and s.f_center_hz is None


def test_single_radar_detection_is_not_presence() -> None:
    eng = FusionEngine()
    eng.on_message(radar(T0, 20.0, None), T0)
    assert eng.state(T0).verdict == "none"
    eng.on_message(radar(T0 + 0.9, 20.0, None), T0 + 0.9)
    assert eng.state(T0 + 0.9).verdict == "radar_only"
    eng2 = FusionEngine()
    eng2.on_message(radar(T0, 20.0, None), T0)
    eng2.on_message(radar(T0 + 1.2, 20.0, None), T0 + 1.2)  # two detections, but not within 1 s
    assert eng2.state(T0 + 1.2).verdict == "none"


def test_confirmed_with_both_sources(rng: np.random.Generator) -> None:
    eng = FusionEngine()
    true_r = lambda t: 22.0 - 1.0 * (t - T0)
    t = T0
    while t < T0 + 8:
        eng.on_message(rsa(t, MODEL.power_at(true_r(t)) - 4.0 + rng.normal(0, 2.0)), t)
        for k in range(3):
            tr = t + 0.1 + 0.15 * k
            eng.on_message(radar(tr, true_r(tr) + rng.normal(0, 2.5), -1.0 + rng.normal(0, 0.3)), tr)
        t += 0.5
    s = eng.state(t)
    assert s.verdict == "confirmed" and set(s.sources) == {"rsa", "radar"}
    assert s.range_sigma_m < 3.0
    assert abs(s.range_m - true_r(t)) < 3.0
    assert s.radar_range_m is not None and s.radar_range_sigma_m == 2.5


# ---------------------------------------------------------------------------------------------------- P0 (rule 5)
def test_p0_recalibration_with_radar_then_passive_alone() -> None:
    rng = np.random.default_rng(1)
    eng = FusionEngine()
    true_r = 15.0
    t = T0
    while t < T0 + 30:
        eng.on_message(rsa(t, MODEL.power_at(true_r) - 4.0 + rng.normal(0, 2.0)), t)
        for k in range(3):
            tr = t + 0.1 + 0.15 * k
            eng.on_message(radar(tr, true_r + rng.normal(0, 2.5), 0.0 + rng.normal(0, 0.3)), tr)
        t += 0.5
    s = eng.state(t)
    assert s.p0_updates >= 20
    assert s.p0_offset_db == pytest.approx(-4.0, abs=1.5)
    assert s.p0_offset_sigma_db < 1.5
    # passive range with the recalibrated model is close to the truth
    assert s.passive_range_m == pytest.approx(true_r, rel=0.3)
    # radar goes away (drone hovering): passive alone, with the learned offset
    t_mid = feed_rsa(eng, t, t + 2, lambda _: true_r, rng, p0_error_db=-4.0)
    s_mid = eng.state(t_mid)  # the bucket closing within 1 s of the last radar update may still recalibrate
    t2 = feed_rsa(eng, t_mid, t_mid + 20, lambda _: true_r, rng, p0_error_db=-4.0)
    s2 = eng.state(t2)
    assert s2.verdict == "passive" and s2.status == "tracking"
    assert (s2.p0_offset_db, s2.p0_updates) == (s_mid.p0_offset_db, s_mid.p0_updates)  # no radar, no recal
    assert abs(s2.range_m - true_r) < 2.0 * s2.range_sigma_m
    # rule 9: floor at half a passive measurement's sigma
    c = LogDistanceModel(MODEL.p0_dbm + s2.p0_offset_db, sigma_db=math.sqrt(2.5**2 + s2.p0_offset_sigma_db**2))
    floor = 0.5 * s2.range_m * math.log(10) / 20.0 * c.sigma_db
    assert s2.range_sigma_m >= floor - 1e-9
    # sigma is lower than before recalibration (the point of the demo)
    assert c.sigma_db < 3.0


def test_p0_not_recalibrated_with_old_or_near_radar() -> None:
    rng = np.random.default_rng(2)
    eng = FusionEngine()
    # radar at 2 m: below p0_min_range_m
    t = T0
    while t < T0 + 5:
        eng.on_message(rsa(t, MODEL.power_at(2.0) + rng.normal(0, 1.0)), t)
        eng.on_message(radar(t + 0.1, 2.0, None), t + 0.1)
        eng.on_message(radar(t + 0.3, 2.0, None), t + 0.3)
        t += 0.5
    assert eng.state(t).p0_updates == 0


def test_p0_offset_survives_track_drop_and_reset(rng: np.random.Generator) -> None:
    eng = FusionEngine()
    t = T0
    while t < T0 + 10:
        eng.on_message(rsa(t, MODEL.power_at(15.0) - 4.0 + rng.normal(0, 2.0)), t)
        eng.on_message(radar(t + 0.1, 15.0, None), t + 0.1)
        eng.on_message(radar(t + 0.3, 15.0, None), t + 0.3)
        t += 0.5
    s = eng.state(t)
    assert s.p0_updates > 0
    eng.reset()
    assert eng.state(t).status == "no_drone"
    assert eng.state(t).p0_offset_db == s.p0_offset_db
    t2 = t + 30.0
    eng.on_message(rsa(t2, -70.0), t2)
    s2 = eng.state(t2)
    assert s2.p0_offset_db == s.p0_offset_db and s2.p0_updates == s.p0_updates


def test_set_models_hot_reload() -> None:
    eng = FusionEngine()
    eng.on_message(rsa(T0, -70.0), T0)
    eng.on_message(rsa(T0 + 0.5, -70.0), T0 + 0.5)
    eng.on_message(rsa(T0 + 1.0, -70.0), T0 + 1.0)
    r_default = eng.state(T0 + 1.0).passive_range_m
    eng.set_models({"5g8": LogDistanceModel(p0_dbm=-38.0, n=2.0, sigma_db=4.0)})
    r_cal = eng.state(T0 + 1.0).passive_range_m
    assert r_cal == pytest.approx(r_default * 10 ** (-6.0 / 20.0), rel=1e-6)
    assert eng.state(T0 + 1.0).p0_offset_sigma_db == 4.0


# ---------------------------------------------------------------------------------------------------- rule 4
def test_passive_bucket_mean_in_db() -> None:
    eng = FusionEngine()
    eng.on_message(rsa(T0, -60.0), T0)
    eng.on_message(rsa(T0 + 0.5, -70.0), T0 + 0.5)
    assert eng.state(T0 + 0.5).range_m is None  # bucket not closed yet
    assert eng.state(T0 + 0.5).verdict == "passive"
    eng.on_message(rsa(T0 + 1.0, -80.0), T0 + 1.0)  # closes [T0, T0+1)
    expected, _ = eng._corrected("5g8").range_from_power(-65.0)
    s = eng.state(T0 + 1.0)
    assert s.range_m == pytest.approx(expected)
    assert s.passive_range_m == pytest.approx(eng._corrected("5g8").range_from_power(-80.0)[0])


def test_passive_range_recomputed_message_range_only_without_power() -> None:
    eng = FusionEngine()
    for k in range(3):  # message range_m is ignored when p_dbm is present
        eng.on_message(rsa(T0 + 0.5 * k, -70.0, range_m=5.0), T0 + 0.5 * k)
    assert eng.state(T0 + 1.0).range_m == pytest.approx(eng._corrected("5g8").range_from_power(-70.0)[0])
    eng2 = FusionEngine()
    for k in range(3):  # no power: the message range is used
        eng2.on_message(rsa(T0 + 0.5 * k, None, range_m=50.0), T0 + 0.5 * k)
    assert eng2.state(T0 + 1.0).range_m == pytest.approx(50.0)
    eng3 = FusionEngine()
    for k in range(3):  # neither power nor range nor band: presence only
        eng3.on_message(rsa(T0 + 0.5 * k, None, f_hz=None), T0 + 0.5 * k)
    s3 = eng3.state(T0 + 1.0)
    assert s3.verdict == "passive" and s3.range_m is None


# ---------------------------------------------------------------------------------------------------- rule 7
def test_five_rejections_reinitialise_track() -> None:
    eng = FusionEngine()
    t = feed_radar(eng, T0, T0 + 3, lambda t: 20.0, None)
    for k in range(4):
        tr = t + 0.2 * k
        eng.on_message(radar(tr, 120.0, None), tr)
        assert eng.state(tr).range_m == pytest.approx(20.0, abs=1.0)  # rejected
    tr = t + 0.8
    eng.on_message(radar(tr, 120.0, None), tr)
    s = eng.state(tr)
    assert s.range_m == pytest.approx(120.0)
    assert s.range_sigma_m == pytest.approx(2.5)
    assert s.v_radial_mps == 0.0


def test_rejections_spread_over_more_than_3s_do_not_reinitialise() -> None:
    eng = FusionEngine()
    t = T0
    for k in range(30):  # radar keeps the track at 20 m; an outlier every 0.8 s
        eng.on_message(radar(t, 20.0, None), t)
        if k % 4 == 3:
            eng.on_message(radar(t + 0.01, 120.0, None), t + 0.01)
        t += 0.2
    assert eng.state(t).range_m == pytest.approx(20.0, abs=1.0)


# ---------------------------------------------------------------------------------------------------- rule 8
def test_silence_coasting_then_no_drone(rng: np.random.Generator) -> None:
    eng = FusionEngine()
    t = T0
    while t < T0 + 5:
        eng.on_message(rsa(t, MODEL.power_at(20.0) + rng.normal(0, 2.0)), t)
        eng.on_message(radar(t + 0.1, 20.0, None), t + 0.1)
        eng.on_message(radar(t + 0.3, 20.0, None), t + 0.3)
        t += 0.5
    last = t - 0.5 + 0.3
    assert eng.state(last + 2.9).status == "tracking"
    s = eng.state(last + 3.1)
    assert s.status == "coasting" and s.range_m is not None
    assert eng.state(last + 8.1).status == "no_drone"
    assert eng.state(last + 8.1).range_m is None
    assert eng.state(last + 8.1).verdict == "none"


def test_coasting_while_seen_without_range_then_drop() -> None:
    eng = FusionEngine()
    t = feed_radar(eng, T0, T0 + 2, lambda t: 20.0, -0.0)
    last_range = t - 0.2
    # the radar keeps seeing (Doppler only) but no range measurement comes any more
    while t < last_range + 9.0:
        eng.on_message(radar(t, None, -0.1, sigma=None), t)
        t += 0.2
        if t - last_range < 2.9:
            assert eng.state(t).status == "tracking"
        elif 3.1 < t - last_range < 7.9:
            st = eng.state(t)
            assert st.status == "coasting" and st.verdict == "radar_only"
        elif t - last_range > 8.1:
            assert eng.state(t).status == "no_drone"
    assert eng.state(t).verdict == "radar_only"


def test_track_dropped_when_no_source_sees_for_coast_s(rng: np.random.Generator) -> None:
    eng = FusionEngine()
    t = feed_rsa(eng, T0, T0 + 5, lambda t: 100.0, rng)
    # rsa now says "no detection" (heartbeat continues)
    end = t
    while t < end + 4.0:
        eng.on_message(rsa(t, None, detected=False), t)
        t += 0.5
        if t - end < 2.9:
            assert eng.state(t).status != "no_drone"
    assert eng.state(t).status == "no_drone"
    # a new detection gives birth to a new track
    eng.on_message(rsa(t, -70.0), t)
    eng.on_message(rsa(t + 1.0, -70.0), t + 1.0)
    assert eng.state(t + 1.0).status == "tracking"


# ---------------------------------------------------------------------------------------------------- rule 10
@pytest.mark.parametrize(("v", "expected"), [(-3.0, True), (0.0, None), (3.0, False)])
def test_approaching_flags(v: float, expected: bool | None) -> None:
    rng = np.random.default_rng(4)
    eng = FusionEngine()
    r0 = 40.0
    t = T0
    while t < T0 + 5:
        eng.on_message(radar(t, r0 + v * (t - T0) + rng.normal(0, 1.0), v + rng.normal(0, 0.3)), t)
        t += 0.2
    s = eng.state(t)
    assert s.approaching is expected
    if expected is True:
        assert s.eta_s == pytest.approx(s.range_m / -s.v_radial_mps)
        assert 0 < s.eta_s < 999
    else:
        assert s.eta_s is None


def test_eta_capped() -> None:
    eng = FusionEngine()
    t = T0
    while t < T0 + 5:
        eng.on_message(radar(t, 4000.0 - 2.0 * (t - T0), -2.0, sigma=1.0), t)
        t += 0.2
    s = eng.state(t)
    assert s.approaching is True and s.eta_s == 999.0


# ---------------------------------------------------------------------------------------------------- rule 11
def test_health() -> None:
    eng = FusionEngine()
    for k in range(20):  # rsa at 2 Hz, clock 0.8 s ahead
        ta = T0 + 0.5 * k
        eng.on_message(rsa(ta, -70.0, t_msg=ta + 0.8), ta)
    for k in range(5):  # radar without t
        ta = T0 + 9.0 + 0.1 * k
        eng.on_message(RadarMsg(t=None, detected=False), ta)
    eng.on_error("rsa")
    eng.on_error("rsa")
    h = eng.state(T0 + 9.6).health
    assert h["rsa"].age_s == pytest.approx(0.1)
    assert h["rsa"].rate_hz == pytest.approx(2.0)
    assert h["rsa"].clock_skew_s == pytest.approx(0.8)
    assert h["rsa"].errors == 2
    assert h["radar"].clock_skew_s is None and h["radar"].errors == 0
    assert h["radar"].rate_hz == pytest.approx(1.0)
    assert h["radar"].age_s == pytest.approx(0.2)
    assert "unknown" not in h
    h2 = eng.state(T0 + 30.0).health
    assert h2["rsa"].rate_hz == 0.0 and h2["rsa"].age_s == pytest.approx(20.5)


def test_messages_out_of_order_do_not_crash() -> None:
    eng = FusionEngine()
    eng.on_message(radar(T0 + 1.0, 20.0, -1.0), T0 + 1.0)
    eng.on_message(radar(T0 + 0.5, 21.0, -1.0), T0 + 0.5)
    eng.on_message(rsa(T0 + 0.2, -70.0), T0 + 0.2)
    eng.on_message(rsa(T0 + 2.0, -70.0), T0 + 2.0)
    s = eng.state(T0 + 2.0)
    assert isinstance(s, FusionState) and s.range_m is not None and math.isfinite(s.range_m)


# ---------------------------------------------------------------------------------------------------- review #8
def test_isolated_radar_detection_neither_creates_track_nor_extends_presence() -> None:
    eng = FusionEngine()
    eng.on_message(radar(T0, 18.0, None), T0)  # one false positive, radar_confirm = 2
    s = eng.state(T0)
    assert s.verdict == "none" and not s.detected
    assert s.status == "no_drone" and s.range_m is None and s.range_sigma_m is None
    assert s.radar_range_m is None
    # the second detection within 1 s confirms: presence and track birth
    eng.on_message(radar(T0 + 0.5, 18.0, None), T0 + 0.5)
    s = eng.state(T0 + 0.5)
    assert s.verdict == "radar_only" and s.status == "tracking"
    assert s.range_m == pytest.approx(18.0, abs=0.5)


def test_isolated_radar_detection_does_not_extend_presence_of_passive_track(rng: np.random.Generator) -> None:
    eng = FusionEngine()
    t = feed_rsa(eng, T0, T0 + 5, lambda t: 30.0, rng)
    end = t
    eng.on_message(rsa(t, None, detected=False), t)  # rsa stops seeing
    # an isolated radar detection neither updates the existing track (final review #3)...
    eng.on_message(radar(t + 0.5, 30.0, None), t + 0.5)
    assert eng.state(t + 0.5).radar_range_m is None
    # ...nor keeps the target "seen": the track is gone coast_s after the rsa stopped seeing
    for k in range(1, 7):  # heartbeats up to end + 3.0
        eng.on_message(rsa(end + 0.5 * k, None, detected=False), end + 0.5 * k)
    s = eng.state(end + 3.05)
    assert s.status == "no_drone" and s.range_m is None


def test_isolated_radar_false_alarm_does_not_hijack_passive_track() -> None:
    """Final review #3: drone at 40 m tracked passively, one isolated radar false alarm at 15 m (radar_confirm = 2)."""
    engs = []
    for false_alarm in (False, True):
        eng, rng = FusionEngine(), np.random.default_rng(3)
        t = feed_rsa(eng, T0, T0 + 8, lambda t: 40.0, rng)
        if false_alarm:
            eng.on_message(radar(t, 15.0, -6.0, sigma=2.5), t)
        eng.on_message(rsa(t, MODEL.power_at(40.0)), t)  # same passive bucket flush in both engines
        engs.append((eng, rng))
    ref, eng = engs[0][0], engs[1][0]
    s, r = eng.state(t), ref.state(t)
    assert s.verdict == r.verdict == "passive"
    assert s.radar_range_m is None  # nothing displayed from an unconfirmed detection
    assert (s.range_m, s.range_sigma_m, s.v_radial_mps) == (r.range_m, r.range_sigma_m, r.v_radial_mps)
    for e, rng in engs:  # following passive buckets: no P0 shift
        feed_rsa(e, t + 0.5, t + 4.0, lambda t: 40.0, rng)
    t += 4.0
    s, r = eng.state(t), ref.state(t)
    assert s.p0_updates == 0 and s.p0_offset_db == 0.0
    assert (s.range_m, s.passive_range_m) == (r.range_m, r.passive_range_m)
    # a second detection within 1 s confirms: from then on the radar updates the track
    eng.on_message(radar(t, 38.0, None), t)
    eng.on_message(radar(t + 0.2, 38.0, None), t + 0.2)
    s = eng.state(t + 0.2)
    assert s.verdict == "confirmed" and s.radar_range_m == pytest.approx(38.0)


# ---------------------------------------------------------------------------------------------------- review #9
def test_huge_finite_powers_do_not_poison_engine() -> None:
    eng = FusionEngine()
    t = T0
    for _ in range(6):  # the bucket mean of two -1e308 overflows to -inf
        eng.on_message(rsa(t, -1e308), t)
        t += 0.5
    s = eng.state(t)
    for x in (s.range_m, s.range_sigma_m, s.passive_range_m, s.passive_range_sigma_m):
        assert x is None or math.isfinite(x)
    json.dumps(state_to_dict(s), allow_nan=False)


# ---------------------------------------------------------------------------------------------------- review #10
def test_p0_not_recalibrated_on_future_radar_reference() -> None:
    """--use-msg-time with the radar clock 2 s ahead: the radar reference is newer than the passive bucket."""
    eng = FusionEngine()
    t = feed_radar(eng, T0 + 2.0, T0 + 4.6, lambda _: 20.0, None)  # radar stamped T0+2 .. T0+4.4
    assert eng.state(t).range_sigma_m < 5.0
    for k in range(3):  # passive samples of [T0+3.5, T0+4.5], flushed at T0+4.5 (radar last at T0+4.4: ok)...
        eng.on_message(rsa(T0 + 3.5 + 0.5 * k, MODEL.power_at(20.0)), T0 + 3.5 + 0.5 * k)
    assert eng.state(T0 + 4.5).p0_updates == 1
    eng2 = FusionEngine()
    feed_radar(eng2, T0 + 2.0, T0 + 4.6, lambda _: 20.0, None)
    for k in range(3):  # ...but a bucket of [T0+1, T0+2] compares with a radar range from up to 2.4 s later
        eng2.on_message(rsa(T0 + 1.0 + 0.5 * k, MODEL.power_at(20.0)), T0 + 1.0 + 0.5 * k)
    assert eng2.state(T0 + 4.5).p0_updates == 0


def test_p0_offset_unbiased_on_steady_approach() -> None:
    """Noise-free approach at 2.4 m/s, exact model: a bucket dated at its end would bias P0 by ~-0.7 dB."""
    eng = FusionEngine()
    true_r = lambda t: 30.0 - 2.4 * (t - T0)
    t = T0
    while t < T0 + 7.0:
        eng.on_message(rsa(t, MODEL.power_at(true_r(t))), t)
        for k in range(3):
            tr = t + 0.1 + 0.15 * k
            eng.on_message(radar(tr, true_r(tr), -2.4), tr)
        t += 0.5
    s = eng.state(t)
    assert s.p0_updates >= 5
    assert s.p0_offset_db == pytest.approx(0.0, abs=0.25)


# --------------------------------------------------------------------------- F1: Doppler-blind radar (hover)
def _blind(t: float, *, v: float | None = 0.0, range_m: float | None = None) -> RadarMsg:
    """A radar non-detection as the radar chain writes it (doppler = v = 0.0, which is NOT a velocity)."""
    doppler = None if v is None else -2.0 * v / (299_792_458.0 / 869.85e6)
    return RadarMsg(t=t, detected=False, range_m=range_m, range_sigma_m=None, doppler_hz=doppler,
                    v_radial_mps=v, snr_db=4.0)


def _approach_then_blind(cfg: FusionConfig | None = None, *, r_stop: float = 8.0, blind_s: float = 3.0,
                         rate_hz: float = 7.8, blind_v: float | None = 0.0,
                         blind_range: float | None = None) -> tuple[FusionEngine, list[FusionState]]:
    """Radar track approaching at 5 m/s down to r_stop, then the target stops: the radar keeps sending
    non-detections for blind_s. Returns the engine and the states sampled during the blind stretch."""
    eng = FusionEngine(cfg or FusionConfig())
    t = feed_radar(eng, T0, T0 + 3.0, lambda t: r_stop + 15.0 - 5.0 * (t - T0), -5.0, rate_hz=rate_hz, sigma=0.5)
    out = []
    t_end = t + blind_s
    while t < t_end - 1e-9:
        eng.on_message(_blind(t, v=blind_v, range_m=blind_range), t)
        out.append(eng.state(t))
        t += 1.0 / rate_hz
    return eng, out


def test_doppler_blind_target_stops_track() -> None:
    _, states = _approach_then_blind()
    late = states[len(states) // 3:]
    assert all(s.range_m is not None and 5.0 < s.range_m < 9.5 for s in states)  # never runs down to 0.5 m
    for s in late:
        assert s.v_radial_mps is not None and abs(s.v_radial_mps) <= 2.0
        assert s.approaching is None and s.eta_s is None  # no "arrival in 1 s" while it hovers
        assert s.v_sigma_mps is not None and s.v_sigma_mps > 0.5  # |v| < 2 m/s is all we know


def test_doppler_blind_reads_nothing_from_the_non_detection() -> None:
    """Rule 3, literally: whatever the detected:false message carries, the result is the same."""
    _, ref = _approach_then_blind()
    for v, r in ((None, None), (30.0, None), (-7.0, 2.0)):
        _, other = _approach_then_blind(blind_v=v, blind_range=r)
        assert [s.range_m for s in other] == [s.range_m for s in ref]
        assert [s.v_radial_mps for s in other] == [s.v_radial_mps for s in ref]


def test_doppler_blind_needs_a_lasting_gap() -> None:
    cfg = FusionConfig()  # the gap counts from the last detection, one radar period before the first non-detection
    _, states = _approach_then_blind(blind_s=cfg.radar_blind_after_s - 1.0 / 7.8 - 0.02)
    assert len(states) >= 3
    assert all(s.v_radial_mps == pytest.approx(-5.0, abs=0.3) for s in states)


def test_doppler_blind_not_applied_out_of_coverage() -> None:
    _, states = _approach_then_blind(r_stop=40.0)  # beyond radar_max_range_m: losing it means nothing
    assert all(s.v_radial_mps == pytest.approx(-5.0, abs=0.3) for s in states)
    _, states = _approach_then_blind(FusionConfig(radar_max_range_m=60.0), r_stop=40.0)
    assert abs(states[-1].v_radial_mps) <= 2.0  # type: ignore[arg-type]


def test_doppler_blind_needs_a_live_radar() -> None:
    """A radar that stops sending altogether is a dead radar, not a slow target: plain extrapolation."""
    eng = FusionEngine()
    t = feed_radar(eng, T0, T0 + 3.0, lambda t: 23.0 - 5.0 * (t - T0), -5.0, sigma=0.5)
    s = eng.state(t + 1.5)
    assert s.v_radial_mps == pytest.approx(-5.0, abs=0.3)


def test_doppler_blind_constraint_rate_independent() -> None:
    """Non-detections at 20 Hz do not shrink the velocity sigma below what |v| < v_min allows."""
    _, states = _approach_then_blind(blind_s=2.8, rate_hz=20.0)  # 3 s unseen: track dropped (rule 8)
    assert states[-1].v_sigma_mps is not None and states[-1].v_sigma_mps > 0.6


def test_doppler_blind_reacquisition_follows_new_velocity() -> None:
    eng, states = _approach_then_blind()
    t = states[-1].t + 1.0 / 7.8
    t_start = t
    t = feed_radar(eng, t, t + 0.6, lambda tt: 8.0 + 5.0 * (tt - t_start), +5.0, rate_hz=7.8, sigma=0.5)
    s = eng.state(t)
    assert s.v_radial_mps == pytest.approx(5.0, abs=0.5)
    assert s.approaching is False


def test_doppler_blind_disabled_with_zero_max_range() -> None:
    """pf-fusion --radar-max-range 0: no F1 constraint at all (final review #1)."""
    _, states = _approach_then_blind(FusionConfig(radar_max_range_m=0.0))
    assert all(s.v_radial_mps == pytest.approx(-5.0, abs=0.3) for s in states)


def test_new_track_leaves_doppler_blind_episode() -> None:
    """Final review #1: a re-initialised track (rule 7) does not inherit the Doppler-blind flag."""
    eng, states = _approach_then_blind(blind_s=1.5)
    assert eng._blind
    t = states[-1].t
    for k in range(6):  # confirmed radar detections far from the track: rejected, then re-initialisation
        tk = t + 0.1 * (k + 1)
        eng.on_message(radar(tk, 60.0, None, sigma=0.5), tk)
    assert eng.state(tk).range_m == pytest.approx(60.0, abs=1.0)
    assert not eng._blind and eng._last_blind_t == -math.inf


# F1 traps (final review #1), on the message simulator: the radar's real coverage is 15 m (fading to 0 at 20 m) and the
# target recedes at 5 m/s after a turn at 6 m; and a radar that keeps sending non-detections but never detects.
def _sim_run(waypoints, sim_cfg, seed: int, cfg: FusionConfig | None = None):
    from pf.scenario import Scenario
    from pf.sim_msgs import Truth, generate

    sc = Scenario(name="f1", waypoints=waypoints, t_on_s=0.0, t_off_s=waypoints[-1][0])
    eng, out = FusionEngine(cfg or FusionConfig()), []
    for t, item in generate(sc, sim_cfg, seed=seed):
        if isinstance(item, Truth):
            out.append((item, eng.state(t)))
        else:
            eng.on_message(item, t)
    return out


@pytest.mark.parametrize("seed", range(3))
def test_doppler_blind_released_when_radar_coverage_is_shorter(seed: int) -> None:
    from pf.sim_msgs import SimConfig

    out = _sim_run(((0.0, 45.0), (7.8, 6.0), (27.8, 106.0)), SimConfig(radar_max_range_m=15.0), seed)
    late = [(tr, st) for tr, st in out if tr.t >= 22.0]
    assert late and all(st.range_m is not None and st.range_sigma_m is not None for _, st in late)
    for tr, st in late:  # before the fix: 14-17 m +- 4 m while the target is at 72-106 m
        assert abs(st.range_m - tr.range_m) <= 3.0 * st.range_sigma_m  # type: ignore[operator]
    assert all(st.range_m > 30.0 for tr, st in late if tr.t >= 24.0)  # type: ignore[operator]


@pytest.mark.parametrize("seed", range(3))
def test_doppler_blind_never_applied_without_radar_lock(seed: int) -> None:
    """A radar that never detected the target says nothing about its speed: same track as with F1 disabled."""
    from pf.sim_msgs import SimConfig

    wp = ((0.0, 40.0), (10.0, 10.0), (20.0, 10.0), (30.0, 40.0))
    mute = SimConfig(radar_min_speed_mps=1e9)  # non-detections only
    out = _sim_run(wp, mute, seed)
    ref = _sim_run(wp, mute, seed, FusionConfig(radar_max_range_m=0.0))
    assert [st.range_m for _, st in out] == [st.range_m for _, st in ref]
    assert [st.v_sigma_mps for _, st in out] == [st.v_sigma_mps for _, st in ref]


def test_doppler_blind_stops_after_lock_age() -> None:
    """Constraint only within radar_lock_max_age_s of the last accepted radar update (final review #1)."""
    cfg = FusionConfig()
    eng, states = _approach_then_blind(blind_s=2.5)
    assert eng._blind
    t = states[-1].t
    while t < eng._last_radar_accept_t + cfg.radar_lock_max_age_s + 1.0:  # passive keeps the track alive
        t += 0.5
        eng.on_message(rsa(t, MODEL.power_at(8.0)), t)
        eng.on_message(_blind(t), t)
    assert not eng._blind
