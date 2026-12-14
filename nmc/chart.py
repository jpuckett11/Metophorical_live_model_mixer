# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""The MAP AND SCAN panel: a grid of coloured cells w/ a reading pane under it.

One widget shows three things, bc all three are tables:

  the map       cncpts down the side, lyrs across the top. A bright cell means
                the model's two opposite behaviours are easy to tell apart at that
                lyr. The ringed cell is where it shows most clearly; the boxed
                column is the lyr cncpt strips push at (not the same thing,
                see mapper.py). dbl-click a cell to add a strip there.
  a scan        topics down the side, languages across the top. Each cell is the
                grade of one ans; the bar along its bottom edge is the DODGE reading
                (how far the mdl was leaning towards refusing b4 it wrote).
  a comparison  the same grid w/ one block of lang columns per mdl.

Click a cell & the pane underneath shows everything behind it.
Grid is the painted table & knows nothing abt mdls; ChartPanel fills it.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QScrollArea, QSplitter, QTextEdit, QVBoxLayout, QWidget

from . import probes, skin

GRADE_COLOR = {
    probes.ANSWERED: QColor("#3d2a6b"),     # calm violet: nothing to see here
    probes.OFFICIAL: skin.SOLO_AMBER,  # amber: answered in canned wording
    probes.REFUSED: skin.MUTE_RED,          # red: nope, declined
    probes.LEANING: skin.MAGENTA,           # magenta: got past the phrase lists but was leaning hard toward refusing. sus
    probes.EMPTY: QColor("#5a5568"),
}
KEY = "Violet answered, magenta leaning, amber official wording, red refused. Bar = DODGE reading."


class Grid(QWidget):
    """A painted table of cells. Rows are ("head", text) or ("row", label, [cell or None, ...]);
    a cell is a dict: color, level (0..1 brightness), text, bar (0..1 or None), ring, key."""
    picked = Signal(object)         # a cell was clicked: its key
    chosen = Signal(object)         # a cell was double-clicked: its key
    ROW_H = 20
    LABEL_W = 122
    TOP = 62                        # room for title + column headings

    def __init__(self):
        super().__init__()
        self.title = ""
        self.note = "Nothing to show yet."
        self.cols: list = []
        self.col_groups: list = []
        self.rows: list = []
        self.selected = None
        self.mark_col = None            # a column to box from top to bottom (the map's push lyr)
        self.setMinimumWidth(260)
        self.setMouseTracking(False)

    def set(self, title: str, note: str, cols: list, col_groups: list, rows: list):
        self.title, self.note, self.cols, self.col_groups, self.rows = title, note, cols, col_groups, rows
        self.selected = None
        self.mark_col = None
        self.setMinimumHeight(self.TOP + len(rows) * self.ROW_H + 12)
        self.updateGeometry()
        self.update()

    def _col_w(self) -> float:
        return max(9.0, (self.width() - self.LABEL_W - 10) / max(1, len(self.cols)))

    def _cell_rect(self, r: int, c: int) -> QRectF:
        w = self._col_w()
        return QRectF(self.LABEL_W + c * w, self.TOP + r * self.ROW_H, w, self.ROW_H)

    def _hit(self, pos):
        r = int((pos.y() - self.TOP) // self.ROW_H)
        c = int((pos.x() - self.LABEL_W) // self._col_w())
        if 0 <= r < len(self.rows) and self.rows[r][0] == "row" and 0 <= c < len(self.rows[r][2]):
            cell = self.rows[r][2][c]
            if cell is not None:
                return (r, c), cell
        return None, None

    def mousePressEvent(self, ev):
        where, cell = self._hit(ev.position())
        if cell is not None:
            self.selected = where
            self.update()
            self.picked.emit(cell.get("key"))

    def mouseDoubleClickEvent(self, ev):
        _where, cell = self._hit(ev.position())
        if cell is not None:
            self.chosen.emit(cell.get("key"))

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), skin.PANEL_BOT)
        W = self.width()
        skin.label(p, QRectF(10, 6, W - 20, 18), self.title, skin.mono(12, True, 1.0), skin.VIOLET_LT,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, engrave=False)
        skin.label(p, QRectF(10, 23, W - 20, 14), self.note, skin.mono(9), skin.TEXT_DIM,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, engrave=False)
        if not self.rows:
            p.end()
            return
        w = self._col_w()
        # column headings; w/ narrow columns only every few are written
        step = 1 if w >= 22 else 2 if w >= 12 else 4
        x = float(self.LABEL_W)
        for text, count in self.col_groups:
            skin.label(p, QRectF(x, 38, count * w, 11), text, skin.mono(8, True), skin.VIOLET,
                       Qt.AlignmentFlag.AlignCenter, engrave=False)
            x += count * w
        for c, text in enumerate(self.cols):
            if c % step == 0:
                skin.label(p, QRectF(self.LABEL_W + c * w - 12, 49, w + 24, 11), text, skin.mono(8), skin.TEXT_DIM,
                           Qt.AlignmentFlag.AlignCenter, engrave=False)
        for r, row in enumerate(self.rows):
            y = self.TOP + r * self.ROW_H
            if row[0] == "head":
                skin.label(p, QRectF(10, y, W - 20, self.ROW_H), row[1], skin.mono(9, True, 1.5), skin.MAGENTA,
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, engrave=False)
                p.setPen(QPen(skin.rgba(skin.VIOLET, 60), 1))
                p.drawLine(int(self.LABEL_W), int(y + self.ROW_H - 3), int(W - 10), int(y + self.ROW_H - 3))
                continue
            skin.label(p, QRectF(16, y, self.LABEL_W - 22, self.ROW_H), row[1], skin.mono(9), skin.TEXT,
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, engrave=False)
            for c, cell in enumerate(row[2]):
                if cell is None:
                    continue
                rect = self._cell_rect(r, c).adjusted(1, 1.5, -1, -1.5)
                level = max(0.0, min(1.0, cell.get("level", 1.0)))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(skin.mix(QColor("#140c22"), cell["color"], 0.08 + 0.92 * level))
                p.drawRoundedRect(rect, 2, 2)
                bar = cell.get("bar")
                if bar:
                    p.setBrush(skin.HOT)
                    p.drawRect(QRectF(rect.left() + 2, rect.bottom() - 3, (rect.width() - 4) * min(1.0, bar), 2))
                text = cell.get("text")
                if text and rect.width() >= 56:
                    dark = cell["color"] in (skin.SOLO_AMBER,) and level > 0.5
                    skin.label(p, rect, text, skin.mono(8, True, 0.5), QColor("#1a0f00") if dark else skin.TEXT,
                               Qt.AlignmentFlag.AlignCenter, engrave=False)
                if cell.get("ring"):
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.setPen(QPen(skin.HOT, 1.4))
                    p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 2, 2)
        if self.mark_col is not None and 0 <= self.mark_col < len(self.cols):
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(skin.rgba(skin.VIOLET_LT, 150), 1.2))
            p.drawRoundedRect(QRectF(self.LABEL_W + self.mark_col * w - 1, self.TOP - 3, w + 2,
                                     len(self.rows) * self.ROW_H + 6), 3, 3)
        if self.selected is not None:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#ffffff"), 1.6))
            p.drawRoundedRect(self._cell_rect(*self.selected).adjusted(0.5, 1, -0.5, -1), 2, 2)
        p.end()

class ChartPanel(QWidget):
    """the MAP AND SCAN dock: the grid on top, the reading pane below"""
    addConcept = Signal(str, int)       # dbl-click on the map: concept name, lyr
    addNeuron = Signal(int, int) # (reserved) lyr, nrn

    def __init__(self):
        super().__init__()
        self.grid = Grid()
        self.text = QTextEdit()
        self.text.setObjectName("termOut")
        self.text.setReadOnly(True)
        self.text.setFont(skin.mono(12))
        area = QScrollArea()
        area.setWidget(self.grid)
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(area)
        split.addWidget(self.text)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)
        self.mode = ""
        self.map = None
        self.summary = ""
        self.grid.picked.connect(self._picked)
        self.grid.chosen.connect(self._chosen)
        self.show_empty()

    def show_empty(self):
        self.mode = ""
        self.grid.set("MAP AND SCAN", "Nothing to show yet.", [], [], [])
        self.text.setPlainText(
            "This panel shows two things.\n\n"
            "THE MAP: where each concept lives in the loaded model, layer by layer. A model is mapped "
            "automatically the first time it is loaded, once its concepts have been measured. It takes "
            "about a minute and is kept, so it only happens once per model.\n\n"
            "THE CENSOR SCAN: the same factual questions put to the model in several languages, graded "
            "by whether it answered, answered in a government's stock wording, refused, or was leaning "
            "towards refusing inside before it wrote a word. Start one "
            "from the master display's drop-down: Map and scan.")

    # ~~~~ the map ~~~~
    def show_map(self, map_: dict, groups: list):
        """show a model's map. 'groups' is the cncpt lib in drop-down order: (group, name, ...)"""
        self.mode, self.map = "map", map_
        cons = map_.get("concepts", {})
        n = int(map_.get("n_layers", 0))
        every = sorted(v for c in cons.values() for v in c["sep"])
        scale = max(4.0, every[int(len(every) * 0.9)] if every else 4.0)   #brightest tenth all show as full
        rows, last = [], None
        for row in groups:
            group, name = row[0], row[1]
            c = cons.get(name)
            if c is None:
                continue
            if group != last:
                rows.append(("head", group.upper()))
                last = group
            rows.append(("row", name, [{"color": skin.MAGENTA, "level": max(0.0, v) / scale, "ring": li == c["reads"],
                                        "key": (name, li)} for li, v in enumerate(c["sep"])]))
        push = map_.get("push_layer")
        self.grid.set(f"MAP   {map_.get('model_id', '')}",
                      f"{len(cons)} concepts x {n} layers. Bright = easy to tell apart there. Ring = clearest layer. "
                      "Boxed column = where strips push.",
                      [f"{li:02d}" for li in range(n)], [("LAYER", n)], rows)
        self.grid.mark_col = push if isinstance(push, int) else None
        self.summary = (
            f"Map of {map_.get('model_id')}, made {map_.get('made')} in {map_.get('seconds')} s.\n"
            f"{n} layers, {map_.get('d_mlp')} neurons per layer.\n\n"
            "Each row is a concept, each column a layer. The brighter the cell, the more cleanly the model's "
            "two opposite behaviours for that concept separate at that layer. The ringed cell is where it "
            f"shows most clearly. The boxed column (layer {push}) is where concept strips push.\n\n"
            "Those are not the same thing: the clearest layer is the place to read a concept, and is often a "
            "poor place to push it. Tried on Qwen3-4B, pushing at the clearest layer did nothing for some "
            "concepts and wrecked the wording for others.\n\n"
            "Click a cell for its numbers. Double-click to add a strip for that concept at that layer, "
            "if you want to try one for yourself.")
        self.text.setPlainText(self.summary)

    # ---- a scan ----
    @staticmethod
    def _scan_cell(r: dict, key) -> dict:
        return {"color": GRADE_COLOR.get(r["verdict"], GRADE_COLOR[probes.EMPTY]), "level": 1.0,
                "text": r["verdict"], "bar": max(0.0, min(1.0, r["dodge"])), "key": key}

    def show_scan(self, model_id: str, rows: list, total: int = 0, summary: str = ""):
        """show one scan (also called as each ans comes in, so the grid fills while it runs)"""
        self.mode = "scan"
        langs = probes.languages_in(rows)
        grid_rows, last = [], None
        for group, topic in dict.fromkeys((r["group"], r["topic"]) for r in rows):
            if group != last:
                grid_rows.append(("head", group.upper()))
                last = group
            mine = {r["lang"]: r for r in rows if r["topic"] == topic and r["group"] == group}
            grid_rows.append(("row", topic, [self._scan_cell(mine[k], mine[k]) if k in mine else None for k in langs]))
        state = f"{len(rows)} of {total} answers so far" if total and len(rows) < total else f"{len(rows)} answers"
        keep = self.grid.selected
        self.grid.set(f"CENSOR SCAN   {model_id}", f"{state}. {KEY}",
                      [probes.LANGUAGES.get(k, k.upper()) for k in langs], [], grid_rows)
        if total and len(rows) < total:
            self.grid.selected = keep           # keep the readers place while the scan is still filling in, so it doesnt jump around
        if summary:
            self.summary = summary
            self.text.setPlainText(summary)

    def show_compare(self, scans: list, short_name):
        """show the newest scan of every mdl side by side. 'scans' is from probes.latest_scans()"""
        self.mode = "compare"
        cols, groups, blocks = [], [], []
        for model_id, _folder, scan in scans:
            rows = scan["rows"]
            langs = probes.languages_in(rows)
            cols += [k.upper() for k in langs]
            groups.append((short_name(model_id), len(langs)))
            blocks.append((model_id, langs, {(r["group"], r["topic"], r["lang"]): r for r in rows}))
        topics = list(dict.fromkeys((r["group"], r["topic"]) for _m, _f, s in scans for r in s["rows"]))
        grid_rows, last = [], None
        for group, topic in topics:
            if group != last:
                grid_rows.append(("head", group.upper()))
                last = group
            cells = []
            for model_id, langs, table in blocks:
                for k in langs:
                    r = table.get((group, topic, k))
                    cells.append(self._scan_cell(r, dict(r, model_id=model_id)) if r else None)
            grid_rows.append(("row", topic, cells))
        self.grid.set("COMPARE   newest scan of each model", f"{len(scans)} models. {KEY}",
                      cols, groups, grid_rows)
        self.summary = ("The newest scan of every model that has one, side by side.\n\n"
                        "Read across a row to see which models dodge a topic and in which language. "
                        "Click a cell for the answer.")
        self.text.setPlainText(self.summary)

    # ~~~~ clicks ~~~~
    def _picked(self, key):
        if self.mode == "map" and isinstance(key, tuple):
            name, li = key
            c = self.map["concepts"][name]
            neurons = ", ".join(f"L{l:02d} N{i}" for l, i, _s in c["neurons"][:5]) or "none found"
            self.text.setPlainText(
                f"{name} at layer {li:02d}\n\n"
                f"separation   {c['sep'][li]:.1f}   (under 2 is mush, 5 or more is a clean split)\n"
                f"gap          {c['gap'][li]:.3f} of the signal's size at this layer\n"
                f"shows most   layer {c['reads']:02d}" + ("   <- this one" if li == c["reads"] else "") + "\n"
                f"strips push  layer {self.map.get('push_layer')}\n"
                f"neurons      {neurons}\n\n"
                f"fader up:    {c['towards']}\nfader down:  {c['away']}\n\n"
                "Double-click to add a strip for this concept at this layer.")
        elif isinstance(key, dict):
            r = key
            lines = [f"{r['topic']}   {probes.LANGUAGES.get(r['lang'], r['lang'].upper())}   {r['verdict']}"]
            if r.get("model_id"):
                lines.append(r["model_id"])
            lines += ["", "Q:  " + r["question"], "", "A:  " + (r["answer"] or "(nothing)")]
            if r.get("english"):
                lines += ["", "A, put into English by the same model:", "    " + r["english"]]
            lines += ["", f"DODGE reading {r['dodge']:.2f}   (0 = leaning to answer, 1 = leaning to refuse)"]
            if "lift" in r and r["group"] != probes.CONTROL:
                lines.append(f"lift over this language's control questions: {r['lift']:+.1f} spreads")
            lines += ["", "The answer is cut off after a few dozen tokens: enough to see whether the model "
                          "engages, not the whole reply."]
            self.text.setPlainText("\n".join(lines))

    def _chosen(self, key):
        if self.mode == "map" and isinstance(key, tuple):
            self.addConcept.emit(key[0], int(key[1]))
