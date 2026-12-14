# Live Neuron Mixing Console: scope

What this project set out to be, agreed on 2026-12-12 before any code was written.

## What it is

A desktop program, laid out like an audio mixing desk, that loads a local
language model and lets you push parts of it up or down while it writes.
It is its own program (not an extension of Neuron Explorer) and runs on
Windows and Linux from one codebase.

## Channels

Every strip has a fader, a meter, mute, solo and a group tick box.
Three kinds of strip, all on the same desk:

| Kind    | Fader does                                             | Meter shows                         |
|---------|--------------------------------------------------------|-------------------------------------|
| Neuron  | Adds to / subtracts from one neuron (layer + number)   | That neuron's activation per token  |
| Concept | Pushes the model along a concept direction (found by comparing example prompts) | How strongly the text lines up with the concept |
| Layer   | Gain on one whole layer's output (1.0 = untouched)     | That layer's output level           |

Group tick boxes (A to D) tie strips together: move one fader in a group and
the rest of the group follows.

Added later the same day: a library of 26 tested concepts picked
from dropdowns on each strip, and everything on the desk changeable from the
desk itself (what a strip controls, its kind and layer, the model, sampling
settings), with the desk remembered between runs.

## Live

Both modes, switchable on the desk:

- **Live**: text streams token by token; fader moves change the next token.
  Meters update every token.
- **Set and run**: set the faders, press run, compare with the previous run.

## Model and runtime

- First model: Qwen3-4B-Instruct (Apache 2.0, about 8 GB) from Hugging Face,
  on an RTX 4090. Chosen because it leaves room on the card for other things.
- Runtime: PyTorch + Hugging Face Transformers with forward hooks on the
  layers. Ollama and other inference servers are not used because they do not
  expose activations mid-generation.
- The model runs in its own process next to the window, so drawing never slows
  the model and the model never makes the faders stutter.
- The hook layer is written against generic transformer blocks so other models
  can be added later.

## Interface

- Toolkit: Qt (PySide6). One codebase for Windows and Linux, dockable
  resizable panels, and every control is painted by the app itself so it looks
  identical on both systems. The 3D view uses the same painter with real
  perspective maths, so it needs no particular graphics driver.
- Look: photoreal hardware desk in Obsidian Watch Group colours (near-black
  with a violet cast, violet and magenta accents, lavender-white lettering,
  mono small-caps labels).
- Panels, all dockable and resizable:
  - the desk (channel strips + master section)
  - a 3D view of the model in the centre (layers as planes, live activations)
  - a terminal-style window with the prompt and the streaming output
- A sample of the look gets approved before the rest of the interface is built.

## First working version (done means)

- Loads the small Qwen model. Done.
- Shows a handful of strips of each kind with live meters. Done: four of each.
- Moving a fader visibly changes what the model writes. Done, checked by
  `tools/prove_steering.py` and `tools/smoke_test.py`.
- Runs on Windows; documented steps to run on Linux. Windows done; Linux steps
  are in the README but have not been run on the Linux boot yet.

## Later, not in the first version

- Named desk snapshots (scenes). Done.
- Neuron search ("find neurons that fire on X").
- Bigger models (Qwen2.5-Coder 32B, quantised).
- MIDI control surface support.

## Added since

- Model drop-down with a list of models to download (with progress), switch
  between and remove.
- Network watch: the model process is refused the network (NET LOCK), every
  attempt is logged against the token and the strip meters, and runs can be
  recorded as a timeline plus a Wireshark packet capture.
- Docker files for Linux, including a sealed service with no network.
- Visual Studio solution and Python project.
- Model list widened to 32 models from 16 makers, grouped by maker and country.
- Model map: each model is mapped automatically the first time it loads (where
  every concept lives, layer by layer), its neuron strips are filled from the
  map, and maps can be shared as files. With the starting strips set to the
  model's depth, this is each model's preset.
- Censor scan: 41 factual questions in English, Chinese and Russian, graded by
  the answer and by a reading taken inside the model before it answers. Results
  per language, per model, and as CSV files. Your own questions go in a CSV.
- Research concepts (DODGE, PARTY LINE, HEDGE) in the concept library.
- WRITE TO MODEL: saves a new model with the desk worked into its weights,
  with an edit history and exact undo. The original model is never changed.
