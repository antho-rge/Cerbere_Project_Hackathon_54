"""Channelizer (spec §5.4): per-tone narrowband slow-time signals at 1 kHz.

DC removal: the RTL-SDR DC residual is estimated per slow sample (mean of its 2 400 input
samples, then a first-order IIR with a 0.2 s time constant, running mean at start-up) and
subtracted before stage 1. Without it, in the `legal` profile (o_k = ±120 kHz, not a CIC
zero) the residual is only ~45 dB down and folds to ∓20 kHz at 100 kHz: with a common
offset near ±20 kHz it lands in the stage-2 passband and beats with the direct carrier.
The tones are never near DC (|o_k| ≥ 100 kHz, offset ≤ 20 kHz); their leakage into the
estimate is < −50 dB and falls back on the CIC stopband, so they are untouched.
Stage 1: fixed mix by exp(-j2π·o_k·n/fs) (precomputed table, periodic over one
slow sample = 2 400 input samples) and decimation by 24 -> 100 kHz. The
decimating average is a 3-stage CIC (three cascaded length-24 moving averages)
rather than a single one: the other tone, 1 MHz away, folds right onto the
wanted tone, and with a single boxcar it would only be ~33 dB down at a 17 kHz
frequency offset; since the received spacing differs from Δf by ~20 Hz (clock
ppm), that would put a false ~20 Hz line in the envelope. With 3 stages it is
~98 dB down. The passband droop is compensated at the NCO frequency of each slow
sample (it varies continuously with the frequency ramp, see below).
Acquisition: Hann-windowed FFT (zero-padded to 32 768) of one internal block,
strongest peak within ±40 kHz, parabolic interpolation -> δ̂_k.
Stage 2: phase-continuous NCO and mean over 100 -> 1 kHz. Inside an internal block
the NCO frequency is a linear ramp δ̂_k + ρ̂_k·t (ρ̂_k = estimated drift rate, Hz/s).
Tracking: once per internal block (100 slow samples = 0.1 s, counted globally
from the first sample), f_res = angle(Σ z[n+1]·conj z[n])·fs_slow/2π (mean residual,
i.e. at mid-block) feeds a second-order (alpha-beta, critically damped) loop:
mid-block frequency += 0.75·f_res, ρ̂ += 0.25·f_res/T (double pole at 0.5). A first-order loop with a
stepped NCO leaves, under a drift D (50-200 Hz/s when the oscillators warm up), a
10 Hz sawtooth error of ~D·T/0.5 that shows up as 10/20/30 Hz lines in |z_k|
(stage-2 sinc and droop compensation); this loop drives the error to zero.
Loss of lock (level drop > 20 dB vs. the acquisition block, or |f_res| > 300 Hz)
marks the block unlocked and re-acquires on the next one.
Periodic check: while tracking, every 10th internal block (once per second) goes
through the acquisition FFT too; if a peak at least 10 dB stronger than the tracked
tone (levels corrected for the stage-1 droop) stands more than 100 Hz away within ±40 kHz, the block is marked unlocked and
the next one re-acquires. Otherwise a receiver started before the transmitter stays
locked on a weak spur: the real carrier, a few kHz away, is mostly rejected by the
stage-2 mean and only pulls the loop a little.

All per-block decisions are taken on complete internal blocks, so the output
does not depend on how the input stream is cut into calls (apart from the
samples emitted before a block's acquisition could complete).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .config import RadarConfig

ACQ_NFFT = 32_768
ACQ_SEARCH_HZ = 40e3
ACQ_MIN_PEAK_DB = 20.0  # acquisition peak must stand this far above the median spectrum
TRACK_GAIN = 0.75  # alpha: frequency correction per block (fraction of f_res)
TRACK_RATE_GAIN = (1.0 - math.sqrt(1.0 - TRACK_GAIN)) ** 2  # beta, critically damped alpha-beta
MAX_RATE_HZ_S = 2000.0  # bound on the drift-rate estimate
LOSS_LEVEL_DB = 20.0
LOSS_FRES_HZ = 300.0
MAX_LEVEL_REJECTS = 10  # after this many acquisitions refused only for low level, accept the new level
LEVEL_FLOOR_DBFS = -200.0
CLIP_THRESHOLD = 1.0 - 1e-6
CIC_ORDER = 3  # stage-1 decimator: cascaded moving averages of length d1
DC_TAU_SLOW = 200  # DC estimator time constant, in slow samples
CHECK_EVERY_BLOCKS = 10  # periodic re-acquisition check while tracking (internal blocks)
CHECK_STRONGER_DB = 10.0  # a peak this much stronger than the tracked tone forces re-acquisition
CHECK_GUARD_HZ = 100.0  # ... if it stands at least this far from the tracked frequency


@dataclass
class ChannelizerOutput:
    z: np.ndarray  # complex64, (K, n_slow)
    locked: np.ndarray  # bool, (K, n_slow)
    level_dbfs: tuple[float, ...]
    freq_offset_hz: tuple[float, ...]
    clip_fraction: float


def _boxcar_gain(f_hz, decim: int, fs: float):
    """Amplitude response of a length-`decim` moving average at frequency f (scalar or array)."""
    a = np.pi * np.asarray(f_hz, dtype=np.float64) / fs
    s = np.sin(a)
    small = np.abs(s) < 1e-12
    g = np.where(small, 1.0, np.sin(decim * a) / (decim * np.where(small, 1.0, s)))
    return float(g) if g.ndim == 0 else g


class _ToneTracker:
    """Stage 2 + acquisition + tracking for one tone, fed with the 100 kHz stream."""

    def __init__(self, fs1: float, fs_slow: float, d1: int, fs_in: float, d2: int, block_slow: int):
        self.fs1 = fs1
        self.fs_slow = fs_slow
        self.d1 = d1
        self.fs_in = fs_in
        self.d2 = d2
        self.block_slow = block_slow
        self.block1 = block_slow * d2  # stage-1 samples per internal block
        self.acq_buf = np.zeros(self.block1, dtype=np.complex64)
        self.blk_z = np.zeros(block_slow, dtype=np.complex64)
        mask_f = np.fft.fftshift(np.fft.fftfreq(ACQ_NFFT, d=1.0 / fs1))
        self._acq_idx = np.nonzero(np.abs(mask_f) <= ACQ_SEARCH_HZ)[0]
        self._acq_freqs = mask_f
        self._acq_win = np.hanning(self.block1)
        # power correction of the stage-1 CIC droop (−7.3 dB at ±40 kHz) for the periodic check,
        # which compares RF levels; no CIC zero within the search band (first one at fs1)
        g2 = _boxcar_gain(mask_f, d1, fs_in) ** (2 * CIC_ORDER)
        self._check_droop_inv = 1.0 / np.maximum(g2, 1e-12)
        self.reset()

    def reset(self) -> None:
        self.pos = 0  # stage-1 index inside the current internal block
        self.acquiring = True  # mode of the current internal block
        self.has_delta = False  # an acquisition has been made at least once
        self.delta = 0.0  # δ̂: NCO frequency at the start of the current block (Hz)
        self.rate = 0.0  # ρ̂: NCO frequency slope inside a block (Hz/s)
        self.phase0 = 0.0  # NCO phase at the start of the current block (rad)
        self.ref_level: float | None = None
        self.level_rejects = 0
        self.check_count = 0  # tracked blocks since the last periodic check

    # ---- signal processing ---------------------------------------------------

    def _stage2(self, y: np.ndarray, start: int, delta: float, rate: float) -> np.ndarray:
        """Mix y (stage-1 samples at in-block positions start..) by the NCO and decimate.

        NCO frequency delta + rate*t, t = time since the block start."""
        t = (start + np.arange(y.size, dtype=np.float64)) / self.fs1
        ph = self.phase0 + 2.0 * math.pi * (delta + 0.5 * rate * t) * t
        lo = np.exp(-1j * ph)
        z = (y * lo).reshape(-1, self.d2).mean(axis=1)
        # undo the stage-1 droop at the NCO frequency of each slow sample
        tc = (start + (np.arange(z.size) + 0.5) * self.d2 - 0.5) / self.fs1
        g = _boxcar_gain(delta + rate * tc, self.d1, self.fs_in) ** -CIC_ORDER
        return (z * g).astype(np.complex64)

    def _advance_phase(self, delta: float, rate: float) -> None:
        T = self.block1 / self.fs1
        cycles = math.fmod(delta * T + 0.5 * rate * T * T, 1.0)
        self.phase0 = (self.phase0 + 2.0 * math.pi * cycles) % (2.0 * math.pi)

    def _track(self, f_res: float) -> None:
        """Alpha-beta update from the mean residual of the block just processed."""
        T = self.block1 / self.fs1
        mid = self.delta + 0.5 * self.rate * T + TRACK_GAIN * f_res
        self.rate = min(MAX_RATE_HZ_S, max(-MAX_RATE_HZ_S, self.rate + TRACK_RATE_GAIN * f_res / T))
        self.delta = mid + 0.5 * self.rate * T  # NCO frequency at the next block start

    def _spectrum(self, buf: np.ndarray) -> np.ndarray:
        X = np.fft.fftshift(np.fft.fft(buf * self._acq_win, ACQ_NFFT))
        return X.real**2 + X.imag**2

    def _stronger_elsewhere(self, buf: np.ndarray, f_mid: float, half_width: float) -> bool:
        """Periodic check: is there a peak >= CHECK_STRONGER_DB above the tracked tone?

        Levels are compared after undoing the stage-1 droop: otherwise a tone tracked near the
        ±40 kHz edge (−7 dB) is dropped for a spur near 0 Hz only 3–4 dB stronger in RF."""
        P = self._spectrum(buf) * self._check_droop_inv
        near = np.abs(self._acq_freqs - f_mid) <= half_width
        p_tracked = float(P[near].max()) if near.any() else 0.0
        far = self._acq_idx[np.abs(self._acq_freqs[self._acq_idx] - f_mid) > half_width]
        if far.size == 0:
            return False
        p_far = float(P[far].max())
        return p_far > 0 and p_far >= 10 ** (CHECK_STRONGER_DB / 10) * p_tracked

    def _acquire(self, buf: np.ndarray) -> tuple[float, bool]:
        P = self._spectrum(buf)
        idx = self._acq_idx
        Pm = P[idx]
        i = int(np.argmax(Pm))
        k = int(idx[i])
        peak = float(P[k])
        f = float(self._acq_freqs[k])
        df = self.fs1 / ACQ_NFFT
        # parabolic interpolation only with both neighbours inside the search band, offset
        # bounded to half a bin (a peak on the band edge is a tone outside it: no extrapolation)
        if 0 < i < idx.size - 1 and P[k - 1] > 0 and P[k + 1] > 0 and peak > 0:
            a, b, c = math.log(P[k - 1]), math.log(peak), math.log(P[k + 1])
            den = a - 2.0 * b + c
            if den < 0:
                f += min(0.5, max(-0.5, 0.5 * (a - c) / den)) * df
        med = float(np.median(Pm))
        ok = peak > 0 and peak >= 10 ** (ACQ_MIN_PEAK_DB / 10) * med
        return f, ok

    def _block_stats(self, z: np.ndarray) -> tuple[float, float]:
        zd = z.astype(np.complex128)
        r = np.sum(zd[1:] * np.conj(zd[:-1]))
        f_res = math.atan2(r.imag, r.real) * self.fs_slow / (2.0 * math.pi)
        level = float(np.mean(np.abs(zd)))
        return f_res, level

    # ---- streaming -------------------------------------------------------------

    def feed(self, y: np.ndarray, z_out: np.ndarray, l_out: np.ndarray) -> None:
        """Consume stage-1 samples y (multiple of d2); fill z_out/l_out (len(y)//d2)."""
        i = 0
        o = 0
        n = y.size
        while i < n:
            take = min(n - i, self.block1 - self.pos)
            seg = y[i : i + take]
            ns = take // self.d2
            s0 = self.pos // self.d2
            if self.acquiring:
                self.acq_buf[self.pos : self.pos + take] = seg
                if self.has_delta:  # re-acquisition: keep the old estimate meanwhile
                    z_out[o : o + ns] = self._stage2(seg, self.pos, self.delta, self.rate)
                else:
                    z_out[o : o + ns] = 0
                l_out[o : o + ns] = False
            else:
                if self.check_count + 1 >= CHECK_EVERY_BLOCKS:  # keep the block for the check
                    self.acq_buf[self.pos : self.pos + take] = seg
                zs = self._stage2(seg, self.pos, self.delta, self.rate)
                self.blk_z[s0 : s0 + ns] = zs
                z_out[o : o + ns] = zs
                l_out[o : o + ns] = True
            self.pos += take
            i += take
            o += ns
            if self.pos == self.block1:
                self._end_block(z_out, l_out, o)
                self.pos = 0

    def _end_block(self, z_out: np.ndarray, l_out: np.ndarray, o_end: int) -> None:
        o_start = max(0, o_end - self.block_slow)
        first = self.block_slow - (o_end - o_start)  # in-block index of first sample of this call
        T = self.block1 / self.fs1
        delta_used, rate_used = self.delta, self.rate
        if self.acquiring:
            delta_new, peak_ok = self._acquire(self.acq_buf)
            # fresh acquisition: constant NCO over the acquisition block, drift rate unknown
            delta_used, rate_used = delta_new, 0.0
            self.delta, self.rate = delta_new, 0.0
            self.has_delta = True
            zs = self._stage2(self.acq_buf, 0, delta_used, rate_used)
            f_res, level = self._block_stats(zs)
            level_ok = (
                self.ref_level is None
                or level >= self.ref_level * 10 ** (-LOSS_LEVEL_DB / 20)
                or self.level_rejects + 1 >= MAX_LEVEL_REJECTS
            )
            accepted = peak_ok and level_ok and abs(f_res) <= LOSS_FRES_HZ
            if peak_ok and not level_ok:
                self.level_rejects += 1
            z_out[o_start:o_end] = zs[first:]
            if accepted:
                self.ref_level = level
                self.level_rejects = 0
                self.check_count = 0
                self.acquiring = False
                self.delta += TRACK_GAIN * f_res
                l_out[o_start:o_end] = True
            else:
                l_out[o_start:o_end] = False
        else:
            f_res, level = self._block_stats(self.blk_z)
            assert self.ref_level is not None
            lost = level < self.ref_level * 10 ** (-LOSS_LEVEL_DB / 20) or abs(f_res) > LOSS_FRES_HZ
            if not lost:
                self.check_count += 1
                if self.check_count >= CHECK_EVERY_BLOCKS:
                    self.check_count = 0
                    f_mid = delta_used + 0.5 * rate_used * T
                    half = CHECK_GUARD_HZ + 0.5 * abs(rate_used) * T
                    lost = self._stronger_elsewhere(self.acq_buf, f_mid, half)
            if lost:
                l_out[o_start:o_end] = False
                self.acquiring = True
                self.delta += self.rate * T  # keep the NCO continuous while re-acquiring
            else:
                self._track(f_res)
        self._advance_phase(delta_used, rate_used)


class Channelizer:
    def __init__(self, cfg: RadarConfig):
        fs = int(cfg.rx_sample_rate)
        if fs % cfg.stage1_rate or cfg.stage1_rate % cfg.slow_rate:
            raise ValueError("rx_sample_rate / stage1_rate / slow_rate doivent être des rapports entiers")
        self.cfg = cfg
        self.d1 = fs // cfg.stage1_rate
        self.d2 = cfg.stage1_rate // cfg.slow_rate
        self.unit = self.d1 * self.d2  # input samples per slow sample
        block_slow = max(2, round(0.1 * cfg.slow_rate))
        n = np.arange(self.unit, dtype=np.float64)
        rows = []
        for o in cfg.rx_offsets_hz:
            cycles = o * self.unit / fs
            if abs(cycles - round(cycles)) > 1e-6:
                raise ValueError(f"décalage {o:.1f} Hz : pas un nombre entier de périodes sur {self.unit} échantillons")
            rows.append(np.exp(-2j * math.pi * round(cycles) * n / self.unit))
        self._table = np.array(rows, dtype=np.complex64).reshape(len(rows), 1, self.unit)
        # CIC weights: d1-long boxcar convolved CIC_ORDER times, split over CIC_ORDER input blocks
        w = np.ones(1)
        for _ in range(CIC_ORDER):
            w = np.convolve(w, np.ones(self.d1))
        w = np.concatenate([w, np.zeros(CIC_ORDER * self.d1 - w.size)]) / float(self.d1) ** CIC_ORDER
        self._cic_w = np.ascontiguousarray(w.reshape(CIC_ORDER, self.d1).T).astype(np.complex64)  # (d1, order)
        self._cic_carry = np.zeros((len(rows), CIC_ORDER - 1, CIC_ORDER), dtype=np.complex64)
        # stage-1 output of a unit DC over one slow sample, per tone: (K, d2, order)
        self._dc_resp = np.stack(
            [(self._table[k, 0].reshape(self.d2, self.d1) @ self._cic_w) for k in range(len(rows))]
        )
        self._dc = 0j  # current DC estimate (input units)
        self._dc_n = 0  # slow samples seen, capped at DC_TAU_SLOW (running mean at start-up)
        self._trackers = [
            _ToneTracker(float(cfg.stage1_rate), float(cfg.slow_rate), self.d1, float(fs), self.d2, block_slow)
            for _ in cfg.rx_offsets_hz
        ]

    @property
    def n_tones(self) -> int:
        return len(self._trackers)

    def reset(self) -> None:
        for t in self._trackers:
            t.reset()
        self._cic_carry[:] = 0
        self._dc = 0j
        self._dc_n = 0

    def _dc_estimates(self, xb: np.ndarray) -> np.ndarray:
        """DC estimate for each slow sample (row of xb), updated with that row's mean."""
        means = xb.mean(axis=1, dtype=np.complex128)
        out = np.empty(means.size, dtype=np.complex128)
        dc, n = self._dc, self._dc_n
        a_min = 1.0 / DC_TAU_SLOW
        for i, m in enumerate(means.tolist()):
            n += 1
            dc += (m - dc) * max(a_min, 1.0 / n)
            out[i] = dc
        self._dc, self._dc_n = dc, min(n, DC_TAU_SLOW)
        return out

    def process(self, x: np.ndarray) -> ChannelizerOutput:
        x = np.asarray(x)
        if x.ndim != 1:
            raise ValueError("process() attend un tableau 1-D")
        if x.size % self.unit:
            raise ValueError(f"longueur {x.size} non multiple de {self.unit}")
        x = np.ascontiguousarray(x, dtype=np.complex64)
        K = self.n_tones
        n_slow = x.size // self.unit
        z = np.zeros((K, n_slow), dtype=np.complex64)
        locked = np.zeros((K, n_slow), dtype=bool)
        if x.size:
            xr = x.view(np.float32)
            clip = float(np.count_nonzero(np.abs(xr) >= CLIP_THRESHOLD)) / xr.size
            # stage 1: fixed mix + CIC decimation by d1, one tone at a time to bound memory
            xb = x.reshape(n_slow, self.unit)
            dc = self._dc_estimates(xb).astype(np.complex64)
            m = n_slow * self.d2
            for k, tr in enumerate(self._trackers):
                part = (xb * self._table[k]).reshape(m, self.d1) @ self._cic_w  # (m, order)
                # minus the stage-1 output of the DC estimate (linear, so done after the CIC sums)
                part = (part.reshape(n_slow, self.d2, CIC_ORDER) - dc[:, None, None] * self._dc_resp[k]).reshape(
                    m, CIC_ORDER
                )
                ext = np.concatenate([self._cic_carry[k], part])
                y = ext[0:m, 0].copy()
                for b in range(1, CIC_ORDER):
                    y += ext[b : b + m, b]
                self._cic_carry[k] = ext[m:]
                tr.feed(y, z[k], locked[k])
        else:
            clip = 0.0
        levels = []
        for k in range(K):
            m = float(np.mean(np.abs(z[k]))) if n_slow else 0.0
            levels.append(max(LEVEL_FLOOR_DBFS, 20.0 * math.log10(m)) if m > 0 else LEVEL_FLOOR_DBFS)
        offsets = tuple(float(t.delta) if t.has_delta else 0.0 for t in self._trackers)
        return ChannelizerOutput(z=z, locked=locked, level_dbfs=tuple(levels), freq_offset_hz=offsets, clip_fraction=clip)
