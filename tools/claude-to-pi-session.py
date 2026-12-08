#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Convert Claude Code transcripts into pi session files.

Claude Code stores one session as JSONL under
`~/.claude/projects/--<cwd>--/<session-uuid>.jsonl`. pi stores one session as
JSONL under `~/.pi/agent/sessions/--<cwd>--/<timestamp>_<session-id>.jsonl`,
with a version 3 header and a tree of entries linked by `id`/`parentId`.

The two formats disagree on eight points this script resolves:

1. Claude Code writes one API response as several rows sharing a `message.id`,
   one row per content block, and it interleaves tool results between them. pi
   stores one `assistant` message per response, so rows of one `message.id` are
   merged and the results they produced are held back and emitted after it.
2. Claude Code parents parallel tool results to different ancestors, which
   yields several leaves. pi chains parallel tool results linearly, so this
   script emits a single chain in conversation order.
3. Claude Code records Anthropic usage field names. pi records `Usage` with
   `input`/`output`/`cacheRead`/`cacheWrite` plus a `cost` breakdown. Rates
   come from the pi-ai model catalogue when it is reachable, else cost is zero.
   A reachable catalogue can still list no cost for a model: that model costs
   zero too, and the report names it.
4. These models' reasoning arrives encrypted: the thinking block carries an
   empty text field and only a signature blob, and Claude Code persists that
   verbatim (older transcripts keep readable thinking text, so the emptiness
   is the API's, not the writer's). The block keeps that shape, which is the
   one pi-ai stores for it, so pi replays the block as the API returned it.
   The signature binds the block to Claude Code's prompt. For a model whose
   catalogue entry sets `supportsMidConvoEffort`, pi asks the API to drop a
   block whose prompt prefix differs (`block_binding`), so a resumed session
   does not fail on it. A block holding neither text nor signature is
   dropped. A response holding only thinking, which a cut stream leaves, is
   marked aborted: pi shows it and does not replay it.
5. Claude Code keeps internal rows (`attachment`, `system`, `cost-state`,
   `bridge-session`, title and mode markers). Except for the compact
   boundaries of point 7, they carry no conversation content, so they are
   dropped and counted in the report. A transcript that holds nothing else,
   like the one-row stub a Remote Control bridge leaves, has no session to
   write.
6. Claude Code can write a row a second time, later in the file, with the same
   uuid and message and only new metadata (`promptId`, `slug`, `parentUuid`).
   The first copy is kept and the repeat is counted in the report. pi walks
   parent links from the leaf to the root, so two entries sharing an id close
   a loop that pi cannot load; every entry id is unique for that reason.
7. Claude Code compacts a long session in place: a `compact_boundary` system
   row, then a user row flagged `isCompactSummary` that holds the summary.
   The boundary's `compactMetadata` lists the messages kept after it. Each
   boundary becomes a pi `compaction` entry with that summary, and its
   `firstKeptEntryId` names the first kept message. pi then sends the model
   the context that Claude Code sent, not the whole history.
8. Claude Code records a failed request, like a usage limit or a cut stream,
   as an assistant row flagged `isApiErrorMessage`, under the model
   `<synthetic>`. It becomes a pi assistant message with the `error` stop
   reason, which pi shows and does not replay. It names the model of the
   last real response, because pi restores the model of a session from its
   last assistant message.

With --all the script converts every transcript in `~/.claude/projects/`,
except the sessions still in use: one that a running Claude Code process holds,
as `~/.claude/sessions/` registers them, and one whose transcript changed
within the cooldown period (--cooldown-days), as it may still resume in Claude
Code. --entrypoint, repeatable, limits --all to the transcripts of the clients
it names. Claude Code stamps each row with the client that wrote it (`cli` for
the terminal, `sdk-cli` for a non-interactive run like `claude --print`,
`claude-desktop` for the Code tab of Claude Desktop, `local-agent` for
Cowork), and a transcript matches when any of its rows does, so a session
resumed from another client matches both.

--all also reads the transcripts Cowork keeps for each session, in a Claude
Code store of its own under
`~/Library/Application Support/Claude/local-agent-mode-sessions/`. Desktop's
record of the session, a JSON file beside the session's folder, supplies the
title and the pi working directory: the first host folder the session
connected (`userSelectedFolders`), so pi lists it among that folder's
sessions. A session without a connected folder keeps the path it ran in, like
a path inside the Cowork virtual machine.

With --trash-source the script moves the migrated session's Claude Code
artifacts to the Trash through the `trash` CLI, and only once the pi file holds
the conversion: the transcript, its session directory (tool results, and the
subagent transcripts this script does not convert), the session title, the
session-env marker, the session tasks directory, and the wrapup-nudge marker
when it names this session. Shared files that only reference the session (the
prompt history, the global config and its backups) are left in place: other
sessions write them too, and the references age out on their own. Trashing
always goes through `trash`, never `rm`, so a mistaken import stays
recoverable, and the script trashes nothing at all when the CLI is missing. A
Cowork transcript is never trashed: Desktop still lists its session.

Entry ids derive from the Claude row uuid, so re-running the script on one
transcript writes byte-identical output. A destination that already starts
with that output counts as migrated and is not written again, so the entries
pi appends when the session continues there survive a re-run. A destination
that the output extends, as when the source grew since, is rewritten. A
destination holding anything else is left alone unless --force is passed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Claude Code tool name -> pi tool name. Only a tool whose arguments pi reads
# with the same keys belongs here: pi renders a mapped name with its own
# renderer, and a mismatched argument shape renders worse than a generic one.
TOOL_NAME_MAP = {"Bash": "bash"}

# Anthropic `stop_reason` -> pi `StopReason`.
STOP_REASON_MAP = {
    "end_turn": "stop",
    "max_tokens": "length",
    "pause_turn": "stop",
    "refusal": "error",
    "stop_sequence": "stop",
    "tool_use": "toolUse",
}

# Text that pi-ai stores for a `redacted_thinking` block, so an imported one
# renders like a native one.
REDACTED_THINKING_PLACEHOLDER = "[Reasoning redacted]"

# Shapes the pi package takes under an install prefix.
PI_PACKAGE_NAME = "@earendil-works/pi-coding-agent"
PI_PACKAGE_LAYOUTS = (
    ("lib", "node_modules"),
    ("libexec", "lib", "node_modules"),
    ("node_modules",),
)

# Where Claude Desktop keeps Cowork sessions, under the home directory.
COWORK_STORE = ("Library", "Application Support", "Claude", "local-agent-mode-sessions")

# A transcript modified within this many days belongs to a session that may
# still resume in Claude Code, so --all leaves it in place.
DEFAULT_COOLDOWN_DAYS = 21


def entry_id(seed: str) -> str:
    """Return a deterministic 8-char hex entry id for `seed`."""
    return hashlib.md5(seed.encode("UTF-8")).hexdigest()[:8]


def parse_timestamp(value: str) -> int:
    """Return Unix milliseconds for an ISO 8601 timestamp."""
    return int(datetime.fromisoformat(value).timestamp() * 1000)


def read_transcript(path: Path) -> list[dict]:
    """Return every JSON row of a Claude Code transcript."""
    rows = []
    with path.open(encoding="UTF-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def pi_install_root() -> Path | None:
    """Return the pi package root, or None when pi is not on PATH."""
    resolved = shutil.which("pi")
    if not resolved:
        return None
    target = Path(os.path.realpath(resolved))
    for parent in target.parents:
        for layout in PI_PACKAGE_LAYOUTS:
            candidate = parent.joinpath(*layout) / PI_PACKAGE_NAME
            if candidate.is_dir():
                return candidate
    return None


def model_rates(provider: str, model_id: str) -> tuple[dict | None, bool]:
    """Return `(rates, reachable)` from the bundled pi-ai catalogue.

    `reachable` is False when the catalogue cannot be read at all. Rates is
    None with `reachable` True when the catalogue is fine but lists no cost
    for the model.
    """
    root = pi_install_root()
    if root is None:
        return None, False
    catalog = (
        root
        / "node_modules"
        / "@earendil-works"
        / "pi-ai"
        / "dist"
        / "providers"
        / "data"
        / f"{provider}.json"
    )
    if not catalog.is_file():
        return None, False
    try:
        payload = json.loads(catalog.read_text(encoding="UTF-8"))
    except (OSError, json.JSONDecodeError):
        return None, False
    # The catalogue keys a model by `<type>:<id>`, like `chat:claude-opus-5-5`,
    # so match on the `id` field.
    for api_models in payload.values():
        if not isinstance(api_models, dict):
            continue
        for model in api_models.values():
            if isinstance(model, dict) and model.get("id") == model_id:
                cost = model.get("cost")
                if isinstance(cost, dict):
                    return cost, True
    return None, True


def build_usage(raw: dict, rates: dict | None) -> dict:
    """Return a pi `Usage` object built from an Anthropic `usage` object."""
    cache_write = raw.get("cache_creation_input_tokens") or 0
    long_write = (raw.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0
    usage = {
        "input": raw.get("input_tokens") or 0,
        "output": raw.get("output_tokens") or 0,
        "cacheRead": raw.get("cache_read_input_tokens") or 0,
        "cacheWrite": cache_write,
        "totalTokens": 0,
    }
    if long_write:
        usage["cacheWrite1h"] = long_write
    thinking = (raw.get("output_tokens_details") or {}).get("thinking_tokens")
    if thinking is not None:
        usage["reasoning"] = thinking
    usage["totalTokens"] = (
        usage["input"] + usage["output"] + usage["cacheRead"] + usage["cacheWrite"]
    )
    rates = rates or {}
    input_rate = rates.get("input", 0)
    short_write = cache_write - long_write
    cost = {
        "input": rates.get("input", 0) / 1_000_000 * usage["input"],
        "output": rates.get("output", 0) / 1_000_000 * usage["output"],
        "cacheRead": rates.get("cacheRead", 0) / 1_000_000 * usage["cacheRead"],
        # Anthropic bills a 1h cache write at twice the base input rate.
        "cacheWrite": (
            rates.get("cacheWrite", 0) * short_write + input_rate * 2 * long_write
        )
        / 1_000_000,
    }
    cost["total"] = (
        cost["input"] + cost["output"] + cost["cacheRead"] + cost["cacheWrite"]
    )
    usage["cost"] = cost
    return usage


def image_block(block: dict) -> dict | None:
    """Return a pi `ImageContent` block for a Claude image block."""
    source = block.get("source") or {}
    if source.get("type") != "base64":
        return None
    return {
        "type": "image",
        "data": source.get("data", ""),
        "mimeType": source.get("media_type", "image/png"),
    }


def content_blocks(value) -> list[dict]:
    """Return pi text and image blocks for Claude message content."""
    if isinstance(value, str):
        return [{"type": "text", "text": value}] if value else []
    blocks: list[dict] = []
    for block in value or []:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "text":
            if block.get("text"):
                blocks.append({"type": "text", "text": block["text"]})
        elif kind == "image":
            image = image_block(block)
            if image:
                blocks.append(image)
        else:
            # A block pi has no type for (Claude Code's `tool_reference`, for
            # one) still carries what the model read, so keep it as text.
            blocks.append({
                "type": "text",
                "text": json.dumps(block, ensure_ascii=False),
            })
    return blocks


def text_of(value) -> str:
    """Return the text of Claude message content, one paragraph per block."""
    if isinstance(value, str):
        return value
    return "\n\n".join(
        str(block["text"])
        for block in value or []
        if isinstance(block, dict) and block.get("type") == "text" and block.get("text")
    )


def is_compact_boundary(row: dict) -> bool:
    """Return whether a row marks the point where Claude Code compacted."""
    return bool(
        row.get("type") == "system" and row.get("subtype") == "compact_boundary"
    )


def compaction_summaries(rows: list[dict]) -> dict[str, dict]:
    """Return the summary row of each compact boundary, keyed by its uuid.

    Claude Code writes the summary as the first user row flagged
    `isCompactSummary` after the boundary, with attachment rows in between.
    """
    summaries: dict[str, dict] = {}
    boundary: str | None = None
    for row in rows:
        if is_compact_boundary(row):
            boundary = row.get("uuid")
        elif boundary and row.get("isCompactSummary"):
            summaries[boundary] = row
            boundary = None
    return summaries


def session_title(rows: list[dict], session_id: str | None) -> str | None:
    """Return the display title Claude Code recorded for this session."""
    if session_id:
        title_file = Path.home() / ".claude" / "session-titles" / session_id
        if title_file.is_file():
            title = title_file.read_text(encoding="UTF-8").strip()
            if title:
                return title
    for row in reversed(rows):
        if row.get("type") == "custom-title" and row.get("customTitle"):
            return str(row["customTitle"]).strip()
    return None


def session_dir_for(cwd: str, agent_dir: Path) -> Path:
    """Return pi's session directory for a working directory."""
    stripped = re.sub(r"^[/\\]", "", cwd)
    safe = re.sub(r"[/\\:]", "-", stripped)
    return agent_dir / "sessions" / f"--{safe}--"


def claude_transcripts() -> list[Path]:
    """Return every session transcript of Claude Code, then of Cowork.

    A subagent transcript sits one level deeper, in its parent session's
    directory, and is not a session of its own.
    """
    projects = Path.home() / ".claude" / "projects"
    cowork = Path.home().joinpath(*COWORK_STORE)
    return sorted(projects.glob("*/*.jsonl")) + sorted(
        cowork.glob("**/.claude/projects/*/*.jsonl")
    )


def cowork_record(transcript: Path) -> dict | None:
    """Return Desktop's record of the Cowork session that wrote `transcript`.

    Cowork gives each session a folder holding its own `.claude` directory, and
    Desktop describes the session in a JSON file beside that folder. Return None
    for a transcript outside the Cowork store, and an empty dict when the record
    is missing or unreadable.
    """
    store = Path.home().joinpath(*COWORK_STORE)
    if not transcript.resolve().is_relative_to(store.resolve()):
        return None
    session_dir = transcript.parents[3]
    record = session_dir.parent / f"{session_dir.name}.json"
    try:
        data = json.loads(record.read_text(encoding="UTF-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def transcript_entrypoints(rows: list[dict]) -> set[str]:
    """Return the clients that wrote a transcript, from its `entrypoint` stamps."""
    return {row["entrypoint"] for row in rows if isinstance(row.get("entrypoint"), str)}


def pid_exists(pid: int) -> bool:
    """Return whether a process with this pid exists."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # The process exists, but this script may not signal it: a coding
        # agent's sandbox denies signals, and so does another user's process.
        return True
    return True


def running_sessions() -> dict[str, int]:
    """Return the pid of the running Claude Code process holding each session.

    Claude Code registers each process in `~/.claude/sessions/<pid>.json`, with
    the id of its current session. A file whose process is gone is stale and
    skipped. A file whose pid now belongs to another process still counts: it
    holds back one session too many, never one too few.
    """
    sessions: dict[str, int] = {}
    for path in (Path.home() / ".claude" / "sessions").glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="UTF-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        pid, session_id = data.get("pid"), data.get("sessionId")
        if isinstance(pid, int) and isinstance(session_id, str) and pid_exists(pid):
            sessions[session_id] = pid
    return sessions


def claude_session_artifacts(transcript: Path, session_id: str) -> list[Path]:
    """Return every `~/.claude` path holding artifacts of this one session.

    Only paths whose name, or content in the case of the nudge marker, ties
    them to `session_id` qualify. Shared files that merely reference the
    session are deliberately excluded: other sessions write them too.
    """
    claude = Path.home() / ".claude"
    artifacts: list[Path] = []
    # The transcript and its session directory belong to this session only
    # when they sit in the standard project store a live Claude Code session
    # would have written them to. A transcript passed from elsewhere
    # is a copy the caller owns, so it is not the script's to delete.
    if transcript.parent.parent.resolve() == (claude / "projects").resolve():
        artifacts.extend([transcript, transcript.parent / session_id])
    # Claude Code names the tasks directory after the session's first uuid
    # group, not the full id.
    artifacts.extend([
        claude / "session-titles" / session_id,
        claude / "session-env" / session_id,
        claude / "tasks" / f"session-{session_id.split('-', maxsplit=1)[0]}",
    ])
    nudge = claude / "debug" / "wrapup-session-nudge.last"
    if nudge.is_file():
        content = nudge.read_text(encoding="UTF-8").split()
        # The marker is "<session-id> <timestamp>" for whichever session the
        # wrapup nudge last fired on, so it belongs here only by content.
        if content and content[0] == session_id:
            artifacts.append(nudge)
    return [path for path in artifacts if path.exists()]


def trash_source(artifacts: list[Path]) -> list[Path]:
    """Move artifacts to the Trash through the `trash` CLI and return them.

    The script never calls `rm`: a move it should not have made stays
    recoverable from the Trash, and a missing `trash` CLI means nothing is
    trashed at all rather than deleted unrecoverably.
    """
    trash = shutil.which("trash")
    if trash is None:
        raise FileNotFoundError(
            "the `trash` CLI is required for --trash-source; nothing was trashed"
        )
    # One call per session, as --all can trash thousands of paths.
    subprocess.run([trash, *(str(path) for path in artifacts)], check=True)
    return artifacts


class SessionWriter:
    """Accumulate pi session entries as one linear chain."""

    def __init__(self, header: dict) -> None:
        self.entries: list[dict] = [header]
        self.parent_id: str | None = None
        self.used_ids: set[str] = set()

    def _append(self, entry_type: str, stamp: str, seed: str, fields: dict) -> str:
        """Append one entry after the current leaf and return its id."""
        new_id = entry_id(seed)
        attempt = 1
        while new_id in self.used_ids:
            attempt += 1
            new_id = entry_id(f"{seed}#{attempt}")
        self.used_ids.add(new_id)
        self.entries.append({
            "type": entry_type,
            "id": new_id,
            "parentId": self.parent_id,
            "timestamp": stamp,
            **fields,
        })
        self.parent_id = new_id
        return new_id

    def append_message(self, stamp: str, seed: str, message: dict) -> str:
        """Append one `message` entry and return its id."""
        return self._append("message", stamp, seed, {"message": message})

    def append_session_info(self, stamp: str, seed: str, name: str) -> str:
        """Append one `session_info` entry and return its id."""
        return self._append("session_info", stamp, seed, {"name": name})

    def append_compaction(
        self,
        stamp: str,
        seed: str,
        summary: str,
        first_kept: str | None,
        tokens_before: int,
    ) -> str:
        """Append one `compaction` entry and return its id.

        A compaction that keeps no message names itself as its first kept
        entry, as pi records it.
        """
        new_id = self._append(
            "compaction",
            stamp,
            seed,
            {
                "summary": summary,
                "firstKeptEntryId": first_kept,
                "tokensBefore": tokens_before,
            },
        )
        if first_kept is None:
            self.entries[-1]["firstKeptEntryId"] = new_id
        return new_id


def convert(
    rows: list[dict], *, cwd: str | None = None, title: str | None = None
) -> tuple[list[dict], dict]:
    """Return pi session entries and a conversion report for `rows`.

    `cwd` and `title` replace the working directory and the title that the rows
    record, as a Cowork session needs.
    """
    report: dict = {
        "skipped": {},
        "dropped": 0,
        "duplicates": 0,
        "compactions": 0,
        "errors": 0,
        "tools": {},
        "rates_missing": [],
        "catalog_unreachable": False,
    }

    session_id = next((r["sessionId"] for r in rows if r.get("sessionId")), None)
    if cwd is None:
        cwds = [r["cwd"] for r in rows if isinstance(r.get("cwd"), str)]
        cwd = max(set(cwds), key=cwds.count) if cwds else str(Path.cwd())
    stamps = [r["timestamp"] for r in rows if isinstance(r.get("timestamp"), str)]
    first_stamp = min(stamps) if stamps else datetime.now(UTC).isoformat()

    for row in rows:
        kind = row.get("type")
        if kind not in ("user", "assistant") and not is_compact_boundary(row):
            report["skipped"][kind] = report["skipped"].get(kind, 0) + 1

    # Conversation rows and compact boundaries. Claude Code marks injected
    # context with `isMeta`.
    convo = [
        row
        for row in rows
        if is_compact_boundary(row)
        or (
            row.get("type") in ("user", "assistant")
            and row.get("message")
            and not row.get("isMeta")
        )
    ]
    # A row written again under its uuid with the same message is a repeat.
    first_messages: dict[str, dict | None] = {}
    unique = []
    for row in convo:
        uuid = row.get("uuid")
        if uuid in first_messages and first_messages[uuid] == row.get("message"):
            report["duplicates"] += 1
            continue
        if uuid and uuid not in first_messages:
            first_messages[uuid] = row.get("message")
        unique.append(row)
    convo = unique

    # Tool name lookup, so a tool result can name the tool that produced it.
    tool_names: dict[str, str] = {}
    for row in convo:
        if row["type"] == "assistant":
            for block in row["message"].get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    tool_names[block["id"]] = block.get("name", "unknown")

    writer = SessionWriter({
        "type": "session",
        "version": 3,
        "id": session_id,
        "timestamp": first_stamp,
        "cwd": cwd,
    })
    title = title or session_title(rows, session_id)
    if title:
        writer.append_session_info(first_stamp, f"{session_id}:title", title)
    report["title"] = title

    rates_cache: dict[str, dict | None] = {}
    group: dict | None = None
    summaries = compaction_summaries(convo)
    consumed = {row.get("uuid") for row in summaries.values()}
    # The pi entry holding each Claude row, so a compaction can name the first
    # message it keeps. A tool result maps to the response that called the
    # tool, as a kept range must not open on a result without its call.
    row_entries: dict[str, str] = {}
    last_response: str | None = None
    # Model of the last real response, which a failed request is filed under.
    response_model = next(
        (
            row["message"]["model"]
            for row in convo
            if row["type"] == "assistant"
            and not row.get("isApiErrorMessage")
            and isinstance(row["message"].get("model"), str)
        ),
        "unknown",
    )

    def emit_result(row: dict, result: dict, position: int) -> None:
        """Write one tool result entry."""
        name = tool_names.get(result.get("tool_use_id") or "", "unknown")
        report["tools"][name] = report["tools"].get(name, 0) + 1
        result_id = writer.append_message(
            row["timestamp"],
            f"{row.get('uuid', 'row')}:result{position}",
            {
                "role": "toolResult",
                "toolCallId": result.get("tool_use_id", ""),
                "toolName": TOOL_NAME_MAP.get(name, name),
                "content": content_blocks(result.get("content")),
                "isError": bool(result.get("is_error")),
                "timestamp": parse_timestamp(row["timestamp"]),
            },
        )
        row_entries[row.get("uuid") or ""] = last_response or result_id

    def flush_group() -> None:
        """Write the merged assistant message, then the results it produced."""
        nonlocal group, last_response, response_model
        if group is None:
            return
        content: list[dict] = []
        for member in group["members"]:
            for block in member["message"].get("content") or []:
                kind = block.get("type")
                if kind == "text" and block.get("text"):
                    content.append({"type": "text", "text": block["text"]})
                elif kind == "thinking" and (
                    (block.get("thinking") or "").strip() or block.get("signature")
                ):
                    # Empty text with a signature is reasoning the API returned
                    # encrypted. pi-ai stores such a block in this same shape.
                    thinking: dict = {
                        "type": "thinking",
                        "thinking": block.get("thinking") or "",
                    }
                    if block.get("signature"):
                        thinking["thinkingSignature"] = block["signature"]
                    content.append(thinking)
                elif kind == "redacted_thinking" and block.get("data"):
                    content.append({
                        "type": "thinking",
                        "thinking": REDACTED_THINKING_PLACEHOLDER,
                        "redacted": True,
                        "thinkingSignature": block["data"],
                    })
                elif kind == "tool_use":
                    name = block.get("name", "unknown")
                    content.append({
                        "type": "toolCall",
                        "id": block.get("id", ""),
                        "name": TOOL_NAME_MAP.get(name, name),
                        "arguments": block.get("input") or {},
                    })
        held = group["results"]
        if not content:
            report["dropped"] += 1 + len(held)
            group = None
            return
        last = group["members"][-1]
        provider = "anthropic"
        model_id = group["members"][0]["message"].get("model", "unknown")
        if model_id not in rates_cache:
            rates, reachable = model_rates(provider, model_id)
            if not reachable:
                report["catalog_unreachable"] = True
            elif rates is None and model_id not in report["rates_missing"]:
                report["rates_missing"].append(model_id)
            rates_cache[model_id] = rates
        stop_reason = next(
            (
                m["message"].get("stop_reason")
                for m in reversed(group["members"])
                if m["message"].get("stop_reason")
            ),
            None,
        )
        stop = STOP_REASON_MAP.get(stop_reason or "", "stop")
        if not any(block["type"] in ("text", "toolCall") for block in content):
            # Only thinking: the stream stopped before the reply, as a cut
            # connection leaves it. pi does not replay an aborted message.
            stop = "aborted"
        message = {
            "role": "assistant",
            "content": content,
            "api": "anthropic-messages",
            "provider": provider,
            "model": model_id,
            "responseId": group["message_id"],
            "usage": build_usage(
                last["message"].get("usage") or {}, rates_cache[model_id]
            ),
            "stopReason": stop,
            "timestamp": parse_timestamp(last["timestamp"]),
        }
        if last.get("effort"):
            message["providerThinkingLevel"] = last["effort"]
        last_response = writer.append_message(
            last["timestamp"], f"{group['uuid']}:assistant", message
        )
        response_model = model_id
        for member in group["members"]:
            row_entries[member.get("uuid") or ""] = last_response
        for row, result, position in held:
            emit_result(row, result, position)
        group = None

    def emit_error(row: dict) -> None:
        """Write a failed request as an assistant message pi does not replay."""
        row_entries[row.get("uuid") or ""] = writer.append_message(
            row["timestamp"],
            f"{row.get('uuid', 'row')}:error",
            {
                "role": "assistant",
                "content": [],
                "api": "anthropic-messages",
                "provider": "anthropic",
                "model": response_model,
                "usage": build_usage({}, None),
                "stopReason": "error",
                "errorMessage": text_of(row["message"].get("content"))
                or "Request failed",
                "timestamp": parse_timestamp(row["timestamp"]),
            },
        )
        report["errors"] += 1

    def emit_compaction(row: dict) -> None:
        """Write a compact boundary as a compaction that keeps what Claude kept."""
        summary = summaries.get(row.get("uuid") or "")
        if summary is None:
            report["skipped"]["compact_boundary"] = (
                report["skipped"].get("compact_boundary", 0) + 1
            )
            return
        meta = row.get("compactMetadata") or {}
        preserved = [(meta.get("preservedSegment") or {}).get("headUuid")]
        preserved += (meta.get("preservedMessages") or {}).get("allUuids") or []
        first_kept = next(
            (
                row_entries[uuid]
                for uuid in preserved
                if isinstance(uuid, str) and uuid in row_entries
            ),
            None,
        )
        writer.append_compaction(
            row["timestamp"],
            f"{row.get('uuid')}:compaction",
            text_of(summary["message"].get("content")),
            first_kept,
            meta.get("preTokens") or 0,
        )
        report["compactions"] += 1

    for row in convo:
        if is_compact_boundary(row):
            flush_group()
            emit_compaction(row)
            continue
        if row.get("isApiErrorMessage"):
            flush_group()
            emit_error(row)
            continue
        if row.get("isCompactSummary") and row.get("uuid") in consumed:
            continue
        if row["type"] == "assistant":
            message_id = row["message"].get("id")
            if group is not None and group["message_id"] != message_id:
                flush_group()
            if group is None:
                group = {
                    "message_id": message_id,
                    "members": [row],
                    "results": [],
                    "uuid": row.get("uuid", "row"),
                }
            else:
                group["members"].append(row)
            continue

        results = (
            [
                block
                for block in (row["message"].get("content") or [])
                if isinstance(block, dict) and block.get("type") == "tool_result"
            ]
            if isinstance(row["message"].get("content"), list)
            else []
        )
        if results and group is not None:
            # Claude Code writes a result before the response that produced it
            # is complete, so hold it until the merged message is written.
            for position, result in enumerate(results):
                group["results"].append((row, result, position))
            continue
        flush_group()
        for position, result in enumerate(results):
            emit_result(row, result, position)
        if not results:
            blocks = content_blocks(row["message"].get("content"))
            if blocks:
                row_entries[row.get("uuid") or ""] = writer.append_message(
                    row["timestamp"],
                    f"{row.get('uuid', 'row')}:user",
                    {
                        "role": "user",
                        "content": blocks,
                        "timestamp": parse_timestamp(row["timestamp"]),
                    },
                )
            else:
                report["dropped"] += 1
    flush_group()

    report["cwd"] = cwd
    report["session_id"] = session_id
    report["first_timestamp"] = first_stamp
    report["last_timestamp"] = max((r["timestamp"] for r in convo), default=first_stamp)
    return writer.entries, report


def session_bytes(entries: list[dict]) -> bytes:
    """Return entries in pi's JSONL session format.

    A lone surrogate, like half an emoji that a cut left in a message, has no
    UTF-8 form. An entry holding one is written with JSON's `\\u` escapes, which
    pi reads back as the same string.
    """
    lines = []
    for entry in entries:
        try:
            lines.append(json.dumps(entry, ensure_ascii=False).encode("UTF-8"))
        except UnicodeEncodeError:
            lines.append(json.dumps(entry).encode("UTF-8"))
    return b"".join(line + b"\n" for line in lines)


def write_session(payload: bytes, destination: Path, mtime_ms: int) -> None:
    """Write a session file and backdate it to the session activity."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)
    # pi picks the session to continue by modification time, so an imported
    # archive must not outdate the sessions recorded after it.
    seconds = mtime_ms / 1000
    os.utime(destination, (seconds, seconds))


def migrate(
    transcript: Path,
    rows: list[dict],
    agent_dir: Path,
    output: Path | None = None,
    *,
    force: bool = False,
    trash: bool = False,
) -> tuple[list[dict], dict]:
    """Convert one transcript to a pi session file, then trash it if asked.

    `rows` are the rows of `transcript`, as `read_transcript` returns them.
    Return the entries and the report. The report's `status` is `written`,
    `migrated` when the destination already starts with this conversion,
    `updated` when the conversion extends the destination, `conflict` when the
    destination holds anything else and `force` is off, `invalid` when the
    transcript holds no session id to name the file, or `empty` when it holds
    no conversation. Only a `written`, `migrated` or `updated` session is
    trashed, and never a Cowork one.
    """
    record = cowork_record(transcript)
    folders = (record or {}).get("userSelectedFolders")
    folder = folders[0] if isinstance(folders, list) and folders else None
    desktop_title = (record or {}).get("title")
    entries, report = convert(
        rows,
        cwd=folder if isinstance(folder, str) else None,
        title=desktop_title if isinstance(desktop_title, str) else None,
    )
    report["cowork"] = record is not None
    if not report.get("session_id"):
        report["status"] = "invalid"
        return entries, report
    if not any(entry["type"] == "message" for entry in entries):
        report["status"] = "empty"
        return entries, report
    stamp = report["first_timestamp"].replace(":", "-").replace(".", "-")
    destination = (
        output
        or session_dir_for(report["cwd"], agent_dir)
        / f"{stamp}_{report['session_id']}.jsonl"
    )
    report["destination"] = destination
    payload = session_bytes(entries)
    existing = destination.read_bytes() if destination.exists() else None
    if existing is None:
        status = "written"
    elif existing.startswith(payload):
        status = "migrated"
    elif payload.startswith(existing):
        # The source grew since the last run, and pi added nothing.
        status = "updated"
    elif force:
        status = "written"
    else:
        report["status"] = "conflict"
        return entries, report
    if status != "migrated":
        write_session(payload, destination, parse_timestamp(report["last_timestamp"]))
    report["status"] = status
    report["trashed"] = []
    if trash and not report["cowork"]:
        artifacts = claude_session_artifacts(transcript, report["session_id"])
        if artifacts:
            try:
                report["trashed"] = trash_source(artifacts)
            except (FileNotFoundError, subprocess.CalledProcessError) as error:
                report["trash_error"] = str(error)
    return entries, report


def print_report(entries: list[dict], report: dict) -> None:
    """Print what the pi session of one transcript holds."""
    roles: dict[str, int] = {}
    cost = 0.0
    for entry in entries:
        if entry["type"] != "message":
            continue
        message = entry["message"]
        roles[message["role"]] = roles.get(message["role"], 0) + 1
        cost += message.get("usage", {}).get("cost", {}).get("total", 0.0)
    counts = ", ".join(f"{k}={v}" for k, v in sorted(roles.items()))
    print(f"  entries: {len(entries)} ({counts})")
    print(f"  title: {report['title']}")
    print(f"  cwd: {report['cwd']}")
    print(f"  span: {report['first_timestamp']} .. {report['last_timestamp']}")
    print(f"  tool results: {report['tools']}")
    print(f"  dropped rows: {report['dropped']} (no content pi can render)")
    print(f"  repeated rows: {report['duplicates']} (kept once)")
    print(f"  compactions: {report['compactions']} (the model sees the last one)")
    print(f"  failed requests: {report['errors']} (shown, not replayed)")
    print(f"  skipped row types: {report['skipped']}")
    if report["catalog_unreachable"]:
        print("  cost: not computed (pi-ai catalogue unreachable)")
    else:
        print(f"  cost: ${cost:.4f}")
        if report["rates_missing"]:
            print(
                "  no rates for "
                + ", ".join(report["rates_missing"])
                + " in the pi-ai catalogue: their usage costs $0"
            )


def migrate_all(
    agent_dir: Path,
    cooldown_days: int,
    entrypoints: set[str],
    *,
    force: bool,
    trash: bool,
) -> int:
    """Convert the transcript of every session no longer in use, one line each.

    An empty `entrypoints` takes the transcripts of every client.
    """
    transcripts = claude_transcripts()
    running = running_sessions()
    # Claude Code appends to the transcript on every turn, so its modification
    # time is the last activity of the session.
    cutoff = (datetime.now(UTC) - timedelta(days=cooldown_days)).timestamp()
    tally: dict[str, int] = {}
    rates_missing: set[str] = set()
    catalog_unreachable = False
    held_open = recent = other_clients = trash_failures = 0
    for transcript in transcripts:
        pid = running.get(transcript.stem)
        if pid is not None:
            held_open += 1
            print(f"open: {transcript} (pid {pid})")
            continue
        if transcript.stat().st_mtime >= cutoff:
            recent += 1
            continue
        try:
            rows = read_transcript(transcript)
            if entrypoints and not entrypoints & transcript_entrypoints(rows):
                other_clients += 1
                continue
            _, report = migrate(transcript, rows, agent_dir, force=force, trash=trash)
        except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
            # A transcript that cannot be read, or that holds a row of an
            # unexpected shape, must not stop the others.
            tally["error"] = tally.get("error", 0) + 1
            print(f"error: {transcript}: {error}")
            continue
        status = report["status"]
        tally[status] = tally.get(status, 0) + 1
        rates_missing.update(report["rates_missing"])
        catalog_unreachable = catalog_unreachable or report["catalog_unreachable"]
        line = f"{status}: {report.get('destination', transcript)}"
        if report.get("trash_error"):
            trash_failures += 1
            line += f" (trash failed: {report['trash_error']})"
        elif report.get("trashed"):
            line += f" (source paths moved to Trash: {len(report['trashed'])})"
        elif trash and report.get("cowork"):
            line += " (Cowork source kept)"
        print(line)
    counts = ", ".join(f"{k}={v}" for k, v in sorted(tally.items()))
    print(f"{len(transcripts)} transcripts")
    print(f"  open in a running Claude Code process: {held_open}")
    print(f"  modified in the last {cooldown_days} days: {recent}")
    if entrypoints:
        print(f"  from other entrypoints: {other_clients}")
    print(f"  processed: {counts or 'none'}")
    if trash_failures:
        print(f"  sessions whose trash failed: {trash_failures}")
    if catalog_unreachable:
        print("  cost: not computed (pi-ai catalogue unreachable)")
    elif rates_missing:
        print(
            "  no rates for "
            + ", ".join(sorted(rates_missing))
            + " in the pi-ai catalogue: their usage costs $0"
        )
    failures = (
        tally.get("conflict", 0)
        + tally.get("error", 0)
        + tally.get("invalid", 0)
        + trash_failures
    )
    return 1 if failures else 0


def main() -> int:
    """Convert one Claude Code transcript, or all of them, into pi sessions."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "transcript", nargs="?", type=Path, help="Claude Code session .jsonl"
    )
    source.add_argument(
        "--all",
        action="store_true",
        help="convert every Claude Code and Cowork transcript, except open sessions",
    )
    parser.add_argument(
        "--cooldown-days",
        type=int,
        default=DEFAULT_COOLDOWN_DAYS,
        metavar="N",
        help="with --all, skip transcripts modified in the last N days "
        "(default: %(default)s)",
    )
    parser.add_argument(
        "--entrypoint",
        action="append",
        metavar="NAME",
        help="with --all, take only transcripts this client wrote, like cli, "
        "sdk-cli, claude-desktop or local-agent (Cowork); repeat to take several",
    )
    parser.add_argument(
        "--agent-dir",
        type=Path,
        default=Path.home() / ".pi" / "agent",
        help="pi agent directory",
    )
    parser.add_argument(
        "--output", type=Path, help="write here instead of the pi session directory"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="overwrite a destination that holds another conversion",
    )
    parser.add_argument(
        "--trash-source",
        action="store_true",
        help="move the migrated Claude Code session to the Trash, never a Cowork one",
    )
    args = parser.parse_args()

    if args.all:
        if args.output:
            parser.error("--output names one file, so it cannot take --all")
        return migrate_all(
            args.agent_dir,
            args.cooldown_days,
            set(args.entrypoint or ()),
            force=args.force,
            trash=args.trash_source,
        )

    if not args.transcript.is_file():
        print(f"No such transcript: {args.transcript}", file=sys.stderr)
        return 1

    entries, report = migrate(
        args.transcript,
        read_transcript(args.transcript),
        args.agent_dir,
        args.output,
        force=args.force,
        trash=args.trash_source,
    )
    if report["status"] == "invalid":
        print(
            "Transcript holds no sessionId; cannot name a pi session.", file=sys.stderr
        )
        return 1
    if report["status"] == "empty":
        print("Transcript holds no conversation; nothing to write.", file=sys.stderr)
        return 1
    if report["status"] == "conflict":
        print(
            f"Refusing to overwrite {report['destination']}; pass --force.",
            file=sys.stderr,
        )
        return 1
    if report["status"] == "migrated":
        print(f"Already migrated: {report['destination']}")
    elif report["status"] == "updated":
        print(f"Updated {report['destination']}")
    else:
        print(f"Wrote {report['destination']}")
    print_report(entries, report)
    if args.trash_source:
        if report["cowork"]:
            print("  source: kept, as Desktop still lists this Cowork session")
            return 0
        if report.get("trash_error"):
            print(
                f"Failed to trash the source: {report['trash_error']}", file=sys.stderr
            )
            return 1
        if not report["trashed"]:
            print("  source: nothing to trash (already gone)")
        for moved in report["trashed"]:
            print(f"  moved to Trash: {moved}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
