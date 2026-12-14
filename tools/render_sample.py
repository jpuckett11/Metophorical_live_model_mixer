# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""Paint a few strips of the desk straight to a PNG, without opening a win.

This is how the look was designed: change smth in nmc/skin.py, run this,
& open the pic.

    python tools/render_sample.py [out.png]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from nmc import skin  # noqa: E402
from nmc.skin import StripState  # noqa: E402

STRIPS = [
    StripState(1, "NEURON", "L14 N2087", "+6.2", value=0.62, level=0.71, peak=0.82, knob=0.55,
               grouped=True, group="A"),
    StripState(2, "NEURON", "L09 N0412", "-3.5", value=-0.35, level=0.34, peak=0.47, knob=0.30,
               solo=True, grouped=True, group="A"),
    StripState(3, "CONCEPT", "PIRATE", "+8.0", value=0.80, level=0.93, peak=0.97, knob=0.80,
               grouped=True, group="B"),
    StripState(4, "CONCEPT", "FORMAL", "0.0", value=0.0, level=0.12, peak=0.21, knob=0.50, mute=True),
    StripState(5, "LAYER", "LAYER 18", "x1.25", value=0.25, level=0.55, peak=0.63, knob=0.50,
               scale=("x2.0", "x1.5", "x1.0", "x0.5", "x0")),
]


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "samples/look.png")
    out.parent.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)  # noqa: F841  (fonts need it)
    dpr = 2.0
    w = skin.STRIP_W * len(STRIPS)
    h = skin.HEADER_H + skin.STRIP_H
    img = QImage(int(w * dpr), int(h * dpr), QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(dpr)
    img.fill(QColor(0, 0, 0))
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                     | QPainter.RenderHint.SmoothPixmapTransform)
    p.setClipRect(QRectF(0, 0, w, h))
    skin.paint_panel(p, QRectF(0, 0, skin.PANEL_W, skin.PANEL_H), only=QRectF(0, 0, w, h))
    skin.paint_header(p, QRectF(0, 0, w, skin.HEADER_H), "QWEN 2.5 · 7B")
    for i, st in enumerate(STRIPS):
        p.save()
        p.translate(i * skin.STRIP_W, skin.HEADER_H)
        skin.paint_strip(p, st)
        p.restore()
        if i:
            skin.paint_groove(p, i * skin.STRIP_W, skin.HEADER_H + 4, h - 4)
    p.end()
    img.save(str(out))
    print(out.resolve())


if __name__ == "__main__":
    main()
