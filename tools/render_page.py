#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Render a page to a PNG with headless Chromium, with no macOS privacy prompt.

Run it with the Bash sandbox off: Chromium dies at start inside it.

- `--use-mock-keychain` keeps Chromium off the `Chromium Safe Storage` item of
  the login Keychain.
- A new `--user-data-dir` for each run keeps Chromium out of the user's profile.
- Chromium writes the PNG within seconds, then can stay alive. The script stops
  it when the PNG no longer grows, or at `--timeout`.
- Chromium follows the system appearance, which can change with the time of
  day. `--scheme` forces one, and `light` is the default.
- Chromium crops a window narrower than 500 pixels, so the script refuses one.
- Headless Chromium draws no emoji.

Example:

    render_page.py https://example.com /private/tmp/example.png --width 1440
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CHROMIUM = os.environ.get(
    "CHROMIUM", "/Applications/Chromium.app/Contents/MacOS/Chromium"
)

# Chromium crops a window narrower than this.
MIN_WIDTH = 500

# How often the script reads the size of the PNG, in seconds.
POLL_INTERVAL = 0.25

# The values of Blink's `preferredColorScheme` setting.
SCHEMES = {"dark": 0, "light": 1}


def page_url(page: str) -> str:
    """Return `page` as a URL: a path to a local file becomes a `file://` URL."""
    path = Path(page).expanduser()
    if "://" not in page and path.exists():
        return path.resolve().as_uri()
    return page


def render(
    url: str, png: Path, width: int, height: int, scheme: str, timeout: float
) -> str:
    """Run Chromium until the PNG is complete, and return what it wrote to stderr.

    :param scheme: `light`, `dark`, or `system` to follow the system appearance.
    :param timeout: The longest time to wait for Chromium, in seconds.
    """
    profile = Path(tempfile.mkdtemp(prefix="render-page-"))
    command = [
        CHROMIUM,
        "--headless",
        "--use-mock-keychain",
        f"--user-data-dir={profile}",
        "--hide-scrollbars",
        f"--window-size={width},{height}",
        f"--screenshot={png}",
    ]
    if scheme in SCHEMES:
        command.append(f"--blink-settings=preferredColorScheme={SCHEMES[scheme]}")
    command.append(url)
    log = profile / "stderr.log"
    try:
        with log.open("w", encoding="UTF-8") as stderr:
            process = subprocess.Popen(
                command, stdout=subprocess.DEVNULL, stderr=stderr
            )
            deadline = time.monotonic() + timeout
            last_size = -1
            while process.poll() is None and time.monotonic() < deadline:
                time.sleep(POLL_INTERVAL)
                size = png.stat().st_size if png.exists() else 0
                if size and size == last_size:
                    break
                last_size = size
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        return log.read_text(encoding="UTF-8", errors="replace")
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def main() -> int:
    """Parse the command line, render the page and report the PNG."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("page", help="A URL, or the path of a local HTML file.")
    parser.add_argument("png", type=Path, help="The PNG file to write.")
    parser.add_argument("--width", type=int, default=1280, help="Default: 1280.")
    parser.add_argument("--height", type=int, default=800, help="Default: 800.")
    parser.add_argument(
        "--scheme",
        choices=[*sorted(SCHEMES), "system"],
        default="light",
        help="The color scheme the page gets. Default: light.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30,
        metavar="SECONDS",
        help="The longest time to wait for Chromium. Default: 30.",
    )
    args = parser.parse_args()
    if args.width < MIN_WIDTH:
        parser.error(f"Chromium crops a window narrower than {MIN_WIDTH} pixels.")
    if not Path(CHROMIUM).exists():
        parser.error(f"{CHROMIUM} does not exist. Set CHROMIUM to the binary.")

    png = args.png.expanduser().resolve()
    png.parent.mkdir(parents=True, exist_ok=True)
    png.unlink(missing_ok=True)
    stderr = render(
        page_url(args.page), png, args.width, args.height, args.scheme, args.timeout
    )
    if not png.exists() or not png.stat().st_size:
        print(f"Chromium wrote no PNG to {png}.", file=sys.stderr)
        print(stderr[-2000:], file=sys.stderr)
        return 1
    print(f"{png} ({png.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
