# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""The skin: every control on the desk is drawn here, by hand, w/ Qt's painter.

Nothing in this file is a photo or an image file. Each knob, fdr cap, screw
& LED is built from gradients, lines & shadows, so it looks like hardware
and looks identical on Windows & Linux.

Sizes are in "desk pixels": the desk is designed 862 high & scaled to fit the
win. The expensive effects (soft shadows, LED glow, metal grain) are worked
out once w/ numpy, kept as small images, & reused, so redrawing stays cheap.

This file only knows how things look. How they behave is in strip.py & master.py.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)

## palette ##
# every color in 1 place. change em here & the whole desk follows
# Obsidian Watch Group: near-black with a violet cast, violet & magenta
# accents, lavender-white lettering
PANEL_TOP = QColor("#0e0916")
PANEL_BOT = QColor("#050309")
VIOLET = QColor("#a855f7")
VIOLET_LT = QColor("#c99bff")
VIOLET_DK = QColor("#7e22ce")
VIOLET_DEEP = QColor("#2a0a4a")
MAGENTA = QColor("#e05cf5")
HOT = QColor("#ffd6ff")
TEXT = QColor("#ece6fb")
TEXT_DIM = QColor("#9484b8")
MUTE_RED = QColor("#ff3355")
SOLO_AMBER = QColor("#ffb224")

# accent color for each kind of strip
KIND_COLOR = {
    "NEURON": VIOLET,
    "CONCEPT": MAGENTA,
    "LAYER": QColor("#8ab4ff"),
}
# color for each fdr group
GROUP_COLOR = {
    "A": VIOLET,
    "B": QColor("#f472d0"),
    "C": QColor("#7dd3fc"),
    "D": QColor("#fbbf24"),
}

STRIP_W = 124  # strip width
STRIP_H = 800  # strip height
HEADER_H = 62 # height of the title bar across the top


#### helpers
def rgba(c: QColor, a: int) -> QColor:
    """the same color w/ a new opacity (0 = clear, 255 = solid)."""
    out = QColor(c)
    out.setAlpha(a)
    return out


def mix(a: QColor, b: QColor, t: float) -> QColor:
    """blend from color a to color b: t=0 gives a, t=1 gives b"""
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
    )

def scaled(c: QColor, k: float) -> QColor:
    """brighten (k above 1) or darken (k below 1) a color"""
    return QColor(
        min(255, round(c.red() * k)),
        min(255, round(c.green() * k)),
        min(255, round(c.blue() * k)),
    )


def mono(px: float, bold: bool = False, spacing: float = 0.0) -> QFont:
    """the fixed-width font used for labels & displays"""
    f = QFont()
    f.setFamilies(["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "monospace"])
    f.setPixelSize(round(px))
    f.setBold(bold)
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return f

def sans(px: float, weight=QFont.Weight.DemiBold, spacing: float = 0.0) -> QFont:
    """the bold lettering font used for btns, plates & the logo"""
    f = QFont()
    f.setFamilies(["Inter", "Segoe UI", "Noto Sans", "DejaVu Sans", "sans-serif"])
    f.setPixelSize(round(px))
    f.setWeight(weight)
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return f


def rrect(r: QRectF, radius: float) -> QPainterPath:
    """A rounded-rectangle outline, ready to fill or stroke"""
    path = QPainterPath()
    path.addRoundedRect(r, radius, radius)
    return path


def _dpr(p: QPainter) -> float:
    """How many real screen px one desk pixel covers right now (screen sharpness
    times desk scale). The baked images are built at exactly this size so they stay crisp."""
    return round(float(p.device().devicePixelRatioF()) * p.worldTransform().m11(), 3)



def label(p, rect, s, font, color, align=Qt.AlignmentFlag.AlignCenter, engrave=True):
    """lettering printed on the panel. 'engrave' adds a hairline of shadow underneath so it looks prsesed in."""
    p.setFont(font)
    if engrave:
        p.setPen(QColor(0, 0, 0, 210))
        p.drawText(rect.translated(0, 1), align, s)
    p.setPen(color)
    p.drawText(rect, align, s)


# --- baked images
@lru_cache(maxsize=1024)
def _soft_rrect_img(w, h, r, blur, color, dpr):
    """Build one blurred rounded rect as an image. For every pixel the maths works out how far
    its from the shape's edge & fades it to match. lru_cache keeps each result, so any given
    shadow or glow is only ever built once."""
    m = blur * 2.0
    W = max(1, int(round((w + 2 * m) * dpr)))
    H = max(1, int(round((h + 2 * m) * dpr)))
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    px = (xs + 0.5) / dpr - (w / 2 + m)
    py = (ys + 0.5) / dpr - (h / 2 + m)
    rr = min(r, w / 2, h / 2)
    qx = np.abs(px) - (w / 2 - rr)
    qy = np.abs(py) - (h / 2 - rr)
    d = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - rr
    a = np.clip(0.5 - d / (2 * blur), 0, 1)
    a = a * a * (3 - 2 * a)
    R, G, B, A = color
    alpha = a * (A / 255.0)
    arr = np.empty((H, W, 4), np.uint8)
    arr[..., 0] = np.round(R * alpha)
    arr[..., 1] = np.round(G * alpha)
    arr[..., 2] = np.round(B * alpha)
    arr[..., 3] = np.round(255 * alpha)
    img = QImage(arr.data, W, H, 4 * W, QImage.Format.Format_RGBA8888_Premultiplied).copy()
    img.setDevicePixelRatio(dpr)
    return img, m


def soft_rrect(p: QPainter, rect: QRectF, radius: float, blur: float, color: QColor,
               additive: bool = False):
    """A blurred rounded rect. Normally a drop shadow. w/ additive=True it is
    light added on top of whatever is already there: an LED's glow."""
    img, m = _soft_rrect_img(
        round(rect.width(), 1), round(rect.height(), 1), round(radius, 1),
        round(blur, 1), color.getRgb(), _dpr(p),
    )
    p.save()
    if additive:
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
    p.drawImage(QPointF(rect.x() - m, rect.y() - m), img)
    p.restore()



def _blur1d(a: np.ndarray, k: int, axis: int) -> np.ndarray:
    """smear an image along 1 dir (moving avg). smeared noise = brushed metal, who knew"""
    a = np.moveaxis(a, axis, -1)
    n = a.shape[-1]
    pad = np.pad(a, [(0, 0)] * (a.ndim - 1) + [(k, k)], mode="wrap")
    c = np.cumsum(pad, axis=-1, dtype=np.float64)
    out = (c[..., k:] - c[..., :-k]) / k
    out = out[..., k // 2: k // 2 + n]
    return np.moveaxis(out, -1, axis).astype(np.float32)


def _streak_image(n: np.ndarray, strength: float, dpr: float) -> QImage:
    """turn noise into a see-through overlay of light & dark flecks"""
    n = (n - n.mean()) / (n.std() + 1e-6)
    H, W = n.shape
    alpha = np.clip(np.abs(n) * strength, 0, 110) / 255.0
    white = (n > 0).astype(np.float32)
    arr = np.empty((H, W, 4), np.uint8)
    for ch in range(3):
        arr[..., ch] = np.round(255 * white * alpha)
    arr[..., 3] = np.round(255 * alpha)
    img = QImage(arr.data, W, H, 4 * W, QImage.Format.Format_RGBA8888_Premultiplied).copy()
    img.setDevicePixelRatio(dpr)
    return img


@lru_cache(maxsize=64)
def brushed_tex(w: int, h: int, dpr: float, seed: int, horizontal: bool, strength: float) -> QImage:
    """brushed-metal texture: rand noise smeared in one dir"""
    W, H = max(1, int(w * dpr)), max(1, int(h * dpr))
    rng = np.random.default_rng(seed)
    n = rng.random((H, W), dtype=np.float32)
    axis = 1 if horizontal else 0
    k = max(3, int(22 * dpr))
    n = _blur1d(_blur1d(n, k, axis), k, axis)
    return _streak_image(n, strength, dpr)


@lru_cache(maxsize=16)
def grain_tex(w: int, h: int, dpr: float, seed: int, strength: float) -> QImage:
    """fine speckle for the stone panel"""
    W, H = max(1, int(w * dpr)), max(1, int(h * dpr))
    rng = np.random.default_rng(seed)
    n = rng.random((H, W), dtype=np.float32)
    return _streak_image(n, strength, dpr)


#### state
@dataclass
class StripState:
    """everything the painter needs to draw one strip. The strip widget keeps it up to date"""
    index: int = 1  # the num on the plate at the foot of the strip
    kind: str = "NEURON"          # NEURON | CONCEPT | LAYER
    name: str = "L14 N2087"
    readout: str = "+0.0"  # third line of the disp: +6.2, x1.00 or MUTED
    value: float = 0.0            # fdr, -1 (bottom) .. +1 (top)
    level: float = 0.0   #meter, 0..1
    peak: float = 0.0             # peak-hold, 0..1
    knob: float = 0.5             # 0..1
    mute: bool = False
    solo: bool = False
    grouped: bool = False
    group: str = "A"
    scale: tuple = ("+10", "+5", "0", "-5", "-10")   # the numbers printed beside the fdr, top to bottom
    knob_caption: str = "RANGE"  # the word under the knob
    pending: bool = False  # set-and-run mode: moved but not yet sent to the mdl


# where each part sits on a strip, in desk px from the strip's top-left corner
DISPLAY = QRectF(9, 30, STRIP_W - 18, 66)
KNOB_C = QPointF(STRIP_W / 2, 150)
KNOB_R = 23.0
BTN_MUTE = QRectF(11, 214, 48, 28)
BTN_SOLO = QRectF(65, 214, 48, 28)
TICK = QRectF(13, 256, 20, 20)
FADER_X = 53.0
FADER_TOP = 322.0
FADER_BOT = 716.0
CAP_W = 38.0
CAP_H = 70.0
METER = QRectF(89, FADER_TOP - 8, 15, FADER_BOT - FADER_TOP + 16)
METER_SEGS = 38


def fader_y(value: float) -> float:
    """the y pos of the fdr cap for a fdr val from -1 (bottom) to +1 (top)"""
    t = (max(-1.0, min(1.0, value)) + 1) / 2
    return FADER_BOT - t * (FADER_BOT - FADER_TOP)


# everything below is me fighting QPainter. dont judge
#### parts
# the whole desk is treated as one big sheet of dark stone, PANEL_W wide. Every strip paints its own
# slice of that one sheet, so the grain & the sheen run unbroken from strip to strip
PANEL_W = 8000
PANEL_H = HEADER_H + STRIP_H
GRAIN_TILE = 256


def paint_panel(p: QPainter, rect: QRectF, seed: int = 7, only: QRectF | None = None):
    """paint the stone finish. 'only' limits the work to one slice of the sheet (one strip's worth)"""
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    g.setColorAt(0, PANEL_TOP)
    g.setColorAt(1, PANEL_BOT)
    p.fillRect(rect, g)
    # polished-stone sheen: 2 soft diagonal bands of reflected light. fancy
    s = QLinearGradient(rect.topLeft(), QPointF(rect.left() + 760, rect.top() + PANEL_H))
    s.setSpread(QLinearGradient.Spread.ReflectSpread)
    s.setColorAt(0.00, QColor(190, 160, 255, 0))
    s.setColorAt(0.22, QColor(190, 160, 255, 17))
    s.setColorAt(0.36, QColor(190, 160, 255, 3))
    s.setColorAt(0.58, QColor(190, 160, 255, 11))
    s.setColorAt(0.74, QColor(190, 160, 255, 0))
    p.fillRect(rect, s)
    # specckle, laid down as repeating tiles
    tile = grain_tex(GRAIN_TILE, GRAIN_TILE, _dpr(p), seed, 9.0)
    area = rect if only is None else rect.intersected(only)
    x0 = int((area.left() - rect.left()) // GRAIN_TILE)
    y0 = int((area.top() - rect.top()) // GRAIN_TILE)
    y = rect.top() + y0 * GRAIN_TILE
    while y < area.bottom():
        x = rect.left() + x0 * GRAIN_TILE
        while x < area.right():
            p.drawImage(QPointF(x, y), tile)
            x += GRAIN_TILE
        y += GRAIN_TILE


def paint_groove(p: QPainter, x: float, y0: float, y1: float):
    """the machined seam btwn two strips: a dark line w/ a thin highlight beside it"""
    p.setPen(QPen(QColor(0, 0, 0, 235), 1.2))
    p.drawLine(QPointF(x, y0), QPointF(x, y1))
    p.setPen(QPen(QColor(210, 190, 255, 26), 1))
    p.drawLine(QPointF(x + 1.1, y0), QPointF(x + 1.1, y1))


def paint_screw(p: QPainter, c: QPointF, r: float = 4.6, turn: float = 20.0):
    """hex-socket screw head. 'turn' is the angle it was left at so no 2 look alike (yes i care)"""
    soft_rrect(p, QRectF(c.x() - r, c.y() - r + 1.2, 2 * r, 2 * r), r, 2.2, QColor(0, 0, 0, 220))
    g = QConicalGradient(c, 40)
    base = QColor("#3a3446")
    for t, k in ((0, 1.9), (0.12, 0.8), (0.25, 1.3), (0.4, 0.45), (0.5, 1.6), (0.62, 0.7),
                 (0.75, 1.2), (0.9, 0.5), (1, 1.9)):
        g.setColorAt(t, scaled(base, k))
    p.setPen(QPen(QColor(0, 0, 0, 230), 0.8))
    p.setBrush(g)
    p.drawEllipse(c, r, r)
    # hex socket 
    hexa = QPolygonF()
    for i in range(6):
        a = math.radians(turn + i * 60)
        hexa.append(QPointF(c.x() + math.cos(a) * r * 0.52, c.y() + math.sin(a) * r * 0.52))
    p.setPen(QPen(QColor(255, 255, 255, 40), 0.6))
    p.setBrush(QColor(3, 2, 6))
    p.drawPolygon(hexa)

def paint_display_frame(p: QPainter, r: QRectF):
    """the dark recessed win a disp sits in"""
    # recesesd lip: dark on the top edge, catching light along the bottom
    lip = QLinearGradient(r.topLeft(), r.bottomLeft())
    lip.setColorAt(0, QColor(0, 0, 0))
    lip.setColorAt(1, QColor(70, 58, 96))
    p.fillPath(rrect(r, 5), lip)
    inner = r.adjusted(1.6, 1.6, -1.6, -1.6)
    g = QLinearGradient(inner.topLeft(), inner.bottomLeft())
    g.setColorAt(0, QColor("#020104"))
    g.setColorAt(1, QColor("#0b0714"))
    p.fillPath(rrect(inner, 3.6), g)


def paint_chevron(p: QPainter, c: QPointF, color: QColor):
    """small down-arrow: this disp opens a menu"""
    pen = QPen(color, 1.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(c.x() - 4, c.y() - 2)
    path.lineTo(c.x(), c.y() + 2.2)
    path.lineTo(c.x() + 4, c.y() - 2)
    p.drawPath(path)


def paint_display_text(p: QPainter, r: QRectF, st: StripState):
    """the three lines on a strip's disp: kind, name, readout"""
    kc = KIND_COLOR.get(st.kind, VIOLET)
    inner = r.adjusted(1.6, 1.6, -1.6, -1.6)
    p.save()
    p.setClipPath(rrect(inner, 3.6))
    # soft glow behind the lettering, like an oled
    soft_rrect(p, QRectF(inner.x() + 8, inner.y() + 24, inner.width() - 16, 16), 8, 12,
               rgba(kc, 46), additive=True)
    # kind row
    dot = QPointF(inner.x() + 10, inner.y() + 12.5)
    soft_rrect(p, QRectF(dot.x() - 3, dot.y() - 3, 6, 6), 3, 4, rgba(kc, 170), additive=True)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(mix(kc, QColor("white"), 0.35))
    p.drawEllipse(dot, 2.4, 2.4)
    label(p, QRectF(inner.x() + 17, inner.y() + 5, inner.width() - 20, 15), st.kind,
          mono(9.5, True, 1.4), mix(kc, TEXT, 0.25),
          Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, engrave=False)
    paint_chevron(p, QPointF(inner.right() - 11, inner.y() + 12.5), mix(kc, TEXT, 0.25))
    # name
    label(p, QRectF(inner.x() + 4, inner.y() + 21, inner.width() - 8, 20), st.name,
          mono(13.5 if len(st.name) <= 10 else 11.5, True), TEXT, engrave=False)
    # readout
    label(p, QRectF(inner.x() + 4, inner.y() + 41, inner.width() - 8, 17), st.readout,
          mono(12), SOLO_AMBER if st.pending else mix(kc, QColor("white"), 0.3), engrave=False)
    # glass reflection
    tri = QPolygonF([inner.topLeft(), QPointF(inner.x() + inner.width() * 0.72, inner.y()),
                     QPointF(inner.x() + inner.width() * 0.34, inner.bottom()), inner.bottomLeft()])
    refl = QLinearGradient(inner.topLeft(), inner.bottomLeft())
    refl.setColorAt(0, QColor(255, 255, 255, 15))
    refl.setColorAt(1, QColor(255, 255, 255, 2))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(refl)
    p.drawPolygon(tri)
    p.restore()


KNOB_DOTS = 15


def _knob_dot(c: QPointF, i: int, r: float = KNOB_R) -> QPointF:
    """pos of LED num i in the ring around a knob."""
    a = math.radians(-135 + 270 * i / (KNOB_DOTS - 1))
    return QPointF(c.x() + math.sin(a) * (r + 10), c.y() - math.cos(a) * (r + 10))


def paint_knob_body(p: QPainter, c: QPointF, color: QColor, caption: str, r: float = KNOB_R):
    """the parts of a knob that never change: unlit LED ring, shadow, body, caption"""
    # unlit LED ring 
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(scaled(color, 0.16))
    for i in range(KNOB_DOTS):
        p.drawEllipse(_knob_dot(c, i, r), 1.7, 1.7)
    # shadow goes down & right
    soft_rrect(p, QRectF(c.x() - r + 3, c.y() - r + 8, 2 * r, 2 * r), r, 9, QColor(0, 0, 0, 215))
    soft_rrect(p, QRectF(c.x() - r - 1, c.y() - r + 1, 2 * r + 2, 2 * r + 2), r, 2.5, QColor(0, 0, 0, 230))
    # skirt
    g = QConicalGradient(c, 55)
    base = QColor("#2b2536")
    for t, k in ((0, 2.3), (0.1, 1.0), (0.2, 0.5), (0.3, 1.1), (0.42, 0.4), (0.5, 1.9),
                 (0.6, 0.8), (0.7, 0.45), (0.8, 1.2), (0.92, 0.5), (1, 2.3)):
        g.setColorAt(t, scaled(base, k))
    p.setPen(QPen(QColor(0, 0, 0), 1))
    p.setBrush(g)
    p.drawEllipse(c, r, r)
    # knurling (the grippy bit)
    for i in range(48):
        a = math.radians(i * 7.5)
        ca, sa = math.cos(a), math.sin(a)
        shade = 0.5 + 0.5 * math.cos(a - math.radians(-125))
        p.setPen(QPen(QColor(0, 0, 0, 150), 1.1))
        p.drawLine(QPointF(c.x() + ca * (r - 5.5), c.y() + sa * (r - 5.5)),
                   QPointF(c.x() + ca * (r - 0.6), c.y() + sa * (r - 0.6)))
        a2 = a + math.radians(2.6)
        p.setPen(QPen(QColor(255, 255, 255, int(8 + 62 * shade)), 0.8))
        p.drawLine(QPointF(c.x() + math.cos(a2) * (r - 5.5), c.y() + math.sin(a2) * (r - 5.5)),
                   QPointF(c.x() + math.cos(a2) * (r - 0.6), c.y() + math.sin(a2) * (r - 0.6)))
    # top cap, spun-metal look 
    rc = r - 6.5
    g2 = QConicalGradient(c, 62)
    base2 = QColor("#3d3649")
    for t, k in ((0, 2.4), (0.07, 1.3), (0.16, 0.6), (0.25, 1.0), (0.34, 0.5), (0.43, 0.9),
                 (0.5, 2.0), (0.57, 1.1), (0.66, 0.55), (0.75, 1.0), (0.84, 0.5), (0.93, 1.2), (1, 2.4)):
        g2.setColorAt(t, scaled(base2, k))
    p.setPen(QPen(QColor(0, 0, 0, 220), 0.9))
    p.setBrush(g2)
    p.drawEllipse(c, rc, rc)
    p.setPen(QPen(QColor(255, 255, 255, 38), 0.7))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(c, rc - 1.2, rc - 1.2)
    label(p, QRectF(c.x() - 40, c.y() + r + 16, 80, 12), caption, mono(8.5, True, 1.6), TEXT_DIM)


def paint_knob_live(p: QPainter, c: QPointF, value: float, color: QColor, r: float = KNOB_R):
    """the parts of a knob that move: the lit LEDs & the pointer"""
    rc = r - 6.5
    value = max(0.0, min(1.0, value))
    lit = round(value * (KNOB_DOTS - 1))
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(lit + 1):
        d = _knob_dot(c, i, r)
        soft_rrect(p, QRectF(d.x() - 2, d.y() - 2, 4, 4), 2, 3.5, rgba(color, 150), additive=True)
        p.setBrush(mix(color, QColor("white"), 0.45))
        p.drawEllipse(d, 1.7, 1.7)
    # pointer
    a = math.radians(-135 + 270 * value)
    p1 = QPointF(c.x() + math.sin(a) * 4.5, c.y() - math.cos(a) * 4.5)
    p2 = QPointF(c.x() + math.sin(a) * (rc - 1.5), c.y() - math.cos(a) * (rc - 1.5))
    pen = QPen(rgba(color, 70), 4.2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.save()
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
    p.setPen(pen)
    p.drawLine(p1, p2)
    p.restore()
    pen = QPen(mix(color, QColor("white"), 0.6), 1.8)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(p1, p2)


def paint_button(p: QPainter, r: QRectF, text: str, color: QColor, lit: bool, px: float = 10):
    """A push btn, lit or dark"""
    # the hole in the panel
    p.fillPath(rrect(r.adjusted(-2, -2, 2, 2), 5.5), QColor(0, 0, 0))
    p.setPen(QPen(QColor(200, 180, 255, 30), 0.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(rrect(r.adjusted(-2.4, -2.2, 2.4, 2.8), 6))
    path = rrect(r, 3.6)
    if lit:
        soft_rrect(p, r, 4, 11, rgba(color, 120), additive=True)
        g = QRadialGradient(QPointF(r.center().x(), r.center().y() - 2), r.width() * 0.75)
        g.setColorAt(0, mix(color, QColor("white"), 0.62))
        g.setColorAt(0.55, mix(color, QColor("white"), 0.12))
        g.setColorAt(1, scaled(color, 0.72))
        p.fillPath(path, g)
        tc = QColor(24, 8, 20, 235)
    else:
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, mix(QColor("#241c30"), color, 0.10))
        g.setColorAt(0.5, mix(QColor("#17111f"), color, 0.05))
        g.setColorAt(1, QColor("#0d0913"))
        p.fillPath(path, g)
        tc = mix(color, QColor("#5a4d70"), 0.55)
    # molded edge: light along the top, dark underneath
    p.save()
    p.setClipPath(path)
    p.setPen(QPen(QColor(255, 255, 255, 95 if lit else 40), 1.4))
    p.drawLine(QPointF(r.left(), r.top() + 0.6), QPointF(r.right(), r.top() + 0.6))
    p.setPen(QPen(QColor(0, 0, 0, 120), 1.6))
    p.drawLine(QPointF(r.left(), r.bottom() - 0.5), QPointF(r.right(), r.bottom() - 0.5))
    p.restore()
    label(p, r, text, sans(px, QFont.Weight.Bold, 0.8), tc, engrave=False)


def paint_tick(p: QPainter, r: QRectF, checked: bool, group: str):
    """the GROUP tick box & the group-letter chip beside it"""
    gc = GROUP_COLOR.get(group, VIOLET)
    lip = QLinearGradient(r.topLeft(), r.bottomLeft())
    lip.setColorAt(0, QColor(0, 0, 0))
    lip.setColorAt(1, QColor(78, 64, 104))
    p.fillPath(rrect(r.adjusted(-1.5, -1.5, 1.5, 1.5), 4.5), lip)
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, QColor("#030205"))
    g.setColorAt(1, QColor("#100a19"))
    p.fillPath(rrect(r, 3.2), g)
    if checked:
        soft_rrect(p, r.adjusted(2, 2, -2, -2), 3, 7, rgba(gc, 120), additive=True)
        tick = QPainterPath()
        tick.moveTo(r.x() + 4.6, r.y() + 10.4)
        tick.lineTo(r.x() + 8.6, r.y() + 14.4)
        tick.lineTo(r.x() + 15.6, r.y() + 5.6)
        pen = QPen(mix(gc, QColor("white"), 0.5), 2.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(tick)
    label(p, QRectF(r.right() + 8, r.y(), 34, r.height()), "GROUP", mono(8.5, True, 1.2), TEXT_DIM,
          Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    # group letter chip
    chip = QRectF(STRIP_W - 13 - 20, r.y(), 20, r.height())
    if checked:
        soft_rrect(p, chip, 4, 6, rgba(gc, 70), additive=True)
    p.fillPath(rrect(chip, 3.5), scaled(gc, 0.92) if checked else QColor("#17111f"))
    p.setPen(QPen(QColor(0, 0, 0, 200), 0.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(rrect(chip, 3.5))
    label(p, chip, group, sans(11, QFont.Weight.Bold), QColor(18, 8, 28) if checked else TEXT_DIM,
          engrave=False)


def paint_scale(p: QPainter, st: StripState):
    """the ruler marks & numbers beside the fdr"""
    span = FADER_BOT - FADER_TOP
    x1 = FADER_X - 11
    for i in range(41):
        y = FADER_TOP + span * i / 40
        major = i % 10 == 0
        mid = i % 5 == 0
        length = 10 if major else (6 if mid else 3.5)
        p.setPen(QPen(rgba(TEXT, 215 if major else (120 if mid else 62)), 1.1 if major else 0.9))
        p.drawLine(QPointF(x1 - length, y), QPointF(x1, y))
        if major:
            s = st.scale[i // 10]
            col = VIOLET_LT if i == 20 else TEXT_DIM
            label(p, QRectF(0, y - 7, x1 - 12, 14), s, mono(9.5, True), col,
                  Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

def paint_slot(p: QPainter):
    """the slot the fader rides in"""
    slot = QRectF(FADER_X - 3.5, FADER_TOP - 16, 7, FADER_BOT - FADER_TOP + 32)
    # chamfer around the slot
    lip = QLinearGradient(slot.topLeft(), slot.topRight())
    lip.setColorAt(0, QColor(0, 0, 0, 255))
    lip.setColorAt(1, QColor(150, 130, 200, 90))
    p.fillPath(rrect(slot.adjusted(-1.6, -1.6, 1.6, 1.6), 5), lip)
    g = QLinearGradient(slot.topLeft(), slot.topRight())
    g.setColorAt(0, QColor(0, 0, 0))
    g.setColorAt(0.7, QColor(6, 4, 10))
    g.setColorAt(1, QColor(20, 15, 30))
    p.fillPath(rrect(slot, 3.5), g)


def paint_cap(p: QPainter, y: float, accent: QColor):
    """fdr cap (the bit you grab), centered at height y"""
    r = QRectF(FADER_X - CAP_W / 2, y - CAP_H / 2, CAP_W, CAP_H)
    #long soft shadow, then a tight contact shadow 
    soft_rrect(p, r.translated(5, 12), 6, 12, QColor(0, 0, 0, 200))
    soft_rrect(p, r.adjusted(-1, 1, 1, 4), 5, 3, QColor(0, 0, 0, 235))
    path = rrect(r, 4.5)
    # side profile of a dished cap, lit from above
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    for t, c in ((0.00, "#9a93ad"), (0.035, "#615a70"), (0.09, "#2c2636"), (0.30, "#262030"),
                 (0.455, "#3e3749"), (0.48, "#08060c"), (0.52, "#08060c"), (0.545, "#2e2839"),
                 (0.80, "#1d1826"), (0.93, "#141019"), (0.975, "#0a070f"), (1.00, "#030205")):
        g.setColorAt(t, QColor(c))
    p.fillPath(path, g)
    p.save()
    p.setClipPath(path)
    # finger ridges
    for dy in (-28, -22, -16, -10, 10, 16, 22, 28):
        yy = y + dy
        p.setPen(QPen(QColor(0, 0, 0, 185), 1.3))
        p.drawLine(QPointF(r.left(), yy), QPointF(r.right(), yy))
        p.setPen(QPen(QColor(255, 255, 255, 44), 0.9))
        p.drawLine(QPointF(r.left(), yy + 1.2), QPointF(r.right(), yy + 1.2))
    # brushed anodizing
    p.drawImage(r.topLeft(), brushed_tex(int(CAP_W), int(CAP_H), _dpr(p), 11, True, 16.0))
    #light falls off towards the right-hand side
    side = QLinearGradient(r.topLeft(), r.topRight())
    side.setColorAt(0.0, QColor(255, 255, 255, 46))
    side.setColorAt(0.10, QColor(255, 255, 255, 10))
    side.setColorAt(0.75, QColor(0, 0, 0, 0))
    side.setColorAt(1.0, QColor(0, 0, 0, 120))
    p.fillRect(r, side)
    p.restore()
    # lit index line
    line = QRectF(r.left() + 2.5, y - 1.5, CAP_W - 5, 3)
    soft_rrect(p, line, 1.5, 6, rgba(accent, 150), additive=True)
    lg = QLinearGradient(line.topLeft(), line.topRight())
    lg.setColorAt(0, accent)
    lg.setColorAt(0.5, mix(accent, QColor("white"), 0.7))
    lg.setColorAt(1, accent)
    p.fillPath(rrect(line, 1.5), lg)
    p.setPen(QPen(QColor(0, 0, 0, 235), 0.9))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)

def meter_color(frac: float) -> QColor:
    """meter segment color: violet at the bottom, magenta higher up, near-white at the top"""
    if frac < 0.60:
        return mix(VIOLET_DK, VIOLET, frac / 0.60)
    if frac < 0.84:
        return mix(VIOLET, MAGENTA, (frac - 0.60) / 0.24)
    return mix(MAGENTA, HOT, (frac - 0.84) / 0.16)



def _meter_seg(r: QRectF, i: int, segs: int) -> QRectF:
    """the rect of meter segment i, counting up from the bottom"""
    inner = r.adjusted(2.5, 3, -2.5, -3)
    seg_h = inner.height() / segs
    return QRectF(inner.x(), inner.bottom() - (i + 1) * seg_h + 1.1, inner.width(), seg_h - 2.2)


def paint_meter_frame(p: QPainter, r: QRectF = METER, segs: int = METER_SEGS):
    """the meter's win w/ every segmnet unlit"""
    lip = QLinearGradient(r.topLeft(), r.bottomLeft())
    lip.setColorAt(0, QColor(0, 0, 0))
    lip.setColorAt(1, QColor(74, 60, 100))
    p.fillPath(rrect(r.adjusted(-2, -2, 2, 2), 4), lip)
    p.fillPath(rrect(r, 2.5), QColor(2, 1, 4))
    for i in range(segs):
        p.fillPath(rrect(_meter_seg(r, i, segs), 1), scaled(meter_color((i + 0.5) / segs), 0.13))


def paint_meter_live(p: QPainter, level: float, peak: float, r: QRectF = METER,
                     segs: int = METER_SEGS):
    """the lit segments, plus the single peak-hold segment above them"""
    lit_n = round(max(0.0, min(1.0, level)) * segs)
    peak_i = round(max(0.0, min(1.0, peak)) * segs) - 1
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(segs):
        if not (i < lit_n or (i == peak_i and peak_i >= lit_n)):
            continue
        c = meter_color((i + 0.5) / segs)
        seg = _meter_seg(r, i, segs)
        soft_rrect(p, seg, 1, 5.5, rgba(c, 105), additive=True)
        g = QLinearGradient(seg.topLeft(), seg.topRight())
        g.setColorAt(0, c)
        g.setColorAt(0.5, mix(c, QColor("white"), 0.55))
        g.setColorAt(1, c)
        p.fillPath(rrect(seg, 1), g)
    # win glass
    p.save()
    p.setClipPath(rrect(r, 2.5))
    gl = QLinearGradient(r.topLeft(), r.topRight())
    gl.setColorAt(0, QColor(255, 255, 255, 30))
    gl.setColorAt(0.35, QColor(255, 255, 255, 0))
    p.fillRect(r, gl)
    p.restore()


def paint_plate(p: QPainter, st: StripState):
    """chan num at the foot of the strip"""
    kc = KIND_COLOR.get(st.kind, VIOLET)
    r = QRectF(14, 752, STRIP_W - 28, 26)
    soft_rrect(p, r.translated(0, 2), 3, 3, QColor(0, 0, 0, 200))
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, QColor("#4a4358"))
    g.setColorAt(0.08, QColor("#2a2434"))
    g.setColorAt(1, QColor("#15101d"))
    p.fillPath(rrect(r, 3), g)
    p.save()
    p.setClipPath(rrect(r, 3))
    p.drawImage(r.topLeft(), brushed_tex(int(r.width()), int(r.height()), _dpr(p), 23, True, 13.0))
    p.restore()
    p.setPen(QPen(QColor(0, 0, 0, 220), 0.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(rrect(r, 3))
    label(p, QRectF(r.x() + 9, r.y(), 40, r.height()), f"{st.index:02d}", sans(15, QFont.Weight.Bold, 0.5),
          TEXT, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    label(p, QRectF(r.x(), r.y(), r.width() - 9, r.height()), st.kind[:3], mono(9, True, 1.4),
          mix(kc, TEXT, 0.2), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)


# the areas of a strip that change while you use it, each w/ a margin for its shadow & glow
# when a fdr moves, only its own area is repainted, not the whole strip
R_DISPLAY = DISPLAY.adjusted(-2, -2, 2, 2)
R_KNOB = QRectF(KNOB_C.x() - KNOB_R - 16, KNOB_C.y() - KNOB_R - 16, 2 * KNOB_R + 32, 2 * KNOB_R + 32)
R_BUTTONS = BTN_MUTE.united(BTN_SOLO).adjusted(-11, -24, 11, 24)
R_TICK = QRectF(0, TICK.y() - 14, STRIP_W, TICK.height() + 28)
R_METER = METER.adjusted(-13, -13, 13, 13)


def cap_rect(value: float) -> QRectF:
    """everything the fader cap & its shadow can touch at this pos"""
    y = fader_y(value)
    return QRectF(FADER_X - CAP_W / 2 - 16, y - CAP_H / 2 - 16, CAP_W + 46, CAP_H + 56)


def paint_strip_static(p: QPainter, st: StripState):
    """the parts of a strip that never move. The strip widget paints these once into an image & reuses it"""
    kc = KIND_COLOR.get(st.kind, VIOLET)
    paint_screw(p, QPointF(STRIP_W / 2, 14), turn=13 * st.index)
    paint_display_frame(p, DISPLAY)
    paint_knob_body(p, KNOB_C, kc, st.knob_caption)
    # hairline btwn the switches & the fdr bay
    p.setPen(QPen(QColor(0, 0, 0, 220), 1))
    p.drawLine(QPointF(10, 292), QPointF(STRIP_W - 10, 292))
    p.setPen(QPen(QColor(210, 190, 255, 24), 1))
    p.drawLine(QPointF(10, 293), QPointF(STRIP_W - 10, 293))
    paint_scale(p, st)
    paint_slot(p)
    paint_meter_frame(p)
    paint_plate(p, st)
    paint_screw(p, QPointF(STRIP_W / 2, STRIP_H - 11), turn=31 * st.index + 9)


def paint_strip_live(p: QPainter, st: StripState, dirty: QRectF | None = None):
    """the parts that move. 'dirty' is the area that needs repainting; anything outside its skipped"""
    def hit(r: QRectF) -> bool:
        return dirty is None or dirty.intersects(r)

    kc = KIND_COLOR.get(st.kind, VIOLET)
    if hit(R_DISPLAY):
        paint_display_text(p, DISPLAY, st)
    if hit(R_KNOB):
        paint_knob_live(p, KNOB_C, st.knob, kc)
    if hit(R_BUTTONS):
        paint_button(p, BTN_MUTE, "MUTE", MUTE_RED, st.mute)
        paint_button(p, BTN_SOLO, "SOLO", SOLO_AMBER, st.solo)
    if hit(R_TICK):
        paint_tick(p, TICK, st.grouped, st.group)
    if hit(R_METER):
        paint_meter_live(p, st.level, st.peak)
    if hit(cap_rect(st.value)):
        paint_cap(p, fader_y(st.value), GROUP_COLOR[st.group] if st.grouped else VIOLET)


def paint_strip(p: QPainter, st: StripState):
    """paint one whole chan strip w/ its top-left corner at the painter origin"""
    paint_strip_static(p, st)
    paint_strip_live(p, st)

def paint_logo(p: QPainter, c: QPointF, s: float):
    """the OWG diamond"""
    top, right = QPointF(c.x(), c.y() - s), QPointF(c.x() + s, c.y())
    bot, left = QPointF(c.x(), c.y() + s), QPointF(c.x() - s, c.y())
    soft_rrect(p, QRectF(c.x() - s * 0.7, c.y() - s * 0.7, s * 1.4, s * 1.4), s * 0.7, s * 0.6,
               rgba(VIOLET, 60), additive=True)
    g = QLinearGradient(top, right)
    g.setColorAt(0, QColor("#b872ff"))
    g.setColorAt(1, QColor("#8a2be2"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawPolygon(QPolygonF([top, right, left]))
    p.setBrush(QColor("#2a0a4a"))
    p.drawPolygon(QPolygonF([left, right, bot]))
    p.setPen(QPen(QColor(236, 226, 255, 220), 0.9))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolygon(QPolygonF([top, right, bot, left]))
    p.setPen(QPen(QColor(236, 226, 255, 90), 0.7))
    p.drawLine(top, bot)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255))
    p.drawEllipse(QPointF(c.x(), c.y() - s * 0.56), s * 0.085, s * 0.085)


def paint_header(p: QPainter, rect: QRectF, model: str = "QWEN"):
    """the title bar across the top of the desk: logo, name, and the mdl name on the right."""
    paint_logo(p, QPointF(rect.x() + 34, rect.center().y()), 17)
    label(p, QRectF(rect.x() + 62, rect.y() + 12, 300, 20), "OBSIDIAN WATCH GROUP",
          sans(15, QFont.Weight.Bold, 1.2), TEXT, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    label(p, QRectF(rect.x() + 62, rect.y() + 33, 320, 16), "NEURON MIXING CONSOLE",
          mono(10.5, True, 2.4), VIOLET_LT, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    label(p, QRectF(rect.right() - 330, rect.y() + 22, 300, 16), model,
          mono(11.5, True, 2.0), VIOLET_LT, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    if model:
        paint_chevron(p, QPointF(rect.right() - 18, rect.y() + 30), VIOLET_LT)
    p.setPen(QPen(QColor(0, 0, 0, 235), 1.2))
    p.drawLine(QPointF(rect.left(), rect.bottom() - 1), QPointF(rect.right(), rect.bottom() - 1))
    p.setPen(QPen(QColor(210, 190, 255, 26), 1))
    p.drawLine(QPointF(rect.left(), rect.bottom()), QPointF(rect.right(), rect.bottom()))
