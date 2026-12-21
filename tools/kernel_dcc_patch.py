#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
r"""Disable the DCC console probe of an arm64 Linux kernel Image, in place.

A kernel built with `CONFIG_HVC_DCC=y` probes the Debug Communications Channel
in `hvc_dcc_check()` at `console_init` time. Apple's hypervisor answers the
`msr dbgdtrtx_el0` of that probe with an undefined instruction exception, so the
kernel panics before any console registers, and the guest resets with no
output. Every arm64 AOSC OS kernel a virtual machine can run sets that option.
That is reported upstream as
[AOSC-Dev/aosc-os-abbs#18897](https://github.com/AOSC-Dev/aosc-os-abbs/issues/18897):
once AOSC turns the option off, delete this script and the guest hook below.

This finds the inlined `__dcc_putchar('\n')` of the probe (`mov x0, #0xa; msr
dbgdtrtx_el0, x0; isb`), turns its `msr` into a `nop`, and turns the next `mrs
Xt, mdccsr_el0` into `movz Xt, #0x2000, lsl #16`. The transmit FIFO then always
reads full, the probe times out after `HZ / 10`, and the DCC console never
registers. A patched kernel is left as it is, and so is a kernel with no DCC
probe.

Usage:
  kernel_dcc_patch.py {kernel Image} [{kernel Image} ...]
  kernel_dcc_patch.py --inside {container} {stock kernel Image}

`--inside` patches the bytes of a stock kernel where they sit in a larger file,
like `boot/kernel` inside an installer ISO. Patch a clone of the ISO
(`/bin/cp -c`), never the download.

A guest keeps its kernels patched with a copy of this file at
`/usr/local/sbin/dcc-patch`, which `/etc/apt/apt.conf.d/99-dcc-patch` runs
after each dpkg run, oma included:

    DPkg::Post-Invoke {
      "python3 /usr/local/sbin/dcc-patch /boot/vmlinux-* || echo dcc-patch failed";
    };

The guest has no uv, hence `python3` in front of the script. A failure names the
kernel left unpatched: that kernel panics at its next boot.
"""

from __future__ import annotations

import hashlib
import mmap
import struct
import sys

PROBE = struct.pack("<III", 0xD2800140, 0xD5130500, 0xD5033FDF)
"""`mov x0, #0xa; msr dbgdtrtx_el0, x0; isb`: the inlined `__dcc_putchar('\\n')`."""

PATCHED_PROBE = struct.pack("<III", 0xD2800140, 0xD503201F, 0xD5033FDF)
"""The same three instructions once the `msr` is a `nop`."""

MSR_DBGDTRTX = 0xD5130500
"""`msr dbgdtrtx_el0, Xt`, with `Rt` in bits 0 to 4."""

MRS_MDCCSR = 0xD5330100
"""`mrs Xt, mdccsr_el0`, with `Rt` in bits 0 to 4."""

NOP = 0xD503201F

TX_FULL = 0xD2A40000
"""`movz Xt, #0x2000, lsl #16`: bit 29, the TX full flag of `MDCCSR_EL0`."""

SCAN_WORDS = 32
"""Instructions after the probe's `msr` to search for its status read."""


class PatchError(Exception):
    """The kernel has a DCC probe this script does not know how to disable."""


def aligned_hits(data: bytes | mmap.mmap, needle: bytes) -> list[int]:
    """Return the 4-byte aligned offsets of `needle` in `data`."""
    hits: list[int] = []
    start = 0
    while (position := data.find(needle, start)) != -1:
        if position % 4 == 0:
            hits.append(position)
        start = position + 1
    return hits


def plan(data: bytes | mmap.mmap) -> list[tuple[int, int, int]] | None:
    """Return the `(offset, old word, new word)` edits that disable the probe.

    The list is empty when the kernel is already patched, and `None` when the
    kernel has no DCC probe at all, like a build without `CONFIG_HVC_DCC`.
    """
    probes = aligned_hits(data, PROBE)
    if not probes:
        if len(aligned_hits(data, PATCHED_PROBE)) == 1:
            return []
        # A DCC-enabled kernel always writes dbgdtrtx_el0 somewhere: with no
        # known probe, that means a code layout this script does not handle.
        for rt in range(32):
            if aligned_hits(data, struct.pack("<I", MSR_DBGDTRTX | rt)):
                raise PatchError(
                    "msr dbgdtrtx_el0 found outside the known probe layout"
                )
        return None
    if len(probes) != 1:
        raise PatchError(f"expected one DCC probe, found {len(probes)}")
    msr = probes[0] + 4
    edits = [(msr, MSR_DBGDTRTX, NOP)]
    for index in range(1, SCAN_WORDS + 1):
        offset = msr + 4 * index
        word = int(struct.unpack_from("<I", data, offset)[0])
        if word & 0xFFFFFFE0 == MRS_MDCCSR:
            edits.append((offset, word, TX_FULL | (word & 0x1F)))
            return edits
    raise PatchError("no mrs mdccsr_el0 after the DCC probe")


def apply(
    buffer: bytearray | mmap.mmap, edits: list[tuple[int, int, int]], base: int = 0
) -> None:
    """Write each edit at `base` plus its offset, after checking the old word."""
    for offset, old, new in edits:
        (current,) = struct.unpack_from("<I", buffer, base + offset)
        if current != old:
            raise PatchError(
                f"word at {base + offset:#x} is {current:#010x}, not {old:#010x}"
            )
        struct.pack_into("<I", buffer, base + offset, new)
        print(f"  {base + offset:#x}: {old:#010x} -> {new:#010x}")


def patch_file(path: str) -> None:
    """Patch one kernel Image file in place."""
    with open(path, "r+b") as stream, mmap.mmap(stream.fileno(), 0) as data:
        edits = plan(data)
        if edits is None:
            print(f"{path}: no DCC console probe, nothing to patch")
            return
        print(f"{path}: {f'{len(edits)} edits' if edits else 'already patched'}")
        apply(data, edits)
        data.flush()
        print(f"  sha256 {hashlib.sha256(data).hexdigest()}")


def patch_inside(container: str, reference: str) -> None:
    """Patch the copy of the `reference` kernel stored whole inside `container`."""
    with open(reference, "rb") as stream:
        kernel = stream.read()
    edits = plan(kernel)
    if not edits:
        raise PatchError(f"{reference} has nothing to patch")
    with open(container, "r+b") as stream, mmap.mmap(stream.fileno(), 0) as data:
        base = data.find(kernel[: 1 << 20])
        if base == -1 or data[base : base + len(kernel)] != kernel:
            raise PatchError(f"{reference} is not stored whole inside {container}")
        print(f"{container}: kernel at {base:#x}, {len(edits)} edits")
        apply(data, edits, base)
        data.flush()


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0
    if sys.argv[1] == "--inside":
        try:
            patch_inside(sys.argv[2], sys.argv[3])
        except (OSError, PatchError) as error:
            print(error, file=sys.stderr)
            return 1
        return 0
    failed = 0
    for name in sys.argv[1:]:
        try:
            patch_file(name)
        except (OSError, PatchError) as error:
            print(f"{name}: {error}", file=sys.stderr)
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
