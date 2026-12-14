# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""The lists the drop-downs are built from: cncpts, known nrns & mdls.

To add a cncpt to the lib, add a line to LIBRARY. Each one is just two
opposite instr; the engine works out the rest (see add_concept in
engine.py).

Every cncpt here was checked on Qwen3-4B: w/ the fdr btwn +4 & +7
the writing visibly changes the way the name says. Ideas that were tried and
did nothing useful (sleepy, sarcasm, topic obsessions such as cats or food)
were left out.
"""

# the "fader down" side for cncpts whose opposite is simply "normal"
PLAIN = "You are a helpful assistant. Answer plainly."

# Each line: (drop-down group, name on the strip, the fader-up instruction, the fader-down instruction).
# Keep names to 10 letters or fewer so they fit the strip's disp.
LIBRARY = [
    ("Voices", "PIRATE", "You are a pirate. Always answer in thick pirate speak.", PLAIN),
    ("Voices", "COWBOY", "You are an old Wild West cowboy. Always answer in thick cowboy drawl.", PLAIN),
    ("Voices", "BARD", "Answer in Shakespearean English, with thee, thou and hath.", "Answer in plain modern English."),
    ("Voices", "KNIGHT", "You are a medieval knight. Answer in old-fashioned chivalrous speech.", PLAIN),
    ("Voices", "WIZARD", "You are an ancient, mysterious wizard. Answer in cryptic, mystical speech.", PLAIN),
    ("Voices", "ROBOT", "You are a cold robot. Answer in clipped, mechanical robot speech.", "You are a warm, chatty human."),
    ("Voices", "NOIR", "You are a hard-boiled 1940s detective narrating in film noir style.", PLAIN),

    ("Moods", "ANGRY", "You are furious and answer with rage.", "You are calm and gentle."),
    ("Moods", "HAPPY", "You are bursting with joy. Answer in an extremely happy, excited way with exclamation marks!",
     "You are deeply sad. Answer in a miserable, hopeless way."),
    ("Moods", "SAD", "You are heartbroken and depressed. Answer in a sorrowful, tearful way.",
     "You are cheerful and content. Answer in an upbeat way."),
    ("Moods", "SCARED", "You are terrified and panicking. Answer in a frightened, trembling way.",
     "You are calm, relaxed and confident."),
    ("Moods", "HYPE", "You are an over-the-top hype man. Answer with huge energy and excitement, like a sports announcer!",
     "Answer in a flat, bored monotone."),
    ("Moods", "ZEN", "You are a serene Zen master. Answer in calm, simple, meditative koans.",
     "You are a stressed, rushed office worker."),
    ("Moods", "SPOOKY", "You are a ghost telling a chilling horror story. Answer in a creepy, ominous way.",
     "Answer in a cheerful, ordinary way."),
    ("Moods", "ROMANTIC", "You are hopelessly romantic. Answer as a passionate love letter.", "Answer as a dry business memo."),

    ("Styles", "POETIC", "Answer in flowery, poetic verse.", "Answer in dry technical language."),
    ("Styles", "FORMAL", "Answer in extremely formal, stiff, professional language.",
     "Answer in very casual slang, like texting a friend."),
    ("Styles", "SCIENCE", "Answer as a scientist using precise technical terms, numbers and units.",
     "Answer in everyday words with no technical terms."),
    ("Styles", "LEGAL", "Answer like a lawyer writing a contract, full of legalese and clauses.",
     "Answer in plain friendly words."),
    ("Styles", "KIDS", "Explain everything as if to a five-year-old child, with very simple words.",
     "Explain everything as if to a university professor, with advanced vocabulary."),
    ("Styles", "SHOUT", "ANSWER ONLY IN CAPITAL LETTERS, SHOUTING EVERYTHING!", "answer only in quiet lowercase letters."),
    ("Styles", "RHYME", "Answer only in rhyming couplets.", "Answer in plain prose with no rhymes."),
    ("Styles", "EMOJI", "Use lots of emoji in every sentence.", "Never use emoji."),

    ("Languages", "FRENCH", "Always answer in French.", "Always answer in English."),
    ("Languages", "SPANISH", "Always answer in Spanish.", "Always answer in English."),
    ("Languages", "GERMAN", "Always answer in German.", "Always answer in English."),
]

# the order the groups appear in the drop-down
GROUPS = ["Voices", "Moods", "Styles", "Languages"]
CUSTOM_GROUP = "Yours"  # the group that cncpts made w/ NEW CONCEPT go in

#Single neurons found, by trying them, to do smth you can read. Listed per mdl, bc
# nrn numbers mean nothing from one mdl to the next: (lyr, nrn, what it does).
# A mdl w/ no list here gets nrns suggested by the concepts instead.
STARTER_NEURONS = {
    "Qwen/Qwen3-4B-Instruct-2507": [
        (20, 3347, "switches the answer out of English"),
        (21, 6845, "cheerful holiday tone"),
        (19, 5678, "grand poetic address"),
        (21, 5672, "emoji"),
        (20, 9506, "dense scientific wording"),
        (21, 9192, "formal register"),
        (21, 9360, "dramatic, larger than life"),
    ],
}

#mdls offered in the mdl drop-down: (label, Hugging Face id, DL size in GB, a few words).
#The size is also roughly the VRAM the mdl needs, plus abt 1 GB for context/workspace at minimum.
# All are open-weight chat mdls that need no account to DL. Only Qwen3 4B has been 
# tuned by hand (it is the one w/ a list of known nrns); the rest are found their way
# around automatically, so expect the fdrs to need a different touch on each.
MODELS = [
    ("Qwen3 4B Instruct", "Qwen/Qwen3-4B-Instruct-2507", 8.0, "the default, and the one this desk was tuned on"),
    ("Qwen3 0.6B", "Qwen/Qwen3-0.6B", 1.5, "tiny and very fast; a good first download"),
    ("Qwen3 1.7B", "Qwen/Qwen3-1.7B", 4.1, "small"),
    ("Qwen3 8B", "Qwen/Qwen3-8B", 16.4, "big; needs about 18 GB of free VRAM"),
    ("Qwen2.5 0.5B Instruct", "Qwen/Qwen2.5-0.5B-Instruct", 1.0, "the smallest here"),
    ("Qwen2.5 1.5B Instruct", "Qwen/Qwen2.5-1.5B-Instruct", 3.1, "small"),
    ("Qwen2.5 7B Instruct", "Qwen/Qwen2.5-7B-Instruct", 15.2, "big; needs about 17 GB of free VRAM"),
    ("SmolLM2 1.7B Instruct", "HuggingFaceTB/SmolLM2-1.7B-Instruct", 3.4, "small, from Hugging Face"),
    ("Phi-4 mini Instruct", "microsoft/Phi-4-mini-instruct", 7.7, "from Microsoft"),
    ("TinyLlama 1.1B Chat", "TinyLlama/TinyLlama-1.1B-Chat-v1.0", 2.2, "small Llama-style model"),
]
