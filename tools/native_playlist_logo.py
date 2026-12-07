"""Build the playlist texture from the ReImagined mark and bundled launcher fonts."""
from pathlib import Path
import struct

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QImage, QPainter
from xdc_decode import tiled_offset

ROOT = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT = 512, 128


def build():
    app = QGuiApplication.instance() or QGuiApplication(["playlist-logo", "-platform", "offscreen"])
    image = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGBA8888)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
    mark = QImage(str(ROOT / "docs/images/logo-mark.png"))
    if mark.isNull():
        raise ValueError("Missing ReImagined logo mark")
    painter.drawImage(QRectF(1, 6, 187, 187 * mark.height() / mark.width()), mark)
    for label, font_file, size, baseline, color in (
        ("FESTIVAL", "SairaSemiCondensed-Bold.ttf", 34, 47, "#f4ebdd"),
        ("PLAYLIST", "Bitter-ExtraBold.ttf", 64, 108, "#f3dfbf"),
    ):
        font_id = QFontDatabase.addApplicationFont(str(ROOT / "launcher/forza_launcher/ui/fonts" / font_file))
        families = QFontDatabase.applicationFontFamilies(font_id)
        if not families:
            raise ValueError(f"Could not load playlist font {font_file}")
        family = families[0]
        font = QFont(family)
        font.setStyleName(QFontDatabase.styles(family)[0])
        font.setPixelSize(size)
        painter.setFont(font)
        painter.setPen(QColor(color))
        painter.drawText(QPointF(208, baseline), label)
    painter.end()
    rgba = image.constBits()
    pixels = bytearray(WIDTH * HEIGHT * 4)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            source = 4 * (y * WIDTH + x)
            r, g, b, a = rgba[source:source + 4]
            dest = tiled_offset(x, y, WIDTH)
            pixels[dest:dest + 4] = bytes((a, r, g, b))
    header = struct.pack(">13I", 3, 1, 0, 0, 0, 0xffff0000, 0xffff0000,
                         0x840000fe, 0xb2, (HEIGHT-1) << 13 | (WIDTH-1), 0xc14, 0, 0xa00)
    (ROOT / "tools/native_menu/icons/playlist_brand.xds").write_bytes(header + pixels)


if __name__ == "__main__":
    build()
