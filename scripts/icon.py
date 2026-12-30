"""Draws the app icon: Core, the Myriad mascot. Usage: python3 icon.py out.png

Then, from app/: npx tauri icon out.png -o src-tauri/icons
"""

import struct
import sys
import zlib

SIZE, SAMPLES, CELL = 512, 3, 49
TILE, CUBE = (31, 41, 72), (190, 211, 255)
TOP, RIGHT, LEFT = 1.0, 0.68, 0.4
GAP = 0.05


def cell(a, b, tone, hole=None):
    """How bright the face is at (a, b), measured in cells. None means outside the face."""
    if not (0 <= a < 3 and 0 <= b < 3):
        return None
    inside = GAP < a % 1 < 1 - GAP and GAP < b % 1 < 1 - GAP
    return tone if inside and (int(a), int(b)) != hole else 0


def brightness(x, y):
    x, y = (x - 256) / CELL, (y - 256) / CELL + 3  # origin at the cube's far top corner
    top = cell(y + x / 1.7320508, y - x / 1.7320508, TOP)
    if top is not None:
        return top
    along = abs(x) / 0.8660254
    face = (RIGHT, (1, 1)) if x >= 0 else (LEFT, None)
    return cell(along, y - 3 + along / 2, *face) or 0


def pixel(px, py):
    qx, qy = max(abs(px - 255.5) - 116, 0), max(abs(py - 255.5) - 116, 0)
    tile = max(0.0, min(1.0, 90.5 - (qx * qx + qy * qy) ** 0.5))
    if not tile:
        return (0, 0, 0, 0)
    steps = [(i + 0.5) / SAMPLES for i in range(SAMPLES)]
    light = sum(brightness(px + i, py + j) for i in steps for j in steps) / SAMPLES**2
    return (*(round(a + (b - a) * light) for a, b in zip(TILE, CUBE)), round(255 * tile))


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


rows = b"".join(b"\0" + bytes(c for x in range(SIZE) for c in pixel(x, y)) for y in range(SIZE))
with open(sys.argv[1], "wb") as out:
    out.write(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )
