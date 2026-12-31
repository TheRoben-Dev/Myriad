"""Hardware detection. A value that cannot be read is None, never a guess."""

import json
import platform
import re
import shlex
import subprocess
from contextlib import suppress
from ctypes.util import find_library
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


# The makers of graphics cards, as the Linux kernel numbers them.
_MAKERS = {"0x10de": "NVIDIA", "0x1002": "AMD", "0x8086": "Intel"}


def parse_linux_gpu(listing: str | None, cards: list[str], vulkan: bool) -> Gpu | None:
    """Reads the output of `lspci -mm`. `cards` are the makers of the cards that the kernel drives."""
    found = []
    for line in (listing or "").splitlines():
        parts = shlex.split(line)
        if len(parts) > 3 and parts[1].startswith(("VGA", "3D", "Display")):
            maker = next((m for m in _MAKERS.values() if m.lower() in parts[2].lower()), None)
            # `AD104 [GeForce RTX 4070]` is known by the name in brackets.
            name = re.sub(r".*\[(.+)\].*", r"\1", parts[3])
            found.append((maker, f"{maker} {name}" if maker else name))
    found = found or [(m, m) for card in cards if (m := _MAKERS.get(card))]
    if not found:
        return None
    # A laptop often has one in the processor too. The separate one does the work.
    order = ["NVIDIA", "AMD", "Intel", None]
    maker, name = min(found, key=lambda f: order.index(f[0]))
    return Gpu(name=name, backend="Vulkan" if vulkan and maker else None)


def _linux_gpu() -> Gpu | None:
    cards = []
    for path in sorted(Path("/sys/class/drm").glob("card[0-9]*/device/vendor")):
        with suppress(OSError):
            cards.append(path.read_text().strip())
    return parse_linux_gpu(_run("lspci", "-mm"), cards, bool(find_library("vulkan")))


def _linux_text(path: str, name: str) -> str | None:
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return None
    found = re.search(rf"^{name}\s*[:=]\s*\"?(.*?)\"?\s*$", text, re.MULTILINE)
    return found[1] if found else None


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
    elif system == "Linux":
        facts["os"] = _linux_text("/etc/os-release", "NAME") or system
        facts["os_version"] = _linux_text("/etc/os-release", "VERSION_ID") or platform.release()
        facts["cpu"] = _linux_text("/proc/cpuinfo", "model name")
        facts["gpu"] = _linux_gpu()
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
