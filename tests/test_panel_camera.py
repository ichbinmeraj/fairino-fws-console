"""fws-panel's Camera tab backend: the cell's PTZ camera through the panel.

The camera's login stays on the robot's computer; the browser only talks to
the panel. Anyone signed in may watch, operators and up may move it, and only
admins and engineers may change its Home view. A move stops by itself when
its renewals stop.
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from fws_panel import camera as cam_mod
from fws_panel.app import PANEL_FILES, Settings, create_app
from fws_panel.camera import Camera, CameraConfig, CameraError
from fws_panel.users import Accounts

JPEG = b"\xff\xd8\xff\xe0fake\xff\xd9"


class FakeLapi:
    """Stands in for the camera's digest client."""

    def __init__(self):
        self.calls = []
        self.position = {"Longitude": 131.0, "Latitude": 22.0}
        self.down = False

    def request(self, method, path, body=None):
        if self.down:
            raise CameraError("the camera did not answer")
        self.calls.append((method, path, body))
        if path.endswith("/Snapshot"):
            return 200, JPEG, "image/jpeg"
        if path.endswith("/PTZ/AbsoluteMove") and method == "GET":
            return (
                200,
                json.dumps(
                    {"Response": {"ResponseCode": 0, "Data": self.position}}
                ).encode(),
                "application/json",
            )
        if path.endswith("/PTZ/AbsoluteMove") and method == "PUT":
            self.position = body
        return 200, b'{"Response": {"ResponseCode": 0}}', "application/json"

    def cmds(self):
        return [b["PTZCmd"] for m, p, b in self.calls if p.endswith("/PTZ/PTZCtrl")]


@pytest.fixture
def env(tmp_path):
    acc = Accounts(":memory:")
    acc.add("eng", "engineer-pw", "engineer")
    acc.add("op", "operator-pw", "operator")
    acc.add("view", "viewer-pw", "viewer")
    lapi = FakeLapi()
    conf = CameraConfig(
        name="FR20 camera",
        address="10.10.10.244",
        username="admin",
        password="pw",
        home=None,
        home_file=str(tmp_path / "camera-home.json"),
    )
    cam = Camera(conf, client=lapi)
    app = create_app(
        Settings(gateway="http://127.0.0.1:9", db=str(tmp_path / "panel.db")),
        accounts=acc,
        forward=lambda *a: (200, b"{}", "application/json"),
        camera=cam,
    )
    return SimpleNamespace(client=TestClient(app), lapi=lapi, cam=cam, tmp=tmp_path)


def login(c, user, pw):
    r = c.post("/api/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return {"X-API-Key": r.json()["token"]}


def test_camera_tab_script_is_served():
    assert "camera.js" in PANEL_FILES


def test_watching_needs_a_sign_in_and_hides_the_login(env):
    assert env.client.get("/api/camera").status_code == 401
    assert env.client.get("/api/camera/frame").status_code == 401
    h = login(env.client, "view", "viewer-pw")
    info = env.client.get("/api/camera", headers=h).json()
    assert (
        info["configured"] and info["name"] == "FR20 camera" and info["home"] is False
    )
    assert "10.10.10.244" not in json.dumps(info) and "pw" not in json.dumps(info)
    r = env.client.get("/api/camera/frame", headers=h)
    assert (
        r.status_code == 200
        and r.headers["content-type"] == "image/jpeg"
        and r.content == JPEG
    )
    assert env.client.get("/api/camera/position", headers=h).json() == {
        "pan": 131.0,
        "tilt": 22.0,
    }


def test_a_viewer_cannot_move_it(env):
    h = login(env.client, "view", "viewer-pw")
    r = env.client.post(
        "/api/camera/ptz", headers=h, json={"action": "move", "direction": "up"}
    )
    assert r.status_code == 403
    assert env.lapi.cmds() == []


def test_an_operator_moves_and_stops_it(env):
    h = login(env.client, "op", "operator-pw")
    r = env.client.post(
        "/api/camera/ptz",
        headers=h,
        json={"action": "move", "direction": "left", "speed": 5, "hold": "abcd1"},
    )
    assert r.status_code == 204
    r = env.client.post(
        "/api/camera/ptz", headers=h, json={"action": "stop", "hold": "abcd1"}
    )
    assert r.status_code == 204
    assert env.lapi.cmds() == [cam_mod.PTZ["left"], cam_mod.PTZ["stop"]]
    # A renewal of that press arriving late does not start it again.
    env.client.post(
        "/api/camera/ptz",
        headers=h,
        json={"action": "move", "direction": "left", "hold": "abcd1"},
    )
    assert env.lapi.cmds()[-1] == cam_mod.PTZ["stop"]


def test_a_move_stops_by_itself_without_renewals(env, monkeypatch):
    monkeypatch.setattr(cam_mod, "MOVE_LEASE_S", 0.05)
    env.cam.move("up", 4)
    time.sleep(0.3)
    assert env.lapi.cmds() == [cam_mod.PTZ["up"], cam_mod.PTZ["stop"]]


def test_bad_moves_are_refused(env):
    h = login(env.client, "op", "operator-pw")
    for body in (
        {"action": "move", "direction": "spin"},
        {"action": "move", "direction": "up", "speed": 12},
        {"action": "move", "direction": "up", "hold": "x y"},
        {"action": "goto", "pan": 1, "tilt": 1},
        [],
    ):
        assert (
            env.client.post("/api/camera/ptz", headers=h, json=body).status_code == 400
        )


def test_home_is_set_by_engineers_and_kept(env):
    op = login(env.client, "op", "operator-pw")
    assert (
        env.client.post(
            "/api/camera/ptz", headers=op, json={"action": "home"}
        ).status_code
        == 502
    )
    assert (
        env.client.post(
            "/api/camera/ptz", headers=op, json={"action": "set-home"}
        ).status_code
        == 403
    )
    eng = login(env.client, "eng", "engineer-pw")
    r = env.client.post("/api/camera/ptz", headers=eng, json={"action": "set-home"})
    assert r.json() == {"home": {"pan": 131.0, "tilt": 22.0}}
    assert json.loads((env.tmp / "camera-home.json").read_text()) == {
        "pan": 131.0,
        "tilt": 22.0,
    }
    env.lapi.position = {"Longitude": 10.0, "Latitude": 5.0}
    assert (
        env.client.post(
            "/api/camera/ptz", headers=op, json={"action": "home"}
        ).status_code
        == 204
    )
    assert env.lapi.position == {"Longitude": 131.0, "Latitude": 22.0}


def test_a_camera_that_does_not_answer_is_a_502_not_a_crash(env):
    env.lapi.down = True
    h = login(env.client, "op", "operator-pw")
    r = env.client.get("/api/camera/frame", headers=h)
    assert r.status_code == 502 and "did not answer" in r.json()["detail"]


def test_no_camera_file_means_no_camera(tmp_path):
    acc = Accounts(":memory:")
    acc.add("op", "operator-pw", "operator")
    app = create_app(
        Settings(gateway="http://127.0.0.1:9"),
        accounts=acc,
        forward=lambda *a: (200, b"{}", ""),
    )
    c = TestClient(app)
    h = login(c, "op", "operator-pw")
    assert c.get("/api/camera", headers=h).json() == {"configured": False}
    assert c.get("/api/camera/frame", headers=h).status_code == 404


def test_camera_file_only_takes_plant_addresses(tmp_path):
    pw = tmp_path / "pw"
    pw.write_text("secret\n")
    f = tmp_path / "cam.json"
    f.write_text(
        json.dumps(
            {
                "name": "FR20 camera",
                "address": "10.10.10.244",
                "password_file": str(pw),
                "home": {"pan": 222, "tilt": 0},
            }
        )
    )
    c = CameraConfig.load(str(f), str(tmp_path))
    assert (c.address, c.password, c.home) == (
        "10.10.10.244",
        "secret",
        {"pan": 222.0, "tilt": 0.0},
    )
    for addr in ("8.8.8.8", "127.0.0.1", "camera.example.com"):
        f.write_text(json.dumps({"address": addr, "password_file": str(pw)}))
        with pytest.raises(ValueError):
            CameraConfig.load(str(f))
