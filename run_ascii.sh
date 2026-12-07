#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python_bin="$script_dir/../work/venv/bin/python"

# Reuse the installed environment in this workspace. If this folder is moved,
# create a local environment on its first run.
if [[ ! -x "$python_bin" ]] || ! "$python_bin" -c 'import pygame, numpy, PIL' >/dev/null 2>&1; then
    python_bin="$script_dir/.ascii-env/bin/python"
    if [[ ! -x "$python_bin" ]]; then
        python3 -m venv "$script_dir/.ascii-env"
    fi
    if ! "$python_bin" -c 'import pygame, numpy, PIL' >/dev/null 2>&1; then
        "$python_bin" -m pip install -r "$script_dir/requirements.txt"
    fi
fi

exec "$python_bin" "$script_dir/ascii_engine.py" --fullscreen --zoom 1.5 "$@"
