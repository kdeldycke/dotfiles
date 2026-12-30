#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Commit a tree on the branch checked out, once no other signature waits.

Runs steps 6 and 7 of "Commit through a temporary index", on the tree that
`build_tree.py` prints:

1. Wait for the turn to sign, as `signing_turn()` of `rebuild_range.py` says. A
   branch that leaves the base stops the run before a signature is spent.
2. Sign the commit with `git commit-tree -S`, and check its signature.
3. Move the branch with `git update-ref`, which refuses when the branch is no
   longer at the base.
4. Bring the index entry of each committed path to the new commit. An entry that
   holds something else is the work of another session: it stays, and the run
   names its path.

The working tree stays as it is.

`--no-sign` commits at once, without a signature. Use it while the screen is
locked, then sign the range with `rebuild_range.py` before the push.

Usage: `uv run --script commit_tree.py --repo REPO --base SHA --tree SHA --file
MESSAGE`, in the background and with the sandbox off.
"""

from __future__ import annotations

import argparse
import shlex
import sys
from pathlib import Path

from rebuild_range import check_signature, git, names, out, signing_turn


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--repo", type=Path, required=True, help="The repository.")
    parser.add_argument(
        "--base", required=True, help="The commit that build_tree.py built on."
    )
    parser.add_argument(
        "--tree", required=True, help="The tree that build_tree.py printed."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--message", help="The message of the commit.")
    source.add_argument("--file", type=Path, help="The file that holds the message.")
    parser.add_argument(
        "--no-sign", action="store_true", help="Commit at once, without a signature."
    )
    options = parser.parse_args()

    repo = Path(out(options.repo, "rev-parse", "--show-toplevel"))
    ref = out(repo, "symbolic-ref", "HEAD")
    branch = ref.removeprefix("refs/heads/")
    base = out(repo, "rev-parse", "--verify", f"{options.base}^{{commit}}")
    tree = out(repo, "rev-parse", "--verify", f"{options.tree}^{{tree}}")
    paths = names(repo, "diff-tree", "--name-only", "-r", base, tree)
    if not paths:
        sys.exit(f"The tree is the one of {base[:7]}: nothing to commit.")
    text = options.message or options.file.read_text(encoding="UTF-8")
    message = text.strip() + "\n"
    subject = message.partition("\n")[0]
    if not subject:
        sys.exit("The message is empty.")

    commit = ("-p", base, "-F", "-", tree)
    if options.no_sign:
        new = out(repo, "commit-tree", *commit, stdin=message)
    else:
        with signing_turn(repo, ref, base):
            new = out(repo, "commit-tree", "-S", *commit, stdin=message)
        check_signature(repo, new)

    moved = git(
        repo, "update-ref", "-m", f"commit: {subject}", ref, new, base, check=False
    )
    if moved.returncode:
        sys.exit(
            f"{branch} stays as it is, and no branch holds {new[:7]}. When its tip"
            f" is not {base[:7]}, build the tree again: {moved.stderr.strip()}"
        )

    # An entry that matches neither commit holds what another session staged.
    staged = names(repo, "diff-index", "--cached", "--name-only", base)
    staged &= names(repo, "diff-index", "--cached", "--name-only", new)
    # Without a path, `git reset` drops everything that is staged.
    if paths - staged:
        reset = ("--literal-pathspecs", "reset", "--quiet", "--")
        reset += tuple(sorted(paths - staged))
        result = git(repo, *reset, check=False)
        if result.returncode:
            sys.exit(
                f"{branch} is at {new[:7]}, but the index is not. Run"
                f" `git {shlex.join(reset)}`, which failed: {result.stderr.strip()}"
            )
    for path in sorted(paths & staged):
        print(f"{path} keeps the entry that another session staged.")
    print(
        out(
            repo,
            "-c",
            "log.showSignature=false",
            "show",
            "--stat",
            "--format=%h %G? %s",
            new,
        )
    )


if __name__ == "__main__":
    main()
