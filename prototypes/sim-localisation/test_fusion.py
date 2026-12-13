import base64
import math

import numpy as np
import pytest

from fusion import (
    LocalFrame,
    LocateOptions,
    NotEnoughMeasurements,
    PropagationModel,
    locate,
)

ORIGIN = LocalFrame(48.6921, 6.1844)
EMITTER_XY = (120.0, 80.0)
NODES_XY = [(-200.0, -150.0), (250.0, -180.0), (220.0, 260.0), (-180.0, 230.0)]
TX_AT_1M_DB = -20.0
EXPONENT = 2.2
GROUND_MODEL = PropagationModel(path_loss_exponent=EXPONENT, emitter_heights_m=(1.5,))


def ideal_rssi(node_xy):
    distance = math.dist(node_xy, EMITTER_XY)
    return TX_AT_1M_DB - 10 * EXPONENT * math.log10(distance)


def ideal_heading(node_xy):
    return math.degrees(math.atan2(EMITTER_XY[0] - node_xy[0], EMITTER_XY[1] - node_xy[1])) % 360


def measurement(node_xy, with_rssi=True, with_heading=False):
    lat, lon = ORIGIN.to_latlon(*node_xy)
    raw = {"lat": lat, "lon": lon, "sigmaDb": 6}
    if with_rssi:
        raw["rssiDb"] = ideal_rssi(node_xy)
    if with_heading:
        raw["headingDeg"] = ideal_heading(node_xy)
        raw["headingSigmaDeg"] = 8
    return raw


def miss_m(track, key=""):
    estimate = track["estimate"]
    lat, lon = estimate[f"{key}Lat" if key else "lat"], estimate[f"{key}Lon" if key else "lon"]
    return math.dist(ORIGIN.to_xy(lat, lon), EMITTER_XY)


def cell_m(track):
    return track["heatmap"]["cellM"]


def test_rss_only_finds_emitter_without_knowing_power():
    track = locate([measurement(n) for n in NODES_XY], LocateOptions(model=GROUND_MODEL))
    assert miss_m(track, "peak") < 2 * cell_m(track)
    assert miss_m(track) < track["estimate"]["cep90M"]
    assert track["estimate"]["cep50M"] < track["estimate"]["cep90M"]


def test_bearings_only_finds_emitter():
    track = locate([measurement(n, with_rssi=False, with_heading=True) for n in NODES_XY[:2]])
    assert miss_m(track, "peak") < 2 * cell_m(track)
    assert miss_m(track) < track["estimate"]["cep50M"]


def test_fusion_is_tighter_than_rss_alone():
    options = LocateOptions(model=GROUND_MODEL)
    rss_only = locate([measurement(n) for n in NODES_XY], options)
    fused = locate([measurement(n, with_heading=True) for n in NODES_XY], options)
    assert fused["estimate"]["cep90M"] < rss_only["estimate"]["cep90M"]


def test_heatmap_matches_protocol_layout():
    track = locate([measurement(n, with_heading=True) for n in NODES_XY], LocateOptions(model=GROUND_MODEL, cells=81))
    heatmap = track["heatmap"]
    values = np.frombuffer(base64.b64decode(heatmap["valuesB64"]), dtype=np.uint8).reshape(heatmap["rows"], heatmap["cols"])
    assert values.shape == (81, 81) and values.max() == 255
    peak_row, peak_col = np.unravel_index(np.argmax(values), values.shape)
    origin_x, origin_y = ORIGIN.to_xy(heatmap["originLat"], heatmap["originLon"])
    peak_y = origin_y + (peak_row + 0.5) * heatmap["cellM"]
    peak_x = origin_x + (peak_col + 0.5) * heatmap["cellM"]
    assert abs(peak_y - EMITTER_XY[1]) < 2 * heatmap["cellM"]
    assert abs(peak_x - EMITTER_XY[0]) < 2 * heatmap["cellM"]


def test_refuses_when_data_is_insufficient():
    with pytest.raises(NotEnoughMeasurements):
        locate([measurement(n) for n in NODES_XY[:2]])


def test_contour_levels_enclose_requested_mass():
    track = locate([measurement(n, with_heading=True) for n in NODES_XY], LocateOptions(model=GROUND_MODEL))
    heatmap = track["heatmap"]
    values = np.frombuffer(base64.b64decode(heatmap["valuesB64"]), dtype=np.uint8).astype(float)
    mass = values / values.sum()
    assert 0 < heatmap["level90"] <= heatmap["level50"] <= 255
    assert mass[values >= heatmap["level90"]].sum() >= 0.85
    assert track["renderHint"] in {"faisceaux", "zone", "ellipse", "point"}
