# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""One chan strip as a working control: fdr, RANGE knob, mute, solo, group tick box, meter.

It takes the mouse, keeps the strip's state, and repaints only the parts that
changed. How a strip looks is in skin.py; this file is how it behaves.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from . import skin
from .channel import Channel
from .skin import StripState

# smooth edges on everything
HINTS = (QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
         | QPainter.RenderHint.SmoothPixmapTransform)

# the nums printed beside the fdr. nrn and cncpt strips push up or down from 0;
# lyr strips are a gain, where x1.0 means untouched.
SCALE_BIPOLAR = ("+10", "+5", "0", "-5", "-10")
SCALE_GAIN = ("x2.0", "x1.5", "x1.0", "x0.5", "x0")
GROUPS = "ABCD"
TRAVEL = skin.FADER_BOT - skin.FADER_TOP  # how far the fdr cap can travel, in desk px
# click areas, a bit bigger than the parts they cover bc fat fingers
FADER_LANE = QRectF(skin.FADER_X - 27, skin.FADER_TOP - 42, 54, TRAVEL + 84)
CHIP = QRectF(skin.STRIP_W - 33, skin.TICK.y(), 20, 20)
TICK_HIT = QRectF(skin.TICK.x() - 4, skin.TICK.y() - 4, 66, 28)

def knob_to_span(k: float) -> float:
    """RANGE knob: quarter range at the left stop, x1 at noon, x4 at the right stop"""
    return 4.0 ** (2.0 * k - 1.0)


class StripWidget(QWidget):
    """A strip keeps two copies of its settings. 'st' is what the strip shows right now;
    'ch' is what the mdl has been told. In LIVE mode they are always the same. In SET
    mode they differ until RUN is pressed (the readout turns amber meanwhile)."""
    changed = Signal(object)            # any control moved
    faderDelta = Signal(object, float)  # this fdr moved by that much (for groups)
    menuRequested = Signal(object, object)   # this strip, where on screen to open its menu 
    stepRequested = Signal(object, int)      #wheel over the disp: next / previous thing
    layerChanged = Signal(object)       # a LAYER strip was pointed at another lyr

    def __init__(self, ch: Channel, index: int, desk):
        super().__init__()
        self.ch = ch
        self.desk = desk
        self.st = StripState(index=index)
        self.scale_f = 1.0
        self.panel_x = 0.0
        self._static = None
        self._static_key = None
        self._drag = None
        self._last = QPointF()
        self._virtual = 0.0   #where a drag would be w/ no end stops, so dragging past the top & back doesnt jump
        self._level = 0.0
        self._peak = 0.0
        self._peak_age = 0.0
        self._q = (0, 0)  # last meter reading in whole segments; the meter repaints only when this changes
        self._over_display = False
        self.setMouseTracking(True)
        self.setToolTip("Click the display to change what this strip controls.\n"
                        "Scroll the wheel over it to step to the next one.")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.sync_from_channel()
        self.set_scale(1.0)

    # ~~~~ state ~~~~
    def sync_from_channel(self):
        """make the strip show what its chan says (used when a strip is created or the desk is restored)"""
        ch, st = self.ch, self.st
        st.kind, st.name = ch.kind, ch.name
        st.value, st.mute, st.solo = ch.value, ch.mute, ch.solo
        st.grouped, st.group = ch.grouped, ch.group
        if ch.kind == "LAYER":
            st.scale, st.knob_caption = SCALE_GAIN, "LAYER"
            st.knob = ch.layer / max(1, self.desk.n_layers - 1)
        else:
            st.scale, st.knob_caption = SCALE_BIPOLAR, "RANGE"
            st.knob = 0.5 + math.log(max(ch.span, 1e-3), 4.0) / 2.0
        st.pending = False
        st.readout = self._readout()
        self.update()

    def retarget(self):
        """the strip was poitned at smth else. The fader stays where the hand left it"""
        ch, st = self.ch, self.st
        st.kind, st.name = ch.kind, ch.name
        if ch.kind == "LAYER":
            st.scale, st.knob_caption = SCALE_GAIN, "LAYER"
            st.knob = ch.layer / max(1, self.desk.n_layers - 1)
        elif st.knob_caption != "RANGE":
            st.scale, st.knob_caption = SCALE_BIPOLAR, "RANGE"
            st.knob = 0.5
        st.readout = self._readout()
        if self.desk.live:
            self.apply()
        self.update()

    def span(self) -> float:
        """the RANGE knob as a multiplier. lyr strips have no range; their knob picks the lyr"""
        return 1.0 if self.ch.kind == "LAYER" else knob_to_span(self.st.knob)

    def knob_layer(self) -> int:
        """lyr strips: the lyr the knob is pointing at"""
        return round(self.st.knob * (self.desk.n_layers - 1))

    def _readout(self) -> str:
        """the third line of the disp"""
        st = self.st
        if st.mute:
            return "MUTED"
        if self.ch.kind == "LAYER":
            return f"x{1 + st.value:.2f}"
        return f"{st.value * 10 * self.span():+.1f}"


    def apply(self):
        """copy this strip's settings into its channel, which is what gets sent to the mdl"""
        ch, st = self.ch, self.st
        ch.value, ch.span = st.value, self.span()
        ch.mute, ch.solo = st.mute, st.solo
        ch.grouped, ch.group = st.grouped, st.group
        if ch.kind == "LAYER" and ch.layer != self.knob_layer():
            ch.layer = self.knob_layer()
            self.layerChanged.emit(self)
        if st.pending:
            st.pending = False
            self._upd(skin.R_DISPLAY)


    def _touch(self):
        """Something on the strip changed. Refresh the disp, & in LIVE mode send it straight
        to the mdl. In SET mode just mark it as waiting."""
        st = self.st
        if self.ch.kind == "LAYER":
            st.name = f"LAYER {self.knob_layer():02d}"
            self.ch.name = st.name
        st.readout = self._readout()
        if self.desk.live:
            self.apply()
        else:
            st.pending = True
        self._upd(skin.R_DISPLAY)
        self.changed.emit(self)

    def set_fader(self, value: float, propagate: bool = True):
        """move the fdr. If the strip is in a group, the desk then moves the rest of the group by the same amount"""
        value = max(-1.0, min(1.0, value))
        delta = value - self.st.value
        if not delta:
            return
        self._upd(skin.cap_rect(self.st.value))
        self.st.value = value
        self._upd(skin.cap_rect(value))
        self._touch()
        if propagate and self.st.grouped:
            self.faderDelta.emit(self, delta)

    def set_knob(self, k: float):
        """turn the knob: 0 is the left stop, 1 the right stop"""
        k = max(0.0, min(1.0, k))
        if k == self.st.knob:
            return
        self.st.knob = k
        self._upd(skin.R_KNOB)
        self._touch()

    # ---- meters ----
    def tick(self, dt: float, running: bool):
        """Called abt 60 times a second. Meter ballistics: the level jumps up fast & falls back
        slowly, & a peak marker hangs for a moment b4 dropping, like a real meter."""
        target = self.ch.meter if running else 0.0
        lvl = self._level
        if target > lvl:
            lvl += (target - lvl) * min(1.0, dt * 28)
        else:
            lvl = max(target, lvl - dt * 1.3)
        if lvl >= self._peak:
            self._peak, self._peak_age = lvl, 0.0
        else:
            self._peak_age += dt
            if self._peak_age > 0.9:
                self._peak = max(lvl, self._peak - dt * 0.8)
        self._level = lvl
        q = (round(lvl * skin.METER_SEGS), round(self._peak * skin.METER_SEGS))
        if q != self._q:
            self._q = q
            self.st.level, self.st.peak = lvl, self._peak
            self._upd(skin.R_METER)

    # ~~~~ painting ~~~~
    def set_scale(self, s: float):
        """resize the strip when the desk is scaled to fit the window"""
        self.scale_f = s
        self.setFixedSize(round(skin.STRIP_W * s), round(skin.STRIP_H * s))
        self.update()

    def _upd(self, r: QRectF):
        """ask Qt to repaint one area of the strip (given in desk px)"""
        s = self.scale_f
        self.update(QRectF(r.x() * s, r.y() * s, r.width() * s, r.height() * s)
                    .toAlignedRect().adjusted(-2, -2, 2, 2))

    def _build_static(self):
        """paint everything that never moves into one image. Redone only when the strip's size or kind changes"""
        dpr = self.devicePixelRatioF()
        pm = QPixmap(max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(QColor(0, 0, 0))
        p = QPainter(pm)
        p.setRenderHints(HINTS)
        p.scale(self.scale_f, self.scale_f)
        p.save()
        p.translate(-self.panel_x, -skin.HEADER_H)
        skin.paint_panel(p, QRectF(0, 0, skin.PANEL_W, skin.PANEL_H),
                         only=QRectF(self.panel_x, skin.HEADER_H, skin.STRIP_W, skin.STRIP_H))
        p.restore()
        skin.paint_groove(p, 0.6, 4, skin.STRIP_H - 4)
        skin.paint_strip_static(p, self.st)
        p.end()
        return pm


    def paintEvent(self, ev):
        st = self.st
        key = (self.width(), self.height(), self.devicePixelRatioF(), st.kind, st.index,
               st.scale, st.knob_caption, self.panel_x)
        if key != self._static_key:
            self._static, self._static_key = self._build_static(), key
        p = QPainter(self)
        # stamp down the cached image, then paint only the moving parts on top
        p.drawPixmap(0, 0, self._static)
        p.setRenderHints(HINTS)
        s = self.scale_f
        p.scale(s, s)
        r = ev.rect()
        skin.paint_strip_live(p, st, QRectF(r.x() / s, r.y() / s, r.width() / s, r.height() / s))
        p.end()

    # mouse stuff. touch at your own risk
    # --- mouse
    def _pt(self, ev) -> QPointF:
        """the mouse pos in desk pixels, whatever the current scale"""
        return ev.position() / self.scale_f

    def _on_knob(self, pt: QPointF) -> bool:
        """is this pt on the knob?"""
        return math.hypot(pt.x() - skin.KNOB_C.x(), pt.y() - skin.KNOB_C.y()) <= skin.KNOB_R + 13

    def mousePressEvent(self, ev):
        """work out which part was clicked & act on it"""
        pt = self._pt(ev)
        if ev.button() == Qt.MouseButton.RightButton:
            self.menuRequested.emit(self, ev.globalPosition().toPoint())
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        st = self.st
        if skin.DISPLAY.contains(pt):
            s = self.scale_f
            below = QPointF(skin.DISPLAY.left() * s, (skin.DISPLAY.bottom() + 3) * s).toPoint()
            self.menuRequested.emit(self, self.mapToGlobal(below))
        elif skin.BTN_MUTE.contains(pt):
            st.mute = not st.mute
            self._upd(skin.R_BUTTONS)
            self._touch()
        elif skin.BTN_SOLO.contains(pt):
            st.solo = not st.solo
            self._upd(skin.R_BUTTONS)
            self._touch()
        elif CHIP.adjusted(-3, -3, 3, 3).contains(pt):
            st.group = GROUPS[(GROUPS.index(st.group) + 1) % len(GROUPS)]
            self._upd(skin.R_TICK)
            self._upd(skin.cap_rect(st.value))
            self._touch()
        elif TICK_HIT.contains(pt):
            st.grouped = not st.grouped
            self._upd(skin.R_TICK)
            self._upd(skin.cap_rect(st.value))
            self._touch()
        elif self._on_knob(pt):
            self._drag, self._last, self._virtual = "knob", pt, st.knob
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        elif FADER_LANE.contains(pt):
            self._drag, self._last, self._virtual = "fader", pt, st.value
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, ev):
        """Dragging a fdr or knob. The movement is relative, so grabbing the cap never makes it jump.
        Hold Shift for fine moves."""
        pt = self._pt(ev)
        if not self._drag:
            over = skin.DISPLAY.contains(pt) # the disp is a btn: show the pointy hand over it
            if over != self._over_display:
                self._over_display = over
                if over:
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                else:
                    self.unsetCursor()
            return
        dy = pt.y() - self._last.y()
        self._last = pt
        fine = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if self._drag == "fader":
            self._virtual = max(-1.15, min(1.15, self._virtual - dy / TRAVEL * 2 * (0.2 if fine else 1)))
            v = max(-1.0, min(1.0, self._virtual))
            if not fine and abs(v) < 0.018:
                v = 0.0            #center detent: snap to exactly 0 when close enough
            self.set_fader(v)
        else:
            self._virtual = max(-0.1, min(1.1, self._virtual - dy / 170 * (0.2 if fine else 1)))
            self.set_knob(self._virtual)

    def mouseReleaseEvent(self, ev):
        if self._drag:
            self._drag = None
            self._over_display = False
            self.unsetCursor()

    def mouseDoubleClickEvent(self, ev):
        """dbl-click resets: knob to noon, fdr to center"""
        pt = self._pt(ev)
        if skin.DISPLAY.contains(pt):
            return
        if self._on_knob(pt):
            if self.ch.kind != "LAYER":
                self.set_knob(0.5)
        elif FADER_LANE.contains(pt):
            self.set_fader(0.0)
        else:
            self.mousePressEvent(ev)

    def wheelEvent(self, ev):
        """Mouse wheel: nudge the fdr or knob under the pointer. Over the disp, step to the next item"""
        pt = self._pt(ev)
        steps = ev.angleDelta().y() / 120.0
        fine = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if skin.DISPLAY.contains(pt):
            if steps:
                self.stepRequested.emit(self, 1 if steps > 0 else -1)
        elif self._on_knob(pt):
            if self.ch.kind == "LAYER":
                self.set_knob(self.st.knob + math.copysign(1, steps) / max(1, self.desk.n_layers - 1))
            else:
                self.set_knob(self.st.knob + steps * (0.005 if fine else 0.025))
        elif FADER_LANE.contains(pt):
            self.set_fader(self.st.value + steps * (0.005 if fine else 0.02))
        else:
            ev.ignore()

    def reset(self):
        """fdr flat, RANGE at noon, mute & solo off. back to square 1"""
        st = self.st
        st.mute = st.solo = False
        if self.ch.kind != "LAYER":
            st.knob = 0.5
        self.update()
        if st.value:
            self.set_fader(0.0, propagate=False)
        else:
            self._touch()
