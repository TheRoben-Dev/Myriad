"""Every number that decides how a model is loaded, in one place."""

# Context sizes to try, largest first. A longer context lets a model read more at once.
CONTEXTS = (32768, 16384, 8192, 4096)

# Share of layers on the GPU to try on computers with separate graphics memory.
GPU_SHARES = (1.0, 0.75, 0.5, 0.25, 0.0)

# Graphics memory left free, for the screen and for estimates that are slightly low.
GPU_MARGIN_MIB = 1024

# Memory left for the system and other apps when deciding if a model can ever fit.
SYSTEM_RESERVE_MIB = 6144

# Minutes without use before the model leaves memory. 0 means never.
IDLE_MINUTES_DEFAULT = 5

# After loading or use, ignore low-memory warnings for this long. Loading a model can cause
# a short warning itself, and unloading at once would only make it load again.
PRESSURE_GRACE_SECONDS = 30
# How many checks in a row must report low memory.
PRESSURE_CHECKS = 3

# Disk space that must stay free after a download.
DISK_MARGIN_BYTES = 2_000_000_000
