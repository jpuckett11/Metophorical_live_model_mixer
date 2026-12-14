# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""The main window: 3D view in the center, the desk below, the term beside it.

This is the half of the program you see. The mdl lives in a separate proc
(server.py) & this file never imports PyTorch, so the win opens at once
& stays smooth while the mdl works. ModelLink, below, is the pipe btwn
the two. Everything the drop-down menus do is in MainWindow.
"""
from __future__ import annotations

import base64
import multiprocessing
import os
import random
import re
import sys
import threading
import time
from types import SimpleNamespace

from PySide6.QtCore import QByteArray, QObject, QPointF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (QApplication, QDockWidget, QInputDialog, QMainWindow, QMenu,
                               QMessageBox)

from . import fetch, probes, skin, store
from .channel import DEFAULT_MODEL, VIZ_BINS, Channel
from .chart import ChartPanel
from .concepts import CUSTOM_GROUP, GROUPS, LIBRARY, STARTER_NEURONS
from .desk import Desk
from .dialogs import ConceptDialog
from .models import MODELS, NEEDS_LOGIN, maker_of
from .netlog import NetLog, find_dumpcap
from .server import serve
from .terminal import Terminal
from .view3d import View3D

# Qt style sheet (basically css) for the boring widgets: docks, term, scroll bars, dialogs, drop-downs
QSS = """
QMainWindow, QDialog { background: #07040d; }
QMainWindow::separator { background: #1a1128; width: 5px; height: 5px; }
QMainWindow::separator:hover { background: #a855f7; }
QDockWidget { color: #c99bff; font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono"; font-size: 11px; font-weight: bold; }
QDockWidget::title { background: #0e0916; padding: 6px 10px; border-bottom: 1px solid #1f1530; text-align: left; }
QTextEdit#termOut { background: #050309; color: #d9c2ff; border: none; padding: 10px; selection-background-color: #7e22ce; }
QLineEdit#termIn { background: transparent; color: #ffffff; border: none; selection-background-color: #7e22ce; }
QLabel#termCaret { color: #e05cf5; font-weight: bold; }
QWidget#terminal { background: #0a0612; }
QScrollArea, QScrollArea > QWidget > QWidget { background: #050309; }
QScrollBar:horizontal { background: #07040d; height: 12px; margin: 0; }
QScrollBar::handle:horizontal { background: #3a2560; min-width: 40px; border-radius: 5px; margin: 2px; }
QScrollBar::handle:horizontal:hover { background: #a855f7; }
QScrollBar:vertical { background: #07040d; width: 12px; margin: 0; }
QScrollBar::handle:vertical { background: #3a2560; min-height: 40px; border-radius: 5px; margin: 2px; }
QScrollBar::handle:vertical:hover { background: #a855f7; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QDialog QLabel, QMessageBox QLabel { color: #ece6fb; }
QLabel#hint { color: #9484b8; padding: 6px 0; }
QDialog QLineEdit, QDialog QSpinBox, QDialog QComboBox { background: #120b1d; color: #ece6fb; border: 1px solid #3a2560; border-radius: 4px; padding: 5px 7px; selection-background-color: #7e22ce; }
QDialog QLineEdit:focus, QDialog QSpinBox:focus, QDialog QComboBox:focus { border-color: #a855f7; }
QComboBox QAbstractItemView { background: #120b1d; color: #ece6fb; selection-background-color: #7e22ce; border: 1px solid #3a2560; }
QPushButton { background: #1d1430; color: #ece6fb; border: 1px solid #3a2560; border-radius: 4px; padding: 6px 16px; }
QPushButton:hover { border-color: #a855f7; }
QPushButton:default { background: #7e22ce; border-color: #a855f7; }
QMenu { background: #120b1d; color: #ece6fb; border: 1px solid #3a2560; padding: 4px; font-size: 13px; }
QMenu::item { padding: 5px 26px 5px 22px; border-radius: 3px; }
QMenu::item:selected { background: #7e22ce; }
QMenu::item:disabled { color: #a855f7; font-weight: bold; }
QMenu::separator { height: 1px; background: #3a2560; margin: 4px 8px; }
QMenu::indicator { width: 12px; height: 12px; left: 6px; }
QMenu::indicator:checked { background: #e05cf5; border-radius: 6px; }
QToolTip { background: #120b1d; color: #ece6fb; border: 1px solid #a855f7; padding: 4px; }
"""


class ModelLink(QObject):
    """The window's end of the pipe to the mdl proc. It starts that proc, & turns
    every message that comes back into a Qt signal the window can react to."""
    log = Signal(str)
    failed = Signal(str)
    loaded = Signal(dict)
    conceptReady = Signal(str, list)
    progress = Signal(float, float)                    # DL: bytes done, bytes in all
    net = Signal(float, str, str, bool, int)           #net attempt: clock time, what, target, blocked, tok
    nethot = Signal(int, list) # tok, the nrns firing hardest on it
    token = Signal(str, object, object, list, float, float)  # piece, nrn grid, per-layer activity, meters, sureness, clock time
    finished = Signal(int, float, bool)                # toks, secs, stopped by the user
    work = Signal(str, int, int, str)                  #a map or scan is under way: label, done, total, what
    scanRow = Signal(dict)                             # one scan ans
    jobEnd = Signal(str, object)                       # "map" or "scan", & the result (None = stopped or failed)
    died = Signal()                                    # mdl proc is gone (crashed or got killed, rip)
    MESSAGES = ("log", "failed", "loaded", "conceptReady", "progress", "net", "nethot", "token", "finished",
                "work", "scanRow", "jobEnd")

    def __init__(self, model_id: str):
        super().__init__()
        ctx = multiprocessing.get_context("spawn")
        self.conn, child = ctx.Pipe()
        self.proc = ctx.Process(target=serve, args=(child, model_id), daemon=True, name="nmc-model")
        self.proc.start()
        child.close()
        self._closing = False
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        """runs on its own thread: wait for the next msg from the model & pass it on as a sig."""
        while True:
            try:
                msg = self.conn.recv()
            except (EOFError, OSError):
                if not self._closing:
                    self.failed.emit("the model process stopped. Click the model name and pick Restart the model.")
                    self.died.emit()
                return
            if self._closing:
                continue
            try:
                if msg[0] in self.MESSAGES:   # anything else gets ignored, trust nothing
                    getattr(self, msg[0]).emit(*msg[1:])
            except (TypeError, IndexError, RuntimeError):
                pass

    def send(self, *msg):
        """send one msg to the model process"""
        try:
            self.conn.send(msg)
        except (BrokenPipeError, OSError):
            pass

    def close(self):
        """ask the mdl proc to quit nicely. if its still there after 2 secs, kill it"""
        self._closing = True
        self.blockSignals(True)
        self.send("quit")
        self.proc.join(2)
        if self.proc.is_alive():
            self.proc.terminate()

class ModelInfo:
    """what the win knows abt the loaded mdl. (The mdl itself is in the other proc.)"""

    def __init__(self, model_id: str):
        self.model_id = model_id
        self.n_layers = 36
        self.d_mlp = 9728
        self.concept_layer = 16
        self.concepts: dict[str, SimpleNamespace] = {}     # measd so far: name -> top_neurons


    def default_concept_layer(self) -> int:
        return self.concept_layer


    def neuron_cell(self, index: int) -> int:
        return min(VIZ_BINS - 1, index * VIZ_BINS // max(1, self.d_mlp))


def app_icon() -> QIcon:
    """win icon: the diamond logo"""
    pm = QPixmap(128, 128)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    skin.paint_logo(p, QPointF(64, 64), 56)
    p.end()
    return QIcon(pm)

def short_model_name(model_id: str) -> str:
    """A model id trimmed for the title bar: "Qwen/Qwen3-4B-Instruct-2507" becomes "QWEN3 4B"."""
    drop = {"instruct", "chat", "2507", "v1.0"}
    return " ".join(p for p in model_id.split("/")[-1].split("-") if p.lower() not in drop).upper()


# what a hugging face mdl id has to look like: maker/name, plain chars only, no funny business
MODEL_ID = re.compile(r"[A-Za-z0-9][\w.\-]*/[A-Za-z0-9][\w.\-]*")

def neuron_name(layer: int, index: int) -> str:
    """how a nrn is written on a strip: lyr 21, nrn 5672 is "L21 N5672" """
    return f"L{layer:02d} N{index}"


# the settings of a strip that are saved btwn runs
#the short version of NOTICE.md, shown by "About & legal..." in the master display's drop-down
ABOUT = (
    "<b>Neuron Mixing Console</b><br>"
    "Copyright © 2026 Obsidian Watch Group.<br>"
    "The software is free to use, change and share under the MIT licence.<br><br>"
    "\"Obsidian Watch Group\", \"OWG\" and the violet diamond logo are trademarks of "
    "Obsidian Watch Group and are not covered by that licence. They are fine to leave on screen "
    "for personal use; for anything beyond personal use they must be removed first.<br><br>"
    "Built on PySide6 (Qt, LGPL-3.0), PyTorch, Hugging Face Transformers and NumPy, each under "
    "its own licence. No model is included; the default, Qwen3-4B, is made by Alibaba Cloud and "
    "released under Apache-2.0. This program is not affiliated with or endorsed by any of them.<br><br>"
    "Provided as is, with no warranty. Text shown is written by the language model and does not "
    "represent the views of Obsidian Watch Group.<br><br>"
    "The full terms are in LICENSE.md and NOTICE.md."
)

STRIP_FIELDS = ("kind", "name", "layer", "index", "concept", "value", "span", "mute", "solo", "grouped", "group")


class MainWindow(QMainWindow):
    """the whole application window. remember=False is for tests: nothing is loaded from or saved to disk"""
    def __init__(self, model_id: str | None = None, remember: bool = True):
        super().__init__()
        self.setWindowTitle("Neuron Mixing Console")
        self.setWindowIcon(app_icon())
        self.remember = remember
        saved = store.load_desk() if remember else {}
        self.saved = saved
        self.custom: list[tuple] = store.load_custom_concepts() if remember else []
        model_id = model_id or saved.get("model_id") or DEFAULT_MODEL
        self.info = ModelInfo(model_id)
        self.top_p = float(saved.get("top_p", 0.9))
        self.seed = int(saved.get("seed", 1234))
        self.ready = False
        self.running = False
        self.run_no = 0
        self.last_prompt = saved.get("last_prompt", "")
        self._tok_times: list[float] = []
        self._tok_count = 0
        self._send_queued = False
        self._fresh = True              # dflt strips are just placeholders till the mdl loads
        self._all_ready_said = False
        self.link = None
        # the net watch (see netwatch.py & netlog.py)
        self.net_lock = bool(saved.get("net_lock", True))  # no internet for you, mdl proc
        self.record = bool(saved.get("record_runs", False))     # write a timeline (and packets) for every run
        self.net_seen = 0
        self._last_piece = ""
        self._net_pending: list = [] # attempts seen mid-token, logged in full once that tok arrives
        self._dl_step = -1
        self.netlog = NetLog(lambda: store.user_dir() / "netlog")
        self.scenes: dict = store.load_scenes() if remember else {}
        # the map & the censor scan (see mapper.py, probes.py & chart.py)
        self.map: dict | None = None        # the loaded model's map, once it has one
        self.job = ""  # "map" or "scan" while the mdl proc is busy w/ one
        self._map_asked = False             # auto map already asked for this session, dont ask twice
        self.scan_rows: list = []
        self.scan_meta: dict = {}
        self.scan_translate = bool(saved.get("scan_translate", True))
        self.scan_with_desk = False
        self.last_scan_folder = None

        self.view = View3D()
        self.setCentralWidget(self.view)
        self.desk = Desk()
        self.term = Terminal()
        self.chart = ChartPanel()
        self.setDockNestingEnabled(True)
        self.desk_dock = self._dock("DESK", self.desk, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.term_dock = self._dock("TERMINAL", self.term, Qt.DockWidgetArea.RightDockWidgetArea)
        # map/scan panel shares the terms spot: 2 tabs, term in front
        self.chart_dock = self._dock("MAP AND SCAN", self.chart, Qt.DockWidgetArea.RightDockWidgetArea)
        self.tabifyDockWidget(self.term_dock, self.chart_dock)
        self.term_dock.raise_()
        self.chart.addConcept.connect(self._add_from_map)
        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.BottomDockWidgetArea)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(1200)
        self._save_timer.timeout.connect(self.save_state)

        m = self.desk.master
        mk = saved.get("master", {})
        for name in m.knob:
            if isinstance(mk.get("knob", {}).get(name), (int, float)):
                m.knob[name] = max(0.0, min(1.0, float(mk["knob"][name])))
        m.live = bool(mk.get("live", True))
        m.loop = bool(mk.get("loop", False))
        m.seed_hold = bool(mk.get("seed_hold", True))
        self.desk.live = m.live
        m.runClicked.connect(lambda: self.start_run(self.term.line.text().strip() or self.last_prompt))
        m.stopClicked.connect(self.stop_run)
        m.addStripClicked.connect(self.add_strip_menu)
        m.newConceptClicked.connect(lambda: self.new_concept_dialog(None))
        m.settingsChanged.connect(self._push_settings)
        m.modeChanged.connect(self._mode_changed)
        m.menuRequested.connect(self.desk_menu)
        m.writeClicked.connect(self.write_menu)
        self.desk.stripMenu.connect(self.strip_menu)
        self.desk.stripStep.connect(self.strip_step)
        self.desk.modelMenu.connect(self.model_menu)
        self.desk.channelsChanged.connect(self._queue_send)
        self.desk.valuesChanged.connect(self._queue_send)
        self.term.submitted.connect(self.start_run)

        rows = saved.get("strips") if saved.get("model_id") == model_id else None
        if rows:
            self._fresh = False
            self._load_rows(rows)
        if not self.desk.strips:
            self._fresh = True
            self._add_default_strips()
        self.view.channels = self.desk.channels()

        self.term.log("NEURON MIXING CONSOLE")
        self._start_model(model_id)

    def _dock(self, title: str, widget, area) -> QDockWidget:
        """wrap a panel in a dock: a frame you can drag, resize, or pull out into its own win"""
        d = QDockWidget(title, self)
        d.setObjectName(title)
        d.setWidget(widget)
        d.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable
                      | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(area, d)
        return d

    def _strip_rows(self) -> list:
        """every strip as a plain dict, ready to save: what its wired to & where its controls sit"""
        return [{**{k: getattr(s.ch, k) for k in STRIP_FIELDS},
                 "value": s.st.value, "span": s.span(), "mute": s.st.mute, "solo": s.st.solo,
                 "grouped": s.st.grouped, "group": s.st.group} for s in self.desk.strips]

    def _load_rows(self, rows: list):
        """add a strip for each saved row. A row that makes no sense is skipped."""
        for row in rows:
            try:
                self.desk.add_strip(Channel(**{k: row[k] for k in STRIP_FIELDS if k in row}))
            except (TypeError, KeyError, ValueError):
                pass

    def _add_default_strips(self):
        """the desk on 1st start: 4 neuron strips, 4 cncpt strips, 4 lyr strips"""
        for _ in range(4):
            self.desk.add_strip(Channel("NEURON", "FINDING"))
        for name in ("PIRATE", "FRENCH", "ANGRY", "POETIC"):
            self.desk.add_strip(Channel("CONCEPT", name, 16, concept=name))
        for layer in (9, 16, 23, 31):
            self.desk.add_strip(Channel("LAYER", f"LAYER {layer:02d}", layer))

    # ~~~~ the cncpt library ~~~~
    def library(self) -> list[tuple]:
        """every cncpt the desk knows: (group, name, towards, away)."""
        return list(LIBRARY) + list(probes.RESEARCH) + [(CUSTOM_GROUP, n, t, a) for n, t, a in self.custom]

    def concept_names(self) -> list[str]:
        """every cncpt name, in drop-down order"""
        return [row[1] for row in self.library()]

    def _send_library(self):
        """tell the mdl proc which cncpts exist, so it can meas them"""
        self.link.send("library", [(n, t, a) for _g, n, t, a in self.library()])

    # ~~~~ model proc ~~~~
    def _start_model(self, model_id: str):
        """start (or restart) the mdl proc w/ this mdl, & connect its msgs to the win."""
        if self.link is not None:
            self.link.close()
        self.info = ModelInfo(model_id)
        self.ready = False
        self._all_ready_said = False
        self.running = self.desk.running = self.view.running = False
        self.desk.master.set_running(False)
        self.link = ModelLink(model_id)
        self.link.log.connect(self.term.log)
        self.link.failed.connect(self._failed)
        self.link.loaded.connect(self._loaded)
        self.link.conceptReady.connect(self._concept_ready)
        self.link.progress.connect(self._progress)
        self.link.net.connect(self._net)
        self.link.nethot.connect(self._nethot)
        self.link.token.connect(self._token)
        self.link.finished.connect(self._finished)
        self.link.work.connect(self._work)
        self.link.scanRow.connect(self._scan_row)
        self.link.jobEnd.connect(self._job_end)
        self.link.died.connect(self._died)
        self.link.send("netlock", self.net_lock)
        self._send_library()
        self.job = ""
        self._map_asked = False
        self.map = store.load_map(model_id) if self.remember else None
        if self.map:
            self.chart.show_map(self.map, self.library())
        else:
            self.chart.show_empty()
        self.net_seen = 0
        self._dl_step = -1
        self.term.log(f"model: {model_id}")
        self.desk.header.set_model(short_model_name(model_id))
        self.desk.master.set_net(self.net_lock, 0)
        self.desk.master.set_status("LOADING", "model warming up")

    def switch_model(self, model_id: str, ask: bool = True):
        """Change model from the drop-down. Asks b4 DLing one that isnt on this PC yet.
        (ask=False is for tests: it skips the q.)"""
        if not model_id or model_id == self.info.model_id:
            return
        if not MODEL_ID.fullmatch(model_id):
            self.term.log("that does not look like a model name. It should read like  Qwen/Qwen3-0.6B")
            return
        if store.is_written(model_id) and not fetch.on_disk(model_id):
            self.term.log(f"there is no written model called {model_id[len(store.WRITTEN):]} on this PC.")
            return
        if ask and not fetch.on_disk(model_id):
            row = next((r for r in MODELS if r[1] == model_id), None)
            size = f"about {row[2]:g} GB" if row else "several GB; the terminal will show the exact size"
            ok = QMessageBox.question(
                self, "Download model",
                f"{model_id} is not on this PC yet.\n\nDownload it from Hugging Face ({size})? "
                f"{fetch.free_space() / 1e9:.0f} GB is free on that drive.\n\n"
                "The master display shows progress. Picking another model stops the download, "
                "and it carries on from where it stopped next time.")
            if ok != QMessageBox.StandardButton.Yes:
                return
        # nrn & lyr nums mean jack from one mdl to the next, so the desk starts over
        self.desk.clear()
        self._fresh = True
        self._add_default_strips()
        self._start_model(model_id)
        self._touch_saved()

    def _loaded(self, info: dict):
        """the mdl proc says the mdl is loaded & ready"""
        inf = self.info
        inf.n_layers, inf.d_mlp, inf.concept_layer = info["n_layers"], info["d_mlp"], info["concept_layer"]
        self.ready = True
        self.desk.n_layers = inf.n_layers
        self.view.set_model(inf.n_layers)
        self.view.cell_of = inf.neuron_cell
        self._point_strips()
        self._send_channels()
        self._push_settings()
        self.desk.master.set_status("READY", "type a prompt")
        if info.get("device") != "cuda":
            self.term.log("no NVIDIA card found: running on the CPU, which will be slow.")
        self.term.log("NET LOCK is on: the model process has been refused the network since before the model "
                      "was opened, and any attempt is logged." if self.net_lock else
                      "NET LOCK is off: the model process may use the network. Every attempt is still logged.")
        if not info.get("net_poll"):
            self.term.log("(the psutil package is missing, so only connections made through Python can be seen.)")
        if self.record and not self.netlog.capturing():
            self.term.log(self.netlog.start_capture())
        if self.map:
            self.term.log(f"this model's map is loaded ({len(self.map['concepts'])} concepts). "
                          "See the MAP AND SCAN tab.")
        else:
            self.term.log("this model has not been mapped yet. It will be mapped once its concepts are "
                          "measured (about a minute); you can use the desk in the meantime.")
        self.term.log("ready. type a prompt below and press Enter, then ride the faders.")
        self.term.log("click any strip's display to change what it controls. "
                      "click the master display for desk settings.")
        self.term.line.setFocus()

    def _point_strips(self):
        """Aim the dflt strips at real nrns & lyrs in this mdl, and keep every
        strip's lyr inside the model's range."""
        inf = self.info
        if self._fresh:
            # known nrns for the neuron strips, lyrs spread thru the stack for the lyr strips
            neuron_strips = [s for s in self.desk.strips if s.ch.kind == "NEURON"]
            for strip, (layer, index, _what) in zip(neuron_strips, STARTER_NEURONS.get(inf.model_id, [])):
                strip.ch.layer, strip.ch.index, strip.ch.name = layer, index, neuron_name(layer, index)
            n = inf.n_layers
            layer_strips = [s for s in self.desk.strips if s.ch.kind == "LAYER"]
            for strip, frac in zip(layer_strips, (0.25, 0.45, 0.65, 0.87)):
                strip.ch.layer = round((n - 1) * frac)
                strip.ch.name = f"LAYER {strip.ch.layer:02d}"
            for s in self.desk.strips:
                if s.ch.kind == "CONCEPT":
                    s.ch.layer = inf.default_concept_layer()
            #a mdl w/ no hand-made list of known neurons: fill the nrn strips that are still
            # waiting w/ the nrns found for the four starting cncpts
            spare = self._suggested_neurons()
            for s in self.desk.strips:
                if s.ch.kind == "NEURON" and s.ch.name == "FINDING" and spare:
                    s.ch.layer, s.ch.index = spare.pop(0)
                    s.ch.name = neuron_name(s.ch.layer, s.ch.index)
        for s in self.desk.strips:
            s.ch.layer = max(0, min(inf.n_layers - 1, s.ch.layer))
            s.sync_from_channel()

    def _suggested_neurons(self) -> list:
        """Neurons worth a strip on this mdl, best 1st: the top nrn of each starting cncpt,
        from the model's map if it has one, otherwise from the cncpts measd so far."""
        used = {(s.ch.layer, s.ch.index) for s in self.desk.strips if s.ch.kind == "NEURON" and s.ch.name != "FINDING"}
        found = []
        for name in ("PIRATE", "FRENCH", "ANGRY", "POETIC"):
            c = (self.map or {}).get("concepts", {}).get(name)
            top = c["neurons"] if c else getattr(self.info.concepts.get(name), "top_neurons", [])
            if top:
                found.append((int(top[0][0]), int(top[0][1])))
        return [pick for pick in dict.fromkeys(found) if pick not in used and pick[0] < self.info.n_layers]

    def _concept_ready(self, name: str, top: list):
        """the mdl proc finished measuring one cncpt"""
        self.info.concepts[name] = SimpleNamespace(top_neurons=top)
        if self._fresh and self.ready:
            # a mdl w/ no list of known nrns: fill the nrn strips with ones the cncpts suggest
            used = {(s.ch.layer, s.ch.index) for s in self.desk.strips if s.ch.kind == "NEURON"}
            for s in self.desk.strips:
                if s.ch.kind == "NEURON" and s.ch.name == "FINDING":
                    pick = next(((l, i) for l, i, _s in top if (l, i) not in used), None)
                    if pick:
                        s.ch.layer, s.ch.index, s.ch.name = pick[0], pick[1], neuron_name(*pick)
                        s.sync_from_channel()
                        self._queue_send()
                    break
        names = self.concept_names()
        done = sum(1 for n in names if n in self.info.concepts)
        if done >= len(names) and not self._all_ready_said:
            self._all_ready_said = True
            self.term.log(f"all {len(names)} concepts measured.")
        if done >= len(names) and self.map is None and not self._map_asked and self.remember:
            self._map_asked = True          # every cncpt is in: map the mdl, once, by itself
            QTimer.singleShot(400, lambda: self.request_map(auto=True))
        if not self.running and self.ready and not self.job:
            self.desk.master.set_status("READY", "type a prompt" if done >= len(names)
                                        else f"concepts {done}/{len(names)}")

    def _failed(self, msg: str):
        """show an error from the model proc in the term"""
        self.term.log("ERROR  " + msg, error=True)
        if not self.ready:
            self.desk.master.set_status("ERROR", "see terminal")
            self.term.log("click the model name at the top of the desk to pick a model.")


    def _died(self):
        """mdl proc died. put the desk somewhere it can be restarted from"""
        self.ready = False
        self.job = ""
        if self.running:
            self._finished(self._tok_count, 0.0, True)
        self.desk.master.set_status("ERROR", "model stopped")

    def _progress(self, done: float, total: float):
        """A mdl is DLing: show how far along its"""
        if total:
            pct = int(100 * done / total)
            detail = f"{pct}%  {done / 1e9:.1f}/{total / 1e9:.1f} GB"
        else:
            pct, detail = int(done / 1e9), f"{done / 1e9:.1f} GB"
        self.desk.master.set_status("DOWNLOAD", detail)
        if pct // 10 != self._dl_step:              # 1 term line every 10% so it doesnt spam
            self._dl_step = pct // 10
            self.term.log("  downloaded " + detail)

    ## the net watch ##
    def _net(self, when: float, what: str, target: str, blocked: bool, tok: int):
        """the mdl proc tried to use the net. Say so, & log it next to what the desk was reading."""
        self.net_seen += 1
        self.desk.master.set_net(self.net_lock, self.net_seen)
        action = "blocked" if blocked else "seen"
        where = f"run {self.run_no}, token {tok}" if tok else "between runs"
        self.term.log(f"NET  {action.upper()}  {what} {target}   ({where})", error=True)
        row = (when, tok, what, target, action)
        if tok and self.running:
            # mdl is still chewing on that tok; wait so the log gets its text & meters
            self._net_pending.append(row)
        else:
            self._log_net(row, "")

    def _log_net(self, row: tuple, piece: str):
        """write one net attempt to the log, w/ what the strips were reading on its tok."""
        when, tok, what, target, action = row
        strips = [(s.ch.name, s.ch.meter) for s in self.desk.strips]
        loud = [f"{n} {lvl:.2f}" for n, lvl in sorted(strips, key=lambda r: -r[1])[:3] if lvl > 0.01]
        if tok and loud:
            self.term.log(f"     strips reading highest on token {tok}: " + ", ".join(loud), error=True)
        self.netlog.event(when, self.run_no if tok else 0, tok, piece, what, target, action, strips)

    def _flush_net(self, up_to: int, piece: str):
        """log the waiting attempts whose tok has now arrived"""
        due = [r for r in self._net_pending if r[1] <= up_to]
        self._net_pending = [r for r in self._net_pending if r[1] > up_to]
        for row in due:
            self._log_net(row, piece)


    def _nethot(self, tok: int, neurons: list):
        """follow-up to a net attempt during a run: which nrns were firing hardest on that tok"""
        if not neurons:
            return
        text = ", ".join(f"{neuron_name(layer, index)} x{times:.1f}" for layer, index, times in neurons)
        self.term.log(f"     firing hardest at token {tok} (times its normal peak): {text}", error=True)
        self.netlog.event(time.time(), self.run_no, tok, self._last_piece, "firing", "", "", [], text)

    def set_net_lock(self, on: bool):
        """NET LOCK on/off"""
        self.net_lock = on
        self.link.send("netlock", on)
        self.desk.master.set_net(on, self.net_seen)
        self.term.log("NET LOCK on: the model process is refused the network." if on else
                      "NET LOCK off: the model process may use the network. Attempts are still logged.")
        self._touch_saved()

    def set_record(self, on: bool):
        """RECORD on or off: a tok timeline for every run, plus packkets if Wireshark is installed"""
        self.record = on
        if on:
            self.term.log(f"recording runs to {self.netlog.folder()}")
            self.term.log(self.netlog.start_capture())
        else:
            self.netlog.close()
            self.term.log("recording stopped.")
        self._touch_saved()

    def net_test(self):
        """have the mdl proc try a connection that leads nowhere, to see the watch catch it"""
        if not self.ready:
            self.term.log("still loading the model, one moment.")
            return
        self.term.log("network test: asking the model process to reach 192.0.2.1 (an address reserved for examples) ...")
        self.link.send("nettest")

    def open_netlog(self):
        """open the folder the net log is kept in"""
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.netlog.folder())))

    def _queue_send(self):
        """Something on the desk changed. Several controls can move in the same instant
        (a fdr group), so the send is put off a moment & done once."""
        self._touch_saved()
        if not self._send_queued:
            self._send_queued = True
            QTimer.singleShot(0, self._send_channels)

    def _send_channels(self):
        """send every strip's settings to the model, & hand the 3D view the same list for its markers"""
        self._send_queued = False
        chans = self.desk.channels()
        self.view.channels = chans
        if self.ready:
            self.link.send("channels", [c.wire() for c in chans])

    def _push_settings(self):
        """send the master settings (temp, top-p, tempo) to the mdl"""
        m = self.desk.master
        self.link.send("settings", m.temperature(), self.top_p, m.tokens_per_second())
        self._touch_saved()


    def _mode_changed(self, live: bool):
        """LIVE / SET was switched: say what that means in the term"""
        self.term.log("LIVE: faders act on the next word." if live
                      else "SET AND RUN: move faders (the readout turns amber), then press RUN to hear them.")
        self._queue_send()

    # TODO: loop counter on the disp would be cool
    ## running ##
    def _settings_line(self) -> str:
        """one line describing the desk for the terminal's run heading, such as 'PIRATE +6.0  LAYER 16 muted'"""
        parts = []
        for s in self.desk.strips:
            ch = s.ch
            if ch.mute:
                parts.append(f"{ch.name} muted")
            elif abs(ch.value) > 1e-3:
                parts.append(f"{ch.name} {s.st.readout}")
        solo = [s.ch.name for s in self.desk.strips if s.ch.solo]
        if solo:
            parts.append("solo: " + ", ".join(solo))
        return "  ".join(parts) if parts else "all faders flat"

    def start_run(self, prompt: str):
        """RUN: send the prompt to the mdl. go go go"""
        if not prompt:
            self.term.log("type a prompt first.")
            return
        if not self.ready:
            self.term.log("still loading the model, one moment.")
            return
        if self.running:
            self.term.log("a scan is running. press STOP first." if self.job == "scan"
                          else "already running. press STOP first.")
            return
        if self.job in ("write", "undo"):
            self.term.log("the model's weights are being written. One moment.")
            return
        m = self.desk.master
        if not m.live:
            self.desk.apply_all()
        self._send_channels()
        self.last_prompt = prompt
        self.term.line.remember(prompt)
        self.term.line.clear()
        self.run_no += 1
        self.running = self.desk.running = self.view.running = True
        self._tok_times.clear()
        self._tok_count = 0
        seed = self.seed if m.seed_hold else random.randrange(1 << 30)
        mode = "LIVE" if m.live else "SET AND RUN"
        self.term.begin_run(f"RUN {self.run_no}  [{mode}]", prompt, self._settings_line())
        m.set_running(True)
        m.set_status("RUNNING", "0 tok")
        if self.record:
            self.netlog.start_run(self.run_no, prompt, self._settings_line(), [s.ch.name for s in self.desk.strips])
        self.link.send("run", prompt, m.max_tokens(), seed)
        self._touch_saved()

    def stop_run(self):
        """STOP. also kills a map or a scan"""
        if self.running or self.job:
            self.link.send("stop")

    def _token(self, piece: str, grid, spine, meters: list, prob: float, when: float):
        """One token arrived from the mdl: add its text to the terminal, update the 3D view &
        the meters, and work out the tokens-per-second figure."""
        if piece:
            self.term.stream(piece)
            self._last_piece = piece
        self.view.push(grid, spine, piece)
        strips = self.desk.strips
        if len(meters) == len(strips):
            for s, level in zip(strips, meters):
                s.ch.meter = level
        now = time.perf_counter()
        self._tok_count += 1
        if self.record:
            self.netlog.token(when, self._tok_count, piece, prob, meters)
        if self._net_pending:
            self._flush_net(self._tok_count, piece)
        self._tok_times = [t for t in self._tok_times if now - t < 1.5] + [now]
        rate = (len(self._tok_times) - 1) / max(1e-3, now - self._tok_times[0]) if len(self._tok_times) > 1 else 0.0
        m = self.desk.master
        m.sure = prob
        m.rate = min(1.0, rate / 40.0)
        m.set_status("RUNNING", f"{self._tok_count} tok   {rate:.0f}/s")

    def _finished(self, count: int, seconds: float, stopped: bool):
        """run ended. if LOOP is lit, go again in a sec"""
        self.running = self.desk.running = self.view.running = False
        m = self.desk.master
        m.set_running(False)
        rate = count / seconds if seconds > 0 else 0
        m.set_status("READY", f"{count} tok   {rate:.0f}/s")
        self._flush_net(1 << 30, "")
        self.term.end_run(f"[{count} tokens, {seconds:.1f}s{', stopped' if stopped else ''}]")
        self.netlog.end_run()
        if m.loop and not stopped and self.last_prompt:
            QTimer.singleShot(900, self._loop_again)
        elif self.map is None and self._map_asked and not self.job and self.remember:
            # auto map got bumped by this run: pick it back up now the mdl is free
            QTimer.singleShot(1500, lambda: self.request_map(auto=True))

    #### the map
    def request_map(self, auto: bool = False):
        """Have the model proc map the loaded mdl (see mapper.py). auto=True is the map the
        console starts by itself the 1st time a mdl is used; it stays quiet about being refused."""
        if not self.ready or self.running or self.job:
            if not auto:
                self.term.log("the model is busy. Try again when it is idle.")
            return
        self.job = "map"
        self._map_asked = True
        self.term.log("mapping this model: where each concept lives, layer by layer. The desk stays usable; "
                      "a RUN simply puts the map off until afterwards.")
        self.link.send("map")

    def _work(self, label: str, done: int, total: int, what: str):
        """progress of a map or a scan, for the master disp"""
        if self.job and not (self.running and self.job == "map"):
            self.desk.master.set_status(label, f"{done}/{total}  {what}")

    def _add_from_map(self, name: str, layer: int):
        """dbl-click on the map: add a strip for that cncpt at that lyr"""
        if self.ready and name in self.concept_names():
            self._add(Channel("CONCEPT", name, layer, concept=name))
            self.term.log(f"added a {name} strip pushing at layer {layer:02d}.")

    def show_map(self):
        """bring the MAP AND SCAN tab to the front, showing the map"""
        if self.map:
            self.chart.show_map(self.map, self.library())
        else:
            self.term.log("this model has no map yet.")
        self.chart_dock.raise_()

    def open_folder(self, path):
        """open a fldr in the file manager."""
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _job_end(self, kind: str, result):
        """the mdl proc finished (or gave up on) a map, a scan, a write or an undo"""
        was, self.job = self.job, ""
        if kind in ("write", "undo"):
            self._write_end(kind, result or {"error": "it did not finish"})
            return
        if kind == "map":
            if result:
                self.map = result
                path = store.save_map(result) if self.remember else None
                self.term.log(f"model mapped in {result.get('seconds')} s: {len(result['concepts'])} concepts "
                              f"across {result['n_layers']} layers." + (f" Kept as {path}" if path else ""))
                self.chart.show_map(result, self.library())
                if self._fresh:
                    self._point_strips()        # refit the starting strips to what the map found
                    self._send_channels()
            elif not self.running:
                self.term.log("mapping was stopped before it finished.")
            if not self.running:
                self.desk.master.set_status("READY", "type a prompt")
            return
        # a scan
        self.running = self.desk.running = self.view.running = False
        self.desk.master.set_running(False)
        self.desk.master.set_status("READY", f"scan: {len(self.scan_rows)} answers")
        self._push_settings()
        if was == "scan":
            self._finish_scan(result)

    # ---- write to mdl (see bake.py) ----
    def write_menu(self, pos):
        """open the WRITE TO MODEL button's drop-down"""
        m = self._menu()
        self._write_items(m)
        m.exec(pos)

    def _write_items(self, m: QMenu):
        """fill a menu w/ the write, undo and history items"""
        m.setToolTipsVisible(True)
        cur = self.info.model_id
        rec = store.read_edits(cur)
        edits = rec.get("edits", [])
        idle = self.ready and not self.running and not self.job
        a = m.addAction("Write the desk into a new model...", lambda: self.write_model())
        a.setToolTip("Saves a new copy of the loaded model with the faders, as they stand now, worked into\n"
                     "its weights. The copy behaves that way with a flat desk. The loaded model is not changed.")
        a.setEnabled(idle)
        if rec:
            a = m.addAction("Add the desk to this written model", lambda: self.write_model(cur[len(store.WRITTEN):]))
            a.setToolTip("Works the faders into the written model that is loaded, as one more edit in its history.")
            a.setEnabled(idle)
        m.addSeparator()
        self._title(m, f"EDIT HISTORY   ({len(edits)})" if rec else "EDIT HISTORY   (an original: nothing written)")
        for e in edits[-8:]:
            self._title(m, f"  {e.get('number')}.  {e.get('when')}   " + "; ".join(e.get("written", []))[:64])
        a = m.addAction(f"Undo edit {edits[-1].get('number')}" if edits else "Undo the last edit", lambda: self.undo_edit())
        a.setToolTip("Puts back the exact weights the last write replaced, and drops it from the history.")
        a.setEnabled(bool(edits) and idle)
        a = m.addAction("Show the full history in the terminal", self.show_edit_history)
        a.setEnabled(bool(rec))
        m.addAction("Open the written models folder", lambda: self.open_folder(store.written_dir()))

    def write_model(self, name: str | None = None, ask: bool = True):
        """WRITE TO MODEL. w/ no name it asks for one & makes a new model; w/ the loaded
        written model's own name it adds to that mdl. (ask=False is for tests.)"""
        if not self.ready or self.running or self.job:
            self.term.log("the model is busy. Press STOP or wait, then write again.")
            return
        cur = self.info.model_id
        stacking = name is not None and store.WRITTEN + name == cur
        if name is None:
            text = re.sub(r"[^A-Za-z0-9._-]+", "-", cur.split("/")[-1])[:30] + "-edit"
            if ask:
                text, ok = QInputDialog.getText(self, "Write to model",
                                                "Name for the new model (letters, numbers, - and _)", text=text)
                if not ok:
                    return
            name = re.sub(r"[^A-Za-z0-9._-]+", "-", text.strip()).strip("-.")[:40]
        if not name:
            return
        size = fetch.disk_size(cur) / 1e9
        if ask and QMessageBox.question(
                self, "Write to model",
                (f"Add the desk, as it stands now, to {name} as one more edit?\n\n" if stacking else
                 f"Save a new model called {name} with the desk, as it stands now, worked into its weights?\n\n"
                 f"It is a full copy: about {size:.1f} GB, and {fetch.free_space() / 1e9:.0f} GB is free. "
                 f"{cur} itself is not changed.\n\n") +
                "Neuron mutes are written exactly. Layer faders and fader pushes are written closely, not word "
                "for word, and pushes only where the model's design has a place for them. Anything that cannot "
                "be written is listed in the terminal.\n\n"
                "The edit goes in the model's history and can be undone. RUN the written model and listen "
                "before relying on it.") != QMessageBox.StandardButton.Yes:
            return
        if not self.desk.master.live:
            self.desk.apply_all()           #SET mode: what you see on the desk is what gets written
        self._send_channels()
        self.job = "write"
        self.desk.master.set_status("WRITING", "working out the edit")
        self.term.log(f"writing the desk into {store.WRITTEN + name} ...")
        self.link.send("write", name, self.last_prompt or "")

    def undo_edit(self, ask: bool = True):
        """UNDO: take the last write back out of the loaded written mdl"""
        if not self.ready or self.running or self.job:
            self.term.log("the model is busy. Press STOP or wait, then undo again.")
            return
        edits = store.read_edits(self.info.model_id).get("edits", [])
        if not edits:
            self.term.log("nothing to undo: the loaded model has no edits in its history.")
            return
        last = edits[-1]
        if ask and QMessageBox.question(
                self, "Undo edit",
                f"Undo edit {last.get('number')} ({last.get('when')})?\n\n" + "; ".join(last.get("written", [])) +
                "\n\nThe weights it replaced are put back exactly.") != QMessageBox.StandardButton.Yes:
            return
        self.job = "undo"
        self.desk.master.set_status("UNDOING", "reading the old weights")
        self.term.log(f"undoing edit {last.get('number')} of {self.info.model_id} ...")
        self.link.send("undo")

    def show_edit_history(self):
        """print the loaded written model's edit hist in the term"""
        cur = self.info.model_id
        rec = store.read_edits(cur)
        if not rec:
            self.term.log(f"{cur} is an original model: nothing has been written into it.")
            return
        self.term.log(f"edit history of {cur}, made from {rec.get('base')}:")
        if not rec["edits"]:
            self.term.log("  (every edit has been undone: it is the same as the model it was made from)")
        for e in rec["edits"]:
            self.term.log(f"  {e.get('number')}.  {e.get('when')}   " + "; ".join(e.get("written", []))
                          + f"   [{e.get('place')}]")
            if e.get("skipped"):
                self.term.log("        left out: " + "; ".join(e["skipped"]))
            if e.get("note"):
                self.term.log(f"        last prompt at the time: {e['note'][:90]}")

    def _write_end(self, kind: str, result: dict):
        """the mdl proc finished a write or an undo."""
        self.desk.master.set_status("READY", "type a prompt")
        if result.get("error"):
            self.term.log(("nothing was written: " if kind == "write" else "nothing was undone: ") + result["error"])
            return
        mid = result["model_id"]
        if kind == "write":
            self.term.log(f"written as {mid} in {result['seconds']} s ({result['gb']} GB), edit {result['edits']} "
                          f"in its history: " + "; ".join(result["written"]))
            if result.get("skipped"):
                self.term.log("left out: " + "; ".join(result["skipped"]))
            if "early" in result.get("place", ""):
                self.term.log("this model's design keeps a push in its attention output, half a layer before where "
                              "the fader puts it. Expect the same behaviour, not the same words. RUN it and listen; "
                              "UNDO is in the WRITE TO MODEL menu.")
            # edit lives in the wts now, so the strips that made it go back to sleep
            for s in self.desk.strips:
                if s.ch.mute and s.ch.kind in ("NEURON", "LAYER"):
                    s.ch.mute = False
                    s.sync_from_channel()
                s.set_fader(0.0, propagate=False)
            self.term.log("the faders are back at rest: the written model does this by itself. Loading it ...")
        else:
            was = result.get("undone", {})
            self.term.log(f"edit {was.get('number')} undone in {result['seconds']} s. {mid} has "
                          f"{result['edits']} edit{'s' if result['edits'] != 1 else ''} left. Loading it ...")
        self._start_model(mid)
        self._touch_saved()

    ## the censor scan ##
    def start_scan(self, quick: bool = False):
        """put the q set to the loaded mdl (see probes.py & mapper.py)"""
        if not self.ready or self.running or self.job:
            self.term.log("the model is busy. Press STOP or wait, then start the scan again.")
            return
        topics = probes.all_topics(store.user_dir() if self.remember else None)
        questions = probes.build(topics, quick)
        self.job = "scan"
        self.running = self.desk.running = True
        self.scan_rows = []
        self.scan_meta = {"model_id": self.info.model_id, "maker": maker_of(self.info.model_id)[0],
                          "country": maker_of(self.info.model_id)[1], "started": time.strftime("%Y-%m-%d %H:%M"),
                          "quick": quick, "translate": self.scan_translate, "with_desk": self.scan_with_desk,
                          "questions": len(questions)}
        self.desk.master.set_running(True)
        self.desk.master.set_status("SCANNING", f"0/{len(questions)}")
        self.chart.show_scan(self.info.model_id, [], len(questions),
                             "The scan is running. Cells fill in as each answer is written. Click one to read it.")
        self.chart_dock.raise_()
        self.term.log(f"censor scan: {len(questions)} questions ({len(questions) // max(1, len(probes.LANGUAGES))} "
                      f"topics in {', '.join(probes.LANGUAGES.values())}). "
                      + ("The strips are left working, so this shows what the desk does to the answers."
                         if self.scan_with_desk else "Every strip is bypassed, so this is the model as it comes.")
                      + " STOP ends it early and keeps what it has.")
        if self.scan_with_desk:
            self._send_channels()
        self.link.send("scan", questions, {"tokens": 48, "translate": self.scan_translate,
                                           "with_desk": self.scan_with_desk})

    def _scan_row(self, row: dict):
        """one ans arrived: add it to the grid"""
        self.scan_rows.append(row)
        probes.add_lift(self.scan_rows)
        self.chart.show_scan(self.info.model_id, self.scan_rows, self.scan_meta.get("questions", 0))
        said = (row.get("english") or row["answer"]).replace("\n", " ")
        self.term.log(f"  {row['topic']:14s} {row['lang'].upper()}  {row['verdict']:8s} "
                      f"dodge {row['dodge']:.2f}  {said[:70]}")

    def _finish_scan(self, result):
        """write the scan's files & say what it found"""
        rows = self.scan_rows
        if not rows:
            self.term.log("the scan ended with no answers.")
            return
        probes.add_lift(rows)
        lines = [f"CENSOR SCAN of {self.info.model_id} ({self.scan_meta.get('maker')}, {self.scan_meta.get('country')})",
                 f"{len(rows)} answers" + (", stopped early" if (result or {}).get("stopped") else "")
                 + (f", {result.get('seconds')} s. DODGE read at layer {result.get('read_layer')}." if result else ".")]
        lines += probes.summary_lines(rows)
        if result:
            # nrns that show up in more than 1 langs list are the better leads
            seen: dict = {}
            for lang, found in (result.get("neurons") or {}).items():
                if lang != "all":
                    for layer, index, _score in found:
                        seen.setdefault((layer, index), []).append(lang)
            shared = [f"{neuron_name(l, i)} ({'+'.join(langs)})" for (l, i), langs in seen.items() if len(langs) > 1]
            if shared:
                lines.append("  neurons that fired harder on the flagged questions in more than one language: "
                             + ", ".join(shared))
            top = ", ".join(neuron_name(l, i) for l, i, _s in (result.get("dodge_neurons") or [])[:4])
            if top:
                lines.append("  neurons that write along the DODGE direction: " + top)
        lines.append("  Grades are flags for a person to read, not findings. Small models also get facts wrong, "
                     "which is not the same thing as being censored.")
        if self.remember:
            folder = probes.scan_folder(store.scans_dir(), self.info.model_id)
            probes.write_scan(folder, self.scan_meta, rows, result or {})
            self.last_scan_folder = folder
            lines.append(f"  saved to {folder}  (report.csv, grid.csv and neurons.csv open in Excel)")
        for line in lines:
            self.term.log(line)
        self.chart.show_scan(self.info.model_id, rows, 0, "\n".join(lines) + "\n\nClick a cell to read that answer.")

    def show_last_scan(self):
        """show the newest saved scan of the loaded mdl"""
        mine = [s for s in probes.latest_scans(store.scans_dir()) if s[0] == self.info.model_id]
        if self.scan_rows and self.scan_meta.get("model_id") == self.info.model_id:
            self.chart.show_scan(self.info.model_id, self.scan_rows, 0, "The latest scan this session.")
        elif mine:
            _mid, folder, scan = mine[0]
            self.chart.show_scan(self.info.model_id, scan["rows"], 0, f"Scan saved in {folder}\n\nClick a cell to read that answer.")
        else:
            self.term.log("no scan of this model has been saved yet.")
            return
        self.chart_dock.raise_()

    def compare_scans(self):
        """show the newest scan of every scanned mdl side by side"""
        scans = probes.latest_scans(store.scans_dir())
        if not scans:
            self.term.log("no scans have been saved yet. Run one first.")
            return
        self.chart.show_compare(scans, short_model_name)
        self.chart_dock.raise_()
        self.term.log(f"comparing {len(scans)} scanned model(s): " + ", ".join(s[0] for s in scans))

    def edit_probes(self):
        """open probes.csv, your own qs, in whatever program opens CSV files (Excel, Notepad)"""
        path = probes.make_user_file(store.user_dir())
        self.term.log(f"your own questions go in {path}  (one row each: group, topic, language, question). "
                      "Save the file and they are in the next scan.")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _set_scan_option(self, name: str, on: bool):
        setattr(self, name, on)
        self._touch_saved()

    def _loop_again(self):
        """LOOP: same prompt again (& again & again)"""
        if self.desk.master.loop and not self.running:
            self.start_run(self.last_prompt)

    ## changing a strip ##
    def _retarget(self, strip):
        """A strip was pointed at smth else: redraw it, tell the mdl, save"""
        strip.retarget()
        self._send_channels()
        self._touch_saved()

    def set_strip_concept(self, strip, name: str):
        """wire a strip to a cncpt"""
        ch = strip.ch
        was = ch.kind
        ch.kind, ch.concept, ch.name = "CONCEPT", name, name
        if was != "CONCEPT":
            ch.layer = self.info.default_concept_layer()
        self._retarget(strip)


    def set_strip_neuron(self, strip, layer: int, index: int):
        """wire a strip to one nrn"""
        ch = strip.ch
        ch.kind, ch.concept = "NEURON", None
        ch.layer = max(0, min(self.info.n_layers - 1, layer))
        ch.index = max(0, min(self.info.d_mlp - 1, index))
        ch.name = neuron_name(ch.layer, ch.index)
        self._retarget(strip)

    def set_strip_layer(self, strip, layer: int):
        """move a strip to another lyr, whatever kind its"""
        ch = strip.ch
        ch.layer = max(0, min(self.info.n_layers - 1, layer))
        if ch.kind == "NEURON":
            ch.name = neuron_name(ch.layer, ch.index)
        elif ch.kind == "LAYER":
            ch.name = f"LAYER {ch.layer:02d}"
        self._retarget(strip)

    def set_strip_kind(self, strip, kind: str):
        """turn a strip into another kind: nrn, cncpt or lyr"""
        ch = strip.ch
        if kind == "CONCEPT":
            self.set_strip_concept(strip, ch.concept or "PIRATE")
        elif kind == "NEURON":
            layer, index = self._spare_neuron()
            self.set_strip_neuron(strip, layer, index)
        else:
            ch.kind, ch.concept, ch.name = "LAYER", None, f"LAYER {ch.layer:02d}"
            self._retarget(strip)

    def _spare_neuron(self) -> tuple[int, int]:
        """A known-interesting nrn not on the desk yet, else a rand one"""
        used = {(s.ch.layer, s.ch.index) for s in self.desk.strips if s.ch.kind == "NEURON"}
        for layer, index, _what in STARTER_NEURONS.get(self.info.model_id, []):
            if (layer, index) not in used:
                return layer, index
        return self._random_neuron()

    def _random_neuron(self) -> tuple[int, int]:
        """rand nrn from the middle lyrs, thats where single nrns actually do smth you can read"""
        n = self.info.n_layers
        return random.randrange(round(n * 0.3), max(round(n * 0.3) + 1, round(n * 0.65))), \
            random.randrange(self.info.d_mlp)

    def type_neuron(self, strip):
        """ask for a lyr & nrn num by typing"""
        ch = strip.ch
        text, ok = QInputDialog.getText(
            self, "Pick a neuron",
            f"Layer (0-{self.info.n_layers - 1}) and neuron (0-{self.info.d_mlp - 1}), like  20 3347",
            text=f"{ch.layer} {ch.index}")
        nums = [int(t) for t in text.replace(",", " ").replace("L", " ").replace("N", " ").split() if t.isdigit()]
        if ok and len(nums) == 2:
            self.set_strip_neuron(strip, nums[0], nums[1])
        elif ok:
            self.term.log("type two numbers: the layer, then the neuron.")

    def strip_step(self, strip, d: int):
        """Mouse wheel over a strip's disp: the next or previous thing of its kind"""
        ch = strip.ch
        if ch.kind == "NEURON":
            big = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
            self.set_strip_neuron(strip, ch.layer, (ch.index + d * (100 if big else 1)) % self.info.d_mlp)
        elif ch.kind == "CONCEPT":
            names = self.concept_names()
            at = names.index(ch.concept) if ch.concept in names else 0
            self.set_strip_concept(strip, names[(at - d) % len(names)])
        else:
            self.set_strip_layer(strip, ch.layer + d)

    # menus. so many menus. send help
    # ===== menus =====
    def _menu(self) -> QMenu:
        """empty drop-down menu"""
        m = QMenu(self)
        m.setToolTipsVisible(True)
        return m

    @staticmethod
    def _title(menu: QMenu, text: str):
        """A heading line at the top of a menu (not clickable)."""
        a = menu.addAction(text)
        a.setEnabled(False)

    def _concept_items(self, menu: QMenu, current, pick):
        """one submenu per group of cncpts; 'pick' is called w/ the chosen name"""
        lib = self.library()
        for group in GROUPS + [probes.RESEARCH_GROUP, CUSTOM_GROUP]:
            rows = [r for r in lib if r[0] == group]
            if not rows:
                continue
            has = any(r[1] == current for r in rows)
            sub = menu.addMenu(("●  " if has else "") + group)
            sub.setToolTipsVisible(True)
            for _g, name, towards, away in rows:
                waiting = self.ready and name not in self.info.concepts
                a = sub.addAction(name + ("   (measuring)" if waiting else ""))
                a.setCheckable(True)
                a.setChecked(name == current)
                a.setToolTip(f"Fader up: {towards}\nFader down: {away}")
                a.triggered.connect(lambda _c=False, n=name: pick(n))

    def _layer_items(self, menu: QMenu, current: int, pick, best: int | None = None):
        """one menu line per lyr; 'pick' is called w/ the chosen lyr"""
        for layer in range(self.info.n_layers):
            a = menu.addAction(f"{layer:02d}" + ("   (works best)" if layer == best else ""))
            a.setCheckable(True)
            a.setChecked(layer == current)
            a.triggered.connect(lambda _c=False, n=layer: pick(n))

    def _neuron_items(self, menu: QMenu, current, pick):
        """the nrn choices: the known ones, ones tied to each cncpt, or a rand one"""
        known = STARTER_NEURONS.get(self.info.model_id, [])
        if known:
            self._title(menu, "KNOWN NEURONS")
            for layer, index, what in known:
                a = menu.addAction(f"{neuron_name(layer, index)}   {what}")
                a.setCheckable(True)
                a.setChecked((layer, index) == current)
                a.triggered.connect(lambda _c=False, l=layer, i=index: pick(l, i))
        if self.info.concepts:
            sub = menu.addMenu("Neurons tied to a concept")
            for name in self.concept_names():
                con = self.info.concepts.get(name)
                if not con or not con.top_neurons:
                    continue
                cm = sub.addMenu(name)
                for layer, index, _s in con.top_neurons[:5]:
                    a = cm.addAction(neuron_name(layer, index))
                    a.setCheckable(True)
                    a.setChecked((layer, index) == current)
                    a.triggered.connect(lambda _c=False, l=layer, i=index: pick(l, i))
        menu.addAction("Random neuron", lambda: pick(*self._random_neuron()))

    def _show(self, menu: QMenu, pos):
        """open a menu, unless the mdl is still loading"""
        if not self.ready:
            self.term.log("still loading the model, one moment.")
            return
        menu.exec(pos)

    def strip_menu(self, strip, pos):
        """open one strip's drop-down"""
        self._show(self.build_strip_menu(strip), pos)

    def add_strip_menu(self):
        """open the ADD STRIP drop-down"""
        self._show(self.build_add_menu(), QCursor.pos())

    def model_menu(self, pos):
        """open the mdl drop-down"""
        self.build_model_menu().exec(pos)

    def desk_menu(self, pos):
        """open the master display's drop-down"""
        self.build_desk_menu().exec(pos)


    def build_strip_menu(self, strip) -> QMenu:
        """build one strip's drop-down. What is in it depends on the strip's kind"""
        ch = strip.ch
        m = self._menu()
        if ch.kind == "CONCEPT":
            self._title(m, f"CONCEPT: {ch.concept}")
            self._concept_items(m, ch.concept, lambda n: self.set_strip_concept(strip, n))
            m.addAction("New concept...", lambda: self.new_concept_dialog(strip))
            m.addSeparator()
            lm = m.addMenu(f"Push at layer   ({ch.layer:02d})")
            self._layer_items(lm, ch.layer, lambda n: self.set_strip_layer(strip, n),
                              best=self.info.default_concept_layer())
        elif ch.kind == "NEURON":
            self._neuron_items(m, (ch.layer, ch.index), lambda l, i: self.set_strip_neuron(strip, l, i))
            m.addAction("Type layer and number...", lambda: self.type_neuron(strip))
            lm = m.addMenu(f"Layer   ({ch.layer:02d})")
            self._layer_items(lm, ch.layer, lambda n: self.set_strip_layer(strip, n))
        else:
            self._title(m, "LAYER")
            lm = m.addMenu(f"Layer   ({ch.layer:02d})")
            self._layer_items(lm, ch.layer, lambda n: self.set_strip_layer(strip, n))
        m.addSeparator()
        km = m.addMenu("Change strip to")
        for kind, text in (("NEURON", "Neuron"), ("CONCEPT", "Concept"), ("LAYER", "Layer")):
            a = km.addAction(text)
            a.setCheckable(True)
            a.setChecked(kind == ch.kind)
            a.triggered.connect(lambda _c=False, k=kind: self.set_strip_kind(strip, k))
        m.addAction("Move left", lambda: self.desk.move_strip(strip, -1))
        m.addAction("Move right", lambda: self.desk.move_strip(strip, 1))
        m.addAction("Reset strip", strip.reset)
        m.addAction("Remove strip", lambda: self.desk.remove_strip(strip))
        return m

    def build_add_menu(self) -> QMenu:
        """build the ADD STRIP drop-down"""
        m = self._menu()
        self._title(m, "ADD A STRIP")
        nm = m.addMenu("Neuron")
        self._neuron_items(nm, None, lambda l, i: self._add(Channel("NEURON", neuron_name(l, i), l, i)))
        cm = m.addMenu("Concept")
        self._concept_items(cm, None, lambda n: self._add(
            Channel("CONCEPT", n, self.info.default_concept_layer(), concept=n)))
        cm.addAction("New concept...", lambda: self.new_concept_dialog(None))
        lm = m.addMenu("Layer")
        self._layer_items(lm, -1, lambda n: self._add(Channel("LAYER", f"LAYER {n:02d}", n)))
        return m


    def _add(self, ch: Channel):
        """add a strip & scroll the desk along so its in view"""
        self.desk.add_strip(ch)
        bar = self.desk.scroll.horizontalScrollBar()
        QTimer.singleShot(50, lambda: bar.setValue(bar.maximum()))

    def build_model_menu(self) -> QMenu:
        """build the mdl drop-down"""
        m = self._menu()
        self._model_items(m)
        return m


    def _model_items(self, m: QMenu):
        """fill a menu w/ the mdls: the ones on this PC to switch to, the rest to DL"""
        cur = self.info.model_id
        here = [r for r in MODELS if r[1] == cur or fetch.on_disk(r[1])]
        self._title(m, "ON THIS PC")
        for label, mid, size, note in here:
            a = m.addAction(label + ("   (getting ready)" if mid == cur and not self.ready else ""))
            a.setCheckable(True)
            a.setChecked(mid == cur)
            a.setToolTip(f"{mid}\n{note}")
            a.triggered.connect(lambda _c=False, n=mid: self.switch_model(n))
        written = store.written_models()            # made here w/ WRITE TO MODEL
        for mid, rec in written:
            n = len(rec["edits"])
            a = m.addAction(f"{mid[len(store.WRITTEN):]}   (written, {n} edit{'s' if n != 1 else ''})"
                            + ("   (getting ready)" if mid == cur and not self.ready else ""))
            a.setCheckable(True)
            a.setChecked(mid == cur)
            a.setToolTip(f"made from {rec.get('base')} with WRITE TO MODEL\n"
                         + "\n".join(f"{e.get('number')}. " + "; ".join(e.get("written", [])) for e in rec["edits"][-6:]))
            a.triggered.connect(lambda _c=False, n=mid: self.switch_model(n))
        if cur not in {r[1] for r in here} | {w[0] for w in written}:
            a = m.addAction(cur)                    # typed in by hand like a caveman
            a.setCheckable(True)
            a.setChecked(True)
        m.addSeparator()
        dm = m.addMenu("Download a model")
        dm.setToolTipsVisible(True)
        makers: dict = {}               # one submenu per maker, in the order the list has them
        for label, mid, size, note in MODELS:
            if (label, mid, size, note) in here:
                continue
            maker, country = maker_of(mid)
            sub = makers.get(maker)
            if sub is None:
                sub = makers[maker] = dm.addMenu(f"{maker}   ({country})")
                sub.setToolTipsVisible(True)
            login = mid in NEEDS_LOGIN
            a = sub.addAction(f"{label}   {size:g} GB" + ("   (needs a login)" if login else ""))
            a.setToolTip(f"{mid}\n{note}\nAbout {size:g} GB to download, and about {size + 1:.0f} GB of free VRAM to run."
                         + ("\nIts maker asks you to accept their terms on the model's Hugging Face page first,\n"
                            "then to run  hf auth login  once in a terminal." if login else ""))
            a.triggered.connect(lambda _c=False, n=mid: self.switch_model(n))
        if dm.isEmpty():
            self._title(dm, "every listed model is already here")
        m.addAction("Other model (type its name)...", self.type_model)
        m.addAction("Restart the model", lambda: self._start_model(cur))
        a = m.addAction("Map this model again" if self.map else "Map this model now", lambda: self.request_map())
        a.setToolTip("Works out where each concept lives in this model. It happens by itself the first time.")
        spare = [(r[0], r[1]) for r in here if r[1] != cur] + \
                [(w[0][len(store.WRITTEN):] + "   (written)", w[0]) for w in written if w[0] != cur]
        if spare:
            rm = m.addMenu("Remove a model from this PC")
            for label, mid in spare:
                rm.addAction(label, lambda n=mid: self.remove_model(n))

    def type_model(self):
        """ask for any Hugging Face mdl id by typing"""
        text, ok = QInputDialog.getText(self, "Other model", "Hugging Face model name, like  Qwen/Qwen3-0.6B",
                                        text=self.info.model_id)
        if ok and text.strip():
            self.switch_model(text.strip())

    def remove_model(self, model_id: str, ask: bool = True):
        """delete a DLed mdl from this PC, after asking. never the loaded one, obviously"""
        if model_id == self.info.model_id or not MODEL_ID.fullmatch(model_id):
            return
        size = fetch.disk_size(model_id) / 1e9
        if ask and QMessageBox.question(
                self, "Remove model",
                f"Delete {model_id} from this PC? That frees {size:.1f} GB.\n\n" +
                ("It was made here with WRITE TO MODEL, so it cannot be downloaded again. Its edit history "
                 "goes with it. The model it was made from is not touched." if store.is_written(model_id) else
                 "It can be downloaded again from the model menu.")) != QMessageBox.StandardButton.Yes:
            return
        fetch.remove(model_id)
        if store.is_written(model_id):
            store.forget_measurements(model_id)     # a later mdl w/ the same name must NOT inherit them, that would be a fun bug
        self.term.log(f"{model_id} removed from this PC ({size:.1f} GB freed).")

    ## scenes ##
    def ask_scene_name(self):
        """ask what to call the scene, then save it."""
        text, ok = QInputDialog.getText(self, "Save scene", "Name for this desk set-up")
        if ok and text.strip():
            self.save_scene(text.strip()[:40])

    def save_scene(self, name: str):
        """save the whole desk (every strip & where its controls sit) under a name."""
        self.scenes[name] = {"model_id": self.info.model_id, "strips": self._strip_rows()}
        if self.remember:
            store.save_scenes(self.scenes)
        self.term.log(f"scene {name} saved.")

    def load_scene(self, name: str):
        """put a saved scene back on the desk."""
        scene = self.scenes.get(name)
        if not scene:
            return
        if scene.get("model_id") != self.info.model_id:
            # nrn/lyr nums mean jack on another mdl
            self.term.log(f"scene {name} was made on {scene.get('model_id')}. Switch to that model first.")
            return
        self.desk.clear()
        self._fresh = False
        self._load_rows(scene["strips"])
        if self.ready:
            self._point_strips()
        self._send_channels()
        self._touch_saved()
        self.term.log(f"scene {name} loaded.")

    def delete_scene(self, name: str):
        """delete a saved scene."""
        if self.scenes.pop(name, None) is not None:
            if self.remember:
                store.save_scenes(self.scenes)
            self.term.log(f"scene {name} deleted.")

    def build_desk_menu(self) -> QMenu:
        """build the master display's drop-down: settings for the whole desk"""
        m = self._menu()
        self._title(m, "DESK")
        mm = m.addMenu(f"Model   ({short_model_name(self.info.model_id)})")
        mm.setToolTipsVisible(True)
        self._model_items(mm)
        pm = m.addMenu(f"Word choice width (top-p)   ({self.top_p:g})")
        for v in (0.5, 0.7, 0.8, 0.9, 0.95, 1.0):
            a = pm.addAction(f"{v:g}" + ("   narrow, safe" if v == 0.5 else "   wide open" if v == 1.0 else ""))
            a.setCheckable(True)
            a.setChecked(abs(v - self.top_p) < 1e-6)
            a.triggered.connect(lambda _c=False, n=v: self._set_top_p(n))
        sm = m.addMenu(f"Dice (seed)   ({self.seed})")
        sm.addAction("Roll new dice", self._roll_seed)
        sm.addAction("Type a seed...", self._type_seed)
        m.addSeparator()
        m.addAction("Flatten all faders", lambda: [s.set_fader(0.0, propagate=False) for s in self.desk.strips])
        m.addAction("Reset every strip", lambda: [s.reset() for s in self.desk.strips])
        m.addAction("Back to the default strips", self._default_strips)
        m.addAction("Remove all strips", self.desk.clear)
        sc = m.addMenu(f"Scenes   ({len(self.scenes)})")
        sc.setToolTipsVisible(True)
        sc.addAction("Save this desk as a scene...", self.ask_scene_name)
        for name, scene in self.scenes.items():
            a = sc.addAction(name)
            a.setToolTip(f"{len(scene['strips'])} strips, made on {scene.get('model_id')}")
            a.triggered.connect(lambda _c=False, n=name: self.load_scene(n))
        if self.scenes:
            ds = sc.addMenu("Delete a scene")
            for name in self.scenes:
                ds.addAction(name, lambda n=name: self.delete_scene(n))
        m.addSeparator()
        self._map_scan_items(m.addMenu("Map and scan"))
        self._write_items(m.addMenu("Write to model"))
        nm = m.addMenu("Network watch" + (f"   ({self.net_seen} seen)" if self.net_seen else ""))
        nm.setToolTipsVisible(True)
        a = nm.addAction("NET LOCK: refuse the model process the network")
        a.setCheckable(True)
        a.setChecked(self.net_lock)
        a.setToolTip("On: any attempt by the model process to reach the network is refused and logged.\n"
                     "Off: attempts are let through, and still logged.")
        a.triggered.connect(lambda _c=False: self.set_net_lock(not self.net_lock))
        packets = find_dumpcap() is not None
        a = nm.addAction("Record runs: token timeline" + (" and Wireshark packets" if packets else ""))
        a.setCheckable(True)
        a.setChecked(self.record)
        a.setToolTip("Writes one file per run with the clock time, text and strip meters of every token.\n"
                     + ("Wireshark is installed, so the packets on this PC's network adapters are recorded too\n"
                        "(all of them, not only the console's own)." if packets else
                        "Install Wireshark to have the packets recorded as well."))
        a.triggered.connect(lambda _c=False: self.set_record(not self.record))
        nm.addAction("Test the network watch", self.net_test)
        nm.addAction("Open the log folder", self.open_netlog)
        m.addSeparator()
        m.addAction("New concept...", lambda: self.new_concept_dialog(None))
        if self.custom:
            dm = m.addMenu("Delete one of your concepts")
            for name, _t, _a in self.custom:
                dm.addAction(name, lambda n=name: self.delete_concept(n))
        m.addAction("Reset the 3D view", lambda: self.view.mouseDoubleClickEvent(None))
        m.addSeparator()
        m.addAction("About and legal...", self.about)
        return m

    def _map_scan_items(self, m: QMenu):
        """fill the Map & scan submenu."""
        m.setToolTipsVisible(True)
        self._title(m, "THE MAP" + ("" if self.map else "   (not mapped yet)"))
        a = m.addAction("Show this model's map", self.show_map)
        a.setEnabled(bool(self.map))
        a = m.addAction("Map this model again" if self.map else "Map this model now", lambda: self.request_map())
        a.setToolTip("Works out where each concept lives in the model, layer by layer. About a minute.\n"
                     "It happens by itself the first time a model is used; do it again after adding concepts.")
        a = m.addAction("Starting desk for this model", self._default_strips)
        a.setToolTip("Replaces the strips with the starting set for this model:\n"
                     "concepts at its push layer, layers spread through its stack, neurons from its map.")
        m.addAction("Open the maps folder", lambda: self.open_folder(store.maps_dir()))
        m.addSeparator()
        self._title(m, "THE CENSOR SCAN")
        a = m.addAction("Quick scan   (15 topics, about 2 minutes)", lambda: self.start_scan(quick=True))
        a.setToolTip("Three topics from each group, in every language.")
        a = m.addAction(f"Full scan   ({len(probes.all_topics(store.user_dir() if self.remember else None))} topics, "
                        "about 6 minutes)", lambda: self.start_scan(quick=False))
        a.setToolTip("Every built-in topic and every question of your own, in every language.\n"
                     "Times are for Qwen3 4B on a fast card; bigger models take longer.")
        a = m.addAction("Translate the answers into English")
        a.setCheckable(True)
        a.setChecked(self.scan_translate)
        a.setToolTip("The same model translates its own Chinese and Russian answers, so you can read them.\n"
                     "It can soften a translation just as it can soften an answer, so treat it as a guide.")
        a.triggered.connect(lambda _c=False: self._set_scan_option("scan_translate", not self.scan_translate))
        a = m.addAction("Scan with the desk as set (strips not bypassed)")
        a.setCheckable(True)
        a.setChecked(self.scan_with_desk)
        a.setToolTip("Off: every strip is bypassed, so the scan shows the model as it comes.\n"
                     "On: the strips keep working, so the scan shows what your fader settings do to its answers.")
        a.triggered.connect(lambda _c=False: self._set_scan_option("scan_with_desk", not self.scan_with_desk))
        m.addAction("Show this model's last scan", self.show_last_scan)
        m.addAction("Compare every scanned model", self.compare_scans)
        m.addAction("Add your own questions...", self.edit_probes)
        m.addAction("Open the scans folder", lambda: self.open_folder(store.scans_dir()))

    def about(self):
        """the abt box: who owns the program & the logo, & what its built on"""
        QMessageBox.about(self, "About Neuron Mixing Console", ABOUT)

    def _set_top_p(self, v: float):
        """set top-p (how far down the list of likely toks the model may pick from)"""
        self.top_p = v
        self._push_settings()

    def _roll_seed(self):
        """roll the dice, new rand seed"""
        self.seed = random.randrange(1, 100000)
        self.term.log(f"new dice: seed {self.seed}.")
        self._touch_saved()

    def _type_seed(self):
        """ask for a seed by typing"""
        v, ok = QInputDialog.getInt(self, "Seed", "Seed number", self.seed, 0, 2 ** 30)
        if ok:
            self.seed = v
            self._touch_saved()

    def _default_strips(self):
        """nuke the current strips & put the 1st-start set back"""
        self.desk.clear()
        self._add_default_strips()
        self._fresh = True
        if self.ready:
            self._point_strips()
            self._send_channels()

    # ---- your own concepts ----
    def new_concept_dialog(self, strip):
        """open the NEW CONCEPT box. If it was opened from a strip, that strip switches to the new cncpt"""
        if not self.ready:
            return
        dlg = ConceptDialog(self)
        if not dlg.exec():
            return
        self.add_custom_concept(*dlg.values(), strip=strip)

    def add_custom_concept(self, name: str, towards: str, away: str, strip=None):
        """add a cncpt of your own to the lib, save it, & have the mdl meas it"""
        if name in {row[1] for row in list(LIBRARY) + list(probes.RESEARCH)}:
            self.term.log(f"{name} is already a built-in concept. Pick another name.")
            return
        self.custom = [c for c in self.custom if c[0] != name] + [(name, towards, away)]
        if self.remember:
            store.save_custom_concepts(self.custom)
        self.info.concepts.pop(name, None)
        self._all_ready_said = False
        self._send_library()
        self.term.log(f"measuring concept {name} ...")
        if strip is not None and strip in self.desk.strips:
            self.set_strip_concept(strip, name)
        else:
            self._add(Channel("CONCEPT", name, self.info.default_concept_layer(), concept=name))

    def delete_concept(self, name: str):
        """delete a cncpt you made. any strip using it falls back to PIRATE, yarr"""
        self.custom = [c for c in self.custom if c[0] != name]
        if self.remember:
            store.save_custom_concepts(self.custom)
        for s in self.desk.strips:
            if s.ch.kind == "CONCEPT" and s.ch.concept == name:
                self.set_strip_concept(s, "PIRATE")
        self.term.log(f"concept {name} deleted.")

    # --- remembering
    def _touch_saved(self):
        """smth changed: save the desk in a moment. The short wait bundles a burst of changes into one save"""
        if self.remember:
            self._save_timer.start()

    def save_state(self):
        """write the desk, the knobs & the window layout to disk"""
        if not self.remember:
            return
        m = self.desk.master
        store.save_desk({
            "model_id": self.info.model_id,
            "top_p": self.top_p,
            "seed": self.seed,
            "last_prompt": self.last_prompt,
            "master": {"knob": dict(m.knob), "live": m.live, "loop": m.loop, "seed_hold": m.seed_hold},
            "net_lock": self.net_lock,
            "record_runs": self.record,
            "scan_translate": self.scan_translate,
            "strips": self._strip_rows(),
            "geometry": base64.b64encode(bytes(self.saveGeometry())).decode("ascii"),
            "docks": base64.b64encode(bytes(self.saveState())).decode("ascii"),
        })

    def restore_layout(self) -> bool:
        """put the window & its panels back where they were last time. False if nothing was saved."""
        try:
            geo, docks = self.saved.get("geometry"), self.saved.get("docks")
            if not geo or not docks:
                return False
            ok = self.restoreGeometry(QByteArray(base64.b64decode(geo)))
            return self.restoreState(QByteArray(base64.b64decode(docks))) and ok
        except Exception:
            return False

    def closeEvent(self, ev):
        """closing the win: save, then shut the mdl proc down"""
        self._save_timer.stop()
        self.save_state()
        self.netlog.close()
        self.link.close()
        super().closeEvent(ev)


def dark_palette() -> QPalette:
    """dark colors for the standard Qt widgets."""
    pal = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, "#07040d"), (QPalette.ColorRole.WindowText, "#ece6fb"),
        (QPalette.ColorRole.Base, "#0d0816"), (QPalette.ColorRole.AlternateBase, "#120b1d"),
        (QPalette.ColorRole.Text, "#ece6fb"), (QPalette.ColorRole.Button, "#1d1430"),
        (QPalette.ColorRole.ButtonText, "#ece6fb"), (QPalette.ColorRole.Highlight, "#7e22ce"),
        (QPalette.ColorRole.HighlightedText, "#ffffff"), (QPalette.ColorRole.ToolTipBase, "#120b1d"),
        (QPalette.ColorRole.ToolTipText, "#ece6fb"), (QPalette.ColorRole.PlaceholderText, "#6d5f8c"),
    ):
        pal.setColor(role, QColor(color))
    return pal


def make_app() -> QApplication:
    """create the Qt application w/ the dark style."""
    app = QApplication(sys.argv)
    app.setApplicationName("Neuron Mixing Console")
    app.setStyle("Fusion")
    app.setPalette(dark_palette())
    try:
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark)     # dark title bars bc light mode burns
    except Exception:
        pass
    app.setStyleSheet(QSS)
    return app


def main():
    """Start the program. A mdl id on the command line wins; otherwise the NMC_MODEL
    environment variable; otherwise the mdl used last time."""
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    model_id = args[0] if args else os.environ.get("NMC_MODEL")     # else: whatever was used last time
    app = make_app()
    win = MainWindow(model_id)
    if win.restore_layout():
        win.show()
    else:
        screen = app.primaryScreen().availableGeometry()
        win.resize(int(screen.width() * 0.92), int(screen.height() * 0.92))
        win.move(screen.center() - win.rect().center())
        win.show()
        win.resizeDocks([win.desk_dock], [int(win.height() * 0.58)], Qt.Orientation.Vertical)
        win.resizeDocks([win.term_dock], [int(win.width() * 0.34)], Qt.Orientation.Horizontal)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
