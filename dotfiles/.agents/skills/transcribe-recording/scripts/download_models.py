#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["mlx-audio==0.6.9"]
# ///
"""Download speech models into the Hugging Face cache, one after the other.

Run it with `uv run --script`, outside the Bash sandbox, with the repository names as
arguments. The cache (`~/.cache/huggingface/hub`) is outside the sandbox, and the
loader module imports MLX.

A gated repository, like Cohere Transcribe, needs its licence accepted on Hugging Face
and the token that `uvx --from huggingface_hub hf auth login` saves.
"""

from __future__ import annotations

import sys
import time

from mlx_audio.utils import get_model_path

for repo in sys.argv[1:]:
    start = time.perf_counter()
    try:
        path = get_model_path(repo)
    except Exception as error:  # noqa: BLE001
        print(f"FAILED {repo}: {type(error).__name__}: {error}", flush=True)
        continue
    print(f"READY {repo} in {time.perf_counter() - start:.0f} s at {path}", flush=True)
