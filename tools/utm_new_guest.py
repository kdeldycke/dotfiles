#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Create a UTM guest from an installer ISO, then detach the ISO, with no GUI step.

`create {name} {iso}` writes an arm64 guest into UTM's default storage: a
`config.plist`, a blank qcow2 disk, and an APFS clone of the ISO, which costs no
space. The ISO comes first in the drive list, so QEMU boots it first. A serial
port in TCP server mode on `127.0.0.1` lets `utm_serial.py` drive the installer:
the first port from 47123 up that no other guest takes.

`detach-iso {name}` drops the CD drives of a stopped guest and moves their
images to the Trash.

UTM reads a new bundle or an edited `config.plist` only at launch, so both
commands quit UTM and open it again. They refuse to run while a guest is not
stopped, since quitting UTM would stop it.

The guest runs under Apple's hypervisor with a `virt` machine, UEFI,
`virtio-gpu-pci` and the shared network. An x86_64 guest needs `q35` and
emulation, which this does not write.
"""

from __future__ import annotations

import argparse
import os
import plistlib
import random
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

UTM_APP = Path("/Applications/UTM.app")
UTMCTL = UTM_APP / "Contents/MacOS/utmctl"
FRAMEWORKS = UTM_APP / "Contents/Frameworks"
STORAGE = Path.home() / "Library/Containers/com.utmapp.UTM/Data/Documents"

FIRST_SERIAL_PORT = 47123

QEMU_IMG_LAUNCHER = r"""
#include <dlfcn.h>
#include <stdio.h>
int main(int argc, char **argv) {
    void *h = dlopen("@FRAMEWORKS@/qemu-img.framework/qemu-img", RTLD_NOW);
    if (!h) { fprintf(stderr, "dlopen: %s\n", dlerror()); return 127; }
    int (*m)(int, char **) = (int (*)(int, char **))dlsym(h, "main");
    if (!m) { fprintf(stderr, "dlsym: %s\n", dlerror()); return 127; }
    argv[0] = "qemu-img";
    return m(argc, argv);
}
"""
"""UTM ships `qemu-img` as a framework that exports `main`, not as a command."""


def utmctl(*args: str) -> str:
    return subprocess.run(
        [str(UTMCTL), *args],
        capture_output=True,
        text=True,
        encoding="UTF-8",
        check=True,
    ).stdout


def ensure_all_stopped() -> None:
    """Exit when a guest is not stopped: quitting UTM would stop it."""
    busy = []
    for line in utmctl("list").splitlines()[1:]:
        _, status, name = line.split(maxsplit=2)
        if status != "stopped":
            busy.append(f"{name} ({status})")
    if busy:
        sys.exit(f"Stop these guests first: {', '.join(busy)}")


def utm_pid() -> int | None:
    found = subprocess.run(
        ["pgrep", "-x", "UTM"],
        capture_output=True,
        check=False,
        text=True,
        encoding="UTF-8",
    )
    return int(found.stdout.split()[0]) if found.returncode == 0 else None


def quit_utm() -> None:
    if (pid := utm_pid()) is None:
        return
    os.kill(pid, signal.SIGTERM)
    for _ in range(20):
        if utm_pid() is None:
            return
        time.sleep(0.5)
    sys.exit("UTM did not quit")


def open_utm(name: str) -> None:
    subprocess.run(["open", "-g", "-a", str(UTM_APP)], check=True)
    for _ in range(60):
        try:
            if any(line.endswith(f" {name}") for line in utmctl("list").splitlines()):
                return
        except subprocess.CalledProcessError:
            pass
        time.sleep(0.5)
    sys.exit(f"UTM does not list {name}")


def free_serial_port() -> int:
    taken = set()
    for config in STORAGE.glob("*.utm/config.plist"):
        for serial in plistlib.loads(config.read_bytes()).get("Serial", []):
            if "TcpPort" in serial:
                taken.add(serial["TcpPort"])
    port = FIRST_SERIAL_PORT
    while port in taken:
        port += 1
    return port


def create_disk(path: Path, size: str) -> None:
    with tempfile.TemporaryDirectory() as folder:
        source, launcher = Path(folder) / "qemu-img.c", Path(folder) / "qemu-img"
        source.write_text(
            QEMU_IMG_LAUNCHER.replace("@FRAMEWORKS@", str(FRAMEWORKS)), encoding="UTF-8"
        )
        subprocess.run(
            ["/usr/bin/clang", "-O2", "-o", str(launcher), str(source)], check=True
        )
        subprocess.run(
            [
                str(launcher),
                "create",
                "-f",
                "qcow2",
                "-o",
                "compat=1.1,lazy_refcounts=off",
                str(path),
                size,
            ],
            check=True,
            env={**os.environ, "DYLD_FRAMEWORK_PATH": str(FRAMEWORKS)},
        )


def guest_config(
    name: str, iso_name: str, disk_name: str, memory: int, cpus: int, port: int
) -> dict:
    # A locally administered unicast MAC: bit 1 of the first octet set, bit 0 clear.
    octets = [random.randrange(256) for _ in range(6)]
    octets[0] = (octets[0] | 0x02) & 0xFE
    return {
        "Backend": "QEMU",
        "ConfigurationVersion": 4,
        "Display": [
            {
                "DownscalingFilter": "Linear",
                "DynamicResolution": True,
                "Hardware": "virtio-gpu-pci",
                "NativeResolution": False,
                "UpscalingFilter": "Nearest",
            }
        ],
        "Drive": [
            {
                "Identifier": str(uuid.uuid4()).upper(),
                "ImageName": iso_name,
                "ImageType": "CD",
                "Interface": "USB",
                "InterfaceVersion": 1,
                "ReadOnly": True,
            },
            {
                "Identifier": disk_name.removesuffix(".qcow2"),
                "ImageName": disk_name,
                "ImageType": "Disk",
                "Interface": "VirtIO",
                "InterfaceVersion": 1,
                "ReadOnly": False,
            },
        ],
        "Information": {
            "Icon": "linux",
            "IconCustom": False,
            "Name": name,
            "UUID": str(uuid.uuid4()).upper(),
        },
        "Input": {"MaximumUsbShare": 3, "UsbBusSupport": "3.0", "UsbSharing": False},
        "Network": [
            {
                "Hardware": "virtio-net-pci",
                "IsolateFromHost": False,
                "MacAddress": ":".join(f"{octet:02X}" for octet in octets),
                "Mode": "Shared",
                "PortForward": [],
            }
        ],
        "QEMU": {
            "AdditionalArguments": [],
            "BalloonDevice": False,
            "DebugLog": False,
            "Hypervisor": True,
            "PS2Controller": False,
            "RNGDevice": True,
            "RTCLocalTime": False,
            "TPMDevice": False,
            "TSO": False,
            "UEFIBoot": True,
        },
        "Serial": [
            {
                "Mode": "TcpServer",
                "RemoteConnectionAllowed": False,
                "Target": "Auto",
                "TcpPort": port,
                "WaitForConnection": False,
            }
        ],
        "Sharing": {
            "ClipboardSharing": True,
            "DirectoryShareMode": "VirtFS",
            "DirectoryShareReadOnly": False,
        },
        # No sound device: a test guest needs none.
        "Sound": [],
        "System": {
            "Architecture": "aarch64",
            "CPU": "default",
            "CPUCount": cpus,
            "CPUFlagsAdd": [],
            "CPUFlagsRemove": [],
            "ForceMulticore": False,
            "JITCacheSize": 0,
            "MemorySize": memory,
            "Target": "virt",
        },
    }


def create(
    name: str, iso: Path, memory: int, cpus: int, disk: str, port: int | None
) -> None:
    bundle = STORAGE / f"{name}.utm"
    if bundle.exists():
        sys.exit(f"{bundle} already exists")
    ensure_all_stopped()
    port = port or free_serial_port()
    data = bundle / "Data"
    data.mkdir(parents=True)
    disk_name = f"{str(uuid.uuid4()).upper()}.qcow2"
    create_disk(data / disk_name, disk)
    subprocess.run(["/bin/cp", "-c", str(iso), str(data / iso.name)], check=True)
    config = guest_config(name, iso.name, disk_name, memory, cpus, port)
    (bundle / "config.plist").write_bytes(plistlib.dumps(config, fmt=plistlib.FMT_XML))
    quit_utm()
    open_utm(name)
    print(f"bundle  {bundle}")
    print(f"uuid    {config['Information']['UUID']}")
    print(f"mac     {config['Network'][0]['MacAddress']}")
    print(f"serial  127.0.0.1:{port}")


def detach_iso(name: str) -> None:
    bundle = STORAGE / f"{name}.utm"
    path = bundle / "config.plist"
    ensure_all_stopped()
    quit_utm()
    config = plistlib.loads(path.read_bytes())
    drives = config["Drive"]
    config["Drive"] = [drive for drive in drives if drive.get("ImageType") != "CD"]
    path.write_bytes(plistlib.dumps(config, fmt=plistlib.FMT_XML))
    for drive in drives:
        if drive.get("ImageType") == "CD" and (image := drive.get("ImageName")):
            subprocess.run(["/usr/bin/trash", str(bundle / "Data" / image)], check=True)
            print(f"moved to the Trash: {image}")
    open_utm(name)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)

    create_parser = commands.add_parser(
        "create", help="write a guest bundle that boots the ISO"
    )
    create_parser.add_argument(
        "name", help="the guest name in UTM; its first word is the utm-host.py alias"
    )
    create_parser.add_argument("iso", type=Path)
    create_parser.add_argument(
        "--memory", type=int, default=8192, help="MiB, default 8192"
    )
    create_parser.add_argument("--cpus", type=int, default=6, help="default 6")
    create_parser.add_argument(
        "--disk", default="64G", help="qcow2 size, default 64G; the file grows on use"
    )
    create_parser.add_argument(
        "--serial-port",
        type=int,
        help=f"default the first free one from {FIRST_SERIAL_PORT}",
    )

    detach_parser = commands.add_parser(
        "detach-iso", help="drop the CD drives of a stopped guest"
    )
    detach_parser.add_argument("name")

    args = parser.parse_args()
    if args.command == "create":
        create(args.name, args.iso, args.memory, args.cpus, args.disk, args.serial_port)
    else:
        detach_iso(args.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
