"""Hardware detection. A value that cannot be read is None, never a guess."""

import json
import platform
import subprocess
from functools import lru_cache
from pathlib import Path

import psutil
from pydantic import BaseModel


class Gpu(BaseModel):
    name: str
    cores: int | None = None
    backend: str | None = None
    unified_memory: bool = False


class Hardware(BaseModel):
    os: str
    os_version: str
    arch: str
    cpu: str | None
    cpu_cores: int | None
    memory_total: int
    memory_available: int
    gpu: Gpu | None
    disk_total: int
    disk_free: int


def _run(*command: str) -> str | None:
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=15, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None


def parse_mac_gpu(profile: str | None, arch: str) -> Gpu | None:
    """Read the output of `system_profiler SPDisplaysDataType -json`."""
    try:
        for entry in json.loads(profile or "{}").get("SPDisplaysDataType", []):
            name = entry.get("sppci_model")
            if not name:
                continue
            cores = str(entry.get("sppci_cores", ""))
            return Gpu(
                name=name,
                cores=int(cores) if cores.isdigit() else None,
                backend="Metal" if arch == "arm64" else None,
                unified_memory=arch == "arm64",
            )
    except (ValueError, AttributeError):
        pass
    return None


@lru_cache(maxsize=1)
def _static() -> dict:
    """Facts that cannot change while the app runs."""
    system, arch = platform.system(), platform.machine()
    facts = {
        "os": system,
        "os_version": platform.release(),
        "arch": arch,
        "cpu": None,
        "cpu_cores": psutil.cpu_count(logical=False),
        "gpu": None,
    }
    if system == "Darwin":
        facts["os"] = "macOS"
        facts["os_version"] = _run("/usr/bin/sw_vers", "-productVersion") or platform.mac_ver()[0]
        facts["cpu"] = _run("/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string")
        profile = _run("/usr/sbin/system_profiler", "SPDisplaysDataType", "-json")
        facts["gpu"] = parse_mac_gpu(profile, arch)
    return facts


def detect(storage: Path) -> Hardware:
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage(str(storage))
    return Hardware(
        **_static(),
        memory_total=memory.total,
        memory_available=memory.available,
        disk_total=disk.total,
        disk_free=disk.free,
    )
