"""Downloads model files. Each one can pause, continue after a restart, and is verified.

A download is written to `<name>.part`. Only a file with the right size and checksum is
renamed to its real name, so an unfinished or damaged file can never be loaded.
"""

import errno
import hashlib
import logging
import shutil
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

import httpx

from ..config.memory import DISK_MARGIN_BYTES
from . import ModelError
from .catalog import CatalogModel

log = logging.getLogger("myriad.downloads")

CHUNK = 1024 * 1024
RETRIES = 5
TIMEOUT = httpx.Timeout(30, connect=15)


class _Stopped(Exception):
    pass


def check_disk(folder: Path, needed: int) -> None:
    free = shutil.disk_usage(folder).free
    if free < needed + DISK_MARGIN_BYTES:
        raise ModelError("no_space", needed=needed + DISK_MARGIN_BYTES, free=free)


def file_sha256(
    path: Path,
    progress: Callable[[int], None] = lambda _: None,
    stop: threading.Event | None = None,
) -> str:
    digest, done = hashlib.sha256(), 0
    with path.open("rb") as file:
        while data := file.read(8 * CHUNK):
            if stop and stop.is_set():
                raise _Stopped
            digest.update(data)
            done += len(data)
            progress(done)
    return digest.hexdigest()


class Download:
    """One running download. `on_finished` runs only after the file is verified."""

    def __init__(
        self,
        model: CatalogModel,
        folder: Path,
        on_finished: Callable[[CatalogModel, Path], None],
        *,
        url: str | None = None,
        retry_wait: float = 2,
    ):
        self.model = model
        self.path = folder / model.filename
        self.part = part_path(folder, model)
        self.url = url or model.url
        self.state = "downloading"
        self.error: ModelError | None = None
        self.done = self.part.stat().st_size if self.part.exists() else 0
        self._on_finished = on_finished
        self._retry_wait = retry_wait
        self._stop = threading.Event()
        self._speeds: deque[tuple[float, int]] = deque(maxlen=50)
        self._thread = threading.Thread(target=self._run, daemon=True, name="download")

    def start(self) -> None:
        self._thread.start()

    def stop(self, timeout: float = 20) -> bool:
        """Stops and keeps the partial file. False if the file was already finished."""
        self._stop.set()
        self._thread.join(timeout)
        return self.state != "finished"

    def speed(self) -> float | None:
        """Bytes per second over the last few seconds."""
        samples = list(self._speeds)
        if self.state != "downloading" or len(samples) < 2:
            return None
        (t0, b0), (t1, b1) = samples[0], samples[-1]
        # Counting up to now makes a stalled download show as slow, not as its last speed.
        return (b1 - b0) / max(time.monotonic() - t0, 0.001) if t1 > t0 else None

    def _run(self) -> None:
        try:
            if self.path.exists():
                self._adopt()
            else:
                self._fetch_all()
                self._verify()
                self.part.replace(self.path)
            self._on_finished(self.model, self.path)
            self.state = "finished"
        except _Stopped:
            self.state = "paused"
        except ModelError as error:
            self._fail(error)
        except OSError as error:
            full = error.errno in (errno.ENOSPC, errno.EDQUOT)
            self._fail(ModelError("disk_full" if full else "disk_error", str(error)))
        except Exception as error:
            log.exception("Download failed")
            self._fail(ModelError("download_failed", str(error)))

    def _fail(self, error: ModelError) -> None:
        log.warning("Download of %s failed: %s %s", self.model.id, error.code, error.detail)
        self.error = error
        self.state = "error"

    def _fetch_all(self) -> None:
        failures = 0
        while self.done != self.model.size:
            before = self.done
            try:
                self._fetch_once()
            except (httpx.TransportError, httpx.HTTPStatusError) as error:
                status = getattr(getattr(error, "response", None), "status_code", None)
                if status and status < 500 and status not in (408, 429):
                    raise ModelError("source_refused", f"the server answered {status}") from error
                failures = 1 if self.done > before else failures + 1
                if failures > RETRIES:
                    raise ModelError("network", str(error) or type(error).__name__) from error
                log.info("Connection lost (%s), trying again", type(error).__name__)
                self._speeds.clear()
                if self._stop.wait(self._retry_wait * 2 ** (failures - 1)):
                    raise _Stopped from None

    def _fetch_once(self) -> None:
        if self.done > self.model.size:
            self.part.unlink()
            self.done = 0
        check_disk(self.part.parent, self.model.size - self.done)
        headers = {"Accept-Encoding": "identity"}
        if self.done:
            headers["Range"] = f"bytes={self.done}-"
        with httpx.stream(
            "GET", self.url, headers=headers, timeout=TIMEOUT, follow_redirects=True
        ) as response:
            response.raise_for_status()
            resumed = response.status_code == 206
            if resumed:
                expected = f"bytes {self.done}-{self.model.size - 1}/{self.model.size}"
                if response.headers.get("content-range") != expected:
                    raise ModelError("wrong_file", "the server sent a different part of the file")
            else:
                self.done = 0  # The server cannot continue, so start again.
            with self.part.open("ab" if resumed else "wb") as file:
                for data in response.iter_bytes(CHUNK):
                    if self._stop.is_set():
                        raise _Stopped
                    if self.done + len(data) > self.model.size:
                        file.truncate(0)
                        self.done = 0
                        raise ModelError("wrong_file", "the file is larger than expected")
                    file.write(data)
                    self.done += len(data)
                    self._speeds.append((time.monotonic(), self.done))
        if self.done < self.model.size:
            raise httpx.ReadError("the connection closed early")

    def _correct(self, path: Path) -> bool:
        self.state = "verifying"
        self.done = 0

        def progress(done: int) -> None:
            self.done = done

        size_matches = path.stat().st_size == self.model.size
        return size_matches and file_sha256(path, progress, self._stop) == self.model.sha256

    def _adopt(self) -> None:
        """Uses a file that is already there. A different file is left alone, never replaced."""
        if not self._correct(self.path):
            raise ModelError("name_taken", str(self.path))

    def _verify(self) -> None:
        if not self._correct(self.part):
            self.part.unlink(missing_ok=True)
            self.done = 0
            raise ModelError("checksum", "the file was damaged or changed, and has been removed")


def part_path(folder: Path, model: CatalogModel) -> Path:
    return folder / f"{model.filename}.part"
