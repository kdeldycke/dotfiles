#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Rebuild the unpushed commits of a branch on a new base, with plumbing alone.

Runs "Amend an older unpushed commit" and "Push rejected as non-fast-forward":

1. List the commits of `ONTO..BRANCH`, oldest first. A merge commit stops the run.
2. Replay each one with `git merge-tree --write-tree --merge-base=<its parent>
   <new parent> <commit>`, which stops on a conflict. A replay that comes out
   empty is dropped: the new base already holds its change.
3. `--replace COMMIT:PATH=FILE` gives PATH the content of FILE in the replay of
   COMMIT, and the later replays carry it on.
4. Create each commit with `git commit-tree`, with the message and the author of
   the original, and check both.
5. Without `--replace`, check that the replay gives the tree that one merge of
   the whole range gives. Each path then gets a line: `same` when it keeps its
   patch, `moved` when its patch changed, `gone` when the new base already holds
   it, and `replaced` with its diff.

The index, the working tree and the refs stay as they are until `--apply`.

Without `--sign`, the commits stay unsigned, and the last line gives the
`--expect-tip` and `--expect-tree` of the plan. With `--sign`, the run builds the
range unsigned first and stops unless the tip and the tree match those, so a
moved tip costs no prompt. Then it waits for its turn, as `signing_turn()` says,
and signs each commit.

`--push REMOTE` pushes the new tip to the branch on REMOTE, without tags.
`--apply` moves the branch when it still points at `--expect-tip`. When the
branch is checked out, it also brings the index and the working tree to the new
tip with `git read-tree -m -u`, and stops before the move when a path it changes
holds local edits. When `commit.gpgsign` is on, both need `--sign`.

Usage: `uv run --script rebuild_range.py --repo REPO [--branch BRANCH] [--onto
BASE]`. `--branch` defaults to the branch checked out, `--onto` to its upstream.
"""

from __future__ import annotations

import argparse
import fcntl
import os
import plistlib
import subprocess
import sys
import tempfile
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

LOCK = Path("/private/tmp/shared-tree-commit.lock")
"""The file that the run whose turn it is to sign keeps locked.

The path is fixed, as `$TMPDIR` can differ from one session to the next.
"""

PERIOD = 2
"""The seconds between two readings of a wait."""

QUIET_READINGS = 3
"""The readings in a row that must find nothing in the way.

A single one can fall between two signatures of a batch.
"""

WAIT_LIMIT = 12 * 3600
"""The seconds after which a wait gives up."""


@dataclass(frozen=True)
class Commit:
    """A commit of the range, as its object stores it."""

    sha: str
    parent: str
    message: str
    """The text after the headers, byte for byte."""
    author: tuple[str, str, str]
    """The name, the email and the date in the `<seconds> <zone>` form."""

    @property
    def subject(self) -> str:
        return self.message.partition("\n")[0]


def git(
    repo: Path,
    *args: str,
    env: dict[str, str] | None = None,
    stdin: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run a git command in `repo`, and exit with its error unless `check` is off."""
    result = subprocess.run(
        ("git", "-C", str(repo), *args),
        input=stdin,
        capture_output=True,
        text=True,
        encoding="UTF-8",
        env=env,
        check=False,
    )
    if check and result.returncode:
        error = (result.stderr or result.stdout).strip()
        sys.exit(f"git {' '.join(args)}: {error}")
    return result


def out(
    repo: Path, *args: str, env: dict[str, str] | None = None, stdin: str | None = None
) -> str:
    """The output of a git command, without its final newline."""
    return git(repo, *args, env=env, stdin=stdin).stdout.rstrip("\n")


def names(repo: Path, *args: str) -> set[str]:
    """The paths that a `--name-only` git command lists.

    With `-z`, git does not quote the paths that hold an accent.
    """
    command, *options = args
    return {path for path in out(repo, command, "-z", *options).split("\0") if path}


def system(*command: str) -> bytes:
    """The output of a macOS command, or exit with its error."""
    try:
        return subprocess.run(command, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"{error} Signing needs the sandbox off.")


def obstacle() -> str:
    """What stops a signature now, or an empty string."""
    console = plistlib.loads(system("/usr/sbin/ioreg", "-n", "Root", "-d1", "-a"))
    if any(user.get("CGSSessionScreenIsLocked") for user in console["IOConsoleUsers"]):
        return "the screen is locked"
    processes = system("/bin/ps", "-axo", "pid=,command=").decode("UTF-8", "replace")
    for process in processes.splitlines():
        words = process.split()
        if words[2:4] == ["-Y", "sign"] and words[1].endswith("ssh-keygen"):
            return f"the signature of process {words[0]} waits"
    return ""


@contextmanager
def signing_turn(repo: Path, ref: str, tip: str) -> Generator[None, None, None]:
    """Wait until nothing stops a signature, then keep the turn while the block signs.

    Secretive shows one Touch ID prompt at a time, and a new request cancels the one
    that waits. So a turn starts once the screen is unlocked and no other signature
    waits, in any repository. The lock keeps two waiting runs from starting together.

    A `ref` that leaves `tip` during the wait stops the run: its commits need another
    parent.
    """
    deadline = time.monotonic() + WAIT_LIMIT
    quiet, seen = 0, ""
    with LOCK.open("w") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                found = obstacle()
            except BlockingIOError:
                found = "another run of these scripts has the turn"
            current = out(repo, "rev-parse", ref)
            if current != tip:
                sys.exit(f"{ref} is at {current[:7]}, not {tip[:7]}: nothing signed.")
            if found != seen:
                print(time.strftime("%H:%M:%S"), found or "clear", flush=True)
                seen = found
            quiet = 0 if found else quiet + 1
            if quiet == QUIET_READINGS:
                break
            if found and time.monotonic() > deadline:
                sys.exit(f"Nothing signed after {WAIT_LIMIT} seconds: {found}.")
            time.sleep(PERIOD)
        yield


def check_signature(repo: Path, sha: str) -> str:
    """The `%G?` mark of a signed commit, or exit when its signature is not good."""
    mark = out(repo, "-c", "log.showSignature=false", "show", "-s", "--format=%G?", sha)
    if mark in {"N", "B"}:
        sys.exit(f"{sha[:7]} carries no good signature ({mark}).")
    return mark


def read_commit(repo: Path, sha: str) -> Commit:
    headers, _, message = git(repo, "cat-file", "commit", sha).stdout.partition("\n\n")
    lines = headers.split("\n")
    parents = [line.split(" ", 1)[1] for line in lines if line.startswith("parent ")]
    if len(parents) != 1:
        sys.exit(f"{sha[:7]} has {len(parents)} parents: replay it by hand.")
    line = next(line for line in lines if line.startswith("author "))
    ident, seconds, zone = line.removeprefix("author ").rsplit(" ", 2)
    name, _, email = ident.partition(" <")
    return Commit(
        sha, parents[0], message, (name, email.removesuffix(">"), f"{seconds} {zone}")
    )


def replay(repo: Path, commit: Commit, parent: str) -> str:
    """The tree of `commit` replayed on `parent`, or exit on a conflict."""
    result = git(
        repo,
        "merge-tree",
        "--write-tree",
        "--name-only",
        f"--merge-base={commit.parent}",
        parent,
        commit.sha,
        check=False,
    )
    if result.returncode:
        details = result.stdout.partition("\n")[2] or result.stderr
        sys.exit(f"Replaying {commit.sha[:7]} {commit.subject} fails:\n{details}")
    return result.stdout.partition("\n")[0]


def replace(repo: Path, tree: str, path: str, file: Path) -> str:
    """`tree` with `path` holding the content of `file`."""
    listing = out(repo, "ls-tree", tree, "--", path)
    mode = listing.split()[0] if listing else "100644"
    blob = out(repo, "hash-object", "-w", f"--path={path}", "--", str(file))
    with tempfile.TemporaryDirectory() as folder:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(folder) / "index")}
        git(repo, "read-tree", tree, env=env)
        add = () if listing else ("--add",)
        git(repo, "update-index", *add, "--cacheinfo", f"{mode},{blob},{path}", env=env)
        return out(repo, "write-tree", env=env)


def build(
    repo: Path,
    commits: list[Commit],
    onto: str,
    replacements: dict[str, list[tuple[str, Path]]],
    sign: bool,
) -> list[tuple[Commit, str, str | None]]:
    """Replay `commits` on `onto`.

    :return: each original with the tree of its replay, and its new commit or
        `None` when the replay came out empty.
    """
    parent = onto
    results: list[tuple[Commit, str, str | None]] = []
    for commit in commits:
        tree = replay(repo, commit, parent)
        for path, file in replacements.get(commit.sha, []):
            tree = replace(repo, tree, path, file)
        if tree == out(repo, "rev-parse", f"{parent}^{{tree}}"):
            results.append((commit, tree, None))
            continue
        name, email, date = commit.author
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": name,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_AUTHOR_DATE": date,
        }
        args = ["commit-tree", "-p", parent, "-F", "-", tree]
        if sign:
            args.insert(1, "-S")
        new = out(repo, *args, env=env, stdin=commit.message)
        copy = read_commit(repo, new)
        if (copy.message, copy.author) != (commit.message, commit.author):
            sys.exit(f"{new[:7]} lost the message or the author of {commit.sha[:7]}.")
        results.append((commit, tree, new))
        parent = new
    return results


def tip_of(results: list[tuple[Commit, str, str | None]], onto: str) -> str:
    return next((new for _, _, new in reversed(results) if new), onto)


def local_edits(repo: Path, tip: str, new_tip: str) -> list[str]:
    """The paths that the move changes and that hold edits `read-tree` would refuse.

    A path counts when its working copy or its index entry differs from `tip`, or
    when an untracked file sits where the new tip adds one.
    """
    changed = names(repo, "diff", "--name-only", "--no-renames", tip, new_tip)
    edited = names(repo, "diff", "--name-only", "--no-renames")
    edited |= names(repo, "diff", "--cached", "--name-only", "--no-renames", tip)
    edited |= {
        path
        for path in changed
        if (repo / path).exists() and not out(repo, "ls-tree", tip, "--", path)
    }
    return sorted(changed & edited)


def patch_id(repo: Path, old: str, new: str, path: str) -> str:
    diff = out(repo, "diff", "--no-ext-diff", "--no-color", old, new, "--", path)
    if not diff:
        return ""
    return out(repo, "patch-id", "--stable", stdin=diff + "\n").partition(" ")[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--repo", type=Path, required=True, help="The repository.")
    parser.add_argument("--branch", help="Default: the branch checked out.")
    parser.add_argument("--onto", help="The new base. Default: the branch upstream.")
    parser.add_argument(
        "--replace",
        action="append",
        default=[],
        metavar="COMMIT:PATH=FILE",
        help="Give PATH the content of FILE in the replay of COMMIT. Repeatable.",
    )
    parser.add_argument("--expect-tip", help="The tip that the plan printed.")
    parser.add_argument("--expect-tree", help="The tree that the plan printed.")
    parser.add_argument("--sign", action="store_true", help="Sign each commit.")
    parser.add_argument("--push", metavar="REMOTE", help="Push the new tip there.")
    parser.add_argument("--apply", action="store_true", help="Move the branch.")
    options = parser.parse_args()
    repo = options.repo.resolve()

    head = git(repo, "symbolic-ref", "--quiet", "HEAD", check=False).stdout.strip()
    branch = options.branch or head.removeprefix("refs/heads/")
    if not branch:
        sys.exit("HEAD is detached: name the branch with --branch.")
    ref = f"refs/heads/{branch}"
    tip = out(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")
    base = options.onto or f"{branch}@{{upstream}}"
    onto = out(repo, "rev-parse", "--verify", f"{base}^{{commit}}")
    if options.expect_tip:
        expected = out(
            repo, "rev-parse", "--verify", f"{options.expect_tip}^{{commit}}"
        )
        if tip != expected:
            sys.exit(f"{branch} is at {tip[:7]}, not {expected[:7]}: plan again.")
    fork = out(repo, "merge-base", tip, onto)
    shas = out(repo, "rev-list", "--reverse", f"{onto}..{tip}").split()
    if not shas:
        sys.exit(f"{branch} holds no commit that {onto[:7]} lacks.")
    commits = [read_commit(repo, sha) for sha in shas]

    replacements: dict[str, list[tuple[str, Path]]] = {}
    for spec in options.replace:
        commit, colon, rest = spec.partition(":")
        path, equal, file = rest.partition("=")
        if not (colon and equal and commit and path and file):
            sys.exit(f"--replace {spec}: write COMMIT:PATH=FILE.")
        sha = out(repo, "rev-parse", "--verify", f"{commit}^{{commit}}")
        if sha not in shas:
            sys.exit(f"--replace {spec}: {sha[:7]} is not in {onto[:7]}..{branch}.")
        if not Path(file).is_file():
            sys.exit(f"--replace {spec}: {file} is no file.")
        replacements.setdefault(sha, []).append((path, Path(file).resolve()))

    results = build(repo, commits, onto, replacements, sign=False)
    new_tip = tip_of(results, onto)
    new_tree = out(repo, "rev-parse", f"{new_tip}^{{tree}}")
    for commit, _, new in results:
        if new:
            print(f"keep {commit.sha[:7]} -> {new[:7]} {commit.subject}")
        else:
            print(f"drop {commit.sha[:7]} {commit.subject}: its replay is empty")

    replaced = {path for entries in replacements.values() for path, _ in entries}
    before = names(repo, "diff", "--name-only", "--no-renames", fork, tip)
    after = names(repo, "diff", "--name-only", "--no-renames", onto, new_tip)
    for path in sorted(before | after):
        if path in replaced:
            print(f"replaced {path}")
            print(
                out(
                    repo,
                    "diff",
                    "--no-ext-diff",
                    "--no-color",
                    onto,
                    new_tip,
                    "--",
                    path,
                )
            )
        elif path not in after:
            print(f"gone {path}")
        elif patch_id(repo, fork, tip, path) == patch_id(repo, onto, new_tip, path):
            print(f"same {path}")
        else:
            print(f"moved {path}")
    if not replacements:
        whole = git(
            repo,
            "merge-tree",
            "--write-tree",
            "--name-only",
            f"--merge-base={fork}",
            onto,
            tip,
            check=False,
        )
        merged = whole.stdout.partition("\n")[0]
        if whole.returncode or merged != new_tree:
            result = "a conflict" if whole.returncode else f"tree {merged[:7]}"
            sys.exit(
                f"The replay gives tree {new_tree[:7]}, but one merge of the range"
                f" gives {result}: compare them by hand before you sign."
            )
    print(f"plan: --expect-tip {tip} --expect-tree {new_tree}")

    signing = git(repo, "config", "--type=bool", "commit.gpgsign", check=False)
    unsigned_move = (options.push or options.apply) and not options.sign
    if unsigned_move and signing.stdout.strip() == "true":
        sys.exit("commit.gpgsign is on: add --sign to push or apply.")
    if not (options.sign or options.push or options.apply):
        return
    if not (options.expect_tip and options.expect_tree):
        sys.exit("Plan first, then pass the --expect-tip and --expect-tree it printed.")
    expected_tree = out(
        repo, "rev-parse", "--verify", f"{options.expect_tree}^{{tree}}"
    )
    if new_tree != expected_tree:
        sys.exit(f"The plan gives tree {new_tree[:7]}, not {expected_tree[:7]}.")
    current = git(repo, "symbolic-ref", "--quiet", "HEAD", check=False).stdout.strip()
    checked_out = current == ref
    # Refuse a blocked move now, before a signature or a push is spent on it.
    if options.apply and checked_out:
        blocked = local_edits(repo, tip, new_tip)
        if blocked:
            sys.exit(f"Local edits or files in {', '.join(blocked)}: {branch} stays.")

    if options.sign:
        unsigned = [tree for _, tree, _ in results]
        with signing_turn(repo, ref, tip):
            results = build(repo, commits, onto, replacements, sign=True)
        if [tree for _, tree, _ in results] != unsigned:
            sys.exit("The signed replay gives other trees than the plan.")
        new_tip = tip_of(results, onto)
        for _, _, new in results:
            if new:
                print(f"signed {new[:7]} ({check_signature(repo, new)})")

    if options.push:
        pushed = git(
            repo,
            "push",
            "--no-follow-tags",
            options.push,
            f"{new_tip}:{ref}",
            check=False,
        )
        print((pushed.stdout + pushed.stderr).strip())
        if pushed.returncode:
            sys.exit(f"The push failed: {branch} stays at {tip[:7]}.")

    if not options.apply:
        return
    # The other session can edit or commit during the signature: check again.
    if out(repo, "rev-parse", ref) != tip:
        sys.exit(f"{branch} moved during the rebuild: it stays at the other tip.")
    if checked_out:
        blocked = local_edits(repo, tip, new_tip)
        if blocked:
            sys.exit(
                f"Local edits or files in {', '.join(blocked)}: {branch} stays at"
                f" {tip[:7]}. Once they are gone, run `git update-ref {ref} {new_tip}"
                f" {tip}`, then `git read-tree -m -u {tip} {new_tip}`."
            )
    git(repo, "update-ref", "-m", f"rebuild_range onto {onto[:7]}", ref, new_tip, tip)
    if checked_out:
        moved = git(repo, "read-tree", "-m", "-u", tip, new_tip, check=False)
        if moved.returncode:
            sys.exit(
                f"{branch} is at {new_tip[:7]}, but its working tree is not:"
                f" {moved.stderr.strip()} Run `git read-tree -m -u {tip} {new_tip}`."
            )
    print(f"moved {branch}: {tip[:7]} -> {new_tip[:7]}")


if __name__ == "__main__":
    main()
