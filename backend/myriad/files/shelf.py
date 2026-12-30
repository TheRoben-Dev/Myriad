"""The files of each goal: adding, reading in the background, and removing."""

import hashlib
import json
import logging
import queue
import shutil
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from ..config.files import FILE_SIZE_MAX, FILES_MAX, READ_SECONDS
from ..db.files import FileStore, StoredFile
from ..models import ModelError
from .reading import KINDS

log = logging.getLogger("myriad.files")


def reader_command() -> list[str]:
    """The packaged backend is one program, so it starts itself again with another job."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "read-file"]
    return [sys.executable, "-m", "myriad", "read-file"]


class Shelf:
    def __init__(
        self,
        store: FileStore,
        folder: Path,
        *,
        on_start: Callable[[int], None] = lambda pid: None,
        on_stop: Callable[[int], None] = lambda pid: None,
    ):
        self.store, self.folder = store, folder
        self._on_start, self._on_stop = on_start, on_stop
        self._waiting: queue.Queue[tuple[str, str, Path] | None] = queue.Queue()
        self._process: subprocess.Popen | None = None
        self._reading: str | None = None
        self._closed = False
        store.interrupted()
        threading.Thread(target=self._work, daemon=True, name="files").start()

    def folder_of(self, project_id: str, file_id: str = "") -> Path:
        return self.folder / project_id / file_id

    def add(self, project_id: str, path: Path) -> StoredFile:
        """Checks the file now and reads it in the background."""
        try:
            if not path.is_absolute() or not path.is_file():
                raise ModelError("file_missing", path.name)
            if path.suffix.lower() not in KINDS:
                raise ModelError("file_kind", path.name)
            about = path.stat()
            if about.st_size > FILE_SIZE_MAX:
                raise ModelError("file_too_large", path.name)
            with path.open("rb") as file:
                digest = hashlib.file_digest(file, "sha256").hexdigest()
        except OSError as error:
            raise ModelError("file_unreadable", path.name) from error
        if len(self.store.files(project_id)) >= FILES_MAX:
            raise ModelError("too_many_files", path.name)
        file = StoredFile(
            id=uuid.uuid4().hex,
            name=path.name,
            size=about.st_size,
            changed_at=datetime.fromtimestamp(about.st_mtime, UTC).isoformat(),
            added_at="",
            status="reading",
        )
        if not self.store.add(project_id, file, digest):
            raise ModelError("file_added_already", path.name)
        self._waiting.put((project_id, file.id, path))
        return file

    def remove(self, project_id: str, file_id: str) -> bool:
        if not self.store.remove(project_id, file_id):
            return False
        if self._reading == file_id:
            self._stop()
        shutil.rmtree(self.folder_of(project_id, file_id), ignore_errors=True)
        return True

    def forget(self, project_id: str) -> None:
        """Removes the copies of a deleted goal. Its rows are gone already."""
        shutil.rmtree(self.folder_of(project_id), ignore_errors=True)

    def _work(self) -> None:
        while (job := self._waiting.get()) and not self._closed:
            project_id, file_id, path = job
            out = self.folder_of(project_id, file_id)
            try:
                if any(f.id == file_id for f in self.store.files(project_id)):
                    self._reading = file_id
                    self.store.finish(file_id, self._read(path, out))
            except Exception as error:  # noqa: BLE001 - one bad file must not stop the rest
                log.error("Reading a file failed: %s", type(error).__name__)
                self.store.finish(file_id, {"error": "file_broken"})
            finally:
                self._reading = None
                # Removed while it was being read, or nothing worth keeping in the folder.
                if not (out / "tables.duckdb").exists() or not any(
                    f.id == file_id and f.status == "ready" for f in self.store.files(project_id)
                ):
                    shutil.rmtree(out, ignore_errors=True)

    def _read(self, path: Path, out: Path) -> dict:
        out.mkdir(parents=True, exist_ok=True)
        # Its messages can quote the file, so they are not kept.
        self._process = subprocess.Popen(
            [*reader_command(), str(path), str(out)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        pid = self._process.pid
        self._on_start(pid)
        try:
            self._process.wait(READ_SECONDS)
        except subprocess.TimeoutExpired:
            self._stop()
            return {"error": "file_too_slow"}
        finally:
            self._on_stop(pid)
        result = out / "content.json"
        if self._process.returncode != 0 or not result.exists():
            return {"error": "file_broken"}
        content = json.loads(result.read_text(encoding="utf-8"))
        result.unlink()
        return content

    def _stop(self) -> None:
        process = self._process
        if process and process.poll() is None:
            process.kill()
            process.wait()

    def close(self) -> None:
        self._closed = True
        self._waiting.put(None)
        self._stop()
