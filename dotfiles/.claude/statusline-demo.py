#!/usr/bin/env -S uv run --script
# /// script
# dependencies = []
# ///
"""Render the Claude Code status line in every state it can be in.

Run with `uv run --script statusline-demo.py`. Each case pins the two inputs the
row reads: the rate-limit windows of the session JSON, and the usage answer Claude
Code caches in `~/.claude.json`. The wrapper then renders through the real starship
configuration, in a scratch home the cases rewrite per case, so glyphs and colours
are the live ones and no real state file is touched.

The cases walk the three subscription tiers, the handover to the usage-credit spend
once a window reads as spent, and every fallback: a cached usage answer older than
Claude Code trusts, credits disabled, no cached answer at all, and the payload shape
a pi session sends, which carries no windows at all.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

STATUSLINE = Path(__file__).resolve().parent / "statusline.py"
"""The wrapper this demo renders through, the same file Claude Code invokes."""

STARSHIP_CONFIG = Path(__file__).resolve().parents[1] / ".config" / "starship.toml"
"""The row's real configuration, reached directly because the cases override HOME."""

REPO = Path(__file__).resolve().parents[1]
"""The directory the simulated session works in, so the git segment has content."""

TERMINAL_WIDTH = 110
"""Columns to render at: wide enough that no segment gets shed for width."""

HOURS = 3600.0
"""Seconds per hour, spelled out for the reset times the cases set."""

DAYS = 24.0 * HOURS
"""Seconds per day, for the weekly resets the cases set."""


def credit_cache(
    used_minor: int,
    monthly_limit: int | None = None,
    currency: str = "USD",
    age: float = 0.0,
    enabled: bool = True,
) -> dict:
    """Build the `cachedUsageUtilization` the usage endpoint answer persists as.

    `used_minor` counts minor units, as `used_credits` does: 9426 at two decimal
    places is `$94.26`. `age` seconds backdate the fetch, to render a cache Claude
    Code would no longer trust.
    """
    return {
        "fetchedAtMs": (time.time() - age) * 1000,
        "utilization": {
            "extra_usage": {
                "is_enabled": enabled,
                "monthly_limit": monthly_limit,
                "used_credits": used_minor,
                "currency": currency,
                "decimal_places": 2,
            },
            "spend": {
                "used": {
                    "amount_minor": used_minor,
                    "currency": currency,
                    "exponent": 2,
                }
            },
        },
    }


def window(used: float, resets_in: float) -> dict:
    """Build one rate-limit window as the session JSON carries it."""
    return {"used_percentage": used, "resets_at": time.time() + resets_in}


# One minute of slack on every reset, so a case set to render as `2h05m` does not
# lose the minute between the table below and the render itself.
CASES = [
    (
        "Five-hour window is the busier one: the OK tier, no countdown.",
        {"five_hour": window(47, 59 * 60), "seven_day": window(41, 4 * DAYS)},
        None,
    ),
    (
        "Weekly window past half: the WARN tier, the countdown appears.",
        {"seven_day": window(65, 2 * HOURS + 6 * 60)},
        None,
    ),
    (
        "Weekly window nearly spent: the CRIT tier.",
        {"seven_day": window(96, 18 * HOURS + 11 * 60)},
        None,
    ),
    (
        "Weekly window spent, credits paying: the segment hands over.",
        {"seven_day": window(100, 18 * HOURS + 11 * 60)},
        credit_cache(9426),
    ),
    (
        "Window spent, a monthly credit cap is set: spend over cap.",
        {"seven_day": window(100, 18 * HOURS + 11 * 60)},
        credit_cache(3000, monthly_limit=10000),
    ),
    (
        "Window spent, credits in another currency.",
        {"seven_day": window(100, 18 * HOURS + 11 * 60)},
        credit_cache(12040, currency="EUR"),
    ),
    (
        "Five-hour window spent, weekly window fine: either window hands over.",
        {
            "five_hour": window(100, 2 * HOURS + 6 * 60),
            "seven_day": window(40, 3 * DAYS),
        },
        credit_cache(1234),
    ),
    (
        "Window spent, but the cached answer is two hours old: falls back.",
        {"seven_day": window(100, 18 * HOURS + 11 * 60)},
        credit_cache(9426, age=2 * HOURS),
    ),
    (
        "Window spent, credits disabled and nothing spent: falls back.",
        {"seven_day": window(100, 18 * HOURS + 11 * 60)},
        credit_cache(0, enabled=False),
    ),
    (
        "Window spent, no cached answer at all: falls back.",
        {"seven_day": window(100, 18 * HOURS + 11 * 60)},
        None,
    ),
    (
        "No rate limits in the payload, the shape a pi session sends: segment absent.",
        None,
        None,
    ),
]


def render(limits: dict | None, usage: dict | None, home: Path) -> str:
    """Render one case through the real wrapper and starship configuration."""
    home.joinpath(".claude.json").write_text(
        json.dumps({"cachedUsageUtilization": usage}), encoding="UTF-8"
    )
    payload = {
        "model": {"id": "claude-opus-4-5", "display_name": "Opus 5"},
        "workspace": {"current_dir": str(REPO)},
        "rate_limits": limits,
        "cost": {"total_cost_usd": 0.42},
        "context_window": {"used_percentage": 35},
    }
    environment = {
        name: value for name, value in os.environ.items() if name != "VIRTUAL_ENV"
    }
    environment.update(
        COLUMNS=str(TERMINAL_WIDTH),
        HOME=str(home),
        STARSHIP_CONFIG=str(STARSHIP_CONFIG),
    )
    result = subprocess.run(
        ["python3", str(STATUSLINE)],
        input=json.dumps(payload).encode("UTF-8"),
        env=environment,
        stdout=subprocess.PIPE,
        check=True,
    )
    return result.stdout.decode("UTF-8").rstrip("\n")


def main() -> None:
    """Print the row each case renders, one labelled block per case."""
    with tempfile.TemporaryDirectory(prefix="statusline-demo-") as scratch:
        home = Path(scratch)
        for number, (description, limits, usage) in enumerate(CASES, 1):
            print(f"{number}. {description}")
            print(render(limits, usage, home))
            print()


if __name__ == "__main__":
    main()
