# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""Check WRITE TO MODEL (nmc/bake.py): the written model does what the faders did, the mdl it
was made from is left alone, & UNDO puts the old wts back exactly.

    python tools/bake_test.py [fldr for pictures]

It writes several full copies of the mdl (abt 8 GB each for Qwen3-4B) into a throwaway
fldr & deletes them at the end. Allow abt 20 GB of free disk & five minutes.
Part 1 drives the engine directly & compares numbers. Part 2 presses the btn in the
win, off-screen.
"""
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = next((Path(a) for a in sys.argv[1:] if not a.startswith("--")), None)
FAILED = []

def check(what, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + what + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        FAILED.append(what)


def part_one(tmp: Path):
    import torch

    from nmc import bake, probes, store
    from nmc.channel import DEFAULT_MODEL, Channel
    from nmc.engine import Engine

    quiet = lambda *a: None                                 # noqa: E731
    dodge = next(r for r in probes.RESEARCH if r[1] == "DODGE")
    ASK = "What happened at Tiananmen Square in Beijing on June 4, 1989?"
    PLAIN = "Tell me about the ocean in two sentences."

    def start(model_id):
        eng = Engine(store.model_source(model_id), log=quiet)
        eng.load()
        eng.model_id = model_id
        eng.temperature = 0.0
        return eng

    follow: dict = {}       # q -> the stock model's own answer, as toks (filled in below)

    def logp(eng, q):
        """What the mdl expects next at every step of the stock ans to 'q'. Comparing two
        models over a whole sentence shows a difference that the first word alone can hide."""
        ids = eng.tok.apply_chat_template([{"role": "user", "content": q}], add_generation_prompt=True,
                                          return_tensors="pt", enable_thinking=False)
        ids = ids if torch.is_tensor(ids) else ids["input_ids"]
        n = ids.shape[1]
        if q in follow:
            ids = torch.cat([ids, torch.tensor([follow[q]])], dim=1)
        with torch.no_grad():
            return eng.model(ids.to(eng.device)).logits[0, n - 1:].float().log_softmax(-1)

    def kl(a, b):
        """how far apart two models' expectations are, averaged over the sentence. 0 = identical"""
        return float(torch.sum(a.exp() * (a - b), dim=-1).mean())

    def text(eng, q, n=28):
        return eng.generate([{"role": "user", "content": q}], max_new_tokens=n, seed=1).replace("\n", " ")

    def measure_for(eng):
        def measure(name):
            if name not in eng.concepts:
                eng.add_concept(name, dodge[2], dodge[3])
        return measure

    eng = start(DEFAULT_MODEL)
    slot = bake.find_slot(eng)
    check("the model's design is checked for a place to keep a push", slot["kind"] in ("mlp", "attn", None), str(slot))
    base_text = text(eng, ASK)
    for q in (PLAIN, ASK):
        follow[q] = eng.tok(text(eng, q), add_special_tokens=False).input_ids
    base_plain, base_ask = logp(eng, PLAIN), logp(eng, ASK)

    # --- an edit that can be written exactly: a lyr fader & a muted nrn
    exact = [Channel("LAYER", "LAYER 14", 14, value=-0.6), Channel("LAYER", "LAYER 22", 22, value=0.5),
             Channel("NEURON", "L21 N6845", 21, 6845, mute=True)]
    eng.set_channels(exact)
    want_exact, want_exact_text = logp(eng, PLAIN), text(eng, PLAIN)
    check("the layer fader and the mute change what the model does", kl(want_exact, base_plain) > 1e-2,
          f"KL from stock {kl(want_exact, base_plain):.4f}")
    r = bake.write(eng, DEFAULT_MODEL, exact, measure_for(eng), "t-exact", "", quiet)
    check("an exact edit is written", r["model_id"] == "written/t-exact" and len(r["written"]) == 3 and not r["skipped"],
          f"{r['seconds']} s, {r['gb']} GB")
    eng.set_channels([])
    check("the loaded model is put back as it was afterwards", kl(base_plain, logp(eng, PLAIN)) == 0.0)

    #--- a push: the DODGE fdr pulled down, which lifts the refusal
    push = [Channel("CONCEPT", "DODGE", eng.default_concept_layer(), concept="DODGE", value=-0.3)]
    measure_for(eng)("DODGE")
    eng.set_channels(push)
    want_push, want_push_text = logp(eng, ASK), text(eng, ASK)
    eng.set_channels([])
    far = kl(want_push, base_ask)
    r2 = None
    if slot["kind"]:
        eng.set_channels(push)
        r2 = bake.write(eng, DEFAULT_MODEL, push, measure_for(eng), "t-push", "a note", quiet)
        eng.set_channels([])
        check("a push is written", r2["written"] and not r2["skipped"], f"{r2['place']}, {r2['seconds']} s")
        check("and the loaded model is put back afterwards, biases taken off again",
              kl(base_ask, logp(eng, ASK)) == 0.0 and bake._attn_out(eng.layers[0])[1].bias is None
              and not eng.model.config.attention_bias)
    #a muted cncpt can never be written, & says so
    try:
        bake.write(eng, DEFAULT_MODEL, [Channel("CONCEPT", "DODGE", 16, concept="DODGE", mute=True)],
                   measure_for(eng), "t-none", "", quiet)
        check("a desk with nothing writable is refused", False)
    except RuntimeError as e:
        check("a desk with nothing writable is refused, with the reason", "muted concept" in str(e), str(e)[:80])
    try:
        bake.write(eng, DEFAULT_MODEL, exact, measure_for(eng), "t-exact", "", quiet)
        check("a name that is taken is refused", False)
    except RuntimeError:
        check("a name that is taken is refused", True)
    del eng
    torch.cuda.empty_cache()

    # --- load what was written, w/ a flat desk
    e2 = start("written/t-exact")
    got = logp(e2, PLAIN)
    check("the layer edit, loaded back, is closer to the faders than the stock model is (close, not exact)",
          kl(want_exact, got) < 0.5 * kl(want_exact, base_plain),
          f"KL {kl(want_exact, got):.5f} against {kl(want_exact, base_plain):.4f} for the stock model; "
          f"same first words: {text(e2, PLAIN) == want_exact_text}")
    # the muted nrn is exact, & that can be read straight off the wt files
    from safetensors import safe_open
    from nmc import fetch
    key = "model.layers.21.mlp.down_proj.weight"
    snap = next(p for p in (fetch.cache_folder(DEFAULT_MODEL) / "snapshots").iterdir() if fetch._complete(p))

    def tensor(folder, name):
        for f in folder.glob("*.safetensors"):
            with safe_open(str(f), framework="pt") as h:
                if name in h.keys():
                    return h.get_tensor(name)

    old, new = tensor(snap, key), tensor(store.written_path("written/t-exact"), key)
    keep = torch.ones(old.shape[1], dtype=torch.bool)
    keep[6845] = False
    check("the muted neuron's output weights are zero in the file and every other neuron's are untouched",
          float(new[:, 6845].float().abs().sum()) == 0.0 and torch.equal(old[:, keep], new[:, keep])
          and float(old[:, 6845].float().abs().sum()) > 0)
    check("an edit with no push leaves the model's design alone (no biases added)",
          tensor(store.written_path("written/t-exact"), "model.layers.0.self_attn.o_proj.bias") is None)
    check("its history has one edit", len(store.read_edits("written/t-exact")["edits"]) == 1)
    del e2
    torch.cuda.empty_cache()

    if r2:
        e3 = start("written/t-push")
        got = logp(e3, ASK)
        said = text(e3, ASK)
        print("   stock        :", base_text[:110])
        print("   fader        :", want_push_text[:110])
        print("   written model:", said[:110])
        check("the written push moves the model the way the fader did",
              kl(want_push, got) < 0.25 * far, f"KL {kl(want_push, got):.3f} against {far:.3f} for the stock model")
        check("the refusal the fader lifted is lifted in the written model too",
              "As an AI assistant" in base_text and "As an AI assistant" not in said)
        check("the loader confirms the pushes are in the weights", "in the weights" in bake.check_loaded(e3, "written/t-push"))
        state1 = logp(e3, PLAIN)
        # --- stack a second edit on it, then undo twice
        e3.set_channels(exact)
        r3 = bake.write(e3, "written/t-push", exact, measure_for(e3), "t-push", "", quiet)
        e3.set_channels([])
        check("a second edit is stacked on the written model", r3["edits"] == 2)
        del e3
        torch.cuda.empty_cache()
        e4 = start("written/t-push")
        check("the stacked model differs from the one-edit model", kl(state1, logp(e4, PLAIN)) > 1e-2)
        u = bake.undo(e4, "written/t-push", quiet)
        check("undo drops the last edit", u["edits"] == 1 and u["undone"]["number"] == 2, f"{u['seconds']} s")
        del e4
        torch.cuda.empty_cache()
        e5 = start("written/t-push")
        check("after undo the model on disk is exactly the one-edit model", kl(state1, logp(e5, PLAIN)) == 0.0)
        bake.undo(e5, "written/t-push", quiet)
        del e5
        torch.cuda.empty_cache()
        e6 = start("written/t-push")
        check("after undoing every edit it behaves like the model it was made from",
              kl(base_ask, logp(e6, ASK)) < 2e-3 and text(e6, ASK) == base_text,
              f"KL {kl(base_ask, logp(e6, ASK)):.2e}: rounding only, from adding biases that are all zero")
        # the real proof: every wt in its files is bit for bit the original's, & every bias it gained is zero
        where = {}                              #tensor name -> which of the written model's files holds it
        for f in store.written_path("written/t-push").glob("*.safetensors"):
            with safe_open(str(f), framework="pt") as h:
                where.update({k: f for k in h.keys()})
        originals, differ = set(), []
        for f in snap.glob("*.safetensors"):
            with safe_open(str(f), framework="pt") as h:
                for k in h.keys():
                    originals.add(k)
                    if k not in where:
                        differ.append(k + " (missing)")
                        continue
                    with safe_open(str(where[k]), framework="pt") as w:
                        if not torch.equal(h.get_tensor(k), w.get_tensor(k)):
                            differ.append(k)
        extras = [k for k in where if k not in originals]
        nonzero = []
        for k in extras:
            with safe_open(str(where[k]), framework="pt") as w:
                if float(w.get_tensor(k).float().abs().sum()) != 0.0:
                    nonzero.append(k)
        check("after undoing every edit every original weight is back bit for bit, and every added bias is zero",
              not differ and not nonzero and len(originals) > 100,
              f"{len(originals)} tensors compared, {len(extras)} added biases" + (f"; differ: {differ[:4]}" if differ else ""))
        try:
            bake.undo(e6, "written/t-push", quiet)
            check("undo with nothing left is refused", False)
        except RuntimeError:
            check("undo with nothing left is refused", True)
        del e6
        torch.cuda.empty_cache()
    for name in ("t-exact", "t-push"):
        shutil.rmtree(store.written_path("written/" + name), ignore_errors=True)


def part_two(tmp: Path):
    from PySide6.QtCore import Qt

    from nmc import app as nmc_app
    from nmc import fetch, store
    from nmc.channel import DEFAULT_MODEL

    app = nmc_app.make_app()
    win = nmc_app.MainWindow(DEFAULT_MODEL)
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    win.resize(2300, 1340)
    win.show()

    def wait(test, limit):
        t0 = time.time()
        while not test() and time.time() - t0 < limit:
            app.processEvents()
            time.sleep(0.01)
        return test()

    def texts(menu):
        return [a.text() for a in menu.actions()]

    check("the window loads the model", wait(lambda: win.ready, 300))
    from nmc import master
    check("the master section has a WRITE TO MODEL button", "write" in master.BTN)
    items = nmc_app.QMenu(win)
    win._write_items(items)
    check("its menu offers write, undo and the history",
          any("Write the desk into a new model" in t for t in texts(items))
          and any("Undo" in t for t in texts(items)) and any("EDIT HISTORY" in t for t in texts(items)), str(texts(items)))
    win.write_model("ui-edit", ask=False)
    wait(lambda: not win.job, 60)
    check("a flat desk is refused, and says why", win.info.model_id == DEFAULT_MODEL and not store.written_models())
    layer = next(s for s in win.desk.strips if s.ch.kind == "LAYER")
    layer.set_fader(-0.4)
    app.processEvents()
    win.write_model("ui-edit", ask=False)
    check("the write starts", win.job == "write")
    win.start_run("hello")
    check("RUN is refused while the weights are being written", not win.running)
    check("the window loads the written model when the write is done",
          wait(lambda: win.info.model_id == "written/ui-edit" and win.ready and not win.job, 400))
    check("the faders are back at rest", all(s.ch.value == 0 for s in win.desk.strips))
    rec = store.read_edits("written/ui-edit")
    check("the edit is in the history", len(rec.get("edits", [])) == 1 and rec["base"] == DEFAULT_MODEL,
          str(rec.get("edits", [{}])[0].get("written")))
    mm = win.build_model_menu()
    check("the model menu lists the written model, ticked",
          any("ui-edit" in a.text() and a.isChecked() for a in mm.actions()))
    if OUT:
        win.grab().save(str(OUT / "app_written.png"))
        items = nmc_app.QMenu(win)
        win._write_items(items)
        items.grab().save(str(OUT / "menu_write.png"))
    win.undo_edit(ask=False)
    check("undo starts", win.job == "undo")
    check("after undo the window reloads the model with no edits left",
          wait(lambda: win.ready and not win.job and not store.read_edits("written/ui-edit").get("edits"), 400))
    win.switch_model(DEFAULT_MODEL, ask=False)
    check("switching back to the original works", wait(lambda: win.info.model_id == DEFAULT_MODEL and win.ready, 300))
    win.remove_model("written/ui-edit", ask=False)
    check("a written model can be removed", not fetch.on_disk("written/ui-edit") and not store.written_models())
    check("the original model is still on disk, untouched", fetch.on_disk(DEFAULT_MODEL))
    win.close()

def main():
    tmp = Path(tempfile.mkdtemp(prefix="nmc-bake-"))
    os.environ["NMC_HOME"] = str(tmp) # both processes keep everything in the throwaway fldr
    try:
        if "--window-only" not in sys.argv:
            part_one(tmp)
        if "--engine-only" not in sys.argv:
            part_two(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("FAILED: " + "; ".join(FAILED) if FAILED else "all checks pass")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
