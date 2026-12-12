"""Ground-truth trajectories for the simulators (SPEC §7.4)."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Scenario:
    name: str
    waypoints: tuple[tuple[float, float], ...]  # (t_s since start, range_m), linear interpolation
    t_on_s: float  # drone starts emitting
    t_off_s: float  # drone stops emitting
    f_center_hz: float = 5.800e9
    bw_hz: float = 10e6
    emitting: bool = True  # False: no drone at all (scenario "none"); see NOTES.md

    @property
    def duration_s(self) -> float:
        return self.waypoints[-1][0]

    def present(self, t_s: float) -> bool:
        return self.emitting and self.t_on_s <= t_s <= self.t_off_s

    def _segment(self, t_s: float) -> int:
        """Index i of the segment [w[i], w[i+1]] containing t (the starting one at a breakpoint)."""
        times = [w[0] for w in self.waypoints]
        return min(max(bisect_right(times, t_s) - 1, 0), len(self.waypoints) - 2)

    def _range(self, t_s: float) -> float:
        wp = self.waypoints
        if t_s <= wp[0][0]:
            return wp[0][1]
        if t_s >= wp[-1][0]:
            return wp[-1][1]
        i = self._segment(t_s)
        (t0, r0), (t1, r1) = wp[i], wp[i + 1]
        return r0 + (r1 - r0) * (t_s - t0) / (t1 - t0)

    def range_at(self, t_s: float) -> float | None:
        if not self.present(t_s):
            return None
        return self._range(t_s)

    def velocity_at(self, t_s: float) -> float | None:
        """dR/dt (negative = approaching); slope of the current segment, 0 outside the waypoints."""
        if not self.present(t_s):
            return None
        wp = self.waypoints
        if t_s < wp[0][0] or t_s >= wp[-1][0]:
            return 0.0
        i = self._segment(t_s)
        (t0, r0), (t1, r1) = wp[i], wp[i + 1]
        return (r1 - r0) / (t1 - t0)


SCENARIOS: dict[str, Scenario] = {
    s.name: s
    for s in (
        Scenario(
            name="demo",
            waypoints=((0, 200), (20, 200), (60, 40), (72, 10), (84, 40), (110, 150), (130, 150)),
            t_on_s=10.0,
            t_off_s=115.0,
        ),
        Scenario(name="approach", waypoints=((0, 150), (60, 5)), t_on_s=0.0, t_off_s=60.0),
        Scenario(name="hover", waypoints=((0, 15), (60, 15)), t_on_s=0.0, t_off_s=60.0),
        Scenario(name="far", waypoints=((0, 300), (60, 300)), t_on_s=0.0, t_off_s=60.0),
        Scenario(name="none", waypoints=((0, 200), (60, 200)), t_on_s=0.0, t_off_s=60.0, emitting=False),
        # Same kinematics as the radar chain's `radar fake --scenario flyby` (radar src/radar/fake_udp.py:
        # 45 m -> 6 m at 5 m/s, 3 s still at 6 m, 6 m -> 45 m; 18.6 s, looped there with t % 18.6).
        Scenario(
            name="radar_flyby",
            waypoints=((0.0, 45.0), (7.8, 6.0), (10.8, 6.0), (18.6, 45.0)),
            t_on_s=0.0,
            t_off_s=18.6,
        ),
    )
}
