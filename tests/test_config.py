import argparse
import json

import pytest

from radar.config import PROFILES, RadarConfig, add_common_args, config_from_args


@pytest.mark.parametrize("name", sorted(PROFILES))
def test_profiles_validate(name):
    cfg = RadarConfig.from_profile(name)
    assert cfg.profile == name
    cfg.validate()


def test_default_is_wide():
    assert RadarConfig() == RadarConfig.from_profile("wide")


def test_wide_derived():
    cfg = RadarConfig.from_profile("wide")
    assert cfg.n_tones == 2
    assert cfg.delta_f_hz == 1e6
    assert cfg.unambiguous_range_m == pytest.approx(149.9, abs=0.05)
    assert cfg.effective_max_range_m == pytest.approx(cfg.unambiguous_range_m / 2)
    fmin, fmax = cfg.doppler_band_hz
    assert fmin == pytest.approx(11.6, abs=0.05)
    assert fmax == pytest.approx(174.0, abs=0.5)
    assert cfg.rx_offsets_hz == pytest.approx((-500e3, 500e3))
    assert cfg.tx_offsets_hz == pytest.approx((-725e3, 275e3))
    assert cfg.chunk_samples == 240_000
    assert cfg.wavelength_m == pytest.approx(0.3448, abs=1e-3)


def test_cw_single_tone():
    cfg = RadarConfig.from_profile("cw")
    assert cfg.n_tones == 1
    assert cfg.delta_f_hz == 0.0


def test_max_range_override():
    assert RadarConfig(max_range_m=40.0).effective_max_range_m == 40.0


def test_tone_off_khz_grid_rejected():
    cfg = RadarConfig.from_profile("wide", tones_hz=(868.9503e6, 869.950e6))
    with pytest.raises(ValueError, match="1 kHz"):
        cfg.validate()


@pytest.mark.parametrize(
    "overrides",
    [
        dict(tones_hz=()),
        dict(tones_hz=(869.430e6, 869.950e6)),  # 20 kHz from rx center
        dict(tones_hz=(868.700e6, 869.950e6)),  # tx offset -975 kHz
        dict(rx_sample_rate=2_048_000),
        dict(stage1_rate=70_000),
        dict(hop=1024, frame_len=512),
        dict(frame_len=2048),
        dict(tx_vga_gain_db=48),
        dict(tx_vga_gain_db=-1),
    ],
)
def test_invalid_rejected(overrides):
    with pytest.raises(ValueError):
        RadarConfig.from_profile("wide", **overrides).validate()


def test_unknown_profile():
    with pytest.raises(ValueError):
        RadarConfig.from_profile("nope")


def test_dict_roundtrip():
    cfg = RadarConfig.from_profile("legal", max_range_m=30.0)
    d = cfg.to_dict()
    assert isinstance(d["tones_hz"], list)
    d2 = json.loads(json.dumps(d))
    assert RadarConfig.from_dict(d2) == cfg


def _parse(argv):
    p = argparse.ArgumentParser()
    add_common_args(p)
    return p.parse_args(argv)


def test_cli_defaults_do_not_override(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert config_from_args(_parse([])) == RadarConfig.from_profile("wide")
    assert config_from_args(argparse.Namespace()) == RadarConfig()


def test_cli_options(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = config_from_args(
        _parse(["--profile", "legal", "--tones", "869.73e6,869.97e6", "--port", "5599", "--allow-amp", "--snr", "10"])
    )
    assert cfg.profile == "legal"
    assert cfg.tones_hz == (869.73e6, 869.97e6)
    assert cfg.udp_port == 5599
    assert cfg.tx_amp_enable is True
    assert cfg.detect_snr_db == 10.0
    cfg.validate()


def test_priority(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "c.json").write_text(
        json.dumps({"profile": "legal", "baseline_m": 2.0, "range_offset_m": 1.0, "rx_gain_db": 30.0, "udp_port": 6000})
    )
    (tmp_path / "radar_calib.json").write_text(
        json.dumps({"range_offset_m": 4.0, "rx_gain_db": 25.0, "udp_port": 7000})
    )
    cfg = config_from_args(_parse(["--config", "c.json", "--rx-gain", "33"]))
    assert cfg.profile == "legal"  # from --config
    assert cfg.tones_hz == RadarConfig.from_profile("legal").tones_hz
    assert cfg.baseline_m == 2.0  # --config, not in calib
    assert cfg.range_offset_m == 4.0  # calib beats --config
    assert cfg.rx_gain_db == 33.0  # CLI beats calib
    assert cfg.udp_port == 6000  # calib may only set its 3 keys

    # CLI profile beats --config profile
    assert config_from_args(_parse(["--config", "c.json", "--profile", "cw"])).profile == "cw"


def test_priority_full_config_file_and_cli_profile(tmp_path, monkeypatch):
    """#13/#25.6: a full config.json (to_dict) of another profile must not leak its frequencies."""
    monkeypatch.chdir(tmp_path)
    full = RadarConfig.from_profile("legal", baseline_m=2.5).to_dict()
    (tmp_path / "full.json").write_text(json.dumps(full))
    cw = RadarConfig.from_profile("cw")
    cfg = config_from_args(_parse(["--config", "full.json", "--profile", "cw"]))
    assert cfg.profile == "cw"
    assert cfg.tones_hz == cw.tones_hz
    assert cfg.tx_center_hz == cw.tx_center_hz and cfg.rx_center_hz == cw.rx_center_hz
    assert cfg.baseline_m == 2.5  # non-frequency keys of the file still apply
    cfg.validate()
    # same profile in the file: its (custom) frequencies are kept
    full_legal = dict(full, tones_hz=[869.74e6, 869.97e6])
    (tmp_path / "legal.json").write_text(json.dumps(full_legal))
    assert config_from_args(_parse(["--config", "legal.json", "--profile", "legal"])).tones_hz == (869.74e6, 869.97e6)
    # explicit CLI frequencies always win
    cfg = config_from_args(_parse(["--config", "full.json", "--profile", "cw", "--tones", "869.86e6"]))
    assert cfg.tones_hz == (869.86e6,)
    # no CLI profile: everything comes from the file
    assert config_from_args(_parse(["--config", "full.json"])) == RadarConfig.from_profile("legal", baseline_m=2.5)


def test_duplicate_tones_rejected():
    with pytest.raises(ValueError, match="dupliqu"):
        RadarConfig.from_profile("wide", tones_hz=(868.95e6, 868.95e6)).validate()


def test_rx_offsets_must_be_multiple_of_slow_rate():
    """#13: the channelizer needs an integer number of periods over rx_sample_rate // slow_rate."""
    cfg = RadarConfig.from_profile("wide", slow_rate=2000, tones_hz=(868.951e6, 869.951e6))
    with pytest.raises(ValueError, match="2000 Hz"):
        cfg.validate()
    RadarConfig.from_profile("wide", slow_rate=2000).validate()


def test_bad_config_key(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "c.json").write_text(json.dumps({"bogus": 1}))
    with pytest.raises(ValueError):
        config_from_args(_parse(["--config", "c.json"]))


# ---- bonus B3 (--notch) and B4 (wide3) ----------------------------------------------

def test_notch_option(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert config_from_args(_parse([])).notch_hz == ()
    cfg = config_from_args(_parse(["--notch", "50,100"]))
    assert cfg.notch_hz == (50.0, 100.0)
    cfg.validate()
    d = json.loads(json.dumps(cfg.to_dict()))
    assert d["notch_hz"] == [50.0, 100.0]
    assert RadarConfig.from_dict(d) == cfg
    for bad in ("abc", "50,-1", "0"):
        with pytest.raises(SystemExit):
            _parse(["--notch", bad])
    with pytest.raises(ValueError, match="réjection"):
        RadarConfig(notch_hz=(-5.0,)).validate()


def test_wide3_profile():
    from radar.txgen import USB_BLOCK_SAMPLES, tx_buffer_length

    cfg = RadarConfig.from_profile("wide3")
    cfg.validate()
    assert cfg.n_tones == 3
    assert cfg.tones_hz == (868.950e6, 869.800e6, 869.950e6)
    assert cfg.rx_offsets_hz == pytest.approx((-500e3, 350e3, 500e3))
    assert cfg.tx_offsets_hz == pytest.approx((-725e3, 125e3, 275e3))
    assert tx_buffer_length(cfg.tx_offsets_hz, cfg.tx_sample_rate) == 5 * USB_BLOCK_SAMPLES
    assert cfg.delta_f_hz == pytest.approx(1e6)
    assert min(abs(o) for o in cfg.rx_offsets_hz) >= 50e3
    # no tone spacing near a multiple of stage1_rate except the far fold of `wide` (10 × 100 kHz)
    t = cfg.tones_hz
    for a, b in ((0, 1), (1, 2)):
        r = (t[b] - t[a]) / cfg.stage1_rate
        assert abs(r - round(r)) >= 0.25, (a, b)
    # same range coverage as `wide`
    assert cfg.unambiguous_range_m == pytest.approx(RadarConfig.from_profile("wide").unambiguous_range_m)


def test_fold_rejection_by_rank():
    cfg = RadarConfig()
    rej = [cfg.fold_rejection_db(r) for r in range(13)]
    assert rej[0] == 0.0
    assert all(b < a for a, b in zip(rej, rej[1:]))  # monotonic: farther folds are rejected more
    assert rej[1] == pytest.approx(-36.1, abs=0.2)  # the old wide3 third tone (100 kHz)
    assert all(r > -80.0 for r in rej[:5])  # ranks 0–4 refused
    assert all(r <= -80.0 for r in rej[5:])  # rank 5 and beyond accepted
    assert rej[10] < -93.0  # `wide`: 1 MHz = 10 × 100 kHz


def _pair(df_hz: float) -> RadarConfig:
    """Two tones 868.950 MHz and +df, with `wide` centres (offsets valid for the tested df)."""
    return RadarConfig.from_profile("wide", tones_hz=(868.950e6, 868.950e6 + df_hz))


@pytest.mark.parametrize("df_khz", [100, 76, 124, 200, 300, 400, 424, 10, 24])
def test_validate_refuses_close_cic_fold(df_khz):
    with pytest.raises(ValueError, match="se replie sur le ton utile"):
        _pair(df_khz * 1e3).validate()


@pytest.mark.parametrize("df_khz", [125, 150, 175, 240, 350, 375, 600, 700, 800, 850, 1000, 1100, 1300])
def test_validate_accepts_safe_spacings(df_khz):
    _pair(df_khz * 1e3).validate()


def test_validate_refuses_old_wide3_tones():
    cfg = RadarConfig.from_profile("wide3", tones_hz=(868.950e6, 869.850e6, 869.950e6))
    with pytest.raises(ValueError) as exc:
        cfg.validate()
    msg = str(exc.value)
    assert "869.850000 et 869.950000 MHz" in msg and "1 × stage1_rate" in msg and "36 dB" in msg
    for name in PROFILES:
        RadarConfig.from_profile(name).validate()
