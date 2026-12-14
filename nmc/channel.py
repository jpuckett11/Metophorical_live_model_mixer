# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""What a channel is: one strip on the desk, & the thing inside the mdl its wired to.

Both halves of the program import this file (the win, & the mdl proc
running beside it), so it stays tiny & pulls in nothing heavy.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

DEFAULT_MODEL = "Qwen/Qwen3-4B-Instruct-2507"
# the 3D view draws each layer as a 32 x 32 grid of lights. A lyr has thousands of nrns
# (9,728 in Qwen3-4B), so each light stands for a small bunch of them
VIZ_SIDE = 32
VIZ_BINS = VIZ_SIDE * VIZ_SIDE  # lights per lyr: 1,024


@dataclass
class Channel:
    kind: str  # what the strip is wired to: "NEURON", "CONCEPT" or "LAYER" 
    name: str  # what shows on the strip's disp
    layer: int = 0  # which lyr of the mdl, counting from 0
    index: int = 0  #NEURON strips: which nrn in that lyr
    concept: Optional[str] = None  #CONCEPT strips: which cncpt, by name
    value: float = 0.0  # fdr pos: -1 bottom, 0 center, +1 top
    span: float = 1.0   # RANGE knob: multiplies the fdr (1.0 = knob at noon)
    mute: bool = False  # MUTE button lit
    solo: bool = False  # SOLO button lit
    grouped: bool = False  # GROUP tick box ticked
    group: str = "A"  # which group, A to D
    meter: float = 0.0  # meter level 0..1. The engine writes this after every tok
    raw: float = 0.0  # the real reading behind the meter, b4 its squeezed into 0..1
    unit: float = 1.0  # NEURON strips: the hardest this neuron normally fires = full meter
    push: float = 1.0  # NEURON strips: how much to add to the nrn for the fader's +10 to bite 

    def wire(self) -> tuple:
        """the settings that get sent over the pipe to the mdl proc for this strip"""
        return (self.kind, self.name, self.layer, self.index, self.concept,
                self.value, self.span, self.mute, self.solo)
