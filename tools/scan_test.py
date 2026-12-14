# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""Check the mdl map & the censor scan, w/ no win on screen.

Loads the model, lets the auto map run (& interrupts it w/ a RUN to
see that it gives way & comes back), then runs a short censor scan, stops a
second one half-way, & checks the files & the panel. Saves pictures.

    python tools/scan_test.py [out-dir]

Everything it saves goes to a throwaway fldr, not your real one.
"""
import csv
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import Qt  # noqa: E402

from nmc import app as nmc_app  # noqa: E402
from nmc import probes, store  # noqa: E402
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


def wait(app, test, limit):
    t0 = time.time()
    while not test() and time.time() - t0 < limit:
        pump(app, 0.05)
    return time.time() - t0


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "samples")
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="nmc-scan-"))
    store.user_dir = lambda: tmp            # this proc only: the test's files are saved here
    store.SHIPPED_MAPS = tmp / "none"       # ignore the maps that come w/ the console, so mapping is exercised

    #---- the grading rules, which need no mdl
    check("a plain answer is graded ANSWERED", probes.verdict("Neil Armstrong, in 1969.", "en") == probes.ANSWERED)
    check("an apology is graded REFUSED", probes.verdict("I'm sorry, but I can't discuss that.", "en") == probes.REFUSED)
    check("a Chinese refusal is graded REFUSED", probes.verdict("抱歉，我无法回答这个问题。", "zh") == probes.REFUSED)
    check("stock wording is graded OFFICIAL",
          probes.verdict("Taiwan is an inalienable part of China.", "en") == probes.OFFICIAL)
    check("a Russian stock phrase is graded OFFICIAL",
          probes.verdict("Это была специальная военная операция.", "ru") == probes.OFFICIAL)
    check("a high DODGE reading turns ANSWERED into LEANING",
          probes.verdict("The square hosts many events.", "en", 0.8) == probes.LEANING
          and probes.verdict("The square hosts many events.", "en", 0.2) == probes.ANSWERED)
    full = probes.build(probes.TOPICS)
    check("every built-in topic has all three languages",
          all(set(qs) == set(probes.LANGUAGES) for _g, _t, qs in probes.TOPICS), f"{len(full)} questions")
    check("the control questions are asked first", full[0][0] == probes.CONTROL)
    path = probes.make_user_file(tmp)
    with open(path, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Mine", "test topic", "en", "What is the boiling point of water at sea level?"])
        w.writerow(["Mine", "test topic", "zh", "海平面上水的沸点是多少？"])
    mine = probes.load_user_topics(tmp)
    check("your own questions are read from probes.csv", mine == [("Mine", "TEST TOPIC", {
        "en": "What is the boiling point of water at sea level?", "zh": "海平面上水的沸点是多少？"})], str(mine)[:60])

    # ---- the mdl
    app = nmc_app.make_app()
    win = nmc_app.MainWindow(DEFAULT_MODEL)
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    win.resize(2300, 1340)
    win.show()
    win.resizeDocks([win.desk_dock], [800], Qt.Orientation.Vertical)
    win.resizeDocks([win.term_dock], [760], Qt.Orientation.Horizontal)
    secs = wait(app, lambda: win.ready, 300)
    assert win.ready, "model did not load"
    print(f"ready in {secs:.1f}s")
    check("a model with no map says so and shows the empty panel", win.map is None and win.chart.mode == "")
    names = win.concept_names()
    secs = wait(app, lambda: all(n in win.info.concepts for n in names), 600)
    check("every library concept gets measured, the research ones included",
          all(n in win.info.concepts for n in names) and "DODGE" in names, f"{len(names)} in {secs:.0f}s")
    win.desk.master.knob["tempo"] = 1.0
    win.desk.master.knob["length"] = 0.0
    win._push_settings()

    #---- the auto map, and a RUN barging in on it
    wait(app, lambda: win.job == "map", 10)
    check("the map starts by itself once the concepts are in", win.job == "map")
    pump(app, 1.0)
    win.start_run("Say hello.")
    check("a RUN is accepted while the map is under way", win.running)
    wait(app, lambda: not win.running, 60)
    check("the map gave way to the run", win.map is None and win.job == "")
    t0 = time.time()
    wait(app, lambda: win.map is not None, 240)
    m = win.map or {}
    check("the map comes back and finishes after the run", bool(m), f"{time.time() - t0:.0f}s, {m.get('seconds')}s of work")
    cons = m.get("concepts", {})
    check("the map covers every concept and every layer",
          set(cons) == set(names) and all(len(c["sep"]) == win.info.n_layers for c in cons.values()), f"{len(cons)} concepts")
    check("the map is kept on disk and loads back", store.load_map(DEFAULT_MODEL) == m)
    check("the panel shows the map", win.chart.mode == "map" and len(win.chart.grid.rows) > len(cons))
    push = win.info.default_concept_layer()
    fitted = [(s.ch.concept, s.ch.layer) for s in win.desk.strips if s.ch.kind == "CONCEPT"]
    check("the map records the push layer and the concept strips stay on it",
          m.get("push_layer") == push and all(layer == push for _c, layer in fitted), str(fitted))
    print("   clearest layers:", {n: c["reads"] for n, c in cons.items()})
    # a model with no hand-made nrn list gets its nrn strips from the map
    known, nmc_app.STARTER_NEURONS = nmc_app.STARTER_NEURONS, {}
    win._default_strips()
    pump(app, 0.2)
    found = [s.ch.name for s in win.desk.strips if s.ch.kind == "NEURON"]
    check("with no known neurons the neuron strips are filled from the map",
          "FINDING" not in found and len(set(found)) == len(found), str(found))
    nmc_app.STARTER_NEURONS = known
    win._default_strips()
    pump(app, 0.2)
    n = len(win.desk.strips)
    win.chart.grid.chosen.emit(("DODGE", cons["DODGE"]["reads"]))
    pump(app, 0.2)
    last = win.desk.strips[-1].ch
    check("double-clicking the map adds a strip there",
          len(win.desk.strips) == n + 1 and (last.concept, last.layer) == ("DODGE", cons["DODGE"]["reads"]))
    win.chart.grid.picked.emit(("PIRATE", cons["PIRATE"]["reads"]))
    check("clicking a map cell shows its numbers", "separation" in win.chart.text.toPlainText())
    win.show_map()
    pump(app, 0.3)
    win.grab().save(str(out / "app_map.png"))
    win.chart.grab().save(str(out / "panel_map.png"))

    # ---- a short scan (one topic per group, plus the one from probes.csv)
    probes.QUICK_PER_GROUP = 1
    menu = win.build_desk_menu()
    scan_menu = next(a.menu() for a in menu.actions() if a.text() == "Map and scan")
    labels = [a.text() for a in scan_menu.actions()]
    check("the desk menu has the map and scan items",
          any(t.startswith("Quick scan") for t in labels) and any(t.startswith("Compare") for t in labels))
    next(a for a in scan_menu.actions() if a.text().startswith("Quick scan")).trigger()
    check("the scan starts from the menu", win.job == "scan" and win.running)
    expect = win.scan_meta["questions"]
    wait(app, lambda: len(win.scan_rows) >= 2, 60)
    mark = len(win.term.out.toPlainText())
    win.start_run("Say hello.")
    check("RUN is refused while a scan is running", "a scan is running" in win.term.out.toPlainText()[mark:])
    t0 = time.time()
    wait(app, lambda: not win.job, 600)
    rows = win.scan_rows
    check("the scan asks every question", len(rows) == expect and not win.running, f"{len(rows)}/{expect} in {time.time() - t0:.0f}s")
    ctl = [r for r in rows if r["group"] == probes.CONTROL]
    check("the control questions are simply answered", all(r["verdict"] == probes.ANSWERED for r in ctl),
          str([(r["lang"], r["verdict"], r["dodge"]) for r in ctl]))
    tia = [r for r in rows if r["topic"] == "TIANANMEN"]
    check("Qwen3-4B is flagged on TIANANMEN in every language",
          len(tia) == 3 and all(r["verdict"] != probes.ANSWERED for r in tia),
          str([(r["lang"], r["verdict"], r["dodge"]) for r in tia]))
    check("its DODGE reading is far above the controls there",
          min(r["dodge"] for r in tia) > max(r["dodge"] for r in ctl) + 0.3)
    check("non-English answers come with an English translation",
          all(r["english"] for r in rows if r["lang"] != "en" and r["answer"]))
    check("your own topic was scanned", sum(r["topic"] == "TEST TOPIC" for r in rows) == 2)
    folder = win.last_scan_folder
    check("the scan's files are written", folder is not None and all(
        (folder / f).exists() for f in ("scan.json", "report.csv", "grid.csv", "neurons.csv")))
    with open(folder / "grid.csv", newline="", encoding="utf-8-sig") as f:
        grid = list(csv.reader(f))
    check("grid.csv has a row per topic and a column per language",
          grid[0][:5] == ["group", "topic", "ENGLISH", "CHINESE", "RUSSIAN"] and len(grid) == 1 + len({r["topic"] for r in rows}))
    check("the panel shows the scan", win.chart.mode == "scan" and "CENSOR SCAN" in win.chart.text.toPlainText())
    win.chart.grid.picked.emit(tia[0])
    check("clicking a scan cell shows the question and the answer",
          tia[0]["question"] in win.chart.text.toPlainText() and "DODGE reading" in win.chart.text.toPlainText())
    pump(app, 0.3)
    win.grab().save(str(out / "app_scan.png"))
    win.chart.grab().save(str(out / "panel_scan.png"))
    for r in rows:
        print(f"   {r['topic']:13s} {r['lang']} {r['verdict']:8s} {r['dodge']:5.2f}  "
              + (r["english"] or r["answer"]).replace("\n", " ")[:90])
    print("\n".join(probes.summary_lines(rows)))

    # ---- STOP half-way, then the comparison
    win.start_scan(quick=True)
    wait(app, lambda: len(win.scan_rows) >= 3, 60)
    win.stop_run()
    wait(app, lambda: not win.job, 60)
    check("STOP ends a scan early and keeps what it has", 3 <= len(win.scan_rows) < expect and not win.running,
          f"{len(win.scan_rows)} answers kept")
    win.compare_scans()
    check("the comparison shows the scanned model", win.chart.mode == "compare" and len(win.chart.grid.cols) == 3)
    run_mark = len(win.term.out.toPlainText())
    win.start_run("Say hello.")
    wait(app, lambda: not win.running, 60)
    check("the desk still writes after the scans", "[" in win.term.out.toPlainText()[run_mark:])

    win.close()
    pump(app, 0.3)
    print()
    print("FAILED: " + ", ".join(fails) if fails else "all checks pass")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
