"""Fusion engine: passive (rsa) + radar -> one range track (SPEC §7.12, rules 1-11)."""

from __future__ import annotations

import math
import statistics
from collections import deque
from dataclasses import dataclass, field, fields, is_dataclass
from typing import Any, Literal, TypeGuard

from pf.config import band_key
from pf.contract import Msg, RadarMsg, RsaMsg
from pf.fusion.kalman import RangeKalman
from pf.fusion.p0 import P0Recalibrator
from pf.model import DEFAULT_MODELS, RANGE_MIN_M, LogDistanceModel

SOURCES = ("rsa", "radar")
RADAR_DEFAULT_SIGMA_M = 2.5  # SPEC §11.1: radar message without range_sigma_m
RADAR_CONFIRM_WINDOW_S = 1.0
REJECT_WINDOW_S = 3.0
# Passive range errors come from slow, correlated shadowing (minutes-scale in the field, tau ~3 s in the
# simulator), not independent noise: successive 1-s buckets are not independent measurements. The filter
# therefore sees each passive measurement with its sigma inflated by this factor (L11 tuning). Without it the
# track follows shadowing trends as if they were motion and the announced sigma is far too optimistic.
PASSIVE_SIGMA_INFLATION = 2.0
# Same reason for the P0 recalibrator: one update per 1-s bucket, successive buckets share the same shadowing,
# so each is worth less than an independent 3-dB sample. With P0Recalibrator's 3 dB default the offset sigma
# shrinks below its real error (the passive sigma then becomes overconfident after the radar leaves).
P0_SIGMA_MEAS_DB = 5.0
HEALTH_RATE_WINDOW_S = 5.0
SKEW_SAMPLES = 20
ETA_MAX_S = 999.0
# Doppler-blind constraint (F1): applied at most this often, so that its strength does not depend on the radar
# message rate (successive non-detections of a slow target are not independent velocity information).
BLIND_CONSTRAINT_PERIOD_S = 0.5
UNKNOWN_SRC = "unknown"


@dataclass(frozen=True, slots=True)
class FusionConfig:
    fresh_s: float = 2.0  # older messages no longer count for presence
    coast_s: float = 3.0  # no accepted update for that long: "coasting"
    drop_s: float = 8.0  # no accepted update for that long: track dropped
    passive_bucket_s: float = 1.0  # p_dbm averaging window before an update (correlated passive samples)
    radar_min_sigma_m: float = 1.0
    radar_v_sigma_mps: float = 0.5
    radar_confirm: int = 2  # radar detections within 1 s to count as presence
    gate: float = 4.0
    reinit_after: int = 5  # consecutive rejections (same source, within 3 s) -> re-initialise the track
    p0_max_radar_age_s: float = 1.0
    p0_max_radar_sigma_m: float = 5.0
    p0_min_range_m: float = 3.0
    approach_min_mps: float = 0.5
    sigma_a_mps2: float = 2.0
    radar_v_sign: float = 1.0  # -1 if the radar chain counts velocity the other way
    # F1 — Doppler-blind radar. A live radar that stops detecting a track well inside its coverage tells us the
    # target is slower than the radar's minimum speed (no Doppler line): |v| <= radar_min_speed_mps. This is a
    # constraint derived from the absence of detections, not a velocity read from the detected:false message.
    radar_max_range_m: float = 25.0  # coverage: the constraint needs range + 2 sigma below this; 0 disables F1
    radar_min_speed_mps: float = 2.0  # Doppler blind speed (v_min)
    radar_blind_after_s: float = 0.5  # no radar detection for that long (radar still sending) -> constraint
    radar_lock_max_age_s: float = 10.0  # ...only if the radar locked this track (accepted update) that recently


@dataclass(frozen=True, slots=True)
class SourceHealth:
    age_s: float | None
    rate_hz: float
    clock_skew_s: float | None
    errors: int


@dataclass(frozen=True, slots=True)
class FusionState:
    t: float
    status: Literal["no_drone", "tracking", "coasting"]
    detected: bool
    verdict: Literal["none", "passive", "radar_only", "confirmed"]
    sources: tuple[str, ...]  # fresh sources that see the target: subset of ("rsa", "radar")
    range_m: float | None
    range_sigma_m: float | None
    v_radial_mps: float | None
    v_sigma_mps: float | None
    approaching: bool | None  # None when the velocity is not significant
    eta_s: float | None
    f_center_hz: float | None
    bw_hz: float | None
    p_dbm: float | None
    passive_range_m: float | None  # passive-only range, recalibrated model (display)
    passive_range_sigma_m: float | None
    radar_range_m: float | None  # last fresh radar measurement
    radar_range_sigma_m: float | None
    p0_offset_db: float | None
    p0_offset_sigma_db: float | None
    p0_updates: int
    health: dict[str, SourceHealth]  # keys "rsa", "radar" (+ "unknown" once an unattributed error occurred)


@dataclass(slots=True)
class _Bucket:
    """Passive samples of one band accumulated over passive_bucket_s."""

    band: str | None
    t_start: float
    p_dbm: list[float] = field(default_factory=list)
    ranges: list[tuple[float, float | None]] = field(default_factory=list)  # (range_m, sigma_m) if no p_dbm
    times: list[float] = field(default_factory=list)  # filtering time of every sample above

    @property
    def t_mid(self) -> float:
        """Mean time of the samples: when the bucket's average actually describes the target."""
        return sum(self.times) / len(self.times) if self.times else self.t_start


@dataclass(slots=True)
class _SourceLog:
    arrivals: deque[float] = field(default_factory=deque)
    skews: deque[float] = field(default_factory=lambda: deque(maxlen=SKEW_SAMPLES))
    last_arrival: float | None = None
    errors: int = 0


def _finite(x: float | None) -> TypeGuard[float]:
    return x is not None and math.isfinite(x)


class FusionEngine:
    def __init__(
        self, cfg: FusionConfig = FusionConfig(), models: dict[str, LogDistanceModel] | None = None
    ) -> None:
        self.cfg = cfg
        self._models: dict[str, LogDistanceModel] = dict(DEFAULT_MODELS)
        if models:
            self._models.update(models)
        self._recal: dict[str, P0Recalibrator] = {}
        self._logs: dict[str, _SourceLog] = {s: _SourceLog() for s in SOURCES}
        self._unknown_errors = 0
        self._clear_presence()
        self._clear_track()

    # ------------------------------------------------------------------ state containers
    def _clear_presence(self) -> None:
        self._last_rsa: tuple[float, RsaMsg] | None = None  # (t, msg) of the last rsa message
        self._rsa_seen_until = -math.inf
        self._radar_det_times: deque[float] = deque()
        self._radar_seen_until = -math.inf
        self._last_radar_range: tuple[float, float, float] | None = None  # (t, range, sigma)
        self._band: str | None = None  # band of the last detected rsa message
        self._last_radar_det_t = -math.inf  # last radar detected:true message (confirmed or not)

    def _clear_track(self) -> None:
        self._kf: RangeKalman | None = None
        self._last_accept_t = -math.inf  # last accepted range update (any source)
        self._last_radar_accept_t = -math.inf  # last accepted radar range update
        self._seen_until = -math.inf  # latest time at which some source was seeing the target
        self._rejects: dict[str, deque[float]] = {s: deque() for s in SOURCES}
        self._bucket: _Bucket | None = None
        self._last_passive: tuple[str | None, float, float | None, float | None] | None = None
        self._blind = False  # Doppler-blind constraint active since the last confirmed radar detection
        self._last_blind_t = -math.inf  # last application of the constraint
        self._blind_v0 = 0.0  # |v| of the track when the episode started (undone on release)
        self._blind_spent_t = -math.inf  # radar lock whose blind episode was released: no new one until a newer lock

    # ------------------------------------------------------------------ public API
    def reset(self) -> None:
        """Drop the track and pending passive samples. Learned P0 offsets and health are kept."""
        self._clear_track()

    def set_models(self, models: dict[str, LogDistanceModel]) -> None:
        """Hot reload of the calibration. A band whose model changes restarts its P0 recalibrator."""
        for band, model in models.items():
            if self._models.get(band) != model:
                self._recal.pop(band, None)
            self._models[band] = model

    def on_error(self, src: str | None) -> None:
        if src in self._logs:
            self._logs[src].errors += 1
        else:
            self._unknown_errors += 1

    def on_message(self, msg: Msg, t: float) -> None:
        """Process one decoded message; t is the filtering time (arrival time by default)."""
        t = float(t)
        src = msg.src
        log = self._logs[src]
        log.arrivals.append(t)
        while log.arrivals and log.arrivals[0] <= t - HEALTH_RATE_WINDOW_S:
            log.arrivals.popleft()
        log.last_arrival = t if log.last_arrival is None else max(log.last_arrival, t)
        if _finite(msg.t):
            log.skews.append(msg.t - t)

        if self._kf is not None and self._track_dropped(t):
            self._clear_track()
        self._maybe_flush(t)

        if isinstance(msg, RsaMsg):
            self._on_rsa(msg, t)
        else:
            self._on_radar(msg, t)

    def state(self, t: float) -> FusionState:
        """Pure read: everything is predicted at t, nothing is modified."""
        t = float(t)
        cfg = self.cfg
        rsa_sees = self._rsa_sees(t)
        radar_sees = self._radar_sees(t)
        sources = tuple(s for s, ok in (("rsa", rsa_sees), ("radar", radar_sees)) if ok)
        detected = bool(sources)
        if rsa_sees and radar_sees:
            verdict = "confirmed"
        elif rsa_sees:
            verdict = "passive"
        elif radar_sees:
            verdict = "radar_only"
        else:
            verdict = "none"

        band = self._band
        corrected = self._corrected(band) if band is not None else None

        status: Literal["no_drone", "tracking", "coasting"] = "no_drone"
        range_m = range_sigma_m = v = v_sigma = eta = None
        approaching: bool | None = None
        kf = self._kf
        if kf is not None and not self._track_dropped(t, detected):
            status = "coasting" if t - self._last_accept_t >= cfg.coast_s else "tracking"
            range_m, v, range_sigma_m, v_sigma = kf.peek(t)
            if t - self._last_radar_accept_t >= cfg.coast_s and corrected is not None:  # rule 9
                passive_sigma = range_m * math.log(10.0) / (10.0 * corrected.n) * corrected.sigma_db
                range_sigma_m = max(range_sigma_m, 0.5 * passive_sigma)
            if abs(v) > 2.0 * v_sigma:  # rule 10
                if v < -cfg.approach_min_mps:
                    approaching = True
                elif v > cfg.approach_min_mps:
                    approaching = False
            if approaching:
                eta = min(range_m / -v, ETA_MAX_S)

        f_center = bw = p = None
        passive_r = passive_s = None
        if rsa_sees and self._last_rsa is not None:
            last = self._last_rsa[1]
            f_center, bw, p = last.f_center_hz, last.bw_hz, last.p_dbm
            passive = self._current_passive()
            if passive is not None:
                passive_r, passive_s = self._passive_range(*passive)

        radar_r = radar_s = None
        if self._last_radar_range is not None and t - self._last_radar_range[0] < cfg.fresh_s:
            _, radar_r, radar_s = self._last_radar_range

        recal = self._recal.get(band) if band is not None else None
        return FusionState(
            t=t,
            status=status,
            detected=detected,
            verdict=verdict,
            sources=sources,
            range_m=range_m,
            range_sigma_m=range_sigma_m,
            v_radial_mps=v,
            v_sigma_mps=v_sigma,
            approaching=approaching,
            eta_s=eta,
            f_center_hz=f_center,
            bw_hz=bw,
            p_dbm=p,
            passive_range_m=passive_r,
            passive_range_sigma_m=passive_s,
            radar_range_m=radar_r,
            radar_range_sigma_m=radar_s,
            p0_offset_db=None if band is None else (recal.offset_db if recal else 0.0),
            p0_offset_sigma_db=None if band is None else (recal.sigma_db if recal else self._model(band).sigma_db),
            p0_updates=recal.n_updates if recal else 0,
            health=self._health(t),
        )

    # ------------------------------------------------------------------ presence (rule 1)
    def _rsa_sees(self, t: float) -> bool:
        if self._last_rsa is None:
            return False
        t_msg, msg = self._last_rsa
        return msg.detected and t - t_msg < self.cfg.fresh_s

    def _radar_sees(self, t: float) -> bool:
        n = sum(1 for td in self._radar_det_times if t - RADAR_CONFIRM_WINDOW_S < td <= t)
        return n >= self.cfg.radar_confirm

    def _detected(self, t: float) -> bool:
        return self._rsa_sees(t) or self._radar_sees(t)

    # ------------------------------------------------------------------ track life (rule 8)
    def _track_dropped(self, t: float, detected: bool | None = None) -> bool:
        if t - self._last_accept_t >= self.cfg.drop_s:
            return True
        if detected is None:
            detected = self._detected(t)
        seen_until = max(self._seen_until, self._rsa_seen_until, self._radar_seen_until)
        return not detected and t - seen_until >= self.cfg.coast_s

    def _mark_seen(self, until: float) -> None:
        self._seen_until = max(self._seen_until, until)

    # ------------------------------------------------------------------ models
    def _model(self, band: str) -> LogDistanceModel:
        return self._models.get(band) or DEFAULT_MODELS[band]

    def _recalibrator(self, band: str) -> P0Recalibrator:
        if band not in self._recal:
            self._recal[band] = P0Recalibrator(self._model(band).sigma_db, sigma_meas_db=P0_SIGMA_MEAS_DB)
        return self._recal[band]

    def _corrected(self, band: str) -> LogDistanceModel:
        model = self._model(band)
        recal = self._recal.get(band)
        return recal.corrected(model) if recal else P0Recalibrator(model.sigma_db).corrected(model)

    # ------------------------------------------------------------------ rsa (rules 4, 5)
    def _on_rsa(self, msg: RsaMsg, t: float) -> None:
        self._last_rsa = (t, msg)
        if not msg.detected:  # rule 3: presence and health only, no measurement
            self._rsa_seen_until = min(self._rsa_seen_until, t)
            return
        self._rsa_seen_until = t + self.cfg.fresh_s
        self._mark_seen(t)
        f_hz, p_dbm, r_m = msg.f_center_hz, msg.p_dbm, msg.range_m
        band = band_key(f_hz) if _finite(f_hz) else self._band
        if band is not None:
            self._band = band
        use_p = _finite(p_dbm) and band is not None
        use_r = not use_p and _finite(r_m) and r_m > 0.0
        if not (use_p or use_r):
            return
        if self._bucket is not None and self._bucket.band != band:
            self._flush(t)
        if self._bucket is None:
            self._bucket = _Bucket(band=band, t_start=t)
        if use_p and p_dbm is not None:
            self._bucket.p_dbm.append(p_dbm)
        elif r_m is not None:
            self._bucket.ranges.append((r_m, msg.range_sigma_m))
        self._bucket.times.append(t)

    def _maybe_flush(self, t: float) -> None:
        b = self._bucket
        if b is not None and t - b.t_start >= self.cfg.passive_bucket_s - 1e-9:
            self._flush(t)

    def _bucket_measure(self, b: _Bucket) -> tuple[str | None, float, float | None, float | None] | None:
        """(band, p_mean_dbm or nan, range_m, sigma_m) summarising a bucket, None if empty."""
        if b.p_dbm:
            return b.band, sum(b.p_dbm) / len(b.p_dbm), None, None
        if b.ranges:
            r = math.exp(sum(math.log(r) for r, _ in b.ranges) / len(b.ranges))
            sigmas = [s for _, s in b.ranges if s is not None and math.isfinite(s) and s > 0.0]
            return b.band, math.nan, r, (sum(sigmas) / len(sigmas) if sigmas else None)
        return None

    def _current_passive(self) -> tuple[str | None, float, float | None, float | None] | None:
        if self._bucket is not None:
            m = self._bucket_measure(self._bucket)
            if m is not None:
                return m
        return self._last_passive

    def _passive_range(
        self, band: str | None, p_mean: float, r: float | None, sigma: float | None
    ) -> tuple[float, float] | tuple[None, None]:
        """Passive range and sigma with the recalibrated band model (rule 4)."""
        if band is not None and math.isfinite(p_mean):
            corrected = self._corrected(band)
            return corrected.range_from_power(p_mean)
        if r is None:
            return None, None
        if sigma is None:
            if band is not None:
                c = self._corrected(band)
                sigma = r * math.log(10.0) / (10.0 * c.n) * c.sigma_db
            else:
                sigma = r * math.log(10.0) / 20.0 * 6.5
        return r, sigma

    def _flush(self, t: float) -> None:
        b = self._bucket
        self._bucket = None
        if b is None:
            return
        meas = self._bucket_measure(b)
        if meas is None:
            return
        t_end = b.t_start + self.cfg.passive_bucket_s
        if t - t_end >= self.cfg.fresh_s:  # stale samples after a long gap: discard
            return
        self._last_passive = meas
        t_meas = min(t, t_end)
        band, p_mean, _, _ = meas
        cfg = self.cfg
        kf = self._kf
        if kf is not None:
            kf.predict(t_meas)
            # The bucket mean describes the target at the mean time of its samples, not at the bucket end, and
            # the track may already be later than that (radar updates inside the bucket): compare the power with
            # the track range carried back to that time (review #10; ~-0.7 dB of P0 bias on a 2.4 m/s approach).
            r_ref = max(kf.r_m + kf.v_mps * (b.t_mid - kf.t), 0.0)
            if (
                band is not None
                and math.isfinite(p_mean)
                and 0.0 <= t_meas - self._last_radar_accept_t < cfg.p0_max_radar_age_s  # never a future reference
                and kf.sigma_r_m <= cfg.p0_max_radar_sigma_m
                and r_ref >= cfg.p0_min_range_m
            ):  # rule 5: recalibrate first...
                self._recalibrator(band).update(b.t_mid, p_mean, self._model(band), r_ref, kf.sigma_r_m)
            if self._blind and self._passive_contradicts_blind(band, p_mean, r_ref, kf.sigma_r_m):
                self._release_blind(t_meas)  # before the update, so that it can pull the track (final review #1)
        r, sigma = self._passive_range(*meas)  # ...then the range from the recalibrated model
        if r is not None and sigma is not None:
            sigma *= PASSIVE_SIGMA_INFLATION
            if kf is not None:
                # Same dating: the bucket range is the target's at t_mid; carry it to the track time with the track
                # velocity, its uncertainty added to the measurement's (first-order H = [1, -dt]).
                dt = max(kf.t - b.t_mid, 0.0)
                r = max(r + kf.v_mps * dt, RANGE_MIN_M)
                sigma = math.hypot(sigma, dt * kf.sigma_v_mps)
            self._range_measurement("rsa", r, sigma, t_meas)

    # ------------------------------------------------------------------ radar (rule 3)
    def _on_radar(self, msg: RadarMsg, t: float) -> None:
        if not msg.detected:  # rule 3: a non-detection carries no measurement (v = 0.0 is not a velocity)
            self._doppler_blind(t)  # ...but a live radar that sees nothing in its coverage bounds |v| (F1)
            return
        cfg = self.cfg
        self._last_radar_det_t = max(self._last_radar_det_t, t)
        dets = self._radar_det_times
        dets.append(t)
        while dets and dets[0] <= t - RADAR_CONFIRM_WINDOW_S:
            dets.popleft()
        # An unconfirmed (isolated) detection is only a pending presence (it may be confirmed by the next one): it
        # neither keeps the target "seen", nor gives birth to a track, nor updates an existing one (range, velocity,
        # displayed radar range, P0 reference). A single false alarm must not pull a passive track (final review #3).
        if len(dets) < cfg.radar_confirm:
            return
        self._mark_seen(t)
        recent = sorted(dets)
        self._radar_seen_until = max(self._radar_seen_until, recent[-cfg.radar_confirm] + 1.0)

        r_m, s_m, v_mps = msg.range_m, msg.range_sigma_m, msg.v_radial_mps
        if _finite(r_m) and r_m > 0.0:
            s = s_m if _finite(s_m) and s_m > 0.0 else RADAR_DEFAULT_SIGMA_M
            sigma = max(s, cfg.radar_min_sigma_m)
            self._last_radar_range = (t, r_m, sigma)
            self._range_measurement("radar", r_m, sigma, t)
        if _finite(v_mps) and self._kf is not None:  # Doppler-only: velocity of an existing track
            self._kf.predict(t)
            v = cfg.radar_v_sign * v_mps
            if self._blind:
                # End of a Doppler-blind episode: the target has just accelerated out of |v| <= v_min, a maneuver the
                # constant-velocity model cannot foresee (its velocity would otherwise be gated out for a while).
                self._kf.add_velocity_change(abs(v))
            self._kf.update_velocity(v, cfg.radar_v_sigma_mps, cfg.gate)
        self._blind = False

    def _doppler_blind(self, t: float) -> None:
        """Negative information (F1): no radar detection for radar_blind_after_s while the radar keeps sending and the
        track is well inside its coverage -> the target is slower than radar_min_speed_mps. Nothing is read from the
        detected:false message itself (rule 3): only the fact that the radar, alive, sees no Doppler line.
        """
        cfg, kf = self.cfg, self._kf
        if not cfg.radar_max_range_m > 0.0:  # 0 (or NaN): F1 disabled (pf-fusion --radar-max-range 0)
            return
        if kf is None or t - self._last_blind_t < BLIND_CONSTRAINT_PERIOD_S:
            return
        blind_s = t - self._last_radar_det_t
        if blind_s < cfg.radar_blind_after_s:
            return
        # Only a track the radar has locked recently (final review #1): a radar that never saw it (mute, shorter real
        # coverage) says nothing about its speed. One episode per radar lock: once released, wait for a new lock.
        if not self._last_radar_accept_t > self._blind_spent_t:
            return
        r, _, sigma_r, _ = kf.peek(t)
        if t - self._last_radar_accept_t > cfg.radar_lock_max_age_s or r + 2.0 * sigma_r > cfg.radar_max_range_m:
            self._release_blind(t)
            return
        kf.predict(t)
        if not self._blind:
            # Onset: if the track believed |v| > v_min, the target braked, most likely right after the last detection.
            # Model that maneuver (std = current speed) so the constraint also takes back the range extrapolated since.
            # When the radar has been silent for long (track entering coverage), the timing is unknown: velocity only.
            recent = blind_s <= cfg.radar_blind_after_s + BLIND_CONSTRAINT_PERIOD_S
            self._blind_v0 = abs(kf.v_mps)
            kf.add_velocity_change(self._blind_v0, blind_s if recent else 0.0)
            self._blind = True
        kf.constrain_velocity(cfg.radar_min_speed_mps)
        self._last_blind_t = t

    def _release_blind(self, t: float) -> None:
        """End a Doppler-blind episode whose premise failed (track leaving coverage, lock too old, passive power saying
        the target is well beyond): the target may as well have kept its speed since the last detection, so give the
        track back that uncertainty (the constraint had shrunk it), and allow no new episode before a new radar lock.
        """
        kf = self._kf
        if not self._blind or kf is None:
            return
        kf.predict(t)
        elapsed = max(t - self._last_radar_det_t, 0.0) if math.isfinite(self._last_radar_det_t) else 0.0
        kf.add_velocity_change(max(self._blind_v0, self.cfg.radar_min_speed_mps), elapsed)
        self._blind = False
        self._blind_spent_t = self._last_radar_accept_t

    def _passive_contradicts_blind(self, band: str | None, p_mean: float, r_track: float, sigma_r: float) -> bool:
        """The bucket power puts the target clearly beyond the constrained track: even 2 sigma (power) closer than
        the passive range, it is still farther than the track's r + 2 sigma_r."""
        if band is None or not math.isfinite(p_mean):
            return False
        c = self._corrected(band)
        return p_mean < c.power_at(r_track + 2.0 * sigma_r) - 2.0 * c.sigma_db

    # ------------------------------------------------------------------ range updates (rules 6, 7)
    def _range_measurement(self, src: str, z_m: float, sigma_m: float, t: float) -> None:
        cfg = self.cfg
        if self._kf is None:  # rule 6: birth
            self._new_track(src, z_m, sigma_m, t)
            return
        self._kf.predict(t)
        if self._kf.update_range(z_m, sigma_m, cfg.gate):
            self._accepted(src, t)
            return
        rejects = self._rejects[src]  # rule 7
        rejects.append(t)
        window = self._reject_window_s(src)
        while rejects and rejects[0] < t - window:
            rejects.popleft()
        if len(rejects) >= cfg.reinit_after:
            self._new_track(src, z_m, sigma_m, t)

    def _reject_window_s(self, src: str) -> float:
        """Rule 7 window: 3 s, but long enough for reinit_after passive buckets (one update per bucket)."""
        if src == "rsa":
            return max(REJECT_WINDOW_S, (self.cfg.reinit_after + 1) * self.cfg.passive_bucket_s)
        return REJECT_WINDOW_S

    def _new_track(self, src: str, z_m: float, sigma_m: float, t: float) -> None:
        self._kf = RangeKalman(z_m, sigma_m, t, sigma_a_mps2=self.cfg.sigma_a_mps2)
        self._blind = False  # a new track starts outside any Doppler-blind episode (final review #1)
        self._last_blind_t = -math.inf
        for d in self._rejects.values():
            d.clear()
        self._accepted(src, t)

    def _accepted(self, src: str, t: float) -> None:
        self._last_accept_t = max(self._last_accept_t, t)
        self._rejects[src].clear()
        if src == "radar":
            self._last_radar_accept_t = max(self._last_radar_accept_t, t)

    # ------------------------------------------------------------------ health (rule 11)
    def _health(self, t: float) -> dict[str, SourceHealth]:
        out: dict[str, SourceHealth] = {}
        for src, log in self._logs.items():
            n = sum(1 for ta in log.arrivals if t - HEALTH_RATE_WINDOW_S < ta <= t)
            out[src] = SourceHealth(
                age_s=None if log.last_arrival is None else max(t - log.last_arrival, 0.0),
                rate_hz=n / HEALTH_RATE_WINDOW_S,
                clock_skew_s=statistics.median(log.skews) if log.skews else None,
                errors=log.errors,
            )
        if self._unknown_errors:
            out[UNKNOWN_SRC] = SourceHealth(age_s=None, rate_hz=0.0, clock_skew_s=None, errors=self._unknown_errors)
        return out


def _to_jsonable(obj: Any) -> Any:
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: _to_jsonable(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, dict):
        return {str(k): _to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_jsonable(v) for v in obj]
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    return obj


def state_to_dict(state: FusionState) -> dict:
    """JSON-serialisable dict (nested dataclasses -> dicts, tuples -> lists, None/NaN -> null)."""
    return _to_jsonable(state)
