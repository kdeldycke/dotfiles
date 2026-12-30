# Copyright Kevin Deldycke <kevin@deldycke.com> and contributors.
#
# This program is Free Software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License
# as published by the Free Software Foundation; either version 2
# of the License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software
# Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA  02111-1307, USA.

# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""List what a Claude Code session did, read from its transcript.

A wrap-up needs facts that a summary of an earlier context can drop: what the
user asked, which files the session wrote, which repositories it changed, which
background commands still run, and what the last closing report listed. The
transcript keeps them all.

Usage: `uv run --script session_scan.py [TRANSCRIPT]`. Without a path, the
script reads the transcript of the session that runs it, which Claude Code
names in `CLAUDE_CODE_SESSION_ID`.

The file has no shebang line: `repomatic init` copies a skill without the
executable bit, and ruff reports a shebang line in a file that is not executable.

```{note}
The entry shapes are those of Claude Code `2.1.352`. The transcript format is
internal to Claude Code, so check them again after an upgrade:

- A message the user typed is a `user` entry whose `origin` is `human`.
- A message the user sent while a turn ran is an `attachment` entry of type
  `queued_command` whose `origin` is `human`. A search of the `user` entries
  misses it.
- The end notice of a background task is a `user` entry or a `queued_command`
  whose `origin` is `task-notification`.
- A spawned agent writes its own transcript, under the `subagents` folder that
  sits beside the transcript of the session.
```

```{caution}
The list of written files holds the targets of the editing tools only. A file
that a script or a shell command wrote is not in it.
```
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

COMMAND_RE = re.compile(
    r"<command-name>(?P<name>[^<]*)</command-name>"
    r"(?:.*?<command-args>(?P<args>[^<]*)</command-args>)?",
    re.DOTALL,
)
"""A slash command of the user, as a transcript stores it."""

GIT_CALL_RE = re.compile(
    r"""
    \bgit\s+-C\s+
    (?:'(?P<single>[^']*)'|"(?P<double>[^"]*)"|(?P<bare>\S+))
    (?:\s+(?:-c\s+\S+|-{1,2}[\w-]+(?:=\S+)?))*
    \s+(?P<subcommand>[a-z][a-z-]*)
    """,
    re.VERBOSE,
)
"""A `git -C {repository} {subcommand}` call inside a shell command.

Global options can stand between the repository and the subcommand.
"""

GIT_WRITE_SUBCOMMANDS = frozenset({
    "add",
    "am",
    "checkout",
    "checkout-index",
    "cherry-pick",
    "commit",
    "commit-tree",
    "merge",
    "mv",
    "pull",
    "push",
    "rebase",
    "reset",
    "restore",
    "revert",
    "rm",
    "switch",
    "update-index",
    "update-ref",
})
"""The `git` subcommands that change a repository in each of their forms.

A subcommand that also has a form that only reads, like `stash list` or
`clean --dry-run`, is left out: the list names a write only when it is one.
"""

MACHINE_PREFIXES = ("<local-command-", "<system-reminder>")
"""How a text starts when Claude Code wrote it into a `user` entry."""

NO_REPOSITORY = "(no repository)"
"""The group of the written files that no git repository holds."""

NOTICE_RE = re.compile(
    r"<task-id>(?P<task>[^<]+)</task-id>.*?<status>(?P<status>[^<]+)</status>",
    re.DOTALL,
)
"""The task and the status that the end notice of a background task names."""

REPORT_RE = re.compile(r"^(?:#+ )?\*{0,2}Left to do\b", re.MULTILINE)
"""The label that opens the second list of a closing report, in any style."""

SHELL_EXPANSION_RE = re.compile(r"[$`]")
"""A character that makes a shell word depend on the state of the shell."""

SKILL_NAME = "wrapup-session"
"""The skill that ends with a closing report. A plugin puts a prefix before it."""

TEMPORARY_ROOTS = (
    "/private/tmp",
    "/private/var/folders",
    "/tmp",
    "/var/folders",
    "/var/tmp",
)
"""Folders that hold temporary files, beside the one `tempfile` reports."""

WRITE_TOOLS = {
    "Edit": "file_path",
    "MultiEdit": "file_path",
    "NotebookEdit": "notebook_path",
    "Write": "file_path",
}
"""The input field that holds the target path, for each editing tool."""


@dataclass
class Scan:
    """What one session did, collected from its transcripts."""

    closing: bool = False
    """Whether the turn being read ran `SKILL_NAME`.

    An answer of any other turn can hold a list in the format of a closing report.
    """

    failed: set[str] = field(default_factory=set)
    """The ID of each tool call whose result is an error."""

    folders: list[str] = field(default_factory=list)
    """The working directories of the session, in the order it used them."""

    git_calls: dict[str, Counter[str]] = field(default_factory=dict)
    """The subcommands of the `git -C` calls, counted for each target."""

    jobs: dict[str, tuple[str, str]] = field(default_factory=dict)
    """Each background command as `(timestamp, command)`, by the ID of its call."""

    messages: list[tuple[str, str, str]] = field(default_factory=list)
    """Each message of the user, as `(timestamp, kind, text)`."""

    notices: dict[str, str] = field(default_factory=dict)
    """The status that each ended background task reported, by its task ID."""

    reports: list[tuple[str, str]] = field(default_factory=list)
    """Each answer that holds a closing report, as `(timestamp, text)`."""

    tasks: dict[str, str] = field(default_factory=dict)
    """The task ID of each background command, by the ID of its call."""

    writes: dict[str, str] = field(default_factory=dict)
    """The target path of each call of an editing tool, by the ID of the call."""


def mapping(value: object) -> dict[str, object]:
    """Return a JSON object as a dictionary, and any other value as an empty one."""
    return value if isinstance(value, dict) else {}


def blocks_of(content: object) -> list[dict[str, object]]:
    """Return the blocks of a message content, which is a string or a list."""
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict)]


def text_of(content: object) -> str:
    """Return the text of a message content, with the count of its images."""
    if isinstance(content, str):
        return content
    blocks = blocks_of(content)
    text = "\n".join(
        str(block.get("text", "")) for block in blocks if block.get("type") == "text"
    )
    images = sum(1 for block in blocks if block.get("type") == "image")
    return f"{text} [images: {images}]" if images else text


def shorten(text: str, width: int) -> str:
    """Put a text on one line, and cut it at a width.

    :param text: The text to print.
    :param width: The count of characters to keep, or `0` to keep them all.
    :return: The line, which names the count of characters it lost.
    """
    line = " ".join(text.split())
    if width and len(line) > width:
        return f"{line[:width]} [+{len(line) - width} characters]"
    return line


def read_entries(transcript: Path) -> Iterator[dict[str, object]]:
    """Yield each entry of a transcript, and skip a line that is no JSON object."""
    with transcript.open(encoding="UTF-8") as lines:
        for line in lines:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict):
                yield entry


def read_message(
    scan: Scan,
    stamp: str,
    kind: str,
    content: object,
    origin: object,
    *,
    main: bool,
) -> None:
    """Record a message of the user, or the end notice that its text holds.

    :param scan: The collection to fill.
    :param stamp: The timestamp of the entry.
    :param kind: `PROMPT` for a typed message, `MID-TURN` for a message sent
        while a turn ran.
    :param content: The content of the message.
    :param origin: The `origin` field, which names who sent the message.
    :param main: Whether the entry comes from the transcript of the session
        itself. The prompts of a spawned agent are not messages of the user.
    """
    text = text_of(content).strip()
    sender = mapping(origin).get("kind")
    if sender == "task-notification" or text.startswith("<task-notification>"):
        notice = NOTICE_RE.search(text)
        if notice:
            scan.notices[notice["task"]] = notice["status"]
        return
    if not main or sender not in {None, "human"}:
        return
    if text.startswith(MACHINE_PREFIXES):
        return
    command = COMMAND_RE.search(text)
    if command:
        kind = "COMMAND"
        text = f"{command['name']} {command['args'] or ''}".strip()
    if text:
        scan.messages.append((stamp, kind, text))
        # A message sent while a turn ran does not end that turn.
        if kind != "MID-TURN":
            scan.closing = bool(command and command["name"].endswith(SKILL_NAME))


def read_user(scan: Scan, entry: dict[str, object], stamp: str, *, main: bool) -> None:
    """Record what a `user` entry holds: the results of tool calls, or a message."""
    content = mapping(entry.get("message")).get("content")
    results = [
        block for block in blocks_of(content) if block.get("type") == "tool_result"
    ]
    if results:
        task = mapping(entry.get("toolUseResult")).get("backgroundTaskId")
        for block in results:
            call = str(block.get("tool_use_id", ""))
            if block.get("is_error"):
                scan.failed.add(call)
            if task:
                scan.tasks[call] = str(task)
        return
    if entry.get("isMeta") or entry.get("isCompactSummary"):
        return
    read_message(scan, stamp, "PROMPT", content, entry.get("origin"), main=main)


def read_assistant(
    scan: Scan, entry: dict[str, object], stamp: str, *, main: bool
) -> None:
    """Record the tool calls and the closing reports of an `assistant` entry."""
    folder = str(entry.get("cwd", ""))
    for block in blocks_of(mapping(entry.get("message")).get("content")):
        if block.get("type") == "text":
            text = str(block.get("text", ""))
            if main and scan.closing and REPORT_RE.search(text):
                scan.reports.append((stamp, text))
            continue
        if block.get("type") != "tool_use":
            continue
        call = str(block.get("id", ""))
        name = str(block.get("name", ""))
        tool_input = mapping(block.get("input"))
        if name in WRITE_TOOLS:
            target = tool_input.get(WRITE_TOOLS[name])
            if target:
                scan.writes[call] = str(target)
        elif name == "Bash":
            command = str(tool_input.get("command", ""))
            for match in GIT_CALL_RE.finditer(command):
                target = match["single"] or match["double"] or match["bare"] or ""
                if not SHELL_EXPANSION_RE.search(target):
                    # A relative target starts from the folder of the call.
                    target = os.path.join(folder, os.path.expanduser(target))
                calls = scan.git_calls.setdefault(target, Counter())
                calls[match["subcommand"]] += 1
            if tool_input.get("run_in_background"):
                scan.jobs[call] = (stamp, command)
        elif name == "Skill" and str(tool_input.get("skill")).endswith(SKILL_NAME):
            scan.closing = main


def scan_transcript(scan: Scan, transcript: Path, *, main: bool) -> None:
    """Read one transcript into a scan.

    :param scan: The collection to fill.
    :param transcript: The transcript of the session, or of an agent it spawned.
    :param main: Whether the transcript is the one of the session itself.
    """
    for entry in read_entries(transcript):
        stamp = str(entry.get("timestamp", ""))[:19]
        folder = entry.get("cwd")
        if main and isinstance(folder, str) and folder not in scan.folders:
            scan.folders.append(folder)
        kind = entry.get("type")
        if kind == "assistant":
            read_assistant(scan, entry, stamp, main=main)
        elif kind == "user":
            read_user(scan, entry, stamp, main=main)
        elif kind == "attachment":
            attachment = mapping(entry.get("attachment"))
            if attachment.get("type") == "queued_command":
                read_message(
                    scan,
                    stamp,
                    "MID-TURN",
                    attachment.get("prompt"),
                    attachment.get("origin"),
                    main=main,
                )


def default_transcript() -> Path | None:
    """Find the transcript of the Claude Code session that runs this script.

    :return: The transcript, or `None` outside a Claude Code session.
    """
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        return None
    home = os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    found = sorted(Path(home, "projects").glob(f"*/{session}.jsonl"))
    return found[0] if found else None


@cache
def repository_of(folder: Path) -> Path | None:
    """Find the root of the git repository that holds a folder.

    The folder can be gone: the search goes up to the first folder that holds
    a `.git` entry. A folder that the search cannot read counts as outside.

    :param folder: A resolved folder path.
    :return: The root of the repository, or `None` outside any repository.
    """
    for candidate in (folder, *folder.parents):
        try:
            if (candidate / ".git").exists():
                return candidate
        except OSError:
            continue
    return None


def temporary_roots() -> tuple[Path, ...]:
    """Return the resolved folders that hold temporary files on this machine."""
    roots = {*TEMPORARY_ROOTS, tempfile.gettempdir()}
    return tuple(sorted({Path(os.path.realpath(root)) for root in roots}))


def message_lines(scan: Scan, width: int) -> list[str]:
    """List each message of the user, oldest first."""
    return [
        f"{stamp}Z {kind:<8} {shorten(text, width)}"
        for stamp, kind, text in scan.messages
    ] or ["none"]


def written_lines(scan: Scan) -> list[str]:
    """List the files that the editing tools wrote, by repository.

    A file under no repository goes to its own group. When such a file sits
    under a temporary folder, the list gives only the count of its writes.
    """
    counts = Counter(
        Path(os.path.realpath(target))
        for call, target in scan.writes.items()
        if call not in scan.failed
    )
    roots = temporary_roots()
    groups: dict[str, list[str]] = {}
    temporary = 0
    for path, count in sorted(counts.items()):
        root = repository_of(path.parent)
        if root is not None:
            group = f"{root} (repository):"
        elif any(path.is_relative_to(base) for base in roots):
            temporary += count
            continue
        else:
            group = f"{NO_REPOSITORY}:"
        groups.setdefault(group, []).append(f"  {count:3d} {path}")
    lines: list[str] = []
    # The repositories come first, then the files that no repository holds.
    for group in sorted(groups, key=lambda name: (name.startswith("("), name)):
        lines += [group, *groups[group]]
    if temporary:
        lines.append(f"(writes to temporary files: {temporary})")
    return lines or ["none"]


def git_lines(scan: Scan) -> list[str]:
    """List each repository that a `git -C` call names, with its write subcommands."""
    repositories: dict[Path, Counter[str]] = {}
    unresolved = 0
    for target, subcommands in scan.git_calls.items():
        if SHELL_EXPANSION_RE.search(target):
            unresolved += subcommands.total()
            continue
        folder = Path(os.path.realpath(target))
        root = repository_of(folder) or folder
        repositories.setdefault(root, Counter()).update(subcommands)
    lines = []
    for root, subcommands in sorted(repositories.items()):
        writes = sorted(GIT_WRITE_SUBCOMMANDS & subcommands.keys())
        detail = f"writes: {', '.join(writes)}" if writes else "no write subcommand"
        lines.append(f"{root}: calls: {subcommands.total()}, {detail}")
    if unresolved:
        lines.append(
            f"(calls that name the repository with a shell expansion: {unresolved})"
        )
    return lines or ["none"]


def job_lines(scan: Scan, width: int) -> list[str]:
    """List each background command that has no end notice, then a tally."""
    started = [(call, scan.tasks[call]) for call in scan.jobs if call in scan.tasks]
    lines = []
    for call, task in started:
        if task not in scan.notices:
            stamp, command = scan.jobs[call]
            lines.append(f"{stamp}Z {task} {shorten(command, width)}")
    lines = lines or ["none"]
    if started:
        ended = Counter(
            scan.notices[task] for _call, task in started if task in scan.notices
        )
        tally = ", ".join(
            f"{count} {status}" for status, count in sorted(ended.items())
        )
        lines.append(f"({len(started)} started: {tally or 'none ended'})")
    return lines


def report_lines(scan: Scan, count: int) -> list[str]:
    """Print the newest closing reports in full, after the time of each one."""
    if not scan.reports:
        return ["none"]
    stamps = ", ".join(f"{stamp}Z" for stamp, _text in scan.reports)
    lines = [f"{len(scan.reports)} found, at: {stamps}"]
    for stamp, text in scan.reports[-count:] if count > 0 else []:
        lines += ["", f"--- {stamp}Z ---", text.strip()]
    return lines


def main() -> int:
    """Print the scan of one session, and return the exit code."""
    parser = argparse.ArgumentParser(
        description="List what a Claude Code session did, read from its transcript."
    )
    parser.add_argument(
        "transcript",
        nargs="?",
        type=Path,
        help="The transcript to read. Default: the one of the session that runs "
        "this script.",
    )
    parser.add_argument(
        "--reports",
        type=int,
        default=1,
        help="The count of closing reports to print in full. Default: 1.",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=300,
        help="The count of characters to print for a message or a command, "
        "0 for all. Default: 300.",
    )
    arguments = parser.parse_args()
    # A transcript holds any character, and a pipe on Windows is no UTF-8 stream.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="UTF-8", errors="replace")

    transcript = arguments.transcript or default_transcript()
    if transcript is None or not transcript.is_file():
        print(
            "No transcript found: pass the path of a Claude Code transcript.",
            file=sys.stderr,
        )
        return 2

    scan = Scan()
    scan_transcript(scan, transcript, main=True)
    agents_folder = transcript.with_suffix("") / "subagents"
    agents = (
        sorted(agents_folder.rglob("agent-*.jsonl")) if agents_folder.is_dir() else []
    )
    for agent in agents:
        scan_transcript(scan, agent, main=False)

    sections = (
        ("Messages of the user", message_lines(scan, arguments.width)),
        ("Files written by the editing tools", written_lines(scan)),
        ("Repositories of the git -C calls", git_lines(scan)),
        ("Background commands with no end notice", job_lines(scan, arguments.width)),
        ("Closing reports", report_lines(scan, arguments.reports)),
    )
    print(f"Transcript: {transcript}")
    print(f"Transcripts of spawned agents: {len(agents)}")
    print(f"Working directories: {', '.join(scan.folders) or 'none'}")
    for title, lines in sections:
        print()
        print(f"== {title} ==")
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
