"""Static checks for the confirmed-detection alert of the dashboard (B5)."""

from __future__ import annotations

import re

from pf.ui.server import STATIC_DIR


def _read(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


def _alert_js() -> str:
    js = _read("app.js")
    return js[js.index("alarm, B5 ---") : js.index("bootstrap ---")]


def test_html_has_toggle_hint_and_overlay():
    html = _read("index.html")
    for needle in ('id="alert-toggle"', "Alerte : activée", 'id="alert-hint"',
                   "cliquer pour activer le son", 'id="alert-overlay"'):
        assert needle in html, needle
    # B1 and B2 still there
    for needle in ('id="cal-panel"', 'id="waterfall"'):
        assert needle in html, needle


def test_alert_driven_by_verdict_transition_with_rearm():
    js = _read("app.js")
    assert 'alertOnVerdict(get(get(msg, "state"), "verdict"))' in js
    body = _alert_js()
    assert re.search(r"REARM_NONE_S = 10\b", body)
    assert re.search(r"ALERT_OVERLAY_S = 5\b", body)
    assert '"status"' not in body, "the alert must rely on verdict, not status"
    fn = body[body.index("function alertOnVerdict") :]
    fn = fn[: fn.index("\n  }\n")]
    assert "armedConfirmed = false" in fn and "armedConfirmed = true" in fn
    assert 'v === "none"' in fn and "noneSince" in fn


def test_alert_uses_webaudio_only_and_no_dialogs():
    js = _read("app.js")
    body = _alert_js()
    assert "createOscillator(" in body and ".resume()" in body
    assert not re.search(r"new Audio\(|\.mp3|\.wav|\.ogg|https?://", body)
    assert not re.search(r"\b(alert|confirm|prompt)\(", js.replace("alertOnVerdict(", ""))
    assert 'storeGet("pf.alert")' in body and 'storeSet("pf.alert"' in body
    assert "Alerte : coupée" in body


def test_css_blink_respects_reduced_motion():
    css = _read("style.css")
    assert ".alert-overlay" in css and "@keyframes alert-blink" in css
    rm = css[css.index("@media (prefers-reduced-motion: reduce)") :]
    rm = rm[: rm.index("\n}\n")]
    assert ".alert-overlay" in rm and "animation: none" in rm
