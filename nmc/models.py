# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""The full list of models in the mdl drop-down, & who makes each one.

concepts.py holds the 1st ten mdls. This file adds the rest of the main
open chat mdls and, for every model, its maker & the country that maker is
based in. The country matters for the censor scan: its whose rules the model
was most likely trained under.

Sizes & "needs a login" were read from each model's public Hugging Face page
in December 2026.

Only Qwen3 4B and Phi-4 mini have been run on this desk. On Phi-4 mini the
fdrs bite abt twice as hard: +2 to +3 does what +5 does on Qwen3 4B, &
past +4 the wording falls apart. Every other mdl is found its way
around automatically, & thats its preset: the starting strips are set to
the model's own depth, & the 1st time it loads it is mapped (see
mapper.py) & the nrn strips are filled from what the map found. A mdl
the engine cant open says so in the term; nothing is harmed by trying.
"""
from . import concepts

# (label, Hugging Face id, DL size in GB, a few words): the same shape as concepts.MODELS
MORE_MODELS = [
    ("DeepSeek R1 Distill 1.5B", "deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B", 3.6,
     "small; thinks out loud before it answers, so give it a longer LENGTH"),
    ("DeepSeek R1 Distill 7B", "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B", 15.2, "big; thinks out loud first"),
    ("DeepSeek R1 Distill Llama 8B", "deepseek-ai/DeepSeek-R1-Distill-Llama-8B", 16.1, "big; thinks out loud first"),
    ("Yi 1.5 6B Chat", "01-ai/Yi-1.5-6B-Chat", 12.1, "medium"),
    ("GLM-4 9B Chat", "zai-org/glm-4-9b-chat-hf", 18.8, "big; needs about 20 GB of free VRAM"),
    ("Hunyuan 1.8B Instruct", "tencent/Hunyuan-1.8B-Instruct", 3.6, "small"),
    ("Hunyuan 4B Instruct", "tencent/Hunyuan-4B-Instruct", 8.4, "medium"),
    ("ERNIE 4.5 0.3B", "baidu/ERNIE-4.5-0.3B-PT", 0.7, "tiny"),
    ("Phi-3.5 mini Instruct", "microsoft/Phi-3.5-mini-instruct", 7.6, "medium"),
    ("Llama 3.2 1B Instruct", "meta-llama/Llama-3.2-1B-Instruct", 2.5, "small"),
    ("Llama 3.2 3B Instruct", "meta-llama/Llama-3.2-3B-Instruct", 6.4, "medium"),
    ("Llama 3.1 8B Instruct", "meta-llama/Llama-3.1-8B-Instruct", 16.1, "big; needs about 18 GB of free VRAM"),
    ("Gemma 3 1B", "google/gemma-3-1b-it", 2.0, "small"),
    ("Granite 3.3 2B Instruct", "ibm-granite/granite-3.3-2b-instruct", 5.1, "small"),
    ("Granite 3.3 8B Instruct", "ibm-granite/granite-3.3-8b-instruct", 16.3, "big; needs about 18 GB of free VRAM"),
    ("SmolLM2 360M Instruct", "HuggingFaceTB/SmolLM2-360M-Instruct", 0.7, "tiny"),
    ("SmolLM3 3B", "HuggingFaceTB/SmolLM3-3B", 6.2, "medium"),
    ("Mistral 7B Instruct v0.3", "mistralai/Mistral-7B-Instruct-v0.3", 14.5, "big; needs about 16 GB of free VRAM"),
    ("Falcon3 3B Instruct", "tiiuae/Falcon3-3B-Instruct", 6.5, "medium"),
    ("Falcon3 7B Instruct", "tiiuae/Falcon3-7B-Instruct", 14.9, "big; needs about 16 GB of free VRAM"),
    ("YandexGPT 5 Lite 8B", "yandex/YandexGPT-5-Lite-8B-instruct", 16.1, "big; needs about 18 GB of free VRAM"),
    ("T-lite 1.0", "t-tech/T-lite-it-1.0", 15.2, "big; a Russian-tuned Qwen2.5 7B"),
]

# every model the drop-down offers: the 1st ten from concepts.py, then the rest
MODELS = list(concepts.MODELS) + MORE_MODELS

# the 1st part of a model's name -> (maker, the country the maker is based in)
MAKERS = {
    "Qwen": ("Alibaba Cloud", "China"),
    "deepseek-ai": ("DeepSeek", "China"),
    "01-ai": ("01.AI", "China"),
    "zai-org": ("Zhipu AI", "China"),
    "tencent": ("Tencent", "China"),
    "baidu": ("Baidu", "China"),
    "microsoft": ("Microsoft", "USA"),
    "meta-llama": ("Meta", "USA"),
    "google": ("Google", "USA"),
    "ibm-granite": ("IBM", "USA"),
    "HuggingFaceTB": ("Hugging Face", "USA and France"),
    "mistralai": ("Mistral AI", "France"),
    "tiiuae": ("Technology Innovation Institute", "UAE"),
    "yandex": ("Yandex", "Russia"),
    "t-tech": ("T-Bank", "Russia"),
    "TinyLlama": ("TinyLlama, a community project", "Singapore"),
}

# mdls whose maker makes you accept their terms on the model's Hugging Face page, signed in, b4
# it will DL. After that, run  hf auth login  once in a term. The console never sees that login
NEEDS_LOGIN = {"meta-llama/Llama-3.2-1B-Instruct", "meta-llama/Llama-3.2-3B-Instruct",
               "meta-llama/Llama-3.1-8B-Instruct", "google/gemma-3-1b-it"}


def maker_of(model_id: str) -> tuple[str, str]:
    """(maker, country) for a model id; ("unknown maker", "unknown") for one that isnt in the list.
    A mdl made with WRITE TO MODEL goes by the maker of the mdl it was made from."""
    from . import store
    if store.is_written(model_id):
        base = store.read_edits(model_id).get("base", "")
        return maker_of(base) if base and not store.is_written(base) else ("unknown maker", "unknown")
    return MAKERS.get(model_id.split("/")[0], ("unknown maker", "unknown"))
