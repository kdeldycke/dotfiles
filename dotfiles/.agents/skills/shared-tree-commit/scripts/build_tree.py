#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Build the tree of a commit from the working copy of some paths, on a temporary index.

Runs steps 2 to 5 of "Commit through a temporary index":

1. Write each path as a blob, with `git hash-object -w`.
2. Read the base commit into a temporary index.
3. Point each path at its blob, with the mode that the base gives it. A new path
   takes `100755` when its file is executable or `--executable` names it, and
   `100644` otherwise. A symbolic link takes `120000`. A path gone from the
   working tree is removed.
4. Write the tree, and check that it differs from the base in these paths
   alone.

It prints one line per path, then the stat of the change, and the SHA of the
tree last. The working tree, the index of the repository and its refs stay as
they are.

Usage: `uv run --script build_tree.py --repo REPO --base SHA -- PATH...`, each
path from the root of the repository. Then prove each blob with `git diff
{base}:{path} {blob}`, and run `git commit-tree -S -p {base} -m '…' {tree}`.

An agent cannot run `chmod`, so a script it writes lands without the executable
bit. `--executable PATH` commits it as `100755` all the same: after the commit,
`git checkout-index --force -- PATH` sets the bit on disk.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def git(
    repo: Path, *args: str, index: Path | None = None, stdin: str | None = None
) -> str:
    """The output of a git command in `repo`, or exit with its error.

    :param index: the index file to read and write, in place of the index of
        the repository.
    """
    env = None if index is None else {**os.environ, "GIT_INDEX_FILE": str(index)}
    result = subprocess.run(
        ("git", "-C", str(repo), *args),
        input=stdin,
        capture_output=True,
        text=True,
        encoding="UTF-8",
        env=env,
        check=False,
    )
    if result.returncode:
        sys.exit(f"git {' '.join(args)}: {result.stderr.strip()}")
    # Only the final newline goes: the stat of a diff opens on a space.
    return result.stdout.rstrip("\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--repo", type=Path, required=True, help="The repository.")
    parser.add_argument(
        "--base", required=True, help="The commit to build on: HEAD, read just now."
    )
    parser.add_argument(
        "--executable",
        action="append",
        default=[],
        metavar="PATH",
        help="A path to commit as executable, whatever its file says. Repeatable.",
    )
    parser.add_argument("paths", nargs="+", help="The paths that this session changed.")
    options = parser.parse_args()
    repo = options.repo.resolve()
    base = git(repo, "rev-parse", "--verify", f"{options.base}^{{commit}}")
    with tempfile.TemporaryDirectory() as folder:
        index = Path(folder) / "index"
        git(repo, "read-tree", base, index=index)
        for path in options.paths:
            listing = git(repo, "ls-tree", base, "--", path)
            file = repo / path
            if not file.exists() and not file.is_symlink():
                if not listing:
                    sys.exit(f"{path} is neither in {base[:7]} nor on disk.")
                git(repo, "update-index", "--force-remove", "--", path, index=index)
                print(f"deleted {path}")
                continue
            if file.is_symlink():
                # A link is stored as its target, not as the file it points to.
                mode = "120000"
                blob = git(
                    repo, "hash-object", "-w", "--stdin", stdin=os.readlink(file)
                )
            else:
                executable = os.access(file, os.X_OK)
                mode = listing.split()[0] if listing else "100644"
                if (not listing and executable) or path in options.executable:
                    mode = "100755"
                blob = git(repo, "hash-object", "-w", "--", path)
            add = () if listing else ("--add",)
            git(
                repo,
                "update-index",
                *add,
                "--cacheinfo",
                f"{mode},{blob},{path}",
                index=index,
            )
            print(f"{'changed' if listing else 'new'} {mode} {blob} {path}")
        tree = git(repo, "write-tree", index=index)
    # Without `-z`, git quotes the paths that hold an accent.
    listing = git(repo, "diff-tree", "-z", "--name-only", "-r", base, tree)
    changed = set(listing.split("\0")) - {""}
    unchanged = sorted(set(options.paths) - changed)
    if unchanged:
        sys.exit(f"Same as in {base[:7]}, leave out: {', '.join(unchanged)}.")
    print(git(repo, "diff", "--stat", base, tree))
    print(tree)


if __name__ == "__main__":
    main()
