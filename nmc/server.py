# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""The mdl proc: the half of the program that owns the mdl.

Why two processes: Python only lets one thing run at a time inside a single
proc (the GIL). w/ the mdl & the win sharing one, drawing the desk
cut the mdl from 18 toks a second to under 5. Each in its own proc, the
window's drawing never slows the model & a busy mdl never makes the fdrs
stutter. The two talk over a pipe, passing small tuples:

  win -> mdl:  ("library", [(name, towards, away), ...])   every cncpt the desk knows abt
                    ("channels", [wire, ...])  ("settings", temp, top_p, tokens_per_second)
                    ("run", prompt, max_tokens, seed)  ("stop",)  ("quit",)
                    ("netlock", on)  ("nettest",)
                    ("map",)  ("scan", qs, options)      see mapper.py
                    ("write", name, note)  ("undo",)            see bake.py
  mdl -> window:  ("log", text)  ("failed", text)  ("loaded", info)  ("conceptReady", name, top_neurons)
                    ("progress", bytes_done, bytes_total)     while a model DLs
                    ("net", time, what, target, blocked, token_number)    a net attempt was seen
                    ("nethot", token_number, [(lyr, nrn, times_normal), ...])   what fired hardest then
                    ("token", piece, grid, spine, meters, prob, time)  ("finished", toks, seconds, stopped)
                    ("work", label, done, total, what)    progress of a map or a scan
                    ("scanRow", row)                      one scan answer, as soon as its written
                    ("jobEnd", "map" or "scan", result)   the finished map or scan (None = stopped or failed)
                    ("jobEnd", "write" or "undo", result) the written mdl, or {"error": why}

Concepts are measd one at a time whenever the mdl is idle, the ones a strip
is using 1st. Each result is saved to disk (the .nmc fldr in your home
directory), so after the 1st time they load in a second or two.
"""
from __future__ import annotations

import collections
import hashlib
import os
import queue
import sys
import threading
import time
import traceback

CACHE_VERSION = "1"  # bump this to toss every saved cncpt meas & redo them all


def serve(conn, model_id: str):
    """runs for the whole life of the model proc. 'conn' is this end of the pipe to the win"""
    #started by run.bat (pythonw, no console win) theres nowhere to print to, & libs
    # that try to print would crash. give them a dummy to yell into
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

    send_lock = threading.Lock()

    def send(*msg):
        """send 1 msg to the win. if the win is gone, quit"""
        with send_lock:
            try:
                conn.send(msg)
            except (BrokenPipeError, OSError):
                os._exit(0) # win closed: nothing left to do, go home

    # watch the net from the very start. While the model's files are being fetched the guard only
    # stands by (a DL needs the net). The moment they are all on this PC, b4 the mdl is
    # even opened, it starts reporting everything &, if locked, refusing it
    from .netwatch import NetGuard
    # tok = which tok of the current run is being worked out right now (0 = idle);
    # seen = a network attempt was seen since the last token went out
    counter = {"tok": 0, "seen": False}

    def saw(what, target, blocked):
        counter["seen"] = True
        send("net", time.time(), what, target, blocked, counter["tok"])

    guard = NetGuard(saw)
    can_poll = guard.install()

    def net_test():
        """The 'test the net watch' menu item: try to reach an address thats reserved for
        examples and leads nowhere (192.0.2.1), so the watch has smth to catch."""
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.5)
        try:
            s.connect(("192.0.2.1", 9))
            send("log", "network test: the connection went through.")
        except PermissionError:
            send("log", "network test: refused by NET LOCK, as it should be.")
        except OSError:
            send("log", "network test: NET LOCK is off, so the attempt was let out (nothing answers at that address).")
        finally:
            s.close()

    try:
        import torch

        from .channel import Channel
        from .engine import CALIBRATION_PROMPTS, Concept, Engine
        from .store import model_source, user_dir
    except Exception as e:
        send("failed", f"{type(e).__name__}: {e}")
        return

    # a written mdl (see bake.py) is loaded from its own fldr; any other by its Hugging Face name
    eng = Engine(model_source(model_id), log=lambda s: send("log", s))
    eng.on_progress = lambda done, total: send("progress", done, total)

    def fetched():
        """the model's files are all here. Tell the libraries to stay offline, and close the lock"""
        os.environ["HF_HUB_OFFLINE"] = "1"
        try:
            import huggingface_hub.constants
            huggingface_hub.constants.HF_HUB_OFFLINE = True
        except Exception:
            pass
        guard.arm()

    eng.on_fetched = fetched
    # chans = the strips as the mdl sees them; shape = what each is wired to (to spot rewiring);
    # pending = strips the win sent b4 the mdl had finished loading 
    state = {"chans": [], "shape": None, "pending": None}
    library: dict[str, tuple] = {}  #every concept the desk knows: name -> (towards, away)
    want: collections.deque = collections.deque()  # concepts still to measure, most urgent 1st
    # two threads run in here: the reader (takes msgs from the win the moment they arrive, so a
    # fdr move lands mid-token) & the main one (runs the mdl). The lock keeps them from rewiring
    # the strips at the same instant.
    lock = threading.Lock()
    ready = threading.Event()
    stop = threading.Event()
    jobs: queue.Queue = queue.Queue()
    cache_dir = user_dir() / "cache" / model_id.replace("/", "--")

    def top(con):
        """A concept's suggested nrns as plain nums, ready to send over the pipe"""
        return [(int(l), int(i), float(s)) for l, i, s in con.top_neurons]

    ## cncpts ##
    def cache_file(name):
        """Where this concept's meas is saved. The file name is a fingerprint of the model, the two
        instr & the test qs, so changing any of them means a fresh meas."""
        towards, away = library[name]
        key = "|".join([CACHE_VERSION, model_id, towards, away] + CALIBRATION_PROMPTS)
        return cache_dir / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".pt")

    def measure(name):
        """make one cncpt ready to use: load it from disk if it was measd b4, else meas it now"""
        if name in eng.concepts or name not in library:
            return
        towards, away = library[name]
        path = cache_file(name)
        try:
            d = torch.load(path, map_location="cpu", weights_only=True)    #plain nums only, never code
            eng.concepts[name] = Concept(name, towards, away, vectors=d["vectors"].float(), gap=d["gap"].float(),
                                         mu_neg=d["mu_neg"].float(), mu_pos=d["mu_pos"].float(),
                                         top_neurons=d["top_neurons"])
            eng._vec_cache = {k: v for k, v in eng._vec_cache.items() if k[0] != name}
        except Exception:
            con = eng.add_concept(name, towards, away)
            try:
                cache_dir.mkdir(parents=True, exist_ok=True)
                torch.save({"vectors": con.vectors.half(), "gap": con.gap, "mu_neg": con.mu_neg,
                            "mu_pos": con.mu_pos, "top_neurons": top(con)}, path)
            except OSError:
                pass
        send("conceptReady", name, top(eng.concepts[name]))

    def in_use():
        """names of the cncpts that strips on the desk are using rn"""
        return [c.concept for c in state["chans"] if c.kind == "CONCEPT" and c.concept]

    def measure_in_use():
        """make sure every cncpt a strip is using has been measd"""
        for name in in_use():
            if name not in eng.concepts:
                measure(name)

    def measure_next():
        """meas one cncpt from the waiting list (called whenever the model is idle)"""
        if state.get("sealed"):
            return                  # this mdls wts just got rewritten on disk: the win is abt to reload it
        while want:
            name = want.popleft()
            if name not in eng.concepts and name in library:
                measure(name)
                return

    # TODO tidy this up someday (lol)
    # ------------------ msgs
    def apply_channels(wires):
        """The win sent the strips' settings. If only vals changed (fdrs, mutes), update them in
        place; if a strip was added, removed or rewired, rebuild the list and tell the engine."""
        with lock:
            shape = [(w[0], w[2], w[3], w[4]) for w in wires]
            if shape == state["shape"]:
                for c, w in zip(state["chans"], wires):
                    c.name, c.value, c.span, c.mute, c.solo = w[1], w[5], w[6], w[7], w[8]
            else:
                state["chans"] = [Channel(w[0], w[1], w[2], w[3], w[4], w[5], w[6], w[7], w[8]) for w in wires]
                state["shape"] = shape
                eng.set_channels(state["chans"])
                for name in in_use():
                    if name not in eng.concepts:
                        want.appendleft(name)
            eng.refresh_solo()

    def apply_library(rows):
        """the win sent its list of cncpts. Queue up any that are new or were redefined"""
        for name, towards, away in rows:
            if library.get(name) != (towards, away):
                library[name] = (towards, away)
                eng.concepts.pop(name, None) #same name, new instr: meas again
                eng._vec_cache = {k: v for k, v in eng._vec_cache.items() if k[0] != name}
            if name not in eng.concepts and name not in want:
                want.append(name)

    def reader():
        """The reader thread: take each message from the win as it arrives. Quick ones (fdr moves,
        knobs, STOP) are handled right here; slow ones (RUN) are queued for the main thread."""
        while True:
            try:
                msg = conn.recv()
            except (EOFError, OSError):
                os._exit(0)
            kind = msg[0]
            try:
                if kind == "channels":
                    if ready.is_set():
                        apply_channels(msg[1])
                    else:
                        state["pending"] = msg[1]
                elif kind == "library":
                    apply_library(msg[1])
                elif kind == "settings":
                    eng.temperature, eng.top_p, eng.tokens_per_second = msg[1], msg[2], msg[3]
                elif kind == "netlock":
                    guard.locked = bool(msg[1])
                elif kind == "nettest":
                    threading.Thread(target=net_test, daemon=True).start()
                elif kind == "stop":
                    stop.set()
                elif kind == "quit":
                    os._exit(0)
                else:
                    jobs.put(msg)
            except Exception as e:
                traceback.print_exc()
                send("failed", f"{type(e).__name__}: {e}")

    threading.Thread(target=reader, daemon=True).start()

    try:
        eng.load()
        eng.viz_on = True
        eng.model_id = model_id # from here on it goes by its name, not its fldr
        if model_source(model_id) != model_id:
            from . import bake
            send("log", bake.check_loaded(eng, model_id))
    except Exception as e:
        traceback.print_exc()
        send("failed", f"{type(e).__name__}: {e}")
        return
    ready.set()
    if state["pending"] is not None:
        apply_channels(state["pending"])
    send("loaded", {"model_id": model_id, "device": eng.device, "n_layers": eng.n_layers,
                    "d_mlp": eng.d_mlp, "concept_layer": eng.default_concept_layer(),
                    "net_poll": can_poll})

    #main loop: do the next job if theres one, else use the idle time to meas a cncpt
    while True:
        try:
            msg = jobs.get(timeout=0.05 if want else 0.5)
        except queue.Empty:
            try:
                measure_next()
            except Exception as e:
                traceback.print_exc()
                send("failed", f"{type(e).__name__}: {e}")
            continue
        try:
            if msg[0] == "run":
                _, prompt, max_tokens, seed = msg
                stop.clear()
                measure_in_use()
                count = 0
                counter["tok"], counter["seen"] = 1, False
                t0 = time.perf_counter()


                def on_token(piece):
                    """called by the engine after every token: send the text, the 3D pic & the meter levels to the win."""
                    nonlocal count
                    count += 1
                    grid, spine = eng.viz_snapshot()
                    send("token", piece, grid, spine, [c.meter for c in state["chans"]], eng.last_prob, time.time())
                    if counter["seen"]:
                        # a net attempt landed on this tok: report which neurons were firing hardest
                        counter["seen"] = False
                        send("nethot", count, eng.hot_neurons(5))
                    counter["tok"] = count + 1      # next tok is being worked out from here on
                    measure_in_use()        #in case a strip was just switched to a cncpt not measured yet

                eng.generate([{"role": "user", "content": prompt}], max_new_tokens=max_tokens,
                             seed=seed, on_token=on_token, should_stop=stop.is_set)
                if counter["seen"]:                 # an attempt on the very last tok, which never got written out 
                    send("nethot", count + 1, eng.hot_neurons(5))
                counter["tok"], counter["seen"] = 0, False
                send("finished", count, time.perf_counter() - t0, stop.is_set())
            elif msg[0] == "map":
                from . import amapper3 as mapper
                stop.clear()
                rows = [(name, towards, away) for name, (towards, away) in list(library.items())]
                # a map gives way to anything else the desk asks for: a queued RUN abandons it,
                # & the win asks for the map again later
                result = mapper.map_model(eng, rows, measure, lambda *a: send("work", *a),
                                          lambda: stop.is_set() or not jobs.empty())
                send("jobEnd", "map", result)
            elif msg[0] == "scan":
                from . import amapper3 as mapper
                stop.clear()
                result = mapper.scan(eng, msg[1], msg[2], measure, lambda row: send("scanRow", row),
                                     lambda *a: send("work", *a), stop.is_set)
                send("jobEnd", "scan", result)
            elif msg[0] in ("write", "undo"):
                from . import bake
                work = lambda *a: send("work", *a)      # noqa: E731
                try:
                    with lock:                          # no fdr may land while the wts are being changed. hands off
                        if msg[0] == "write":
                            result = bake.write(eng, model_id, state["chans"], measure, msg[1], msg[2], work)
                        else:
                            result = bake.undo(eng, model_id, work)
                    if result["model_id"] == model_id:
                        state["sealed"] = True # whats in mem no longer matches the names files
                except RuntimeError as e:
                    result = {"error": str(e)}
                send("jobEnd", msg[0], result)
        except Exception as e:
            traceback.print_exc()
            if isinstance(e, torch.cuda.OutOfMemoryError):
                torch.cuda.empty_cache()
                send("failed", "the graphics card ran out of memory during that run. Try a shorter LENGTH, "
                               "close other programs using the card, or pick a smaller model.")
            else:
                send("failed", f"{type(e).__name__}: {e}")
            if msg[0] == "run":
                counter["tok"] = 0
                send("finished", 0, 0.0, True)
            elif msg[0] in ("map", "scan"):
                send("jobEnd", msg[0], None)
            elif msg[0] in ("write", "undo"):
                send("jobEnd", msg[0], {"error": f"{type(e).__name__}: {e}"})
