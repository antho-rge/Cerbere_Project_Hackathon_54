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


def test_bad_config_key(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "c.json").write_text(json.dumps({"bogus": 1}))
    with pytest.raises(ValueError):
        config_from_args(_parse(["--config", "c.json"]))
