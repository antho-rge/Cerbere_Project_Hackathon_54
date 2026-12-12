"""Detector core (SPEC §7.6, acceptance list L4 in §9.3).

Frames come from a small local generator (the L5 simulator is developed in parallel):
noise -105 dBm per bin with exponential fluctuation, bursty Wi-Fi (p = 0.3) and flat emitters.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field

import numpy as np
import pytest

from pf.config import BANDS_HZ
from pf.detect.detector import Detection, Detector, DetectorConfig, Reference
from pf.spectrum.base import SpectrumFrame

BIN_HZ = 200e3
RATE_HZ = 8.0
T0 = 1_765_500_000.0
NOISE_DBM = -105.0
WIFI_DBM = -80.0
WIFI_CHANNELS_HZ = (2.412e9, 2.437e9, 2.462e9, 5.745e9)
WIFI_BW_HZ = 20e6
WIFI_P = 0.3


def make_grid(bin_hz: float = BIN_HZ, offset_hz: float = 0.0) -> np.ndarray:
    return np.concatenate([np.arange(lo + bin_hz / 2 + offset_hz, hi, bin_hz) for lo, hi in BANDS_HZ])


def dbm(x: float) -> float:
    return 10.0 ** (x / 10.0)


@dataclass
class Emitter:
    f_center_hz: float
    bw_hz: float
    bin_dbm: float  # mean power per bin
    t_on: float = 0.0  # seconds since T0
    t_off: float = float("inf")
    duty: float = 1.0  # 1.0: always on; 0.5: one frame out of two
    draw: np.random.Generator | None = None  # if set: on in each frame with probability ``duty``

    def mask(self, freqs: np.ndarray) -> np.ndarray:
        return np.abs(freqs - self.f_center_hz) < self.bw_hz / 2

    def total_dbm(self, freqs: np.ndarray) -> float:
        return 10.0 * np.log10(dbm(self.bin_dbm) * int(np.sum(self.mask(freqs))))

    def active(self, k: int, ts: float) -> bool:
        if not (self.t_on <= ts < self.t_off):
            return False
        if self.duty >= 1.0:
            return True
        if self.draw is not None:
            return bool(self.draw.random() < self.duty)
        period = round(1.0 / self.duty)
        return k % period == 0


@dataclass
class FrameGen:
    seed: int = 0
    emitters: list[Emitter] = field(default_factory=list)
    wifi: bool = True
    freqs: np.ndarray = field(default_factory=make_grid)
    bin_hz: float = BIN_HZ
    t_start: float = 0.0  # seconds since T0 of the first frame
    wifi_p: float = WIFI_P  # probability that a Wi-Fi channel is on in a frame (may change mid-run)

    def __post_init__(self) -> None:
        self.rng = np.random.default_rng(self.seed)
        self.k = 0
        self.wifi_masks = [np.abs(self.freqs - f) < WIFI_BW_HZ / 2 for f in WIFI_CHANNELS_HZ]

    def next(self) -> SpectrumFrame:
        ts = self.t_start + self.k / RATE_HZ
        n = self.freqs.size
        mean = np.full(n, dbm(NOISE_DBM))
        if self.wifi:
            for m in self.wifi_masks:
                if self.rng.random() < self.wifi_p:
                    mean[m] += dbm(WIFI_DBM)
        for e in self.emitters:
            if e.active(self.k, ts):
                mean[e.mask(self.freqs)] += dbm(e.bin_dbm)
        lin = mean * self.rng.exponential(1.0, n)
        frame = SpectrumFrame(
            t=T0 + ts,
            freqs_hz=self.freqs,
            power_dbm=(10.0 * np.log10(lin)).astype(np.float32),
            bin_hz=self.bin_hz,
            rbw_hz=self.bin_hz,
            calibrated=True,
        )
        self.k += 1
        return frame

    def run(self, det: Detector, until_s: float) -> list[Detection]:
        out = []
        while self.t_start + self.k / RATE_HZ < until_s:
            d = det.push(self.next())
            if d is not None:
                out.append(d)
        return out


def rel(d: Detection) -> float:
    return d.t - T0


DRONE = {"f_center_hz": 5.800e9, "bw_hz": 10e6, "bin_dbm": NOISE_DBM + 10.0}


# ---------------------------------------------------------------- baseline


def test_baseline_then_armed_and_period():
    cfg = DetectorConfig(baseline_s=20.0)
    det = Detector(cfg)
    gen = FrameGen(seed=1)
    assert det.state == "baseline" and det.reference is None and det.last_stats() is None
    # fewer than 3 frames in the window: nothing to say
    assert det.push(gen.next()) is None
    assert det.push(gen.next()) is None

    dets = gen.run(det, 19.9)
    assert det.state == "baseline" and det.reference is None
    assert all(not d.detected and d.f_center_hz is None for d in dets)
    assert 0.9 < det.baseline_progress < 1.0

    dets += gen.run(det, 20.6)
    assert det.state == "armed" and det.baseline_progress == 1.0
    ref = det.reference
    assert ref is not None
    assert ref.levels_db.shape == (2, gen.freqs.size)
    assert np.array_equal(ref.freqs_hz, gen.freqs) and ref.bin_hz == BIN_HZ
    # Wi-Fi bins got a higher threshold than quiet bins
    wifi_bins = np.abs(gen.freqs - 2.437e9) < 8e6
    quiet_bins = np.abs(gen.freqs - 5.85e9) < 8e6
    assert np.median(ref.levels_db[1, wifi_bins]) > np.median(ref.levels_db[1, quiet_bins]) + 15

    # one Detection every period_s
    ts = np.array([d.t for d in dets])
    assert np.allclose(np.diff(ts), cfg.period_s)

    freqs, cont = det.last_stats()
    assert freqs.shape == cont.shape == gen.freqs.shape


# ------------------------------------------------------------ false alarms


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_no_false_alarm_noise_and_bursty_wifi(seed):
    det = Detector(DetectorConfig())
    dets = FrameGen(seed=seed).run(det, 300.0)
    assert det.state == "armed"
    assert len(dets) >= 590
    assert not any(d.detected for d in dets)


@pytest.mark.parametrize("seed", [0, 2])
def test_no_false_alarm_single_24ghz_band_when_wifi_traffic_rises(seed):
    """Review #7a: 2.4 GHz alone (runbook §10.2), Wi-Fi channels = 75 % of the bins.

    Learned with moderate traffic (p = 0.15), then the traffic rises (p = 0.5): the floor of the
    "continuous" reference must come from the noise spread, not from the Wi-Fi excess.
    """
    grid = np.arange(2.400e9 + BIN_HZ / 2, 2.480e9, BIN_HZ)
    gen = FrameGen(seed=seed, freqs=grid, wifi_p=0.15)
    det = Detector(DetectorConfig())
    gen.run(det, 20.6)
    assert det.state == "armed"
    gen.wifi_p = 0.5
    dets = gen.run(det, 120.0)
    assert len(dets) >= 190
    assert not any(d.detected for d in dets)


# --------------------------------------------------------------- detection


def test_detects_flat_10mhz_emitter():
    t_on = 25.0
    drone = Emitter(**DRONE, t_on=t_on)
    gen = FrameGen(seed=3, emitters=[drone])
    det = Detector(DetectorConfig())
    dets = gen.run(det, t_on + 15.0)

    before = [d for d in dets if rel(d) < t_on]
    assert not any(d.detected for d in before)
    first = next(d for d in dets if d.detected)
    assert t_on <= rel(first) < t_on + 2.0

    settled = [d for d in dets if rel(d) >= t_on + 3.0]
    assert settled and all(d.detected for d in settled)
    p_true = drone.total_dbm(gen.freqs)
    for d in settled:
        assert d.kind == "continuous"
        assert abs(d.f_center_hz - 5.800e9) <= 0.5e6
        assert abs(d.bw_hz - 10e6) <= 2e6
        assert abs(d.p_dbm - p_true) <= 1.5
        assert d.excess_db > DetectorConfig().margin_db


def test_narrow_1mhz_emitter_not_detected():
    narrow = Emitter(f_center_hz=5.800e9, bw_hz=1e6, bin_dbm=NOISE_DBM + 20.0, t_on=25.0)
    det = Detector(DetectorConfig())
    dets = FrameGen(seed=4, emitters=[narrow]).run(det, 60.0)
    assert not any(d.detected for d in dets)


def test_half_duty_emitter_is_bursty():
    t_on = 25.0
    burst = Emitter(**DRONE, t_on=t_on, duty=0.5)
    det = Detector(DetectorConfig())
    dets = FrameGen(seed=5, emitters=[burst]).run(det, t_on + 20.0)
    first = next(d for d in dets if d.detected)
    assert rel(first) < t_on + 2.0
    settled = [d for d in dets if rel(d) >= t_on + 2.0]
    assert all(d.detected for d in settled)
    assert all(d.kind == "bursty" for d in settled)
    assert abs(np.median([d.f_center_hz for d in settled]) - 5.800e9) <= 0.5e6


HALF_DUTY_20DB = {**DRONE, "bin_dbm": NOISE_DBM + 20.0, "duty": 0.5}


def test_half_duty_strong_emitter_is_bursty():
    """Review #7b: 4 frames on out of 8 at +20 dB. A plain median on the even window averages
    the dB of one noise frame and one signal frame (~+8 dB) and called it "continuous"."""
    t_on = 25.0
    dets = FrameGen(seed=19, emitters=[Emitter(**HALF_DUTY_20DB, t_on=t_on)]).run(
        Detector(DetectorConfig()), 85.0
    )
    settled = [d for d in dets if rel(d) >= t_on + 2.0]
    assert len(settled) >= 115 and all(d.detected for d in settled)
    # residual "continuous": the lower median is then the loudest of the 4 noise frames, which
    # now and then exceeds the continuous reference by the margin over a 3 MHz band
    assert np.mean([d.kind == "bursty" for d in settled]) >= 0.95
    assert abs(np.median([d.f_center_hz for d in settled]) - 5.800e9) <= 0.5e6


def test_random_half_duty_strong_emitter_mostly_bursty():
    """Review #7b with a random draw: on in each frame with p = 0.5 at +20 dB.

    A window holds >= 5 frames on out of 8 (then legitimately "continuous") 36 % of the time;
    the plain median also called the 4-out-of-8 windows "continuous" (64 % in total)."""
    t_on = 25.0
    burst = Emitter(**HALF_DUTY_20DB, t_on=t_on, draw=np.random.default_rng(20))
    dets = FrameGen(seed=20, emitters=[burst]).run(Detector(DetectorConfig()), 85.0)
    settled = [d for d in dets if rel(d) >= t_on + 2.0]
    assert len(settled) >= 115 and all(d.detected for d in settled)
    assert np.mean([d.kind == "bursty" for d in settled]) > 0.5


def test_strong_emitter_on_wifi_channel_detected():
    t_on = 25.0
    strong = Emitter(f_center_hz=2.437e9, bw_hz=10e6, bin_dbm=-70.0, t_on=t_on)
    det = Detector(DetectorConfig())
    dets = FrameGen(seed=6, emitters=[strong]).run(det, t_on + 10.0)
    assert not any(d.detected for d in dets if rel(d) < t_on)
    settled = [d for d in dets if rel(d) >= t_on + 3.0]
    assert settled and all(d.detected for d in settled)
    assert all(abs(d.f_center_hz - 2.437e9) <= 1e6 for d in settled)


def test_continuous_group_preferred_over_stronger_bursty():
    t_on = 25.0
    cont = Emitter(**DRONE, t_on=t_on)
    # one frame in three, 25 dB above noise: more integrated power than the continuous one
    burst = Emitter(f_center_hz=5.850e9, bw_hz=10e6, bin_dbm=NOISE_DBM + 25.0, t_on=t_on, duty=1 / 3)
    det = Detector(DetectorConfig())
    dets = FrameGen(seed=7, emitters=[cont, burst]).run(det, t_on + 10.0)
    settled = [d for d in dets if rel(d) >= t_on + 3.0]
    assert settled and all(d.kind == "continuous" and abs(d.f_center_hz - 5.8e9) < 0.5e6 for d in settled)


# -------------------------------------------------------------- hysteresis


@pytest.mark.parametrize("release", [2, 4])
def test_release_after_exactly_release_negative_evaluations(release):
    t_on, t_off = 25.0, 40.0
    drone = Emitter(**DRONE, t_on=t_on, t_off=t_off)
    det = Detector(DetectorConfig(release=release))
    dets = FrameGen(seed=8, emitters=[drone]).run(det, t_off + 10.0)
    after = [d for d in dets if rel(d) >= t_on + 3.0]
    i_neg = next(i for i, d in enumerate(after) if d.f_center_hz is None)
    assert all(d.detected and d.f_center_hz is not None for d in after[:i_neg])
    tail = after[i_neg:]
    # release - 1 evaluations still detected (measurements None), then released
    for d in tail[: release - 1]:
        assert d.detected and d.f_center_hz is None and d.p_dbm is None and d.kind is None
    assert not tail[release - 1].detected
    assert all(not d.detected for d in tail[release - 1 :])


def test_confirm_needs_consecutive_positives():
    t_on = 25.0
    drone = Emitter(**DRONE, t_on=t_on)
    det = Detector(DetectorConfig(confirm=3))
    dets = FrameGen(seed=9, emitters=[drone]).run(det, t_on + 5.0)
    after = [d for d in dets if rel(d) >= t_on]
    i_first = next(i for i, d in enumerate(after) if d.detected)
    assert i_first >= 2  # at least confirm - 1 positive evaluations before


def test_confirm_counter_restarts_after_a_negative_evaluation():
    """Review #16.2: confirm=3 with evaluations pos, pos, neg, pos, pos, pos -> detected only at
    the 6th. Windows do not overlap (window_s = period_s = 0.5 s, 4 frames) so that the emitter
    is present in exactly the chosen evaluations."""
    cfg = DetectorConfig(window_s=0.5, period_s=0.5, baseline_s=10.0, confirm=3)
    # evaluation times depend only on the frame times: learn them on a dry run
    t_evals = [rel(d) for d in FrameGen(seed=22, wifi=False).run(Detector(cfg), 20.0)]
    first = next(i for i, t in enumerate(t_evals) if t >= 12.0)
    pattern = [True, True, False, True, True, True]
    blocks = [t_evals[first + i] for i, on in enumerate(pattern) if on]
    # frames of the evaluation at te: te - 0.375 ... te (step 0.125 s)
    emitters = [
        Emitter(**{**DRONE, "bin_dbm": NOISE_DBM + 20.0}, t_on=te - 0.4, t_off=te + 0.06) for te in blocks
    ]
    det = Detector(cfg)
    dets = FrameGen(seed=22, wifi=False, emitters=emitters).run(det, 20.0)
    assert [rel(d) for d in dets] == t_evals
    assert not any(d.detected for d in dets[:first])
    window = dets[first : first + len(pattern)]
    assert [d.detected for d in window] == [False, False, False, False, False, True]
    assert window[-1].kind == "continuous" and abs(window[-1].f_center_hz - 5.8e9) <= 0.5e6


# ------------------------------------------------------------------ ignore


def test_ignore_hz_masks_band():
    drone = Emitter(**DRONE, t_on=25.0)
    det = Detector(DetectorConfig(ignore_hz=((5.79e9, 5.81e9),)))
    dets = FrameGen(seed=10, emitters=[drone]).run(det, 40.0)
    assert not any(d.detected for d in dets)

    # same scene without ignore_hz: detected
    det = Detector(DetectorConfig())
    dets = FrameGen(seed=10, emitters=[drone]).run(det, 40.0)
    assert any(d.detected for d in dets)


# ---------------------------------------------------------------- reference


def test_reference_save_load_roundtrip(tmp_path):
    det = Detector(DetectorConfig(baseline_s=5.0))
    FrameGen(seed=11).run(det, 6.0)
    ref = det.reference
    assert ref is not None
    ref = Reference(ref.freqs_hz, ref.levels_db, ref.bin_hz, {**ref.meta, "backend": "sim", "gain": None})
    path = tmp_path / "reference.npz"
    ref.save(path)
    assert path.exists()
    back = Reference.load(path)
    assert np.array_equal(back.freqs_hz, ref.freqs_hz)
    assert np.array_equal(back.levels_db, ref.levels_db)
    assert back.bin_hz == ref.bin_hz
    assert back.meta == ref.meta

    # a detector built on a loaded reference is armed at once and detects
    det2 = Detector(DetectorConfig(), back)
    assert det2.state == "armed" and det2.baseline_progress == 1.0 and det2.reference is back
    dets = FrameGen(seed=12, emitters=[Emitter(**DRONE, t_on=2.0)]).run(det2, 6.0)
    assert any(d.detected for d in dets)


def test_other_grid_is_interpolated_with_single_warning():
    det = Detector(DetectorConfig(baseline_s=10.0))
    FrameGen(seed=13).run(det, 10.5)
    assert det.state == "armed"

    other = make_grid(bin_hz=250e3, offset_hz=30e3)
    gen = FrameGen(seed=14, emitters=[Emitter(**DRONE, t_on=12.0)], freqs=other, bin_hz=250e3, t_start=10.625)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        dets = gen.run(det, 20.0)
    grid_warnings = [w for w in caught if "grid" in str(w.message)]
    assert len(grid_warnings) == 1
    freqs, cont = det.last_stats()
    assert freqs.size == det.reference.freqs_hz.size == cont.size
    assert not any(d.detected for d in dets if rel(d) < 12.0)
    settled = [d for d in dets if rel(d) >= 15.0]
    assert settled and all(d.detected and abs(d.f_center_hz - 5.8e9) < 0.5e6 for d in settled)


# ------------------------------------------------------- non-finite values (review #4)


class _Corrupt:
    """Wraps a FrameGen and corrupts chosen bins of chosen frames with a non-finite value."""

    def __init__(self, gen: FrameGen, bad: dict[int, tuple[np.ndarray, float]]) -> None:
        self.gen = gen
        self.bad = bad  # frame index -> (bin mask, value)

    def run(self, det: Detector, until_s: float) -> list[Detection]:
        out = []
        while self.gen.t_start + self.gen.k / RATE_HZ < until_s:
            k = self.gen.k
            frame = self.gen.next()
            if k in self.bad:
                mask, value = self.bad[k]
                power = frame.power_dbm.copy()
                power[mask] = value
                frame = SpectrumFrame(frame.t, frame.freqs_hz, power, frame.bin_hz, frame.rbw_hz, True)
            d = det.push(frame)
            if d is not None:
                out.append(d)
        return out


@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
def test_non_finite_bin_while_learning_does_not_blind_the_detector(value):
    t_on = 25.0
    drone = Emitter(**DRONE, t_on=t_on)
    gen = FrameGen(seed=15, emitters=[drone])
    one_bin = np.zeros(gen.freqs.size, dtype=bool)
    one_bin[np.argmin(np.abs(gen.freqs - 2.45e9))] = True
    det = Detector(DetectorConfig())
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # no "All-NaN slice" / "invalid value" warnings either
        dets = _Corrupt(gen, {40: (one_bin, value)}).run(det, t_on + 10.0)
    assert det.state == "armed"
    assert np.all(np.isfinite(det._thr))
    assert not any(d.detected for d in dets if rel(d) < t_on)
    settled = [d for d in dets if rel(d) >= t_on + 3.0]
    assert settled and all(d.detected and d.kind == "continuous" for d in settled)
    assert all(abs(d.f_center_hz - 5.8e9) <= 0.5e6 and np.isfinite(d.p_dbm) for d in settled)


def test_non_finite_bins_while_armed_give_finite_measurements():
    t_on = 25.0
    drone = Emitter(**DRONE, t_on=t_on)
    gen = FrameGen(seed=16, emitters=[drone])
    in_band = drone.mask(gen.freqs)
    some = in_band & (np.cumsum(in_band) % 3 == 0)  # a third of the emitter bins
    k0, k1 = int(t_on * RATE_HZ), int((t_on + 10) * RATE_HZ)
    bad = {k: (some, np.nan if k % 4 else np.inf) for k in range(k0, k1, 2)}  # one frame in two
    det = Detector(DetectorConfig())
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        dets = _Corrupt(gen, bad).run(det, t_on + 10.0)
    settled = [d for d in dets if rel(d) >= t_on + 3.0]
    assert settled and all(d.detected for d in settled)
    for d in settled:
        assert np.isfinite([d.f_center_hz, d.bw_hz, d.p_dbm, d.excess_db]).all()
        assert abs(d.f_center_hz - 5.8e9) <= 0.5e6


def test_reference_with_non_finite_levels_is_usable():
    det = Detector(DetectorConfig(baseline_s=5.0))
    FrameGen(seed=17).run(det, 6.0)
    ref = det.reference
    levels = ref.levels_db.copy()
    levels[:, 10] = np.nan
    levels[0, 20] = np.inf
    levels[1, 30] = -np.inf
    det2 = Detector(DetectorConfig(), Reference(ref.freqs_hz, levels, ref.bin_hz, ref.meta))
    assert np.all(np.isfinite(det2._thr))
    dets = FrameGen(seed=18, emitters=[Emitter(**DRONE, t_on=2.0)]).run(det2, 8.0)
    assert any(d.detected for d in dets)
    assert not any(d.detected for d in dets if rel(d) < 2.0)


# ------------------------------------------------------- degenerate grids (review #12)


def _frame(t: float, freqs: np.ndarray, power: np.ndarray) -> SpectrumFrame:
    return SpectrumFrame(T0 + t, freqs, power.astype(np.float32), BIN_HZ, BIN_HZ, True)


def test_empty_first_frame_is_a_clear_error():
    det = Detector(DetectorConfig())
    empty = np.array([], dtype=np.float64)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(ValueError, match="empty"):
            det.push(_frame(0.0, empty, empty))


def test_empty_reference_grid_is_a_clear_error():
    empty = np.array([], dtype=np.float64)
    ref = Reference(empty, np.zeros((2, 0), dtype=np.float32), BIN_HZ)
    with pytest.raises(ValueError, match="empty"):
        Detector(DetectorConfig(), ref)


def test_empty_frame_after_learning_is_a_clear_error():
    det = Detector(DetectorConfig(baseline_s=2.0))
    FrameGen(seed=21).run(det, 3.0)
    empty = np.array([], dtype=np.float64)
    with pytest.raises(ValueError, match="empty"):
        det.push(_frame(3.0, empty, empty))


def test_measurements_finite_when_linear_power_underflows():
    """Reference and frames in (relative) dB so low that 10**(dB/10) underflows to 0: the
    group power sum is 0, which gave a NaN centre (0/0) and p_dbm = -inf."""
    freqs = make_grid()
    ref = Reference(freqs, np.full((2, freqs.size), -5000.0, dtype=np.float32), BIN_HZ)
    det = Detector(DetectorConfig(confirm=1), ref)
    power = np.full(freqs.size, -4000.0)
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # no "divide by zero" / "invalid value" either
        dets = [det.push(_frame(k / RATE_HZ, freqs, power)) for k in range(8)]
    hits = [d for d in dets if d is not None and d.detected]
    assert hits
    for d in hits:
        assert np.isfinite([d.f_center_hz, d.bw_hz, d.p_dbm, d.excess_db]).all()
        lo, hi = BANDS_HZ[0] if d.f_center_hz < 4e9 else BANDS_HZ[1]
        assert lo < d.f_center_hz < hi


# ------------------------------------------------------- reference file (review #22)


def _small_reference(level: float) -> Reference:
    freqs = make_grid()
    return Reference(freqs, np.full((2, freqs.size), level, dtype=np.float32), BIN_HZ, {"level": level})


def test_reference_save_creates_parent_directory(tmp_path):
    path = tmp_path / "runs" / "sub" / "reference.npz"
    _small_reference(-100.0).save(path)
    assert Reference.load(path).meta == {"level": -100.0}


def test_reference_save_is_atomic(tmp_path, monkeypatch):
    path = tmp_path / "reference.npz"
    _small_reference(-100.0).save(path)

    def broken_savez(fh, **arrays):
        fh.write(b"partial garbage")
        raise OSError("disk full")

    monkeypatch.setattr(np, "savez", broken_savez)
    with pytest.raises(OSError, match="disk full"):
        _small_reference(-90.0).save(path)
    monkeypatch.undo()
    # the previous file is intact and no temporary file is left behind
    back = Reference.load(path)
    assert back.meta == {"level": -100.0} and np.all(back.levels_db == -100.0)
    assert [p.name for p in tmp_path.iterdir()] == ["reference.npz"]

    # a successful save replaces it
    _small_reference(-90.0).save(path)
    assert Reference.load(path).meta == {"level": -90.0}
    assert [p.name for p in tmp_path.iterdir()] == ["reference.npz"]


# ---------------------------------------------------------------- band lock (bonus B3)


def _locked_run(det: Detector, gen: FrameGen, until_s: float) -> list[tuple[Detection, tuple | None]]:
    out = []
    while gen.t_start + gen.k / RATE_HZ < until_s:
        d = det.push(gen.next())
        if d is not None:
            out.append((d, det.locked_band_hz))
    return out


def test_band_lock_after_lock_after_measured_evaluations_then_released():
    t_on, t_off = 12.0, 22.0
    drone = Emitter(**DRONE, t_on=t_on, t_off=t_off)
    gen = FrameGen(seed=30, emitters=[drone])
    cfg = DetectorConfig(baseline_s=8.0)
    out = _locked_run(Detector(cfg), gen, t_off + 6.0)
    assert all(lock is None for d, lock in out if rel(d) < t_on)
    measured = [i for i, (d, _) in enumerate(out) if d.detected and d.p_dbm is not None]
    first_lock = next(i for i, (_, lock) in enumerate(out) if lock is not None)
    assert first_lock == measured[cfg.lock_after - 1]  # the 4th measured evaluation in a row
    lo, hi = out[first_lock][1]
    assert lo == pytest.approx(5.795e9 - cfg.lock_margin_hz, abs=0.5e6)
    assert hi == pytest.approx(5.805e9 + cfg.lock_margin_hz, abs=0.5e6)
    p_true = drone.total_dbm(gen.freqs)
    locked = [d for d, lock in out if lock is not None and rel(d) < t_off]
    assert len(locked) >= 10
    for d in locked:
        assert d.detected and d.kind == "continuous"
        assert abs(d.p_dbm - p_true) <= 1.5
        assert abs(d.f_center_hz - 5.8e9) <= 0.5e6
        assert abs(d.bw_hz - 10e6) <= 1e6
    assert all(lock is None for d, lock in out if not d.detected)  # released with the detection
    assert out[-1][1] is None and not out[-1][0].detected


def test_band_lock_disabled_never_locks():
    drone = Emitter(**DRONE, t_on=10.0)
    det = Detector(DetectorConfig(baseline_s=8.0, band_lock=False))
    out = _locked_run(det, FrameGen(seed=31, emitters=[drone]), 20.0)
    assert any(d.detected for d, _ in out) and all(lock is None for _, lock in out)


def test_band_lock_moves_when_frozen_band_empties_while_detection_holds():
    """Emitter A stops, emitter B (elsewhere) keeps the detection: the lock leaves A for B."""
    a = Emitter(**DRONE, t_on=10.0, t_off=20.0)
    b = Emitter(f_center_hz=5.860e9, bw_hz=8e6, bin_dbm=NOISE_DBM + 8.0, t_on=16.0)
    cfg = DetectorConfig(baseline_s=8.0)
    out = _locked_run(Detector(cfg), FrameGen(seed=32, emitters=[a, b]), 30.0)
    assert all(d.detected for d, _ in out if rel(d) >= 12.0)
    at_a = [lock for d, lock in out if 14.0 <= rel(d) < 20.0]
    assert at_a and all(lock is not None and lock[0] < 5.8e9 < lock[1] for lock in at_a)
    late = [(d, lock) for d, lock in out if rel(d) >= 26.0]
    assert late and all(lock is not None and lock[0] < 5.86e9 < lock[1] for _, lock in late)
    assert all(abs(d.f_center_hz - 5.86e9) <= 0.5e6 for d, _ in late)


def test_window_stats_with_missing_samples():
    """NaN path: same values as np.nanpercentile; bins with < min_samples samples get NaN."""
    from pf.detect.detector import _window_stats

    rng = np.random.default_rng(0)
    x = rng.normal(-100.0, 5.0, (17, 300))
    x[rng.random(x.shape) < 0.6] = np.nan
    x[:, :4] = np.nan
    x[:2, 4] = -90.0  # 2 samples only
    x[2:, 4] = np.nan
    stats = _window_stats(x, False, 3)
    n = np.sum(~np.isnan(x), axis=0)
    ok = n >= 3
    assert np.all(np.isnan(stats[:, ~ok]))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        np.testing.assert_allclose(stats[0, ok], np.nanpercentile(x, 50, axis=0, method="lower")[ok])
        np.testing.assert_allclose(stats[1, ok], np.nanpercentile(x, 95, axis=0)[ok])
