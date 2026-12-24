#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Create a UTM guest from an installer image, then detach the image, with no GUI step.

`create {name} {image}` writes a guest into UTM's default storage: a
`config.plist`, a blank qcow2 disk, and an APFS clone of the image, which costs
no space. The image comes first in the drive list, so the firmware boots it
first. An ISO attaches as a CD. A raw disk image (`.img`, or any image with
`--as-disk`) attaches as a writable disk, for a live system that runs from a
USB stick.

Two TCP servers on `127.0.0.1` take the first free ports from 47123 up:

- A serial port, which `utm_serial.py` drives.
- A QMP monitor, which `utm_qmp.py` drives: it reads the screen and types on
  the keyboard of a graphical installer.

`detach-iso {name}` drops the installer image of a stopped guest, CD or disk,
and moves it to the Trash.

UTM reads a new bundle or an edited `config.plist` only at launch, so both
commands quit UTM and open it again. They refuse to run while a guest is not
stopped, since quitting UTM would stop it. A running UTM also registers a
bundle that it opens as a document. But UTM `5.0.9` then warns about the
custom QEMU arguments that add the QMP monitor, in an alert that waits for a
click on OK.

An `aarch64` guest runs under Apple's hypervisor with a `virt` machine,
`virtio-gpu-pci` and a `virtio-net-pci` card. An `x86_64` guest runs under
emulation with a `q35` machine, a standard VGA card and an `e1000` card, which
every x86 system has a driver for. Both boot UEFI, unless `--bios`, and sit on
the shared network.
"""

from __future__ import annotations

import argparse
import os
import plistlib
import random
import re
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import TypedDict

UTM_APP = Path("/Applications/UTM.app")
UTMCTL = UTM_APP / "Contents/MacOS/utmctl"
FRAMEWORKS = UTM_APP / "Contents/Frameworks"
STORAGE = Path.home() / "Library/Containers/com.utmapp.UTM/Data/Documents"

FIRST_PORT = 47123


class Architecture(TypedDict):
    """The settings of one guest architecture.

    A plain dict of these mixed values would type each lookup as their union, so
    `cpus` would read as `int | str`.
    """

    cd_interface: str
    cpus: int
    display: str
    hypervisor: bool
    network: str
    target: str


ARCHITECTURES: dict[str, Architecture] = {
    "aarch64": {
        "cd_interface": "USB",
        "cpus": 6,
        "display": "virtio-gpu-pci",
        "hypervisor": True,
        "network": "virtio-net-pci",
        "target": "virt",
    },
    "x86_64": {
        "cd_interface": "IDE",
        # Emulation spends a host core on each guest core.
        "cpus": 4,
        "display": "VGA",
        "hypervisor": False,
        "network": "e1000",
        "target": "q35",
    },
}
"""The settings each guest architecture gets.

`IDE` on `q35` is the AHCI controller of that machine, which needs no virtio
driver in the guest.
"""

QMP_ARGUMENT = re.compile(r"^tcp:127\.0\.0\.1:(\d+),")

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
    # Right after UTM quits, Launch Services can refuse to open it again with
    # error -600, procNotFound, for a second or two.
    for _ in range(10):
        opened = subprocess.run(["open", "-g", "-a", str(UTM_APP)], check=False)
        if opened.returncode == 0:
            break
        time.sleep(1)
    else:
        sys.exit(f"could not open {UTM_APP}")
    for _ in range(60):
        try:
            if any(line.endswith(f" {name}") for line in utmctl("list").splitlines()):
                return
        except subprocess.CalledProcessError:
            pass
        time.sleep(0.5)
    sys.exit(f"UTM does not list {name}")


def taken_ports() -> set[int]:
    """Collect the serial and QMP ports that the other guests listen on."""
    taken = set()
    for config in STORAGE.glob("*.utm/config.plist"):
        data = plistlib.loads(config.read_bytes())
        for serial in data.get("Serial", []):
            # plistlib returns untyped values. UTM writes the port as an
            # integer, so a value of another type names no port.
            if isinstance(port := serial.get("TcpPort"), int):
                taken.add(port)
        for argument in data.get("QEMU", {}).get("AdditionalArguments", []):
            if found := QMP_ARGUMENT.match(argument):
                taken.add(int(found.group(1)))
    return taken


def free_port(taken: set[int]) -> int:
    port = FIRST_PORT
    while port in taken:
        port += 1
    taken.add(port)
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
    name: str,
    arch: str,
    image_name: str,
    as_disk: bool,
    disk_name: str,
    disk_interface: str,
    memory: int,
    cpus: int,
    uefi: bool,
    serial_port: int,
    qmp_port: int,
) -> dict:
    settings = ARCHITECTURES[arch]
    # A locally administered unicast MAC: bit 1 of the first octet set, bit 0 clear.
    octets = [random.randrange(256) for _ in range(6)]
    octets[0] = (octets[0] | 0x02) & 0xFE
    if as_disk:
        installer = {
            "Identifier": str(uuid.uuid4()).upper(),
            "ImageName": image_name,
            "ImageType": "Disk",
            "Interface": disk_interface,
            "InterfaceVersion": 1,
            "ReadOnly": False,
        }
    else:
        installer = {
            "Identifier": str(uuid.uuid4()).upper(),
            "ImageName": image_name,
            "ImageType": "CD",
            "Interface": settings["cd_interface"],
            "InterfaceVersion": 1,
            "ReadOnly": True,
        }
    return {
        "Backend": "QEMU",
        "ConfigurationVersion": 4,
        "Display": [
            {
                "DownscalingFilter": "Linear",
                "DynamicResolution": True,
                "Hardware": settings["display"],
                "NativeResolution": False,
                "UpscalingFilter": "Nearest",
            }
        ],
        "Drive": [
            installer,
            {
                "Identifier": disk_name.removesuffix(".qcow2"),
                "ImageName": disk_name,
                "ImageType": "Disk",
                "Interface": disk_interface,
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
                "Hardware": settings["network"],
                "IsolateFromHost": False,
                "MacAddress": ":".join(f"{octet:02X}" for octet in octets),
                "Mode": "Shared",
                "PortForward": [],
            }
        ],
        "QEMU": {
            "AdditionalArguments": [
                "-qmp",
                f"tcp:127.0.0.1:{qmp_port},server=on,wait=off",
            ],
            "BalloonDevice": False,
            "DebugLog": False,
            "Hypervisor": settings["hypervisor"],
            "PS2Controller": False,
            "RNGDevice": True,
            "RTCLocalTime": False,
            "TPMDevice": False,
            "TSO": False,
            "UEFIBoot": uefi,
        },
        "Serial": [
            {
                "Mode": "TcpServer",
                "RemoteConnectionAllowed": False,
                "Target": "Auto",
                "TcpPort": serial_port,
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
            "Architecture": arch,
            "CPU": "default",
            "CPUCount": cpus,
            "CPUFlagsAdd": [],
            "CPUFlagsRemove": [],
            # Under emulation, run each guest core on a host thread of its own.
            "ForceMulticore": not settings["hypervisor"],
            "JITCacheSize": 0,
            "MemorySize": memory,
            "Target": settings["target"],
        },
    }


def create(
    name: str,
    image: Path,
    arch: str,
    as_disk: bool,
    disk_interface: str,
    memory: int,
    cpus: int | None,
    disk: str,
    uefi: bool,
) -> None:
    bundle = STORAGE / f"{name}.utm"
    if bundle.exists():
        sys.exit(f"{bundle} already exists")
    ensure_all_stopped()
    taken = taken_ports()
    serial_port, qmp_port = free_port(taken), free_port(taken)
    data = bundle / "Data"
    data.mkdir(parents=True)
    disk_name = f"{str(uuid.uuid4()).upper()}.qcow2"
    create_disk(data / disk_name, disk)
    subprocess.run(["/bin/cp", "-c", str(image), str(data / image.name)], check=True)
    config = guest_config(
        name,
        arch,
        image.name,
        as_disk or image.suffix == ".img",
        disk_name,
        disk_interface,
        memory,
        cpus or ARCHITECTURES[arch]["cpus"],
        uefi,
        serial_port,
        qmp_port,
    )
    (bundle / "config.plist").write_bytes(plistlib.dumps(config, fmt=plistlib.FMT_XML))
    quit_utm()
    open_utm(name)
    print(f"bundle  {bundle}")
    print(f"uuid    {config['Information']['UUID']}")
    print(f"mac     {config['Network'][0]['MacAddress']}")
    print(f"serial  127.0.0.1:{serial_port}")
    print(f"qmp     127.0.0.1:{qmp_port}")


def detach_iso(name: str) -> None:
    """Drop every drive but the qcow2 disks: the CD, or a raw image used as one."""
    bundle = STORAGE / f"{name}.utm"
    path = bundle / "config.plist"
    ensure_all_stopped()
    quit_utm()
    config = plistlib.loads(path.read_bytes())
    drives = config["Drive"]
    installers = [
        drive
        for drive in drives
        if drive.get("ImageType") == "CD"
        or not drive.get("ImageName", "").endswith(".qcow2")
    ]
    config["Drive"] = [drive for drive in drives if drive not in installers]
    path.write_bytes(plistlib.dumps(config, fmt=plistlib.FMT_XML))
    for drive in installers:
        if image := drive.get("ImageName"):
            subprocess.run(["/usr/bin/trash", str(bundle / "Data" / image)], check=True)
            print(f"moved to the Trash: {image}")
    open_utm(name)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)

    create_parser = commands.add_parser(
        "create", help="write a guest bundle that boots the image"
    )
    create_parser.add_argument(
        "name", help="the guest name in UTM; its first word is the utm-host.py alias"
    )
    create_parser.add_argument("image", type=Path, help="an ISO or a raw disk image")
    create_parser.add_argument(
        "--arch", choices=sorted(ARCHITECTURES), default="aarch64"
    )
    create_parser.add_argument(
        "--as-disk",
        action="store_true",
        help="attach the image as a writable disk, not a CD; implied for .img",
    )
    create_parser.add_argument(
        "--disk-interface",
        default="VirtIO",
        help="VirtIO by default; IDE for a system with no virtio driver",
    )
    create_parser.add_argument(
        "--bios", action="store_true", help="boot from a legacy BIOS, not UEFI"
    )
    create_parser.add_argument(
        "--memory", type=int, default=8192, help="MiB, default 8192"
    )
    create_parser.add_argument(
        "--cpus", type=int, help="default 6 for aarch64, 4 for x86_64"
    )
    create_parser.add_argument(
        "--disk", default="64G", help="qcow2 size, default 64G; the file grows on use"
    )

    detach_parser = commands.add_parser(
        "detach-iso", help="drop the installer image of a stopped guest"
    )
    detach_parser.add_argument("name")

    args = parser.parse_args()
    if args.command == "create":
        create(
            args.name,
            args.image,
            args.arch,
            args.as_disk,
            args.disk_interface,
            args.memory,
            args.cpus,
            args.disk,
            not args.bios,
        )
    else:
        detach_iso(args.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
