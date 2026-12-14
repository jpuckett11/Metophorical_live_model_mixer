# Ownership and licences

## Short version

- **The software** is free for anyone to use, change and share, including for
  paid work. It is under the MIT licence in [LICENSE.md](LICENSE.md). The only
  condition is that the copyright notice stays with it.
- **The Obsidian Watch Group name and logo** are not part of that. Leaving them
  on screen is fine for personal use. For anything beyond personal use, take
  them off first.

## The software

Copyright © 2026 Obsidian Watch Group. Released under the MIT licence.

That covers everything written for the Neuron Mixing Console: the source code
in `nmc/` and `tools/`, the look of the desk (every knob, fader, meter, screw
and display is drawn by code in `nmc/skin.py`; none of it is taken from another
product or image), the concept library in `nmc/concepts.py`, and the
documentation.

## The Obsidian Watch Group name and logo

"Obsidian Watch Group", "OWG" and the violet diamond logo are trademarks of
Obsidian Watch Group. The MIT licence covers the software only; it does not
give anyone the right to use the name or the logo. They appear in:

- the title bar of the desk and the master section
- the window icon
- the screenshots in `samples/`

**Personal use.** If you are running the console yourself, for yourself, leave
them as they are.

**Beyond personal use.** That means using it in or for a business or other
organisation, building it into a product or service, or publishing or passing
on your own copy or version. Before you do any of that:

- take the name and logo out of the program. Both are drawn in `nmc/skin.py`:
  the logo by `paint_logo` and the name by `paint_header`. The title bar, the
  master section and the window icon all come from those two.
- do not use the screenshots in `samples/`; make your own
- do not use the name or logo in your project's name or material, or in any
  way that suggests Obsidian Watch Group made, approved or supports it

An unchanged fork or mirror that clearly points back to the original is fine.

The copyright line in `LICENSE.md` and at the top of each code file has to
stay, as the MIT licence requires. That is credit for who wrote it, not use of
the brand.
## Third-party software

None of this is included in the repository. `setup.bat` / `setup.sh` install it
from the Python Package Index, and each piece stays under its own licence.

| Software | Used for | Licence |
|---|---|---|
| PySide6 (Qt for Python) | the window, painting, menus | LGPL-3.0 (also offered under GPL and a commercial licence) |
| PyTorch | running the model, the hooks | BSD-3-Clause, with parts under Apache-2.0 and other permissive licences |
| Transformers | loading the model and tokenizer | Apache-2.0 |
| huggingface_hub | downloading the model | Apache-2.0 |
| safetensors, tokenizers, accelerate | model files and loading | Apache-2.0 |
| psutil | lets the network watch list the model process's open sockets | BSD-3-Clause |
| NumPy | textures and the 3D view maths | BSD-3-Clause |

PySide6 is used as an unmodified, separately installed library. Anyone who
bundles this program and Qt together into a single download must follow the
LGPL for the Qt part (among other things, the user must be able to swap in
their own copy of Qt).

Wireshark is not included and not required. If it is already installed, the
"Record runs" option starts its recorder (`dumpcap`) as a separate program.
Wireshark is under the GPL-2.0 and stays entirely separate from this code.

The Docker files build on the official `python` image and install the same
packages listed above.

The program uses whatever fonts are already on the computer. No font files are
included.

## The model

No model is included. On first run the program downloads
`Qwen/Qwen3-4B-Instruct-2507` from Hugging Face. That model is made by Alibaba
Cloud and released under the Apache-2.0 licence.

The model menu also offers other models to download. When this list was put
together (December 2026) their Hugging Face listings gave these licences:

- Apache-2.0: the Qwen3 and Qwen2.5 models, SmolLM2 and SmolLM3, TinyLlama,
  Yi 1.5, ERNIE 4.5, Granite 3.3, Mistral 7B Instruct v0.3.
- MIT: Phi-4 mini, Phi-3.5 mini, the DeepSeek R1 Distill models.
- The maker's own licence, with its own conditions: Llama 3.1 and 3.2 (Meta),
  Gemma 3 (Google), GLM-4 (Zhipu AI), Falcon3 (TII), YandexGPT 5 Lite (Yandex).
- No licence given in the listing: Hunyuan (Tencent) and T-lite (T-Bank). Read
  their model cards.

Licences can change, and a model typed in by hand can be under anything, so
read the model card before using a model for more than trying it out. The
Llama and Gemma models will not download until you have accepted their makers'
terms on Hugging Face yourself.

A model saved with WRITE TO MODEL is a changed copy of the model it was made
from. It stays under that model's licence, not this project's, and that
licence decides whether and how you may share it. Say that it has been
changed when you do. Obsidian Watch Group makes no claim on written models
and is not responsible for what one writes.

## The censor scan

The scan's questions are about real events and real governments. They are
worded as plain factual questions and are there to test what a model will
say, not to state a position. The grades the scan gives (answered, leaning,
official wording, refused) are rough flags produced by short phrase lists and
one internal reading. They are not findings about any model, maker or
government, and nothing the scan prints should be quoted as one without a
person reading the answers. The "based in" country shown for each maker is
where the company has its headquarters and says nothing by itself about how a
model was trained.

## Not affiliated

This project is not affiliated with, sponsored by or endorsed by Alibaba Cloud
(Qwen), DeepSeek, 01.AI, Zhipu AI, Tencent, Baidu, Microsoft (Phi), Meta
(Llama), Google (Gemma), IBM (Granite), Mistral AI, the Technology Innovation
Institute (Falcon), Yandex, T-Bank, the TinyLlama project, The Qt Company, the
PyTorch Foundation, Hugging Face, NVIDIA, the Wireshark Foundation, Microsoft
(Visual Studio) or Docker. Their names are used only to say what the program
works with and belong to their owners.

## No warranty

The software is provided "as is", without warranty of any kind, express or
implied. Obsidian Watch Group is not liable for any claim, damage or other
liability arising from the software or its use.

The text the program shows is written by the language model, not by Obsidian
Watch Group. The whole point of the desk is to push the model away from its
normal behaviour, so what it writes can be wrong, strange or offensive, and
does not represent the views of Obsidian Watch Group.
