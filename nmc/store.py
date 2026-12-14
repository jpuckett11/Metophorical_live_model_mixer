# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""What the console remembers btwn runs: the desk as you left it, & the
cncpts you made. Plain JSON text files in a fldr called .nmc in your home
directory (C:\\Users\\<you>\\.nmc on Windows, ~/.nmc on Linux). Delete that
fldr to start over from scratch."""
from __future__ import annotations

import json
from pathlib import Path


def user_dir() -> Path:
    """The .nmc fldr, made on 1st use. Set NMC_HOME to keep it somewhere else (another drive,
    say: written mdls are several GB each). Both processes read the same setting."""
    import os
    d = Path(os.environ["NMC_HOME"]) if os.environ.get("NMC_HOME") else Path.home() / ".nmc"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read(name: str, default):
    """load 1 file from the fldr. missing or busted file just gives the dflt"""
    try:
        return json.loads((user_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default

def _write(name: str, data):
    """Save one file. its written under a temporary name 1st & then swapped in,
    so a crash half-way thru never leaves a broken file."""
    try:
        tmp = user_dir() / (name + ".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(user_dir() / name)
    except OSError:
        pass


def load_desk() -> dict:
    """the desk as it was last saved: strips, knobs, win layout. Empty the 1st time"""
    d = _read("desk.json", {})
    return d if isinstance(d, dict) else {}


def save_desk(data: dict):
    """remember the desk"""
    _write("desk.json", data)


def load_custom_concepts() -> list:
    """the cncpts made w/ NEW CONCEPT, each as (name, fader-up instruction, fader-down instruction)"""
    rows = _read("concepts.json", [])
    return [tuple(r) for r in rows if isinstance(r, list) and len(r) == 3]


def save_custom_concepts(rows: list):
    """remember the cncpts made with NEW CONCEPT"""
    _write("concepts.json", [list(r) for r in rows])


def load_scenes() -> dict:
    """saved scenes: name -> {"model_id": ..., "strips": [...]}. A scene is a whole desk set-up you can call back"""
    d = _read("scenes.json", {})
    return {k: v for k, v in d.items() if isinstance(v, dict) and isinstance(v.get("strips"), list)} \
        if isinstance(d, dict) else {}


def save_scenes(scenes: dict):
    """remember the scenes"""
    _write("scenes.json", scenes)


# ------------------ mdl maps
# A map is one small JSON file per mdl (see mapper.py). Maps that come w/ the console sit in the 
# "maps" fldr next to this file; the ones made on this PC go in .nmc/maps & win if both exist.
# to share a map, send someone the file: dropped into their .nmc/maps fldr its picked up as is
SHIPPED_MAPS = Path(__file__).parent / "maps"


def maps_dir() -> Path:
    """the fldr for maps made on this PC"""
    d = user_dir() / "maps"
    d.mkdir(parents=True, exist_ok=True)
    return d



def map_name(model_id: str) -> str:
    """the file name a model's map is kept under."""
    return model_id.replace("/", "--") + ".json"

def load_map(model_id: str) -> dict | None:
    """a mdls map, or None if it hasnt been mapped. busted or mismatched file = none"""
    for folder in (maps_dir(), SHIPPED_MAPS):
        try:
            d = json.loads((folder / map_name(model_id)).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (isinstance(d, dict) and d.get("model_id") == model_id and isinstance(d.get("concepts"), dict)
                and all(isinstance(c, dict) and isinstance(c.get("sep"), list) and isinstance(c.get("reads"), int)
                        and isinstance(c.get("neurons"), list)
                        for c in d["concepts"].values())):
            return d
    return None


def save_map(map_: dict) -> Path:
    """keep a model's map. Returns where it was written."""
    path = maps_dir() / map_name(map_["model_id"])
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(map_), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass
    return path


def scans_dir() -> Path:
    """the fldr scan results are written to"""
    d = user_dir() / "scans"
    d.mkdir(parents=True, exist_ok=True)
    return d


#### written mdls
# WRITE TO MODEL (see bake.py) saves a whole new copy of a mdl w/ the desk's settings worked
# into its wts. Those copies live in .nmc/models, one fldr each, & are named
# "written/<name>" everywhere a mdl name is used, so they can never be mistaken for a
# Hugging Face mdl (which reads "maker/model")
WRITTEN = "written/"
EDITS_FILE = "nmc_edits.json"       # inside each written mdl: what it was made from + its edit hist

def written_dir() -> Path:
    """the fldr written mdls are kept in"""
    d = user_dir() / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d

def is_written(model_id: str) -> bool:
    """True for a mdl made by WRITE TO MODEL"""
    return model_id.startswith(WRITTEN) and "/" not in model_id[len(WRITTEN):] and len(model_id) > len(WRITTEN)


def written_path(model_id: str) -> Path:
    """the fldr a written mdl lives in"""
    return written_dir() / model_id[len(WRITTEN):]


def model_source(model_id: str) -> str:
    """what to hand the loader: the fldr for a written mdl, the name itself for any other"""
    return str(written_path(model_id)) if is_written(model_id) else model_id


def read_edits(model_id: str) -> dict:
    """A written model's record: {"base": ..., "edits": [...]}. Empty if it has none"""
    if not is_written(model_id):
        return {}
    try:
        d = json.loads((written_path(model_id) / EDITS_FILE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and isinstance(d.get("edits"), list) else {}
    except (OSError, ValueError):
        return {}



def written_models() -> list:
    """every written mdl on this PC: [(model_id, record), ...], by name"""
    out = []
    try:
        folders = sorted(p for p in written_dir().iterdir() if p.is_dir() and (p / EDITS_FILE).exists())
    except OSError:
        return out
    for p in folders:
        rec = read_edits(WRITTEN + p.name)
        if rec and (p / "config.json").exists():
            out.append((WRITTEN + p.name, rec))
    return out


def forget_measurements(model_id: str):
    """Throw away what was measd on a mdl (its concept dirs & its map). Needed after
    its wts change: the old meas describe a mdl that no longer exists."""
    import shutil
    shutil.rmtree(user_dir() / "cache" / model_id.replace("/", "--"), ignore_errors=True)
    try:
        (maps_dir() / map_name(model_id)).unlink()
    except OSError:
        pass
