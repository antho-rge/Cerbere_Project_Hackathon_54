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


# ------------------------------------------------------------------------------- F1 options (final review #1)
def test_radar_f1_options_defaults_and_help(capsys) -> None:
    import pytest

    from pf.cli.fusion import build_parser
    from pf.fusion.tracker import FusionConfig

    args = build_parser().parse_args([])
    assert args.radar_max_range == FusionConfig().radar_max_range_m == 25.0
    assert args.radar_min_speed == FusionConfig().radar_min_speed_mps == 2.0
    args = build_parser().parse_args(["--radar-max-range", "0", "--radar-min-speed", "1.5"])
    assert (args.radar_max_range, args.radar_min_speed) == (0.0, 1.5)
    for bad in (["--radar-max-range", "-1"], ["--radar-max-range", "nan"], ["--radar-min-speed", "0"],
                ["--radar-min-speed", "abc"]):
        with pytest.raises(SystemExit):
            build_parser().parse_args(bad)
    capsys.readouterr()
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--help"])
    out = capsys.readouterr().out
    assert "--radar-max-range" in out and "--radar-min-speed" in out and "désactive" in out


def test_radar_f1_options_reach_the_engine(tmp_path) -> None:
    from pf.cli.fusion import build, build_parser

    args = build_parser().parse_args(["--radar-max-range", "0", "--radar-min-speed", "1.5", "--no-log",
                                      "--cal", str(tmp_path / "cal.json")])
    engine, _, _ = build(args)
    assert engine.cfg.radar_max_range_m == 0.0 and engine.cfg.radar_min_speed_mps == 1.5
