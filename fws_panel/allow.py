"""Which gateway requests the panel passes on, and for which role.

The panel holds the gateway key itself and forwards only the requests a cell
panel needs to run and set up the robot's tasks. Everything else the gateway
offers is a development tool and stays in the console: uploading or deleting
Lua programs, the controller's file system, raw SDK calls, firmware,
backups, safety limits and the workflow policy. A request that matches no
rule here is refused before it reaches the gateway, whatever the browser
sends.

Roles go up in the ABB panel's order: viewer < operator < admin < engineer.
A rule names the lowest role that may use it. Stopping is open to every
signed-in person, because stop is always allowed and needs no control lease.
"""

from __future__ import annotations

import re

from .users import ROLE_LEVELS

SETUP = "admin"  # admin and engineer set the cell up, as on the ABB panel

_NAME = r"[^/]+"
_N = r"\d+"

# (methods, path under /api/v1, lowest role)
RULES: list[tuple[str, str, str]] = [
    # -- stop: always allowed
    ("POST", r"/execution/stop", "viewer"),
    ("POST", r"/motion/stop", "viewer"),
    # -- reading the robot and the cell
    (
        "GET",
        r"/(state|robot|cell|capabilities|system/health|alarms/summary"
        r"|errors|errors/codes|events|execution|control)",
        "viewer",
    ),
    # The controller fault table: what a main/sub pair means and what to do.
    ("GET", rf"/errors/faults(/{_N}/{_N})?", "viewer"),
    ("GET", r"/robot/(mode|speed|limits|frames/active)", "viewer"),
    (
        "GET",
        rf"/sanding/(readiness|hardware|disc|force|sander|recipes)"
        rf"(/{_NAME})?",
        "viewer",
    ),
    ("GET", r"/(sensors/force|force/(config|payload|strategies))", "viewer"),
    ("GET", rf"/frames/(tool|work)(/{_N})?", "viewer"),
    (
        "GET",
        rf"/io/signals|/io/(digital|analog)/(inputs|outputs)/{_N}"
        rf"|/io/tool/digital/inputs/{_N}",
        "viewer",
    ),
    ("GET", rf"/signals(/{_NAME})?", "viewer"),
    ("GET", rf"/poses(/{_NAME}(/usage)?)?", "viewer"),
    ("GET", rf"/sequences(/{_NAME})?", "viewer"),
    ("GET", rf"/handguide|/handguide/recordings(/{_NAME})?", "viewer"),
    ("GET", rf"/points/tables(/{_NAME})?", "viewer"),
    ("GET", r"/workflow/policy", "viewer"),
    ("GET", r"/programs", "viewer"),
    ("GET", rf"/release/programs/{_NAME}(/{_NAME})?", "viewer"),
    # -- running the cell's tasks
    ("POST|DELETE", r"/control", "operator"),
    ("POST", r"/control/heartbeat", "operator"),
    ("POST", r"/execution/(run|pause|resume)", "operator"),
    ("POST", r"/errors/reset", "operator"),
    ("POST", r"/sanding/sander/(on|off)", "operator"),
    ("POST", rf"/programs/{_NAME}/(select|load)", "operator"),
    # -- setting the cell up (admin and engineer)
    ("GET", rf"/programs/{_NAME}", SETUP),
    ("POST", rf"/programs/{_NAME}/validate", SETUP),
    ("POST", r"/robot/enable", SETUP),
    ("PUT", r"/robot/(mode|speed)", SETUP),
    ("POST", r"/motion/jog(/linear)?", SETUP),
    ("POST", r"/teach/(goto|return-home|stepped)", SETUP),
    ("PUT", rf"/frames/(tool|work)/{_N}", SETUP),
    ("POST", r"/force/(activate|zero)", SETUP),
    ("PUT", r"/force/(config|payload)", SETUP),
    ("PUT", r"/sanding/(disc|force|hardware|sander)", SETUP),
    ("POST", r"/sanding/recipes", SETUP),
    ("PUT|DELETE", rf"/sanding/recipes/{_NAME}", SETUP),
    ("PUT", rf"/io/(digital|analog)/outputs/{_N}|/io/signals", SETUP),
    ("PUT|DELETE", rf"/signals/{_NAME}", SETUP),
    ("POST", rf"/poses/program|/poses/{_NAME}/capture", SETUP),
    ("PUT|DELETE", rf"/poses/{_NAME}", SETUP),
    ("PUT|DELETE", rf"/sequences/{_NAME}", SETUP),
    ("POST", rf"/sequences/{_NAME}/program", SETUP),
    ("POST", r"/handguide/(enter|exit|points)", SETUP),
    ("POST", rf"/handguide/recordings(/finish|/{_NAME}/replay)?", SETUP),
    ("DELETE", rf"/handguide/recordings/{_NAME}", SETUP),
    ("PUT", rf"/points/tables/{_NAME}", SETUP),
    ("POST", rf"/points/tables/{_NAME}/switch", SETUP),
    ("PUT|POST", rf"/release/programs/{_NAME}(/{_NAME})?", SETUP),
    ("POST", r"/capabilities/refresh", SETUP),
]

_COMPILED = [
    (frozenset(m.split("|")), re.compile(rf"(?:{p})"), ROLE_LEVELS[r])
    for m, p, r in RULES
]

PREFIX = "/api/v1"


def lowest_role_level(method: str, path: str) -> int | None:
    """The lowest role level that may send this request, or None if no one may.

    `path` is the raw request path (still percent-encoded), with no query.
    A path that tries to climb out of its segment is refused outright.
    """
    if not path.startswith(PREFIX + "/"):
        return None
    rest = path[len(PREFIX) :]
    low = rest.lower()
    if (
        "//" in rest
        or "/." in rest
        or "%2f" in low
        or "%5c" in low
        or "%2e" in low
        or "\\" in rest
    ):
        return None
    best = None
    for methods, rx, level in _COMPILED:
        if method in methods and rx.fullmatch(rest):
            best = level if best is None else min(best, level)
    return best


def allowed(method: str, path: str, role: str) -> bool:
    need = lowest_role_level(method, path)
    return need is not None and ROLE_LEVELS.get(role, -1) >= need
