#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Test how git signs here: the queue of the wrapper, and the scripts that commit.

`dotfiles/.ssh/ssh-keygen-secretive` makes each signature of git wait for its turn,
and the scripts of the `shared-tree-commit` skill sign through it. Run this after a
change to one of them, with the Bash sandbox off, as it hides the process table.

No case asks for Touch ID. Each one gets a home folder under `/private/tmp`, which
holds the git configuration of this repository, a copy of the wrapper, a throwaway
key and a stand-in for the agent of Secretive.

Usage: `uv run --script tools/test_signing.py [CASE ...]`.
"""

from __future__ import annotations

import argparse
import os
import re
import select
import shutil
import signal
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "dotfiles/.agents/skills/shared-tree-commit/scripts"
WRAPPER = ROOT / "dotfiles/.ssh/ssh-keygen-secretive"

DRIVER = """
import plistlib
import sys

import rebuild_range

name, home, limit, locked = (sys.argv.pop(1) for _ in range(4))
user = {"CGSSessionScreenIsLocked": locked == "True"}
read = rebuild_range.system


def system(*command):
    if command[0] == "/usr/sbin/ioreg":
        return plistlib.dumps({"IOConsoleUsers": [user]})
    return b"\\n".join(line for line in read(*command).splitlines() if home.encode() in line)


rebuild_range.system = system
rebuild_range.PERIOD = 0.1
rebuild_range.WAIT_LIMIT = float(limit)
__import__(name).main()
"""
"""Runs a script with short waits.

It hides the signatures of the other cases and of this Mac, and the state of its
screen: each of them would hold the script back.
"""

FAILURE = b"\0\0\0\1\5"
"""The answer of an SSH agent that refuses a request."""

SIGN_REQUEST = 13
"""The type of the message that asks an SSH agent for a signature."""


def receive(connection: socket.socket) -> bytes:
    """The next message of the agent protocol, or nothing at the end of the connection."""
    data = b""
    while len(data) < 4 or len(data) < 4 + int.from_bytes(data[:4]):
        part = connection.recv(65536)
        if not part:
            return b""
        data += part
    return data


def until(condition: Callable[[], object], seconds: float = 20) -> None:
    """Wait for a condition, or fail."""
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "The condition never came true."
        time.sleep(0.02)


def first_line(process: subprocess.Popen[str]) -> str:
    """The first line that a process prints, or nothing after 20 seconds."""
    assert process.stdout
    ready, _, _ = select.select([process.stdout], [], [], 20)
    return process.stdout.readline() if ready else ""


class Connection(socketserver.BaseRequestHandler):
    """A client of the stand-in. A real `ssh-agent` answers it, after a touch."""

    def handle(self) -> None:
        agent = self.server
        assert isinstance(agent, Secretive)
        with socket.socket(socket.AF_UNIX) as signer:
            signer.connect(agent.signer)
            while request := receive(self.request):
                if request[4] == SIGN_REQUEST and not agent.prompt():
                    self.request.sendall(FAILURE)
                    continue
                signer.sendall(request)
                self.request.sendall(receive(signer))


class Secretive(socketserver.ThreadingUnixStreamServer):
    """A stand-in for the agent of Secretive, which shows one prompt at a time.

    A new request cancels the prompt that waits. Any other prompt gets its touch once
    `user` is set.
    """

    daemon_threads = True

    def __init__(self, path: Path, signer: str) -> None:
        super().__init__(str(path), Connection)
        self.signer = signer
        self.events: list[str] = []
        self.user = threading.Event()
        self.user.set()
        self.guard = threading.Lock()
        self.waiting = threading.Event()
        threading.Thread(target=self.serve_forever, args=(0.05,), daemon=True).start()

    def handle_error(self, request: object, client_address: object) -> None:
        """Say nothing of a client that is gone, like a signature that a case stops."""

    def prompt(self) -> bool:
        """Show a prompt, and say whether it got its touch."""
        cancelled = threading.Event()
        with self.guard:
            self.waiting.set()
            self.waiting = cancelled
            number = 1 + sum(event.startswith("prompt") for event in self.events)
            self.events.append(f"prompt {number}")
        while not cancelled.wait(0.05) and not self.user.is_set():
            pass
        with self.guard:
            touched = not cancelled.is_set()
            self.events.append(f"{'touch' if touched else 'cancel'} {number}")
        return touched


class Lab:
    """A home folder where git signs like on this Mac, without Touch ID."""

    def __init__(self) -> None:
        # The path of a socket holds 104 bytes at most, so this one stays short.
        self.home = Path(tempfile.mkdtemp(prefix="s", dir="/private/tmp"))
        self.env = {
            "HOME": str(self.home),
            "PATH": os.environ["PATH"],
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(SCRIPTS),
        }
        shutil.copy(ROOT / "dotfiles/.gitconfig", self.home)
        # The configuration names this hook under the home folder.
        hook = self.home / "code/dotfiles/tools/git-commit-subject-length.sh"
        hook.parent.mkdir(parents=True)
        shutil.copy(ROOT / "tools" / hook.name, hook)
        (self.home / ".ssh").mkdir()
        self.wrapper = self.setting("gpg.ssh.program")
        shutil.copy2(WRAPPER, self.wrapper)
        path = re.search(r'SSH_AUTH_SOCK="\$HOME/(.+)"', self.text(self.wrapper))
        assert path, "The wrapper names no socket."

        # ssh-keygen reads a private key that sits beside the public one, and then
        # asks no agent: the two go to different folders.
        key = self.home / "key"
        self.run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key))
        public = key.with_suffix(".pub").read_text(encoding="UTF-8")
        self.setting("user.signingkey").write_text(public, encoding="UTF-8")
        self.setting("gpg.ssh.allowedSignersFile").write_text(
            f"ada@example.org {public}", encoding="UTF-8"
        )
        signer = str(self.home / "signer")
        self.signer = subprocess.Popen(
            ("/usr/bin/ssh-agent", "-D", "-a", signer),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        until(Path(signer).exists)
        self.run("/usr/bin/ssh-add", "-q", str(key), SSH_AUTH_SOCK=signer)
        (self.home / path[1]).parent.mkdir(parents=True)
        self.agent = Secretive(self.home / path[1], signer)

    def close(self) -> None:
        self.agent.user.set()
        self.agent.shutdown()
        self.agent.server_close()
        self.signer.terminate()
        self.signer.wait()
        shutil.rmtree(self.home)

    def run(self, *command: str, **env: str) -> str:
        """The output of a command that must succeed."""
        done = subprocess.run(
            command,
            env={**self.env, **env},
            capture_output=True,
            text=True,
            encoding="UTF-8",
            check=False,
            timeout=30,
        )
        assert not done.returncode, f"{command}: {done.stdout}{done.stderr}"
        return done.stdout.rstrip("\n")

    def git(self, repo: Path, *args: str) -> str:
        return self.run("git", "-C", str(repo), "-c", "core.quotePath=false", *args)

    def setting(self, name: str) -> Path:
        """A path of the git configuration, in this home folder."""
        return Path(self.run("git", "config", "--global", "--type=path", name))

    @staticmethod
    def text(path: Path) -> str:
        return path.read_text(encoding="UTF-8")

    def edit(self, path: Path, line: int, text: str) -> None:
        """Give a line of a file another text."""
        lines = self.text(path).split("\n")
        lines[line] = text
        path.write_text("\n".join(lines), encoding="UTF-8")

    def repository(self) -> Path:
        """A new repository, with five files in one unsigned commit."""
        repo = Path(tempfile.mkdtemp(prefix="repo-", dir=self.home))
        self.git(repo, "init", "--quiet")
        for name in ("fig", "kiwi", "lime", "pêche", "plum"):
            text = "".join(f"line {number}\n" for number in range(30))
            (repo / name).write_text(text, encoding="UTF-8")
        self.git(repo, "add", "--all")
        self.git(repo, "commit", "--quiet", "--no-gpg-sign", "--message", "Base")
        return repo

    def move(self, repo: Path) -> str:
        """Add a commit of another session to the branch, and give the new tip."""
        self.git(repo, "commit", "--allow-empty", "--no-gpg-sign", "--message=Theirs")
        return self.git(repo, "rev-parse", "HEAD")

    def start(self, *command: str) -> subprocess.Popen[str]:
        return subprocess.Popen(
            command,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="UTF-8",
        )

    def commit(self, repo: Path) -> subprocess.Popen[str]:
        """Start a plain `git commit`, which signs."""
        command = ("commit", "--quiet", "--allow-empty", "--message=Plain")
        return self.start("git", "-C", str(repo), *command)

    def script(
        self, name: str, *args: str, limit: float = 30, locked: bool = False
    ) -> subprocess.Popen[str]:
        """Start a script of the skill."""
        options = (name, str(self.home), str(limit), str(locked))
        return self.start(sys.executable, "-P", "-c", DRIVER, *options, *args)

    def tree(self, repo: Path, *paths: str) -> str:
        """The tree that `build_tree.py` prints for these paths."""
        command = ("--repo", str(repo), "--base", "HEAD", "--", *paths)
        output, error = self.script("build_tree", *command).communicate(timeout=30)
        assert output, error
        return output.split()[-1]

    def commit_tree(
        self,
        repo: Path,
        tree: str,
        *args: str,
        base: str = "HEAD",
        message: str = "Mine",
        limit: float = 30,
        locked: bool = False,
    ) -> subprocess.Popen[str]:
        """Start `commit_tree.py` on a tree."""
        command = ("--repo", str(repo), "--base", base, "--tree", tree)
        command += ("--message", message, *args)
        return self.script("commit_tree", *command, limit=limit, locked=locked)

    def signatures(self) -> list[tuple[int, int, str]]:
        """The PID, the parent and the program of each signature of this lab."""
        table = self.run("/bin/ps", "-axwwo", "pid=,ppid=,command=").splitlines()
        lines = [line.split(None, 3) for line in table if str(self.home) in line]
        return [
            (int(pid), int(parent), program)
            for pid, parent, program, rest in lines
            if "-Y sign" in rest
        ]


def commits_take_turns(lab: Lab) -> None:
    """Commits that start together get one prompt each, one after the other."""
    repos = [lab.repository() for _ in range(3)]
    lab.agent.user.clear()
    commits = [lab.commit(repo) for repo in repos]
    until(lambda: len(lab.signatures()) == 3)
    lab.agent.user.set()
    assert [commit.wait(20) for commit in commits] == [0, 0, 0]
    turns = [f"{step} {number}" for number in (1, 2, 3) for step in ("prompt", "touch")]
    assert lab.agent.events == turns, lab.agent.events
    assert {lab.git(repo, "log", "-1", "--format=%G?") for repo in repos} == {"G"}


def commits_without_the_lock(lab: Lab) -> None:
    """The control: without the lock, the same commits cancel each other."""
    text = lab.text(lab.wrapper)
    lab.wrapper.write_text(text.replace("/usr/bin/lockf 9", ":"), encoding="UTF-8")
    assert lab.text(lab.wrapper) != text
    repos = [lab.repository() for _ in range(3)]
    lab.agent.user.clear()
    commits = [lab.commit(repo) for repo in repos]
    until(lambda: "prompt 3" in lab.agent.events)
    lab.agent.user.set()
    ends = [commit.communicate(timeout=20)[1] for commit in commits]
    assert sorted(commit.returncode for commit in commits) == [0, 128, 128]
    assert sum("agent refused operation" in end for end in ends) == 2, ends


def verification_does_not_wait(lab: Lab) -> None:
    """Git checks a signature while a prompt waits."""
    repo = lab.repository()
    assert lab.commit(repo).wait(20) == 0
    lab.agent.user.clear()
    commit = lab.commit(lab.repository())
    until(lambda: "prompt 2" in lab.agent.events)
    assert lab.git(repo, "log", "-1", "--format=%G?") == "G"
    assert lab.agent.events[-1] == "prompt 2"
    lab.agent.user.set()
    assert commit.wait(20) == 0


def stopped_git_keeps_the_turn(lab: Lab) -> None:
    """The `ssh-keygen` of a stopped git keeps the turn, until it stops too."""
    first, second = lab.repository(), lab.repository()
    lab.agent.user.clear()
    stopped = lab.commit(first)
    until(lambda: lab.agent.events)
    waiting = lab.commit(second)
    until(lambda: len(lab.signatures()) == 2)
    stopped.terminate()
    stopped.wait(20)
    assert not (first / ".git/index.lock").exists()
    [left] = [pid for pid, parent, _ in lab.signatures() if parent == 1]
    time.sleep(0.3)
    assert waiting.poll() is None and lab.agent.events == ["prompt 1"]
    lab.agent.user.set()
    os.kill(left, signal.SIGTERM)
    assert waiting.wait(20) == 0


def stopped_git_leaves_the_queue(lab: Lab) -> None:
    """A git stopped before its turn asks for no prompt later."""
    repos = [lab.repository() for _ in range(3)]
    lab.agent.user.clear()
    commits = []
    for number, repo in enumerate(repos, 1):
        commits.append(lab.commit(repo))
        until(lambda count=number: len(lab.signatures()) == count)
    until(lambda: lab.agent.events)
    commits[1].terminate()
    commits[1].wait(20)
    lab.agent.user.set()
    assert (commits[0].wait(20), commits[2].wait(20)) == (0, 0)
    until(lambda: not lab.signatures())
    assert lab.agent.events == ["prompt 1", "touch 1", "prompt 2", "touch 2"]


def commit_takes_its_paths_alone(lab: Lab) -> None:
    """The edits and the staged files of another session stay out of the commit."""
    repo = lab.repository()
    lab.edit(repo / "plum", 3, "mine")
    lab.edit(repo / "pêche", 3, "mine")
    (repo / "new").write_text("mine\n", encoding="UTF-8")
    (repo / "lime").unlink()
    lab.edit(repo / "fig", 5, "theirs")
    lab.git(repo, "add", "fig")
    lab.edit(repo / "kiwi", 5, "theirs")
    tree = lab.tree(repo, "plum", "pêche", "new", "lime")
    run = lab.commit_tree(repo, tree)
    assert run.wait(30) == 0, run.communicate()
    shown = lab.git(repo, "show", "--name-status", "--format=%G? %s").split("\n")
    assert shown[0] == "G Mine", shown
    assert set(shown[2:]) == {"M\tplum", "M\tpêche", "A\tnew", "D\tlime"}, shown
    assert lab.git(repo, "status", "--short") == "M  fig\n M kiwi"


def staged_entry_stays(lab: Lab) -> None:
    """What another session staged in one of the paths stays, and gets named."""
    repo = lab.repository()
    lab.edit(repo / "plum", 20, "theirs")
    lab.git(repo, "add", "plum")
    entry = lab.git(repo, "ls-files", "--stage", "plum")
    lab.edit(repo / "plum", 20, "line 20")
    lab.edit(repo / "plum", 2, "mine")
    run = lab.commit_tree(repo, lab.tree(repo, "plum"))
    output, error = run.communicate(timeout=30)
    assert run.returncode == 0, error
    assert "plum keeps the entry that another session staged." in output, output
    assert lab.git(repo, "ls-files", "--stage", "plum") == entry


def run_waits_for_another_signature(lab: Lab) -> None:
    """A run asks for its signature once the one that waits ends."""
    repo, other = lab.repository(), lab.repository()
    lab.edit(repo / "plum", 3, "mine")
    tree = lab.tree(repo, "plum")
    lab.agent.user.clear()
    commit = lab.commit(other)
    until(lambda: lab.agent.events)
    run = lab.commit_tree(repo, tree)
    line = first_line(run)
    assert "the signature of process" in line, line
    lab.agent.user.set()
    assert (commit.wait(20), run.wait(30)) == (0, 0)
    assert lab.agent.events == ["prompt 1", "touch 1", "prompt 2", "touch 2"]


def branch_moves_during_the_wait(lab: Lab) -> None:
    """A run whose branch moves before its turn asks for no signature."""
    repo, other = lab.repository(), lab.repository()
    lab.edit(repo / "plum", 3, "mine")
    tree = lab.tree(repo, "plum")
    lab.agent.user.clear()
    commit = lab.commit(other)
    until(lambda: lab.agent.events)
    run = lab.commit_tree(repo, tree)
    assert first_line(run)
    tip = lab.move(repo)
    _, error = run.communicate(timeout=30)
    assert run.returncode and "nothing signed" in error, error
    assert lab.git(repo, "rev-parse", "HEAD") == tip
    lab.agent.user.set()
    assert commit.wait(20) == 0
    assert lab.agent.events == ["prompt 1", "touch 1"]


def branch_moves_during_the_prompt(lab: Lab) -> None:
    """A branch that moves during the signature keeps its new tip."""
    repo = lab.repository()
    lab.edit(repo / "plum", 3, "mine")
    lab.agent.user.clear()
    run = lab.commit_tree(repo, lab.tree(repo, "plum"))
    until(lambda: lab.agent.events)
    tip = lab.move(repo)
    lab.agent.user.set()
    _, error = run.communicate(timeout=30)
    assert run.returncode and "no branch holds" in error, error
    assert lab.git(repo, "rev-parse", "HEAD") == tip
    assert lab.git(repo, "status", "--short") == " M plum"


def two_runs_on_one_branch(lab: Lab) -> None:
    """One of two runs that start together commits, and the other says why not."""
    repo = lab.repository()
    trees = []
    for name in ("fig", "plum"):
        lab.edit(repo / name, 3, "mine")
        trees.append(lab.tree(repo, name))
    base = lab.git(repo, "rev-parse", "HEAD")
    runs = [lab.commit_tree(repo, tree, base=base) for tree in trees]
    errors = [run.communicate(timeout=30)[1] for run in runs]
    assert sorted(bool(run.returncode) for run in runs) == [False, True], errors
    assert re.search("no branch holds|nothing signed", "".join(errors)), errors
    assert lab.git(repo, "rev-parse", "HEAD~1") == base


def locked_screen_holds_the_run(lab: Lab) -> None:
    """A run waits for the unlock, and gives up at its time limit."""
    repo = lab.repository()
    lab.edit(repo / "plum", 3, "mine")
    run = lab.commit_tree(repo, lab.tree(repo, "plum"), limit=0.5, locked=True)
    _, error = run.communicate(timeout=30)
    assert run.returncode, error
    assert "Nothing signed after 0.5 seconds: the screen is locked." in error, error
    assert not lab.agent.events


def readings_of_this_mac(lab: Lab) -> None:
    """The real process table and the real state of the screen parse."""
    code = "import rebuild_range; rebuild_range.obstacle()"
    lab.run(sys.executable, "-P", "-c", code)


def unsigned_commit(lab: Lab) -> None:
    """`--no-sign` commits at once, and keeps the text of the message."""
    repo = lab.repository()
    lab.edit(repo / "plum", 3, "mine")
    message = "Use the `plum` line\n\nCloses 4.\n\n"
    tree = lab.tree(repo, "plum")
    run = lab.commit_tree(repo, tree, "--no-sign", message=message, locked=True)
    assert run.wait(30) == 0, run.communicate()
    raw = lab.git(repo, "cat-file", "commit", "HEAD").partition("\n\n")[2]
    assert raw == message.strip(), raw
    assert not lab.agent.events and not lab.git(repo, "status", "--short")


def refusals_say_what_to_do(lab: Lab) -> None:
    """No change, no message, a busy index and a detached `HEAD` each get a reason."""
    repo = lab.repository()

    def refusal(tree: str, message: str = "Mine") -> str:
        run = lab.commit_tree(repo, tree, message=message)
        _, error = run.communicate(timeout=30)
        assert run.returncode, error
        return error

    assert "nothing to commit" in refusal(lab.git(repo, "rev-parse", "HEAD^{tree}"))
    lab.edit(repo / "plum", 3, "mine")
    tree = lab.tree(repo, "plum")
    assert "message is empty" in refusal(tree, message=" \n")
    lock = repo / ".git/index.lock"
    lock.touch()
    assert "but the index is not" in refusal(tree)
    lock.unlink()
    lab.git(repo, "switch", "--quiet", "--detach")
    assert "HEAD is not a symbolic ref" in refusal(tree)


def range_moves_to_a_new_base(lab: Lab) -> None:
    """`rebuild_range.py` signs each commit again on another branch."""
    repo = lab.repository()
    lab.git(repo, "branch", "other")
    for name in ("pêche", "plum"):
        lab.edit(repo / name, 20, "mine")
    lab.git(repo, "commit", "--all", "--no-gpg-sign", "--message=Mine")
    lab.edit(repo / "fig", 4, "mine")
    lab.git(repo, "commit", "--all", "--no-gpg-sign", "--message=Mine too")
    lab.git(repo, "switch", "--quiet", "other")
    for name in ("pêche", "plum"):
        lab.edit(repo / name, 18, "theirs")
    lab.git(repo, "commit", "--all", "--no-gpg-sign", "--message=Theirs")
    lab.git(repo, "switch", "--quiet", "main")

    command = ("--repo", str(repo), "--onto", "other")
    plan, error = lab.script("rebuild_range", *command).communicate(timeout=30)
    lines = plan.strip().split("\n")
    assert {"moved pêche", "moved plum", "same fig"} <= set(lines), plan + error
    expected = lines[-1].removeprefix("plan: ").split()
    run = lab.script("rebuild_range", *command, *expected, "--sign", "--apply")
    assert run.wait(30) == 0, run.communicate()
    log = lab.git(repo, "log", "--format=%G? %s", "other..main")
    assert log == "G Mine too\nG Mine", log
    assert not lab.git(repo, "status", "--short")


CASES = (
    commits_take_turns,
    commits_without_the_lock,
    verification_does_not_wait,
    stopped_git_keeps_the_turn,
    stopped_git_leaves_the_queue,
    commit_takes_its_paths_alone,
    staged_entry_stays,
    run_waits_for_another_signature,
    branch_moves_during_the_wait,
    branch_moves_during_the_prompt,
    two_runs_on_one_branch,
    locked_screen_holds_the_run,
    readings_of_this_mac,
    unsigned_commit,
    refusals_say_what_to_do,
    range_moves_to_a_new_base,
)


def attempt(case: Callable[[Lab], None]) -> None:
    """Run a case in a lab of its own."""
    with closing(Lab()) as lab:
        case(lab)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("cases", nargs="*", metavar="CASE", help="Default: all.")
    names = parser.parse_args().cases
    unknown = set(names) - {case.__name__ for case in CASES}
    if unknown:
        parser.error(f"No case has the name {', '.join(sorted(unknown))}.")
    cases = [case for case in CASES if not names or case.__name__ in names]
    failed = 0
    with ThreadPoolExecutor(4) as pool:
        for case, run in [(case, pool.submit(attempt, case)) for case in cases]:
            error = run.exception()
            print("FAIL" if error else "ok  ", case.__name__, flush=True)
            if error:
                failed += 1
                traceback.print_exception(error, file=sys.stdout)
    sys.exit(f"{failed} of {len(cases)} cases failed." if failed else 0)


if __name__ == "__main__":
    main()
