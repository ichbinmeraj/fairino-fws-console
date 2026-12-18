"""`fws-panel` -- run the robot panel, or manage its accounts.

    fws-panel serve   [--host 0.0.0.0] [--port 8100] [--gateway URL]
                      [--gateway-key-file PATH] [--db PATH]
    fws-panel adduser NAME --role operator|admin|engineer|viewer
    fws-panel passwd  NAME
    fws-panel users

Passwords are read from the terminal (or one line on stdin with
--password-stdin), never from the command line, so they stay out of the
shell history and the process list.
"""

from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys

from .users import ROLES, Accounts, UserError

DEFAULT_DB = os.environ.get("FWS_PANEL_DB", "/var/lib/fws-panel/panel.db")


def _password(args) -> str:
    if args.password_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("Password: ")
    if getpass.getpass("Again: ") != first:
        raise UserError("the two passwords differ")
    return first


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="fws-panel", description=__doc__.split("\n")[0])
    p.add_argument("--db", default=DEFAULT_DB, help="accounts database")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="run the panel")
    s.add_argument("--host", default=os.environ.get("FWS_PANEL_HOST", "0.0.0.0"))
    s.add_argument(
        "--port", type=int, default=int(os.environ.get("FWS_PANEL_PORT", "8100"))
    )
    s.add_argument(
        "--gateway",
        default=os.environ.get("FWS_PANEL_GATEWAY", "http://127.0.0.1:8000"),
    )
    s.add_argument(
        "--gateway-key-file",
        default=os.environ.get("FWS_PANEL_GATEWAY_KEY_FILE"),
        help="file holding the gateway API key the panel uses (keep it 0600)",
    )
    s.add_argument(
        "--camera-file",
        default=os.environ.get("FWS_PANEL_CAMERA_FILE"),
        help="JSON file describing the cell's PTZ camera (see fws_panel/camera.py)",
    )

    a = sub.add_parser("adduser", help="create an account")
    a.add_argument("name")
    a.add_argument("--role", required=True, choices=ROLES)
    a.add_argument("--password-stdin", action="store_true")

    w = sub.add_parser("passwd", help="set an account's password")
    w.add_argument("name")
    w.add_argument("--password-stdin", action="store_true")

    sub.add_parser("users", help="list accounts")

    d = sub.add_parser("deluser", help="delete an account")
    d.add_argument("name")

    args = p.parse_args(argv)
    try:
        if args.cmd == "serve":
            return _serve(args)
        acc = Accounts(args.db)
        if args.cmd == "adduser":
            acc.add(args.name, _password(args), args.role)
            print(f"added {args.name.lower()} ({args.role})")
        elif args.cmd == "passwd":
            acc.update(args.name, password=_password(args))
            print(f"password changed for {args.name}")
        elif args.cmd == "deluser":
            acc.delete(args.name)
            print(f"deleted {args.name}")
        else:
            for u in acc.list():
                print(f"{u['username']:<24} {u['role']}")
    except UserError as e:
        print(f"fws-panel: {e}", file=sys.stderr)
        return 2
    return 0


def _serve(args) -> int:
    import uvicorn

    from .app import Settings, create_app

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    settings = Settings(
        gateway=args.gateway,
        gateway_key_file=args.gateway_key_file,
        db=args.db,
        camera_file=args.camera_file,
    )
    if settings.gateway_key_file:
        settings.gateway_key()  # fail now, not on the first request
    app = create_app(settings)
    print(f"  panel            http://localhost:{args.port}/", flush=True)
    print(f"  gateway          {args.gateway}", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
