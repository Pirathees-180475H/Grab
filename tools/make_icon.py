"""Render assets/app.svg into assets/app.ico (16-256 px) for the .exe icon.

Run by build.bat; you don't normally need to run it yourself.
"""
from __future__ import annotations

import os
import struct
import sys

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SVG = os.path.join(ROOT, "assets", "app.svg")
ICO = os.path.join(ROOT, "assets", "app.ico")
SIZES = [16, 24, 32, 48, 64, 128, 256]


def render_png(renderer: QSvgRenderer, size: int) -> bytes:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(data)


def main() -> int:
    _app = QGuiApplication(sys.argv)  # noqa: F841 - Qt needs an app object for painting
    renderer = QSvgRenderer(SVG)
    images = [render_png(renderer, s) for s in SIZES]

    # ICO file = header + one directory entry per image + PNG blobs.
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, png in zip(SIZES, images):
        dim = 0 if size >= 256 else size          # 0 means 256 in the ICO format
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset)
        blobs += png
        offset += len(png)
    with open(ICO, "wb") as fh:
        fh.write(header + entries + blobs)
    print(f"Wrote {ICO}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
