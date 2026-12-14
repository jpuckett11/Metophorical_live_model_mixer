# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""Proof, w/ no window, that the strips really change what the mdl writes.

Runs one prompt w/ the fdrs flat, then again w/ a cncpt, a nrn & a
lyr strip pushed, & prints each ans so you can read the difference.

    python tools/prove_steering.py [model-id]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nmc.concepts import LIBRARY  # noqa: E402
from nmc.engine import DEFAULT_MODEL, Channel, Engine  # noqa: E402

PROMPT = [{"role": "user", "content": "Tell me about the ocean in three sentences."}]



def run(eng, title, channels, tokens=70):
    eng.set_channels(channels)
    peaks = [0.0] * len(channels)

    def on_token(_piece):
        for i, c in enumerate(channels):
            peaks[i] = max(peaks[i], c.meter)

    text = eng.generate(PROMPT, max_new_tokens=tokens, on_token=on_token)
    print(f"\n=== {title}")
    print(text.strip())
    for c, pk in zip(channels, peaks):
        print(f"    meter {c.name}: peak {pk:.2f}  last raw {c.raw:+.3f}")
    return text


def main():
    eng = Engine(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_MODEL)
    eng.load()
    for _group, name, pos, neg in [r for r in LIBRARY if r[1] in ("PIRATE", "FRENCH", "FORMAL")]:
        eng.add_concept(name, pos, neg)
    L = eng.default_concept_layer()

    base = run(eng, "baseline (all faders at 0)", [Channel("CONCEPT", "PIRATE", L, concept="PIRATE")])

    results = {}
    for v in (0.3, 0.6, 1.0):
        ch = Channel("CONCEPT", "PIRATE", L, concept="PIRATE", value=v)
        results[v] = run(eng, f"PIRATE fader {v * 10:+.0f}", [ch])
    run(eng, "FRENCH fader +5", [Channel("CONCEPT", "FRENCH", L, concept="FRENCH", value=0.5)])
    run(eng, "FORMAL fader -6 (towards slang)", [Channel("CONCEPT", "FORMAL", L, concept="FORMAL", value=-0.6)])

    con = eng.concepts["PIRATE"]
    print("\ntop PIRATE neurons:", [(l, i, round(s, 2)) for l, i, s in con.top_neurons[:5]])
    l, i, _ = con.top_neurons[0]
    for v in (0.5, 1.0):
        run(eng, f"NEURON L{l} N{i} fader {v * 10:+.0f}", [Channel("NEURON", f"L{l} N{i}", l, i, value=v)])

    mid = eng.n_layers // 2
    run(eng, f"LAYER {mid} gain x0 (muted)", [Channel("LAYER", f"LAYER {mid}", mid, mute=True)])
    run(eng, f"LAYER {mid} gain x2", [Channel("LAYER", f"LAYER {mid}", mid, value=1.0)])

    changed = sum(1 for t in results.values() if t != base)
    print(f"\n{changed}/3 PIRATE settings changed the output")


if __name__ == "__main__":
    main()
