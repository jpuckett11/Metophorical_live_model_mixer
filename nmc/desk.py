# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""The desk: the title bar, the row of chan strips (it scrolls sideways when
there are many), and the master section fixed on the right. It also runs the
meter clock & scales everything to fit the win."""
from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from . import skin
from .channel import Channel
from .master import MASTER_W, MasterWidget
from .strip import HINTS, StripWidget


class HeaderWidget(QWidget):
    """the title bar. Clicking the mdl name on the right opens the mdl drop-down"""
    clicked = Signal(object)        # the mdl name was clicked: screen position for its menu

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setToolTip("Click the model name to switch model.")
        self.scale_f = 1.0
        self.model = ""
        self._pm = None
        self._key = None
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def set_model(self, name: str):
        self.model = name
        self.update()

    def mouseMoveEvent(self, ev):
        if ev.position().x() > self.width() - 340 * self.scale_f:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()


    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and ev.position().x() > self.width() - 340 * self.scale_f:
            self.clicked.emit(self.mapToGlobal(QPointF(self.width() - 230 * self.scale_f, self.height() - 4).toPoint()))

    def paintEvent(self, _ev):
        key = (self.width(), self.height(), self.devicePixelRatioF(), self.model, self.scale_f)
        if key != self._key:
            dpr = self.devicePixelRatioF()
            pm = QPixmap(max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr)))
            pm.setDevicePixelRatio(dpr)
            pm.fill(QColor(0, 0, 0))
            p = QPainter(pm)
            p.setRenderHints(HINTS)
            p.scale(self.scale_f, self.scale_f)
            w = self.width() / self.scale_f
            skin.paint_panel(p, QRectF(0, 0, skin.PANEL_W, skin.PANEL_H),
                             only=QRectF(0, 0, w, skin.HEADER_H))
            skin.paint_header(p, QRectF(0, 0, w, skin.HEADER_H), self.model)
            p.end()
            self._pm, self._key = pm, key
        p = QPainter(self)
        p.drawPixmap(0, 0, self._pm)
        p.end()


class FillerWidget(QWidget):
    """blank plates covering the unused width of the desk, like empty rack slots"""

    def __init__(self):
        super().__init__()
        self.scale_f = 1.0
        self.panel_x = 0.0
        self._pm = None
        self._key = None
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def paintEvent(self, _ev):
        key = (self.width(), self.height(), self.devicePixelRatioF(), self.scale_f, self.panel_x)
        if key != self._key:
            dpr = self.devicePixelRatioF()
            pm = QPixmap(max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr)))
            pm.setDevicePixelRatio(dpr)
            pm.fill(QColor(0, 0, 0))
            p = QPainter(pm)
            p.setRenderHints(HINTS)
            p.scale(self.scale_f, self.scale_f)
            w = self.width() / self.scale_f
            p.save()
            p.translate(-self.panel_x, -skin.HEADER_H)
            skin.paint_panel(p, QRectF(0, 0, skin.PANEL_W, skin.PANEL_H),
                             only=QRectF(self.panel_x, skin.HEADER_H, w, skin.STRIP_H))
            p.restore()
            x, i = 0.0, 0
            while x < w:
                skin.paint_groove(p, x + 0.6, 4, skin.STRIP_H - 4)
                if x + skin.STRIP_W <= w + 1:
                    skin.paint_screw(p, QPointF(x + skin.STRIP_W / 2, 14), turn=17 * i + 5)
                    skin.paint_screw(p, QPointF(x + skin.STRIP_W / 2, skin.STRIP_H - 11), turn=29 * i + 40)
                x += skin.STRIP_W
                i += 1
            p.end()
            self._pm, self._key = pm, key
        p = QPainter(self)
        p.drawPixmap(0, 0, self._pm)
        p.end()

class Desk(QWidget):
    """owns the strips & the master section. The main win litens to the sigs below."""
    stripMenu = Signal(object, object)   # strip, screen position
    stripStep = Signal(object, int)      # strip, +1 / -1
    modelMenu = Signal(object)           # screen pos
    channelsChanged = Signal()      # strips added, removed or re-pointed
    valuesChanged = Signal()        # a fdr, knob or switch moved

    def __init__(self):
        super().__init__()
        self.live = True
        self.running = False
        self.n_layers = 36
        self.strips: list[StripWidget] = []
        self.scale_f = 1.0

        self.header = HeaderWidget()
        self.master = MasterWidget(self)
        self.row = QWidget()
        self.row_layout = QHBoxLayout(self.row)
        self.row_layout.setContentsMargins(0, 0, 0, 0)
        self.row_layout.setSpacing(0)
        self.row_layout.setSizeConstraint(QHBoxLayout.SizeConstraint.SetFixedSize)
        self.filler = FillerWidget()
        self.row_layout.addWidget(self.filler)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.row)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self.scroll, 1)
        body.addWidget(self.master, 0, Qt.AlignmentFlag.AlignTop)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.header)
        lay.addLayout(body, 1)

        self.master.modeChanged.connect(self._mode_changed)
        self.header.clicked.connect(self.modelMenu)
        self._last_tick = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)   # every 16 ms = ~60 fps
        self.setMinimumHeight(round((skin.HEADER_H + skin.STRIP_H) * 0.5) + 14)

    # ~~~~ strips ~~~~
    def add_strip(self, ch: Channel) -> StripWidget:
        """add a strip at the right-hand end & connect its sigs."""
        s = StripWidget(ch, len(self.strips) + 1, self)
        s.panel_x = len(self.strips) * skin.STRIP_W  # which slice of the stone sheet this strip shows
        s.set_scale(self.scale_f)
        s.faderDelta.connect(self._group_move)
        s.menuRequested.connect(self.stripMenu)
        s.stepRequested.connect(self.stripStep)
        s.layerChanged.connect(lambda _s: self.channelsChanged.emit())
        s.changed.connect(lambda _s: self.valuesChanged.emit())
        self.strips.append(s)
        self.row_layout.insertWidget(self.row_layout.count() - 1, s)     # blank plates go last
        self.channelsChanged.emit()
        self._rescale()
        return s

    def remove_strip(self, strip: StripWidget):
        """take a strip off the desk & renumber the rest"""
        if strip not in self.strips:
            return
        self.strips.remove(strip)
        self.row_layout.removeWidget(strip)
        strip.hide()
        strip.deleteLater()
        self._renumber()
        self.channelsChanged.emit()
        self._rescale()

    def move_strip(self, strip: StripWidget, d: int):
        """shift a strip one place left (-1) or right (+1)"""
        if strip not in self.strips:
            return
        at = self.strips.index(strip)
        to = max(0, min(len(self.strips) - 1, at + d))
        if to == at:
            return
        self.strips.insert(to, self.strips.pop(at))
        self.row_layout.removeWidget(strip)
        self.row_layout.insertWidget(to, strip)
        self._renumber()
        self.channelsChanged.emit()

    def _renumber(self):
        """after strips are added, removed or moved: fix the numbers on their plates & their slice of the stone"""
        for i, s in enumerate(self.strips):
            s.st.index = i + 1
            s.panel_x = i * skin.STRIP_W
            s.update()

    def clear(self):
        """remove every strip. all of em"""
        for s in list(self.strips):
            self.row_layout.removeWidget(s)
            s.hide()
            s.deleteLater()
        self.strips = []
        self.channelsChanged.emit()
        self._rescale()

    def channels(self) -> list[Channel]:
        """the chan behind every strip, left to right. This is what gets sent to the mdl"""
        return [s.ch for s in self.strips]

    def apply_all(self):
        """send every strip's settings to the mdl (what RUN does in SET mode)"""
        for s in self.strips:
            s.apply()

    def _group_move(self, src: StripWidget, delta: float):
        """A grouped fdr moved: move every other fdr in the same group by the same amount"""
        for s in self.strips:
            if s is not src and s.st.grouped and s.st.group == src.st.group:
                s.set_fader(s.st.value + delta, propagate=False)

    def _mode_changed(self, live: bool):
        """LIVE / SET was switched. Going back to LIVE sends anything that was waiting"""
        self.live = live
        if live:
            self.apply_all()

    # ------------------ meters
    def _tick(self):
        """meter clock. tick tock"""
        now = time.monotonic()
        dt = min(0.1, now - self._last_tick)
        self._last_tick = now
        for s in self.strips:
            s.tick(dt, self.running)
        self.master.tick(dt)

    # --- sizing
    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._rescale()

    def _rescale(self):
        """Fit the desk to the win. Pick the biggest scale (2% steps, 50% to 160%) at which the
        full height fits, allow for the scroll bar if the strips are wider than the window, &
        size the blank plates to fill whatever width is left."""
        full = skin.HEADER_H + skin.STRIP_H
        bar = self.scroll.horizontalScrollBar().sizeHint().height()

        def fit(h):
            return max(0.5, min(1.6, int(h / full / 0.02) * 0.02))

        s = fit(self.height())
        need = len(self.strips) * round(skin.STRIP_W * s) + round(MASTER_W * s)
        if need > self.width():
            s = fit(self.height() - bar)
        if abs(s - self.scale_f) > 1e-6:
            self.scale_f = s
            self.header.scale_f = s
            for st in self.strips:
                st.set_scale(s)
            self.master.set_scale(s)
        self.header.setFixedHeight(round(skin.HEADER_H * self.scale_f))
        self.header.update()
        s = self.scale_f
        strips_w = len(self.strips) * round(skin.STRIP_W * s)
        spare = self.width() - round(MASTER_W * s) - strips_w
        self.filler.scale_f = s
        self.filler.panel_x = len(self.strips) * skin.STRIP_W
        self.filler.setFixedSize(max(0, spare), round(skin.STRIP_H * s))
        self.filler.setVisible(spare > 0)
