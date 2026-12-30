"""Entry point for the packaged backend. PyInstaller needs a plain script."""

import os

from myriad.__main__ import main

if __name__ == "__main__":
    os._exit(main())
