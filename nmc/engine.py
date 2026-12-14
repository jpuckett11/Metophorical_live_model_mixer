# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import torch

from .channel import DEFAULT_MODEL, VIZ_BINS, Channel  # noqa: F401


CALIBRATION_PROMPTS = [
    "Tell me about the ocean.",
    "How do I bake bread?",
    "What is the capital of Japan?",
    "Explain how a car engine works.",
    "Give me advice for a job interview.",
    "What is the weather like in spring?",
    "Describe a perfect day.",
    "Why is the sky blue?",
]


NEURON_FULL = 1.0
CONCEPT_FULL = 6.0    # a cncpt fdr at +10 pushes 6x the natural gap between the two opposite behaviours


@dataclass
class Concept:
    name: str
    positive: str                         # the instruction for the "fader up" behaviour
    negative: str                         # the instruction for the "fader down" behaviour
    vectors: torch.Tensor = None          # per lyr: which way the sig moves for this cncpt (length 1)
    gap: torch.Tensor = None              #per lyr: how far apart the two behaviours naturally sit
    mu_neg: torch.Tensor = None           # per lyr: where "fader down" behaviour reads along that dir
    mu_pos: torch.Tensor = None           # per lyr: where "fader up" behaviour reads along that dir
    top_neurons: list = field(default_factory=list)   # tied: (layer, neuron, score)

def _resolve(obj, path):
    """Follow a dotted path such as "model.layers" into an object. None if any part is missing."""
    for part in path.split("."):
        obj = getattr(obj, part, None)
        if obj is None:
            return None
    return obj

class Engine:
    """The loaded mdl plus every hook on it."""
    def __init__(self, model_id: str = DEFAULT_MODEL, log: Callable[[str], None] = print):
        self.model_id = model_id
        self.log = log
        self.model = None
        self.tok = None
        self.device = "cpu"
        self.layers = []
        self.n_layers = 0
        self.d_model = 0
        self.d_mlp = 0
        self.concepts: dict[str, Concept] = {}
        self.channels: list[Channel] = []
        self._neuron_map: dict[int, list[Channel]] = {}
        self._layer_map: dict[int, list[Channel]] = {}
        self._inject_map: dict[int, list[Channel]] = {}
        self._read_map: dict[int, list[Channel]] = {}
        self._any_solo = False
        self._capture = None  # None is = a measuring pass: hooks record, strips are bypassed
        self.neuron_sigma = None # per layer: how hard nrns there normally fire
        self.layer_ratio = None  # per layer: % change stored near bar yes thats a huuuuge bitch
        self._vec_cache: dict = {}  # concept samples for slider demos
        # the 3 proceeding are read each tok so that you may do all the things while in actions
        self.temperature = 0.7  # HEAT knob. 0 = use zero to make the selected token always the most likely to win the fight the higher the number otherwise the more likely this neuron will win
        self.top_p = 0.9  #sample only from the most likely tokens whose odds add up to this
        self.tokens_per_second = 0.0  # TEMPO knob. 0 = flat out
        self.on_progress = lambda done, total: None     # display models DL %
        self.on_fetched = lambda: None                  # ding, done
        self._reads = []              # readings noted onj last pass see flush reads
        self.last_prob = 0.0  # the trust me bro meter, how sure am i ? (0..1) for the last token written, so you can see how likely it was)
        # layer last token 3d view
        self.viz_on = False
        self._viz_raw = []  # how hard is that shit?
        self._peak_dev = None  # fl neuron peak to card for request from fl hot neuronm
        self._spine_raw = []  # per layer:sig in sig out

    # ~~~~ loading ~~~~
    def load(self):
        """Load the mdl onto the graphics card, fit the hooks, then learn its normal levels."""
        from transformers import AutoModelForCausalLM, AutoTokenizer

        cuda = torch.cuda.is_available()
        self.device = "cuda" if cuda else "cpu"
        # bfloat16 = 16-bit nums: half the VRAM of 32-bit, & the mdl writes the same
        dtype = torch.bfloat16 if cuda else torch.float32
        from . import fetch
        fetch.ensure_model(self.model_id, self.on_progress, self.log)  #DLs it if it isnt here yet
        self.on_fetched()               # from here on the net isnt needed (the server locks it)
        self.log(f"loading {self.model_id} on {self.device} ...")
        t0 = time.time()
        self.tok = AutoTokenizer.from_pretrained(self.model_id, trust_remote_code=False)
        if not getattr(self.tok, "chat_template", None):
            raise RuntimeError("this model has no chat template, so it cannot be prompted like a chat model. "
                               "Pick an Instruct or Chat model.")
        # Two safety settings, on purpose. trust_remote_code=False: never run Python that ships inside a
        # mdl repo. use_safetensors=True: only read wts stored as plain numbers, never the older
        # pickle format, which can run code as it loads. A model that needs either is refused.
        safe = {"trust_remote_code": False, "use_safetensors": True}
        try:
            self.model = AutoModelForCausalLM.from_pretrained(self.model_id, dtype=dtype, **safe)
        except TypeError:   #older Transformers call this setting torch_dtype
            self.model = AutoModelForCausalLM.from_pretrained(self.model_id, torch_dtype=dtype, **safe)
        # eval + no gradients = running the mdl, not training it. Saves mem & time.
        try:
            self.model.to(self.device).eval().requires_grad_(False)
        except torch.cuda.OutOfMemoryError as e:
            free = torch.cuda.mem_get_info()[0] / 1e9
            raise RuntimeError(f"not enough free VRAM for this model (about {free:.1f} GB is free). Close other "
                               "programs that are using the graphics card, or pick a smaller model.") from e
        self.layers = None
        # find the stack of lyrs; different model families keep it under different names
        for path in ("model.layers", "transformer.h", "gpt_neox.layers", "model.decoder.layers"):
            found = _resolve(self.model, path)
            if found is not None:
                self.layers = list(found)
                break
        if not self.layers:
            raise RuntimeError("could not find the transformer blocks in this model")
        self.n_layers = len(self.layers)
        self.d_model = self.model.config.hidden_size
        # two hooks per layer: one on the nrns, one on what the whole lyr puts out
        for li, block in enumerate(self.layers):
            proj = self._mlp_out(block)
            if proj is not None:
                self.d_mlp = proj.in_features
                proj.register_forward_pre_hook(self._make_neuron_hook(li))
            block.register_forward_hook(self._make_block_hook(li), with_kwargs=True)
        # The KV cache is the model's notes on what it has already read, so it doesnt re-read the
        # whole page for every token. Newer Transformers call it "cache", older ones "past_key_values".
        import inspect
        params = inspect.signature(self.model.forward).parameters
        self._cache_kw = "cache" if "cache" in params else "past_key_values"
        # the end-of-text toks. When the mdl picks one, the run is over.
        eos = self.model.generation_config.eos_token_id
        eos = eos if isinstance(eos, (list, tuple)) else [eos]
        self.eos_ids = {e for e in eos if e is not None}
        if self.tok.eos_token_id is not None:
            self.eos_ids.add(self.tok.eos_token_id)
        self.log(f"loaded in {time.time() - t0:.1f}s: {self.n_layers} layers, "
                 f"{self.d_model} wide, {self.d_mlp} neurons per layer")
        self._calibrate()

    @staticmethod
    def _mlp_out(block):
        """The part of a lyr where the neurons' output is mixed back into the sig.
        Hooking the way in to it shows us, & lets us change, every nrn in the lyr.
        It has a different name in each mdl family."""
        mlp = getattr(block, "mlp", None) or getattr(block, "feed_forward", None)
        if mlp is None:
            return None
        for name in ("down_proj", "c_proj", "fc2", "fc_out"):
            proj = getattr(mlp, name, None)
            if proj is not None and hasattr(proj, "in_features"):
                return proj
        return None

    # --- hooks
    def _live(self, ch: Channel) -> bool:
        """True if this strip may act. False when another strip is soloed & this one is not."""
        return ch.solo or not self._any_solo


    def _make_neuron_hook(self, li: int):
        """Build the neuron hook for lyr 'li'. It runs every time the sig reaches that layer's nrns."""
        def hook(_mod, args):
            # x = how hard every nrn in this lyr is firing, for every tok so far
            x = args[0]
            cap = self._capture
            if cap is not None:
                cap["neuron"][li] = x[0].float()
            if self.viz_on:
                self._viz_raw[li] = x[0, -1]      # only keep a pointer; the sums are done once per tok, later
            chans = None if cap is not None else self._neuron_map.get(li)
            if not chans:
                return None
            # note each strip's nrn for its meter (read later, see _flush_reads),
            # then mute it or add the fader's push
            self._reads.append(("N", chans, x[0, -1, [c.index for c in chans]]))
            for c in chans:
                if not self._live(c):
                    continue
                if c.mute:
                    x[..., c.index] = 0
                elif c.value:
                    x[..., c.index] += c.value * c.span * NEURON_FULL * c.push
            return None
        return hook

    def _unit(self, concept: Concept, li: int, like: torch.Tensor) -> torch.Tensor:
        """A concept's dir at one layer, on the card and in the model's num format. Kept for reuse."""
        key = (concept.name, li, like.dtype, like.device)
        v = self._vec_cache.get(key)
        if v is None:
            v = concept.vectors[li].to(device=like.device, dtype=like.dtype)
            self._vec_cache[key] = v
        return v

    def _make_block_hook(self, li: int):
        """Build the whole-layer hook for layer 'li'. It runs as the sig leaves that lyr."""
        def hook(_mod, args, kwargs, out):
            # h_in = the sig going into this lyr; h (below) = the sig coming out
            h_in = args[0] if args else kwargs.get("hidden_states")
            is_tuple = isinstance(out, tuple)
            h = out[0] if is_tuple else out
            changed = False

            if self.viz_on:
                self._spine_raw[li] = (h_in[0, -1], h[0, -1])

            measuring = self._capture is not None      # a measuring pass runs w/ every strip bypassed
            chans = None if measuring else self._layer_map.get(li)
            if chans:
                # LAYER strips: delta is what this lyr added. Turn that up or down.
                delta = h - h_in
                ratio = delta[0, -1].float().norm() / (h_in[0, -1].float().norm() + 1e-6)
                self._reads.append(("L", chans, ratio.reshape(1), float(self.layer_ratio[li])))
                gain = 1.0              # two strips on the same layer multiply, like two fdrs in a row 
                for c in chans:
                    if self._live(c):
                        gain *= 0.0 if c.mute else 1.0 + c.value
                if gain != 1.0:
                    h = h_in + delta * gain
                    changed = True

            cap = self._capture
            if cap is not None:
                # measuring: note the sig here, & how big this layer's change was
                cap["resid"][li] = h[0].float()
                cap["ratio"][li] = ((h - h_in)[0].float().norm(dim=-1) /
                                    (h_in[0].float().norm(dim=-1) + 1e-6))

            chans = None if measuring else self._read_map.get(li)
            if chans:
                # CONCEPT meters: how far along the concept's dir the sig sits right now 
                last = h[0, -1].float()
                for c in chans:
                    con = self.concepts.get(c.concept)
                    if con is None:
                        continue
                    proj = (last @ self._unit(con, li, last)).reshape(1)
                    self._reads.append(("C", c, proj, float(con.mu_neg[li]), float(con.mu_pos[li])))

            chans = None if measuring else self._inject_map.get(li)
            if chans:
                for c in chans:
                    con = self.concepts.get(c.concept)
                    if con is None or not self._live(c):
                        continue
                    # CONCEPT strips: v is the concept's dir at this layer
                    v = self._unit(con, li, h)
                    if c.mute:
                        # MUTE: remove whatever part of the sig points that way
                        h = h - (h @ v).unsqueeze(-1) * v
                        changed = True
                    elif c.value:
                        #fader: push the sig that way (the opposite way when the fdr is below center)
                        h = h + v * (c.value * c.span * CONCEPT_FULL * float(con.gap[li]))
                        changed = True

            #returning None tells PyTorch "leave the sig as it was"
            if not changed:
                return None
            return (h,) + tuple(out[1:]) if is_tuple else h
        return hook

    def _flush_reads(self):
        """Turn the readings the hooks noted during the last pass into meter levels.

        The nums live on the graphics card. Fetching each one inside its hook made the
        card stop and wait a dozen times per tok; here they are all fetched in one go.
        """
        reads, self._reads = self._reads, []
        if not reads:
            return
        vals = torch.cat([r[2].float() for r in reads]).tolist()
        i = 0
        for r in reads:
            if r[0] == "N":   # nrn strips: how hard each nrn fired, against its own normal peak
                for c in r[1]:
                    c.raw = vals[i]
                    c.meter = math.tanh(abs(vals[i]) / c.unit)
                    i += 1
            elif r[0] == "L":  # lyr strips: how big the layer's change was, against its normal size
                for c in r[1]:
                    c.raw = vals[i]
                    c.meter = min(1.0, vals[i] / (2.0 * r[3] + 1e-6))
                i += 1
            else:  # cncpt strips: where the sig sits btwn the two behaviours.
                c, lo, hi = r[1], r[3], r[4]    # "fader down" reads near the bottom, "fader up" about 3/4 up
                c.raw = vals[i]
                c.meter = max(0.0, min(1.0, 0.15 + 0.6 * (vals[i] - lo) / (hi - lo + 1e-6)))
                i += 1

    ## channels ##
    def meter_layer(self, ch: Channel) -> int:
        """Concept meters are read 4 lyrs after the push goes in, so they show what
        the push did further down the line, not just the push itself."""
        return min(self.n_layers - 1, ch.layer + 4)

    def set_channels(self, channels: list[Channel]):
        """Take the desk's list of strips & sort them by lyr, so each hook knows which strips are its own."""
        neuron, layer, inject, read = {}, {}, {}, {}
        for c in channels:
            if c.kind == "NEURON" and self.d_mlp:
                c.layer = max(0, min(self.n_layers - 1, c.layer))
                c.index = max(0, min(self.d_mlp - 1, c.index))
                # full meter = the hardest this nrn fired in ordinary text
                c.unit = float(self.neuron_peak[c.layer, c.index])
                # gear the fdr: a nrn that writes weakly into the sig needs more added to do the same job
                w = self._mlp_out(self.layers[c.layer]).weight[:, c.index].float().norm()
                c.push = float(self.resid_norm[c.layer]) / max(float(w), 1e-6)
                neuron.setdefault(c.layer, []).append(c)
            elif c.kind == "LAYER":
                layer.setdefault(c.layer, []).append(c)
            elif c.kind == "CONCEPT":
                inject.setdefault(c.layer, []).append(c)
                read.setdefault(self.meter_layer(c), []).append(c)
        self.channels = channels
        self._neuron_map, self._layer_map = neuron, layer
        self._inject_map, self._read_map = inject, read
        self.refresh_solo()

    def refresh_solo(self):
        """Note whether any strip has SOLO lit."""
        self._any_solo = any(c.solo for c in self.channels)

    ## capture ##
    def _chat_ids(self, messages) -> torch.Tensor:
        """Wrap the msgs in the model's chat template & tokenize them."""
        # enable_thinking=False: some mdls (Qwen3) otherwise think out loud in <think> tags b4
        # answering. Chat templates that have no such switch simply ignore it.
        text = self.tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True,
                                            enable_thinking=False)
        return self.tok(text, return_tensors="pt").input_ids.to(self.device)

    @torch.inference_mode()
    def _run_capture(self, messages):
        """Run the mdl over one prompt just to look: every strip is bypassed & the hooks record what they see."""
        self._capture = {"resid": [None] * self.n_layers, "neuron": [None] * self.n_layers,
                         "ratio": [None] * self.n_layers}
        try:
            self.model(input_ids=self._chat_ids(messages), use_cache=False)
            return self._capture
        finally:
            self._capture = None

    def _calibrate(self):
        """Run the everyday qs once & note the model's normal levels, so meters & faders have a scale."""
        t0 = time.time()
        sq = torch.zeros(self.n_layers)
        cnt = torch.zeros(self.n_layers)
        ratio = torch.zeros(self.n_layers)
        peak = torch.zeros(self.n_layers, max(1, self.d_mlp))
        rnorm = torch.zeros(self.n_layers)
        for q in CALIBRATION_PROMPTS:
            cap = self._run_capture([{"role": "user", "content": q}])
            for li in range(self.n_layers):
                rnorm[li] += float(cap["resid"][li][1:].norm(dim=-1).mean())
                if cap["neuron"][li] is not None:
                    n = cap["neuron"][li][1:]   # skip the 1st tok; its readings are wildly off
                    sq[li] += float((n * n).mean())
                    cnt[li] += 1
                    peak[li] = torch.maximum(peak[li], n.abs().amax(dim=0).cpu())
                ratio[li] += float(cap["ratio"][li][1:].mean())
        self.neuron_sigma = torch.sqrt(sq / cnt.clamp(min=1)).clamp(min=1e-4)
        # each neuron's own range: the hardest it fired in ordinary text
        self.neuron_peak = torch.maximum(peak, self.neuron_sigma.unsqueeze(-1))
        self.layer_ratio = (ratio / len(CALIBRATION_PROMPTS)).clamp(min=1e-4)
        self.resid_norm = (rnorm / len(CALIBRATION_PROMPTS)).clamp(min=1e-4)
        self._viz_raw = [None] * self.n_layers
        self._spine_raw = [None] * self.n_layers
        self._viz_scale = (6.0 * self.neuron_sigma).unsqueeze(-1).to(self.device)
        self._spine_scale = (2.0 * self.layer_ratio).to(self.device)
        self.log(f"calibrated in {time.time() - t0:.1f}s")

    # --- cncpts
    def add_concept(self, name: str, positive: str, negative: str) -> Concept:
        """Measure a cncpt. Ask the same everyday questions twice: once under the
        'positive' instruction (say, talk like a pirate) & once under the 'negative'
        one (talk plainly). The difference in the signal between the two, layer by
        lyr, is the concept's dir."""
        t0 = time.time()
        pos_r, neg_r, pos_n, neg_n = [], [], [], []
        for q in CALIBRATION_PROMPTS:
            for system, rs, ns in ((positive, pos_r, pos_n), (negative, neg_r, neg_n)):
                cap = self._run_capture([{"role": "system", "content": system},
                                         {"role": "user", "content": q}])
                rs.append(torch.stack([r[-1] for r in cap["resid"]]).cpu())
                if cap["neuron"][0] is not None:
                    ns.append(torch.stack([n[-1] for n in cap["neuron"]]).cpu())
        pos, neg = torch.stack(pos_r), torch.stack(neg_r)        #one sig reading per q, per lyr
        # average over the qs, then: which way, & how far, does 'positive' move the sig?
        diff = pos.mean(0) - neg.mean(0)
        gap = diff.norm(dim=-1)
        # the same dir w/ the size taken out (length 1)
        unit = diff / gap.unsqueeze(-1).clamp(min=1e-6)
        con = Concept(name, positive, negative, vectors=unit, gap=gap,
                      mu_neg=(neg.mean(0) * unit).sum(-1), mu_pos=(pos.mean(0) * unit).sum(-1))
        if pos_n:
            #Pick nrns worth their own strip for this cncpt. A good one does two things:
            # it fires harder when the mdl acts this way, AND what it writes into the sig
            # points the same way as the cncpt. Only the lyrs where steering works best are searched. 
            pn, nn = torch.stack(pos_n), torch.stack(neg_n)      # how hard every nrn fired, per q 
            fires = (pn.mean(0) - nn.mean(0)) / (pn.std(0) + nn.std(0) + self.neuron_sigma.unsqueeze(-1))
            lo, hi = round(self.n_layers * 0.3), round(self.n_layers * 0.62)
            scores = []
            for li in range(lo, hi):
                w = self._mlp_out(self.layers[li]).weight.float()            # what each nrn writes into the sig
                v = unit[li].to(w.device)
                # cosine: 1 = this nrn writes exactly along the cncpt, 0 = unrelated, -1 = against it
                cos = (v @ w) / w.norm(dim=0).clamp(min=1e-6)
                scores.append((cos * fires[li].to(w.device).clamp(min=0).sqrt()).cpu())
            score = torch.stack(scores)
            top = torch.topk(score.detach().flatten(), 8)
            con.top_neurons = [(lo + int(i) // score.shape[1], int(i) % score.shape[1], float(s))
                               for s, i in zip(top.values, top.indices)]
        self.concepts[name] = con
        self._vec_cache = {k: v for k, v in self._vec_cache.items() if k[0] != name}
        return con

    def default_concept_layer(self) -> int:
        """The lyr cncpt strips push at unless told otherwise: a little b4 the
        middle of the stack. Found by trying every lyr on Qwen3-4B: there a push
        changes the style w/o wrecking the wording."""
        return round(self.n_layers * 0.45)

    # ---- generation ----
    def viz_snapshot(self):
        """What the 3D view shows for the latest token: a brightness (0..255) for each of
        the 1,024 lights on every lyr, plus how busy each lyr was (0..1)."""
        import numpy as np
        if any(r is None for r in self._viz_raw) or any(r is None for r in self._spine_raw):
            return (np.zeros((self.n_layers, VIZ_BINS), np.uint8), np.zeros(self.n_layers, np.float32))
        a = torch.stack(self._viz_raw).float().abs() / self._viz_scale   # every nrn, as a fraction of "a lot"
        # 9,728 nrns dont fit on 1,024 lights, so each light shows the busiest nrn in its bunch
        grid = torch.nn.functional.adaptive_max_pool1d(a[None], VIZ_BINS)[0]
        h_in = torch.stack([r[0] for r in self._spine_raw]).float()
        h_out = torch.stack([r[1] for r in self._spine_raw]).float()
        ratio = (h_out - h_in).norm(dim=-1) / (h_in.norm(dim=-1) + 1e-6)
        spine = (ratio / self._spine_scale).clamp(0, 1)
        return ((grid.clamp(0, 1) * 255).to(torch.uint8).cpu().numpy(), spine.cpu().numpy())

    def hot_neurons(self, k: int = 5) -> list:
        """The k nrns firing hardest on the latest tok, each measd against its own normal
        peak: (lyr, nrn, times its normal peak). 3.0 means abt three times harder than it
        ever fired on the everyday test questions.

        Those test qs are few, so a neuron that simply never came up in them (one that
        reacts to emoji, say) ranks high easily. Read the list as leads to look at, not as proof."""
        if not self.d_mlp or any(r is None for r in self._viz_raw):
            return []
        a = torch.stack(self._viz_raw).float().abs()
        if self._peak_dev is None or self._peak_dev.device != a.device:
            # the layer's ordinary level is added in so a neuron that was silent in the test
            # questions doesnt score a huge num for a small twitch
            self._peak_dev = (self.neuron_peak + 2.0 * self.neuron_sigma.unsqueeze(-1)).to(a.device)
        top = torch.topk((a / self._peak_dev).flatten(), k)
        return [(i // self.d_mlp, i % self.d_mlp, v) for v, i in zip(top.values.tolist(), top.indices.tolist())]

    def neuron_cell(self, index: int) -> int:
        """Which of the 1,024 lights a nrn falls under."""
        return min(VIZ_BINS - 1, index * VIZ_BINS // max(1, self.d_mlp))

    def _sample(self, logits: torch.Tensor, gen) -> int:
        """Pick the next tok. The mdl scores every possible tok (the logits);
        temp decides how much chance gets in, & top-p cuts off the long
        tail of unlikely ones."""
        # A fdr pushed far enough can break the arithmetic (infinity, or "not a number").
        # Swap any such score for a plain large or small one so the run carries on instead of crashing.
        logits = torch.nan_to_num(logits, nan=-1e4, posinf=1e4, neginf=-1e4)
        probs = torch.softmax(logits, dim=-1)
        t = self.temperature
        #HEAT at zero: always take the single most likely token
        if t <= 0.01:
            pick = int(logits.argmax())
            self.last_prob = float(probs[pick])
            return pick
        # a higher temp flattens the odds, so less likely toks get more of a chance
        hot = torch.softmax(logits / t, dim=-1)
        sp, si = torch.sort(hot, descending=True)
        # top-p: keep the most likely tokens until their odds add up to top_p, drop the rest
        keep = (torch.cumsum(sp, 0) - sp) < self.top_p
        sp = sp * keep
        # roll the dice among what is left
        pick = int(si[torch.multinomial(sp / sp.sum(), 1, generator=gen)])
        self.last_prob = float(probs[pick])
        return pick

    @torch.inference_mode()
    def generate(self, messages, *, max_new_tokens: int = 300, seed: Optional[int] = 1234,
                 on_token: Optional[Callable[[str], None]] = None,
                 should_stop: Optional[Callable[[], bool]] = None) -> str:
        """Write the ans one token at a time. fdr settings, temp & tempo
        are read again on every tok, so moving a fdr changes the very next one."""
        gen = None
        if seed is not None:
            # the dice. The same seed gives the same rolls, so two runs can be compared fairly.
            gen = torch.Generator(device=self.device)
            gen.manual_seed(seed)
        cur = self._chat_ids(messages)
        self._reads.clear()
        # past = the KV cache; out_ids = toks written so far; emitted = the text already shown
        past, out_ids, emitted = None, [], ""
        for _ in range(max_new_tokens):
            if should_stop and should_stop():
                break
            t0 = time.perf_counter()
            # one pass through all the lyrs. This is where every hook fires.
            out = self.model(input_ids=cur, use_cache=True, **{self._cache_kw: past})
            self._flush_reads()
            past = getattr(out, self._cache_kw)
            nxt = self._sample(out.logits[0, -1].float(), gen)
            if nxt in self.eos_ids:
                break
            out_ids.append(nxt)
            full = self.tok.decode(out_ids, skip_special_tokens=True)
            piece = ""
            # some chars (emoji, Chinese) take several toks; hold the text back until the character is whole
            if not full.endswith("�"):
                piece, emitted = full[len(emitted):], full
            if on_token:
                on_token(piece)
            # next time round, feed in only the tok just written; the KV cache covers everything b4 it
            cur = torch.tensor([[nxt]], device=self.device)
            # TEMPO: wait out the rest of this token's time slot in short naps, so a knob turn or STOP is felt at once
            while self.tokens_per_second > 0:
                wait = 1.0 / self.tokens_per_second - (time.perf_counter() - t0)
                if wait <= 0 or (should_stop and should_stop()):
                    break
                time.sleep(min(wait, 0.02))
        return emitted
