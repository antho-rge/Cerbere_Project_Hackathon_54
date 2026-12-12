"""Constant-velocity Kalman filter on (slant range, radial velocity) (SPEC §7.12)."""

from __future__ import annotations

import math

RANGE_FLOOR_M = 0.5
MAX_DT_S = 10.0
_TRUNC_MIN_MASS = 1e-12  # below, the Gaussian tail inside the interval is meaningless: fall back to a uniform


def _phi(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def _cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


class RangeKalman:
    """State x = [range_m, v_radial_mps] with v = dR/dt (negative when approaching).

    Covariance is stored as three floats (p_rr, p_rv, p_vv): the matrix is symmetric by construction.
    """

    def __init__(
        self,
        r0_m: float,
        sigma_r0_m: float,
        t0: float,
        *,
        v0_mps: float = 0.0,
        sigma_v0_mps: float = 5.0,
        sigma_a_mps2: float = 2.0,
    ) -> None:
        if not all(math.isfinite(float(x)) for x in (r0_m, sigma_r0_m, t0, v0_mps, sigma_v0_mps, sigma_a_mps2)):
            raise ValueError("RangeKalman: non-finite initial value")
        self.t: float = float(t0)
        self.sigma_a_mps2 = float(sigma_a_mps2)
        self._r = max(float(r0_m), RANGE_FLOOR_M)
        self._v = float(v0_mps)
        self._p_rr = float(sigma_r0_m) ** 2
        self._p_rv = 0.0
        self._p_vv = float(sigma_v0_mps) ** 2

    # --- read-only views -------------------------------------------------------------------------
    @property
    def r_m(self) -> float:
        return self._r

    @property
    def v_mps(self) -> float:
        return self._v

    @property
    def sigma_r_m(self) -> float:
        return math.sqrt(max(self._p_rr, 0.0))

    @property
    def sigma_v_mps(self) -> float:
        return math.sqrt(max(self._p_vv, 0.0))

    @property
    def cov(self) -> tuple[tuple[float, float], tuple[float, float]]:
        return ((self._p_rr, self._p_rv), (self._p_rv, self._p_vv))

    # --- prediction ------------------------------------------------------------------------------
    def _predicted(self, t: float) -> tuple[float, float, float, float, float]:
        dt = min(max(t - self.t, 0.0), MAX_DT_S) if math.isfinite(t) else 0.0  # NaN/Inf time: no motion
        q = self.sigma_a_mps2**2
        r = self._r + dt * self._v
        v = self._v
        # F P F^T + Q with F = [[1, dt], [0, 1]], Q = q * [[dt^4/4, dt^3/2], [dt^3/2, dt^2]]
        p_rr = self._p_rr + 2.0 * dt * self._p_rv + dt * dt * self._p_vv + q * dt**4 / 4.0
        p_rv = self._p_rv + dt * self._p_vv + q * dt**3 / 2.0
        p_vv = self._p_vv + q * dt * dt
        return r, v, p_rr, p_rv, p_vv

    def predict(self, t: float) -> None:
        """Propagate to t (dt clamped to [0, 10] s). Never moves the filter time backwards; NaN/Inf t ignored."""
        if not math.isfinite(t):
            return
        r, v, p_rr, p_rv, p_vv = self._predicted(t)
        self._r = max(r, RANGE_FLOOR_M)
        self._v = v
        self._p_rr, self._p_rv, self._p_vv = p_rr, p_rv, p_vv
        self.t = max(self.t, float(t))

    def peek(self, t: float) -> tuple[float, float, float, float]:
        """(r, v, sigma_r, sigma_v) predicted at t, without touching the state."""
        r, v, p_rr, _, p_vv = self._predicted(t)
        return max(r, RANGE_FLOOR_M), v, math.sqrt(max(p_rr, 0.0)), math.sqrt(max(p_vv, 0.0))

    # --- updates ---------------------------------------------------------------------------------
    def _update(self, idx: int, z: float, sigma: float, gate: float) -> bool:
        """Scalar update of component idx (0 = range, 1 = velocity), Joseph form.

        Non-finite z, sigma or gate are refused (False, state untouched): one NaN/Inf would poison P for good.
        """
        if not (math.isfinite(z) and math.isfinite(sigma) and math.isfinite(gate)):
            return False
        var_meas = float(sigma) ** 2
        p = ((self._p_rr, self._p_rv), (self._p_rv, self._p_vv))
        x = (self._r, self._v)
        s = p[idx][idx] + var_meas
        if not (math.isfinite(s) and s > 0.0):
            return False
        nu = z - x[idx]
        if abs(nu) / math.sqrt(s) > gate:
            return False
        k0 = p[0][idx] / s
        k1 = p[1][idx] / s
        # Joseph form: P' = (I - K H) P (I - K H)^T + K R K^T, with H selecting component idx.
        a = ((1.0 - k0, 0.0), (-k1, 1.0)) if idx == 0 else ((1.0, -k0), (0.0, 1.0 - k1))
        ap = [[sum(a[i][m] * p[m][j] for m in range(2)) for j in range(2)] for i in range(2)]
        apa = [[sum(ap[i][m] * a[j][m] for m in range(2)) for j in range(2)] for i in range(2)]
        p_rr = apa[0][0] + k0 * k0 * var_meas
        p_rv = 0.5 * (apa[0][1] + apa[1][0]) + k0 * k1 * var_meas
        p_vv = apa[1][1] + k1 * k1 * var_meas
        self._r = max(self._r + k0 * nu, RANGE_FLOOR_M)
        self._v = self._v + k1 * nu
        self._p_rr, self._p_rv, self._p_vv = p_rr, p_rv, p_vv
        return True

    def update_range(self, z_m: float, sigma_m: float, gate: float = 4.0) -> bool:
        """Range measurement. False (state untouched) if |innovation| / sqrt(S) > gate."""
        return self._update(0, z_m, sigma_m, gate)

    def update_velocity(self, z_mps: float, sigma_mps: float, gate: float = 4.0) -> bool:
        """Radial velocity measurement (dR/dt). False (state untouched) if outside the gate."""
        return self._update(1, z_mps, sigma_mps, gate)

    # --- maneuvers and constraints (F1: Doppler-blind radar) --------------------------------------
    def add_velocity_change(self, sigma_dv_mps: float, elapsed_s: float = 0.0) -> None:
        """Account for an unknown, sudden velocity change of std sigma_dv that happened elapsed_s ago.

        The change dv also moved the range by dv * elapsed_s: P += sigma_dv^2 * [[e^2, e], [e, 1]]. A later velocity
        update then corrects the range accordingly (through p_rv). Non-finite or negative inputs are ignored.
        """
        if not (math.isfinite(sigma_dv_mps) and math.isfinite(elapsed_s)) or sigma_dv_mps <= 0.0 or elapsed_s < 0.0:
            return
        q = float(sigma_dv_mps) ** 2
        e = float(elapsed_s)
        self._p_rr += q * e * e
        self._p_rv += q * e
        self._p_vv += q

    def constrain_velocity(self, v_max_mps: float) -> bool:
        """Impose |v| <= v_max: the velocity estimate becomes the moments of N(v, p_vv) truncated to the interval
        (constrained Kalman filter by estimate truncation, Simon & Simon 2010).

        Applied as the equivalent scalar pseudo-measurement so the range follows through the covariance. No value
        is measured: only the interval is known. Returns False (state untouched) when nothing changes.
        """
        if not (math.isfinite(v_max_mps) and v_max_mps > 0.0):
            return False
        p = self._p_vv
        if not (math.isfinite(p) and p > 0.0):
            return False
        sd = math.sqrt(p)
        lo, hi = -float(v_max_mps), float(v_max_mps)
        a, b = (lo - self._v) / sd, (hi - self._v) / sd
        mass = _cdf(b) - _cdf(a)
        if mass <= _TRUNC_MIN_MASS:
            # Interval far in the Gaussian tail: the prior is plainly wrong (unmodelled maneuver) and its tail says
            # nothing. Keep only the interval: velocity at its nearest edge, uniform variance, same correlation.
            var = (hi - lo) ** 2 / 12.0
            self._p_rv *= math.sqrt(var / p)
            self._p_vv = var
            self._v = min(max(self._v, lo), hi)
            return True
        ratio = (_phi(a) - _phi(b)) / mass
        mean = self._v + sd * ratio
        var = p * (1.0 + (a * _phi(a) - b * _phi(b)) / mass - ratio * ratio)
        if not (math.isfinite(mean) and math.isfinite(var)) or var <= 0.0 or var >= p * (1.0 - 1e-9):
            return False
        # Measurement (z, R) whose scalar update gives exactly the truncated moments.
        r_meas = var * p / (p - var)
        z = self._v + (mean - self._v) * (p + r_meas) / p
        return self._update(1, z, math.sqrt(r_meas), 1e300)  # a constraint is never gated out
