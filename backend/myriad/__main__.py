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

import numpy as np
import uvicorn

from .api.app import create_app
from .db import Database, DatabaseTooNew
from .db.files import FileStore
from .db.plans import PlanStore
from .db.store import Store
from .files import reading
from .files.shelf import Shelf
from .forecast.methods import lightgbm
from .hardware import detect
from .inference.llama import LlamaBackend
from .inference.runtime import Runtime
from .lifecycle import AlreadyRunning, RunRecord
from .live.base import connectors
from .live.gateway import Live
from .models.catalog import load_catalog
from .models.library import Library
from .planning.planner import Planner
from .planning.rates import listed_rates
from .planning.sources import statistics
from .planning.watching import Watcher
from .region import local_country, local_currency

SHUTDOWN_SECONDS = 8

log = logging.getLogger("myriad")


def announce(message: dict) -> None:
    print(json.dumps(message), flush=True)


def main() -> int:
    if sys.argv[1:2] == ["read-file"]:
        return reading.main(sys.argv[2:])
    if sys.argv[1:2] == ["sources"]:
        # The build compares this with the code, because a packaged app can lack a part of it.
        names = [
            *sorted(connectors()),
            f"rates:{len(listed_rates())}",
            f"statistics:{len(statistics())}",
            # Runs it, because its library is a file of its own that a package can miss.
            f"lightgbm:{len(lightgbm(np.arange(40.0) % 7, 3, 7))}",
        ]
        print(" ".join(names), flush=True)
        return 0
    parser = argparse.ArgumentParser(prog="myriad-backend")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--engine-dir", type=Path, required=True)
    parser.add_argument("--dev", action="store_true", help="also accept the Vite dev server")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)  # It logs every request.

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

    runtime = library = planner = shelf = watcher = None
    try:
        db = Database(args.data_dir / "myriad.db")
        db.migrate()
        store, catalog = Store(db), load_catalog()
        library = Library(store, catalog, args.data_dir / "models")
        engine = LlamaBackend(args.engine_dir, record.add_child, record.remove_child)

        def unified_memory() -> bool:
            gpu = detect(args.data_dir).gpu
            return bool(gpu and gpu.unified_memory)

        runtime = Runtime(
            engine,
            library,
            catalog,
            unified=unified_memory,
            idle_seconds=lambda: store.settings().idle_minutes * 60,
        )
        shelf = Shelf(
            FileStore(db),
            args.data_dir / "files",
            on_start=record.add_child,
            on_stop=record.remove_child,
        )
        live = Live(db, store.settings)
        planner = Planner(
            PlanStore(db),
            runtime,
            shelf,
            live,
            currency=local_currency,
            country=local_country,
            learn=lambda: store.settings().learn,
            forecaster=library.forecaster,
        )
        watcher = Watcher(db, planner)
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        app = create_app(
            db,
            token,
            f"127.0.0.1:{port}",
            library,
            runtime,
            planner,
            shelf,
            watcher,
            dev=args.dev,
            leftovers_stopped=leftovers,
        )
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
        watcher.start()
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
        if watcher:
            watcher.close()
        if planner:
            planner.close()
        if shelf:
            shelf.close()
        if runtime:
            runtime.close()
        if library:
            library.stop_all()
        record.release()


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    # The stdin reader thread may still hold a lock that normal interpreter exit waits for.
    os._exit(code)
