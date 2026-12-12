"""Static checks for the React dashboard (web/ sources, built into src/pf/ui/static).

Replaces the checks of the former vanilla-JS dashboard (B1 calibration, B2 waterfall, B5 alarm, B6 other emitters,
DJI signature, bounded channel selector): same behaviour contracts, read from the TypeScript sources.
"""

from __future__ import annotations

import re
from pathlib import Path

from pf.ui.server import STATIC_DIR

WEB = Path(__file__).resolve().parents[1] / "web"
SRC = WEB / "src"


def _src(rel: str) -> str:
    return (SRC / rel).read_text(encoding="utf-8")


def _all_src() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(SRC.rglob("*.ts*")))


def _fn(text: str, name: str) -> str:
    """Body of a top-level `function name(` up to the next top-level closing brace."""
    body = text[text.index(f"function {name}(") :]
    return body[: body.index("\n}\n")]


# ------------------------------------------------------------------------------------------------- build


def test_built_bundle_is_present_and_wired():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert 'lang="fr"' in html and 'id="root"' in html
    assert 'src="/static/assets/app.js"' in html and 'href="/static/assets/app.css"' in html
    # the plugin registry is a classic script: it runs before the (deferred) module bundle
    assert '<script src="/static/fft_plugins.js"></script>' in html
    for rel in ("assets/app.js", "assets/app.css", "fft_plugins.js"):
        assert (STATIC_DIR / rel).is_file(), rel
    # fft_plugins.js is served verbatim from web/public
    assert (STATIC_DIR / "fft_plugins.js").read_bytes() == (WEB / "public" / "fft_plugins.js").read_bytes()


def test_no_external_resource():
    """Field use, no Internet: nothing is loaded from another host (fonts are bundled)."""
    for p in STATIC_DIR.rglob("*"):
        if p.suffix in (".html", ".css") or p.name == "fft_plugins.js":
            assert not re.search(r"https?://", p.read_text(encoding="utf-8")), p
    js = (STATIC_DIR / "assets" / "app.js").read_text(encoding="utf-8")
    # only inert strings: React's error-decoder link and XML namespace identifiers
    for url in set(re.findall(r"https?://[^\s\"'`)]*", js)):
        assert url.startswith(("https://react.dev/errors/", "http://www.w3.org/")), url
    assert re.search(r"https?://", _all_src()) is None
    assert list(STATIC_DIR.glob("assets/*.woff2")), "fonts must be bundled locally"


# ------------------------------------------------------------------------------------------------- alarm (B5)


def test_alert_driven_by_verdict_transition_with_rearm():
    alert = _src("lib/alert.ts")
    assert "alertOnVerdict(m.state?.verdict)" in _src("lib/live.ts")
    assert re.search(r"REARM_NONE_S = 10\b", alert)
    assert re.search(r"ALERT_OVERLAY_S = 5\b", alert)
    fn = _fn(alert, "alertOnVerdict")
    assert '"status"' not in fn, "the alert must rely on verdict, not status"
    assert "armedConfirmed = false" in fn and "armedConfirmed = true" in fn
    assert 'v === "none"' in fn and "noneSince" in fn


def test_alert_uses_webaudio_only_and_no_dialogs():
    alert = _src("lib/alert.ts")
    assert "createOscillator(" in alert and ".resume()" in alert
    assert not re.search(r"new Audio\(|\.mp3|\.wav|\.ogg", alert)
    assert not re.search(r"(?<![\w.])(alert|confirm|prompt)\(", _all_src())
    assert '"pf.alert"' in alert
    top = _src("components/TopBar.tsx")
    assert 'id="alert-toggle"' in top and "ALERTE OFF" in top and "SON BLOQUÉ" in top
    assert "DRONE CONFIRMÉ" in _src("components/AlertOverlay.tsx")


def test_css_blink_respects_reduced_motion():
    css = _src("styles.css")
    assert ".alert-overlay" in css and "@keyframes alert-blink" in css
    rm = css[css.index("@media (prefers-reduced-motion: reduce)") :]
    rm = rm[: rm.index("\n}\n")]
    assert ".alert-overlay" in rm and "animation: none" in rm


# ------------------------------------------------------------------------------------------------- calibration (B1)


def test_calibration_uses_api_and_handles_409():
    cal = _src("components/CalibrationPanel.tsx")
    live = _src("lib/live.ts")
    assert '"/api/calibration"' in live
    for route in ("/api/calibration/point", "/api/calibration/reset"):
        assert f'"{route}"' in cal, route
    assert "r.status === 409" in cal and "pas assez de messages passifs détectés" in cal.lower()
    assert "body?.busy === true" in cal and "une mesure est déjà en cours" in cal.lower()
    assert "CAL_SECONDS = 15" in cal
    # reset asks in-page, never through a browser dialog
    assert "OUI, EFFACER" in cal


def test_calibration_drawer_closed_by_default():
    assert re.search(r"drawer: null,", _src("lib/store.ts"))


def test_range_under_ras_is_a_labelled_leftover():
    threat = _src("components/ThreatPanel.tsx")
    assert 'v === "none" && isNum(r)' in threat
    assert "dernière estimation" in threat
    assert ".range-stale" in _src("styles.css")


# ------------------------------------------------------------------------------------------------- waterfall (B2)


def test_waterfall_is_incremental_and_deduplicated():
    buf = _src("lib/fftbuf.ts")
    wf = _src("components/WaterfallCanvas.tsx")
    assert re.search(r"WF_ROWS = 240\b", buf)
    assert re.search(r"WF_CAL_RANGE: \[number, number\] = \[-110, -50\]", buf)
    ingest = _fn(buf, "wfIngest")
    assert "t <= buf.wfLastT" in ingest, "the same spectrum t must not be drawn twice"
    assert 'arr.f.join(",")' in ingest and "wfReset(" in ingest, "a new frequency grid must reset the waterfall"
    assert "calibrated" in ingest
    # one ImageData row + scroll of the offscreen buffer
    assert "createImageData(" in wf and "putImageData(" in wf
    assert "drawImage(L.buf, 0, 0, W, WF_ROWS - 1, 0, 1, W, WF_ROWS - 1)" in wf


def test_spectrum_and_waterfall_share_the_frequency_axis():
    spec, wf = _src("components/SpectrumCanvas.tsx"), _src("components/WaterfallCanvas.tsx")
    assert "freqAxis(" in spec and "freqAxis(" in wf
    for t in (spec, wf):
        assert "PLOT_L" in t and "PLOT_R" in t
    # both canvases sit in the same pointer area
    panel = _src("components/SpectrumPanel.tsx")
    assert panel.index("<SpectrumCanvas />") < panel.index("<WaterfallCanvas />")


# ------------------------------------------------------------------------------------------------- emitters, DJI


def test_other_emitters_listed_under_the_spectrum():
    panel = _src("components/SpectrumPanel.tsx")
    body = _fn(panel, "Contacts")
    assert "spec?.emitters" in body and "!e.primary" in body and ".slice(0, 8)" in body
    assert "AUTRES ÉMETTEURS" in body
    assert "dangerouslySetInnerHTML" not in _all_src()  # network values are rendered as text only


def test_dji_video_signature_shown():
    fmt = _src("lib/format.ts")
    assert 'dji_video: "Vidéo DJI"' in fmt
    spec = _src("components/SpectrumCanvas.tsx")
    assert "spec?.signature" in spec
    panel = _src("components/SpectrumPanel.tsx")
    assert "sig-badge" in _fn(panel, "Hud") and "e.signature" in _fn(panel, "Contacts")
    assert ".sig-badge" in _src("styles.css")


# ------------------------------------------------------------------------------------------------- channel & FFT


def test_bounded_channel_selector_and_fft_plugin_hooks():
    panel, sig, chan = _src("components/SpectrumPanel.tsx"), _src("components/SigintPanel.tsx"), _src("lib/channel.ts")
    # band chips come from the server's shortcuts (fft_api.SHORTCUTS, incl. "6g"), short labels in the UI
    assert "ch?.shortcuts" in _fn(panel, "BandChips")
    for preset in ('"all"', '"2g4"', '"5g8"', '"6g"'):
        assert preset in panel, preset
    assert '"/api/channel"' in chan and '"/api/fft/roi"' in sig
    assert "channel_id" in sig and "lo_mhz" in sig and "hi_mhz" in sig
    plugins = (WEB / "public" / "fft_plugins.js").read_text(encoding="utf-8")
    for sym in ("registerDecoder", "registerSink", "subscribe", "processFrame", "exportJson", "exportCsv",
                "window.PF_FFT"):
        assert sym in plugins, sym
    assert "processFrame(" in _src("lib/fftbuf.ts")


def test_relearn_reference_button_two_clicks():
    panel, chan = _src("components/SpectrumPanel.tsx"), _src("lib/channel.ts")
    assert '"/api/detect/relearn"' in chan
    btn = _fn(panel, "RelearnButton")
    # second click within 5 s confirms, no browser dialog; the max-hold restarts with the new reference
    assert "setTimeout(() => setArmed(false), 5000)" in btn and "CONFIRMER" in btn
    assert ".btn-relearn { width:" in _src("styles.css"), "fixed width: the second click must not land elsewhere"
    assert "relearnReference()" in btn and "resetPeak()" in btn
    assert "<RelearnButton />" in panel
