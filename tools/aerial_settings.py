#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Apply the Aerial settings and make Aerial the wallpaper and screen saver.

The settings come from ``assets/aerial-settings.json``. Aerial 4 keeps them in
JSON files under ``/Users/Shared/Aerial``, which no ``defaults`` key reaches. Each
declared key replaces the file's value, and the keys Aerial writes on its own,
like its caches and the location of the Mac, stay. Aerial must not run, since it
writes its settings back.

macOS keeps the wallpaper choice in a property list of its own, whose format it
may change with a release. An unknown layout is left alone.
"""

from __future__ import annotations

import json
import plistlib
import subprocess
from datetime import UTC, datetime
from pathlib import Path

SETTINGS = Path(__file__).resolve().parent.parent / "assets" / "aerial-settings.json"
AERIAL = Path("/Users/Shared/Aerial")
EXTENSION = "com.glouel.Aerial-App.Aerial4WallpaperExtension"
WALLPAPER_STORE = (
    Path.home() / "Library/Application Support/com.apple.wallpaper/Store/Index.plist"
)
SCOPES = ("AllSpacesAndDisplays", "SystemDefault")


def merge(current: object, wanted: object) -> object:
    """Lay ``wanted`` over ``current``: dictionaries merge, other values replace."""
    if isinstance(current, dict) and isinstance(wanted, dict):
        return current | {k: merge(current.get(k), v) for k, v in wanted.items()}
    return wanted


def choose_aerial() -> None:
    """Make Aerial the wallpaper and screen saver of every display and space."""
    registered = subprocess.run(
        ["pluginkit", "-m", "-i", EXTENSION],
        capture_output=True,
        encoding="UTF-8",
        check=False,
    ).stdout
    if EXTENSION not in registered or not WALLPAPER_STORE.exists():
        print("Aerial's wallpaper extension is not ready: open Aerial once, then rerun")
        return
    store = plistlib.loads(WALLPAPER_STORE.read_bytes())
    if not all(scope in store for scope in SCOPES):
        print(f"unknown layout, left alone: {WALLPAPER_STORE}")
        return
    now = datetime.now(UTC).replace(tzinfo=None)
    choice = {
        "LastSet": now,
        "LastUse": now,
        "Content": {
            "Choices": [
                {"Configuration": b"aerial", "Files": [], "Provider": EXTENSION}
            ],
            "EncodedOptionValues": "$null",
            "Shuffle": "$null",
        },
    }
    for scope in SCOPES:
        store[scope] = {"Desktop": choice, "Idle": choice, "Type": "individual"}
    # Choices of single displays and spaces would override the two above.
    store["Displays"] = {}
    store["Spaces"] = {}
    WALLPAPER_STORE.write_bytes(plistlib.dumps(store, fmt=plistlib.FMT_BINARY))
    # The agent reads the file when it starts, and launchd starts it again.
    subprocess.run(["killall", "WallpaperAgent"], capture_output=True, check=False)
    print("chose Aerial as wallpaper and screen saver")


def main() -> None:
    AERIAL.mkdir(parents=True, exist_ok=True)
    for name, wanted in json.loads(SETTINGS.read_text(encoding="UTF-8")).items():
        path = AERIAL / name
        current = json.loads(path.read_text(encoding="UTF-8")) if path.exists() else {}
        path.write_text(
            json.dumps(merge(current, wanted), indent=2) + "\n",
            encoding="UTF-8",
            newline="\n",
        )
        print(f"applied {path}")
    choose_aerial()


if __name__ == "__main__":
    main()
