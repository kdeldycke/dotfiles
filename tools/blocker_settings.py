#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Refresh the public uBlock settings kept here from a fresh export.

Change lists or settings in the extension, export them, then run:

    uv run --script tools/blocker_settings.py EXPORT

An export of uBlock Origin (Tor Browser) updates
``ublock-origin-settings.json``. An export of uBlock Origin Lite (Safari)
updates ``ublock-origin-lite-settings.json``.

The exports name sites I browse, so only lists and global settings reach the
public copy. The custom filters of the uBlock Origin Lite copy stay as they
are, because those of an export can come from the element picker.
"""

from __future__ import annotations

import ipaddress
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
UBO = ROOT / "ublock-origin-settings.json"
UBOL = ROOT / "ublock-origin-lite-settings.json"
OWN_RULES = ROOT / "youtube-related-videos.txt"
"""A list uBlock Origin Lite cannot subscribe to, so its settings hold a copy."""

PROCEDURAL = re.compile(
    r":(has-text|matches-(attr|css|media|path|prop)|min-text-length|others|remove"
    r"|style|upward|watch-attr|xpath)\("
)
"""Operators that uBlock Origin Lite stores compiled, not as written."""

BROWSER_PAGES = re.compile(r"[a-z][a-z-]*-scheme|all-urls")
"""Entries of a trusted-site or filtering-mode list that name no site."""

EVERY_SITE = {"*", "behind-the-scene"}
"""Values of a rule column that name no site."""

LINE_WIDTH = 80
"""Biome's default, which decides when an array fits on one line."""


def public_url(url: str) -> bool:
    """Tell whether anyone can fetch this list: HTTPS on a public host name."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or "." not in host:
        return False
    if host.endswith((".home", ".internal", ".lan", ".local")):
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return True
    return False


def global_rules(text: str, columns: tuple[int, ...]) -> str:
    """Keep the rules whose site columns name no site."""
    return "".join(
        f"{rule}\n"
        for rule in text.splitlines()
        if rule.strip() and all(rule.split()[i] in EVERY_SITE for i in columns)
    )


def public_ubo(export: dict) -> dict:
    """The public part of a uBlock Origin backup."""
    settings = export["userSettings"]
    imported = [url for url in settings.get("importedLists", []) if public_url(url)]
    public_settings: dict[str, object] = {
        k: v for k, v in settings.items() if isinstance(v, (bool, int))
    }
    public_settings["externalLists"] = "\n".join(imported)
    public_settings["importedLists"] = imported
    return {
        "timeStamp": export["timeStamp"],
        "version": export["version"],
        "userSettings": dict(sorted(public_settings.items())),
        "selectedFilterLists": [
            name
            for name in export["selectedFilterLists"]
            if "://" not in name or public_url(name)
        ],
        "hiddenSettings": {
            k: v
            for k, v in export.get("hiddenSettings", {}).items()
            if isinstance(v, (bool, int))
        },
        "whitelist": [
            w for w in export.get("whitelist", []) if BROWSER_PAGES.fullmatch(w)
        ],
        "dynamicFilteringString": global_rules(
            export.get("dynamicFilteringString", ""), (0, 1)
        ),
        "urlFilteringString": "",
        "hostnameSwitchesString": global_rules(
            export.get("hostnameSwitchesString", ""), (1,)
        ),
        "userFilters": "",
    }


def with_own_rules(custom_filters: list) -> list:
    """Add the rules of ``OWN_RULES`` to uBlock Origin Lite's custom filters."""
    by_host = {host: set(selectors) for host, selectors in custom_filters}
    for line in OWN_RULES.read_text(encoding="UTF-8").splitlines():
        if not line or line.startswith("!"):
            continue
        host, selector = line.split("##", 1)
        if PROCEDURAL.search(selector):
            sys.exit(f"{OWN_RULES.name}: not a plain CSS selector: {line}")
        by_host.setdefault(host, set()).add(selector)
    return [[host, sorted(selectors)] for host, selectors in sorted(by_host.items())]


def public_ubol(export: dict, current: dict) -> dict:
    """The public part of a uBlock Origin Lite export.

    A ``-`` entry turns off a list that one device enables by default, so the
    entries of the current copy stay unless the export turns that list on.
    """
    rulesets = export.get("rulesets", [])
    added = {
        name[1:]
        for name in rulesets
        if name.startswith("+") and ("://" not in name or public_url(name[1:]))
    }
    removed = {
        name
        for name in [*current.get("rulesets", []), *rulesets]
        if name.startswith("-") and name[1:] not in added
    }
    public = {
        key: export[key]
        for key in (
            "version",
            "autoReload",
            "developerMode",
            "popupBlockMode",
            "showBlockedCount",
            "strictBlockMode",
        )
        if key in export
    }
    public["rulesets"] = [f"+{name}" for name in sorted(added)] + sorted(removed)
    public["filteringModes"] = {
        mode: [entry for entry in entries if BROWSER_PAGES.fullmatch(entry)]
        for mode, entries in export["filteringModes"].items()
    }
    public["customFilters"] = with_own_rules(current.get("customFilters", []))
    if "notice" in current:
        public["notice"] = current["notice"]
    return public


def to_json(value: object, depth: int = 0, used: int = 0) -> str:
    """Serialize like Biome: an array that fits stays on one line."""
    pad = "  " * (depth + 1)
    end = "  " * depth
    if isinstance(value, list) and value:
        flat = json.dumps(value, ensure_ascii=False)
        nested = any(isinstance(item, (dict, list)) for item in value)
        if not nested and used + len(flat) < LINE_WIDTH:
            return flat
        items = [pad + to_json(item, depth + 1, len(pad)) for item in value]
        return "[\n" + ",\n".join(items) + f"\n{end}]"
    if isinstance(value, dict) and value:
        items = []
        for key, item in value.items():
            prefix = f"{pad}{json.dumps(key)}: "
            items.append(prefix + to_json(item, depth + 1, len(prefix)))
        return "{\n" + ",\n".join(items) + f"\n{end}}}"
    return json.dumps(value, ensure_ascii=False)


def entries_count(settings: dict) -> int:
    """Count the entries of the lists that can name a site."""
    if "filteringModes" in settings:
        return sum(map(len, settings["filteringModes"].values()))
    rules: list[str] = []
    for key in (
        "dynamicFilteringString",
        "hostnameSwitchesString",
        "urlFilteringString",
        "userFilters",
    ):
        value = settings.get(key, "")
        rules += value if isinstance(value, list) else value.splitlines()
    return len(settings.get("whitelist", [])) + sum(
        1 for rule in rules if rule.strip() and not rule.startswith("!")
    )


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: blocker_settings.py EXPORT")
    export = json.loads(Path(sys.argv[1]).read_text(encoding="UTF-8"))
    if "selectedFilterLists" in export:
        target, public = UBO, public_ubo(export)
    elif "filteringModes" in export:
        current = json.loads(UBOL.read_text(encoding="UTF-8")) if UBOL.exists() else {}
        target, public = UBOL, public_ubol(export, current)
    else:
        sys.exit("not a uBlock Origin or uBlock Origin Lite export")
    target.write_text(to_json(public) + "\n", encoding="UTF-8", newline="\n")
    print(f"wrote {target}")
    print(f"per-site entries left out: {entries_count(export) - entries_count(public)}")


if __name__ == "__main__":
    main()
