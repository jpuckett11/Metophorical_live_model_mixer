@echo off
rem starts the Neuron Mixing Console. Optional argument: a Hugging Face mdl id.
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" -m nmc %*
