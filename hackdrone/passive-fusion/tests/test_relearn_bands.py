"""Relearning the reference at run time, and listening bands up to 6.2 GHz (RSA306B top)."""

from __future__ import annotations

import itertools
import json
import time
import warnings

import numpy as np
import pytest
from test_channel_fft import _make_app
from test_detector import RATE_HZ, T0, FrameGen  # tests/ is on sys.path (rootdir conftest)

from pf.cli.detect import Pipeline, build_parser
from pf.config import SCAN_BANDS_HZ
from pf.detect.detector import Detector, DetectorConfig, Reference
from pf.spectrum.hackrf import HACKRF_MAX_HZ, HackrfSweepSource
from pf.spectrum.rsa import RSA_MAX_HZ, FakeRsaDevice, RsaError, RsaSource, segment_plan

# ------------------------------------------------------------------ relearn


def test_detector_relearn_starts_a_new_baseline_and_keeps_listen():
    det = Detector(DetectorConfig(baseline_s=3.0))
    gen = FrameGen(seed=1)
    gen.run(det, 3.6)
    assert det.state == "armed"
    det.set_listen(((5.725e9, 5.885e9),))
    det.relearn()
    assert det.state == "baseline" and det.reference is None and det.baseline_progress == 0.0
    assert det.listen_hz == ((5.725e9, 5.885e9),)
    ts_relearn = gen.t_start + gen.k / RATE_HZ
    gen.run(det, ts_relearn + 3.6)
    assert det.state == "armed" and det.reference is not None
    assert det.reference.meta["t_start"] >= T0 + ts_relearn - 1e-6  # learned after the relearn only


def _pipeline(tmp_path, *extra: str) -> tuple[Pipeline, list[str]]:
    args = build_parser().parse_args(["--baseline", "3", "--cal", str(tmp_path / "cal.json"), *extra])
    logs: list[str] = []
    return Pipeline(args, lambda m: None, None, logs.append, time.time), logs


def test_pipeline_relearn_overwrites_the_loaded_reference(tmp_path):
    ref_path = tmp_path / "reference.npz"
    det = Detector(DetectorConfig(baseline_s=3.0))
    FrameGen(seed=2).run(det, 3.6)
    det.reference.save(ref_path)
    old_t = det.reference.meta["t_end"]

    pipe, logs = _pipeline(tmp_path, "--ref", str(ref_path))
    assert pipe.detector.state == "armed"
    pipe.handle_control({"cmd": "relearn"})
    assert pipe.detector.state == "baseline"
    assert any("Nouvel apprentissage" in s for s in logs)
    gen = FrameGen(seed=3, t_start=old_t - T0 + 100.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        while pipe.detector.state == "baseline":
            pipe.push(gen.next(), send=False)
    assert Reference.load(ref_path).meta["t_end"] > old_t  # the file holds the new reference
    assert any(f"Référence enregistrée : {ref_path}" in s for s in logs)


def test_pipeline_without_relearn_never_writes_the_loaded_reference(tmp_path):
    ref_path = tmp_path / "reference.npz"
    det = Detector(DetectorConfig(baseline_s=3.0))
    FrameGen(seed=2).run(det, 3.6)
    det.reference.save(ref_path)
    pipe, _ = _pipeline(tmp_path, "--ref", str(ref_path))
    assert pipe._ref_target() is None


def test_relearn_endpoint_forwards_to_pf_detect(tmp_path):
    from fastapi.testclient import TestClient

    from pf.contract import UdpReceiver

    app = _make_app(tmp_path)
    rx = UdpReceiver("127.0.0.1", 0)
    try:
        with TestClient(app) as client:
            assert client.post("/api/detect/relearn").status_code == 503  # no pf-detect yet
            app.state.hub.spectrum = {"control_port": rx.port}
            r = client.post("/api/detect/relearn")
            assert r.status_code == 200 and r.json()["forwarded"] is True
            got = rx.recv(1.0)
            assert got is not None and json.loads(got[0]) == {"cmd": "relearn"}
    finally:
        rx.close()


# ------------------------------------------------------------------ bands up to 6.2 GHz


def test_default_scan_bands_reach_6_2_ghz():
    assert SCAN_BANDS_HZ[-1][1] == pytest.approx(6.2e9)
    assert tuple(build_parser().parse_args([]).bands) == SCAN_BANDS_HZ


@pytest.mark.parametrize("step", [40e6, 39.8e6, 39.2e6, 37e6])
def test_segment_plan_never_tunes_above_the_receiver(step):
    bands = ((2.4e9, 2.5e9), (5.645e9, 6.2e9))
    plan = segment_plan(bands, 40e6, step, RSA_MAX_HZ)
    assert max(plan) <= RSA_MAX_HZ
    assert all(b - a >= step - 1 for a, b in itertools.pairwise(plan))  # never overlapping
    top = [c for c in plan if c > 5e9]
    assert top[0] - 20e6 <= 5.645e9 and top[-1] - 20e6 + step >= 6.2e9 - 1e6  # band still covered


def test_rsa_source_clips_bands_to_6_2_ghz():
    src = RsaSource(FakeRsaDevice(), bands_hz=((5.645e9, 6.5e9),), clock=lambda: 0.0)
    assert src.bands_hz == ((5.645e9, RSA_MAX_HZ),)
    assert max(src.plan) <= RSA_MAX_HZ
    assert src.freqs_hz[-1] < RSA_MAX_HZ and src.freqs_hz[-1] > 6.19e9
    assert np.all(np.diff(src.freqs_hz) > 0)
    with pytest.raises(RsaError):
        RsaSource(FakeRsaDevice(), bands_hz=((6.3e9, 6.5e9),), clock=lambda: 0.0)


def test_hackrf_source_cut_at_6_ghz():
    src = HackrfSweepSource(bands_hz=SCAN_BANDS_HZ, lines=[])
    assert src.bands_hz[-1] == (5.645e9, HACKRF_MAX_HZ)
    assert "5640:6000" in src.command
