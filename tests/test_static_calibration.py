"""Static checks for the calibration panel of the dashboard (B1)."""

from __future__ import annotations

import re

from pf.ui.server import STATIC_DIR


def _read(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


def test_every_element_used_by_app_js_exists_in_index():
    html, js = _read("index.html"), _read("app.js")
    ids = set(re.findall(r'\bid="([^"]+)"', html))
    used = set(re.findall(r'\$\("([^"]+)"\)', js))
    assert used, "no $(...) lookups found"
    assert used <= ids, sorted(used - ids)


def test_ids_are_unique():
    ids = re.findall(r'\bid="([^"]+)"', _read("index.html"))
    assert len(ids) == len(set(ids))


def test_calibration_panel_markup():
    html = _read("index.html")
    for needle in ('id="cal-panel"', 'id="cal-ground"', 'id="cal-alt"', 'id="cal-measure"',
                   'id="cal-points"', 'id="cal-reset"', 'id="cal-confirm"', "Mesurer 15 s"):
        assert needle in html, needle
    # collapsed by default: the panel must not hide the banner and the range at first load
    assert re.search(r'id="cal-panel"[^>]*class="[^"]*\bhidden\b', html)


def test_app_js_uses_calibration_api_and_no_browser_dialogs():
    js = _read("app.js")
    for route in ("/api/calibration", "/api/calibration/point", "/api/calibration/reset"):
        assert f'"{route}"' in js, route
    assert "409" in js and "pas assez de messages passifs détectés" in js.lower()
    assert not re.search(r"\b(confirm|alert|prompt)\s*\(", js)


def test_busy_409_has_its_own_message():
    js = _read("app.js")
    assert re.search(r'get\(body, "busy"\) === true', js)
    assert "une mesure est déjà en cours" in js.lower()


def test_range_under_ras_is_a_labelled_leftover():
    js, css = _read("app.js"), _read("style.css")
    assert re.search(r'get\(st, "verdict"\) === "none"', js)
    assert "dernière estimation" in js
    assert re.search(r"\.range\.stale\s*\{[^}]*color:\s*var\(--muted\)", css)
