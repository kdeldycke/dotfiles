#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Give the Claude plugin of this repository the date and the hash of its newest change.

Claude Desktop installs the plugin from this repository on GitHub, and the page of
the plugin shows its version. A version like `2026.11.6+1a2b3c4` names the commit
`1a2b3c4` of 6 November 2026, so that page shows how old the installed copy is. The
archive of the `private-skills` repository has the same form.

The version names the newest commit that changes the plugin: a file of a skill folder
that the manifest lists, or the manifest apart from its `version`. A commit cannot
hold its own hash, so a later commit carries the string. That commit changes only the
two `version` strings, so it does not move the version.

Month and day have no leading zero, which keeps the string valid semver.

Without an option, the script prints the version and exits 1 when a file holds another
one. With `--write`, it puts the version in both files.

Example:

    plugin_version.py --write
"""

from __future__ import annotations

import argparse
import json
import posixpath
import subprocess
import sys
from pathlib import Path

# How many characters of the commit hash the version holds.
HASH_LENGTH = 7

# The plugin manifest. Its `skills` roster names the folders that the plugin holds.
MANIFEST = ".claude-plugin/plugin.json"

# The catalog. Its entry for the plugin repeats the version of the manifest.
MARKETPLACE = ".claude-plugin/marketplace.json"


def git(repo: Path, *args: str) -> str | None:
    """Run a Git command in `repo`.

    :return: Its output, or `None` when the command fails.
    """
    result = subprocess.run(
        ("git", "-C", str(repo), *args),
        capture_output=True,
        check=False,
        text=True,
        encoding="UTF-8",
    )
    return None if result.returncode else result.stdout


def roster(manifest: dict) -> list[str]:
    """Return the skill folders that `manifest` lists, relative to the repository."""
    skills = manifest.get("skills", [])
    if isinstance(skills, str):
        skills = [skills]
    return sorted(posixpath.normpath(path) for path in skills)


def plugin_content(repo: Path, rev: str) -> tuple[dict, str] | None:
    """Return what the plugin holds at `rev`, or `None` when `rev` has no manifest.

    The content is the manifest without its `version`, and the tree of each skill
    folder that the manifest lists. Two revisions with the same content hold the same
    plugin.
    """
    text = git(repo, "show", f"{rev}:{MANIFEST}")
    if text is None:
        return None
    try:
        manifest = json.loads(text)
    except json.JSONDecodeError as error:
        sys.exit(f"{MANIFEST} at {rev} is not valid JSON: {error}")
    manifest.pop("version", None)
    folders = roster(manifest)
    trees = git(repo, "ls-tree", rev, "--", *folders) if folders else ""
    return manifest, trees or ""


def newest_change(repo: Path) -> str:
    """Return the newest commit of the current branch that changes the plugin.

    Every commit after that one holds the same plugin as `HEAD`, so it holds the same
    roster. The commit to find then touches the manifest or a folder of that roster.

    :raises SystemExit: The clone is shallow, or no commit holds the manifest.
    """
    if (git(repo, "rev-parse", "--is-shallow-repository") or "").strip() != "false":
        sys.exit(
            f"{repo} is a shallow clone or no repository: fetch its whole history."
        )
    head = plugin_content(repo, "HEAD")
    if head is None:
        sys.exit(f"HEAD holds no {MANIFEST}.")
    # A stamp commit also touches the manifest: the comparison below skips it.
    candidates = git(
        repo, "rev-list", "--first-parent", "HEAD", "--", MANIFEST, *roster(head[0])
    )
    for commit in (candidates or "").split():
        # A root commit has no parent: its plugin then differs from nothing.
        if plugin_content(repo, commit) != plugin_content(repo, f"{commit}^"):
            return commit
    sys.exit("No commit changes the plugin.")


def version_of(repo: Path, commit: str) -> str:
    """Return the version that names `commit`, like `2026.11.6+1a2b3c4`.

    The hash is cut from the full one. The `%h` of Git gets longer in a clone that
    holds another object with the same start, so two clones can print two lengths.
    """
    described = git(repo, "show", "--no-patch", "--format=%cs %H", commit)
    committed, full = (described or "").split()
    year, month, day = (int(part) for part in committed.split("-"))
    return f"{year}.{month}.{day}+{full[:HASH_LENGTH]}"


def held_versions(repo: Path) -> dict[str, str | None]:
    """Return the version that each of the two files holds, keyed by its path.

    :raises SystemExit: The catalog does not have one entry for the plugin.
    """
    manifest = json.loads((repo / MANIFEST).read_text(encoding="UTF-8"))
    catalog = json.loads((repo / MARKETPLACE).read_text(encoding="UTF-8"))
    name = manifest["name"]
    entries = [entry for entry in catalog["plugins"] if entry["name"] == name]
    if len(entries) != 1:
        sys.exit(f"{MARKETPLACE} has {len(entries)} entries named {name}, not 1.")
    return {MANIFEST: manifest.get("version"), MARKETPLACE: entries[0].get("version")}


def write_version(repo: Path, path: str, old: str | None, new: str) -> None:
    """Replace the version `old` with `new` in the file at `path`.

    The edit replaces the string in place and reads and writes bytes, so the file
    keeps the layout that its formatter gave it.

    :raises SystemExit: The file has no version, or holds the old one more than once.
    """
    if old is None:
        sys.exit(f"{path} has no version for the plugin: add the key by hand.")
    target = repo / path
    text = target.read_bytes().decode("UTF-8")
    needle = f'"version": {json.dumps(old)}'
    if text.count(needle) != 1:
        sys.exit(f"{path} does not hold {needle} one time: set its version by hand.")
    updated = text.replace(needle, f'"version": {json.dumps(new)}')
    target.write_bytes(updated.encode("UTF-8"))


def main() -> int:
    """Compare the two files with the version of the plugin, or write it."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Checkout to read. Defaults to the one that holds this script.",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Put the version in both files. Without it, the script only compares.",
    )
    args = parser.parse_args()
    repo = args.repo.resolve()

    version = version_of(repo, newest_change(repo))
    print(version)
    stale = {
        path: held for path, held in held_versions(repo).items() if held != version
    }
    if not stale:
        return 0
    if not args.write:
        for path, held in stale.items():
            print(f"{path} holds {held}.", file=sys.stderr)
        print(
            "Run again with --write, then commit both files in a commit of their own.",
            file=sys.stderr,
        )
        return 1

    folders = roster(json.loads((repo / MANIFEST).read_text(encoding="UTF-8")))
    status = ("status", "--porcelain", "--untracked-files=all")
    if folders and git(repo, *status, "--", *folders):
        print(
            "A listed skill folder holds uncommitted changes. The version names "
            "commits only: after their commit, run --write again.",
            file=sys.stderr,
        )
    for path, held in stale.items():
        write_version(repo, path, held, version)
    wrong = [path for path, held in held_versions(repo).items() if held != version]
    if wrong:
        sys.exit(f"The write did not reach the plugin version of {', '.join(wrong)}.")
    print(f"Wrote {', '.join(stale)}.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
