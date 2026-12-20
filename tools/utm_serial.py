#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Drive the serial console of a UTM guest from scripts.

A UTM serial device in TCP server mode listens on `127.0.0.1:{port}`, and QEMU
serves one client at a time. `serve` holds that connection for as long as it
runs, so the other subcommands work on files of a state folder:

- `serial.log` gets every byte the guest prints.
- `serial.in` is a FIFO: what a writer puts in it is typed to the guest.
- `stop`, once it exists, ends `serve`.

`serve` reconnects when the guest restarts. Start it in the background, then
use the others:

    utm_serial.py serve 47124 ~/vm-state/aosc &
    utm_serial.py wait ~/vm-state/aosc 'login: *$' --timeout 300
    utm_serial.py send ~/vm-state/aosc 'root\\r'
    utm_serial.py run ~/vm-state/aosc 'lsblk' --timeout 30

`send` decodes Python escapes: `\\r` is Enter, `\\033[A` and `\\033[B` are the
arrow keys, `\\033` alone is Esc. `--after` waits for a text to appear first:
some boot loaders read a key only within a short window after a message.

`run` types a shell command followed by `echo __END$((N+1))__ $?`. The guest
echoes the line with the marker unexpanded and prints it expanded, so the
marker cannot match the echo, and the number after it is the exit code.
"""

from __future__ import annotations

import argparse
import fcntl
import os
import random
import re
import socket
import sys
import threading
import time
from pathlib import Path

ANSI = re.compile(
    rb"\x1b\[[0-9;?]*[ -/]*[@-~]"  # CSI sequences.
    rb"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC sequences.
    rb"|\x1b[()][A-Za-z0-9]"  # Character set selection.
    rb"|\x1b[=>78DEHMc]"  # Keypad modes, cursor save and restore, index.
)
CONTROL = re.compile(rb"[\x00-\x08\x0b-\x1f\x7f]")

KEY_DELAY = 0.01
"""Seconds between two typed bytes: boot loaders drop keys sent in a burst."""

REPEAT_DELAY = 0.15
"""Seconds between two repeats of `send --repeat`."""

SHOWN_CHARACTERS = 6000
"""Characters of cleaned output that `wait` and `text` print."""


def clean(raw: bytes) -> str:
    """Drop terminal control sequences and normalize line ends."""
    text = ANSI.sub(b"", raw)
    text = text.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return CONTROL.sub(b"", text).decode("UTF-8", errors="replace")


def log_size(state: Path) -> int:
    log = state / "serial.log"
    return log.stat().st_size if log.exists() else 0


def serve(port: int, state: Path) -> None:
    """Relay the serial console to the log, and the FIFO to the console."""
    state.mkdir(parents=True, exist_ok=True)
    fifo, stop = state / "serial.in", state / "stop"
    stop.unlink(missing_ok=True)
    if not fifo.exists():
        os.mkfifo(fifo)
    current: list[socket.socket] = []

    def type_fifo() -> None:
        while True:
            # Opening a FIFO for reading blocks until a writer opens it.
            with fifo.open("rb") as stream:
                payload = stream.read()
            for byte in payload:
                if current:
                    try:
                        current[0].sendall(bytes([byte]))
                    except OSError:
                        break
                time.sleep(KEY_DELAY)

    threading.Thread(target=type_fifo, daemon=True).start()
    with (state / "serial.log").open("ab", buffering=0) as out:
        while not stop.exists():
            try:
                sock = socket.create_connection(("127.0.0.1", port), timeout=5)
            except OSError:
                time.sleep(1)
                continue
            sock.settimeout(1)
            current[:] = [sock]
            out.write(
                f"\n[utm_serial: connected {time.strftime('%H:%M:%S')}]\n".encode()
            )
            while not stop.exists():
                try:
                    chunk = sock.recv(65536)
                except TimeoutError:
                    continue
                except OSError:
                    break
                if not chunk:
                    break
                out.write(chunk)
            current.clear()
            sock.close()
            out.write(
                f"\n[utm_serial: disconnected {time.strftime('%H:%M:%S')}]\n".encode()
            )


def wait(state: Path, pattern: str, timeout: float, offset: int) -> int:
    """Wait until `pattern` matches the cleaned log after `offset`."""
    regex = re.compile(pattern)
    deadline = time.monotonic() + timeout
    while True:
        raw = (state / "serial.log").read_bytes()[offset:]
        text = clean(raw)
        found = regex.search(text)
        if found or time.monotonic() > deadline:
            print(text[-SHOWN_CHARACTERS:])
            print(f"[{'offset' if found else 'timeout, offset'} {offset + len(raw)}]")
            return 0 if found else 1
        time.sleep(0.5)


def write_fifo(state: Path, payload: bytes) -> None:
    """Hand `payload` to `serve`, which types it."""
    fifo = state / "serial.in"
    deadline = time.monotonic() + 3
    while True:
        try:
            # Non-blocking, so a missing reader fails instead of hanging.
            descriptor = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            break
        except OSError:
            # `serve` reopens the FIFO after each writer: retry for a moment.
            if time.monotonic() > deadline:
                sys.exit(f"{fifo}: no reader, start `utm_serial.py serve` first")
            time.sleep(0.05)
    flags = fcntl.fcntl(descriptor, fcntl.F_GETFL)
    fcntl.fcntl(descriptor, fcntl.F_SETFL, flags & ~os.O_NONBLOCK)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(payload)


def send(
    state: Path,
    text: str,
    after: str | None,
    offset: int | None,
    repeat: int,
    timeout: float,
) -> int:
    """Type `text`, once `after` shows up in the log past `offset` when given."""
    # Escapes apply to the UTF-8 bytes, so non-ASCII text passes through.
    payload = text.encode().decode("unicode_escape").encode("latin-1")
    if after is not None:
        offset, marker = log_size(state) if offset is None else offset, after.encode()
        deadline = time.monotonic() + timeout
        while marker not in (state / "serial.log").read_bytes()[offset:]:
            if time.monotonic() > deadline:
                print(f"{after!r} did not show up within {timeout} s", file=sys.stderr)
                return 1
            time.sleep(0.02)
    for index in range(repeat):
        if index:
            time.sleep(REPEAT_DELAY)
        write_fifo(state, payload)
    return 0


def run(state: Path, command: str, timeout: float) -> int:
    """Run `command` on the guest's shell, print its output, return its exit code."""
    token = random.randrange(10_000, 99_999)
    offset = log_size(state)
    write_fifo(state, f"{command}; echo __END$(({token}+1))__ $?\r".encode())
    marker = re.compile(rf"__END{token + 1}__ (\d+)")
    deadline = time.monotonic() + timeout
    while True:
        text = clean((state / "serial.log").read_bytes()[offset:])
        if found := marker.search(text):
            # The echoed line ends with the unexpanded marker: keep what follows.
            print(text[: found.start()].rsplit("__ $?", 1)[-1].strip("\n"))
            return int(found.group(1))
        if time.monotonic() > deadline:
            print(text[-SHOWN_CHARACTERS:])
            print("[timeout]")
            return 124
        time.sleep(0.5)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)

    serve_parser = commands.add_parser(
        "serve", help="relay the console until the stop file exists"
    )
    serve_parser.add_argument("port", type=int)
    serve_parser.add_argument("state", type=Path)

    wait_parser = commands.add_parser(
        "wait", help="wait for a regular expression in the log"
    )
    wait_parser.add_argument("state", type=Path)
    wait_parser.add_argument("pattern")
    wait_parser.add_argument("--timeout", type=float, default=60)
    wait_parser.add_argument(
        "--offset", type=int, default=0, help="byte of the log to search from"
    )

    text_parser = commands.add_parser("text", help="print the cleaned log")
    text_parser.add_argument("state", type=Path)
    text_parser.add_argument("--offset", type=int, default=0)

    send_parser = commands.add_parser("send", help="type text, escapes decoded")
    send_parser.add_argument("state", type=Path)
    send_parser.add_argument("text")
    send_parser.add_argument("--after", help="wait for this text in new output first")
    send_parser.add_argument(
        "--offset",
        type=int,
        help="byte of the log to search --after from, default its end",
    )
    send_parser.add_argument("--repeat", type=int, default=1)
    send_parser.add_argument("--timeout", type=float, default=120)

    run_parser = commands.add_parser(
        "run", help="run a shell command on a logged-in console"
    )
    run_parser.add_argument("state", type=Path)
    run_parser.add_argument("shell_command")
    run_parser.add_argument("--timeout", type=float, default=60)

    args = parser.parse_args()
    if args.command == "serve":
        serve(args.port, args.state)
        return 0
    if args.command == "wait":
        return wait(args.state, args.pattern, args.timeout, args.offset)
    if args.command == "text":
        raw = (args.state / "serial.log").read_bytes()[args.offset :]
        print(clean(raw)[-SHOWN_CHARACTERS:])
        print(f"[offset {args.offset + len(raw)}]")
        return 0
    if args.command == "send":
        return send(
            args.state, args.text, args.after, args.offset, args.repeat, args.timeout
        )
    return run(args.state, args.shell_command, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
