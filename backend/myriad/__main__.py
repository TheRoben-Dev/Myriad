"""Backend entry point, started by the desktop shell.

The shell writes the access token as the first line on stdin and keeps the pipe open.
When the shell goes away for any reason, the pipe closes and the backend stops.
The first line on stdout is JSON: {"port": 12345} or {"error": "code", "detail": "..."}.
"""

import argparse
import json
import logging
import os
import socket
import sys
import threading
from pathlib import Path

import uvicorn

from .api.app import create_app
from .db import Database, DatabaseTooNew
from .lifecycle import AlreadyRunning, RunRecord

SHUTDOWN_SECONDS = 8

log = logging.getLogger("myriad")


def announce(message: dict) -> None:
    print(json.dumps(message), flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(prog="myriad-backend")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--dev", action="store_true", help="also accept the Vite dev server")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    token = sys.stdin.readline().strip()
    if len(token) < 32:
        announce({"error": "no_token", "detail": "The shell did not send an access token"})
        return 2

    args.data_dir.mkdir(parents=True, exist_ok=True)
    record = RunRecord(args.data_dir)
    try:
        leftovers = record.claim(os.getppid())
    except AlreadyRunning:
        announce({"error": "already_running", "detail": "Myriad is already open"})
        return 3

    try:
        db = Database(args.data_dir / "myriad.db")
        db.migrate()
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        app = create_app(db, token, f"127.0.0.1:{port}", dev=args.dev, leftovers_stopped=leftovers)
        # Access logs are off because request paths can contain private data later on.
        server = uvicorn.Server(
            uvicorn.Config(app, log_config=None, access_log=False, timeout_graceful_shutdown=2)
        )

        def stop_with_shell() -> None:
            sys.stdin.read()  # returns when the pipe closes
            log.info("The app closed, stopping")
            server.should_exit = True
            timer = threading.Timer(SHUTDOWN_SECONDS, os._exit, args=(1,))
            timer.daemon = True
            timer.start()

        threading.Thread(target=stop_with_shell, daemon=True).start()
        # The socket is listening before the shell learns the port.
        listener.listen(128)
        announce({"port": port})
        server.run(sockets=[listener])
        return 0
    except DatabaseTooNew as error:
        announce({"error": "database_too_new", "detail": str(error)})
        return 4
    except Exception as error:
        log.exception("The backend failed")
        announce({"error": "failed", "detail": str(error)})
        return 1
    finally:
        record.release()


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    # The stdin reader thread may still hold a lock that normal interpreter exit waits for.
    os._exit(code)
