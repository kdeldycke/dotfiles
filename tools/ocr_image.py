#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Print the text of an image, read by tesseract.

For a screenshot that the model cannot view. The script works on a copy:

- iCloud removes a file of `iCloud Downloads` within minutes of its deletion on
  the phone, and every read of the path then fails. The copy is taken first.
- tesseract reads no HEIC file. ImageMagick converts the copy of an iPhone
  photo to PNG, which works inside the Bash sandbox, where `sips` cannot write.

Example:

    ocr_image.py ~/Downloads/receipt.png --lang eng
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MAGICK = "/opt/homebrew/bin/magick"
TESSERACT = "/opt/homebrew/bin/tesseract"

# The suffixes that tesseract cannot read, and ImageMagick can.
CONVERTED_SUFFIXES = {".heic", ".heif"}


def read_text(image: Path, lang: str) -> str:
    """Return the text tesseract reads in a copy of `image`.

    :param lang: The tesseract languages, like `eng` or `eng+fra`.
    :raises subprocess.CalledProcessError: A tool failed.
    """
    with tempfile.TemporaryDirectory(prefix="ocr-image-") as scratch:
        # Leptonica rewrites a path that starts with `/tmp`, then finds no file:
        # the resolved `/private/tmp` spelling passes through unchanged.
        copy = Path(scratch).resolve() / image.name
        shutil.copyfile(image, copy)
        if copy.suffix.lower() in CONVERTED_SUFFIXES:
            png = copy.with_suffix(".png")
            subprocess.run([MAGICK, str(copy), str(png)], check=True)
            copy = png
        run = subprocess.run(
            [TESSERACT, str(copy), "stdout", "-l", lang],
            capture_output=True,
            text=True,
            encoding="UTF-8",
            # A tesseract error can quote bytes of the image.
            errors="replace",
            check=True,
        )
        return run.stdout


def main() -> int:
    """Parse the command line and print the text of each image."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("images", type=Path, nargs="+", help="The images to read.")
    parser.add_argument(
        "--lang",
        default="eng",
        help="The tesseract languages, like eng+fra. Default: eng.",
    )
    args = parser.parse_args()
    failed = False
    for image in args.images:
        path = image.expanduser()
        if len(args.images) > 1:
            print(f"== {path}")
        try:
            print(read_text(path, args.lang).strip())
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(error, "stderr", None) or error
            print(f"{path}: {detail}", file=sys.stderr)
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
