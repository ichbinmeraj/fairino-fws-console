"""fws-panel: the cell's robot panel, a separate app from the console.

The console is the cobot's development toolbox on the gateway; the panel is
where people run and set up the cell's tasks. These tests hold the line
between them: the panel signs people in, keeps the gateway key to itself,
and forwards only the requests its allowlist names, for the person's role.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fws_panel import allow
from fws_panel.app import PANEL_FILES, SHARED_JS, WEB, Settings, create_app
from fws_panel.users import Accounts

# The ABB paint cell panel's tab ids, in its sidebar order. Every robot
# panel keeps these slots in this order (robotics-ops,
# contracts/panel-layout/panel-tabs.json).
ABB_ORDER = [
    "home",
    "operation",
    "status",
    "reports",
    "controls",
    "control",
    "paint",
    "coats",
    "paintcheck",
    "teach",
    "profiles",
    "sequences",
    "engineering",
    "camera",
    "users",
]

GATEWAY_KEY = "gateway-secret-key"


class FakeGateway:
    def __init__(self):
        self.calls = []

    def __call__(self, method, target, body, headers):
        self.calls.append((method, target, body, dict(headers)))
        if target == "/":
            return 200, b'{"read_only": false}', "application/json"
        return 200, b'{"ok": true}', "application/json"


@pytest.fixture
def env(tmp_path):
    key = tmp_path / "key"
    key.write_text(GATEWAY_KEY + "\n")
    acc = Accounts(":memory:")
    acc.add("eng", "engineer-pw", "engineer")
    acc.add("adm", "admin-pass", "admin")
    acc.add("op", "operator-pw", "operator")
    acc.add("view", "viewer-pw", "viewer")
    gw = FakeGateway()
    settings = Settings(gateway="http://127.0.0.1:9", gateway_key_file=str(key))

    def send(method, target, body, headers):
        # What the real forwarder adds: the panel's own key.
        return gw(
            method, target, body, {**headers, "X-API-Key": settings.gateway_key()}
        )

    app = create_app(settings, accounts=acc, forward=send)
    return SimpleNamespace(client=TestClient(app), gw=gw, acc=acc)


def login(c, user, pw):
    r = c.post("/api/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return {"X-API-Key": r.json()["token"]}


# ---------------------------------------------------------------- sign-in


def test_login_answers_like_the_other_panels(env):
    r = env.client.post(
        "/api/login", json={"username": "op", "password": "operator-pw"}
    )
    body = r.json()
    assert set(body) == {"token", "role", "username"}
    assert body["role"] == "operator"
    assert re.fullmatch(r"[0-9a-f]{64}", body["token"])


def test_wrong_password_is_refused_and_throttled(env):
    for _ in range(5):
        r = env.client.post("/api/login", json={"username": "op", "password": "nope"})
        assert r.status_code == 401
    r = env.client.post(
        "/api/login", json={"username": "op", "password": "operator-pw"}
    )
    assert r.status_code == 429


def test_one_persons_typos_do_not_lock_out_the_others(env):
    # Behind the portal's relay everyone comes from the same address.
    for _ in range(6):
        env.client.post("/api/login", json={"username": "op", "password": "nope"})
    r = env.client.post(
        "/api/login", json={"username": "eng", "password": "engineer-pw"}
    )
    assert r.status_code == 200


def test_a_session_ended_elsewhere_is_seen_as_gone(env):
    h = login(env.client, "op", "operator-pw")
    token = h["X-API-Key"]
    assert env.acc.alive(token)
    env.acc.end_sessions("op")
    assert not env.acc.alive(token)


def test_no_accounts_means_no_sign_in():
    app = create_app(Settings(), accounts=Accounts(":memory:"), forward=FakeGateway())
    r = TestClient(app).post("/api/login", json={"username": "a", "password": "b"})
    assert r.status_code == 503
    assert "fws-panel adduser" in r.json()["detail"]


def test_robot_requests_need_a_sign_in(env):
    assert env.client.get("/api/v1/state").status_code == 401
    assert env.gw.calls == []


def test_logout_ends_the_session(env):
    h = login(env.client, "op", "operator-pw")
    assert env.client.get("/api/me", headers=h).status_code == 200
    env.client.post("/api/logout", headers=h)
    assert env.client.get("/api/me", headers=h).status_code == 401


# ---------------------------------------------------------------- forwarding


def test_the_browser_never_holds_the_gateway_key(env):
    h = login(env.client, "op", "operator-pw")
    r = env.client.get("/api/v1/state?x=1", headers=h)
    assert r.status_code == 200
    method, target, _, headers = env.gw.calls[-1]
    assert (method, target) == ("GET", "/api/v1/state?x=1")
    assert headers["X-API-Key"] == GATEWAY_KEY
    assert GATEWAY_KEY not in r.text
    for name in ["index.html", "panel.js", "layout.js"]:
        assert GATEWAY_KEY not in env.client.get(f"/{name}").text


def test_control_token_is_passed_on(env):
    h = login(env.client, "op", "operator-pw")
    env.client.post(
        "/api/v1/execution/run",
        json={},
        headers={**h, "X-FWS-Control-Token": "lease-1"},
    )
    assert env.gw.calls[-1][3]["x-fws-control-token"] == "lease-1"


@pytest.mark.parametrize(
    "user,pw,method,path,ok",
    [
        # stop is open to every signed-in person
        ("view", "viewer-pw", "POST", "/api/v1/motion/stop", True),
        ("view", "viewer-pw", "POST", "/api/v1/execution/stop", True),
        # watching
        ("view", "viewer-pw", "GET", "/api/v1/state", True),
        ("view", "viewer-pw", "POST", "/api/v1/control", False),
        # running tasks
        ("op", "operator-pw", "POST", "/api/v1/control", True),
        ("op", "operator-pw", "POST", "/api/v1/execution/run", True),
        ("op", "operator-pw", "POST", "/api/v1/sanding/sander/on", True),
        ("op", "operator-pw", "POST", "/api/v1/programs/job.lua/load", True),
        ("op", "operator-pw", "POST", "/api/v1/motion/jog", False),
        ("op", "operator-pw", "PUT", "/api/v1/sanding/recipes/lid", False),
        # setting up
        ("adm", "admin-pass", "POST", "/api/v1/motion/jog", True),
        ("eng", "engineer-pw", "PUT", "/api/v1/sanding/recipes/lid", True),
        ("eng", "engineer-pw", "PUT", "/api/v1/robot/speed", True),
        # development tools stay in the console, for every role
        ("eng", "engineer-pw", "PUT", "/api/v1/programs/job.lua", False),
        ("eng", "engineer-pw", "DELETE", "/api/v1/programs/job.lua", False),
        ("eng", "engineer-pw", "GET", "/api/v1/files/lua", False),
        ("eng", "engineer-pw", "POST", "/api/v1/invoke/MoveJ", False),
        ("eng", "engineer-pw", "PUT", "/api/v1/workflow/policy", False),
        ("eng", "engineer-pw", "PUT", "/api/v1/robot/limits", False),
        ("eng", "engineer-pw", "GET", "/api/v1/firmware", False),
        # no climbing out of a name
        (
            "eng",
            "engineer-pw",
            "PUT",
            "/api/v1/sanding/recipes/..%2f..%2fprograms",
            False,
        ),
        ("eng", "engineer-pw", "GET", "/api/v1/sequences/%2e%2e", False),
    ],
)
def test_requests_by_role(env, user, pw, method, path, ok):
    h = login(env.client, user, pw)
    before = len(env.gw.calls)
    r = env.client.request(
        method, path, headers=h, json={} if method != "GET" else None
    )
    if ok:
        assert r.status_code == 200, r.text
        assert len(env.gw.calls) == before + 1
    else:
        assert r.status_code == 403, r.text
        assert len(env.gw.calls) == before


def test_every_request_the_panel_page_makes_is_allowed_for_some_role():
    """A literal /api/v1 path in the panel's own code must be on the list."""
    src = (WEB / "panel.js").read_text()
    for path in set(re.findall(r"'(/api/v1/[\w/.-]+)'", src)):
        methods = ["GET", "POST", "PUT", "DELETE"]
        assert any(allow.lowest_role_level(m, path) is not None for m in methods), path


# ---------------------------------------------------------------- accounts


def test_operators_cannot_manage_accounts(env):
    h = login(env.client, "op", "operator-pw")
    assert env.client.get("/api/users", headers=h).status_code == 403


def test_admin_cannot_touch_an_engineer_or_create_one(env):
    h = login(env.client, "adm", "admin-pass")
    assert env.client.delete("/api/users/eng", headers=h).status_code == 403
    r = env.client.post(
        "/api/users",
        headers=h,
        json={"username": "x", "password": "longenough", "role": "engineer"},
    )
    assert r.status_code == 403
    r = env.client.post(
        "/api/users",
        headers=h,
        json={"username": "op2", "password": "longenough", "role": "operator"},
    )
    assert r.status_code == 200


def test_the_last_engineer_stays(env):
    h = login(env.client, "eng", "engineer-pw")
    r = env.client.put("/api/users/eng", headers=h, json={"role": "operator"})
    assert r.status_code == 400


def test_a_password_change_ends_that_persons_sessions(env):
    op = login(env.client, "op", "operator-pw")
    h = login(env.client, "eng", "engineer-pw")
    assert (
        env.client.put(
            "/api/users/op", headers=h, json={"password": "another-pw"}
        ).status_code
        == 200
    )
    assert env.client.get("/api/me", headers=op).status_code == 401


def test_short_passwords_are_refused(env):
    h = login(env.client, "eng", "engineer-pw")
    r = env.client.post(
        "/api/users",
        headers=h,
        json={"username": "z", "password": "short", "role": "operator"},
    )
    assert r.status_code == 400


# ---------------------------------------------------------------- the page


def test_page_and_its_assets_are_served(env):
    c = env.client
    html = c.get("/").text
    for ref in re.findall(r'(?:src|href)="([^"#]+)"', html):
        assert c.get(f"/{ref}").status_code == 200, ref


def test_only_the_shared_modules_it_needs_are_served(env):
    assert env.client.get("/js/api.js").status_code == 200
    assert env.client.get("/js/main.js").status_code == 404
    assert env.client.get("/js/devpanels.js").status_code == 404


def test_panel_imports_resolve():
    for mod in WEB.glob("*.js"):
        for target in re.findall(r"from\s+'(\.\.?/[\w./-]+)'", mod.read_text()):
            if target.startswith("./js/"):
                assert target[5:] in SHARED_JS, f"{mod.name}: {target}"
            else:
                assert target[2:] in PANEL_FILES, f"{mod.name}: {target}"


def test_shared_modules_only_import_shared_modules():
    import fws_console

    for name in SHARED_JS:
        src = (fws_console.WEB / "js" / name).read_text()
        for target in re.findall(r"from\s+'\./([\w.-]+)'", src):
            assert target in SHARED_JS, f"{name} imports {target}"


def test_tab_slots_follow_the_abb_order():
    src = (WEB / "layout.js").read_text()
    block = src.split("export const SLOTS = [", 1)[1].split("];", 1)[0]
    assert re.findall(r"\['(\w+)',", block) == ABB_ORDER


def _unavailable():
    src = (WEB / "layout.js").read_text()
    block = src.split("export const UNAVAILABLE = {", 1)[1].split("};", 1)[0]
    return set(re.findall(r"^\s*(\w+):", block, re.M))


def test_unavailable_slots_are_real_slots():
    assert _unavailable() <= set(ABB_ORDER)


def test_every_available_slot_has_a_builder():
    panel = (WEB / "panel.js").read_text()
    for slot in ABB_ORDER:
        if slot not in _unavailable():
            assert re.search(rf"^\s*async {slot}\(root\)", panel, re.M), slot


def test_stop_is_not_called_an_emergency_stop():
    html = (WEB / "index.html").read_text()
    assert "E-STOP" not in html
    assert "not an emergency stop" in html


def test_the_panel_has_no_link_to_the_console():
    for f in WEB.iterdir():
        if f.suffix in {".html", ".js", ".css"}:
            assert "/console" not in f.read_text(), f.name


def test_the_panel_uses_the_abb_layout():
    """Same shell as the ABB panel: its stylesheet, sidebar, telemetry bar."""
    html = (WEB / "index.html").read_text()
    parts = (
        'href="abb.css"',
        'class="sidebar"',
        'class="telem-bar"',
        'class="main-content"',
        'src="logo.png"',
    )
    for part in parts:
        assert part in html, part
    # A software stop is never labelled as an emergency stop.
    assert "E-STOP" not in html
    assert (WEB / "logo.png").read_bytes()[:4] == b"\x89PNG"
    assert {"abb.css", "logo.png"} <= PANEL_FILES


def test_the_console_no_longer_serves_a_panel():
    from fws_console import configure_app

    app = FastAPI()
    configure_app(app, SimpleNamespace(server=SimpleNamespace(port=8000)))
    assert TestClient(app).get("/console/panel/").status_code == 404


def test_shared_modules_reach_only_allowed_reads():
    """The panel reuses the console's Faults panel; every GET path written in
    a shared module that the panel serves must be forwarded for a viewer, or
    the operator sees an error where the explanation should be."""
    import fws_console

    for name in ("faultinfo.js",):
        src = (fws_console.WEB / "js" / name).read_text()
        for path in re.findall(r"'(/api/v1/[\w/.-]+)'", src):
            assert allow.lowest_role_level("GET", path) is not None, path
    assert allow.lowest_role_level("GET", "/api/v1/errors/faults") is not None
    assert allow.lowest_role_level("GET", "/api/v1/errors/faults/1/117") is not None
    assert allow.lowest_role_level("GET", "/api/v1/errors/faults/1/x") is None
