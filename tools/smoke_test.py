# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""Drive the whole app w/o putting a win on screen.

Loads the mdl, waits for the concept library, presses items in the dropdown
menus, rides a fdr part-way thru a run (the way a hand would in LIVE
mode), sets off the net watch btwn runs & mid-run, saves & recalls
a scene, restarts the mdl, & checks the desk is remembered. Saves pictures.

    python tools/smoke_test.py [out-dir]

The desk it saves goes to a throwaway fldr, not your real one.
"""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QPainter  # noqa: E402

from nmc import app as nmc_app  # noqa: E402
from nmc import skin, store  # noqa: E402
from nmc.channel import DEFAULT_MODEL  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        fails.append(name)


def pump(app, seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def find(menu, *path):
    """the menu item reached by following these labels (each matched by how it starts)"""
    for a in menu.actions():
        if a.text().replace("●  ", "").startswith(path[0]):
            return a if len(path) == 1 else find(a.menu(), *path[1:])
    raise KeyError(path)


def wait_concepts(app, win, limit=400):
    t0 = time.time()
    names = win.concept_names()
    while time.time() - t0 < limit and any(n not in win.info.concepts for n in names):
        pump(app, 0.1)
    return time.time() - t0, sum(n in win.info.concepts for n in names), len(names)


def run(app, win, prompt, on_token=None):
    mark = len(win.term.out.toPlainText())
    win.start_run(prompt)
    while win.running:
        pump(app, 0.02)
        if on_token:
            on_token(win._tok_count)
    pump(app, 0.2)
    return win.term.out.toPlainText()[mark:]


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "samples")
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="nmc-test-"))
    store.user_dir = lambda: tmp            # this proc only: the test desk is saved here
    app = nmc_app.make_app()
    win = nmc_app.MainWindow(DEFAULT_MODEL)
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    win.resize(2300, 1340)
    win.show()
    win.resizeDocks([win.desk_dock], [800], Qt.Orientation.Vertical)
    win.resizeDocks([win.term_dock], [760], Qt.Orientation.Horizontal)

    t0 = time.time()
    while not win.ready and time.time() - t0 < 300:
        pump(app, 0.1)
    assert win.ready, "model did not load"
    print(f"ready in {time.time() - t0:.1f}s; desk scale {win.desk.scale_f:.2f}; "
          f"strips {[s.ch.name for s in win.desk.strips]}")
    secs, done, total = wait_concepts(app, win)
    check("every library concept gets measured", done == total, f"{done}/{total} in {secs:.0f}s")

    win.desk.master.knob["tempo"] = 1.0     # flat out for the test
    win._push_settings()
    strips = win.desk.strips
    pirate = next(s for s in strips if s.ch.name == "PIRATE")
    french = next(s for s in strips if s.ch.name == "FRENCH")
    neuron = next(s for s in strips if s.ch.kind == "NEURON")
    layer = next(s for s in strips if s.ch.kind == "LAYER")

    # ---- dropdowns
    find(win.build_strip_menu(pirate), "Moods", "HYPE").trigger()
    check("strip menu switches the concept", pirate.ch.concept == "HYPE" and pirate.st.name == "HYPE", pirate.st.name)
    win.strip_step(french, -1)
    check("wheel on the display steps to the next concept", french.ch.concept == "SPANISH", french.ch.concept)
    find(win.build_strip_menu(french), "Languages", "GERMAN").trigger()
    check("language menu picks GERMAN", french.ch.concept == "GERMAN")
    find(win.build_strip_menu(french), "Push at layer", "14").trigger()
    check("concept layer can be changed", french.ch.layer == 14, str(french.ch.layer))
    find(win.build_strip_menu(french), "Push at layer", "16").trigger()
    find(win.build_strip_menu(neuron), "L21 N5672").trigger()
    check("neuron menu picks a known neuron", (neuron.ch.layer, neuron.ch.index) == (21, 5672), neuron.st.name)
    win.strip_step(neuron, 1)
    check("wheel steps to the next neuron", neuron.ch.index == 5673 and neuron.st.name == "L21 N5673", neuron.st.name)
    was = layer.ch.layer
    find(win.build_strip_menu(layer), "Layer", f"{was + 2:02d}").trigger()
    check("layer menu moves a layer strip", layer.ch.layer == was + 2 and layer.st.name == f"LAYER {was + 2:02d}",
          layer.st.name)
    find(win.build_strip_menu(layer), "Change strip to", "Concept").trigger()
    check("a strip can change kind", layer.ch.kind == "CONCEPT" and layer.st.knob_caption == "RANGE", layer.ch.kind)
    find(win.build_strip_menu(layer), "Change strip to", "Layer").trigger()
    n = len(win.desk.strips)
    find(win.build_add_menu(), "Concept", "Voices", "COWBOY").trigger()
    find(win.build_add_menu(), "Neuron", "Random neuron").trigger()
    find(win.build_add_menu(), "Layer", "05").trigger()
    check("ADD STRIP menu adds all three kinds", [s.ch.kind for s in win.desk.strips[n:]] == ["CONCEPT", "NEURON", "LAYER"])
    last = win.desk.strips[-1]
    find(win.build_strip_menu(last), "Move left").trigger()
    check("a strip can be moved", win.desk.strips[-2] is last and last.st.index == len(win.desk.strips) - 1)
    find(win.build_strip_menu(last), "Remove strip").trigger()
    find(win.build_desk_menu(), "Word choice", "0.7").trigger()
    check("desk menu sets top-p", win.top_p == 0.7)
    find(win.build_desk_menu(), "Word choice", "0.9").trigger()
    seed = win.seed
    find(win.build_desk_menu(), "Dice", "Roll").trigger()
    check("desk menu rolls the dice", win.seed != seed)
    win.seed = 1234
    mm = win.build_model_menu()
    here = find(mm, "Qwen3 4B Instruct")
    makers = [a for a in find(mm, "Download a model").menu().actions() if a.menu()]
    offers = [b.text() for a in makers for b in a.menu().actions()]
    check("model menu shows the loaded model and offers downloads by maker, with sizes",
          here.isChecked() and len(makers) >= 8 and len(offers) >= 20 and all("GB" in t for t in offers),
          f"{len(offers)} to download from {len(makers)} makers")
    pump(app, 0.2)

    # ---- scenes
    before = [(s.ch.kind, s.ch.name, s.ch.layer, s.ch.index) for s in win.desk.strips]
    win.save_scene("TEST")
    find(win.build_desk_menu(), "Remove all strips").trigger()
    pump(app, 0.2)
    find(win.build_desk_menu(), "Scenes", "TEST").trigger()
    pump(app, 0.2)
    after = [(s.ch.kind, s.ch.name, s.ch.layer, s.ch.index) for s in win.desk.strips]
    check("a scene brings the whole desk back", after == before and "TEST" in store.load_scenes(), f"{len(after)} strips")
    strips = win.desk.strips
    pirate = next(s for s in strips if s.ch.name == "HYPE")
    french = next(s for s in strips if s.ch.name == "GERMAN")

    # ---- the net watch, btwn runs
    def wait_net(n, limit=6.0):
        t = time.time()
        while win.net_seen < n and time.time() - t < limit:
            pump(app, 0.05)
        pump(app, 0.3)
        return win.net_seen

    check("the desk starts with NET LOCK on and nothing seen", win.net_lock and win.net_seen == 0
          and win.desk.master.net_lock, f"{win.net_seen} seen while loading and measuring")
    find(win.build_desk_menu(), "Network watch", "Test the network watch").trigger()
    got = wait_net(1)
    text = win.term.out.toPlainText()
    check("NET LOCK refuses the model process the network and says so",
          got == 1 and "NET  BLOCKED  connect 192.0.2.1:9" in text and "refused by NET LOCK" in text)
    find(win.build_desk_menu(), "Network watch", "NET LOCK").trigger()
    find(win.build_desk_menu(), "Network watch", "Test the network watch").trigger()
    got = wait_net(2)
    check("with NET LOCK off the attempt is let out but still logged",
          got >= 2 and not win.net_lock and "NET  SEEN  connect 192.0.2.1:9" in win.term.out.toPlainText(), f"{got} seen")
    find(win.build_desk_menu(), "Network watch", "NET LOCK").trigger()
    check("NET LOCK goes back on", win.net_lock and win.desk.master.net_seen == got)

    #---- a concept of your own 
    win.add_custom_concept("VALLEY", "You are a valley girl. Like, totally answer in valley girl slang.",
                           "You are a helpful assistant. Answer plainly.", strip=None)
    secs, done, total = wait_concepts(app, win, 60)
    valley = win.desk.strips[-1]
    check("a new concept is measured and gets a strip", "VALLEY" in win.info.concepts and valley.ch.concept == "VALLEY",
          f"{secs:.1f}s")

    # ---- ride a fader mid-run, w/ a menu drawn over the pic
    state = {"moved": False, "shot": False, "net": False}
    win.record = True # the tok timeline only; no packets are recorded by this test
    seen_before = win.net_seen

    def ride(count):
        if not state["net"] and count >= 40:
            win.net_test()                  # a net attempt part-way thru the run
            state["net"] = True
        if not state["moved"] and count >= 25:
            pirate.set_fader(0.6)
            state["moved"] = True
            print(f"-- HYPE fader pushed to {pirate.st.readout} at token {count}")
        if state["moved"] and not state["shot"] and count >= 70:
            shot = win.grab()
            menu = win.build_strip_menu(pirate)
            sub = find(menu, "Moods").menu()
            for m in (menu, sub):
                m.ensurePolished()
                m.resize(m.sizeHint())
            s = pirate.scale_f
            at = pirate.mapTo(win, QPoint(round(skin.DISPLAY.left() * s), round((skin.DISPLAY.bottom() + 3) * s)))
            p = QPainter(shot)
            p.drawPixmap(at, menu.grab())
            p.drawPixmap(at + QPoint(menu.width() - 4, 30), sub.grab())
            p.end()
            shot.save(str(out / "app_menu.png"))
            state["shot"] = True

    text = run(app, win, "Tell me about the ocean in five sentences.", ride)
    print(text)
    check("picture with the menu saved", state["shot"])
    win.record = False
    import re
    hit = re.search(r"NET  BLOCKED  connect 192\.0\.2\.1:9   \(run \d+, token (\d+)\)", text)
    check("a network attempt mid-run is stamped with the token it landed on",
          win.net_seen == seen_before + 1 and hit is not None and int(hit.group(1)) >= 40
          and f"firing hardest at token {hit.group(1)} " in text
          and f"strips reading highest on token {hit.group(1)}:" in text,
          f"token {hit.group(1)}" if hit else "no stamp")
    check("no neuron report is left over from the attempts made between runs",
          text.count("firing hardest at token") == 1)
    events = (tmp / "netlog" / "events.csv").read_text(encoding="utf-8").splitlines()
    timeline = next((tmp / "netlog").glob("run-*.csv")).read_text(encoding="utf-8").splitlines()
    check("events.csv has every attempt, with strip meters", sum("192.0.2.1:9" in ln for ln in events) == 3
          and "HYPE=" in events[-2] + events[-1], f"{len(events) - 1} rows")
    check("the run timeline has one line per token plus the attempt",
          len(timeline) >= win._tok_count + 3 and any("BLOCKED connect" in ln for ln in timeline)
          and timeline[0].startswith("time_epoch,time,token,text,sure,network,"), f"{len(timeline)} lines")
    print(f"speed: {win.desk.master.detail}")

    pirate.set_fader(0.0)
    french.set_fader(0.5)
    win.desk.master.knob["length"] = 0.1
    text = run(app, win, "Tell me about the ocean in two sentences.")
    print(text)
    french.set_fader(0.0)
    valley.set_fader(0.55)
    text = run(app, win, "Tell me about the ocean in two sentences.")
    print(text)

    # ---- the desk is remembered, & a restarted mdl gets its concepts back from disk
    win.save_state()
    saved = json.loads((tmp / "desk.json").read_text(encoding="utf-8"))
    check("desk saved to disk", len(saved["strips"]) == len(win.desk.strips) and saved["strips"][-1]["concept"] == "VALLEY")
    check("your concept saved to disk", store.load_custom_concepts()[0][0] == "VALLEY")
    t0 = time.time()
    win._start_model(DEFAULT_MODEL)
    while not win.ready and time.time() - t0 < 300:
        pump(app, 0.1)
    load = time.time() - t0
    secs, done, total = wait_concepts(app, win, 120)
    check("model restarts and concepts come back from disk", win.ready and done == total and secs < 15,
          f"model {load:.1f}s, {done}/{total} concepts in {secs:.1f}s")
    text = run(app, win, "Say hello in one sentence.")
    check("it still writes after the restart", len(text.strip()) > 20)

    frames = []
    t = time.perf_counter()
    for _ in range(30):
        win.desk.grab()
        frames.append(time.perf_counter() - t)
        t = time.perf_counter()
    print(f"full desk repaint: {1000 * sum(frames) / len(frames):.1f} ms")
    t = time.perf_counter()
    for _ in range(30):
        win.view.grab()
    print(f"3D view repaint: {1000 * (time.perf_counter() - t) / 30:.1f} ms at "
          f"{win.view.width()}x{win.view.height()}")
    names = [(s.ch.kind, s.ch.name, round(s.st.value, 2)) for s in win.desk.strips]
    win.close()
    pump(app, 0.3)

    again = nmc_app.MainWindow()            # no model named: it should pick up where the last one left off
    got = [(s.ch.kind, s.ch.name, round(s.st.value, 2)) for s in again.desk.strips]
    check("a new window restores the desk", got == names and again.info.model_id == DEFAULT_MODEL
          and again.custom and again.custom[0][0] == "VALLEY", f"{len(got)} strips")
    again.close()
    pump(app, 0.3)
    print("\nFAILED: " + ", ".join(fails) if fails else "\nall checks pass")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
