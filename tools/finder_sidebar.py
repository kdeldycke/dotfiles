#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyobjc-framework-LaunchServices"]
# ///
"""Arrange the Finder sidebar the way ``macos-config.sh`` declares it.

Favorites hold the folders of ``FAVORITES``, in that order, and nothing else.
Locations hide the internal disk, the home folder and Proton Drive. No tag
shows.

These lists are shared file lists that no ``defaults`` key reaches, so this goes
through the ``LSSharedFileList`` API, which Apple deprecated in 10.11 and macOS
27 still serves. A list that cannot be opened is reported and skipped, so a
headless run does not fail.
"""

from __future__ import annotations

import os
from pathlib import Path

import LaunchServices as LS
from Foundation import NSURL

HOME = Path.home()

FAVORITES = (
    HOME,
    HOME / "Downloads",
    HOME / "Library/Mobile Documents/com~apple~CloudDocs/iCloud Downloads",
    HOME / "ProtonDrive",
    HOME / "Desktop",
    HOME / "Documents",
    Path("/Applications"),
)

HIDDEN_LOCATIONS = (Path("/"), HOME, HOME / "ProtonDrive")
"""Entries of the Locations section to hide, matched by the folder they open."""

FLAGS = LS.kLSSharedFileListNoUserInteraction | LS.kLSSharedFileListDoNotMountVolumes
HIDDEN = "com.apple.LSSharedFileList.ItemIsHidden"
TAG_SHOWING = "kLSSharedTagFileListItemShowing"
TAGS_LIST = "com.apple.LSSharedFileList.ProjectsItems"


def entries(kind: str) -> tuple[object | None, list]:
    """Open a shared list and return it with its items."""
    shared = LS.LSSharedFileListCreate(None, kind, None)
    if shared is None:
        print(f"Finder sidebar: cannot open {kind}, skipped.")
        return None, []
    items, _ = LS.LSSharedFileListCopySnapshot(shared, None)
    return shared, list(items or [])


def target(item: object) -> str | None:
    """The real path an item opens, or ``None`` for AirDrop, Trash and the like."""
    url, _ = LS.LSSharedFileListItemCopyResolvedURL(item, FLAGS, None)
    if url is None or not url.isFileURL():
        return None
    return os.path.realpath(str(url.path()))


def arrange_favorites() -> None:
    shared, items = entries(LS.kLSSharedFileListFavoriteItems)
    if shared is None:
        return
    wanted = [path for path in FAVORITES if path.exists()]
    for path in FAVORITES:
        if path not in wanted:
            print(f"Finder sidebar: {path} does not exist yet, not added.")
    if [target(item) for item in items] == [os.path.realpath(p) for p in wanted]:
        return
    LS.LSSharedFileListRemoveAllItems(shared)
    for path in wanted:
        # A symlink would otherwise take the name of the folder it points to.
        name = path.name if path.is_symlink() else None
        LS.LSSharedFileListInsertItemURL(
            shared,
            LS.kLSSharedFileListItemLast,
            name,
            None,
            NSURL.fileURLWithPath_(str(path)),
            None,
            None,
        )


def hide_locations() -> None:
    _, items = entries(LS.kLSSharedFileListFavoriteVolumes)
    hidden = {os.path.realpath(path) for path in HIDDEN_LOCATIONS if path.exists()}
    for item in items:
        if target(item) in hidden:
            LS.LSSharedFileListItemSetProperty(item, HIDDEN, True)


def hide_tags() -> None:
    _, items = entries(TAGS_LIST)
    for item in items:
        LS.LSSharedFileListItemSetProperty(item, TAG_SHOWING, False)


def main() -> None:
    arrange_favorites()
    hide_locations()
    hide_tags()


if __name__ == "__main__":
    main()
