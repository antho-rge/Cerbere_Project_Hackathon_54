"""Detection, Doppler, range and sign estimation on slow-time frames (SPEC §5.5, §5.6).

All detection work is done on the envelope |z_k| of each tone: it is immune to the
common phase noise of the two independent oscillators (SPEC §5.3).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from .config import NOTCH_HALF_WIDTH_HZ, C, RadarConfig
from .types import Detection

_EPS = 1e-30
_DB_FLOOR = -200.0
_CLIP_LIMIT = 0.01
_IQ_ASYM_DB = 6.0
_PREV_MAX_AGE_S = 1.0
_MIN_RANGE_SIGMA_M = 0.5


def _db(x: float) -> float:
    """10*log10(x), floored so the result is always finite."""
    if not math.isfinite(x) or x <= 0.0:
        return _DB_FLOOR
    return max(_DB_FLOOR, 10.0 * math.log10(x))


def _finite(x: float, default: float = 0.0) -> float:
    return float(x) if math.isfinite(x) else default


class DopplerProcessor:
    """Turns one (K, frame_len) slow-time frame into a Detection."""

    def __init__(self, cfg: RadarConfig):
        self.cfg = cfg
        self.n_tones = cfg.n_tones
        self.frame_len = cfg.frame_len
        self.nfft = cfg.nfft
        n = self.frame_len

        # window and centred time axis for linear detrending / phase fit
        self.window = np.hanning(n)
        self.tc = np.arange(n, dtype=float) - (n - 1) / 2.0
        self.tc_norm = float(self.tc @ self.tc)

        # frequency grid and search bands
        self.freqs = np.arange(self.nfft // 2 + 1) * (cfg.slow_rate / self.nfft)
        self.f_min, self.f_max = cfg.doppler_band_hz
        band = np.nonzero((self.freqs >= self.f_min) & (self.freqs <= self.f_max))[0]
        if band.size == 0:
            raise ValueError("bande Doppler vide : vérifier v_min, v_max, slow_rate et nfft")
        self.band_lo, self.band_hi = int(band[0]), int(band[-1]) + 1  # slice [lo, hi)
        # Widened band [max(f_min/2, 4 Hz), f_max] of the slow-clutter rule (§5.5.4). When
        # f_min <= 4 Hz nothing of it lies below f_min: the rule is then inactive (and if
        # f_max < 4 Hz the band is empty: fall back on the search band, rule inactive too).
        wide_min = max(self.f_min / 2.0, 4.0)
        wide = np.nonzero((self.freqs >= wide_min) & (self.freqs <= self.f_max))[0]
        if wide.size == 0:
            wide = band
        self.wide_lo, self.wide_hi = int(wide[0]), int(wide[-1]) + 1
        self.slow_clutter_active = bool(self.freqs[self.wide_lo] < self.f_min)

        # Bonus B3: bins near a notch frequency (mains 50/100 Hz lines on the envelope) are
        # excluded from the peak search, the slow-clutter rule and the median noise floor (a
        # strong line would otherwise bias the floor up). Half-width: ±3 Hz (SPEC §8), widened
        # to the Hann main lobe 2*slow_rate/frame_len (3.9 Hz by default) so that the line's
        # own main lobe never leaks into the search (at ±3 Hz it is only ~17 dB down).
        self.notch_half_width_hz = max(NOTCH_HALF_WIDTH_HZ, 2.0 * cfg.slow_rate / self.frame_len)
        notch = np.zeros(self.freqs.size, dtype=bool)
        for f0 in getattr(cfg, "notch_hz", ()):
            notch |= np.abs(self.freqs - float(f0)) <= self.notch_half_width_hz + 1e-9
        self.notch_mask = notch if notch.any() else None
        keep = ~notch[self.band_lo:self.band_hi]
        if not keep.any():
            raise ValueError("bande Doppler entièrement couverte par --notch")
        self.noise_bins = self.band_lo + np.nonzero(keep)[0] if self.notch_mask is not None else None

        self.wavelength = cfg.wavelength_m

        # range: extreme tones
        tones = np.asarray(cfg.tones_hz, dtype=float)
        self.i_lo = int(np.argmin(tones))
        self.i_hi = int(np.argmax(tones))
        self.delta_f = float(tones[self.i_hi] - tones[self.i_lo])
        self.has_range = self.n_tones >= 2 and self.delta_f > 0.0
        if self.has_range:
            self.r_u = C / (2.0 * self.delta_f)
            self.range_scale = C / (4.0 * math.pi * self.delta_f)  # metres per radian
            max_r = getattr(cfg, "effective_max_range_m", None)
            if max_r is None:
                max_r = cfg.max_range_m if cfg.max_range_m is not None else cfg.unambiguous_range_m / 2.0
            self.max_range = float(max_r)
        else:
            self.r_u = float("inf")
            self.range_scale = 0.0
            self.max_range = 0.0

        self.reset()

    def reset(self) -> None:
        self._prev_sign: int | None = None
        self._prev_t: float = 0.0

    # ------------------------------------------------------------------

    def _detrend(self, a: np.ndarray) -> np.ndarray:
        """Remove a degree-1 fit along the last axis."""
        a = a - a.mean(axis=-1, keepdims=True)
        slope = (a @ self.tc) / self.tc_norm
        return a - slope[..., None] * self.tc

    def _iq_sign(self, z: np.ndarray, b: int) -> int:
        """Sign from the asymmetry of the complex spectrum (0 if undecided)."""
        num = 0.0
        den = 0.0
        for zk in z:
            mag = float(np.mean(np.abs(zk)))
            if mag <= _EPS:
                continue
            ph = np.unwrap(np.angle(zk))
            ph_mean = float(ph.mean())
            ph_fit = ph_mean + (float(ph @ self.tc) / self.tc_norm) * self.tc
            d = mag * np.exp(1j * ph_fit)
            ck = zk / d - 1.0
            ck = ck - ck.mean()
            xc = np.fft.fft(ck * self.window, self.nfft)
            num += float(np.abs(xc[b]) ** 2)
            den += float(np.abs(xc[self.nfft - b]) ** 2)
        if num <= _EPS and den <= _EPS:
            return 0
        asym_db = 10.0 * math.log10(max(num, _EPS) / max(den, _EPS))
        if asym_db >= _IQ_ASYM_DB:
            return 1
        if asym_db <= -_IQ_ASYM_DB:
            return -1
        return 0

    def process_frame(
        self,
        z: np.ndarray,
        t: float,
        *,
        locked: bool = True,
        clip_fraction: float = 0.0,
        direct_dbfs: tuple[float, ...] = (),
        freq_offset_hz: tuple[float, ...] = (),
    ) -> Detection:
        cfg = self.cfg
        z = np.asarray(z)
        if z.ndim == 1 and self.n_tones == 1:
            z = z[None, :]
        if z.shape != (self.n_tones, self.frame_len):
            raise ValueError(f"trame de forme {z.shape}, attendu {(self.n_tones, self.frame_len)}")
        if not np.all(np.isfinite(z)):
            z = np.nan_to_num(z, nan=0.0, posinf=0.0, neginf=0.0)

        # 1. normalised, detrended, windowed envelope spectra
        env = np.abs(z).astype(float)
        mean_env = env.mean(axis=1, keepdims=True)
        a = np.where(mean_env > _EPS, env / np.maximum(mean_env, _EPS) - 1.0, 0.0)
        a = self._detrend(a)
        X = np.fft.rfft(a * self.window, self.nfft, axis=1)
        P = X.real**2 + X.imag**2

        # 3. per-tone noise floor and combined spectrum
        if self.noise_bins is None:
            noise = np.median(P[:, self.band_lo:self.band_hi], axis=1) / math.log(2.0)
        else:
            noise = np.median(P[:, self.noise_bins], axis=1) / math.log(2.0)
        noise = np.maximum(noise, _EPS)
        S = (P / noise[:, None]).mean(axis=0)
        # notched bins never win a peak search
        S_search = S if self.notch_mask is None else np.where(self.notch_mask, 0.0, S)

        # 4. slow-clutter rule on the widened band
        i_wide = self.wide_lo + int(np.argmax(S_search[self.wide_lo:self.wide_hi]))
        slow_clutter = self.freqs[i_wide] < self.f_min

        # 5. peak in the search band, parabolic refinement on log S
        b = self.band_lo + int(np.argmax(S_search[self.band_lo:self.band_hi]))
        s_peak = float(S[b])
        snr_db = _db(s_peak)
        delta = 0.0
        # skip the refinement next to a notch: the line's leakage would bias it
        near_notch = self.notch_mask is not None and bool(self.notch_mask[max(b - 1, 0):b + 2].any())
        if 0 < b < len(S) - 1 and not near_notch:
            l, c, r = (math.log(max(float(S[i]), _EPS)) for i in (b - 1, b, b + 1))
            den = l - 2.0 * c + r
            if den < 0.0:
                delta = min(0.5, max(-0.5, 0.5 * (l - r) / den))
        f_hat = (b + delta) * cfg.slow_rate / self.nfft

        snr_k = P[:, b] / noise
        tone_snr_db = tuple(_db(float(v)) for v in snr_k)

        # 6. gating
        if not locked:
            reason = "unlocked"
        elif clip_fraction > _CLIP_LIMIT:
            reason = "clipping"
        elif slow_clutter:
            reason = "slow_clutter"
        elif snr_db < cfg.detect_snr_db:
            reason = "below_threshold"
        else:
            reason = ""
        detected = reason == ""

        common: dict[str, Any] = dict(
            t=float(t),
            snr_db=snr_db,
            tone_snr_db=tone_snr_db,
            direct_dbfs=tuple(float(v) for v in direct_dbfs),
            freq_offset_hz=tuple(float(v) for v in freq_offset_hz),
        )
        if not detected:
            return Detection(
                detected=False, doppler_hz=0.0, v_radial_mps=0.0, range_m=None,
                range_sigma_m=None, sign_source="none", reason=reason, **common,
            )

        # §5.6 range and multi-tone sign
        range_m: float | None = None
        range_sigma_m: float | None = None
        sign = 0
        sign_source = ""
        if self.has_range:
            s_lo = float(snr_k[self.i_lo])
            s_hi = float(snr_k[self.i_hi])
            d_theta = float(np.angle(X[self.i_hi, b] * np.conj(X[self.i_lo, b])))
            rho = ((-d_theta) % (2.0 * math.pi)) * self.range_scale
            if rho < self.r_u / 2.0:
                s_mt, r_est = 1, rho
            else:
                s_mt, r_est = -1, self.r_u - rho
            sigma = self.range_scale * math.sqrt(0.5 / max(s_lo, _EPS) + 0.5 / max(s_hi, _EPS))
            sigma = max(_MIN_RANGE_SIGMA_M, _finite(sigma, float("inf")))
            min_snr = 10.0 ** (cfg.range_min_snr_db / 10.0)
            # gate on the published range (after baseline/2 + calibration offset): never < 0
            r_pub = r_est + cfg.baseline_m / 2.0 + cfg.range_offset_m
            if s_lo >= min_snr and s_hi >= min_snr and 0.0 < r_pub <= self.max_range and math.isfinite(sigma):
                range_m = r_pub
                range_sigma_m = sigma
                if 2.0 * sigma < rho < self.r_u - 2.0 * sigma:
                    sign, sign_source = s_mt, "mt"

        if not sign:
            s_iq = self._iq_sign(z, b)
            if s_iq:
                sign, sign_source = s_iq, "iq"
        if sign:
            self._prev_sign, self._prev_t = sign, float(t)
        elif self._prev_sign is not None and 0.0 <= float(t) - self._prev_t < _PREV_MAX_AGE_S:
            sign, sign_source = self._prev_sign, "prev"
        else:
            sign, sign_source = 1, "default"

        doppler_hz = _finite(sign * f_hat)
        return Detection(
            detected=True,
            doppler_hz=doppler_hz,
            v_radial_mps=_finite(-doppler_hz * self.wavelength / 2.0),
            range_m=range_m,
            range_sigma_m=range_sigma_m,
            sign_source=sign_source,
            reason="",
            **common,
        )
