#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Relock `uv.lock` the way the `sync-uv-lock` job of CI does.

A plain `uv lock` on this machine differs from the lock of CI in two ways:

- uv reads `~/.config/uv/uv.toml` and copies its `exclude-newer-package`
  entries into the lockfile, as an `[options.exclude-newer-package]` table that
  no CI run produces. The script points `XDG_CONFIG_HOME` at an empty directory
  for the `uv` call alone: `gh` reads its login through that variable too.
- A newer local uv raises the lock `revision` and writes tables that CI never
  writes. The script runs the uv release that CI pins: the `version` input of
  `astral-sh/setup-uv` in the reusable `autofix.yaml` of repomatic, at the tag
  the repository uses.

The empty configuration also drops the cooldown of the `uvx` call that installs
that uv. The script gives the window back to that call, from the `exclude-newer`
of `[tool.uv]`.

`uvx` writes under `~/.local/share/uv/tools`, which the Bash sandbox denies: the
script sets `UV_TOOL_DIR` to a scratch directory when the variable is not set.

Example:

    uv_relock.py --repo ~/code/orchard -- --upgrade-package apricot
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

AUTOFIX_WORKFLOW = ".github/workflows/autofix.yaml"
UPSTREAM = "kdeldycke/repomatic"

# The thin caller names the reusable workflow at a commit, with its tag in a comment.
CALLER_PATTERN = re.compile(
    rf"uses:\s*{re.escape(UPSTREAM)}/{re.escape(AUTOFIX_WORKFLOW)}"
    r"@(?P<ref>\S+)(?:\s*#\s*(?P<tag>v[\w.]+))?"
)

# The `version` input of each `astral-sh/setup-uv` step.
SETUP_UV_PATTERN = re.compile(
    r"astral-sh/setup-uv@[^\n]*\n\s*with:\s*\n\s*version:\s*[\"']?(?P<version>[0-9][\w.]*)"
)


def cooldown_window(repo: Path) -> str:
    """Return the `exclude-newer` of `[tool.uv]` in the `pyproject.toml` of `repo`.

    :raises SystemExit: The key is missing.
    """
    pyproject = tomllib.loads((repo / "pyproject.toml").read_text(encoding="UTF-8"))
    window = pyproject.get("tool", {}).get("uv", {}).get("exclude-newer")
    if not window:
        sys.exit(f"{repo / 'pyproject.toml'} sets no `[tool.uv] exclude-newer`.")
    return str(window)


def upstream_workflow(repo: Path, ref: str) -> str:
    """Return the reusable `autofix.yaml` of repomatic at `ref`.

    Reads the sibling `repomatic` checkout first, then the GitHub API.

    :raises SystemExit: Neither source has the file at that ref.
    """
    sibling = repo.parent / "repomatic"
    if sibling.is_dir():
        local = subprocess.run(
            ["git", "-C", str(sibling), "show", f"{ref}:{AUTOFIX_WORKFLOW}"],
            capture_output=True,
            text=True,
            encoding="UTF-8",
            check=False,
        )
        if local.returncode == 0:
            return local.stdout
    remote = subprocess.run(
        [
            "gh",
            "api",
            f"repos/{UPSTREAM}/contents/{AUTOFIX_WORKFLOW}?ref={ref}",
            "--header",
            "Accept: application/vnd.github.raw",
        ],
        capture_output=True,
        text=True,
        encoding="UTF-8",
        check=False,
    )
    if remote.returncode:
        sys.exit(
            f"Cannot read {AUTOFIX_WORKFLOW} of {UPSTREAM} at {ref}: {remote.stderr}"
        )
    return remote.stdout


def pinned_uv(repo: Path) -> tuple[str, str]:
    """Return the uv release that CI runs for `repo`, and where the pin was read.

    :raises SystemExit: The workflow is missing, or it pins no single release.
    """
    workflow = repo / AUTOFIX_WORKFLOW
    if not workflow.exists():
        sys.exit(f"{workflow} does not exist: the repository runs no `sync-uv-lock`.")
    text = workflow.read_text(encoding="UTF-8")
    source = str(workflow)
    caller = CALLER_PATTERN.search(text)
    if caller:
        ref = caller["tag"] or caller["ref"]
        text = upstream_workflow(repo, ref)
        source = f"{UPSTREAM}@{ref}"
    versions = {match["version"] for match in SETUP_UV_PATTERN.finditer(text)}
    if len(versions) != 1:
        found = ", ".join(sorted(versions)) or "none"
        sys.exit(f"{source} pins no single uv release: {found}.")
    return versions.pop(), source


def main() -> int:
    """Parse the command line and relock the repository."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path.cwd(),
        help="The repository to relock. Default: the current directory.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the command and run nothing.",
    )
    parser.add_argument(
        "lock_options",
        nargs="*",
        metavar="LOCK_OPTION",
        help="Options for `uv lock`, after a `--` separator.",
    )
    args = parser.parse_args()
    repo = args.repo.expanduser().resolve()
    window = cooldown_window(repo)
    version, source = pinned_uv(repo)
    command = [
        "uvx",
        "--exclude-newer",
        window,
        "--from",
        f"uv=={version}",
        "uv",
        "lock",
        *args.lock_options,
    ]
    print(f"uv {version}, pinned by {source}. Cooldown window: {window}.")
    print(
        f"With XDG_CONFIG_HOME on an empty directory: {shlex.join(command)}",
        flush=True,
    )
    if args.dry_run:
        return 0
    with tempfile.TemporaryDirectory(prefix="uv-relock-") as scratch:
        config_home = Path(scratch) / "config"
        config_home.mkdir()
        env = {**os.environ, "XDG_CONFIG_HOME": str(config_home)}
        env.setdefault("UV_TOOL_DIR", str(Path(scratch) / "uv-tools"))
        status = subprocess.run(command, cwd=repo, env=env, check=False).returncode
    if status:
        return status
    subprocess.run(
        ["git", "-C", str(repo), "diff", "--stat", "--", "uv.lock"], check=False
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
