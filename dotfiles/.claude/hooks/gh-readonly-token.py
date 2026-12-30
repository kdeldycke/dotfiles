#!/usr/bin/env python3
"""Give the Bash commands of a session a read-only GitHub token: a `SessionStart` hook.

gh, and git through `gh auth git-credential`, read `GH_TOKEN` before the token
that `gh auth login` stored in the keychain. The hook reads a fine-grained
token with read-only permissions from the login keychain item `gh-readonly`,
then appends an `export GH_TOKEN=…` line to the file that `$CLAUDE_ENV_FILE`
names. Claude Code runs that file before each Bash command of the session.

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


def main() -> int:
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if not env_file:
        return 0
    try:
        proc = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-s", SERVICE, "-w"],
            capture_output=True,
            text=True,
            encoding="UTF-8",
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0
    token = proc.stdout.strip()
    if proc.returncode or not token:
        return 0
    with open(env_file, "a", encoding="UTF-8") as handle:
        handle.write(f"export GH_TOKEN={shlex.quote(token)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
