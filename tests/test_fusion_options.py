"""pf-fusion options (final review #14 point 2: --use-msg-time with a sender clock slightly ahead)."""

from __future__ import annotations

from pf.contract import RadarMsg, encode
from pf.fusion.tracker import FusionEngine, state_to_dict
from pf.ui.server import ServerConfig, _Hub

T0 = 1_765_500_000.0


def _radar(t: float) -> bytes:
    return encode(RadarMsg(t=t, detected=True, range_m=12.0, range_sigma_m=1.0, doppler_hz=None,
                           v_radial_mps=-3.0, snr_db=12.0))


def test_use_msg_time_with_sender_clock_ahead_keeps_radar_presence() -> None:
    hub = _Hub(FusionEngine(), ServerConfig(use_msg_time=True, log_dir=None), state_to_dict)
    for k in range(5):  # radar clock 0.3 s ahead of this PC
        t_rx = T0 + 0.2 * k
        hub.on_contract(_radar(t_rx + 0.3), t_rx, 0)
    st = hub.compute_state(T0 + 0.8)
    assert st is not None and st["verdict"] == "radar_only"
    assert st["health"]["radar"]["rate_hz"] > 0.0


def test_arrival_time_mode_unchanged() -> None:
    hub = _Hub(FusionEngine(), ServerConfig(log_dir=None), state_to_dict)
    for k in range(5):
        t_rx = T0 + 0.2 * k
        hub.on_contract(_radar(t_rx + 0.3), t_rx, 0)
    assert hub.eval_time(T0 + 0.8) == T0 + 0.8
    st = hub.compute_state(T0 + 0.8)
    assert st is not None and st["verdict"] == "radar_only"
