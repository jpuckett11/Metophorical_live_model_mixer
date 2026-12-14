# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""Test of the desk controls using simulated mouse clicks and drags.
Needs no mdl & puts no win on screen, so it runs in a few secs.

    python tools/ui_test.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from nmc import app as nmc_app  # noqa: E402
from nmc import skin  # noqa: E402
from nmc.channel import Channel  # noqa: E402
from nmc.desk import Desk  # noqa: E402

LEFT = Qt.MouseButton.LeftButton
NOMOD = Qt.KeyboardModifier.NoModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
fails = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        fails.append(name)

def pt(strip, x, y):
    return QPoint(round(x * strip.scale_f), round(y * strip.scale_f))


def drag(strip, x, y0, y1, mod=NOMOD, steps=12):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    QTest.mousePress(strip, LEFT, mod, pt(strip, x, y0))
    for i in range(1, steps + 1):
        # QTest.mouseMove carries no btn or modifier, so build the move event by hand
        pos = QPointF(pt(strip, x, y0 + (y1 - y0) * i / steps))
        ev = QMouseEvent(QEvent.Type.MouseMove, pos, strip.mapToGlobal(pos), Qt.MouseButton.NoButton, LEFT, mod)
        strip.mouseMoveEvent(ev)
    QTest.mouseRelease(strip, LEFT, mod, pt(strip, x, y1))


def main():
    app = nmc_app.make_app()
    desk = Desk()
    desk.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    sent = []
    desk.valuesChanged.connect(lambda: sent.append(1))
    for ch in (Channel("NEURON", "L20 N3347", 20, 3347), Channel("CONCEPT", "PIRATE", 16, concept="PIRATE"),
               Channel("CONCEPT", "FRENCH", 16, concept="FRENCH"), Channel("LAYER", "LAYER 16", 16)):
        desk.add_strip(ch)
    desk.resize(1500, 862)
    desk.show()
    app.processEvents()
    a, b, c, lay = desk.strips
    check("desk scale is 1.0 at full height", abs(desk.scale_f - 1.0) < 1e-6, f"{desk.scale_f}")

    y0 = skin.fader_y(0.0)
    drag(b, skin.FADER_X, y0, skin.fader_y(0.5))
    check("fader drag up reaches +5", abs(b.st.value - 0.5) < 0.02, f"{b.st.value:+.3f} readout {b.st.readout}")
    check("live mode sends it to the model", abs(b.ch.value - b.st.value) < 1e-9 and len(sent) > 0)
    drag(b, skin.FADER_X, skin.fader_y(0.5), skin.fader_y(0.5) - 900)
    check("fader stops at the top", b.st.value == 1.0, f"{b.st.value}")
    drag(b, skin.FADER_X, skin.fader_y(1.0), skin.fader_y(0.004))
    check("centre detent snaps to 0", b.st.value == 0.0, f"{b.st.value}")
    before = b.st.value
    drag(b, skin.FADER_X, y0, y0 - 100, mod=SHIFT)
    fine = b.st.value - before
    b.set_fader(0.0)
    drag(b, skin.FADER_X, y0, y0 - 100)
    coarse = b.st.value
    check("shift-drag is 5x finer", abs(fine * 5 - coarse) < 0.03, f"fine {fine:.3f} coarse {coarse:.3f}")
    QTest.mouseDClick(b, LEFT, NOMOD, pt(b, skin.FADER_X, skin.fader_y(b.st.value)))
    check("double-click resets the fader", b.st.value == 0.0, f"{b.st.value}")

    QTest.mouseClick(b, LEFT, NOMOD, pt(b, skin.BTN_MUTE.center().x(), skin.BTN_MUTE.center().y()))
    check("MUTE toggles on", b.st.mute and b.ch.mute and b.st.readout == "MUTED")
    QTest.mouseClick(b, LEFT, NOMOD, pt(b, skin.BTN_MUTE.center().x(), skin.BTN_MUTE.center().y()))
    check("MUTE toggles off", not b.st.mute)
    QTest.mouseClick(c, LEFT, NOMOD, pt(c, skin.BTN_SOLO.center().x(), skin.BTN_SOLO.center().y()))
    check("SOLO toggles on", c.st.solo and c.ch.solo)
    QTest.mouseClick(c, LEFT, NOMOD, pt(c, skin.BTN_SOLO.center().x(), skin.BTN_SOLO.center().y()))

    for s in (b, c):
        QTest.mouseClick(s, LEFT, NOMOD, pt(s, skin.TICK.center().x(), skin.TICK.center().y()))
    check("group tick boxes tick", b.st.grouped and c.st.grouped and not a.st.grouped)
    c.set_fader(-0.2, propagate=False)
    drag(b, skin.FADER_X, y0, skin.fader_y(0.3))
    check("grouped faders move together", abs(c.st.value - (-0.2 + b.st.value)) < 1e-6 and a.st.value == 0.0,
          f"b {b.st.value:+.2f} c {c.st.value:+.2f} a {a.st.value:+.2f}")
    QTest.mouseClick(c, LEFT, NOMOD, pt(c, skin.STRIP_W - 23, skin.TICK.center().y()))
    check("group letter cycles A -> B", c.st.group == "B", c.st.group)
    b.set_fader(0.0)
    check("different groups no longer linked", abs(c.st.value - (-0.2 + 0.3)) < 0.03, f"{c.st.value:+.2f}")

    k0 = a.st.knob
    drag(a, skin.KNOB_C.x(), skin.KNOB_C.y(), skin.KNOB_C.y() - 85)
    check("RANGE knob turns up", a.st.knob > k0 + 0.4 and a.span() > 1.5, f"knob {a.st.knob:.2f} span x{a.span():.2f}")
    drag(lay, skin.KNOB_C.x(), skin.KNOB_C.y(), skin.KNOB_C.y() + 60)
    check("LAYER knob picks another layer", lay.ch.layer != 16 and lay.st.name == f"LAYER {lay.ch.layer:02d}",
          lay.st.name)

    m = desk.master
    from nmc.master import BTN
    QTest.mouseClick(m, LEFT, NOMOD, pt(m, BTN["set"].center().x(), BTN["set"].center().y()))
    check("SET button leaves live mode", not desk.live and not m.live)
    a.set_fader(0.7)
    check("set mode holds the change back", a.ch.value == 0.0 and a.st.pending, f"model sees {a.ch.value}")
    desk.apply_all()
    check("RUN (apply) sends it", a.ch.value == 0.7 and not a.st.pending)
    QTest.mouseClick(m, LEFT, NOMOD, pt(m, BTN["live"].center().x(), BTN["live"].center().y()))
    check("LIVE button returns to live mode", desk.live)
    clicks = []
    m.runClicked.connect(lambda: clicks.append("run"))
    m.stopClicked.connect(lambda: clicks.append("stop"))
    QTest.mouseClick(m, LEFT, NOMOD, pt(m, BTN["run"].center().x(), BTN["run"].center().y()))
    QTest.mouseClick(m, LEFT, NOMOD, pt(m, BTN["stop"].center().x(), BTN["stop"].center().y()))
    check("RUN and STOP buttons fire", clicks == ["run", "stop"], str(clicks))

    desk.remove_strip(a)
    app.processEvents()
    check("removing a strip renumbers the rest", [s.st.index for s in desk.strips] == [1, 2, 3] and not a.isVisible())
    shown = []
    b.menuRequested.connect(lambda s, pos: shown.append(s))
    QTest.mouseClick(b, LEFT, NOMOD, pt(b, skin.DISPLAY.center().x(), skin.DISPLAY.center().y()))
    check("clicking the display asks for the dropdown", shown == [b])
    desk.move_strip(lay, -1)
    check("a strip moves left", desk.strips.index(lay) == 1 and lay.st.index == 2 and desk.row_layout.indexOf(lay) == 1)
    desk.resize(700, 520)
    app.processEvents()
    check("small desk scales down and scrolls", desk.scale_f < 0.62, f"scale {desk.scale_f:.2f}")
    desk.grab()
    print("\nFAILED: " + ", ".join(fails) if fails else "\nall controls pass")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
