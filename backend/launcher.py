"""Entry point for the packaged backend. PyInstaller needs a plain script."""

import os
import sys


def own_libraries_only() -> None:
    """On Linux the packed app points the system at its own libraries. The engine and the system's
    programs that it starts would then get the wrong ones, so they see what was set before."""
    if not getattr(sys, "frozen", False) or not sys.platform.startswith("linux"):
        return
    before = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    if before:
        os.environ["LD_LIBRARY_PATH"] = before
    else:
        os.environ.pop("LD_LIBRARY_PATH", None)


if __name__ == "__main__":
    own_libraries_only()
    from myriad.__main__ import main

    os._exit(main())
