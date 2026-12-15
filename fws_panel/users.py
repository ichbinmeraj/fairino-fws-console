"""Panel user accounts and sign-in sessions.

The panel signs people in the way the other cell panels do (the ABB paint
panel and the FR5 panel): POST /api/login with a username and password
returns a bearer token and a role, and the role decides which tabs and which
robot requests the person gets.

Passwords are stored as salted PBKDF2-HMAC-SHA256. No account is created by
default: the first one is made on the robot's computer with
`fws-panel adduser`, so a fresh install never answers to a well-known
password.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

# The same order as the ABB panel: an engineer outranks an admin. A viewer
# only watches; it is the portal's read-only role.
ROLE_LEVELS = {"viewer": 0, "operator": 1, "admin": 2, "engineer": 3}
ROLES = tuple(ROLE_LEVELS)

PBKDF2_ITERATIONS = 200_000
MIN_PASSWORD = 8
SESSION_IDLE_S = 12 * 3600
USERNAME_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789._-")


class UserError(ValueError):
    """A request about accounts that cannot be done, with a reason to show."""


def hash_password(password: str, *, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iters, salt, digest = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        got = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt), int(iters)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got.hex(), digest)


def check_username(name: str) -> str:
    name = (name or "").strip().lower()
    if not (1 <= len(name) <= 32) or not set(name) <= USERNAME_CHARS:
        raise UserError(
            "username: 1-32 characters, letters, digits, dot, dash, underscore"
        )
    return name


def check_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise UserError(f"password: at least {MIN_PASSWORD} characters")
    if len(password) > 200:
        raise UserError("password: at most 200 characters")
    return password


def check_role(role: str) -> str:
    if role not in ROLE_LEVELS:
        raise UserError(f"role: one of {', '.join(ROLES)}")
    return role


@dataclass
class Session:
    username: str
    role: str
    last_seen: float


class Accounts:
    """Users in SQLite, sessions in memory (a restart signs everyone out)."""

    def __init__(self, db_path: Path | str):
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.db_path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS users ("
                " username TEXT PRIMARY KEY,"
                " password_hash TEXT NOT NULL,"
                " role TEXT NOT NULL,"
                " created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),"
                " updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')))"
            )
        self._sessions: dict[str, Session] = {}
        # A dummy hash so an unknown username costs the same time as a wrong
        # password: the response time must not reveal which names exist.
        self._dummy = hash_password(secrets.token_hex(8))

    # ---------------------------------------------------------- accounts

    def count(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def list(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT username, role, created_at, updated_at FROM users "
                "ORDER BY username"
            ).fetchall()
        return [
            dict(zip(("username", "role", "created_at", "updated_at"), r, strict=True))
            for r in rows
        ]

    def role_of(self, username: str) -> str | None:
        with self._lock:
            row = self._db.execute(
                "SELECT role FROM users WHERE username = ?", (username,)
            ).fetchone()
        return row[0] if row else None

    def _engineers(self) -> int:
        with self._lock:
            return self._db.execute(
                "SELECT COUNT(*) FROM users WHERE role = 'engineer'"
            ).fetchone()[0]

    def add(self, username: str, password: str, role: str) -> None:
        username = check_username(username)
        check_password(password)
        check_role(role)
        if self.role_of(username) is not None:
            raise UserError(f"user {username!r} already exists")
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?,?,?)",
                (username, hash_password(password), role),
            )

    def update(
        self, username: str, *, password: str | None = None, role: str | None = None
    ) -> None:
        current = self.role_of(username)
        if current is None:
            raise UserError(f"no user {username!r}")
        if role is not None:
            check_role(role)
            if current == "engineer" and role != "engineer" and self._engineers() <= 1:
                raise UserError("the last engineer cannot be demoted")
        if password is not None:
            check_password(password)
        with self._lock, self._db:
            if role is not None:
                self._db.execute(
                    "UPDATE users SET role = ?,"
                    " updated_at = datetime('now','localtime') WHERE username = ?",
                    (role, username),
                )
            if password is not None:
                self._db.execute(
                    "UPDATE users SET password_hash = ?,"
                    " updated_at = datetime('now','localtime') WHERE username = ?",
                    (hash_password(password), username),
                )
        # A changed role or password ends that person's open sessions.
        self.end_sessions(username)

    def delete(self, username: str) -> None:
        current = self.role_of(username)
        if current is None:
            raise UserError(f"no user {username!r}")
        if current == "engineer" and self._engineers() <= 1:
            raise UserError("the last engineer cannot be deleted")
        with self._lock, self._db:
            self._db.execute("DELETE FROM users WHERE username = ?", (username,))
        self.end_sessions(username)

    # ---------------------------------------------------------- sessions

    def login(self, username: str, password: str) -> tuple[str, str] | None:
        try:
            username = check_username(username)
        except UserError:
            verify_password(password or "", self._dummy)
            return None
        with self._lock:
            row = self._db.execute(
                "SELECT password_hash, role FROM users WHERE username = ?", (username,)
            ).fetchone()
        if row is None:
            verify_password(password or "", self._dummy)
            return None
        if not verify_password(password or "", row[0]):
            return None
        token = secrets.token_hex(32)
        with self._lock:
            self._sessions[token] = Session(username, row[1], time.monotonic())
        return token, row[1]

    def session(self, token: str | None) -> Session | None:
        if not token:
            return None
        with self._lock:
            s = self._sessions.get(token)
            if s is None:
                return None
            now = time.monotonic()
            if now - s.last_seen > SESSION_IDLE_S:
                self._sessions.pop(token, None)
                return None
            s.last_seen = now
            return s

    def alive(self, token: str | None) -> bool:
        """Whether a session still exists, without counting as activity."""
        with self._lock:
            return bool(token) and token in self._sessions

    def logout(self, token: str | None) -> None:
        if token:
            with self._lock:
                self._sessions.pop(token, None)

    def end_sessions(self, username: str) -> None:
        with self._lock:
            for t in [t for t, s in self._sessions.items() if s.username == username]:
                self._sessions.pop(t, None)


class LoginThrottle:
    """Slow down password guessing: five misses lock one name out briefly.

    Keyed by username and client address together. Behind the portal's relay
    every person arrives from the same address, so a key of the address
    alone would let one person's typos lock everyone out.
    """

    def __init__(self, limit: int = 5, lock_s: float = 30.0):
        self.limit = limit
        self.lock_s = lock_s
        self._fails: dict[str, tuple[int, float]] = {}

    def blocked(self, client: str) -> float:
        n, until = self._fails.get(client, (0, 0.0))
        left = until - time.monotonic()
        return left if n >= self.limit and left > 0 else 0.0

    def failed(self, client: str) -> None:
        if len(self._fails) > 10_000:  # keep a flood of names from growing it
            now = time.monotonic()
            self._fails = {k: v for k, v in self._fails.items() if v[1] > now}
        n, until = self._fails.get(client, (0, 0.0))
        if n >= self.limit and until <= time.monotonic():
            n = 0
        n += 1
        self._fails[client] = (n, time.monotonic() + self.lock_s)

    def passed(self, client: str) -> None:
        self._fails.pop(client, None)
