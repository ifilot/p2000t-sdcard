"""Render the monochrome line drawings of the manual in Blender.

    python3 render.py [view ...] [--samples N] [--px-per-mm N]

Needs the enclosure and PCB exports of the OpenSCAD case project
(p2000t-cartridges-openscad, cartridge "sdcard"):

    cartridges/sdcard/stl/site/*.stl               scripts/build_site.py (assembled
                                                   case frame, without mouse ears)
    cartridges/sdcard/pcb/*.glb, pcb/mesh/         scripts/export_pcb.sh sdcard
    cartridges/multirom/stl/site/*_main.stl        the plain shells, drawn as the
                                                   SLOT 1 cartridge in the pictograms

Set P2000T_CASE_DIR to that project (default below) and BLENDER to override the
Blender executable (by default the newest Windows installation, else `blender`).

Writes, next to the manual sources:
    img/renders/<view>.png          greyscale line drawing on white
    img/renders/<view>-anchors.tex  TikZ coordinates of the callout anchors,
                                    in units of the image width and height
"""
import argparse
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
MANUAL = HERE.parent
REPO = MANUAL.parent
WORK = REPO / ".render-work" / "manual"
OUTPUT = MANUAL / "img" / "renders"
CASE_DIR = Path(os.environ.get("P2000T_CASE_DIR",
                               "/mnt/d/PROGRAMMING/OpenSCAD/p2000t-cartridges-openscad"))
CARTRIDGE = CASE_DIR / "cartridges" / "sdcard"
SLOT1_CARTRIDGE = CASE_DIR / "cartridges" / "multirom"
BOARD = REPO / "pcb" / "port2-sdcard-interface" / "port2-sdcard-interface.kicad_pcb"
PCB_ORIGIN = (61.59, 63.78)   # KiCad point at case X 0, Y 0 (sdcard/pcb.scad)
EDGE_REF = "J2"               # the edge connector (J1 is the micro-SD socket)

# --------------------------------------------------------------------------
# Greys. (grey, toon shading). 1.0 is white. Black parts (ICs, plastic) are a
# mid grey, so that they stand out but their outlines stay visible.
# --------------------------------------------------------------------------
DARK = 0.50
METAL = 0.93
PCB_GREYS = {
    "mat_0": (0.80, True),    # LED bodies
    "mat_1": (METAL, True),   # metal: LED legs, capacitor ends
    "mat_2": (0.80, True),    # capacitor bodies
    "mat_3": (METAL, True),   # metal
    "mat_4": (DARK, True),    # IC bodies
    "mat_5": (METAL, True),   # IC leads
    "mat_6": (DARK, True),    # IC bodies
    "mat_7": (METAL, True),   # metal
    "mat_8": (METAL, True),   # IC leads
    "mat_9": (1.0, True),     # light plastic
    "mat_10": (DARK, True),   # black plastic
    "mat_11": (0.75, True),   # oscillator can
    "mat_12": (0.85, True),   # oscillator pins
    "mat_13": (0.82, False),  # copper: edge connector fingers only
    "mat_14": (0.82, False),
    "mat_15": (0.45, False),  # silk screen
    "mat_16": (0.45, False),
    "mat_19": (1.0, True),    # board
}

CASE_PARTS = [
    # (file stem, group, grey, toon shading, outlines)
    ("top_main", "top", 1.0, True, True),
    ("top_label_sdcard", "top", 0.30, False, False),
    ("top_label_cartridge", "top", 0.30, False, False),
    ("top_namelabel", "top", 0.30, False, False),
    ("bottom_main", "bottom", 1.0, True, True),
    ("bottom_arrow", "bottom", 0.30, False, False),
    ("bottom_namelabel", "bottom", 0.30, False, False),
]

# the plain shells of the MULTIROM case: a SLOT 1 cartridge in the pictograms
SLOT1_PARTS = ["top_main", "bottom_main"]

# lib/pcb_parts.scad and sdcard/pcb.scad bodies, exported by build_site.py,
# already in the case frame: (index, grey, toon shading, outlines)
PCB_EXTRAS = [
    (2, 0.80, True, True),    # U15 PLCC socket
    (3, METAL, True, True),   # socket contacts
    (4, DARK, True, True),    # SST39SF010
    (5, METAL, True, True),   # chip leads
    (9, 0.85, False, False),  # chip marking
    (6, METAL, True, True),   # J1 micro-SD socket: shell
    (7, DARK, True, True),    # J1 plastic base
    (8, METAL, True, False),  # J1 contacts
]

# --------------------------------------------------------------------------
# Views, in Blender coordinates: the top shell (LEDs, labels) faces +Z, the
# edge connector points to +Y and the wall with the micro-SD slot is -X.
# print_mm is the width the picture is printed at: it sets the resolution and
# line widths.
# --------------------------------------------------------------------------
TOP = (0.0, 0.0, 1.0)
BOTTOM = (0.0, 0.0, -1.0)
CONNECTOR_DOWN = (0.0, -1.0, 0.0)
LEDS_CASE = (33.03, 37.62, -1.0)    # middle of the four LED domes, in front of the top face
SD_CASE = (-47.0, 38.2, 9.95)       # micro-SD opening, outer face of the -X wall
EDGE_CASE = (0.0, -47.0, 9.0)       # edge connector fingers
LABEL_CASE = (0.0, 55.0, 9.5)       # end label
FRONT_LABEL_CASE = (-10.0, 30.0, 0.0)   # SD-CARD / CARTRIDGE inlays on the top face
ARROW_CASE = (-30.5, 38.5, 20.0)    # arrow inlay on the bottom face
U15_CASE = (-0.87, -22.82, 13.6)    # PLCC socket + SST39SF010 (no KiCad model: lib/pcb_parts.scad)
J1_CASE = (-37.07, 36.6, 11.4)      # micro-SD socket (no KiCad model either)
SD_CARD_GAP = 14.0                  # pictogram: card this far outside the slot

PCB_PARTS = ["U1", "X1", "U5", "U7", "U8", "U11", "U12", "U13", "U16", "U21",
             "U3", "U6", "U17", "U20", "U9", "U4"]
LEDS = ["D1", "D2", "D3", "D4"]

VIEWS = [
    {   # components side of the board (KiCad B side), seen straight on
        "name": "pcb-componentzijde",
        "groups": ["pcb"],
        "direction": BOTTOM, "up": CONNECTOR_DOWN,
        "print_mm": 92,
        "anchors": {**{ref: {"ref": ref} for ref in PCB_PARTS},
                    "U15": {"case": U15_CASE, "group": "pcb"},
                    "J1": {"case": J1_CASE, "group": "pcb"},
                    "J2": {"case": (0.0, -47.0, 9.0), "group": "pcb"}},
    },
    {   # LED side of the board (KiCad F side)
        "name": "pcb-ledzijde",
        "groups": ["pcb"],
        "direction": TOP, "up": CONNECTOR_DOWN,
        "print_mm": 62,
        "anchors": {**{ref: {"ref": ref} for ref in LEDS},
                    "J1": {"case": (-44.5, 36.6, 9.0), "group": "pcb"},
                    "J2": {"case": (0.0, -47.0, 7.4), "group": "pcb"}},
    },
    {   # the closed cartridge
        "name": "cartridge-3d",
        "groups": ["top", "pcb", "bottom"],
        "direction": (-0.75, 1.0, 0.95), "up": TOP,
        "print_mm": 85,
        "anchors": {"leds": {"case": LEDS_CASE}, "sd": {"case": SD_CASE, "group": "bottom"},
                    "edge": {"case": EDGE_CASE, "group": "pcb"},
                    "label": {"case": LABEL_CASE},
                    "front": {"case": FRONT_LABEL_CASE}},
    },
    {   # title page: the closed cartridge, large
        "name": "omslag",
        "groups": ["top", "pcb", "bottom"],
        "direction": (-0.75, 1.0, 0.95), "up": TOP,
        "print_mm": 160,
        "outline_mm": 0.35, "detail_mm": 0.16,
    },
    {   # top face: LEDs and labels
        "name": "cartridge-vooraanzicht",
        "groups": ["top", "pcb", "bottom"],
        "direction": TOP, "up": CONNECTOR_DOWN,
        "print_mm": 46,
        "anchors": {"leds": {"case": LEDS_CASE}, "sd": {"case": SD_CASE, "group": "bottom"},
                    **{ref: {"ref": ref} for ref in LEDS},
                    "edge": {"case": (0.0, -55.0, 9.0), "group": "bottom"}},
    },
    {   # bottom face: the arrow to the micro-SD slot
        "name": "cartridge-achteraanzicht",
        "groups": ["top", "pcb", "bottom"],
        "direction": BOTTOM, "up": CONNECTOR_DOWN,
        "print_mm": 46,
        "anchors": {"arrow": {"case": ARROW_CASE, "group": "bottom"},
                    "sd": {"case": SD_CASE, "group": "bottom"},
                    "edge": {"case": (0.0, -55.0, 9.0), "group": "bottom"}},
    },
    {   # the -X wall with the micro-SD slot
        "name": "cartridge-zijaanzicht",
        "groups": ["top", "pcb", "bottom"],
        "direction": (-1, 0, 0), "up": TOP,
        "print_mm": 85,
        "anchors": {"sd": {"case": SD_CASE, "group": "bottom"},
                    "edge": {"case": (0.0, -55.0, 10.0), "group": "bottom"}},
    },
]


# --------------------------------------------------------------------------
# Pictograms: the cartridge with the props of props.py (a stylised P2000T, a
# laptop, a micro-SD card). Blender units are mm; the P2000T stands at the
# origin with its front to -Y.
# --------------------------------------------------------------------------
IN_SLOT2 = {"slot": 2, "lift": 0}       # square to the deck, LEDs to the front
ABOVE_SLOT2 = {"slot": 2, "lift": 150}
IN_SLOT1 = {"slot": 1, "lift": 0}
COMPUTER_VIEW = (-0.62, -1.0, 0.85)
PICTO_LINES = {"outline_mm": 0.2, "detail_mm": 0.09, "margin": 0.04}

PICTOGRAMS = [
    {   # the laptop with a micro-SD card beside it
        "name": "picto-pc",
        "groups": ["laptop", "card"],
        "card": {"scale": 4.0, "rotate": [["Z", 200]], "at": [340, 60, 2]},   # drawn 4x
        "direction": (0.22, -1.0, 0.7), "up": TOP,
        "print_mm": 40, **PICTO_LINES,
        "anchors": {"card": {"prop": "card"}},
    },
    {   # the micro-SD card in front of the slot of the cartridge
        "name": "picto-kaart",
        "groups": ["top", "pcb", "bottom", "card"],
        "card": {"slot_gap": SD_CARD_GAP},
        "direction": (-1.0, 0.0, 1.1), "up": CONNECTOR_DOWN,
        "print_mm": 40, **PICTO_LINES,
        "anchors": {"card": {"prop": "card"},
                    "sd": {"case": SD_CASE, "group": "bottom"}},
    },
    {   # both cartridges in the P2000T
        "name": "picto-p2000t",
        "groups": ["top", "pcb", "bottom", "computer", "slot1cart"],
        "cartridge": IN_SLOT2, "slot1cart": IN_SLOT1,
        "direction": COMPUTER_VIEW, "up": TOP,
        "print_mm": 40, **PICTO_LINES,
        "anchors": {"slot2": {"prop": "slot2_top"}, "slot1": {"prop": "slot1_top"}},
    },
    {   # the SD cartridge above SLOT 2: insert or remove
        "name": "picto-insteken",
        "groups": ["top", "pcb", "bottom", "computer", "slot1cart"],
        "cartridge": ABOVE_SLOT2, "slot1cart": IN_SLOT1,
        "direction": COMPUTER_VIEW, "up": TOP,
        "print_mm": 40, **PICTO_LINES,
        "anchors": {"cart": {"case": (0.0, -55.0, 10.0), "group": "bottom"},
                    "slot": {"prop": "slot2_top"}},
    },
]
VIEWS += PICTOGRAMS


def program():
    if "BLENDER" in os.environ:
        return os.environ["BLENDER"]
    windows = sorted(Path("/mnt/c/Program Files").glob("Blender Foundation/Blender*/blender.exe"))
    return str(windows[-1]) if windows else shutil.which("blender") or "blender"


def native(blender, path):
    if str(blender).lower().endswith(".exe"):
        return subprocess.check_output(["wslpath", "-w", str(path)], text=True).strip()
    return str(path)


def require(path):
    if not path.is_file():
        raise SystemExit(f"Missing {path}: see the docstring of {Path(__file__).name}")
    return path


# --------------------------------------------------------------------------
# a minimal reader for the S-expressions of a .kicad_pcb
# --------------------------------------------------------------------------
TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+')


def parse_sexpr(text):
    stack, current = [], []
    for token in TOKEN.findall(text):
        if token == "(":
            stack.append(current)
            current = []
        elif token == ")":
            done, current = current, stack.pop()
            current.append(done)
        else:
            current.append(token[1:-1] if token.startswith('"') else token)
    return current[0]


def children(node, name):
    return [c for c in node if isinstance(c, list) and c and c[0] == name]


def child(node, name):
    found = children(node, name)
    return found[0] if found else None


def reference(fp):
    for prop in children(fp, "property"):
        if prop[1] == "Reference":
            return prop[2]
    text = child(fp, "fp_text")   # KiCad 6
    return text[2] if text and text[1] == "reference" else None


def finger_pads():
    """Rectangles [xmin, xmax, ymin, ymax] of the edge connector pads, in the
    case frame: the only copper the drawings show."""
    board = parse_sexpr(BOARD.read_text(encoding="utf-8"))
    for fp in children(board, "footprint"):
        if reference(fp) != EDGE_REF:
            continue
        fx, fy = map(float, child(fp, "at")[1:3])
        rects = []
        for pad in children(fp, "pad"):
            at, size = child(pad, "at"), child(pad, "size")
            px, py = map(float, at[1:3])
            w, h = map(float, size[1:3])
            if len(at) > 3 and round(float(at[3])) % 180 == 90:
                w, h = h, w
            x0, y0 = PCB_ORIGIN[0] - (fx + px), PCB_ORIGIN[1] - (fy + py)
            rects.append([x0 - w / 2, x0 + w / 2, y0 - h / 2, y0 + h / 2])
        return rects
    raise SystemExit(f"{BOARD.name}: no {EDGE_REF}")


def font_copy():
    """Noto Sans ExtraBold from TeX Live, copied where Windows Blender can read it."""
    source = Path(subprocess.check_output(["kpsewhich", "NotoSans-ExtraBold.ttf"], text=True).strip())
    target = WORK / source.name
    shutil.copyfile(source, target)
    return target


def config(blender, args):
    pcb_dir = CARTRIDGE / "pcb"
    roles = {Path(m["file"]).stem: m["role"]
             for m in json.load(open(require(pcb_dir / "mesh" / "meshes.json")))}
    echo = require(CARTRIDGE / "stl" / "site" / "site.echo").read_text()
    pcb_matrix = json.loads(echo[echo.index("SITE") + 4:].rstrip().rstrip('"'))[0]
    return {
        "glb": native(blender, require(pcb_dir / "port2-sdcard-interface.glb")),
        "pcb_matrix": pcb_matrix,
        "pcb_roles": roles,
        "pcb_greys": PCB_GREYS,
        "finger_pads": finger_pads(),
        "case_parts": [
            {"path": native(blender, require(CARTRIDGE / "stl" / "site" /
                                             f"p2000t-sdcard-{stem}.stl")),
             "group": group, "grey": grey, "shade": shade, "lines": lines}
            for stem, group, grey, shade, lines in CASE_PARTS],
        "slot1_parts": [
            {"path": native(blender, require(SLOT1_CARTRIDGE / "stl" / "site" /
                                             f"p2000t-multirom-{stem}.stl")),
             "group": "slot1cart", "grey": 1.0}
            for stem in SLOT1_PARTS],
        "pcb_extras": [
            {"path": native(blender, require(CARTRIDGE / "stl" / "site" / f"pcb_extra_{i}.stl")),
             "grey": grey, "shade": shade, "lines": lines}
            for i, grey, shade, lines in PCB_EXTRAS],
        "sd_case": SD_CASE,
        "seat": LEDS,       # as scripts/export_pcb.sh does (glb2stl.py --seat)
        "dnp": [],
        "font": native(blender, font_copy()),
        "views": VIEWS,
        "only": args.views,
        "samples": args.samples,
        "px_per_mm": args.px_per_mm,
        "outline_mm": 0.25,
        "detail_mm": 0.12,
        "out_dir": native(blender, WORK / "frames"),
        "debug_refs": LEDS + ["U1", "X1"] if args.debug else [],
    }


def anchors_tex(meta):
    lines = [f"% Generated by render/render.py from {meta['name']}.png: do not edit.",
             f"% Coordinates in units of the image width (x) and height (y), origin bottom left."]
    for name, (x, y) in sorted(meta["anchors"].items()):
        lines.append(f"\\coordinate ({name}) at ({x:.4f},{y:.4f});")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("views", nargs="*", help="views to render (default: all)")
    parser.add_argument("--samples", type=int, default=32)
    parser.add_argument("--px-per-mm", type=float, default=20.0)
    parser.add_argument("--debug", action="store_true", help="print part positions in the case frame")
    args = parser.parse_args()
    unknown = set(args.views) - {v["name"] for v in VIEWS}
    if unknown:
        raise SystemExit(f"Unknown views: {', '.join(sorted(unknown))}")

    blender = program()
    (WORK / "frames").mkdir(parents=True, exist_ok=True)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    cfg = WORK / "config.json"
    cfg.write_text(json.dumps(config(blender, args), indent=1), encoding="utf-8")
    subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1",
                    "--python", native(blender, HERE / "scene.py"), "--", native(blender, cfg)],
                   check=True)

    for view in VIEWS:
        if args.views and view["name"] not in args.views:
            continue
        frame = WORK / "frames" / f"{view['name']}.png"
        with Image.open(frame) as rgba:
            white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            white.alpha_composite(rgba.convert("RGBA"))
            white.convert("L").save(OUTPUT / f"{view['name']}.png", optimize=True,
                                    dpi=(args.px_per_mm * 25.4,) * 2)
        meta = json.loads((WORK / "frames" / f"{view['name']}.json").read_text())
        if meta["anchors"]:
            (OUTPUT / f"{view['name']}-anchors.tex").write_text(anchors_tex(meta), encoding="utf-8")
        print(f"wrote img/renders/{view['name']}.png", flush=True)


if __name__ == "__main__":
    main()
