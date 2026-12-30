import json
import os
import stat
import struct
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from myriad.db import Database
from myriad.db.store import Store
from myriad.live.net import Response
from myriad.models import ModelError


def write_gguf(path: Path, *, name="Tiny", layers=10, context=65536, extra=(), pad=0) -> Path:
    def text(value: str) -> bytes:
        return struct.pack("<Q", len(value.encode())) + value.encode()

    fields = [
        text("general.architecture") + struct.pack("<I", 8) + text("test"),
        # A list in the middle, to check that lists are skipped correctly.
        text("tokenizer.tokens") + struct.pack("<IIQ", 9, 8, 2) + text("a") + text("å"),
        text("tokenizer.scores") + struct.pack("<IIQ", 9, 6, 3) + b"\0" * 12,
        text("general.name") + struct.pack("<I", 8) + text(name),
        text("test.block_count") + struct.pack("<II", 4, layers),
        text("test.context_length") + struct.pack("<II", 4, context),
        *(text(k) + struct.pack("<I", 8) + text(v) for k, v in extra),
    ]
    head = b"GGUF" + struct.pack("<IQQ", 3, 0, len(fields))
    path.write_bytes(head + b"".join(fields) + os.urandom(pad))
    return path


def wait_for(check, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.01)
    raise AssertionError("timed out")


class FakeEngine:
    """Stands in for the llama.cpp programs. `configure` changes how they behave."""

    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir()
        source = (Path(__file__).parent / "fake_engine.py").read_text()
        for name in ("llama-server", "llama-fit-params"):
            program = folder / name
            program.write_text(f"#!{sys.executable}\n{source}")
            program.chmod(program.stat().st_mode | stat.S_IXUSR)
        self.configure()

    def configure(self, **values):
        (self.folder / "config.json").write_text(json.dumps(values))

    def starts(self) -> list[dict]:
        log = self.folder / "starts.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


class FakeKeys:
    def __init__(self):
        self.saved = {}

    def get(self, name):
        return self.saved.get(name)

    def set(self, name, key):
        self.saved[name] = key

    def remove(self, name):
        self.saved.pop(name, None)


class FakeWeb:
    """Stands in for the internet. `pages` maps the start of an address to what it answers: a body, a
    (status, body) or the code of a problem. Everything that is sent is kept in `sent`."""

    def __init__(self):
        self.pages = {}
        self.sent = []

    def get(self, url, headers=None, *, allowed=None):
        self.sent.append((url, headers or {}, allowed))
        found = next((p for start, p in self.pages.items() if url.startswith(start)), None)
        if found is None:
            raise ModelError("site_unreachable")
        if isinstance(found, str) and " " not in found:
            raise ModelError(found)
        status, body = found if isinstance(found, tuple) else (200, found)
        kind = "text/html" if "<html" in body else "application/json"
        return Response(url, status, kind, body.encode())


@pytest.fixture
def fake_engine(tmp_path):
    return FakeEngine(tmp_path / "engine")


@pytest.fixture
def store(tmp_path):
    db = Database(tmp_path / "myriad.db")
    db.migrate()
    return Store(db)


@pytest.fixture(autouse=True)
def same_memory_everywhere(monkeypatch):
    """What fits must not depend on the computer that runs the tests."""
    gib = 1024**3
    memory = SimpleNamespace(total=32 * gib, available=24 * gib, used=8 * gib, percent=25.0)
    monkeypatch.setattr(psutil, "virtual_memory", lambda: memory)
