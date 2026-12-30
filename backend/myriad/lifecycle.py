"""Process ownership: one running backend per data folder, and no orphans.

While running, the backend keeps a record of itself, the app that started it and
every child process. If a crash leaves something behind, the next launch reads the
record and stops it. A process id alone is not proof, because the system reuses ids,
so the start time must match too.
"""

import json
import logging
import os
from pathlib import Path

import psutil

log = logging.getLogger("myriad.lifecycle")


class AlreadyRunning(Exception):
    pass


def identify(pid: int) -> dict | None:
    try:
        return {"pid": pid, "started": psutil.Process(pid).create_time()}
    except psutil.Error:
        return None


def find(record: dict | None) -> psutil.Process | None:
    """The live process this record describes, or None."""
    try:
        process = psutil.Process(record["pid"])
        if abs(process.create_time() - record["started"]) > 0.01:
            return None
        return None if process.status() == psutil.STATUS_ZOMBIE else process
    except (psutil.Error, KeyError, TypeError, ValueError):
        return None


def stop(processes: list[psutil.Process], timeout: float = 5) -> None:
    for process in processes:
        try:
            process.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(processes, timeout=timeout)
    for process in alive:
        try:
            process.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(alive, timeout=timeout)


class RunRecord:
    def __init__(self, data_dir: Path):
        self.path = data_dir / "running.json"
        self.children: list[dict] = []

    def claim(self, owner_pid: int) -> int:
        """Stop leftovers from an earlier run, then record this one.

        Returns how many leftover processes were stopped.
        """
        previous = self._read()
        leftovers = [previous.get("backend"), *(previous.get("children") or [])]
        processes = [p for p in map(find, leftovers) if p and p.pid != os.getpid()]
        if find(previous.get("owner")) and find(previous.get("backend")):
            raise AlreadyRunning
        if processes:
            log.warning("Stopping %d leftover process(es)", len(processes))
            stop(processes)
        self.owner = identify(owner_pid)
        self._write()
        return len(processes)

    def add_child(self, pid: int) -> None:
        if record := identify(pid):
            self.children.append(record)
            self._write()

    def remove_child(self, pid: int) -> None:
        self.children = [c for c in self.children if c["pid"] != pid]
        self._write()

    def release(self) -> None:
        stop([p for p in map(find, self.children) if p])
        self.path.unlink(missing_ok=True)

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self) -> None:
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(
                {
                    "backend": identify(os.getpid()),
                    "owner": self.owner,
                    "children": self.children,
                }
            )
        )
        temporary.replace(self.path)
