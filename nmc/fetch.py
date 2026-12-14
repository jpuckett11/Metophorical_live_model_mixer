# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""Getting mdls from Hugging Face onto this PC, w/ progress. No heavy imports.

Only the files the console needs are DLed: the config, the tokenizer &
the weights in safetensors format. Safetensors files are plain nums &
cant run code when loaded. The older pickle formats (.bin, .pt) can, & so
can the Python files some model repos carry, so neither is ever DLed.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
from pathlib import Path

WANTED = ["*.json", "*.safetensors", "*.txt", "*.model", "*.jinja"]
# a few repos (looking at you, mistral) hold the same wts twice: split in parts, then again as 1 giant
# "consolidated" file for other software. skip the 2nd copy = half the DL
UNWANTED = ["consolidated*.safetensors"]


def _written(model_id: str) -> Path | None:
    """The fldr of a model made by WRITE TO MODEL. None for any other mdl.
    Engine.load hands over the folder itself, the win hands over the "written/<name>" name."""
    from . import store
    if store.is_written(model_id):
        return store.written_path(model_id)
    try:
        p = Path(model_id)
        return p if p.is_absolute() and p.is_dir() else None
    except (OSError, ValueError):
        return None



def cache_folder(model_id: str) -> Path:
    """where this mdl is kept on disk: Hugging Face's cache, or the written model's own fldr."""
    local = _written(model_id)
    if local is not None:
        return local
    from huggingface_hub.constants import HF_HUB_CACHE
    return Path(HF_HUB_CACHE) / ("models--" + model_id.replace("/", "--"))


def _complete(snap: Path) -> bool:
    """True if this copy of a mdl has everything needed to load it: config, tokenizer and all the wts."""
    if not (snap / "config.json").exists() or not (snap / "tokenizer_config.json").exists():
        return False
    index = snap / "model.safetensors.index.json"
    if index.exists():
        #big mdls are split over several files; the index lists them, & a stopped DL leaves some out
        try:
            parts = set(json.loads(index.read_text(encoding="utf-8"))["weight_map"].values())
        except (OSError, ValueError, KeyError, AttributeError):
            return False
        return bool(parts) and all((snap / p).exists() for p in parts)
    return (snap / "model.safetensors").exists()


def on_disk(model_id: str) -> bool:
    """True if the mdl is fully DLed & ready to load without the net"""
    local = _written(model_id)
    if local is not None:
        return _complete(local)
    try:
        return any(_complete(snap) for snap in (cache_folder(model_id) / "snapshots").iterdir())
    except OSError:
        return False



def free_space() -> int:
    """bytes free on the drive mdls get DLed to"""
    from huggingface_hub.constants import HF_HUB_CACHE
    p = Path(HF_HUB_CACHE)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return 0


def disk_size(model_id: str) -> int:
    """bytes this mdl takes up on disk"""
    local = _written(model_id)
    if local is not None:
        return _bytes_in(local, ".")            # whole fldr, undo files too
    return _bytes_in(cache_folder(model_id))


def remove(model_id: str):
    """delete a mdl from this PC. A downloaded one can always be downloaded again; a written one is gone"""
    from . import store
    if store.is_written(model_id):
        folder = store.written_path(model_id)
        # ONLY ever a written mdls own fldr, inside the written mdls fldr. no rm -rf surprises
        if folder.parent == store.written_dir() and (folder / store.EDITS_FILE).exists():
            shutil.rmtree(folder, ignore_errors=True)
        return
    folder = cache_folder(model_id)
    if folder.name.startswith("models--") and folder.is_dir():  # only ever a mdls own fldr
        shutil.rmtree(folder, ignore_errors=True)


def _bytes_in(folder: Path, *subfolders: str) -> int:
    """Bytes of this mdl on disk so far, part-finished files included.
    'subfolders' names the fldrs to add up (a written mdl keeps its files at the top).

    Hugging Face keeps the real files in 'blobs' & puts links to them in 'snapshots'. Where
    links are not allowed (Windows w/o developer mode) the finished files sit in 'snapshots'
    themselves. Links are counted as links, not as what they point to, so both cases add up right.

    Each file is asked for its own size (os.stat) instead of taking the size from the fldr
    listing. On Windows the listing says 0 for a file thats still being written, which made
    the DL bar sit still for the whole DL & then jump to the end.
    """
    total = 0
    stack = [folder / s for s in (subfolders or ("blobs", "snapshots"))]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        else:
                            total += os.stat(entry.path, follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


def ensure_model(model_id: str, on_progress=lambda done, total: None, log=print):
    """Download whatever part of the mdl isnt on this PC yet. Does nothing if its all here.

    'on_progress(done_bytes, total_bytes)' is called abt twice a second while DLing.
    """
    if on_disk(model_id):
        return                      #all here already: dont even touch the net
    if _written(model_id) is not None:
        raise RuntimeError("this written model's folder is missing files, so it cannot be loaded. "
                           "Remove it from the model menu and write it again.")
    from huggingface_hub import snapshot_download

    try:
        plan = snapshot_download(model_id, allow_patterns=WANTED, ignore_patterns=UNWANTED, dry_run=True)
        need = sum((f.file_size or 0) for f in plan if f.will_download)
    except TypeError:
        need = None   # older huggingface_hub w/ no dry run: size unknown, shrug
    except Exception as e:
        if "gated" in type(e).__name__.lower() or "gated" in str(e).lower() or "401" in str(e) or "403" in str(e):
            raise RuntimeError(
                f"{model_id} is behind a sign-in. Its maker asks you to accept their terms first: open the "
                "model's page on huggingface.co while signed in and accept them, then run  hf auth login  "
                "once in a terminal on this PC. After that, pick the model again. "
                "(The console never sees or keeps that login.)") from e
        raise RuntimeError(f"could not reach Hugging Face to download {model_id} ({type(e).__name__}: {e})") from e
    if need == 0:
        return

    folder = cache_folder(model_id)
    if need:
        folder.parent.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(folder.parent).free
        if free < need * 1.05:
            raise RuntimeError(f"not enough disk space for {model_id}: it needs {need / 1e9:.1f} GB "
                               f"and {free / 1e9:.1f} GB is free on that drive")
        log(f"downloading {model_id} from Hugging Face: {need / 1e9:.1f} GB to get ...")
    else:
        log(f"downloading {model_id} from Hugging Face ...")

    start = _bytes_in(folder)
    done = threading.Event()

    def watch():
        while not done.wait(0.5):
            got = max(0, _bytes_in(folder) - start)
            on_progress(min(got, need) if need else got, need or 0)

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        snapshot_download(model_id, allow_patterns=WANTED, ignore_patterns=UNWANTED)
    finally:
        done.set()
        watcher.join()
    if need:
        on_progress(need, need)
    log("download finished.")
