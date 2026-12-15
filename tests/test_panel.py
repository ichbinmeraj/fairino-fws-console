"""The robot panel at /console/panel/: the ABB-layout page for a cell.

It is a second page of the same static mount, so the same contract holds:
every asset it names is served, every import resolves, and its tab list is
the shared fifteen-slot layout in the ABB order.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from fws_console import MOUNT, WEB

PANEL = WEB / "panel"

# The ABB paint cell panel's tab ids, in its sidebar order. Every robot
# panel keeps these slots in this order (robotics-ops,
# contracts/panel-layout/panel-tabs.json).
ABB_ORDER = [
    "home", "operation", "status", "reports",
    "controls", "control", "paint", "coats", "paintcheck", "teach",
    "profiles", "sequences",
    "engineering", "camera", "users",
]


def client() -> TestClient:
    from fws_console import configure_app

    app = FastAPI()
    configure_app(app, SimpleNamespace(server=SimpleNamespace(port=8000)))
    return TestClient(app)


def test_panel_page_is_served():
    r = client().get(f"{MOUNT}/panel/")
    assert r.status_code == 200
    assert "panel.js" in r.text


def test_every_asset_the_panel_references_is_served():
    c = client()
    html = (PANEL / "index.html").read_text()
    for ref in re.findall(r'(?:src|href)="([^"#]+)"', html):
        assert c.get(f"{MOUNT}/panel/{ref}").status_code == 200, ref


def test_panel_imports_resolve():
    for mod in PANEL.glob("*.js"):
        for target in re.findall(r"from\s+'(\.\.?/[\w./-]+)'", mod.read_text()):
            missing = f"{mod.name} imports missing {target}"
            assert (mod.parent / target).resolve().is_file(), missing


def test_tab_slots_follow_the_abb_order():
    src = (PANEL / "layout.js").read_text()
    block = src.split("export const SLOTS = [", 1)[1].split("];", 1)[0]
    ids = re.findall(r"\['(\w+)',", block)
    assert ids == ABB_ORDER


def test_unavailable_slots_are_real_slots_with_a_reason():
    src = (PANEL / "layout.js").read_text()
    block = src.split("export const UNAVAILABLE = {", 1)[1].split("};", 1)[0]
    for slot in re.findall(r"^\s*(\w+):", block, re.M):
        assert slot in ABB_ORDER, slot


def test_every_available_slot_has_a_builder():
    layout = (PANEL / "layout.js").read_text()
    na = set(re.findall(r"^\s*(\w+):", layout.split("UNAVAILABLE = {", 1)[1], re.M))
    panel = (PANEL / "panel.js").read_text()
    for slot in ABB_ORDER:
        if slot not in na:
            assert re.search(rf"^\s*async {slot}\(root\)", panel, re.M), slot


def test_stop_is_not_called_an_emergency_stop():
    """A software stop is an operational stop, never an E-stop."""
    html = (PANEL / "index.html").read_text()
    assert "E-STOP" not in html
    assert "not an emergency stop" in html
