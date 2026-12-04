#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Print the DDC brightness range of each external display.

MonitorControl caps the brightness range it detects at 100. A display that
reports a higher maximum needs a record of the Mac's file in the private
inframatic inventory, which raises it.

The values come over DDC/CI, through the private `IOAVService` API of Apple
Silicon Macs. Each `DCPAVServiceProxy` takes the name of the framebuffer listed
before it in the registry, as MonitorControl does. The script sends only Get VCP
Feature requests, which change nothing on the display.
"""

from __future__ import annotations

import ctypes
import time
from typing import Any

CF_STRING_ENCODING_UTF8 = 0x08000100
DDC_CHIP_ADDRESS = 0x37
DDC_DATA_ADDRESS = 0x51
DDC_DISPLAY_ADDRESS = DDC_CHIP_ADDRESS << 1
DDC_HOST_ADDRESS = 0x50
FRAMEBUFFER_NAMES = {"AppleCLCD2", "IOMobileFramebufferShim"}
IO_REGISTRY_ITERATE_RECURSIVELY = 1
VCP_BRIGHTNESS = 0x10

cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
iokit = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")


def declare(lib: ctypes.CDLL, name: str, restype: Any, *argtypes: Any) -> Any:
    func = getattr(lib, name)
    func.restype = restype
    func.argtypes = list(argtypes)
    return func


c_void_p, c_uint32, c_int = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int

CFStringCreateWithCString = declare(
    cf, "CFStringCreateWithCString", c_void_p, c_void_p, ctypes.c_char_p, c_uint32
)
CFGetTypeID = declare(cf, "CFGetTypeID", ctypes.c_ulong, c_void_p)
CFDictionaryGetTypeID = declare(cf, "CFDictionaryGetTypeID", ctypes.c_ulong)
CFStringGetTypeID = declare(cf, "CFStringGetTypeID", ctypes.c_ulong)
CFDictionaryGetValue = declare(cf, "CFDictionaryGetValue", c_void_p, c_void_p, c_void_p)
CFStringGetCString = declare(
    cf,
    "CFStringGetCString",
    ctypes.c_bool,
    c_void_p,
    ctypes.c_char_p,
    ctypes.c_long,
    c_uint32,
)
CFRelease = declare(cf, "CFRelease", None, c_void_p)

IORegistryGetRootEntry = declare(iokit, "IORegistryGetRootEntry", c_uint32, c_uint32)
IORegistryEntryCreateIterator = declare(
    iokit,
    "IORegistryEntryCreateIterator",
    c_int,
    c_uint32,
    ctypes.c_char_p,
    c_uint32,
    ctypes.POINTER(c_uint32),
)
IOIteratorNext = declare(iokit, "IOIteratorNext", c_uint32, c_uint32)
IORegistryEntryGetName = declare(
    iokit, "IORegistryEntryGetName", c_int, c_uint32, ctypes.c_char_p
)
IORegistryEntryGetRegistryEntryID = declare(
    iokit,
    "IORegistryEntryGetRegistryEntryID",
    c_int,
    c_uint32,
    ctypes.POINTER(ctypes.c_uint64),
)
IORegistryEntryCreateCFProperty = declare(
    iokit,
    "IORegistryEntryCreateCFProperty",
    c_void_p,
    c_uint32,
    c_void_p,
    c_void_p,
    c_uint32,
)
IOAVServiceCreateWithService = declare(
    iokit, "IOAVServiceCreateWithService", c_void_p, c_void_p, c_uint32
)
IOAVServiceWriteI2C = declare(
    iokit,
    "IOAVServiceWriteI2C",
    c_int,
    c_void_p,
    c_uint32,
    c_uint32,
    c_void_p,
    c_uint32,
)
IOAVServiceReadI2C = declare(
    iokit, "IOAVServiceReadI2C", c_int, c_void_p, c_uint32, c_uint32, c_void_p, c_uint32
)


def cf_string(text: str) -> int:
    ref: int = CFStringCreateWithCString(None, text.encode(), CF_STRING_ENCODING_UTF8)
    return ref


def to_str(ref: int | None) -> str | None:
    if not ref or CFGetTypeID(ref) != CFStringGetTypeID():
        return None
    buffer = ctypes.create_string_buffer(256)
    if not CFStringGetCString(ref, buffer, len(buffer), CF_STRING_ENCODING_UTF8):
        return None
    return bytes(buffer.value).decode()


def dict_get(ref: int | None, key: str) -> int | None:
    if not ref or CFGetTypeID(ref) != CFDictionaryGetTypeID():
        return None
    value: int | None = CFDictionaryGetValue(ref, cf_string(key))
    return value


def string_property(entry: int, key: str) -> str | None:
    ref = IORegistryEntryCreateCFProperty(entry, cf_string(key), None, 0)
    if not ref:
        return None
    try:
        return to_str(ref)
    finally:
        CFRelease(ref)


def product_name(entry: int) -> str | None:
    attributes = IORegistryEntryCreateCFProperty(
        entry, cf_string("DisplayAttributes"), None, 0
    )
    if not attributes:
        return None
    try:
        return to_str(
            dict_get(dict_get(attributes, "ProductAttributes"), "ProductName")
        )
    finally:
        CFRelease(attributes)


def xor(seed: int, data: bytes) -> int:
    for byte in data:
        seed ^= byte
    return seed


def read_vcp(service: int, code: int) -> bytes | None:
    """Return the 11-byte Get VCP reply, or `None` when every attempt fails.

    The reply holds, in order: the display address, the length, the reply opcode
    `0x02`, the result code, the VCP code, its type, the maximum on two bytes, the
    current value on two bytes, and the checksum.
    """
    # MonitorControl seeds the request checksum with the display address alone,
    # the DDC/CI standard adds the data address: try both.
    for seed in (DDC_DISPLAY_ADDRESS, DDC_DISPLAY_ADDRESS ^ DDC_DATA_ADDRESS):
        request = (ctypes.c_uint8 * 4)(0x82, 0x01, code, 0)
        request[3] = xor(seed, bytes(request)[:3])
        for _attempt in range(4):
            for _cycle in range(2):
                time.sleep(0.01)
                IOAVServiceWriteI2C(
                    service, DDC_CHIP_ADDRESS, DDC_DATA_ADDRESS, request, 4
                )
            time.sleep(0.05)
            reply = (ctypes.c_uint8 * 11)()
            if IOAVServiceReadI2C(service, DDC_CHIP_ADDRESS, 0, reply, 11) == 0:
                data = bytes(reply)
                if (
                    xor(DDC_HOST_ADDRESS, data[:10]) == data[10]
                    and data[2] == 0x02
                    and data[4] == code
                ):
                    return data
            time.sleep(0.02)
    return None


def external_services() -> list[tuple[str, int]]:
    """List each external `DCPAVServiceProxy` entry with the name of its display."""
    iterator = c_uint32()
    root = IORegistryGetRootEntry(0)
    if IORegistryEntryCreateIterator(
        root, b"IOService", IO_REGISTRY_ITERATE_RECURSIVELY, ctypes.byref(iterator)
    ):
        raise SystemExit("Cannot walk the IORegistry.")
    services: list[tuple[str, int]] = []
    display = None
    while entry := IOIteratorNext(iterator):
        name_buffer = ctypes.create_string_buffer(128)
        IORegistryEntryGetName(entry, name_buffer)
        name = name_buffer.value.decode()
        if name in FRAMEBUFFER_NAMES:
            display = product_name(entry)
        elif (
            name == "DCPAVServiceProxy"
            and string_property(entry, "Location") == "External"
        ):
            entry_id = ctypes.c_uint64()
            IORegistryEntryGetRegistryEntryID(entry, ctypes.byref(entry_id))
            services.append((display or f"Service {entry_id.value:#x}", entry))
    return services


def main() -> None:
    failed = False
    # The registry walk ends early when a DDC channel closes during it, so the
    # walk lists every display before any channel opens.
    for label, entry in external_services():
        service = IOAVServiceCreateWithService(None, entry)
        if not service:
            # The call returns NULL under the Bash sandbox of Claude Code.
            print(f"{label}: cannot open the DDC channel.")
            failed = True
            continue
        try:
            reply = read_vcp(service, VCP_BRIGHTNESS)
        finally:
            CFRelease(service)
        if reply is None:
            print(f"{label}: no valid DDC reply.")
            failed = True
        elif reply[3]:
            print(f"{label}: no brightness control over DDC (result code {reply[3]}).")
        else:
            maximum, current = reply[6] << 8 | reply[7], reply[8] << 8 | reply[9]
            print(f"{label}: maximum {maximum}, current {current}.")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
