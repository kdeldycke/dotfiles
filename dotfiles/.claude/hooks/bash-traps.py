#!/usr/bin/env python3
"""Block a Bash tool call that holds a known shell trap: a `PreToolUse` hook.

The tool shell of Claude Code is zsh, and the model writes for bash and for the
BSD tools of macOS. Each rule of `RULES` names one habit that fails here, often
with no error: `rg -rn` prints lines that look like results. The hook reads the
command before it runs. On a trap it exits 2 with the rewrite on stderr, which
Claude Code shows to the model in place of the call.

A rule flags a form that fails each time, and that has a rewrite which passes.
A form that can be right is left alone, like an `rg -nr` whose `r` takes the
next word as its replacement.

pi runs the same check from its `shell-deny.ts` extension, with `--shell bash`.
Its `bash` tool runs `/bin/bash`, so that option leaves out the rules of
`ZSH_RULES`. It also leaves out the rules of `CLAUDE_CODE_RULES`, and keeps the
rules of a tool, like the ones of `rg`.

The exit code decides everything, so the settings call the hook as
`[ ! -r {path} ] || python3 {path}`, never through `uv run --script`:

- Exit 2 blocks the call. Any other code lets it run.
- A bare `python3 {path}` and `uv run --script {path}` both exit 2 when the
  file is missing, and uv exits 2 on its own errors. Either one blocks every
  Bash call of every session while this repository sits on a commit without
  the hook. The test in front exits 0 for a file that is missing or that
  cannot be read, so the call runs.
- A file called by its path needs its executable bit, which a file that the
  Write tool creates does not have. Each Bash call then exits 126 with
  `Permission denied`. That call runs, and the user gets one error for each.

The hook fails open for the same reason: an error of its own goes to
`LOG_PATH` and the call runs. Each blocked call gets a line there too.

The hook corrects habits and is no security boundary. It reads the text of the
command and runs nothing. It finds no trap in a script file, in a string that a
quote hides, or behind a command name that a variable supplies.

`MASK` hides what holds no shell word: quoted text, heredoc bodies, comments,
arithmetic and the inside of `[[ ]]`. The two views it builds keep the length
of the command, so a match in a view gives the same span of the command.

Read from the Claude Code `2.1.352` binary:

- The input is the JSON of the tool call on stdin. Exit 2 shows stderr to the
  model and blocks the call. Any other non-zero code shows stderr to the user
  and runs the call.
- The tool shell runs with `NO_EQUALS`, so a word that starts with `=`, like
  `======`, is no trap there and has no rule.

Run `bash-traps.py --self-test` after each change: it checks every case of
`CASES`.
"""

from __future__ import annotations

import json
import re
import sys
import traceback
from datetime import datetime
from pathlib import Path

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

ASSIGNMENT = re.compile(r"([A-Za-z_]\w*)(?:\[[^\]]*\])?\+?=")
"""A `NAME=value` word, which sets a variable and names no command."""

CLAUDE_CODE_RULES = frozenset({"command-substitution"})
"""The rules that describe the permission system of Claude Code.

A call that holds a command substitution can need approval there, where the
same commands run without one (Claude Code `2.1.352`, in the `manual` mode). pi
asks nothing: its extension checks each command of a substitution against the
deny rules.

The message of each one opens with `Claude Code`, which `--self-test` checks.
"""

COMMAND_KEYWORDS = frozenset({
    "!",
    "do",
    "elif",
    "else",
    "if",
    "then",
    "time",
    "until",
    "while",
    "{",
})
"""The reserved words that a command follows."""

DECLARATIONS = frozenset({
    "declare",
    "export",
    "float",
    "integer",
    "local",
    "readonly",
    "typeset",
})
"""The builtins whose arguments name the variables they set."""

ENCODING = re.compile(
    r"(?i)auto|none|ascii|big5|gbk|macintosh"
    r"|(?:utf|latin|iso|windows|cp|ibm|koi8|euc|gb|shift|x-)[\w-]*"
)
"""A value of `rg -E` that names an encoding, and no search pattern."""

GH_SEARCH_OPTION = re.compile(r"--[a-z][a-z-]*(?:=.*)?|-[BHLRqtw]")
"""An option of `gh search`, which reads it as query text after `--`."""

GIT_GREP_VALUED = frozenset("ABCefmO")
"""The short options of `git grep` that take a value."""

GIT_VALUED_OPTIONS = frozenset({
    "-C",
    "-c",
    "--attr-source",
    "--config-env",
    "--git-dir",
    "--namespace",
    "--super-prefix",
    "--work-tree",
})
"""The global options of `git` that take their value in the next word."""

LOG_MAX_BYTES = 65536

LOG_PATH = Path.home() / ".claude" / "debug" / "bash-traps.log"
"""Where the hook records each blocked call and each error of its own."""

MASK = "\x00"
"""The filler of a hidden character. No command holds it, and `\\S` matches it."""

MATCH_MAX = 80
"""The longest matched text that a message quotes."""

MODIFIER = re.compile(r"(?<![\\$\w])\$([A-Za-z_]\w*|\d):([acehlqrstuAPQ])")
"""A `$name:x` where zsh reads `:x` as a modifier of the expansion.

The letters are the ones that changed `$name:x` in a zsh `5.9` probe, in a bare
word and in double quotes alike.
"""

PATTERN_OPTIONS = frozenset({
    "--exclude",
    "--exclude-dir",
    "--glob",
    "--iglob",
    "--include",
    "-ilname",
    "-iname",
    "-ipath",
    "-iwholename",
    "-lname",
    "-name",
    "-path",
    "-wholename",
})
"""The options whose next word is a pattern for the program."""

QUERY_STRING = re.compile(r"\?[A-Za-z_][\w.\[\]-]*=|://[^\s?]*\?")
"""A `?` that opens the query of an address, and never a file glob."""

REDIRECTION = re.compile(r"\d*(?:<<<|<<-?|<>|>>|>\||<|>)")

REGEX_ESCAPE = re.compile(r"\\[bBdDsSwW<>]")
"""The escapes that `git grep -E` reads as plain letters on this machine."""

RG_FLAG_LETTERS = frozenset("acEFHhIiLlNnoPpqSsUuvwxz")
"""The letters that follow `r` in a flag cluster written for `grep -r`."""

RG_VALUED = frozenset("ABCdEefgjMmrTt")
"""The short options of `rg` that take a value."""

RULES = {
    "command-substitution": (
        "Claude Code can ask for approval on a call that holds a command"
        " substitution, like `{0}`, even when allow rules match each of its"
        " commands. Run the inner command in a call of its own, then write its"
        " result into the next one, or pipe it into `while read`. For text that"
        " is no command, use single quotes, or a heredoc with a quoted"
        " delimiter on stdin, like `git commit --file - <<'EOF'`."
    ),
    "gh-search-flag": (
        "`gh search` reads each word after `--` as query text, so `{0}` also"
        " searches for its options as words, and finds the wrong results or"
        " none. Put every option before `--`."
    ),
    "gh-search-include-prs": (
        "`gh search issues --include-prs` fails with HTTP 422 `Query must"
        " include 'is:issue' or 'is:pull-request'` on gh `2.108.0`, so `{0}`"
        " exits 1. Run `gh search issues` and `gh search prs` apart."
    ),
    "git-grep-escape": (
        "`git grep -E` reads `{0}` as a plain letter here, so the pattern"
        " misses its matches and reports no error. Search with `git grep -P`,"
        " or with `rg`."
    ),
    "glob-for-program": (
        "zsh expands the unquoted `*` or `?` of `{0}` before the program reads"
        " it, and stops the whole line with `no matches found` when no file"
        " matches. Quote the argument, like `--include='*.swift'`."
    ),
    "log-builtin": (
        "zsh's builtin `log` shadows `/usr/bin/log`, so `{0}` fails with"
        " `too many arguments`. Call `/usr/bin/log`."
    ),
    "modifier": (
        "zsh reads `{0}` as a variable with a modifier, so the colon and the"
        " letter after it never reach the program. Put the name in braces, like"
        " `${{sha}}:content`. Write `${{name:t}}` when you mean the modifier."
    ),
    "path-variable": (
        "zsh ties the lowercase `path` array to `PATH`, so `{0}` replaces the"
        " search path and every later command fails with `command not found`."
        " Pick another name, like `target`."
    ),
    "rg-encoding": (
        "`rg -E` takes an encoding, so `{0}` fails with `unknown encoding`. An"
        " rg pattern is a regex already: drop the flag."
    ),
    "rg-help": (
        "`rg -h` prints the help, so `{0}` searches nothing. Write `--no-filename`."
    ),
    "rg-replace": (
        "`rg -r` takes a replacement string, so `{0}` swaps every match for"
        " the letters after the `r` and prints lines that look like results."
        " rg searches folders by default: drop the `r`."
    ),
    "sed-empty-suffix": (
        "`sed` is GNU sed here, where `-i` takes no separate suffix. It reads"
        " the empty argument of `{0}` as the script or as a file name, and"
        " exits 2. Drop the empty argument, or do the rewrite in Python."
    ),
    "status-variable": (
        "zsh reserves `status` as a read-only variable, so `{0}` fails with"
        " `read-only variable: status`. Name the variable `state`."
    ),
    "unsplit-command": (
        "zsh does not split the value of `{0}` into words, so it looks for one"
        " command with the whole value as its name, and fails with `command"
        " not found`. Write the command out, or expand the variable with a"
        " `=` flag, like `${{=tool}}`."
    ),
}
"""The message of each rule. `{0}` is the text of the command that matched."""

SEPARATOR = re.compile(r"\$\(|\|\||&&|;;|\|&|[;&|\n()`]")
"""Each place where a simple command ends in the structure view."""

SKIPPED_KEYWORDS = COMMAND_KEYWORDS | {"done", "esac", "fi", "}"}

SUBSTITUTION = re.compile(r"(?<!\\)(?:\$\((?!\()[^)\n]*\)?|`[^`\n]*`?)")
"""A command substitution in the body of a heredoc that the shell expands.

Quotes do not hide it there, and a backslash in front of it does.
"""

WRAPPERS = {
    "builtin": frozenset(),
    "command": frozenset(),
    "env": frozenset({"-C", "-P", "-S", "-u"}),
    "exec": frozenset({"-a"}),
    "nice": frozenset({"-n"}),
    "nocorrect": frozenset(),
    "noglob": frozenset(),
    "nohup": frozenset(),
    "xargs": frozenset({
        "-E",
        "-I",
        "-J",
        "-L",
        "-P",
        "-R",
        "-S",
        "-a",
        "-d",
        "-n",
        "-s",
    }),
}
"""The commands that run the command their arguments spell.

Each one maps to its options that take a value in the next word.
"""

ZSH_RULES = frozenset({
    "glob-for-program",
    "log-builtin",
    "modifier",
    "path-variable",
    "status-variable",
    "unsplit-command",
})
"""The rules that describe zsh, which a command for another shell cannot break.

The message of each one opens with `zsh`, which `--self-test` checks. Each rule
outside this set and `CLAUDE_CODE_RULES` describes a tool, like `rg`, and holds
in every shell.
"""


class Views:
    """The two masked views of a command, each as long as the command.

    `structure` keeps the shell syntax and the unquoted words. `expansions`
    also keeps the text the shell expands: double-quoted strings and the body
    of a heredoc whose delimiter has no quote.

    `substitutions` holds the span of each command substitution that the scan
    meets: among the unquoted words, in a double-quoted string and in the body
    of such a heredoc. It holds none from the inside of `[[ ]]`, of `${ }` or
    of an arithmetic expansion.
    """

    def __init__(self, source: str) -> None:
        self.source = source
        self.heredocs: list[tuple[str, bool, bool]] = []
        self.substitutions: list[tuple[int, int]] = []
        self._structure = list(source)
        self._expansions = list(source)
        self._scan(0, None)
        self.structure = "".join(self._structure)
        self.expansions = "".join(self._expansions)

    def _hide(self, start: int, end: int, *, expansions: bool = True) -> None:
        for index in range(start, min(end, len(self.source))):
            self._structure[index] = MASK
            if expansions:
                self._expansions[index] = MASK

    def _balanced(self, index: int, opener: str, closer: str, depth: int) -> int:
        """The index after the *closer* that brings *depth* back to zero."""
        source = self.source
        while index < len(source) and depth:
            char = source[index]
            if char == "\\":
                index += 1
            elif char == opener:
                depth += 1
            elif char == closer:
                depth -= 1
            index += 1
        return index

    def _heredoc_delimiter(self, index: int) -> int:
        """Queue the heredoc whose operator ends at *index*."""
        source = self.source
        strip_tabs = source.startswith("-", index)
        index += strip_tabs
        while index < len(source) and source[index] in " \t":
            index += 1
        start = index
        while index < len(source) and source[index] not in " \t\n;&|<>()":
            index += 2 if source[index] == "\\" else 1
        word = source[start:index]
        delimiter = re.sub(r"[\\'\"]", "", word)
        if delimiter:
            self.heredocs.append((delimiter, strip_tabs, delimiter != word))
        return index

    def _heredoc_bodies(self, index: int) -> int:
        """Hide each queued heredoc body. *index* is the newline before them."""
        source = self.source
        for delimiter, strip_tabs, quoted in self.heredocs:
            start = index + 1
            cursor = start
            while cursor <= len(source):
                line_end = source.find("\n", cursor)
                line_end = len(source) if line_end == -1 else line_end
                line = source[cursor:line_end]
                if (line.lstrip("\t") if strip_tabs else line) == delimiter:
                    break
                cursor = line_end + 1
            body_end = min(cursor, len(source))
            line_end = source.find("\n", body_end)
            line_end = len(source) if line_end == -1 else line_end
            if not quoted:
                self.substitutions.extend(
                    (start + match.start(), start + match.end())
                    for match in SUBSTITUTION.finditer(source[start:body_end])
                )
            self._hide(start, body_end, expansions=quoted)
            self._hide(body_end, line_end)
            index = line_end
        self.heredocs = []
        return index

    def _double_quoted(self, index: int) -> int:
        """Hide a double-quoted string. Return the index after its last quote."""
        source = self.source
        while index < len(source):
            char = source[index]
            if char == '"':
                return index + 1
            if char == "\\":
                self._hide(index, index + 2, expansions=False)
                index += 2
            elif source.startswith("$((", index):
                end = self._balanced(index + 3, "(", ")", 2)
                self._hide(index + 3, end - 2)
                index = end
            elif source.startswith("$(", index):
                end = self._scan(index + 2, ")")
                self.substitutions.append((index, end))
                index = end
            elif source.startswith("${", index):
                end = self._balanced(index + 2, "{", "}", 1)
                self._hide(index + 2, end - 1, expansions=False)
                index = end
            elif char == "`":
                end = self._scan(index + 1, "`")
                self.substitutions.append((index, end))
                index = end
            else:
                self._hide(index, index + 1, expansions=False)
                index += 1
        return index

    def _conditional(self, index: int) -> int:
        """Hide the inside of a `[[ ]]`. *index* is the one after `[[`."""
        source = self.source
        cursor = index
        while cursor < len(source):
            char = source[cursor]
            if char == "\\":
                cursor += 2
            elif char == "'":
                end = source.find("'", cursor + 1)
                cursor = len(source) if end == -1 else end + 1
            elif char == '"':
                end = cursor + 1
                while end < len(source) and source[end] != '"':
                    end += 2 if source[end] == "\\" else 1
                cursor = end + 1
            elif source.startswith("]]", cursor) and source[cursor - 1] in " \t\n":
                break
            else:
                cursor += 1
        self._hide(index, cursor, expansions=False)
        return min(cursor + 2, len(source))

    def _scan(self, index: int, closer: str | None) -> int:
        """Mask unquoted text from *index* up to *closer*.

        :param closer: `)` or a backtick inside a substitution, `None` at the
            top of the command.
        :return: The index after *closer*.
        """
        source = self.source
        depth = 0
        command_start = True
        word_start: int | None = None
        while index < len(source):
            char = source[index]
            if char in " \t":
                if word_start is not None:
                    command_start = source[word_start:index] in COMMAND_KEYWORDS
                    word_start = None
                index += 1
                continue
            if char == "\n":
                if self.heredocs:
                    index = self._heredoc_bodies(index)
                command_start, word_start = True, None
                index += 1
                continue
            if char == "\\":
                if source.startswith("\n", index + 1):
                    self._structure[index] = self._structure[index + 1] = " "
                else:
                    self._hide(index, index + 2, expansions=False)
                    word_start = index if word_start is None else word_start
                index += 2
                continue
            if word_start is None:
                if char == "#":
                    end = source.find("\n", index)
                    end = len(source) if end == -1 else end
                    self._hide(index, end)
                    index = end
                    continue
                if command_start and source.startswith("((", index):
                    end = self._balanced(index + 2, "(", ")", 2)
                    self._hide(index + 2, end - 2)
                    index = end
                    command_start = False
                    continue
                if command_start and re.match(r"\[\[\s", source[index : index + 3]):
                    index = self._conditional(index + 2)
                    command_start = False
                    continue
            if char == "'" or source.startswith("$'", index):
                start = index + 1 + (char == "$")
                end = start
                while end < len(source) and source[end] != "'":
                    end += 2 if char == "$" and source[end] == "\\" else 1
                self._hide(start, end)
                next_index = end + 1
            elif char == '"':
                next_index = self._double_quoted(index + 1)
            elif char == "`":
                if closer == "`":
                    return index + 1
                next_index = self._scan(index + 1, "`")
                self.substitutions.append((index, next_index))
            elif source.startswith("$((", index):
                next_index = self._balanced(index + 3, "(", ")", 2)
                self._hide(index + 3, next_index - 2)
            elif source.startswith("$(", index):
                next_index = self._scan(index + 2, ")")
                self.substitutions.append((index, next_index))
            elif source.startswith("${", index):
                next_index = self._balanced(index + 2, "{", "}", 1)
                self._hide(index + 2, next_index - 1, expansions=False)
            elif source.startswith("<<", index) and not source.startswith("<<<", index):
                next_index = self._heredoc_delimiter(index + 2)
            elif char == "(":
                depth += 1
                command_start, word_start = True, None
                index += 1
                continue
            elif char == ")":
                if closer == ")" and depth == 0:
                    return index + 1
                depth -= 1
                command_start, word_start = False, None
                index += 1
                continue
            elif char in ";&|":
                command_start, word_start = True, None
                index += 1
                continue
            else:
                next_index = index + 1
            if word_start is None:
                word_start = index
                command_start = False
            index = next_index
        return index


def basename(word: str) -> str:
    """The name of the command that *word* calls, without its folder."""
    return word.rpartition("/")[2]


def holds_command(value: str) -> bool:
    """Tell whether *value* spells a command with its arguments.

    A path that holds a space is one word, and zsh runs it. So only a value
    whose first word has no slash, or whose second word is an option, counts.

    :param value: The text after the `=` of an assignment, quotes included.
    """
    if len(value) < 2 or value[0] not in "\"'" or value[-1] != value[0]:
        return False
    words = value[1:-1].split()
    return len(words) > 1 and ("/" not in words[0] or words[1].startswith("-"))


def short_options(
    words: list[str], valued: frozenset[str]
) -> Iterator[tuple[str, str, int]]:
    """Yield each short option of *words* as `(letter, rest, index)`.

    *rest* holds the letters after the option in its word, and *index* is the
    place of that word in *words*. A letter of *valued* takes *rest* as its
    value, or the next word when *rest* is empty: neither one holds an option.
    """
    skip = False
    for index, word in enumerate(words):
        if skip:
            skip = False
            continue
        if word == "--":
            return
        if not re.fullmatch(r"-[A-Za-z0-9]+", word):
            continue
        for offset, letter in enumerate(word[1:], start=2):
            rest = word[offset:]
            yield letter, rest, index
            if letter in valued:
                skip = not rest
                break


def simple_commands(structure: str) -> Iterator[list[tuple[str, int]]]:
    """Yield the words of each simple command as `(text, offset)` pairs."""
    # A `2>&1` holds no separator.
    cleaned = re.sub(r"\d*[<>]&\d*-?|&>>?", lambda m: " " * len(m.group()), structure)
    start = 0
    for match in [*SEPARATOR.finditer(cleaned), None]:
        end = len(cleaned) if match is None else match.start()
        words = [
            (m.group(), m.start() + start)
            for m in re.finditer(r"\S+", cleaned[start:end])
        ]
        kept: list[tuple[str, int]] = []
        skip = False
        for text, offset in words:
            redirection = REDIRECTION.match(text)
            if skip:
                skip = False
            elif redirection:
                # A bare operator takes the next word as its target.
                skip = redirection.end() == len(text)
            else:
                kept.append((text, offset))
        if kept:
            yield kept
        start = end if match is None else match.end()


def find_traps(command: str) -> dict[str, str]:
    """Return each trap of *command* as `{rule: matched text}`."""
    views = Views(command)
    found: dict[str, str] = {}
    commands_held: dict[str, bool] = {}
    splits_words = re.search(r"(?i)sh_?word_?split", command) is not None
    defines_log = (
        re.search(r"(?:^|[\s;])(?:function\s+log\b|log\s*\(\))", views.structure)
        is not None
    )

    def flag(rule: str, start: int, end: int) -> None:
        text = command[start:end].strip()
        found.setdefault(
            rule, text if len(text) <= MATCH_MAX else f"{text[:MATCH_MAX]}..."
        )

    def raw(word: tuple[str, int]) -> str:
        """The text of *word* in the command, with what the views hide."""
        return command[word[1] : word[1] + len(word[0])]

    def sets(name: str, start: int, end: int) -> None:
        """Check a name that `for` or `read` sets."""
        if name in ("path", "status"):
            flag(f"{name}-variable", start, end)

    def assigns(word: tuple[str, int], start: int, builtin: str = "") -> None:
        """Check the variable that *word* assigns, or that *builtin* declares."""
        text, offset = word
        match = ASSIGNMENT.match(text)
        name = match.group(1) if match else text
        end = offset + (match.end() if match else len(text))
        value = command[end : offset + len(text)]
        # The `(` of an array ends the word in the structure view.
        is_array = match is not None and not value and command[end : end + 1] == "("
        if match:
            commands_held[name] = holds_command(value)
        if name == "status" and match:
            flag("status-variable", start, end)
        elif name == "path" and (builtin == "local" or (match and not is_array)):
            flag("path-variable", start, end)

    for modifier in MODIFIER.finditer(views.expansions):
        flag("modifier", modifier.start(), modifier.end())

    if views.substitutions:
        start, end = min(views.substitutions)
        # A substitution can hold a heredoc: the message quotes its first line.
        line_end = command.find("\n", start)
        flag(
            "command-substitution",
            start,
            end if line_end == -1 else min(end, line_end),
        )

    for line in simple_commands(views.structure):
        words = line
        while words and (words[0][0] in SKIPPED_KEYWORDS or words[0][0] == "function"):
            # The word after `function` names it, and holds no command.
            words = words[2:] if words[0][0] == "function" else words[1:]
        if not words or words[0][0] == "case":
            continue
        line_start, line_end = words[0][1], words[-1][1] + len(words[-1][0])
        if words[0][0] in ("for", "select"):
            for text, _ in words[1:]:
                if text == "in":
                    break
                sets(text, line_start, line_end)
            continue
        while words and ASSIGNMENT.match(words[0][0]):
            assigns(words[0], line_start)
            words = words[1:]
        expands_globs = True
        wrapped = False
        while words and (valued := WRAPPERS.get(basename(words[0][0]))) is not None:
            wrapper = basename(words[0][0])
            expands_globs = expands_globs and wrapper != "noglob"
            wrapped = True
            words = words[1:]
            while words and (
                words[0][0].startswith("-")
                or (wrapper == "env" and ASSIGNMENT.match(words[0][0]))
            ):
                words = words[2:] if words[0][0] in valued else words[1:]
        if not words:
            continue

        variable = re.fullmatch(r"\$\{?([A-Za-z_]\w*)\}?", raw(words[0]))
        if variable and commands_held.get(variable.group(1)) and not splits_words:
            flag("unsplit-command", words[0][1], words[0][1] + len(words[0][0]))
        raw_name = words[0][0]
        name = basename(raw_name)
        arguments = words[1:]
        texts = [text for text, _ in arguments]

        if name in DECLARATIONS:
            for word in arguments:
                if not word[0].startswith(("-", "+")):
                    assigns(word, line_start, name)
        elif name == "read":
            for text, _ in arguments:
                sets(text, line_start, line_end)
        if raw_name == "log" and arguments and not wrapped and not defines_log:
            flag("log-builtin", line_start, line_end)
        if name == "rg":
            has_pattern = any(not text.startswith("-") for text in texts)
            for letter, rest, index in short_options(texts, RG_VALUED):
                if letter == "h" and has_pattern:
                    flag("rg-help", line_start, line_end)
                elif letter == "E":
                    value = rest or (
                        raw(arguments[index + 1]) if index + 1 < len(arguments) else ""
                    )
                    if value and not ENCODING.fullmatch(value.strip("\"'")):
                        flag("rg-encoding", line_start, line_end)
                elif (
                    letter == "r"
                    and 0 < len(rest) <= 4
                    and RG_FLAG_LETTERS.issuperset(rest)
                ):
                    flag("rg-replace", line_start, line_end)
        if raw_name in ("sed", "gsed"):
            # A path like `/usr/bin/sed` calls BSD sed, where `-i ''` is right.
            for position, text in enumerate(texts[:-1]):
                in_place = re.fullmatch(r"-[A-Za-z]*i", text) or text == "--in-place"
                if in_place and texts[position + 1] in ("''", '""'):
                    flag("sed-empty-suffix", line_start, line_end)
        if name == "gh" and texts[:1] == ["search"]:
            split = texts.index("--") if "--" in texts else len(texts)
            # The first word after `--` can be an option that the search looks for.
            if any(GH_SEARCH_OPTION.fullmatch(text) for text in texts[split + 2 :]):
                flag("gh-search-flag", line_start, line_end)
            before = texts[:split]
            if texts[1:2] == ["issues"] and (
                "--include-prs" in before or "--include-prs=true" in before
            ):
                flag("gh-search-include-prs", line_start, line_end)
        if name == "git":
            rest_words = arguments
            while rest_words and rest_words[0][0].startswith("-"):
                rest_words = (
                    rest_words[2:]
                    if rest_words[0][0] in GIT_VALUED_OPTIONS
                    else rest_words[1:]
                )
            if rest_words and rest_words[0][0] == "grep":
                options = [text for text, _ in rest_words[1:]]
                letters = {
                    letter for letter, _, _ in short_options(options, GIT_GREP_VALUED)
                }
                extended = "E" in letters or "--extended-regexp" in options
                perl = "P" in letters or "--perl-regexp" in options
                escape = REGEX_ESCAPE.search(command, rest_words[0][1], line_end)
                if extended and not perl and escape:
                    flag("git-grep-escape", escape.start(), escape.end())

        if not expands_globs:
            continue
        for index, (text, offset) in enumerate(arguments):
            bare = text.replace("$?", "")
            after_pattern_option = index > 0 and (
                texts[index - 1] in PATTERN_OPTIONS
                or (name == "rg" and texts[index - 1] == "-g")
            )
            if (
                (bare.startswith("-") and re.search(r"[*?]", bare))
                or QUERY_STRING.search(bare)
                or (after_pattern_option and re.search(r"[*?\[]", bare))
            ):
                flag("glob-for-program", offset, offset + len(text))
    return found


def traps_for(command: str, shell: str) -> dict[str, str]:
    """Return the traps of *command* that hold in *shell*.

    :param shell: The shell that runs the command. Any name but `zsh` leaves
        out the rules of `ZSH_RULES` and of `CLAUDE_CODE_RULES`: the tool shell
        of Claude Code is zsh, and only pi passes another name.
    """
    found = find_traps(command)
    if shell == "zsh":
        return found
    left_out = ZSH_RULES | CLAUDE_CODE_RULES
    return {rule: text for rule, text in found.items() if rule not in left_out}


def log_line(text: str) -> None:
    """Append *text* to the log of the hook, and wipe a log that grew too big."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > LOG_MAX_BYTES:
            LOG_PATH.unlink()
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        with LOG_PATH.open("a", encoding="UTF-8") as handle:
            handle.write(f"{stamp} {text.rstrip()}\n")
    except OSError:
        pass


CASES: tuple[tuple[str, frozenset[str]], ...] = tuple(
    (command, frozenset(rules.split()))
    for command, rules in (
        # ripgrep.
        ("rg -rn bird docs", "rg-replace"),
        ("command rg -rni bird", "rg-replace"),
        ("git ls-files | xargs rg -rn bird", "rg-replace"),
        ("rg -rE 'pear|plum' docs", "rg-replace"),
        ("rg -nr bird docs", ""),
        ("rg -or '$1' 'b(ir)d' docs", ""),
        ("rg -rfoo bird", ""),
        ("rg -r '$1' bird", ""),
        ("rg --replace n bird", ""),
        ("rg -E bird docs", "rg-encoding"),
        ("rg -n -iE 'pear|plum' docs", "rg-encoding"),
        ("rg -E utf-16 bird docs", ""),
        ("rg -Elatin1 bird", ""),
        ("rg --no-filename --encoding utf-8 bird", ""),
        ("rg -o -h 'pear' docs", "rg-help"),
        ("rg -ho pear docs", "rg-help"),
        ("rg -h", ""),
        ("rg -h 2>&1 | head -n 2", ""),
        ("rg -n bird docs", ""),
        ("rg -tsh bird", ""),
        ("rg -thtml -e bird", ""),
        ("rg -uu -A3 -e '-rn' docs", ""),
        ("rg -e -rn docs", ""),
        ("rg -n bird -- -rn", ""),
        # git grep.
        (r"git grep -n -E '\bbird\b'", "git-grep-escape"),
        (r"git -C /tmp/orchard grep -nE 'pear\w+'", "git-grep-escape"),
        (r"git grep --extended-regexp '\d+ plums'", "git-grep-escape"),
        (r"git grep -P '\bbird\b'", ""),
        (r"git grep -n '\bbird'", ""),
        ("git grep -E 'pear|plum'", ""),
        (r"git log --grep='\bbird' -E", ""),
        # sed.
        ("sed -i '' 's/pear/plum/' fruit.txt", "sed-empty-suffix"),
        ('sed -i "" -e s/pear/plum/ fruit.txt', "sed-empty-suffix"),
        ("git ls-files | xargs sed -Ei '' 's/a/b/'", "sed-empty-suffix"),
        ("sed -i 's/pear/plum/' fruit.txt", ""),
        ("sed -i.bak 's/pear/plum/' fruit.txt", ""),
        ("sed -n '1,5p' fruit.txt", ""),
        ("/usr/bin/sed -i '' 's/pear/plum/' fruit.txt", ""),
        ("ssh orchard sed -i '' 's/pear/plum/' fruit.txt", ""),
        # gh search.
        (
            "gh search issues --repo o/r --json url -- 'pear tree' --jq '.[].url'",
            "gh-search-flag",
        ),
        ("gh search prs --author owl -- -user:owl --limit 100", "gh-search-flag"),
        ("gh search issues -- plum -L 5", "gh-search-flag"),
        ("gh search issues --include-prs -- plum", "gh-search-include-prs"),
        (
            "env -u GH_TOKEN gh search issues --include-prs=true plum",
            "gh-search-include-prs",
        ),
        ("gh search prs --author owl --limit 100 -- -user:owl", ""),
        ("gh search issues --jq '.[].url' plum --limit 5", ""),
        ("gh search issues --repo o/r -- --include-prs", ""),
        ("gh search issues --include-prs=false -- plum", ""),
        ("gh search issues -- plum '--limit 5'", ""),
        # A word that starts with `=` is no trap.
        ("echo ======", ""),
        ("[ $a == b ] && echo yes", ""),
        # A glob meant for the program.
        ("grep -r --include=*.swift pear .", "glob-for-program"),
        ("git log -1 --format=%G?", "glob-for-program"),
        ("gh api repos/o/r/contents/x.md?ref=v1.2.3", "glob-for-program"),
        ("find . -name *.md", "glob-for-program"),
        ("rg -g *.py pear", "glob-for-program"),
        ("grep -r --include='*.swift' pear .", ""),
        ("gh api 'repos/o/r/contents/x.md?ref=v1.2.3'", ""),
        ("find . -name '*.md'", ""),
        ("noglob find . -name *.md", ""),
        ("ls *.md", ""),
        ('echo "exit=$?"; cmd --flag $?', ""),
        ("echo ${x:?unset}", ""),
        ("[[ $url == *?page=* ]] && echo yes", ""),
        ("case $url in *?ref=*) echo yes ;; esac", ""),
        # A modifier after a variable.
        ("git show $sha:content/x.md", "modifier"),
        ('git show "$sha:content/x.md"', "modifier"),
        ("scp fruit.txt $host:tmp/", "modifier"),
        ("git show ${sha}:content/x.md", ""),
        ("echo ${k:t}", ""),
        ('export PATH="$HOME/bin:$PATH"', ""),
        ("git show '$sha:content'", ""),
        ("awk '{print $1\":\"$2}' fruit.txt", ""),
        (r'echo "\$sha:content"', ""),
        ("echo $host:port", ""),
        # The `path` and `status` variables.
        ("status=$?; echo $status", "status-variable"),
        ("cmd; local status=1", "status-variable"),
        (
            "gh run list | while read -r id name status; do echo $id; done",
            "status-variable",
        ),
        ("for status in open closed; do echo $status; done", "status-variable"),
        ("status=1 cmd", "status-variable"),
        ("function fn { local status; ls; }", ""),
        ("path=/tmp/orchard; ls $path", "path-variable"),
        ("for path in a b; do echo $path; done", "path-variable"),
        ("git ls-files | while read -r path; do echo $path; done", "path-variable"),
        ("function fn { local path=$1; ls $path; }", "path-variable"),
        ("function fn { local path; ls; }", "path-variable"),
        ("fn() { local path=$1; ls $path; }", "path-variable"),
        ("if true; then path=x; fi", "path-variable"),
        ("path+=(/opt/orchard/bin); ls", ""),
        ("path=(/usr/bin /bin); ls", ""),
        ("typeset -U path", ""),
        ("gh api repos/o/r/issues -f status=open -f path=README.md", ""),
        ("env status=1 cmd", ""),
        ("PATH=/usr/bin:$PATH cmd", ""),
        ("state=$?; target=/tmp/orchard", ""),
        ("find . -path ./x; git status", ""),
        ("jq '.status=\"open\"' fruit.json", ""),
        ("bash -c 'status=1; path=2'", ""),
        ('git commit -m "status=open"', ""),
        ("echo done 2>&1 status", ""),
        # A command held in a variable.
        ('R="uvx --no-progress ruff"; $R check .', "unsplit-command"),
        ('G="git -C /tmp/orchard"; $G status', "unsplit-command"),
        ('S="/usr/bin/ssh -F none"; ${S} orchard', "unsplit-command"),
        ('export R="uv run"; git ls-files | $R sort', "unsplit-command"),
        ('R="uvx ruff"; ${=R} check .', ""),
        ('R="uvx ruff"; echo $R', ""),
        ('R="uvx ruff"; setopt shwordsplit; $R check .', ""),
        ('B="/Applications/Tor Browser.app/Contents/MacOS/firefox"; $B --version', ""),
        ("T=/usr/bin/true; $T", ""),
        ("R=(uvx ruff); $R check .", ""),
        # The `log` builtin.
        ("log show --last 5m", "log-builtin"),
        ("cmd && log stream", "log-builtin"),
        ("/usr/bin/log show --last 5m", ""),
        ("command log show --last 5m", ""),
        ("git log --oneline", ""),
        ('log() { echo "$@"; }; log start', ""),
        ("log=$(git log -1)", "command-substitution"),
        # A command substitution.
        ("echo $(date +%Y)", "command-substitution"),
        ('echo "year $(date +%Y)"', "command-substitution"),
        ("echo `date +%Y`", "command-substitution"),
        ('git commit -m "Prune the `plum` tree"', "command-substitution"),
        ("for tree in $(ls); do echo $tree; done", "command-substitution"),
        ("echo $(echo $(date +%Y))", "command-substitution"),
        ("cat <<EOF\nyear $(date +%Y)\nEOF", "command-substitution"),
        ("cat <<EOF\nPrune the `plum` tree\nEOF", "command-substitution"),
        (
            "git commit -m \"$(cat <<'EOF'\nPrune the plum tree\nEOF\n)\"",
            "command-substitution",
        ),
        ("echo '$(date +%Y)'", ""),
        ("git commit -m 'Prune the `plum` tree'", ""),
        (r'echo "\$(date +%Y) and \`date\`"', ""),
        (r"echo \$\(date\) \`date\`", ""),
        ("echo ok # $(date +%Y)", ""),
        ("ssh orchard 'echo $(hostname)'", ""),
        ("cat <<'EOF'\nyear $(date +%Y)\nEOF", ""),
        ("cat <<EOF\nyear \\$(date +%Y) and \\`date\\`\nEOF", ""),
        ("diff <(sort pear.txt) <(sort plum.txt)", ""),
        # Several traps, and text that holds no command.
        ("status=1; rg -rn bird", "status-variable rg-replace"),
        ('echo "$(rg -rn bird)"', "command-substitution rg-replace"),
        ("echo `rg -rn bird`", "command-substitution rg-replace"),
        ("# rg -rn bird\necho ok", ""),
        ("echo ok # status=1", ""),
        ("echo 'it''s' \"a \\\" b\" && rg -n x", ""),
        ("cat <<'EOF' | rg -rn bird\nstatus=1\nEOF", "rg-replace"),
        ("cat <<EOF\nstatus=1\npath=/tmp\nEOF", ""),
        ("python3 - <<'EOF'\nstatus=1\nEOF\nrg -n x", ""),
        ("cat <<-EOF\n\t$sha:content\n\tEOF\nrg -n x", "modifier"),
        ("cat <<'EOF'\n$sha:content\nEOF", ""),
        ("python3 -c 'print(1 == 1)'", ""),
        ("echo $(( a == b ))", ""),
    )
)
"""Each command with the rules it must break, for `--self-test`."""


def self_test() -> int:
    """Check every case of `CASES`, for zsh and for another shell.

    :return: 1 when a case fails, or when `ZSH_RULES` or `CLAUDE_CODE_RULES`
        differs from the rules whose message opens with `zsh` or with
        `Claude Code`, else 0.
    """
    failed = 0
    left_out = ZSH_RULES | CLAUDE_CODE_RULES
    for command, expected in CASES:
        for shell, rules in (("zsh", expected), ("bash", expected - left_out)):
            found = frozenset(traps_for(command, shell))
            if found != rules:
                failed += 1
                print(
                    f"FAIL {command!r} in {shell}:"
                    f" found {sorted(found)}, expected {sorted(rules)}"
                )
                break
    print(f"{len(CASES) - failed} of {len(CASES)} cases passed")
    misnamed = 0
    for name, rules, opening in (
        ("ZSH_RULES", ZSH_RULES, "zsh"),
        ("CLAUDE_CODE_RULES", CLAUDE_CODE_RULES, "Claude Code"),
    ):
        named = frozenset(
            rule for rule, text in RULES.items() if text.startswith(opening)
        )
        if named != rules:
            misnamed += 1
            print(
                f"FAIL `{name}` must hold each rule whose message opens with"
                f" `{opening}`, and no other: {sorted(named ^ rules)}"
            )
    return 1 if failed or misnamed else 0


def main() -> int:
    """Read the tool call on stdin. Return 2 to block it, else 0."""
    arguments = sys.argv[1:]
    if arguments == ["--self-test"]:
        return self_test()
    shell = "zsh"
    if len(arguments) == 2 and arguments[0] == "--shell":
        shell = arguments[1]
    try:
        payload = json.load(sys.stdin)
        command = payload.get("tool_input", {}).get("command")
        if payload.get("tool_name") != "Bash" or not isinstance(command, str):
            return 0
        found = traps_for(command, shell)
    except Exception:  # noqa: BLE001
        # The hook fails open: its own error must never block a call.
        trace = traceback.format_exc().splitlines()[-3:]
        log_line("error " + " | ".join(line.strip() for line in trace))
        return 0
    if not found:
        return 0
    origin = "" if shell == "zsh" else f" in {shell}"
    log_line(f"blocked{origin} {' '.join(found)}: {' | '.join(found.values())}")
    lines = [
        "`bash-traps.py` stopped this command before it ran. Rewrite it, then run it again.",
        *(f"- {RULES[rule].format(text)}" for rule, text in found.items()),
    ]
    print("\n".join(lines), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
