"""Tests for live full-spectrum toggle (RSA/HackRF grid switch, pipeline, HTTP API)."""

from __future__ import annotations

import json
import socket
import time
from pathlib import Path

from fastapi.testclient import TestClient

from pf.cli.detect import Pipeline, build_parser
from pf.config import SCAN_BANDS_HZ
from pf.fusion.tracker import FusionEngine
from pf.spectrum.rsa import FakeRsaDevice, RsaSource
from pf.ui.server import ServerConfig, create_app


def test_rsa_source_set_bands_roundtrip() -> None:
    dev = FakeRsaDevice([], seed=0)
    src = RsaSource(dev, bands_hz=SCAN_BANDS_HZ)
    try:
        n_default = len(src.plan)
        assert n_default == 17
        src.set_bands(((9e3, 6.2e9),))
        assert len(src.plan) == 155
        f_full = src.sweep()
        assert f_full.freqs_hz[0] < 1e6
        assert f_full.freqs_hz[-1] > 6.19e9
        src.set_bands(SCAN_BANDS_HZ)
        assert len(src.plan) == n_default
        f_back = src.sweep()
        assert f_back.freqs_hz[0] > 2.39e9
    finally:
        src.close()


def test_pipeline_full_spectrum_toggle_caches_ref_and_rotates_record(tmp_path: Path) -> None:
    ref_path = tmp_path / "reference-rsa.npz"
    rec_path = tmp_path / "spectra.npz"
    args = build_parser().parse_args(
        [
            "--source",
            "rsa",
            "--baseline",
            "2",
            "--save-ref",
            str(ref_path),
            "--record",
            str(rec_path),
            "--window",
            "1",
        ]
    )
    msgs: list = []
    tels: list = []
    logs: list[str] = []
    t_now = 1000.0
    pipe = Pipeline(args, msgs.append, tels.append, logs.append, lambda: t_now)
    dev = FakeRsaDevice([], seed=1)
    src = RsaSource(dev, bands_hz=pipe.active_bands(), clock=lambda: t_now)
    pipe.set_source("rsa", {"ref_level_dbm": -30.0, "fake": True})
    try:
        # Learn baseline on default bands
        for _ in range(12):
            t_now += 0.25
            pipe.push(src.sweep())
        assert pipe.detector.state == "armed"
        assert ref_path.is_file()
        assert tels[-1]["full_spectrum"] is False
        assert tels[-1]["full_spectrum_supported"] is True

        # Switch to full spectrum via control command
        pipe.handle_control({"cmd": "set_full_spectrum", "enabled": True})
        assert pipe.active_bands() == ((9e3, 6.2e9),)
        assert pipe.detector.state == "baseline"
        assert pipe.detector.cfg.window_s >= 2.0
        src.set_bands(pipe.active_bands())
        for _ in range(4):
            t_now += 0.6
            pipe.push(src.sweep())
        assert tels[-1]["full_spectrum"] is True
        assert tels[-1]["grid_bands_hz"][0][0] < 1e6
        assert tels[-1]["grid_bands_hz"][0][1] > 6.19e9

        # Toggle back: cached reference is restored immediately (armed right away)
        pipe.handle_control({"cmd": "set_full_spectrum", "enabled": False})
        assert pipe.active_bands() == SCAN_BANDS_HZ
        assert pipe.detector.state == "armed"
        src.set_bands(pipe.active_bands())
        t_now += 0.5
        pipe.push(src.sweep())
        assert tels[-1]["full_spectrum"] is False
    finally:
        pipe.close()
        src.close()
    assert rec_path.is_file()
    assert (tmp_path / "spectra-part2.npz").is_file()
    assert (tmp_path / "spectra-part3.npz").is_file()


def test_http_full_spectrum_endpoint(tmp_path: Path) -> None:
    cfg = ServerConfig(bind="127.0.0.1", port=0, telemetry_port=0, http_port=0, log_dir=tmp_path)
    app = create_app(FusionEngine(), cfg)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(1.0)
    port = int(sock.getsockname()[1])
    try:
        with TestClient(app) as client:
            hub = app.state.hub
            # No spectrum yet -> 503
            r = client.post("/api/detect/full-spectrum", json={"enabled": True})
            assert r.status_code == 503

            # Sim backend -> 400
            hub.spectrum = {
                "src": "rsa_spectrum",
                "t": time.time(),
                "backend": "sim",
                "control_port": port,
                "full_spectrum": False,
                "full_spectrum_supported": False,
                "receiver_bounds_hz": None,
                "grid_bands_hz": [[2400000000, 2480000000]],
            }
            r = client.post("/api/detect/full-spectrum", json={"enabled": True})
            assert r.status_code == 400

            # Real RSA backend -> forwards UDP command and updates channel state
            hub.spectrum = {
                "src": "rsa_spectrum",
                "t": time.time(),
                "backend": "rsa",
                "control_port": port,
                "full_spectrum": False,
                "full_spectrum_supported": True,
                "receiver_bounds_hz": [9000, 6200000000],
                "grid_bands_hz": [[2400000000, 2500000000], [5645000000, 6200000000]],
            }
            r = client.post("/api/detect/full-spectrum", json={"enabled": True})
            assert r.status_code == 200
            body = r.json()
            assert body["forwarded"] is True
            assert body["full_spectrum"] is True
            assert body["bounds_hz"] == [[9000, 6200000000]]

            pkt = json.loads(sock.recv(4096).decode("utf-8").strip())
            assert pkt == {"cmd": "set_full_spectrum", "enabled": True}
    finally:
        sock.close()
