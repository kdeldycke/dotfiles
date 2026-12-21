#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Read the screen of a UTM guest, and type and click on it, through QMP.

`utm_new_guest.py` gives each guest a QMP monitor on `127.0.0.1:{port}`. QEMU
serves several QMP clients at once, so each command opens a connection of its
own, and none needs the guest's serial console:

    utm_qmp.py screenshot 47125 ~/screen.png
    utm_qmp.py keys 47125 esc ctrl-x
    utm_qmp.py type 47125 'console=ttyS0,115200\\n'
    utm_qmp.py click 47125 512 384

`screenshot` has QEMU write a PPM image into the temporary folder of its own
sandbox, which it can write to, then saves that image as a PNG at the path
given. UTM's QEMU is built without libpng, so it writes no PNG itself.

`keys` presses each key or chord in turn. A chord joins QEMU key names with
`-`: `ret`, `esc`, `tab`, `spc`, `f10`, `up`, `ctrl-alt-delete`.

`type` types text as keys of a US keyboard, Python escapes decoded: `\\n` is
Enter, `\\t` is Tab. The guest's own keymap decides what each key gives: under
US-International, `'`, `"`, `~`, `^` and the backtick are dead keys.

`click` moves the absolute pointer to a pixel of the current screen and
clicks, through the USB tablet that UTM gives each guest.
"""

from __future__ import annotations

import argparse
import json
import re
import socket
import struct
import sys
import time
import uuid
import zlib
from pathlib import Path

SANDBOX_TMP = Path.home() / "Library/Containers/com.utmapp.QEMUHelper/Data/tmp"
"""The folder that QEMU, sandboxed in UTM's helper, can write a file to."""

PPM_HEADER = re.compile(rb"P6\s(\d+)\s(\d+)\s(\d+)\s")

ABS_MAX = 0x7FFF
"""The highest value of an absolute pointer axis in QEMU."""

KEY_HOLD = 40
"""Milliseconds a typed key stays down."""

KEY_GAP = 0.03
"""Seconds between two typed keys: some boot loaders drop keys sent in a burst.

An emulated guest can need a slower pace: at the defaults, Haiku under
emulation dropped some keys and repeated others until another key came. With
`--hold 130 --gap 0.35` it dropped few, and still some on a long line, so check
a typed line on screen before pressing Enter.
"""

UNSHIFTED = {
    " ": "spc",
    "\n": "ret",
    "\t": "tab",
    "-": "minus",
    "=": "equal",
    "[": "bracket_left",
    "]": "bracket_right",
    "\\": "backslash",
    ";": "semicolon",
    "'": "apostrophe",
    "`": "grave_accent",
    ",": "comma",
    ".": "dot",
    "/": "slash",
}
"""Characters typed without Shift, and their QEMU key names."""

SHIFTED = {
    "!": "1",
    "@": "2",
    "#": "3",
    "$": "4",
    "%": "5",
    "^": "6",
    "&": "7",
    "*": "8",
    "(": "9",
    ")": "0",
    "_": "minus",
    "+": "equal",
    "{": "bracket_left",
    "}": "bracket_right",
    "|": "backslash",
    ":": "semicolon",
    '"': "apostrophe",
    "~": "grave_accent",
    "<": "comma",
    ">": "dot",
    "?": "slash",
}
"""Characters typed with Shift, and the QEMU key name each one shifts."""


class Monitor:
    """A QMP session: one JSON object per line in each direction."""

    def __init__(self, port: int) -> None:
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=30)
        self.stream = self.sock.makefile("rb")
        self.read()
        self.execute("qmp_capabilities")

    def read(self) -> dict:
        while True:
            line = self.stream.readline()
            if not line:
                sys.exit("QMP closed the connection")
            message = json.loads(line)
            # Events arrive at any time: skip them.
            if "event" not in message:
                return message

    def execute(self, command: str, **arguments) -> dict:
        request = {"execute": command}
        if arguments:
            request["arguments"] = arguments
        self.sock.sendall(json.dumps(request).encode() + b"\r\n")
        reply = self.read()
        if "error" in reply:
            sys.exit(f"{command}: {reply['error'].get('desc', reply['error'])}")
        return reply.get("return", {})


def png_chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


def ppm_to_png(ppm: bytes) -> tuple[bytes, int, int]:
    """Convert a binary PPM with 8-bit samples, as QEMU writes it, to a PNG."""
    # The header is `P6`, the width, the height and the maximum sample value,
    # each followed by one whitespace character, then the RGB samples. A sample
    # can be a whitespace byte, so the header is matched, never split.
    header = PPM_HEADER.match(ppm)
    if header is None:
        sys.exit(f"not a binary PPM: {ppm[:16]!r}")
    width, height = int(header.group(1)), int(header.group(2))
    pixels = ppm[header.end() :]
    stride = width * 3
    # Each PNG row starts with its filter type, 0 for none.
    rows = b"".join(
        b"\x00" + pixels[row * stride : (row + 1) * stride] for row in range(height)
    )
    # 8-bit samples, truecolor, deflate, no filter method, no interlace.
    image_header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", image_header)
        + png_chunk(b"IDAT", zlib.compress(rows, 6))
        + png_chunk(b"IEND", b"")
    )
    return png, width, height


def screenshot(monitor: Monitor, target: Path | None) -> tuple[int, int]:
    """Save the screen as a PNG at `target`, and return its width and height."""
    dump = SANDBOX_TMP / f"utm_qmp-{uuid.uuid4().hex}.ppm"
    monitor.execute("screendump", filename=str(dump), format="ppm")
    try:
        png, width, height = ppm_to_png(dump.read_bytes())
    finally:
        dump.unlink(missing_ok=True)
    if target is not None:
        target.write_bytes(png)
    return width, height


def key(name: str) -> dict:
    return {"type": "qcode", "data": name}


def press(
    monitor: Monitor, chord: list[str], gap: float = KEY_GAP, hold: int = KEY_HOLD
) -> None:
    monitor.execute(
        "send-key", keys=[key(name) for name in chord], **{"hold-time": hold}
    )
    time.sleep(gap + hold / 1000)


def type_text(monitor: Monitor, text: str, gap: float, hold: int) -> None:
    for character in text:
        if character.isascii() and character.isalnum():
            chord = ["shift", character.lower()] if character.isupper() else [character]
        elif character in UNSHIFTED:
            chord = [UNSHIFTED[character]]
        elif character in SHIFTED:
            chord = ["shift", SHIFTED[character]]
        else:
            sys.exit(f"no key types {character!r} on a US layout")
        press(monitor, chord, gap, hold)


def click(monitor: Monitor, x: int, y: int, button: str, count: int) -> None:
    width, height = screenshot(monitor, None)
    position = [
        {
            "type": "abs",
            "data": {"axis": "x", "value": x * ABS_MAX // max(width - 1, 1)},
        },
        {
            "type": "abs",
            "data": {"axis": "y", "value": y * ABS_MAX // max(height - 1, 1)},
        },
    ]
    monitor.execute("input-send-event", events=position)
    time.sleep(0.1)
    for _ in range(count):
        for down in (True, False):
            monitor.execute(
                "input-send-event",
                events=[{"type": "btn", "data": {"down": down, "button": button}}],
            )
            time.sleep(0.05)
        time.sleep(0.1)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)

    screenshot_parser = commands.add_parser("screenshot", help="save the screen as PNG")
    screenshot_parser.add_argument("port", type=int)
    screenshot_parser.add_argument("target", type=Path)

    keys_parser = commands.add_parser("keys", help="press keys or chords in turn")
    keys_parser.add_argument("port", type=int)
    keys_parser.add_argument("chords", nargs="+")
    keys_parser.add_argument(
        "--repeat", type=int, default=1, help="press the whole list this many times"
    )

    type_parser = commands.add_parser("type", help="type text, escapes decoded")
    type_parser.add_argument("port", type=int)
    type_parser.add_argument("text")
    type_parser.add_argument(
        "--gap",
        type=float,
        default=KEY_GAP,
        help=f"seconds between keys, default {KEY_GAP}",
    )
    type_parser.add_argument(
        "--hold",
        type=int,
        default=KEY_HOLD,
        help=f"milliseconds a key stays down, default {KEY_HOLD}",
    )

    click_parser = commands.add_parser("click", help="click a pixel of the screen")
    click_parser.add_argument("port", type=int)
    click_parser.add_argument("x", type=int)
    click_parser.add_argument("y", type=int)
    click_parser.add_argument(
        "--button", choices=("left", "middle", "right"), default="left"
    )
    click_parser.add_argument("--double", action="store_true")

    args = parser.parse_args()
    monitor = Monitor(args.port)
    if args.command == "screenshot":
        width, height = screenshot(monitor, args.target.expanduser())
        print(f"{args.target} {width}x{height}")
    elif args.command == "keys":
        for _ in range(args.repeat):
            for chord in args.chords:
                press(monitor, chord.split("-"))
    elif args.command == "type":
        type_text(
            monitor, args.text.encode().decode("unicode_escape"), args.gap, args.hold
        )
    else:
        click(monitor, args.x, args.y, args.button, 2 if args.double else 1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
