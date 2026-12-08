#!/usr/bin/env python3
"""Render the Claude Code status line with starship.

`starship statusline claude-code` reads the session JSON on stdin, but only feeds it to
the `claude_model`, `claude_context` and `claude_cost` modules. Two gaps follow, and
this wrapper closes both.

The `directory` module never sees the JSON: starship resolves the path from `--path` and
`--logical-path`, and falls back to the working directory of the status line process.
That fallback shows the directory Claude Code was launched from, and it does not follow
a `cd` made during the session. So the wrapper reads `workspace.current_dir` and passes
it on both flags. `--path` drives git and read-only detection; `--logical-path` drives
what `directory` prints.

The rest of the JSON has no starship module at all. Rate limits, fast mode, the open
pull request, the session name and the worktree are all absent from the schema starship
parses. The wrapper exports each one as an environment variable, which an `env_var`
module in `~/.config/starship.toml` renders with the same styling as any native module.
An absent field leaves its variable unset, and `env_var` prints nothing for an unset
variable, so every one of these segments hides itself.

The rate limit windows describe the subscription alone. Once they read as spent and
usage credits take over, the figure that matters never reaches the session JSON: this
reads it from the usage answer Claude Code caches in its own state file instead, and
replaces the spent-window segment with the credit spend.

A native rate limit module is proposed upstream in
[starship/starship#7442](https://github.com/starship/starship/pull/7442), which answers
the request [starship/starship#7441](https://github.com/starship/starship/issues/7441).
Drop the `CC_RATE_*` variables here, and their `env_var` blocks in `starship.toml`, once
it lands.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

STARSHIP_COMMAND = ["starship", "statusline", "claude-code"]

PR_REVIEW_GLYPHS = {
    "approved": "✓",
    "changes_requested": "✗",
    "pending": "·",
    "draft": "○",
}
"""Review state of the open pull request, as a single trailing glyph.

An `env_var` module carries one style, so it cannot colour by state the way
`claude_context` colours by threshold. A glyph inside the value says the same thing in
one column.
"""

RATE_LIMIT_TIERS = ((80.0, "CRIT"), (50.0, "WARN"), (0.0, "OK"))
"""Severity tiers for rate limit usage, highest first.

Each tier has its own `CC_RATE_{tier}` variable and its own `env_var` block, and the
wrapper sets exactly one. That reproduces the threshold colouring `claude_context` gets
natively.
"""

RATE_LIMIT_RESET_TIER = 50.0
"""Usage percentage above which the reset countdown is worth its width on the row.

Below it the window is not the constraint, and the countdown is noise.
"""

RATE_LIMIT_EXHAUSTED = 100.0
"""Usage percentage at which the subscription windows are spent and credits take over."""

USAGE_STATE_PATH = Path("~/.claude.json").expanduser()
"""Claude Code's persisted state, which caches the usage endpoint's answer.

The session JSON stops at the subscription windows: the credit figures the endpoint
also returns never reach it, and no other surface the wrapper can read names them.
Claude Code persists the whole answer here under `cachedUsageUtilization`, written by
its own usage fetches. The credits figure is therefore as fresh as the last fetch
Claude Code made: the `/usage` panel, or the read it makes at the subscription wall.
"""

USAGE_CACHE_MAX_AGE = 3600.0
"""Seconds to trust the cached usage answer, the same freshness rule Claude Code applies."""

CURRENCY_SYMBOLS = {"EUR": "€", "GBP": "£", "USD": "$"}
"""Currencies the usage endpoint reports, as the symbols the row renders.

An unlisted currency falls back to its ISO code and a space, so the figure stays
readable even when no symbol exists for it.
"""

WIDTH_MARGIN = 5
"""Columns held back from `COLUMNS` before handing the width to `$fill`.

Claude Code reports the full terminal width but draws the status line in a narrower box,
and gives no way to ask how much narrower. A row padded to exactly `COLUMNS` overruns it
and is truncated with an ellipsis, which eats the cost at the far right.

The figure is calibrated against a real terminal, not derived: at `COLUMNS` the cost
lost four characters, and at `COLUMNS - 2` it still lost two. starship's own padding is
not the culprit, since measuring a rendered row confirms it lands exactly on the width
it was given, emoji counted as two columns. Raise this if a segment is still clipped;
lower it if blank space opens between the last block and the right edge.
"""

WIDTH_BUDGET = ((120, ("CC_PR", "CC_WORKTREE")), (100, ("CC_FLAGS",)))
"""Variables to drop below each terminal width, widest threshold first.

The blocks starship draws from its own modules cannot be dropped from here, and no
config trick reaches them either: a conditional group renders when any variable inside
it is non-empty, so an `env_var` gate cannot suppress a module that has content of its
own, and `format = ''` on the gate takes the variable out of the group entirely. So the
row has a floor of roughly 90 columns with a git branch and a dirty worktree in it. Past
that floor Claude Code wraps the row rather than truncating it, which costs a whole
terminal line to show the same information worse. Shedding the segments that keep
longest is the cheaper trade: an open pull request and a worktree name change on the
order of days, while the context gauge and the cost move every turn.
"""

DUMP_VARIABLE = "CC_DUMP_PAYLOAD"
"""Environment variable naming a file every received payload is appended to.

A debugging seam: what the callers send is documented nowhere, so a session can record
it as one JSON line per render. Point it at a file to record, reproduce the state in
question, then unset it, because nothing else cleans the file up.
"""


def session_directory(session: dict) -> str | None:
    """Return the directory the session currently works in."""
    workspace = session.get("workspace") or {}
    directory = workspace.get("current_dir") or session.get("cwd")
    return str(directory) if directory else None


def caller_option(argv: list[str], flag: str) -> str | None:
    """Return the value the caller passed for `flag`, in either form clap accepts."""
    for index, argument in enumerate(argv):
        if argument == flag and index + 1 < len(argv):
            return argv[index + 1]
        if argument.startswith(f"{flag}="):
            return argument.split("=", 1)[1]
    return None


def caller_terminal_width(argv: list[str]) -> int | None:
    """Return the width the caller passed as `--terminal-width`, if it passed one.

    A caller that states the width knows it exactly and has already accounted for its
    own frame, so `WIDTH_MARGIN` must not be subtracted again: pi hands its footer
    component the real usable width, where Claude Code only reports the terminal and
    hides the box.
    """
    value = caller_option(argv, "--terminal-width")
    return int(value) if value and value.isdigit() else None


def terminal_width() -> int | None:
    """Return the terminal width Claude Code reports, for `fill` to pad against.

    Claude Code captures the script's output rather than attaching it to the terminal,
    so the width arrives in `COLUMNS` and cannot be read from the file descriptor.
    Without it starship assumes 80 columns and `fill` pads to the wrong place.
    """
    columns = os.environ.get("COLUMNS", "")
    if not columns.isdigit():
        return None
    usable = int(columns) - WIDTH_MARGIN
    return usable if usable > 0 else None


def format_countdown(epoch: float) -> str | None:
    """Render seconds until `epoch` as a compact `1h05m` or `43m`."""
    remaining = int(epoch - time.time())
    if remaining <= 0:
        return None
    hours, minutes = divmod(remaining // 60, 60)
    return f"{hours}h{minutes:02d}m" if hours else f"{minutes}m"


def format_usage_credits() -> str | None:
    """Return the credit spend, as `$4.32` or `$4.32/$10.00` when a monthly cap is set.

    Read from the cached usage answer in `USAGE_STATE_PATH`, and only while Claude Code
    would trust that cache too. `used_credits` counts minor units of `currency`, scaled
    by `decimal_places`, and the same figure is mirrored under `spend.used` when
    `extra_usage` is absent. A zero spend renders only with credits enabled, so an
    account without them keeps the spent-window segment rather than a null `$0.00`.
    """
    try:
        state = json.loads(USAGE_STATE_PATH.read_text(encoding="UTF-8"))
    except (OSError, ValueError):
        return None
    cached = state.get("cachedUsageUtilization") or {}
    fetched_at = cached.get("fetchedAtMs")
    if not isinstance(fetched_at, (int, float)):
        return None
    if fetched_at / 1000 < time.time() - USAGE_CACHE_MAX_AGE:
        return None
    utilization = cached.get("utilization") or {}
    extra = utilization.get("extra_usage") or {}
    spend = (utilization.get("spend") or {}).get("used") or {}
    used = extra.get("used_credits")
    places = extra.get("decimal_places")
    if not isinstance(used, (int, float)):
        used = spend.get("amount_minor")
        places = spend.get("exponent")
    if not isinstance(used, (int, float)) or used < 0:
        return None
    if not used and extra.get("is_enabled") is not True:
        return None
    divisor = 10 ** int(places) if isinstance(places, (int, float)) else 100
    currency = str(extra.get("currency") or spend.get("currency") or "USD").upper()
    symbol = CURRENCY_SYMBOLS.get(currency, f"{currency} ")
    value = f"{symbol}{used / divisor:.2f}"
    limit = extra.get("monthly_limit")
    if isinstance(limit, (int, float)):
        value += f"/{symbol}{limit / divisor:.2f}"
    return value


def format_rate_limits(session: dict) -> tuple[str, str] | None:
    """Return the `CC_RATE_*` or `CC_CREDITS` variable and value for the session's limits.

    Only the busier of the two windows is reported, and neither is named: the glyph
    says a time quota, the countdown says when it clears, and a label like `7d` cost
    three columns to say which window was about to stop the work rather than how
    close it was. The variable name carries its severity, which is what colours the
    segment. A window that reads as spent hands the segment over to the credit spend,
    which is what limits the work from that point on.
    """
    limits = session.get("rate_limits") or {}
    windows = []
    for key in ("five_hour", "seven_day"):
        window = limits.get(key) or {}
        used = window.get("used_percentage")
        if isinstance(used, (int, float)):
            windows.append((used, window.get("resets_at")))
    if not windows:
        return None

    # Keyed on the percentage alone. Comparing the tuples would fall through to
    # `resets_at`, where a present timestamp against a missing one raises TypeError.
    # `max` returns the first of equal values, so a tie reports the five-hour window:
    # at the same percentage it fills from the same usage over a shorter span, and so
    # runs out first.
    used, resets_at = max(windows, key=lambda window: window[0])
    if used >= RATE_LIMIT_EXHAUSTED:
        # The windows are spent, so their countdown no longer names what stops the
        # work. The credit spend does, when it is known.
        credits = format_usage_credits()
        if credits:
            return "CC_CREDITS", credits
    value = f"{used:.0f}%"
    if used >= RATE_LIMIT_RESET_TIER and isinstance(resets_at, (int, float)):
        countdown = format_countdown(resets_at)
        if countdown:
            value += f"·{countdown}"
    tier = next(name for threshold, name in RATE_LIMIT_TIERS if used >= threshold)
    return f"CC_RATE_{tier}", value


def format_pull_request(session: dict) -> str | None:
    """Return the open pull request as `#1234 ✓`, or `!1234 ✓` on GitLab."""
    pull_request = session.get("pr") or {}
    number = pull_request.get("number")
    if number is None:
        return None
    prefix = "!" if pull_request.get("kind") == "mr" else "#"
    glyph = PR_REVIEW_GLYPHS.get(pull_request.get("review_state") or "")
    return f"{prefix}{number} {glyph}" if glyph else f"{prefix}{number}"


def format_flags(session: dict) -> str | None:
    """Return a bolt when fast mode is on.

    `thinking.enabled` is deliberately not reported. It is on in every ordinary session,
    so it would cost a column permanently to say nothing.
    """
    return "⚡" if session.get("fast_mode") else None


def format_session_name(session: dict) -> str | None:
    """Return the session name as the caller sent it.

    A name comes from `--name`, from `/rename`, or from the title `session-title.py`
    generates, so nothing bounds its length. Only the caller measures the rendered row,
    so fitting the name is its job: pi cuts the tail to an ellipsis, see `nextFit` in
    `.pi/agent/extensions/starship-row.ts`.
    """
    name = session.get("session_name")
    return str(name) if name else None


def format_worktree(session: dict) -> str | None:
    """Return the worktree name the session sits in.

    `worktree.name` is set only for a Claude Code worktree session;
    `workspace.git_worktree` covers any linked worktree, including one made by hand with
    `git worktree add`.
    """
    worktree = session.get("worktree") or {}
    workspace = session.get("workspace") or {}
    name = worktree.get("name") or workspace.get("git_worktree")
    return str(name) if name else None


def build_environment(session: dict, width: int | None) -> dict[str, str]:
    """Map the session JSON onto the `CC_*` variables the `env_var` modules read."""
    environment = {
        "CC_SESSION": format_session_name(session),
        "CC_WORKTREE": format_worktree(session),
        "CC_PR": format_pull_request(session),
        "CC_FLAGS": format_flags(session),
    }
    rate_limits = format_rate_limits(session)
    if rate_limits:
        variable, value = rate_limits
        environment[variable] = value

    if width is not None:
        for threshold, dropped in WIDTH_BUDGET:
            if width < threshold:
                environment.update(dict.fromkeys(dropped, None))
    return {name: value for name, value in environment.items() if value}


def main() -> int:
    payload = sys.stdin.buffer.read()
    dump_path = os.environ.get(DUMP_VARIABLE)
    if dump_path:
        # One JSON line per render, to capture what the caller actually sends.
        with open(dump_path, "ab") as dump:
            dump.write(payload + b"\n")
    # Own arguments pass straight through to starship, which is how a second agent
    # selects its own profile: `statusline.py --profile pi`. Everything else here is
    # agent-agnostic, so the pi extension reuses this mapping rather than reimplementing
    # it in TypeScript, and any field with no Claude Code equivalent reaches starship as
    # an environment variable the caller sets, since this process forwards its whole
    # environment.
    command = [*STARSHIP_COMMAND, *sys.argv[1:]]
    environment = os.environ.copy()
    supplied = caller_terminal_width(sys.argv[1:])
    width = terminal_width() if supplied is None else supplied

    try:
        session = json.loads(payload)
    except json.JSONDecodeError:
        session = None
    if isinstance(session, dict):
        directory = session_directory(session)
        if directory:
            command += ["--path", directory]
            # A caller that passes its own logical path decides what `directory`
            # prints, like pi shortening it to make room. starship rejects the flag
            # given twice.
            if caller_option(sys.argv[1:], "--logical-path") is None:
                command += ["--logical-path", directory]
        environment.update(build_environment(session, width))

    if width and supplied is None:
        command += ["--terminal-width", str(width)]

    # `add_newline` defaults to true and applies to a profile as much as to the prompt,
    # so starship opens the render with a blank line. In a shell that is the gap before
    # each prompt; in the status line it is a wasted terminal row. Only stdout is
    # captured, so starship's own warnings still reach `claude --debug`.
    render = subprocess.run(
        command, input=payload, env=environment, stdout=subprocess.PIPE, check=False
    )
    sys.stdout.buffer.write(render.stdout.lstrip(b"\r\n"))
    return render.returncode


if __name__ == "__main__":
    sys.exit(main())
