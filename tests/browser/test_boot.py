"""The page really starts, in a real browser, against the simulator.

The other tests read the files as text. They passed on the day a conflict
marker in one module left the console at "connecting…", because only a
browser notices a module that does not parse. This one opens the page.

It needs Playwright with Chromium and is skipped where that is missing; CI
has a job that installs both and runs it.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time

import pytest

pw = pytest.importorskip("playwright.sync_api")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def gateway(tmp_path_factory):
    port = _free_port()
    # In a scratch directory: the gateway writes its data files where it runs.
    proc = subprocess.Popen(
        [sys.executable, "-m", "fws_console.cli", "--simulator",
         "--port", str(port)],
        cwd=tmp_path_factory.mktemp("gateway"),
        stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), 0.5):
                    break
            except OSError:
                time.sleep(0.3)
        else:
            pytest.fail("the simulator gateway did not start")
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="module")
def page(gateway):
    with pw.sync_playwright() as p:
        try:
            browser = p.chromium.launch(
                executable_path=os.environ.get("FWS_CHROMIUM") or None)
        except pw.Error as e:
            pytest.skip(f"no Chromium to launch: {e}")
        pg = browser.new_page(viewport={"width": 1366, "height": 768})
        pg.script_errors = []
        pg.on("pageerror", lambda e: pg.script_errors.append(str(e)))
        pg.goto(f"{gateway}/console/")
        yield pg
        browser.close()


def test_the_page_starts_and_goes_live(page):
    # "connecting…" is what the header says until the script has run.
    page.wait_for_function(
        "document.getElementById('sc-robot-name').textContent"
        " !== 'connecting…'", timeout=15000)
    page.wait_for_function(
        "document.getElementById('sc-stream-text').textContent === 'live'",
        timeout=15000)
    assert page.locator("#tabs button[role=tab]").count() >= 17
    assert page.script_errors == []


def test_every_tab_opens_without_a_script_error(page):
    for tab in page.locator("#tabs button[role=tab]").all():
        tab.click()
        page.wait_for_timeout(400)
    assert page.script_errors == []


def test_the_jog_pad_is_on_screen_and_stop_needs_no_control(page):
    page.click("#tab-operate")
    box = page.locator(".jog-panel").bounding_box()
    assert box and box["height"] > 300, box
    assert page.locator("#btn-stop").is_enabled()
