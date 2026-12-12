"""Tests for bounded channel selector, frequency shortcuts, live UDP control, and extensible FFT viewer."""

from __future__ import annotations

import json
import socket
import time
from dataclasses import dataclass

import numpy as np
import pytest
from fastapi.testclient import TestClient

from pf.cli.detect import Pipeline, _ControlReceiver, build_parser
from pf.config import BANDS_HZ
from pf.contract import UdpReceiver
from pf.detect.detector import Detector, DetectorConfig
from pf.scenario import SCENARIOS
from pf.spectrum.rsa import FakeRsaDevice, RsaSource
from pf.spectrum.sim import SimSource
from pf.ui.fft_api import bound_bands
from pf.ui.server import ServerConfig, create_app

T0 = 1_797_000_000.0


@dataclass(frozen=True, slots=True)
class _StubState:
    t: float
    status: str = "tracking"
    verdict: str = "passive"
    range_m: float | None = 85.0
    range_sigma_m: float | None = 40.0
    passive_range_m: float | None = 85.0
    radar_range_m: float | None = None


class _StubEngine:
    def on_message(self, msg, t: float) -> None:
        pass

    def on_error(self, src) -> None:
        pass

    def state(self, t: float) -> _StubState:
        return _StubState(t=t)

    def reset(self) -> None:
        pass


def _send(port: int, data: bytes) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(data, ("127.0.0.1", port))


def _wait(pred, timeout: float = 1.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.005)
    return pred()


# ------------------------------------------------------------ bound_bands unit


def test_bound_bands_clamps_and_rejects_out_of_bounds():
    # Exact match inside 2.4 GHz
    out, clamped = bound_bands([(2.410e9, 2.450e9)], BANDS_HZ)
    assert out == ((2.410e9, 2.450e9),)
    assert clamped is False

    # Partial overlap clamps cleanly to [2400, 2480] MHz
    out, clamped = bound_bands([(2.350e9, 2.500e9)], BANDS_HZ)
    assert out == ((2.400e9, 2.480e9),)
    assert clamped is True

    # Narrower than 1 MHz expands to >= 1 MHz inside containing bound
    out, clamped = bound_bands([(5.800e9, 5.8002e9)], BANDS_HZ)
    assert len(out) == 1 and out[0][1] - out[0][0] >= 1e6
    assert out[0][0] >= 5.725e9 and out[0][1] <= 5.885e9
    assert clamped is True

    # Dead gap between 2.4 and 5.8 GHz -> ValueError
    with pytest.raises(ValueError, match="hors bornes"):
        bound_bands([(3.0e9, 3.5e9)], BANDS_HZ)

    # Inverted or non-finite -> ValueError
    with pytest.raises(ValueError):
        bound_bands([(5.82e9, 5.80e9)], BANDS_HZ)
    with pytest.raises(ValueError):
        bound_bands([(float("nan"), 5.80e9)], BANDS_HZ)


# -------------------------------------------------------- Detector.set_listen


def test_detector_set_listen_masks_and_restores_without_relearning():
    src = SimSource(SCENARIOS["demo"], seed=0, realtime=False, t0=T0)
    det = Detector(DetectorConfig(baseline_s=6.0))
    frames = list(src.frames())
    src.close()

    # Arm and confirm the 5.8 GHz drone is detected around t = 20 s
    seen_5g8 = False
    for fr in frames:
        d = det.push(fr)
        if d is not None and fr.t >= T0 + 18.0:
            if d.detected and d.f_center_hz is not None and d.f_center_hz > 5e9:
                seen_5g8 = True
                break
    assert det.state == "armed"
    assert seen_5g8

    # Restrict to 2.4 GHz: 5.8 GHz drone must immediately drop and stay undetected
    det.set_listen(((2.400e9, 2.480e9),))
    assert det.listen_hz == ((2.400e9, 2.480e9),)
    for fr in frames:
        if T0 + 20.0 <= fr.t <= T0 + 26.0:
            d = det.push(fr)
            if d is not None:
                assert not d.detected

    # Switch back to 5.8 GHz: drone is detected again without re-learning reference
    det.set_listen(((5.725e9, 5.885e9),))
    assert det.state == "armed"
    redetected = False
    for fr in frames:
        if T0 + 26.0 <= fr.t <= T0 + 35.0:
            d = det.push(fr)
            if d is not None and d.detected and d.f_center_hz is not None and d.f_center_hz > 5e9:
                redetected = True
                break
    assert redetected

    with pytest.raises(ValueError):
        det.set_listen(((5.8e9, 5.7e9),))


# ------------------------------------------------------- RsaSource.set_listen


def test_rsa_source_set_listen_restricts_swept_segments():
    dev = FakeRsaDevice([(5.800e9, 10e6, -60.0)], seed=0)
    t_now = [T0]
    src = RsaSource(dev, clock=lambda: (t_now.__setitem__(0, t_now[0] + 0.05) or t_now[0]))
    try:
        assert len(src.plan) == 6
        # Listen only to 5.8 GHz (4 segments out of 6)
        src.set_listen(((5.725e9, 5.885e9),))
        assert src.listen_segments is not None and len(src.listen_segments) == 4
        before = dev.calls
        fr = next(src.frames())
        assert dev.calls - before == 4
        mask_2g4 = fr.freqs_hz < 4e9
        mask_5g8 = fr.freqs_hz > 4e9
        assert np.all(np.isnan(fr.power_dbm[mask_2g4]))
        assert np.all(np.isfinite(fr.power_dbm[mask_5g8]))

        # Band-lock focus inside listened band works and clears if listen switches away
        src.set_focus((5.795e9, 5.805e9))
        assert src.focus_segments is not None
        src.set_listen(((2.400e9, 2.480e9),))
        assert src.focus_segments is None
        assert src.listen_segments is not None and len(src.listen_segments) == 2

        # Reset to all bands
        src.set_listen(None)
        assert src.listen_segments is None
        before = dev.calls
        fr_full = next(src.frames())
        assert dev.calls - before == 6
        assert np.all(np.isfinite(fr_full.power_dbm))
    finally:
        src.close()


# ------------------------------------------------- pf-detect live UDP control


def test_pipeline_control_channel_and_high_res_telemetry():
    args = build_parser().parse_args([
        "--source", "sim", "--scenario", "demo", "--baseline", "5", "--cal", "/nonexistent/cal.json",
    ])
    msgs, tels, logs = [], [], []
    ctrl = _ControlReceiver(0)
    try:
        pipe = Pipeline(args, msgs.append, tels.append, logs.append, time.time, control_port=ctrl.port)
        pipe.set_source("sim", {"scenario": "demo"})
        src = SimSource(SCENARIOS["demo"], seed=0, realtime=False, t0=T0)
        it = src.frames()

        # Push initial frames -> full bands in telemetry
        for _ in range(5):
            pipe.push(next(it))
        assert tels
        assert tels[-1]["control_port"] == ctrl.port
        assert tels[-1]["listen_hz"] is None
        assert len(tels[-1]["grid_bands_hz"]) == 2
        assert min(tels[-1]["f_hz"]) < 2.5e9 and max(tels[-1]["f_hz"]) > 5.7e9

        # Send live UDP control command restricting to 20 MHz around 5800 MHz
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(
                json.dumps({"cmd": "set_listen", "bands_hz": [[5.790e9, 5.810e9]]}).encode() + b"\n",
                ("127.0.0.1", ctrl.port),
            )
            # Malformed packet must be ignored cleanly
            s.sendto(b"not json\n", ("127.0.0.1", ctrl.port))
            s.sendto(json.dumps({"cmd": "set_listen", "bands_hz": [[3.0e9, 3.2e9]]}).encode() + b"\n", ("127.0.0.1", ctrl.port))
        time.sleep(0.02)
        for cmd in ctrl.poll():
            pipe.handle_control(cmd)
        assert pipe.listen_bands() == ((5.790e9, 5.810e9),)

        for _ in range(5):
            pipe.push(next(it))
        last_tel = tels[-1]
        assert last_tel["listen_hz"] == [[5_790_000_000, 5_810_000_000]]
        # Full grid bounds still advertised so UI keeps all shortcuts available
        assert len(last_tel["grid_bands_hz"]) == 2
        # Telemetry bins focused at native resolution inside 5790-5810 MHz
        assert min(last_tel["f_hz"]) >= 5.789e9 and max(last_tel["f_hz"]) <= 5.811e9
        assert len(last_tel["f_hz"]) >= 90
        src.close()
    finally:
        ctrl.close()


# ----------------------------------------------- pf-fusion channel & FFT APIs


def _make_app(tmp_path):
    engine = _StubEngine()
    cfg = ServerConfig(bind="127.0.0.1", port=0, telemetry_port=0, http_port=0, log_dir=tmp_path, push_hz=20.0)
    return create_app(engine, cfg)


def test_channel_api_shortcuts_bounds_and_udp_forwarding(tmp_path):
    app = _make_app(tmp_path)
    ctrl_rx = UdpReceiver("127.0.0.1", 0)
    try:
        with TestClient(app) as client:
            # Default GET /api/channel before any spectrum
            r = client.get("/api/channel")
            assert r.status_code == 200
            ch = r.json()
            assert ch["preset"] == "all"
            assert ch["listen_hz"] is None
            assert ch["control_connected"] is False
            assert {s["id"] for s in ch["shortcuts"]} == {"all", "2g4", "5g8", "6g"}

            # Feed a spectrum carrying grid_bands_hz and control_port
            spec = {
                "src": "rsa_spectrum", "t": 1765500001.0, "backend": "sim", "state": "armed",
                "baseline_progress": 1.0, "calibrated": True, "overrange": False,
                "f_hz": [2.41e9, 2.45e9, 5.75e9, 5.80e9, 5.85e9],
                "p_dbm": [-100.0, -98.0, -101.0, -65.0, -102.0],
                "ref_dbm": [-101.0, -100.0, -101.0, -100.0, -101.0],
                "band_hz": [5.795e9, 5.805e9], "kind": "continuous", "excess_db": 35.0,
                "emitters": [], "bin_hz": 200000, "rbw_hz": 200000, "sweep_hz": 8.0,
                "grid_bands_hz": [[2_400_000_000, 2_480_000_000], [5_725_000_000, 5_885_000_000]],
                "listen_hz": None, "locked_band_hz": None, "control_port": ctrl_rx.port,
            }
            _send(app.state.telemetry_port, (json.dumps(spec) + "\n").encode())
            assert _wait(lambda: app.state.hub.spectrum is not None, 1.0)

            # Shortcut 5.8 GHz -> forwarded via UDP to pf-detect control port
            r = client.post("/api/channel", json={"preset": "5g8"})
            assert r.status_code == 200
            body = r.json()
            assert body["preset"] == "5g8"
            assert body["listen_hz"] == [[5_725_000_000, 5_885_000_000]]
            # the shortcut (5645-5945 MHz) is wider than this grid: cut to its bounds
            assert body["forwarded"] is True and body["clamped"] is True
            got = ctrl_rx.recv(1.0)
            assert got is not None
            assert json.loads(got[0]) == {"cmd": "set_listen", "bands_hz": [[5_725_000_000, 5_885_000_000]]}

            # Shortcut 2.4 GHz
            r = client.post("/api/channel", json={"preset": "2g4"})
            assert r.status_code == 200
            assert r.json()["preset"] == "2g4"
            assert r.json()["listen_hz"] == [[2_400_000_000, 2_480_000_000]]

            # Standard channel selection
            r = client.post("/api/channel", json={"channel_id": "dji_5800"})
            assert r.status_code == 200
            assert r.json()["channel_id"] == "dji_5800"
            assert r.json()["listen_hz"] == [[5_790_000_000, 5_810_000_000]]

            # Out-of-bounds partial range -> clamped cleanly
            r = client.post("/api/channel", json={"lo_mhz": 2350, "hi_mhz": 2440})
            assert r.status_code == 200
            assert r.json()["clamped"] is True
            assert r.json()["listen_hz"] == [[2_400_000_000, 2_440_000_000]]

            # Completely out of bounds -> 400
            r = client.post("/api/channel", json={"lo_mhz": 3100, "hi_mhz": 3200})
            assert r.status_code == 400
            assert "hors bornes" in r.json()["error"]

            # Inverted -> 400
            r = client.post("/api/channel", json={"lo_mhz": 5820, "hi_mhz": 5800})
            assert r.status_code == 400

            # Reset to all
            r = client.post("/api/channel", json={"preset": "all"})
            assert r.status_code == 200
            assert r.json()["preset"] == "all" and r.json()["listen_hz"] is None
    finally:
        ctrl_rx.close()


def test_fft_roi_snapshot_and_ws_fft_stream(tmp_path):
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        # Snapshot 404 before any spectrum
        assert client.get("/api/fft/snapshot").status_code == 404

        spec = {
            "src": "rsa_spectrum", "t": 1765500005.0, "backend": "sim", "state": "armed",
            "baseline_progress": 1.0, "calibrated": True, "overrange": False,
            "f_hz": [5.790e9, 5.795e9, 5.800e9, 5.805e9, 5.810e9],
            "p_dbm": [-102.0, -70.0, -60.0, -71.0, -101.0],
            "ref_dbm": [-102.0, -101.0, -101.0, -101.0, -101.0],
            "band_hz": [5.795e9, 5.805e9], "kind": "continuous", "excess_db": 41.0,
            "emitters": [], "bin_hz": 5_000_000, "rbw_hz": 200_000, "sweep_hz": 8.0,
            "grid_bands_hz": [[2_400_000_000, 2_480_000_000], [5_725_000_000, 5_885_000_000]],
            "listen_hz": None, "locked_band_hz": None, "control_port": None,
        }
        _send(app.state.telemetry_port, (json.dumps(spec) + "\n").encode())
        assert _wait(lambda: app.state.hub.spectrum is not None, 1.0)

        # Publish bounded ROI for external decoder / exfiltration
        r = client.post("/api/fft/roi", json={"f_lo_hz": 5.792e9, "f_hi_hz": 5.808e9, "decoder": "roi-metrics", "armed": True})
        assert r.status_code == 200
        roi = r.json()["roi"]
        assert roi["f_center_hz"] == 5_800_000_000 and roi["bw_hz"] == 16_000_000 and roi["armed"] is True

        # Snapshot JSON filtered by ROI
        snap = client.get("/api/fft/snapshot", params={"f_lo_hz": 5.794e9, "f_hi_hz": 5.806e9}).json()
        assert snap["f_hz"] == [5.795e9, 5.800e9, 5.805e9]
        assert snap["roi"]["f_center_hz"] == 5_800_000_000

        # Snapshot CSV export
        csv_resp = client.get("/api/fft/snapshot", params={"format": "csv"})
        assert csv_resp.status_code == 200
        assert "text/csv" in csv_resp.headers["content-type"]
        assert csv_resp.text.splitlines()[0] == "f_hz,f_mhz,p_dbm,ref_dbm,excess_db"
        assert len(csv_resp.text.splitlines()) == 6

        # Dedicated /ws/fft stream receives initial frame and ROI updates
        with client.websocket_connect("/ws/fft") as ws:
            first = ws.receive_json()
            assert first["type"] == "fft"
            assert first["roi"]["f_center_hz"] == 5_800_000_000
            assert first["spectrum"]["f_hz"] == spec["f_hz"]
            # Clearing ROI pushes an immediate update on /ws/fft
            assert client.post("/api/fft/roi", json={"f_lo_hz": None, "f_hi_hz": None}).status_code == 200
            upd = ws.receive_json()
            assert upd["type"] == "fft" and upd["roi"] is None


# ------------------------------------------------------- Static UI invariants


# Dashboard side of the channel selector / PF_FFT hooks: tests/test_dashboard.py
