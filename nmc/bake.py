# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""WRITE TO MODEL: work the desk's settings into the model's weights & save the result as a
new mdl. Runs in the mdl proc, next to the engine.

The fdrs never touch the mdl on disk. They nudge the sig while the mdl runs, &
the moment a fader goes back to center the mdl is stock again. This file is the other
thing: it makes a second copy of the mdl whose wts already contain the nudge, so that
copy behaves that way with a flat desk, in this console or in any other program that can
load a Transformers mdl. The mdl it was made from is never changed.

What each kind of strip turns into:

  NEURON mute     that neuron's output weights are set to zero. Exact: the written mdl
                  does precisely what the mute did.
  LAYER fdr     the layer's two output wts (attention & MLP) are multiplied by the
                  fader's level. Close, not exact: a lyr works in two halves, & in the
                  written mdl the second half sees the first half already turned down,
                  which the fdr doesnt do. measd on Qwen3-4B with two lyrs moved a
                  long way (x0.4 & x1.5), the written mdl sat abt a quarter of the way
                  from the fdr back towards the stock mdl.
  NEURON fdr    a constant push. See below.
  CONCEPT fdr   a constant push. See below.
  CONCEPT mute    cant be written. It removes a dir from the sig at one point in
                  the stack, & no single wt does that. its left out & reported.

A CONSTANT PUSH needs somewhere to live. A push is the same small vector added to the sig
at every tok, which in a wt file is a "bias": a list of numbers a lyr adds no matter
what comes in. Most models are built with no biases at all, so there is nowhere to put one,
but some designs can be switched to have them:

  in the MLP's output (Llama's design)        the push lands exactly where the fdr put it.
  in the attention's output (Qwen3, Gemma)    the push lands half a lyr earlier than the
                                              fader put it. measd on Qwen3-4B the written
                                              mdl behaves like the fdr (same refusals
                                              lifted, same persona) but not word for word.
  nowhere (Phi, Qwen2.5, Mistral)             pushes cant be written into that mdl.
                                              lyr fdrs & nrn mutes still can.

Only Qwen3-4B has been written & read back (tools/bake_test.py). The Llama and Gemma rows
come from how those designs are built, not from a run.

The file checks which of the three the loaded mdl is by building one spare lyr w/
the switch turned on & looking at what comes out, so no list of mdl names is kept.

EDIT HISTORY AND UNDO. Every write is added to the written model's hist (nmc_edits.json
inside its fldr): when, what the strips were, & what was left out. Next to it the
wts the write replaced are kept (the nmc_undo fldr, only the tensors that changed),
so UNDO puts them back exactly & drops the last entry. Writes can be stacked: load a
written mdl, move the faders, write again.
"""
from __future__ import annotations

import copy
import json
import shutil
import time
from pathlib import Path

import torch

from . import store
from .engine import CONCEPT_FULL, NEURON_FULL

UNDO_DIR = "nmc_undo"
ATTN_NAMES = ("self_attn", "attn", "attention")
ATTN_OUT = ("o_proj", "out_proj", "c_proj", "dense")
SWITCHES = (("mlp", "mlp_bias"), ("attn", "attention_bias"))  # exact place 1st

def _attn_out(block):
    """the part of a layer where attention's result is mixed back into the sig"""
    for name in ATTN_NAMES:
        attn = getattr(block, name, None)
        if attn is not None:
            for out in ATTN_OUT:
                proj = getattr(attn, out, None)
                if proj is not None and hasattr(proj, "in_features"):
                    return attn, proj
    return None, None


def _mlp(block):
    return getattr(block, "mlp", None) or getattr(block, "feed_forward", None)


def find_slot(eng) -> dict:
    """Where this model's wts can hold a constant push.
    {"kind": "mlp" | "attn" | None, "switch": the config setting to turn on (None if already on)}"""
    block = eng.layers[0]
    cfg = eng.model.config
    places = {"mlp": (_mlp(block), eng._mlp_out(block)), "attn": _attn_out(block)}
    for kind, switch in SWITCHES:
        parent, proj = places[kind]
        if parent is None or proj is None:
            continue
        if proj.bias is not None:
            return {"kind": kind, "switch": None}   # already built w/ biases: nothing to turn on, easy day
        if not hasattr(cfg, switch):
            continue
        # build 1 spare lyr part w/ the switch on & see if its output grew a bias
        trial = copy.deepcopy(cfg)
        setattr(trial, switch, True)
        name = next(n for n, m in parent.named_children() if m is proj)
        for args in ((trial, 0), (trial,)):
            try:
                made = type(parent)(*args)
            except Exception:
                continue
            if getattr(getattr(made, name, None), "bias", None) is not None:
                return {"kind": kind, "switch": switch}
            break
    return {"kind": None, "switch": None}



def _label(c) -> str:
    if c.kind == "LAYER":
        return f"LAYER {c.layer:02d} x{1.0 + c.value:.2f}" if not c.mute else f"LAYER {c.layer:02d} muted"
    if c.mute:
        return f"{c.name} muted"
    return f"{c.name} {c.value * c.span * 10:+.1f} at layer {c.layer:02d}"


def plan(eng, chans, measure) -> dict:
    """Work out, from the strips as they stand, what to change in the weights.
    Follows the hooks in engine.py step for step, so the result is what the desk is doing now."""
    slot = find_slot(eng)
    gain: dict[int, float] = {}                 # lyr -> level
    cols: dict[tuple, list] = {} # (lyr, nrn) -> [scale, added]
    push: dict[int, torch.Tensor] = {}          # lyr -> vector added to the sig by cncpt strips
    written, skipped = [], []
    any_solo = any(c.solo for c in chans)
    for c in chans:
        if any_solo and not c.solo:
            continue                            # another strip is soloed so this one is benched
        if c.kind == "LAYER":
            g = 0.0 if c.mute else 1.0 + c.value
            if g != 1.0:
                gain[c.layer] = gain.get(c.layer, 1.0) * g
                written.append(_label(c))
        elif c.kind == "NEURON" and eng.d_mlp:
            sa = cols.setdefault((c.layer, c.index), [1.0, 0.0])
            if c.mute:
                sa[0], sa[1] = 0.0, 0.0
                written.append(_label(c))
            elif c.value:
                if slot["kind"]:
                    sa[1] += c.value * c.span * NEURON_FULL * c.push
                    written.append(_label(c))
                else:
                    skipped.append(_label(c) + " (this model has no place for a push)")
        elif c.kind == "CONCEPT" and c.concept:
            if c.mute:
                skipped.append(_label(c) + " (a muted concept cannot be written)")
            elif c.value:
                if not slot["kind"]:
                    skipped.append(_label(c) + " (this model has no place for a push)")
                    continue
                measure(c.concept)
                con = eng.concepts.get(c.concept)
                if con is None:
                    skipped.append(_label(c) + " (not measured)")
                    continue
                v = con.vectors[c.layer].float() * (c.value * c.span * CONCEPT_FULL * float(con.gap[c.layer]))
                push[c.layer] = push.get(c.layer, 0) + v.to(eng.device)
                written.append(_label(c))
    cols = {k: v for k, v in cols.items() if v != [1.0, 0.0]}
    return {"slot": slot, "gain": gain, "cols": cols, "push": push, "written": written, "skipped": skipped}


def _names(eng) -> dict:
    """every part of the mdl by identity -> its name in the wt file"""
    return {id(m): n for n, m in eng.model.named_modules()}


def _bias_children(parent) -> list:
    return [m for m in parent.children() if hasattr(m, "in_features") and hasattr(m, "bias")]

def apply(eng, p: dict, before: dict):
    """Change the live model's wts as planned. 'before' is filled, as it goes, w/ what was
    there 1st, by weight-file name ({name: tensor}), so the change can be undone even if this
    stops half-way. A bias that didnt exist is noted as zeros."""
    names = _names(eng)
    slot = p["slot"]

    def keep(mod, what):
        key = f"{names[id(mod)]}.{what}"
        if key not in before:
            before[key] = getattr(mod, what).detach().clone().cpu()

    needs_push = bool(p["push"]) or any(v[1] for v in p["cols"].values())
    with torch.no_grad():
        # order matters here!! dont shuffle these steps
        # 1. a push needs biases: give the mdl its biases if its design has them switched off
        # (all zeros: no change yet). An edit w/ no push leaves the design alone
        if needs_push and slot["kind"] and slot["switch"]:
            p["added_biases"] = True
            setattr(eng.model.config, slot["switch"], True)
            for block in eng.layers:
                parent = _mlp(block) if slot["kind"] == "mlp" else _attn_out(block)[0]
                for lin in _bias_children(parent):
                    if lin.bias is None:
                        lin.bias = torch.nn.Parameter(torch.zeros(lin.out_features, dtype=lin.weight.dtype,
                                                                  device=lin.weight.device), requires_grad=False)
        layers = sorted(set(p["gain"]) | {k[0] for k in p["cols"]} | set(p["push"]))
        for li in layers:
            block = eng.layers[li]
            down = eng._mlp_out(block)
            _attn, o_proj = _attn_out(block)
            g = p["gain"].get(li, 1.0)
            add = torch.zeros(eng.d_model, dtype=torch.float32, device=eng.device)
            # 2. nrns: a muted one stops writing; a pushed one adds a constant amount of what it writes
            mine = {k[1]: v for k, v in p["cols"].items() if k[0] == li}
            if mine and down is not None:
                keep(down, "weight")
                for idx, (scale, extra) in mine.items():
                    if extra:
                        add += down.weight[:, idx].float() * extra
                    if scale != 1.0:
                        down.weight[:, idx] *= scale
            add *= g                                    # a lyr fdr turns the nrns push up or down w/ everything else
            # 3. the layer fdr: everything this lyr adds to the sig, scaled
            if g != 1.0:
                for lin in (down, o_proj):
                    if lin is None:
                        continue
                    keep(lin, "weight")
                    lin.weight *= g
                    if lin.bias is not None:
                        keep(lin, "bias")
                        lin.bias *= g
            # 4. cncpt pushes go in after the lyr fader, exactly as on the desk
            if li in p["push"]:
                add += p["push"][li].float()
            if bool(add.abs().sum() > 0):
                home = down if slot["kind"] == "mlp" else o_proj
                keep(home, "bias")
                home.bias += add.to(home.bias.dtype)


def restore(eng, before: dict):
    """put saved wts back into the live mdl, by wt-file name"""
    with torch.no_grad():
        for key, old in before.items():
            eng.model.get_parameter(key).copy_(old.to(eng.device))


def _strip_new_biases(eng, slot: dict):
    """undo step 1 of apply: take the added biases off again & turn the switch back off."""
    if not (slot["kind"] and slot["switch"]):
        return
    setattr(eng.model.config, slot["switch"], False)
    for block in eng.layers:
        parent = _mlp(block) if slot["kind"] == "mlp" else _attn_out(block)[0]
        for lin in _bias_children(parent):
            lin.bias = None

def _save(eng, folder: Path, record: dict, undo_from: Path | None, new_undo: tuple | None, drop_undo: str | None):
    """Write the live mdl as its now into 'folder', thru a temporary fldr thats swapped
    in at the end, so a failure half-way never leaves a broken mdl behind."""
    from safetensors.torch import save_file

    tmp = folder.with_name(folder.name + ".writing")
    old = folder.with_name(folder.name + ".old")
    for junk in (tmp, old):
        shutil.rmtree(junk, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        eng.model.save_pretrained(tmp, safe_serialization=True)
        eng.tok.save_pretrained(tmp)
        (tmp / UNDO_DIR).mkdir()
        if undo_from is not None and (undo_from / UNDO_DIR).is_dir():
            for f in (undo_from / UNDO_DIR).iterdir():
                if f.name != drop_undo:
                    shutil.copy2(f, tmp / UNDO_DIR / f.name)
        if new_undo is not None:
            save_file(new_undo[1], str(tmp / UNDO_DIR / new_undo[0]))
        (tmp / store.EDITS_FILE).write_text(json.dumps(record, indent=1), encoding="utf-8")
        if folder.exists():
            folder.rename(old)
        tmp.rename(folder)
        shutil.rmtree(old, ignore_errors=True)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        if old.exists() and not folder.exists():
            old.rename(folder)
        raise


def _room(eng, folder: Path):
    """bail early if the drive cant fit another copy of the mdl (these things are huge)"""
    need = sum(p.numel() * p.element_size() for p in eng.model.parameters())
    free = shutil.disk_usage(folder.parent).free
    if free < need * 1.1:
        raise RuntimeError(f"not enough disk space to write the model: it needs {need / 1e9:.1f} GB "
                           f"and {free / 1e9:.1f} GB is free on that drive")
    return need


def write(eng, model_id: str, chans: list, measure, name: str, note: str, work) -> dict:
    """The WRITE TO MODEL btn. Saves a mdl called written/<name> thats the loaded mdl
    w/ the desk worked in. If <name> is the loaded mdl itself, the edit is stacked on it.
    The live mdl is put back as it was afterwards; the win then loads the written one."""
    t0 = time.time()
    target = store.WRITTEN + name
    folder = store.written_path(target)
    source = store.written_path(model_id) if store.is_written(model_id) else None
    if folder.exists() and target != model_id:
        raise RuntimeError(f"there is already a written model called {name}. Pick another name, or remove it first.")
    work("WRITING", 0, 3, "working out the edit")
    p = plan(eng, chans, measure)
    if not p["written"]:
        why = ("nothing on the desk can be written into this model: " + "; ".join(p["skipped"])) if p["skipped"] \
            else "the desk is flat, so there is nothing to write. Move a fader first."
        raise RuntimeError(why)
    _room(eng, folder)
    past = store.read_edits(model_id) if source else {}
    record = {"format": 1, "base": past.get("base", model_id), "edits": list(past.get("edits", []))}
    number = (max((e.get("number", 0) for e in record["edits"]), default=0)) + 1
    undo_name = f"{number:04d}.safetensors"
    pushes = bool(p["push"]) or any(v[1] for v in p["cols"].values())
    before: dict = {}
    try:
        apply(eng, p, before)
        record["edits"].append({
            "number": number, "when": time.strftime("%Y-%m-%d %H:%M"), "note": note,
            "written": p["written"], "skipped": p["skipped"], "undo": undo_name, "push": pushes,
            "place": {"mlp": "MLP output (exact)", "attn": "attention output (half a layer early)"}[p["slot"]["kind"]]
            if pushes else "no pushes",
        })
        work("WRITING", 1, 3, "saving the weights")
        _save(eng, folder, record, source, (undo_name, before), None)
    finally:
        work("WRITING", 2, 3, "putting the loaded model back")
        restore(eng, before)
        if p.get("added_biases"):
            _strip_new_biases(eng, p["slot"])
    store.forget_measurements(target)
    return {"model_id": target, "edits": len(record["edits"]), "written": p["written"], "skipped": p["skipped"],
            "place": record["edits"][-1]["place"], "seconds": round(time.time() - t0, 1),
            "gb": round(sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) / 1e9, 2)}


def undo(eng, model_id: str, work) -> dict:
    """UNDO: put back the wts the last write replaced & drop it from the hist. ctrl-z for brains"""
    t0 = time.time()
    if not store.is_written(model_id):
        raise RuntimeError("only a written model has edits to undo. The loaded model is an original.")
    folder = store.written_path(model_id)
    record = store.read_edits(model_id)
    if not record.get("edits"):
        raise RuntimeError("this model has no edits left to undo: it is back to what it was made from.")
    from safetensors.torch import load_file

    last = record["edits"][-1]
    work("UNDOING", 0, 2, "reading the old weights")
    before = load_file(str(folder / UNDO_DIR / last["undo"]))
    _room(eng, folder)
    restore(eng, before)
    record["edits"] = record["edits"][:-1]
    work("UNDOING", 1, 2, "saving the weights")
    _save(eng, folder, record, folder, None, last["undo"])
    store.forget_measurements(model_id)
    return {"model_id": model_id, "edits": len(record["edits"]), "undone": last, "seconds": round(time.time() - t0, 1)}

def check_loaded(eng, model_id: str) -> str:
    """Called after a written model loads: did the pushes in its hist really arrive in the
    wts? Returns a line for the terminal. ('' for a mdl that isnt a written one.)"""
    record = store.read_edits(model_id)
    if not record:
        return ""
    n = len(record["edits"])
    line = f"written model: made from {record.get('base')}, {n} edit{'s' if n != 1 else ''} in its history."
    if any(e.get("push") for e in record["edits"]):
        slot = find_slot(eng)
        size = 0.0
        if slot["kind"]:
            for block in eng.layers:
                home = eng._mlp_out(block) if slot["kind"] == "mlp" else _attn_out(block)[1]
                if home is not None and home.bias is not None:
                    size += float(home.bias.float().abs().sum())
        if size == 0.0:
            line += " WARNING: its pushes did not load. The weights hold no bias, so it will behave like the original."
        else:
            line += " Its pushes are in the weights."
    return line
