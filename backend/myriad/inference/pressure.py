"""Asks the system whether memory is running low."""

import ctypes
import sys

import psutil

_WARNING = 2  # macOS levels: 1 normal, 2 warning, 4 critical


def _mac_level() -> int | None:
    value, size = ctypes.c_int(), ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
    name = b"kern.memorystatus_vm_pressure_level"
    failed = ctypes.CDLL(None).sysctlbyname(name, ctypes.byref(value), ctypes.byref(size), None, 0)
    return None if failed else value.value


def memory_is_low() -> bool:
    if sys.platform == "darwin" and (level := _mac_level()) is not None:
        return level >= _WARNING
    memory = psutil.virtual_memory()
    return memory.available < memory.total * 0.05
