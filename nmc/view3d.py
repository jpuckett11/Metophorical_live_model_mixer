# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""3D view of the mdl: every lyr is a glowing slab, prompt in on the left,
tok out on the right. Drag to orbit, wheel to zoom, dbl-click to reset.

Drawn w/ Qt's ordinary 2D painter plus our own perspective maths, not OpenGL,
so it looks the same on Windows & Linux & doesnt care which graphics
driver is installed.
"""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QImage, QPainter, QPen, QPolygonF, QRadialGradient, QTransform)
from PySide6.QtWidgets import QWidget

from . import skin
from .channel import VIZ_SIDE

STACK_LEN = 4.4        # how long the stack of lyrs is, in slab widths
DEFAULT_VIEW = (-0.62, 0.30, 5.6)  # camera start: yaw & pitch in radians, distance in slab widths


def _lut() -> np.ndarray:
    """The color chart for activity: 256 steps from dim violet thru magenta to
    near-white. Brighter also means more solid."""
    t = np.linspace(0, 1, 256, dtype=np.float32)
    stops = [(0.0, (60, 20, 110)), (0.35, (168, 85, 247)), (0.7, (224, 92, 245)), (1.0, (255, 235, 255))]
    rgb = np.zeros((256, 3), np.float32)
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        m = (t >= t0) & (t <= t1)
        k = ((t[m] - t0) / (t1 - t0))[:, None]
        rgb[m] = np.array(c0) + (np.array(c1) - np.array(c0)) * k
    alpha = np.clip(t ** 1.25 * 1.05, 0, 1)[:, None]
    out = np.zeros((256, 4), np.uint8)
    out[:, :3] = np.round(rgb * alpha)
    out[:, 3] = np.round(255 * alpha[:, 0])
    return out


LUT = _lut()


def _homography(src, dst) -> QTransform | None:
    """The transform that maps a flat square onto four screen points, so a layer's 32 x 32
    pic can be drawn leaning back in 3D. (Solves 8 equations for the 8 nums of a
    perspective transform.)"""
    a, b = [], []
    for (x, y), (u, v) in zip(src, dst):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b += [u, v]
    try:
        h = np.linalg.solve(np.array(a, np.float64), np.array(b, np.float64))
    except np.linalg.LinAlgError:
        return None
    return QTransform(h[0], h[3], h[6], h[1], h[4], h[7], h[2], h[5], 1.0)


class View3D(QWidget):
    """The 3D panel. push() feeds it a new pic after every tok; a timer fades the
    glow & repaints 30 times a second."""
    def __init__(self):
        super().__init__()
        self.n_layers = 36
        self.cells = VIZ_SIDE
        self.glow = np.zeros((self.n_layers, self.cells * self.cells), np.float32)  # brightness of every light on every lyr, 0..1
        self.spine = np.zeros(self.n_layers, np.float32) # how busy each lyr is, 0..1 (lights its outline)
        self.yaw, self.pitch, self.dist = DEFAULT_VIEW
        self.zoom = 1.0
        self._fit = (1.0, 0.0, 0.0)
        self._rot = (1.0, 0.0, 1.0, 0.0)
        self._buf = None
        self._placed = []
        self.sway = True
        self.channels = []
        self.cell_of = lambda index: 0
        self.meter_layer = lambda ch: ch.layer
        self.pulses: list[float] = []  # start times of the tok flashes travelling thru the stack
        self.last_token = ""
        self.last_token_at = 0.0
        self.running = False
        self._drag = None
        self._t0 = time.monotonic()
        self._last = self._t0
        self.setMinimumSize(320, 200)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(33)  # every 33 ms = 30 frames a second

    # ===== data in =====
    def set_model(self, n_layers: int):
        """resize the pic for a mdl w/ a different num of layers"""
        self.n_layers = n_layers
        self.glow = np.zeros((n_layers, self.cells * self.cells), np.float32)
        self.spine = np.zeros(n_layers, np.float32)

    def push(self, grid: np.ndarray, spine: np.ndarray, piece: str):
        """A new token's worth of activity. New light is laid over the old, which is left to
        fade, so busy spots leave a trail."""
        if grid.shape != self.glow.shape:
            return
        self.glow = np.maximum(self.glow * 0.55, grid.astype(np.float32) / 255.0)
        self.spine = np.maximum(self.spine * 0.5, spine)
        now = time.monotonic()
        self.pulses = [t for t in self.pulses if now - t < 0.5][-5:] + [now]
        if piece.strip():
            self.last_token, self.last_token_at = piece.strip()[:24], now

    def _tick(self):
        """30 times a second: fade the glow & repaint. Skipped while the panel is hidden"""
        now = time.monotonic()
        dt, self._last = now - self._last, now
        if not self.isVisible():
            return
        k = math.exp(-dt * (1.6 if self.running else 3.5))
        self.glow *= k
        self.spine *= k
        self.update()

    ## camera ##
    def _begin_frame(self):
        """Set this frame's camera & fit the whole stack inside the panel,
        leaving room above & below for the chan tags."""
        yaw = self.yaw
        if self.sway and self._drag is None:
            yaw += 0.10 * math.sin((time.monotonic() - self._t0) * 0.35)
        self._rot = (math.cos(yaw), math.sin(yaw), math.cos(self.pitch), math.sin(self.pitch))
        self._fit = (1.0, 0.0, 0.0)
        half = STACK_LEN / 2 + 0.3
        box = np.array([[sx * half, sy * 0.6, sz * 0.6]
                        for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)], np.float64)
        x, y, _ = self._project(box)
        w, h = self.width(), self.height()
        f = min(w * 0.9 / max(1e-6, x.max() - x.min()),
                max(60, h - 118) / max(1e-6, y.max() - y.min())) * self.zoom
        self._fit = (f, w / 2 - f * (x.max() + x.min()) / 2, h / 2 - 4 - f * (y.max() + y.min()) / 2)

    def _project(self, pts: np.ndarray):
        """3D points to screen points: turn by yaw, tilt by pitch, then divide by distance so
        far things come out smaller. Also returns each point's distance from the camera."""
        cy, sy, cp, sp = self._rot
        f, ox, oy = self._fit
        x, y, z = pts[:, 0], pts[:, 1], pts[:, 2]
        x1 = cy * x + sy * z
        z1 = -sy * x + cy * z
        y2 = cp * y - sp * z1
        z2 = sp * y + cp * z1
        d = np.maximum(self.dist + z2, 0.05)
        return ox + f * x1 / d, oy - f * y2 / d, d

    def _layer_x(self, li: float) -> float:
        """where lyr num li sits along the stack"""
        return -STACK_LEN / 2 + STACK_LEN * li / max(1, self.n_layers - 1)

    def _slab(self, li: float, half: float = 0.5):
        """the four screen corners of a layer's slab, plus how close its nearest corner is to the camera"""
        x = self._layer_x(li)
        pts = np.array([[x, half, -half], [x, half, half], [x, -half, half], [x, -half, -half]])
        sx, sy, d = self._project(pts)
        return list(zip(sx.tolist(), sy.tolist())), float(d.min())

    def _cell_point(self, li: int, cell: int) -> np.ndarray:
        """the 3D pos of one light on one layer"""
        row, col = divmod(cell, self.cells)
        return np.array([[self._layer_x(li), 0.5 - (row + 0.5) / self.cells,
                          -0.5 + (col + 0.5) / self.cells]])

    # ~~~~ painting ~~~~
    def paintEvent(self, _ev):
        """Draw one frame, back to front: backdrop, floor grid, sig line, slab outlines,
        nrn glow, the travelling tok flash, strip markers, labels."""
        self._begin_frame()
        self._placed = []
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                         | QPainter.RenderHint.SmoothPixmapTransform)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#050309"))
        g = QRadialGradient(QPointF(w / 2, h * 0.52), max(w, h) * 0.62)
        g.setColorAt(0, QColor(58, 22, 96, 150))
        g.setColorAt(0.45, QColor(30, 12, 52, 80))
        g.setColorAt(1, QColor(5, 3, 9, 0))
        p.fillRect(self.rect(), g)

        self._paint_floor(p)
        now = time.monotonic()
        n = self.n_layers

        # the sig path: a line thru the middle of every slab
        ends = np.array([[self._layer_x(-1.6), 0, 0], [self._layer_x(n + 0.6), 0, 0]])
        ex, ey, _ = self._project(ends)
        p.setPen(QPen(QColor(168, 85, 247, 70), 1.2))
        p.drawLine(QPointF(ex[0], ey[0]), QPointF(ex[1], ey[1]))

        quads = [self._slab(li) for li in range(n)]
        order = range(n) if self._rot[1] < 0 else range(n - 1, -1, -1)   # far slabs 1st
        for li in order:
            quad, near = quads[li]
            if near < 0.2:
                continue
            poly = QPolygonF([QPointF(x, y) for x, y in quad])
            p.setPen(QPen(QColor(190, 150, 255, int(26 + 120 * float(self.spine[li]))), 1.0))
            p.setBrush(QColor(20, 10, 36, 34))
            p.drawPolygon(poly)

        self._paint_heat(p, quads)

        # the tok travelling thru
        for t0 in self.pulses:
            age = (now - t0) / 0.32
            if 0 <= age <= 1:
                quad, near = self._slab(age * (n - 1), 0.56)
                if near > 0.2:
                    p.setPen(QPen(QColor(255, 225, 255, int(210 * (1 - age * 0.6))), 2.0))
                    p.setBrush(QColor(224, 92, 245, int(36 * (1 - age))))
                    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in quad]))

        self._paint_channels(p, quads)
        self._paint_labels(p, ex, ey, now)
        p.end()

    def _paint_heat(self, p: QPainter, quads):
        """Neuron activity on every slab, added together as light. Drawn at half
        resolution (its a glow, so nothing is lost) to keep the frame time low."""
        n = self.n_layers
        dpr = self.devicePixelRatioF()
        k = 0.5 * dpr
        bw, bh = max(1, math.ceil(self.width() * k)), max(1, math.ceil(self.height() * k))
        if self._buf is None or self._buf.width() != bw or self._buf.height() != bh:
            self._buf = QImage(bw, bh, QImage.Format.Format_ARGB32_Premultiplied)
        self._buf.fill(0)
        idx = np.clip(self.glow * 255, 0, 255).astype(np.uint8)
        rgba = np.ascontiguousarray(LUT[idx].reshape(n, self.cells, self.cells, 4))
        src = [(0, 0), (self.cells, 0), (self.cells, self.cells), (0, self.cells)]
        base = QTransform.fromScale(k, k)
        bp = QPainter(self._buf)
        bp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        bp.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        for li in range(n):
            quad, near = quads[li]
            if near < 0.2 or not idx[li].any():
                continue
            t = _homography(src, quad)
            if t is None:
                continue
            img = QImage(rgba[li].data, self.cells, self.cells, 4 * self.cells,
                         QImage.Format.Format_RGBA8888_Premultiplied)
            bp.setTransform(t * base)
            bp.drawImage(0, 0, img)
        bp.end()
        p.save()
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        p.drawImage(QRectF(0, 0, self.width(), self.height()), self._buf)
        p.restore()

    def _paint_floor(self, p: QPainter):
        """the faint grid under the stack, fading w/ distance"""
        y = -0.82
        lines = []
        for i in range(-6, 7):
            lines.append(([i * 0.5, y, -1.6], [i * 0.5, y, 1.6]))
        for j in range(-3, 4):
            lines.append(([-3.0, y, j * 0.53], [3.0, y, j * 0.53]))
        pts = np.array([q for seg in lines for q in seg], np.float64)
        sx, sy, d = self._project(pts)
        for k in range(0, len(pts), 2):
            if d[k] < 0.3 or d[k + 1] < 0.3:
                continue
            fade = max(0.0, min(1.0, 1.6 - 0.16 * (d[k] + d[k + 1]) / 2))
            p.setPen(QPen(QColor(150, 110, 220, int(34 * fade)), 1))
            p.drawLine(QPointF(sx[k], sy[k]), QPointF(sx[k + 1], sy[k + 1]))


    def _paint_channels(self, p: QPainter, quads):
        """Mark where each strip is wired in: a dot for a nrn, a frame around the slab for
        a cncpt or lyr. The harder the fdr is pushed, the brighter the mark."""
        p.setFont(skin.mono(10.5, True, 0.6))
        n = self.n_layers
        for ch in self.channels:
            li = max(0, min(n - 1, ch.layer))
            color = skin.KIND_COLOR.get(ch.kind, skin.VIOLET)
            on = ch.mute or abs(ch.value) > 1e-3
            strength = 1.0 if ch.mute else min(1.0, abs(ch.value) * 1.4)
            if ch.kind == "NEURON":
                sx, sy, _d = self._project(self._cell_point(li, self.cell_of(ch.index)))
                c = QPointF(float(sx[0]), float(sy[0]))
                r = 3.0 + 5.0 * max(ch.meter, strength if on else 0.0)
                skin.soft_rrect(p, QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), r, r * 1.4,
                                skin.rgba(color, 150 if on else 70), additive=True)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(skin.mix(color, QColor("white"), 0.6))
                p.drawEllipse(c, 2.2, 2.2)
                top = min(pt[1] for pt in quads[li][0])
                self._tag(p, c, top - 14, -1, ch.name, color)
            else:
                half = 0.57 if ch.kind == "LAYER" else 0.63
                quad, near = self._slab(li, half)
                if near < 0.2:
                    continue
                p.setBrush(skin.rgba(color, int(40 * strength)) if on else Qt.BrushStyle.NoBrush)
                p.setPen(QPen(skin.rgba(color, int(90 + 165 * strength) if on else 70),
                              1.2 + 2.2 * strength if on else 1.0))
                p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in quad]))
                low = max(quad[2][1], quad[3][1])
                anchor = QPointF((quad[2][0] + quad[3][0]) / 2, low)
                self._tag(p, anchor, low + 12, 1, ch.name, color)

    def _tag(self, p: QPainter, anchor: QPointF, y: float, direction: int, text: str, color: QColor):
        """A name tag on a leader line. Steps further out until its clear of the others."""
        tw = p.fontMetrics().horizontalAdvance(text) + 12
        x = max(4.0, min(self.width() - tw - 4.0, anchor.x() - tw / 2))
        r = QRectF(x, y - (16 if direction < 0 else 0), tw, 16)
        for _ in range(8):
            if not any(r.adjusted(-3, -2, 3, 2).intersects(o) for o in self._placed):
                break
            r.translate(0, direction * 18)
        self._placed.append(QRectF(r))
        p.setPen(QPen(skin.rgba(color, 130), 1))
        p.drawLine(anchor, QPointF(anchor.x(), r.bottom() if direction < 0 else r.top()))
        p.setPen(QPen(skin.rgba(color, 160), 0.8))
        p.setBrush(QColor(8, 4, 14, 225))
        p.drawRoundedRect(r, 3, 3)
        p.setPen(skin.mix(color, QColor("white"), 0.45))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_labels(self, p: QPainter, ex, ey, now: float):
        """PROMPT IN & TOKEN OUT, the latest tok fading out at the exit, & the hint line."""
        p.setFont(skin.mono(11, True, 2.0))
        p.setPen(skin.TEXT_DIM)
        p.drawText(QRectF(ex[0] - 70, ey[0] - 26, 140, 16), Qt.AlignmentFlag.AlignCenter, "PROMPT IN")
        p.drawText(QRectF(ex[1] - 70, ey[1] - 26, 140, 16), Qt.AlignmentFlag.AlignCenter, "TOKEN OUT")
        age = now - self.last_token_at
        if self.last_token and age < 1.5:
            a = int(255 * max(0.0, 1 - age / 1.5))
            p.setFont(skin.mono(17, True))
            p.setPen(QColor(255, 235, 255, a))
            p.drawText(QRectF(ex[1] - 120, ey[1] + 8, 240, 26), Qt.AlignmentFlag.AlignCenter,
                       self.last_token)
        p.setFont(skin.mono(9.5, True, 1.6))
        p.setPen(QColor(148, 132, 184, 150))
        p.drawText(QRectF(12, self.height() - 24, self.width() - 24, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{self.n_layers} LAYERS    DRAG TO ORBIT    WHEEL TO ZOOM    DOUBLE-CLICK TO RESET")

    ## mouse ##
    def mousePressEvent(self, ev):
        """grab the view. This also stops the idle sway."""
        if ev.button() == Qt.MouseButton.LeftButton:
            self._drag = ev.position()
            self.sway = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, ev):
        """orbit: drag left & right to turn, up & down to tilt"""
        if self._drag is None:
            return
        d = ev.position() - self._drag
        self._drag = ev.position()
        self.yaw += d.x() * 0.008
        self.pitch = max(-1.3, min(1.3, self.pitch + d.y() * 0.008))
        self.update()

    def mouseReleaseEvent(self, _ev):
        self._drag = None
        self.unsetCursor()

    def mouseDoubleClickEvent(self, _ev):
        """back to the starting view"""
        self.yaw, self.pitch, self.dist = DEFAULT_VIEW
        self.zoom = 1.0
        self.sway = True
        self._drag = None
        self.update()


    def wheelEvent(self, ev):
        """zoom"""
        self.zoom = max(0.4, min(5.0, self.zoom * (1.1 ** (ev.angleDelta().y() / 120.0))))
        self.update()
