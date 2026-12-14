# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""The master section on the right of the desk: the disp, the TEMPO / HEAT /
LENGTH knobs, the LIVE / SET switch, RUN & STOP, and the SURE & RATE meters."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from . import skin
from .strip import HINTS

MASTER_W = 248
# where each part sits, in desk px from the masters top-left corner
DISPLAY = QRectF(12, 30, MASTER_W - 24, 66)
KNOB_Y = 150
KNOBS = {"tempo": QPointF(46, KNOB_Y), "heat": QPointF(124, KNOB_Y), "length": QPointF(202, KNOB_Y)}
KNOB_CAPTION = {"tempo": "TEMPO", "heat": "HEAT", "length": "LENGTH"}
# knob pos (0..1) on 1st start: ~10 toks a sec, temp 0.7, 250 toks
KNOB_DEFAULT = {"tempo": 0.576, "heat": 0.467, "length": 0.685}
BTN = {
    "live": QRectF(12, 214, 52, 28),
    "set": QRectF(70, 214, 52, 28),
    "loop": QRectF(128, 214, 52, 28),
    "seed": QRectF(186, 214, 50, 28),
    "add": QRectF(12, 254, 108, 26),
    "concept": QRectF(128, 254, 108, 26),
    "run": QRectF(14, 322, 142, 70),
    "stop": QRectF(14, 408, 142, 50),
    "write": QRectF(14, 472, 142, 30),
}
METER_SURE = QRectF(182, skin.FADER_TOP - 8, 15, skin.FADER_BOT - skin.FADER_TOP + 16)
METER_RATE = QRectF(213, skin.FADER_TOP - 8, 15, skin.FADER_BOT - skin.FADER_TOP + 16)
RUN_GREEN = QColor("#5dff9a")


class MasterWidget(QWidget):
    """the master section. It announces what was pressed; the main win does the work"""
    runClicked = Signal()
    stopClicked = Signal()
    modeChanged = Signal(bool)          #True = live
    addStripClicked = Signal()
    newConceptClicked = Signal()
    writeClicked = Signal(object)       # WRITE TO MODEL was pressed: screen pos for its menu
    settingsChanged = Signal()
    menuRequested = Signal(object)   # the disp was clicked: screen position for the desk menu

    def __init__(self, desk):
        super().__init__()
        self.desk = desk
        self.scale_f = 1.0
        self.panel_x = skin.PANEL_W - MASTER_W  # master is cut from the far right end of the stone sheet
        self.knob = dict(KNOB_DEFAULT)
        self.live = True
        self.loop = False
        self.seed_hold = True
        self.running = False
        self.status = "LOADING"
        self.detail = ""
        self._flash = ("", 0.0)         # knob val shown briefly in the disp
        self.net_lock = True            # NET LOCK: the mdl proc is refused the net
        self.net_seen = 0  # net attempts seen since the mdl loaded 
        self.sure = 0.0                 # how sure the mdl was of the last tok
        self.rate = 0.0                 # toks per second, 0..1 of 40
        self._sure_lvl = 0.0
        self._rate_lvl = 0.0
        self._static = None
        self._static_key = None
        self._drag = None
        self._last = QPointF()
        self._virtual = 0.0
        self._pressed = None
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.set_scale(1.0)

    # --- vals
    def tokens_per_second(self) -> float:
        """TEMPO knob as toks per second: 2 at the left stop up to 30. The right stop means flat out (returned as 0)."""
        k = self.knob["tempo"]
        return 0.0 if k >= 0.97 else 2.0 * 15.0 ** (k / 0.97)

    def temperature(self) -> float:
        """HEAT knob as sampling temperature, 0 to 1.5"""
        return round(self.knob["heat"] * 1.5, 2)

    def max_tokens(self) -> int:
        """LENGTH knob as the most toks one run may write, 20 to 800"""
        return int(20 * 40 ** self.knob["length"])

    def _knob_text(self, name: str) -> str:
        """what the disp shows for a moment while a knob is being turned"""
        if name == "tempo":
            t = self.tokens_per_second()
            return "TEMPO MAX" if t == 0 else f"TEMPO {t:.0f}/s"
        if name == "heat":
            return f"HEAT {self.temperature():.2f}"
        return f"LENGTH {self.max_tokens()}"

    def set_status(self, status: str, detail: str = ""):
        """set the display's big line (LOADING, READY, RUNNING) & the small line under it"""
        if (status, detail) != (self.status, self.detail):
            self.status, self.detail = status, detail
            self.update()

    def set_net(self, lock: bool, seen: int):
        """set the small network tag at the top of the disp."""
        if (lock, seen) != (self.net_lock, self.net_seen):
            self.net_lock, self.net_seen = lock, seen
            self.update()

    def set_running(self, running: bool):
        """light up RUN (or not)"""
        self.running = running
        self.update()

    ## meters ##
    def tick(self, dt: float):
        """Called abt 60 times a second: ease the two meters towards their targets, and clear
        the knob read-out when its time is up."""
        changed = False
        for attr, target in (("_sure_lvl", self.sure if self.running else 0.0),
                             ("_rate_lvl", self.rate if self.running else 0.0)):
            lvl = getattr(self, attr)
            new = lvl + (target - lvl) * min(1.0, dt * 22) if target > lvl else max(target, lvl - dt * 1.3)
            if round(new * skin.METER_SEGS) != round(lvl * skin.METER_SEGS):
                changed = True
            setattr(self, attr, new)
        if self._flash[0] and time.monotonic() > self._flash[1]:
            self._flash = ("", 0.0)
            changed = True
        if changed:
            self.update()

    # ---- painting ----
    def set_scale(self, s: float):
        self.scale_f = s
        self.setFixedSize(round(MASTER_W * s), round(skin.STRIP_H * s))
        self.update()

    def _build_static(self):
        """paint everything that never moves into 1 image so its not redone 60x a sec"""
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
                         only=QRectF(self.panel_x, skin.HEADER_H, MASTER_W, skin.STRIP_H))
        p.restore()
        # heavier seam where the master section bolts on
        skin.paint_groove(p, 0.6, 4, skin.STRIP_H - 4)
        skin.paint_groove(p, 3.2, 4, skin.STRIP_H - 4)
        skin.paint_screw(p, QPointF(20, 14), turn=20)
        skin.paint_screw(p, QPointF(MASTER_W - 20, 14), turn=47)
        skin.paint_screw(p, QPointF(20, skin.STRIP_H - 11), turn=71)
        skin.paint_screw(p, QPointF(MASTER_W - 20, skin.STRIP_H - 11), turn=5)
        skin.paint_display_frame(p, DISPLAY)
        for name, c in KNOBS.items():
            skin.paint_knob_body(p, c, skin.VIOLET, KNOB_CAPTION[name])
        p.setPen(QPen(QColor(0, 0, 0, 220), 1))
        p.drawLine(QPointF(10, 292), QPointF(MASTER_W - 10, 292))
        p.setPen(QPen(QColor(210, 190, 255, 24), 1))
        p.drawLine(QPointF(10, 293), QPointF(MASTER_W - 10, 293))
        for r, cap in ((METER_SURE, "SURE"), (METER_RATE, "RATE")):
            skin.paint_meter_frame(p, r)
            skin.label(p, QRectF(r.center().x() - 20, r.bottom() + 8, 40, 12), cap,
                       skin.mono(8.5, True, 1.2), skin.TEXT_DIM)
        skin.paint_logo(p, QPointF(85, 590), 62)
        # name plate
        r = QRectF(14, 752, MASTER_W - 28, 26)
        skin.soft_rrect(p, r.translated(0, 2), 3, 3, QColor(0, 0, 0, 200))
        p.fillPath(skin.rrect(r, 3), QColor("#1d1727"))
        p.save()
        p.setClipPath(skin.rrect(r, 3))
        p.drawImage(r.topLeft(), skin.brushed_tex(int(r.width()), int(r.height()), skin._dpr(p), 29, True, 13.0))
        p.restore()
        p.setPen(QPen(QColor(0, 0, 0, 220), 0.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(skin.rrect(r, 3))
        skin.label(p, r, "MASTER", skin.sans(13, QFont.Weight.Bold, 3.0), skin.TEXT)
        p.end()
        return pm

    def paintEvent(self, _ev):
        key = (self.width(), self.height(), self.devicePixelRatioF())
        if key != self._static_key:
            self._static, self._static_key = self._build_static(), key
        p = QPainter(self)
        p.drawPixmap(0, 0, self._static)
        p.setRenderHints(HINTS)
        p.scale(self.scale_f, self.scale_f)

        # disp
        inner = DISPLAY.adjusted(1.6, 1.6, -1.6, -1.6)
        p.save()
        p.setClipPath(skin.rrect(inner, 3.6))
        mode_c = skin.VIOLET if self.live else skin.SOLO_AMBER
        dot = QPointF(inner.x() + 10, inner.y() + 12.5)
        skin.soft_rrect(p, QRectF(dot.x() - 3, dot.y() - 3, 6, 6), 3, 4, skin.rgba(mode_c, 170), additive=True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(skin.mix(mode_c, QColor("white"), 0.35))
        p.drawEllipse(dot, 2.4, 2.4)
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        skin.label(p, QRectF(inner.x() + 17, inner.y() + 5, 150, 15),
                   "LIVE" if self.live else "SET AND RUN", skin.mono(9.5, True, 1.4),
                   skin.mix(mode_c, skin.TEXT, 0.25), left, engrave=False)
        skin.paint_chevron(p, QPointF(inner.right() - 11, inner.y() + 12.5), skin.mix(mode_c, skin.TEXT, 0.25))
        # net tag: violet = locked & quiet, amber = lock off, red w/ a count = it tried smth
        net_c = skin.MUTE_RED if self.net_seen else skin.VIOLET_LT if self.net_lock else skin.SOLO_AMBER
        net_t = f"NET {self.net_seen}" if self.net_seen else "NET LOCK" if self.net_lock else "NET OPEN"
        skin.label(p, QRectF(inner.right() - 92, inner.y() + 5, 72, 15), net_t, skin.mono(8.5, True, 1.0),
                   net_c, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, engrave=False)
        status_c = RUN_GREEN if self.running else skin.TEXT
        skin.soft_rrect(p, QRectF(inner.x() + 30, inner.y() + 24, inner.width() - 60, 16), 8, 12,
                        skin.rgba(status_c if self.running else skin.VIOLET, 40), additive=True)
        skin.label(p, QRectF(inner.x() + 4, inner.y() + 21, inner.width() - 8, 20), self.status,
                   skin.mono(14, True, 1.0), status_c, engrave=False)
        line3 = self._flash[0] or self.detail
        skin.label(p, QRectF(inner.x() + 4, inner.y() + 41, inner.width() - 8, 17), line3,
                   skin.mono(11.5), skin.VIOLET_LT, engrave=False)
        p.restore()

        for name, c in KNOBS.items():
            skin.paint_knob_live(p, c, self.knob[name], skin.VIOLET)

        b = BTN
        skin.paint_button(p, b["live"], "LIVE", skin.VIOLET, self.live)
        skin.paint_button(p, b["set"], "SET", skin.SOLO_AMBER, not self.live)
        skin.paint_button(p, b["loop"], "LOOP", skin.KIND_COLOR["LAYER"], self.loop)
        skin.paint_button(p, b["seed"], "SEED", skin.MAGENTA, self.seed_hold)
        skin.paint_button(p, b["add"], "ADD STRIP", skin.VIOLET, self._pressed == "add", 9.5)
        skin.paint_button(p, b["concept"], "NEW CONCEPT", skin.MAGENTA, self._pressed == "concept", 9.5)
        skin.paint_button(p, b["run"], "RUN", RUN_GREEN, self.running or self._pressed == "run", 22)
        skin.paint_button(p, b["stop"], "STOP", skin.MUTE_RED, self._pressed == "stop", 16)
        skin.paint_button(p, b["write"], "WRITE TO MODEL", skin.SOLO_AMBER, self._pressed == "write", 9.5)

        skin.paint_meter_live(p, self._sure_lvl, 0.0, METER_SURE)
        skin.paint_meter_live(p, self._rate_lvl, 0.0, METER_RATE)
        p.end()

    # --- mouse
    def _pt(self, ev) -> QPointF:
        return ev.position() / self.scale_f

    def _knob_at(self, pt: QPointF):
        for name, c in KNOBS.items():
            if math.hypot(pt.x() - c.x(), pt.y() - c.y()) <= skin.KNOB_R + 13:
                return name
        return None

    def _set_knob(self, name: str, k: float):
        k = max(0.0, min(1.0, k))
        if k != self.knob[name]:
            self.knob[name] = k
            self._flash = (self._knob_text(name), time.monotonic() + 1.6)
            self.settingsChanged.emit()
            self.update()

    def mousePressEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        pt = self._pt(ev)
        if DISPLAY.contains(pt):
            s = self.scale_f
            self.menuRequested.emit(self.mapToGlobal(QPointF(DISPLAY.left() * s, (DISPLAY.bottom() + 3) * s).toPoint()))
            return
        name = self._knob_at(pt)
        if name:
            self._drag, self._last, self._virtual = name, pt, self.knob[name]
            self._flash = (self._knob_text(name), time.monotonic() + 1.6)
            self.setCursor(Qt.CursorShape.SizeVerCursor)
            self.update()
            return
        for key, r in BTN.items():
            if r.contains(pt):
                self._pressed = key
                self._click(key)
                self.update()
                return

    def _click(self, key: str):
        """A btn was pressed: flip its switch, or announce it to the main win"""
        if key in ("live", "set"):
            live = key == "live"
            if live != self.live:
                self.live = live
                self.modeChanged.emit(live)
        elif key == "loop":
            self.loop = not self.loop
        elif key == "seed":
            self.seed_hold = not self.seed_hold
        elif key == "add":
            self.addStripClicked.emit()
        elif key == "concept":
            self.newConceptClicked.emit()
        elif key == "run":
            self.runClicked.emit()
        elif key == "stop":
            self.stopClicked.emit()
        elif key == "write":
            r, s = BTN["write"], self.scale_f
            self.writeClicked.emit(self.mapToGlobal(QPointF(r.left() * s, (r.bottom() + 3) * s).toPoint()))

    def mouseMoveEvent(self, ev):
        if not self._drag:
            return
        pt = self._pt(ev)
        dy = pt.y() - self._last.y()
        self._last = pt
        fine = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self._virtual = max(-0.1, min(1.1, self._virtual - dy / 170 * (0.2 if fine else 1)))
        self._set_knob(self._drag, self._virtual)

    def mouseReleaseEvent(self, _ev):
        if self._drag:
            self._drag = None
            self.unsetCursor()
        if self._pressed:
            self._pressed = None
            self.update()

    def mouseDoubleClickEvent(self, ev):
        """dbl-click a knob to put it back to dflt"""
        name = self._knob_at(self._pt(ev))
        if name:
            self._set_knob(name, KNOB_DEFAULT[name])
        else:
            self.mousePressEvent(ev)

    def wheelEvent(self, ev):
        name = self._knob_at(self._pt(ev))
        if not name:
            ev.ignore()
            return
        fine = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self._set_knob(name, self.knob[name] + ev.angleDelta().y() / 120.0 * (0.005 if fine else 0.025))
