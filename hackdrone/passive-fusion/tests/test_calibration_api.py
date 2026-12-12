from __future__ import annotations

import json
import math
import statistics
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from pf import calibration
from pf.contract import RsaMsg
from pf.fusion.tracker import FusionEngine
from pf.model import DEFAULT_MODELS
from pf.ui.calibration_api import NotEnoughSamples, make_router, point_from_messages
from pf.ui.server import ServerConfig, create_app

F58 = 5.8e9
F24 = 2.44e9


def rsa(p: float | None, f: float | None = F58, detected: bool = True) -> RsaMsg:
    return RsaMsg(t=None, detected=detected, f_center_hz=f, bw_hz=1e7 if f else None, p_dbm=p)


@dataclass
class SpyEngine:
    """FusionEngine that records set_models calls."""

    inner: FusionEngine = field(default_factory=FusionEngine)
    models_calls: list = field(default_factory=list)

    def on_message(self, msg, t):
        self.inner.on_message(msg, t)

    def on_error(self, src):
        self.inner.on_error(src)

    def state(self, t):
        return self.inner.state(t)

    def reset(self):
        self.inner.reset()

    def set_models(self, models):
        self.models_calls.append(models)
        self.inner.set_models(models)


def make_app(tmp_path: Path) -> tuple[FastAPI, SpyEngine, Path]:
    cal = tmp_path / "calibration.json"
    engine = SpyEngine()
    cfg = ServerConfig(bind="127.0.0.1", port=0, telemetry_port=0, http_port=0, log_dir=None)
    app = create_app(engine, cfg, extra_routers=[make_router(cal)])
    return app, engine, cal


def fill(app: FastAPI, powers: list[float], f: float = F58, t: float | None = None) -> None:
    now = time.time() if t is None else t
    for i, p in enumerate(powers):
        app.state.recent_rsa.append((now - 0.01 * (len(powers) - i), rsa(p, f)))


# --- point_from_messages ------------------------------------------------------------------------


def test_point_from_messages_median_std_and_slant_range():
    powers = [-60.0, -61.0, -62.0, -59.0, -70.0, -61.5]
    msgs = [(100.0 + i, rsa(p)) for i, p in enumerate(powers)]
    band, pt = point_from_messages(msgs, 20.0, 10.0)
    assert band == "5g8"
    assert pt.range_m == pytest.approx(math.hypot(20, 10))
    assert pt.p_dbm == pytest.approx(statistics.median(powers))
    assert pt.p_std_db == pytest.approx(statistics.stdev(powers))
    assert pt.n_samples == 6
    assert pt.t == pytest.approx(102.5)


def test_point_from_messages_majority_band_and_filters():
    msgs = [(1.0, rsa(-50.0, F24)) for _ in range(3)]
    msgs += [(2.0, rsa(-60.0, F58)) for _ in range(5)]
    msgs += [(3.0, rsa(None)), (3.0, rsa(-40.0, detected=False)), (3.0, rsa(-40.0, f=None))]
    band, pt = point_from_messages(msgs, 30.0, 0.0)
    assert band == "5g8"
    assert pt.n_samples == 5
    assert pt.p_dbm == -60.0


def test_point_from_messages_too_few():
    with pytest.raises(NotEnoughSamples) as e:
        point_from_messages([(1.0, rsa(-60.0)) for _ in range(4)], 20.0, 10.0)
    assert e.value.count == 4
    with pytest.raises(NotEnoughSamples):
        point_from_messages([(1.0, rsa(-60.0, detected=False)) for _ in range(10)], 20.0, 10.0)


# --- routes -------------------------------------------------------------------------------------


def test_get_calibration_defaults_without_file(tmp_path):
    app, _, cal = make_app(tmp_path)
    with TestClient(app) as client:
        r = client.get("/api/calibration")
    assert r.status_code == 200
    data = r.json()
    assert data["path"] == str(cal)
    assert set(data["bands"]) == set(DEFAULT_MODELS)
    for band, entry in data["bands"].items():
        assert entry["model"]["source"] == "default"
        assert entry["model"]["p0_dbm"] == DEFAULT_MODELS[band].p0_dbm
        assert entry["points"] == []


def test_post_point_adds_point_refits_writes_and_reloads_engine(tmp_path):
    app, engine, cal = make_app(tmp_path)
    powers = [-60.0, -61.0, -59.5, -60.5, -62.0, -58.0, -60.0, -61.0]
    with TestClient(app) as client:
        fill(app, powers)
        r = client.post("/api/calibration/point",
                        json={"ground_m": 20, "alt_m": 10, "seconds": 0.05, "lookback_s": 5})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["band"] == "5g8"
        assert body["point"]["n_samples"] == len(powers)
        assert body["point"]["p_dbm"] == pytest.approx(statistics.median(powers))
        assert body["point"]["range_m"] == pytest.approx(math.hypot(20, 10))
        assert body["model"]["fit"] == "p0"
        assert body["n_points"] == 1
        # single distance: n = 2, P0 = p + 20 log10(d)
        expected_p0 = statistics.median(powers) + 20 * math.log10(math.hypot(20, 10))
        assert body["model"]["p0_dbm"] == pytest.approx(expected_p0)

        assert cal.exists()
        assert calibration.load(cal)["5g8"].p0_dbm == pytest.approx(expected_p0)
        assert len(engine.models_calls) == 1
        assert engine.models_calls[0]["5g8"].p0_dbm == pytest.approx(expected_p0)
        assert engine.inner._models["5g8"].p0_dbm == pytest.approx(expected_p0)

        g = client.get("/api/calibration").json()
        assert g["bands"]["5g8"]["model"]["source"] == "calibrated"
        assert g["bands"]["5g8"]["model"]["fit"] == "p0"
        assert len(g["bands"]["5g8"]["points"]) == 1
        assert g["bands"]["2g4"]["model"]["source"] == "default"


def test_post_point_with_too_few_messages_is_409(tmp_path):
    app, engine, cal = make_app(tmp_path)
    with TestClient(app) as client:
        fill(app, [-60.0] * 4)
        fill(app, [-60.0] * 3, t=time.time() - 30)  # outside the window
        r = client.post("/api/calibration/point",
                        json={"ground_m": 20, "alt_m": 10, "seconds": 0.05, "lookback_s": 5})
    assert r.status_code == 409
    assert r.json()["count"] == 4
    assert "au moins 5" in r.json()["error"]
    assert not cal.exists()
    assert engine.models_calls == []


def test_post_point_collects_messages_arriving_during_the_request(tmp_path):
    app, _, cal = make_app(tmp_path)
    with TestClient(app) as client:
        fill(app, [-30.0] * 10, t=time.time() - 1.0)  # before the request, lookback 0: ignored

        def feed():
            time.sleep(0.1)  # the request must have started (its window opens on arrival)
            for _ in range(8):
                time.sleep(0.02)
                app.state.recent_rsa.append((time.time(), rsa(-65.0)))

        th = threading.Thread(target=feed)
        th.start()
        r = client.post("/api/calibration/point", json={"ground_m": 50, "alt_m": 10, "seconds": 0.6})
        th.join()
    assert r.status_code == 200, r.text
    assert r.json()["point"]["n_samples"] == 8
    assert r.json()["point"]["p_dbm"] == -65.0
    assert cal.exists()


def test_post_point_validation(tmp_path):
    app, _, _ = make_app(tmp_path)
    with TestClient(app) as client:
        assert client.post("/api/calibration/point", json={"ground_m": -1, "alt_m": 10}).status_code == 422
        assert client.post("/api/calibration/point", json={"alt_m": 10}).status_code == 422
        assert client.post("/api/calibration/point",
                           json={"ground_m": 0, "alt_m": 0, "seconds": 0}).status_code == 400


def test_reset_band_and_all(tmp_path):
    app, engine, cal = make_app(tmp_path)
    pt = calibration.CalPoint(range_m=22.4, p_dbm=-61.0, p_std_db=1.0, n_samples=30, t=1.0)
    calibration.add_point(cal, "5g8", pt)
    calibration.add_point(cal, "2g4", pt)
    with TestClient(app) as client:
        assert client.post("/api/calibration/reset", json={"band": "zz"}).status_code == 400
        r = client.post("/api/calibration/reset", json={"band": "5g8"})
        assert r.status_code == 200 and r.json() == {"ok": True, "band": "5g8"}
        data = json.loads(cal.read_text())
        assert "5g8" not in data["bands"] and "2g4" in data["bands"]
        assert engine.models_calls[-1]["5g8"] == DEFAULT_MODELS["5g8"]
        assert engine.models_calls[-1]["2g4"] != DEFAULT_MODELS["2g4"]

        r = client.post("/api/calibration/reset")  # empty body: every band
        assert r.status_code == 200 and r.json()["band"] is None
        assert json.loads(cal.read_text())["bands"] == {}
        assert engine.models_calls[-1] == DEFAULT_MODELS
        g = client.get("/api/calibration").json()
        assert all(e["model"]["source"] == "default" for e in g["bands"].values())


# --- review #15.3 ---------------------------------------------------------------------------------------


def test_collection_does_not_hold_the_lock_and_second_collection_is_409(tmp_path):
    app, _, cal = make_app(tmp_path)
    calibration.add_point(cal, "2g4", calibration.CalPoint(22.4, -50.0, 1.0, 30, 1.0))
    with TestClient(app) as client:
        fill(app, [-60.0] * 8)
        result: dict = {}

        def long_collection():
            result["r"] = client.post("/api/calibration/point",
                                      json={"ground_m": 20, "alt_m": 10, "seconds": 1.5, "lookback_s": 5})

        th = threading.Thread(target=long_collection)
        th.start()
        time.sleep(0.3)  # the collection is now waiting
        t0 = time.monotonic()
        r2 = client.post("/api/calibration/point", json={"ground_m": 30, "alt_m": 10, "seconds": 0.0})
        assert r2.status_code == 409 and "en cours" in r2.json()["error"]
        r3 = client.post("/api/calibration/reset", json={"band": "2g4"})  # not blocked by the collection
        assert r3.status_code == 200
        assert time.monotonic() - t0 < 0.8
        th.join()
    assert result["r"].status_code == 200, result["r"].text
    data = json.loads(cal.read_text())
    assert "5g8" in data["bands"] and "2g4" not in data["bands"]


# --- review #18 -----------------------------------------------------------------------------------------


def test_calibrated_band_equal_to_default_model_is_still_calibrated(tmp_path):
    app, _, cal = make_app(tmp_path)
    # one point at 10 m, -52 dBm: P0 = -52 + 20 = -32 dBm, n = 2, sigma = 6 -> exactly the default 5g8 model
    model = calibration.add_point(cal, "5g8", calibration.CalPoint(10.0, -52.0, 1.0, 30, 1.0))
    assert model == DEFAULT_MODELS["5g8"]
    with TestClient(app) as client:
        g = client.get("/api/calibration").json()
    assert g["bands"]["5g8"]["model"]["source"] == "calibrated"
    assert g["bands"]["5g8"]["model"]["fit"] == "p0"
    assert g["bands"]["2g4"]["model"]["source"] == "default"
