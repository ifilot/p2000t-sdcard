"""Greyscale copies of the EZLAUNCH screenshots for the manual.

    python3 render/schermen.py

Reads img/ezlaunch-*.png at the repository root (emulator screenshots, white
and coloured text on black) and writes img/scherm-*.png next to the manual
sources: inverted, so that the screen prints as dark text on white, with a thin
frame for the edge of the screen. Teletext colours become greys.
"""
from pathlib import Path

from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
MANUAL = HERE.parent
SOURCE = MANUAL.parent / "img"
OUTPUT = MANUAL / "img"
SCREENS = {"folders": "mappen", "files": "bestanden", "help": "hulp",
           "info": "info", "loading": "laden"}
BORDER = 6       # px of frame, at 720 px per screen width


def main():
    for source, target in SCREENS.items():
        with Image.open(SOURCE / f"ezlaunch-{source}.png") as im:
            grey = ImageOps.invert(im.convert("RGB")).convert("L")
        framed = ImageOps.expand(ImageOps.expand(grey, border=18, fill=255), border=BORDER, fill=0)
        framed.save(OUTPUT / f"scherm-{target}.png", optimize=True)
        print(f"wrote img/scherm-{target}.png")


if __name__ == "__main__":
    main()
