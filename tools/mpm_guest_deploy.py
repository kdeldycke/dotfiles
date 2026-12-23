#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["packaging"]
# ///
"""Deploy the working tree of mpm to a lab guest that has no pip and no uv.

Every runtime dependency of mpm ships a pure-Python wheel, so the guest needs only
its own Python 3.11 or newer. For each host, the script:

- reads the marker environment of the guest's Python, and walks the runtime
  dependencies of `meta-package-manager` in `uv.lock` for that environment;
- downloads the `none-any` wheel of each locked package, checks it against the
  hash in the lock, and unpacks it into a `site` folder;
- copies a package that the lock takes from a git source, like `extra-platforms`
  before its release, from the sibling checkout of the same name, uncommitted
  edits included, and says when that checkout is not at the locked commit;
- writes a stub `METADATA` for each copied package and for mpm, so that
  `importlib.metadata.version()` answers;
- streams `meta_package_manager/` to `~/mpm/src`, the site to `~/mpm/site` and a
  `~/mpm/mpm` launcher over `ssh`, then runs `~/mpm/mpm --version` there.

`--src-only` sends `~/mpm/src` alone, which takes seconds: use it after each edit,
once a full deploy has put the site in place.

Python's `tarfile` writes the stream, so no AppleDouble file and no extended
attribute of macOS reaches the guest. `ssh` reads `~/.ssh`, which the Bash sandbox
hides: run the script with the sandbox off. Under emulation, a read-only query of
mpm can run past its default timeout of 120 seconds: pass `--timeout` to it.

Example:

    mpm_guest_deploy.py --host slackware --host haiku
    mpm_guest_deploy.py --host slackware --src-only
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import urllib.request
import zipfile
from pathlib import Path

from packaging.markers import Marker

PROJECT = "meta-package-manager"

DEFAULT_REPO = Path.home() / "code" / PROJECT

# The guest's Python prints the keys of `packaging.markers.default_environment()`.
ENVIRONMENT_PROBE = """\
import json, os, platform, sys


def version(info):
    text = f"{info.major}.{info.minor}.{info.micro}"
    if info.releaselevel != "final":
        text += info.releaselevel[0] + str(info.serial)
    return text


print(json.dumps({
    "implementation_name": sys.implementation.name,
    "implementation_version": version(sys.implementation.version),
    "os_name": os.name,
    "platform_machine": platform.machine(),
    "platform_python_implementation": platform.python_implementation(),
    "platform_release": platform.release(),
    "platform_system": platform.system(),
    "platform_version": platform.version(),
    "python_full_version": platform.python_version(),
    "python_version": ".".join(platform.python_version_tuple()[:2]),
    "sys_platform": sys.platform,
}))
"""

# Short options only: the busybox tools of some guests lack the GNU long forms.
EXTRACT_COMMAND = 'rm -rf {paths} && mkdir -p "$HOME/mpm" && tar -C "$HOME/mpm" -xf -'

LAUNCHER = """\
#!/bin/sh
PYTHONPATH="$HOME/mpm/src:$HOME/mpm/site" exec {python} -m meta_package_manager "$@"
"""

VERSION_COMMAND = '"$HOME/mpm/mpm" --version'


def on_guest(host: str, command: str, stdin: bytes | None = None) -> str:
    """Run `command` on `host` over `ssh`, and return its standard output."""
    result = subprocess.run(
        ["ssh", host, command], input=stdin, capture_output=True, check=False
    )
    if result.returncode:
        sys.exit(
            f"{host}: `{command}` exited with {result.returncode}:\n"
            + result.stderr.decode("UTF-8", "replace")
        )
    return result.stdout.decode("UTF-8", "replace")


def git(checkout: Path, *args: str) -> str:
    """Return the output of a `git` command in `checkout`."""
    return subprocess.run(
        ["git", "-C", str(checkout), *args],
        capture_output=True,
        text=True,
        encoding="UTF-8",
        check=True,
    ).stdout.strip()


def project_version(checkout: Path, fallback: str) -> str:
    """Return the `[project]` version of `checkout`, or `fallback` when it has none."""
    pyproject = checkout / "pyproject.toml"
    if not pyproject.is_file():
        return fallback
    project = tomllib.loads(pyproject.read_text(encoding="UTF-8")).get("project", {})
    return str(project.get("version", fallback))


def runtime_packages(lock: dict, environment: dict[str, str]) -> list[dict]:
    """Return the lock entries that the project needs at run time on the guest."""
    entries: dict[str, list[dict]] = {}
    for package in lock["package"]:
        entries.setdefault(package["name"], []).append(package)

    def entry(dependency: dict) -> dict:
        candidates = [
            package
            for package in entries[dependency["name"]]
            if dependency.get("version", package["version"]) == package["version"]
        ]
        if len(candidates) != 1:
            sys.exit(f"uv.lock holds no single entry for {dependency}.")
        return candidates[0]

    (root,) = entries[PROJECT]
    selected: dict[str, dict] = {}
    visited: set[tuple[str, str]] = set()
    pending = list(root.get("dependencies", []))
    while pending:
        dependency = pending.pop()
        marker = dependency.get("marker")
        if marker and not Marker(marker).evaluate(environment):
            continue
        package = entry(dependency)
        # The empty group stands for the base dependencies of the package.
        for group in ("", *dependency.get("extra", ())):
            if (package["name"], group) in visited:
                continue
            visited.add((package["name"], group))
            if group:
                pending.extend(package.get("optional-dependencies", {}).get(group, []))
            else:
                selected[package["name"]] = package
                pending.extend(package.get("dependencies", []))
    return sorted(selected.values(), key=lambda package: package["name"])


def pure_wheel(package: dict) -> dict:
    """Return the lock entry of the pure-Python wheel of `package`."""
    for wheel in package.get("wheels", []):
        stem = wheel["url"].rsplit("/", 1)[-1].removesuffix(".whl")
        python_tags, abi, platform_tag = stem.split("-")[-3:]
        if (
            abi == "none"
            and platform_tag == "any"
            and all(tag.startswith("py") for tag in python_tags.split("."))
        ):
            return wheel
    sys.exit(f"{package['name']} {package['version']} has no pure-Python wheel.")


def download(wheel: dict, cache: dict[str, bytes]) -> bytes:
    """Return the bytes of `wheel`, checked against its hash in the lock."""
    url = wheel["url"]
    if url not in cache:
        algorithm, _, digest = wheel["hash"].partition(":")
        with urllib.request.urlopen(url, timeout=120) as response:
            data = response.read()
        if hashlib.new(algorithm, data).hexdigest() != digest:
            sys.exit(f"{url} does not match its {algorithm} hash in uv.lock.")
        cache[url] = data
    return cache[url]


def unpack(data: bytes, site: Path) -> None:
    """Unpack a pure-Python wheel into `site`."""
    with zipfile.ZipFile(io.BytesIO(data)) as wheel:
        wheel.extractall(site)
    # A wheel can hold modules under `{name}.data/purelib`: they belong at the root.
    for data_folder in site.glob("*.data"):
        for scheme in ("purelib", "platlib"):
            if (data_folder / scheme).is_dir():
                for item in (data_folder / scheme).iterdir():
                    shutil.move(item, site / item.name)
        shutil.rmtree(data_folder)


def write_metadata(site: Path, name: str, version: str) -> None:
    """Write a stub distribution so that `importlib.metadata` finds `name`."""
    folder = site / f"{name.replace('-', '_')}-{version}.dist-info"
    folder.mkdir()
    (folder / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="UTF-8"
    )


def copy_checkout(repo: Path, package: dict, site: Path) -> None:
    """Copy a package that the lock takes from git or a path, from its checkout."""
    source = package["source"]
    if "git" in source:
        url = source["git"].partition("?")[0].partition("#")[0]
        checkout = repo.parent / url.rstrip("/").removesuffix(".git").rsplit("/", 1)[-1]
    elif "directory" in source or "editable" in source or "path" in source:
        relative = source.get("directory") or source.get("editable") or source["path"]
        checkout = (repo / relative).resolve()
    else:
        sys.exit(f"{package['name']}: uv.lock gives no wheel and no checkout.")
    module = package["name"].replace("-", "_")
    for folder in (checkout / module, checkout / "src" / module):
        if (folder / "__init__.py").is_file():
            break
    else:
        sys.exit(f"{package['name']}: {checkout} holds no {module} package.")
    shutil.copytree(
        folder, site / module, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )
    write_metadata(site, package["name"], project_version(checkout, package["version"]))
    locked = source.get("git", "").partition("#")[2]
    if locked:
        head = git(checkout, "rev-parse", "HEAD")
        edited = bool(git(checkout, "status", "--porcelain", "--untracked-files=no"))
        state = f"{head[:8]} with uncommitted edits" if edited else head[:8]
        note = f", the lock pins {locked[:8]}" if edited or head != locked else ""
        print(f"{package['name']}: copied from {checkout} at {state}{note}.")


def build_site(
    repo: Path,
    lock: dict,
    environment: dict[str, str],
    site: Path,
    cache: dict[str, bytes],
) -> None:
    """Fill `site` with the runtime dependencies of mpm for the guest."""
    site.mkdir()
    for package in runtime_packages(lock, environment):
        if "registry" in package["source"]:
            unpack(download(pure_wheel(package), cache), site)
        else:
            copy_checkout(repo, package, site)
    (root,) = (package for package in lock["package"] if package["name"] == PROJECT)
    write_metadata(site, PROJECT, project_version(repo, root["version"]))


def clean(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
    """Drop caches and macOS files from the stream, and give the rest to root."""
    name = info.name.rsplit("/", 1)[-1]
    if name in {"__pycache__", ".DS_Store"} or name.endswith(".pyc"):
        return None
    if name.startswith("._"):
        return None
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    return info


def archive(repo: Path, site: Path | None, python: str) -> bytes:
    """Return the tar stream of the source, and of the site and launcher if given."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.GNU_FORMAT) as tar:
        tar.add(
            repo / "meta_package_manager",
            arcname="src/meta_package_manager",
            filter=clean,
        )
        if site is not None:
            tar.add(site, arcname="site", filter=clean)
            launcher = LAUNCHER.format(python=shlex.quote(python)).encode()
            info = tarfile.TarInfo("mpm")
            info.size = len(launcher)
            info.mode = 0o755
            info.mtime = int(time.time())
            tar.addfile(info, io.BytesIO(launcher))
    return buffer.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument(
        "--host",
        action="append",
        required=True,
        help="The SSH host of a guest. Repeat it for several guests.",
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=DEFAULT_REPO,
        help="The mpm checkout to deploy. Default: %(default)s.",
    )
    parser.add_argument(
        "--python",
        default="python3",
        help="The Python of the guests. Default: %(default)s.",
    )
    parser.add_argument(
        "--src-only",
        action="store_true",
        help="Send only ~/mpm/src, over the site that a full deploy put in place.",
    )
    args = parser.parse_args()
    repo = args.repo.expanduser().resolve()
    lock = tomllib.loads((repo / "uv.lock").read_text(encoding="UTF-8"))
    cache: dict[str, bytes] = {}
    for host in args.host:
        with tempfile.TemporaryDirectory() as scratch:
            site = None
            paths = '"$HOME/mpm/src"'
            if not args.src_only:
                site = Path(scratch) / "site"
                environment = json.loads(
                    on_guest(
                        host,
                        f"{shlex.quote(args.python)} -",
                        ENVIRONMENT_PROBE.encode(),
                    )
                )
                build_site(repo, lock, environment, site, cache)
                paths += ' "$HOME/mpm/site"'
            on_guest(
                host,
                EXTRACT_COMMAND.format(paths=paths),
                archive(repo, site, args.python),
            )
        print(f"{host}: {on_guest(host, VERSION_COMMAND).strip()}")


if __name__ == "__main__":
    main()
