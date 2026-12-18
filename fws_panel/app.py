"""The FR20 robot panel: its own small web app beside the FWS gateway.

The console (fws-console, mounted on the gateway at /console/) is the
Fairino cobot's development toolbox. This panel is where people run and set
up the cell's tasks, laid out like the ABB paint panel and the FR5 panel.
The two share no address, no sign-in and no links.

How it reaches the robot: the browser never sees the gateway key. People
sign in to the panel; the panel keeps the key on this computer and passes on
only the requests listed in `allow.py`, for the role the person has. The
gateway's own key check, control lease, confirmations and watchdog all still
apply to every request it forwards.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import http.client
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from starlette.websockets import WebSocketDisconnect

from . import allow
from .users import ROLE_LEVELS, Accounts, LoginThrottle, UserError

log = logging.getLogger("fws_panel")

HERE = Path(__file__).parent
WEB = HERE / "web"

# The console's browser modules the panel reuses, read from the installed
# console package. Only these files are served, and only under /js/.
SHARED_JS = frozenset(
    {
        "api.js",
        "stream.js",
        "panels.js",
        "teach.js",
        "sander.js",
        "release.js",
        "ui.js",
        "handguide.js",
        "pathrecord.js",
        "faultinfo.js",
        "controller.js",
        "faultlogs.js",
        "updates.js",
    }
)
PANEL_FILES = frozenset(
    {"index.html", "panel.js", "layout.js", "panel.css", "abb.css", "logo.png"}
)

MAX_BODY = 2 * 1024 * 1024
FORWARD_HEADERS = ("content-type", "x-fws-control-token")


@dataclass
class Settings:
    gateway: str = "http://127.0.0.1:8000"
    gateway_key_file: str | None = None
    db: str = "/var/lib/fws-panel/panel.db"
    timeout_s: float = 30.0
    extra: dict = field(default_factory=dict)

    def gateway_key(self) -> str | None:
        if not self.gateway_key_file:
            return None
        key = Path(self.gateway_key_file).read_text().strip()
        return key or None


def _shared_web() -> Path:
    import fws_console

    return fws_console.WEB


def _bearer(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    # The console's request helper sends its credential as X-API-Key. In
    # the panel that credential is the person's sign-in token, never the
    # gateway key, so the same browser modules work unchanged.
    return request.headers.get("x-api-key") or None


def _ws_token(ws: WebSocket) -> str | None:
    """The sign-in token offered as a `fws.key.<base64url>` subprotocol."""
    offered = ws.headers.get("sec-websocket-protocol", "")
    for p in (s.strip() for s in offered.split(",")):
        if p.startswith("fws.key."):
            raw = p[len("fws.key.") :]
            try:
                return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode()
            except (ValueError, UnicodeDecodeError):
                return None
    return None


def _ws_key_protocol(key: str) -> str:
    b64 = base64.urlsafe_b64encode(key.encode()).decode().rstrip("=")
    return f"fws.key.{b64}"


def create_app(
    settings: Settings, *, accounts: Accounts | None = None, forward=None
) -> FastAPI:
    accounts = accounts or Accounts(settings.db)
    throttle = LoginThrottle()
    gw = urlsplit(settings.gateway)
    if gw.scheme not in ("http", "https") or not gw.hostname:
        raise ValueError(f"gateway must be an http(s) URL, got {settings.gateway!r}")
    shared = _shared_web()

    app = FastAPI(
        title="FR20 robot panel", docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.accounts = accounts
    app.state.settings = settings

    def gateway_request(
        method: str, target: str, body: bytes | None, headers: dict[str, str]
    ) -> tuple[int, bytes, str]:
        conn_cls = (
            http.client.HTTPSConnection
            if gw.scheme == "https"
            else http.client.HTTPConnection
        )
        conn = conn_cls(
            gw.hostname,
            gw.port or (443 if gw.scheme == "https" else 80),
            timeout=settings.timeout_s,
        )
        try:
            key = settings.gateway_key()
            if key:
                headers = {**headers, "X-API-Key": key}
            conn.request(method, target, body=body, headers=headers)
            res = conn.getresponse()
            data = res.read()
            return res.status, data, res.getheader("content-type") or "application/json"
        finally:
            conn.close()

    send = forward or gateway_request

    def who(request: Request):
        s = accounts.session(_bearer(request))
        if s is None:
            raise HTTPException(401, "sign in to the panel")
        return s

    def need(request: Request, role: str):
        s = who(request)
        if ROLE_LEVELS.get(s.role, -1) < ROLE_LEVELS[role]:
            raise HTTPException(403, f"needs the {role} role or higher")
        return s

    # ------------------------------------------------------------ pages

    @app.middleware("http")
    async def _headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("cache-control", "no-cache")
        response.headers.setdefault("x-content-type-options", "nosniff")
        response.headers.setdefault("referrer-policy", "same-origin")
        return response

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(WEB / "index.html")

    @app.get("/{name}", include_in_schema=False)
    async def panel_file(name: str):
        if name not in PANEL_FILES:
            raise HTTPException(404)
        return FileResponse(WEB / name)

    @app.get("/js/{name}", include_in_schema=False)
    async def shared_js(name: str):
        if name not in SHARED_JS:
            raise HTTPException(404)
        return FileResponse(shared / "js" / name, media_type="text/javascript")

    @app.get("/css/app.css", include_in_schema=False)
    async def shared_css():
        return FileResponse(shared / "css" / "app.css", media_type="text/css")

    # ------------------------------------------------------------ sign-in

    @app.post("/api/login")
    async def login(request: Request):
        client = request.client.host if request.client else "?"
        try:
            body = await request.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        username = str(body.get("username", ""))
        password = str(body.get("password", ""))
        who_key = f"{client}|{username.strip().lower()[:40]}"
        wait = throttle.blocked(who_key)
        if wait:
            raise HTTPException(
                429, f"too many attempts, try again in {int(wait) + 1} s"
            )
        if accounts.count() == 0:
            raise HTTPException(
                503,
                "no panel accounts yet: create the first one on the robot's "
                "computer with `fws-panel adduser`",
            )
        got = await asyncio.to_thread(accounts.login, username, password)
        if got is None:
            throttle.failed(who_key)
            log.info("login failed for %r from %s", username[:40], client)
            raise HTTPException(401, "wrong username or password")
        throttle.passed(who_key)
        token, role = got
        name = username.strip().lower()
        log.info("login %s (%s) from %s", name, role, client)
        return {"token": token, "role": role, "username": name}

    @app.api_route("/api/logout", methods=["GET", "POST"])
    async def logout(request: Request):
        accounts.logout(_bearer(request))
        return {"ok": True}

    @app.get("/api/me")
    async def me(request: Request):
        s = who(request)
        return {"username": s.username, "role": s.role}

    @app.get("/api/panel/info")
    async def info(request: Request):
        who(request)
        try:
            status, data, _ = await asyncio.to_thread(send, "GET", "/", None, {})
            d = json.loads(data) if status == 200 else {}
        except (OSError, ValueError):
            return {"gateway": False, "read_only": False}
        return {"gateway": True, "read_only": bool(d.get("read_only"))}

    # ------------------------------------------------------------ users

    @app.get("/api/users")
    async def users_list(request: Request):
        need(request, "admin")
        return accounts.list()

    def _guard_target(actor, target: str):
        """No one edits an account that outranks their own."""
        role = accounts.role_of(target)
        if role is None:
            raise HTTPException(404, f"no user {target!r}")
        if ROLE_LEVELS[role] > ROLE_LEVELS[actor.role]:
            raise HTTPException(403, "cannot change an account above your own role")
        return role

    @app.post("/api/users")
    async def users_add(request: Request):
        s = need(request, "admin")
        body = await request.json()
        role = str(body.get("role", "operator"))
        if ROLE_LEVELS.get(role, 99) > ROLE_LEVELS[s.role]:
            raise HTTPException(403, "cannot create an account above your own role")
        try:
            accounts.add(
                str(body.get("username", "")), str(body.get("password", "")), role
            )
        except UserError as e:
            raise HTTPException(400, str(e)) from None
        log.info("%s added user %s (%s)", s.username, body.get("username"), role)
        return {"ok": True}

    @app.put("/api/users/{username}")
    async def users_edit(username: str, request: Request):
        s = need(request, "admin")
        _guard_target(s, username)
        body = await request.json()
        role = body.get("role")
        if role is not None and ROLE_LEVELS.get(str(role), 99) > ROLE_LEVELS[s.role]:
            raise HTTPException(403, "cannot give a role above your own")
        try:
            accounts.update(
                username,
                password=body.get("password") or None,
                role=str(role) if role is not None else None,
            )
        except UserError as e:
            raise HTTPException(400, str(e)) from None
        log.info("%s changed user %s", s.username, username)
        return {"ok": True}

    @app.delete("/api/users/{username}")
    async def users_delete(username: str, request: Request):
        s = need(request, "admin")
        _guard_target(s, username)
        if username == s.username:
            raise HTTPException(400, "you cannot delete your own account")
        try:
            accounts.delete(username)
        except UserError as e:
            raise HTTPException(400, str(e)) from None
        log.info("%s deleted user %s", s.username, username)
        return {"ok": True}

    # ------------------------------------------------------------ gateway

    @app.api_route(
        "/api/v1/{rest:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"]
    )
    async def gateway(rest: str, request: Request):
        s = who(request)
        raw = request.scope.get("raw_path") or request.url.path.encode()
        path = raw.decode("latin-1").split("?", 1)[0]
        method = request.method
        need_level = allow.lowest_role_level(method, path)
        if need_level is None:
            log.warning(
                "refused %s %s for %s: not a panel request", method, path, s.username
            )
            raise HTTPException(403, "not available from the panel")
        if ROLE_LEVELS[s.role] < need_level:
            raise HTTPException(403, "your role cannot do this")
        body = await request.body()
        if len(body) > MAX_BODY:
            raise HTTPException(413, "request too large")
        headers = {
            h: request.headers[h] for h in FORWARD_HEADERS if h in request.headers
        }
        target = path + (f"?{request.url.query}" if request.url.query else "")
        t0 = time.monotonic()
        try:
            status, data, ctype = await asyncio.to_thread(
                send, method, target, body if body else None, headers
            )
        except OSError as e:
            raise HTTPException(502, f"robot gateway not answering: {e}") from None
        if method != "GET":
            log.info(
                "%s (%s) %s %s -> %s in %.0f ms",
                s.username,
                s.role,
                method,
                path,
                status,
                (time.monotonic() - t0) * 1000,
            )
        if status == 401:
            # The gateway refused the panel's own key: a setup fault, not the
            # person's sign-in. Say so rather than sign them out.
            return JSONResponse(
                {
                    "detail": "the panel's gateway key was refused; ask an engineer "
                    "to check the panel setup"
                },
                status_code=502,
            )
        return Response(data, status_code=status, media_type=ctype)

    # ------------------------------------------------------------ live streams

    async def relay(ws: WebSocket, path: str):
        token = _ws_token(ws)
        if accounts.session(token) is None:
            await ws.close(code=4001)
            return
        offered = [
            p.strip() for p in ws.headers.get("sec-websocket-protocol", "").split(",")
        ]
        await ws.accept(subprotocol="fws.v1" if "fws.v1" in offered else None)
        import websockets

        scheme = "wss" if gw.scheme == "https" else "ws"
        url = f"{scheme}://{gw.netloc}{path}"
        key = settings.gateway_key()
        protocols = ["fws.v1", _ws_key_protocol(key)] if key else None
        try:
            async with websockets.connect(
                url, subprotocols=protocols, open_timeout=10, max_size=4 * 1024 * 1024
            ) as up:

                async def down():
                    async for msg in up:
                        if isinstance(msg, bytes):
                            await ws.send_bytes(msg)
                        else:
                            await ws.send_text(msg)

                async def upward():
                    while True:
                        m = await ws.receive()
                        if m["type"] == "websocket.disconnect":
                            return
                        if m.get("text") is not None:
                            await up.send(m["text"])

                async def watch():
                    # A sign-out, or a changed role or password, ends the
                    # session; end its live streams with it.
                    while accounts.alive(token):
                        await asyncio.sleep(2)

                tasks = [
                    asyncio.create_task(down()),
                    asyncio.create_task(upward()),
                    asyncio.create_task(watch()),
                ]
                _, pending = await asyncio.wait(
                    tasks, return_when=asyncio.FIRST_COMPLETED
                )
                for t in pending:
                    t.cancel()
        except (TimeoutError, OSError, WebSocketDisconnect) as e:
            log.info("stream %s ended: %s", path, e)
        except Exception as e:  # websockets' own closed/handshake errors
            log.info("stream %s ended: %s", path, e)
        with contextlib.suppress(Exception):
            await ws.close()

    @app.websocket("/ws/state")
    async def ws_state(ws: WebSocket):
        await relay(ws, "/ws/state")

    @app.websocket("/ws/events")
    async def ws_events(ws: WebSocket):
        await relay(ws, "/ws/events")

    return app
