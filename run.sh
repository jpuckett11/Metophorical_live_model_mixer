#!/usr/bin/env bash
# starts the Neuron Mixing Console. Optional argument: a Hugging Face mdl id
cd "$(dirname "$0")"
exec .venv/bin/python -m nmc "$@"
