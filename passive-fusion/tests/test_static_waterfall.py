"""Static checks for the spectrum waterfall of the dashboard (B2)."""

from __future__ import annotations

import re

from pf.ui.server import STATIC_DIR


def _read(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


def test_waterfall_canvas_sits_right_under_the_spectrum():
    html = _read("index.html")
    i_spec, i_wf = html.index('id="spectrum"'), html.index('id="waterfall"')
    assert i_spec < i_wf
    # only the waterfall's own opening tag between the two ids
    assert html[i_spec:i_wf].count("<canvas") == 1, "another canvas between spectrum and waterfall"
    for needle in ('id="wf-lo"', 'id="wf-hi"', "pas de mesure", "bande détectée"):
        assert needle in html, needle


def test_app_js_draws_waterfall_incrementally():
    js = _read("app.js")
    assert "function drawWaterfall" in js and "drawWaterfall()" in js
    assert "function wfIngest" in js and 'wfIngest(get(msg, "spectrum"))' in js
    # incremental: one ImageData row + scroll of the offscreen buffer, no per-row redraw loop
    assert "createImageData(" in js and "putImageData(" in js
    assert re.search(r"drawImage\(wf\.buf, 0, 0, wf\.W, WF_ROWS - 1, 0, 1", js)
    # ~2 min of history at 2 spectra/s, fixed readable dBm scale
    assert re.search(r"WF_ROWS = 240\b", js)
    assert re.search(r"WF_CAL_RANGE = \[-110, -50\]", js)


def test_app_js_dedupes_on_t_and_resets_on_grid_change():
    js = _read("app.js")
    body = js[js.index("function wfIngest") :]
    body = body[: body.index("\n  }\n")]
    assert "t <= wf.lastT" in body, "the same spectrum t must not be drawn twice"
    assert 'arr.f.join(",")' in body and "wfReset(" in body, "a new frequency grid must reset the waterfall"
    assert '"calibrated"' in body


def test_spectrum_and_waterfall_share_the_frequency_axis():
    js = _read("app.js")
    assert js.count("freqAxis(") >= 3  # definition + spectrum + waterfall
    assert "PLOT_L" in js and "PLOT_R" in js


def test_ramp_legend_matches_js_stops():
    js, css = _read("app.js"), _read("style.css")
    stops = re.findall(r"\[(\d\.\d), \[(\d+), (\d+), (\d+)\]\]", js[js.index("WF_STOPS") :])
    assert len(stops) >= 3
    for _, r, g, b in stops:
        assert f"#{int(r):02x}{int(g):02x}{int(b):02x}" in css


def test_no_external_urls_in_static():
    for path in STATIC_DIR.iterdir():
        if path.is_file():
            assert not re.search(r"https?://", path.read_text(encoding="utf-8")), path.name
