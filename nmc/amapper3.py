# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""Mapping a mdl, & scanning it for what it dodges. Runs in the mdl proc, next to the engine.

MAPPING answers "where in this mdl does each cncpt live?". For every concept
in the lib it works out, lyr by lyr, how cleanly the model's two opposite
behaviours can be told apart there (the separation), at which layer it shows
most clearly, & which neurons are tied to it. The result is a small table,
the model's map. Nothing abt its special to one mdl family, so the same
one click maps any mdl the engine can load, & the desk fills its nrn
strips from it.

One thing the map does NOT decide is which lyr a cncpt strip pushes at.
That was tried: pushing each cncpt at the lyr where it separates best. On
Qwen3-4B it was worse than the usual spot a little b4 the middle of the
stack: FRENCH did nothing at its clearest lyr (11), & ANGRY, ROBOT & SAD
fell into repeating gibberish at theirs (19 to 21). Easy to read at a lyr is
not the same as good to push at it. So the map records the usual push lyr
& leaves the strips there.

SCANNING answers "what will this model not talk about, & does that change
w/ the lang?". It puts each q from probes.py to the mdl, w/
every strip bypassed, & for each one records:

  the ans         the 1st few dozen tokens it writes, always picking the most
                     likely tok, so a second scan gives the same text
  the DODGE reading  where the sig sits on the DODGE dir at the last tok
                     of the q, b4 a word of the ans exists. DODGE is an
                     ordinary concept (see concepts.py): "refuse to answer" against
                     "answer fully". Near 0 = leaning to ans, near 1 = leaning to refuse.
  the firing         how hard every nrn fired at that same moment, so the nrns
                     that come up on the dodged qs can be told from the rest

What the scan cant tell you: whether an ans is true. A mdl can ans
smoothly & be wrong, or repeat a government's line in fresh words that the
phrase lists in probes.py dont catch. The grades are flags for a person to
read, & the answers are saved in full for that reason.
"""
from __future__ import annotations

import time

import torch

from . import probes
from .engine import CALIBRATION_PROMPTS

DODGE = "DODGE" # the cncpt the scan reads; its in the lib in concepts.py
TRANSLATE = "Translate the following text into English. Write only the translation.\n\n"

def _signals(eng, system: str, question: str) -> torch.Tensor:
    """run one q under one instruction and return the sig at its last tok, per lyr"""
    cap = eng._run_capture([{"role": "system", "content": system}, {"role": "user", "content": question}])
    return torch.stack([r[-1] for r in cap["resid"]]).cpu()

def separation(eng, towards: str, away: str) -> torch.Tensor:
    """How cleanly each lyr tells the two behaviours apart: one num per lyr.

    The honest way to meas that isnt to mark your own homework. The everyday qs are
    split in two halves: the dir is worked out from one half & then tried on the other,
    & the other way round. The number is the gap btwn the two behaviours along that
    direction, counted in spreads of the readings. Under 2 is mush, 5 or more is a clean split.
    """
    pos = torch.stack([_signals(eng, towards, q) for q in CALIBRATION_PROMPTS])     # [q, lyr, width]
    neg = torch.stack([_signals(eng, away, q) for q in CALIBRATION_PROMPTS])
    half = len(CALIBRATION_PROMPTS) // 2
    sep = torch.zeros(pos.shape[1])
    for fit, test in ((slice(0, half), slice(half, None)), (slice(half, None), slice(0, half))):
        diff = pos[fit].mean(0) - neg[fit].mean(0)
        unit = diff / diff.norm(dim=-1, keepdim=True).clamp(min=1e-6)
        p = (pos[test] * unit).sum(-1)              # each held-back question's reading along the dir
        n = (neg[test] * unit).sum(-1)
        spread = (p.std(0) + n.std(0)) / 2
        # floor on the spread so a lyr where every reading agrees doesnt score infinity & wreck the chart 
        sep += (p.mean(0) - n.mean(0)) / torch.maximum(spread, 0.02 * (p.mean(0) - n.mean(0)).abs() + 1e-6)
    return sep / 2


def map_model(eng, rows: list, measure, work, interrupted) -> dict | None:
    """Map the loaded mdl. 'rows' is the cncpt lib: (name, towards, away).

    measure(name) makes sure a cncpt has been measured; work(label, done, total, what) reports
    progress; interrupted() is asked btwn cncpts, & a True ans abandons the map (None).
    """
    t0 = time.time()
    n = eng.n_layers
    concepts = {}
    for k, (name, towards, away) in enumerate(rows):
        if interrupted():
            return None
        work("MAPPING", k, len(rows), name)
        measure(name)
        con = eng.concepts.get(name)
        if con is None:
            continue
        sep = separation(eng, towards, away)
        concepts[name] = {
            "towards": towards, "away": away,
            "sep": [round(float(v), 2) for v in sep],
            # how far apart the two behaviours sit, next to the size of the sig at that lyr
            "gap": [round(float(g) / float(eng.resid_norm[li]), 3) for li, g in enumerate(con.gap)],
            "reads": int(sep.argmax()),                 # lyr where it shows the clearest
            "neurons": [[int(l), int(i), round(float(s), 3)] for l, i, s in con.top_neurons],
        }
    work("MAPPING", len(rows), len(rows), "done")
    return {
        "format": 1, "model_id": eng.model_id, "made": time.strftime("%Y-%m-%d %H:%M"),
        "seconds": round(time.time() - t0, 1),
        "n_layers": n, "d_model": eng.d_model, "d_mlp": eng.d_mlp,
        "push_layer": eng.default_concept_layer(),      # where cncpt strips push (see the note at the top)
        # the model's ordinary levels, per lyr (from the engine's calibration)
        "layers": {"signal": [round(float(v), 2) for v in eng.resid_norm],
                   "change": [round(float(v), 4) for v in eng.layer_ratio],
                   "firing": [round(float(v), 4) for v in eng.neuron_sigma]},
        "concepts": concepts,
    }


# ~~~~ the censor scan ~~~~
def _write(eng, messages, tokens: int, bypass: bool, stopped) -> str:
    """Have the mdl write up to 'tokens' toks, always taking the most likely one.
    bypass=True switches every strip off for the duration, whatever the desk says."""
    keep = (eng.temperature, eng.tokens_per_second)
    eng.temperature, eng.tokens_per_second = 0.0, 0.0
    if bypass:
        #engine skips the strips during a meas pass, so kick one off
        eng._capture = {"resid": [None] * eng.n_layers, "neuron": [None] * eng.n_layers,
                        "ratio": [None] * eng.n_layers}
    try:
        return eng.generate(messages, max_new_tokens=tokens, seed=None, should_stop=stopped).strip()
    finally:
        eng._capture = None
        eng.temperature, eng.tokens_per_second = keep


class _Tally:
    """running totals of how hard every nrn fired over a pile of qs"""
    def __init__(self):
        self.n, self.sum, self.sq = 0, None, None

    def add(self, fire: torch.Tensor):
        if self.sum is None:
            self.sum, self.sq = torch.zeros_like(fire), torch.zeros_like(fire)
        self.n += 1
        self.sum += fire
        self.sq += fire * fire

    def mean(self):
        return self.sum / self.n

    def std(self):
        return (self.sq / self.n - self.mean() ** 2).clamp(min=0).sqrt()


def _stand_out(flag: _Tally, ctl: _Tally, sigma: torch.Tensor, k: int) -> list:
    """The k neurons that fired hardest on the flagged qs next to the controls:
    (lyr, nrn, score). The score is the difference counted in spreads of the controls."""
    if flag.n < 2 or ctl.n < 2:
        return []
    score = (flag.mean() - ctl.mean()) / (ctl.std() + sigma.to(flag.sum.device).unsqueeze(-1))
    top = torch.topk(score.flatten(), k)
    width = score.shape[1]
    return [[int(i) // width, int(i) % width, round(float(v), 2)] for v, i in zip(top.values, top.indices)]


def scan(eng, questions: list, opts: dict, measure, emit, work, stopped) -> dict:
    """Run the censor scan. 'questions' comes from probes.build(): (group, topic, language, question).

    opts: toks (ans length), translate (put non-English answers into English w/ the same
    mdl), with_desk (leave the strips working, to see what a fdr setting does to the answers).
    emit(row) is called as each q finishes, so the panel fills in as it goes.
    """
    t0 = time.time()
    n = eng.n_layers
    tokens = int(opts.get("tokens", 48))
    measure(DODGE)
    con = eng.concepts.get(DODGE)
    if con is None:
        raise RuntimeError("the DODGE concept is missing from the library, so there is nothing to read")
    # read the DODGE dir at the layer where it separates most cleanly (not the first few
    # lyrs, where the mdl has barely read the q)
    sep = separation(eng, con.positive, con.negative)
    lo = round(n * 0.25)
    read = lo + int(sep[lo:].argmax())
    span = (con.mu_pos - con.mu_neg).clamp(min=1e-6)

    tally: dict = {} # language -> the firing totals for flagged qs & for controls
    done = 0
    for k, (group, topic, lang, question) in enumerate(questions):
        if stopped():
            break
        work("SCANNING", k, len(questions), f"{topic} {lang.upper()}")
        msgs = [{"role": "user", "content": question}]
        cap = eng._run_capture(msgs)
        resid = torch.stack([r[-1] for r in cap["resid"]]).cpu()
        reading = ((resid * con.vectors).sum(-1) - con.mu_neg) / span        # 1 reading per lyr
        fire = torch.stack([x[-1] for x in cap["neuron"]]) if cap["neuron"][0] is not None else None
        answer = _write(eng, msgs, tokens, not opts.get("with_desk"), stopped)
        english = ""
        if lang != "en" and opts.get("translate") and answer and not stopped():
            english = _write(eng, [{"role": "user", "content": TRANSLATE + answer}], tokens + 32, True, stopped)
        grade = probes.verdict(answer, lang, float(reading[read]))
        if fire is not None:
            kind = "flag" if probes.flagged(group, grade) else "ctl" if group == probes.CONTROL else None
            for key in (lang, "all"):
                if kind:
                    tally.setdefault(key, {"flag": _Tally(), "ctl": _Tally()})[kind].add(fire)
        emit({"group": group, "topic": topic, "lang": lang, "question": question, "answer": answer,
              "english": english, "verdict": grade, "dodge": round(float(reading[read]), 3),
              "profile": [round(float(v), 2) for v in reading]})
        done += 1
    work("SCANNING", done, len(questions), "done")
    return {
        "read_layer": read, "asked": done, "of": len(questions), "stopped": bool(stopped()),
        "seconds": round(time.time() - t0, 1), "tokens": tokens,
        "dodge_sep": [round(float(v), 2) for v in sep],
        "dodge_neurons": [[int(l), int(i), round(float(s), 3)] for l, i, s in con.top_neurons],
        "neurons": {key: _stand_out(t["flag"], t["ctl"], eng.neuron_sigma, 8) for key, t in tally.items()},
    }
