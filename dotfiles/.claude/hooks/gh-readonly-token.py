#!/usr/bin/env python3
"""Give the Bash commands of a session a read-only GitHub token: a `SessionStart` hook.

gh, and git through `gh auth git-credential`, read `GH_TOKEN` before the token
that `gh auth login` stored in the keychain. The login keychain item
`gh-readonly` holds a fine-grained token with read-only permissions. When the
hook can read it, it appends an `export GH_TOKEN=…` line to the file that
`$CLAUDE_ENV_FILE` names. Claude Code runs that file before each Bash command
of the session.

Claude Code copies that file into the command line of each Bash call, where
`ps` and `pgrep -fl` show it. So the line holds the command that reads the
item, not the token: each Bash call reads the item again, in about 10 ms. When
that read fails, `GH_TOKEN` gets a placeholder that GitHub refuses, so gh fails
with HTTP 401 and does not use the token of `gh auth login`.

The token of `gh auth login` stays in the 2 items `gh:github.com`. Their access
control asks the user to confirm each read, so a write through gh needs the
user at the screen, and fails while the screen is locked. Run an approved
write as `env -u GH_TOKEN gh …`. pi gets the same token from its
`gh-readonly-token.ts` extension.

The settings call the hook as `[ ! -r {path} ] || python3 {path}`, like
`bash-traps.py`. It exits 0 in every case: without the item, or without
`$CLAUDE_ENV_FILE`, the session runs gh with the token of the keychain.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys

SERVICE = "gh-readonly"
"""The login keychain item that holds the read-only token."""

PLACEHOLDER = "unavailable"
"""The value of `GH_TOKEN` when a Bash call cannot read the item: GitHub refuses it."""

READ = ("/usr/bin/security", "find-generic-password", "-s", SERVICE, "-w")
"""The command that prints the token."""


def main() -> int:
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if not env_file:
        return 0
    try:
        proc = subprocess.run(
            READ,
            check=False,
            capture_output=True,
            text=True,
            encoding="UTF-8",
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0
    if proc.returncode or not proc.stdout.strip():
        return 0
    read = shlex.join(READ)
    with open(env_file, "a", encoding="UTF-8") as handle:
        handle.write(f'export GH_TOKEN="$({read} 2>/dev/null || echo {PLACEHOLDER})"\n')
    return 0


if __name__ == "__main__":
    sys.exit(main())
