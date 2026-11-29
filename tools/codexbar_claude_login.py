#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Sign in the CodexBar Claude Platform provider with a Console cookie from Safari.

The provider shows the API credit of the Claude Console organization, with the
expiry date of each grant. It reads them with the `sessionKey` cookie of a Console
session, because API keys cannot read billing.

The Storage tab of the Safari Web Inspector copies a cookie row as tab-separated
columns: the name first, then the value. This script takes the value from that
row, or a bare value, and sends `sessionKey={value}` to `codexbar config login` on
its standard input. That command checks the session before it saves it. The
script empties the clipboard first, because the clipboard then holds a full login
to the Console.
"""

from __future__ import annotations

import getpass
import shutil
import subprocess
import sys

LOGIN_ARGS = ("config", "login", "--provider", "claudeplatform", "--stdin", "--json")


def find_codexbar() -> str:
    """Return the `codexbar` executable, or exit when it is not installed."""
    found = shutil.which("codexbar") or "/opt/homebrew/bin/codexbar"
    if not shutil.which(found):
        sys.exit(f"codexbar CLI not found at {found}.")
    return found


def header_from_row(row: str) -> str | None:
    """Return the `sessionKey=…` header of a copied row or bare value, or `None`."""
    fields = row.split()
    if len(fields) >= 2 and fields[0] == "sessionKey":
        return f"sessionKey={fields[1]}"
    if len(fields) == 1:
        return f"sessionKey={fields[0].removeprefix('sessionKey=')}"
    return None


def main() -> int:
    codexbar = find_codexbar()
    row = getpass.getpass(
        "Paste the sessionKey row (it stays hidden), then press Enter: "
    )
    subprocess.run(["pbcopy"], input="", text=True, encoding="UTF-8", check=False)
    header = header_from_row(row)
    if header is None:
        sys.exit(
            "This is not the sessionKey row. In Storage > Cookies, right-click"
            " that row, then click Copy."
        )
    login = subprocess.run(
        (codexbar, *LOGIN_ARGS), input=header, text=True, encoding="UTF-8", check=False
    )
    return login.returncode


if __name__ == "__main__":
    sys.exit(main())
