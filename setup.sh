#!/usr/bin/env bash
# one-time setup on Linux: makes .venv and installs everything into it
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
#NVIDIA card: CUDA build. For CPU-only or AMD, drop the --index-url part.
.venv/bin/python -m pip install torch --index-url https://download.pytorch.org/whl/cu130
.venv/bin/python -m pip install -r requirements.txt
echo
echo "Done. Start the console with ./run.sh"
