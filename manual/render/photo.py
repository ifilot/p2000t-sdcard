#!/usr/bin/env python3
"""Colour product picture of the cartridge for the README of the repository:
an exploded view of the enclosure on the left, the component side of the
populated board on the right. Writes ../../img/p2000t-sdcard-cartridge.jpg.

    python3 render/photo.py [--samples 256] [--compose-only]

Uses the same exports of the case project as render.py (see its docstring):
the KiCad GLB with mesh/meshes.json, the STLs of stl/site and site.echo. The
colours come from there too: the board from meshes.json, the PCB extras from
site.echo and the shells and inlays from cartridge.json.
"""
import argparse
import json
import struct
import subprocess

import numpy as np
from PIL import Image, ImageDraw

import render
from render import CARTRIDGE, HERE, LEDS, REPO, WORK, native, require

OUTPUT = REPO / "img" / "p2000t-sdcard-cartridge.jpg"
SIZE = (2048, 1024)         # the composed picture
MARGIN = 0.07               # around each half, in units of the picture height

# Explode offsets in the case frame (+Z = towards the bottom shell), in mm.
EXPLODE = {"top": (0, 0, -78), "pcb": (0, 0, 0), "bottom": (0, 0, 42)}

VIEWS = [
    {   # the enclosure taken apart, top shell up, seen from the edge connector
        # end over the wall with the micro-SD slot
        "name": "exploded",
        "groups": ["top", "pcb", "bottom"],
        "explode": EXPLODE,
        "direction": (-0.62, 1.0, 0.78), "up": (0, 0, 1),
        "surface": (0, 0, 1), "mirror_up": 0.25, "mirror": 0.35,
        "lens_mm": 85, "fstop": 5.6, "res": (1800, 2000), "zoom_out": 1.04,
    },
    {   # the component side (KiCad B side) straight on, edge connector down
        "name": "board",
        "groups": ["pcb"],
        "direction": (0, 0, -1), "up": (0, -1, 0),
        "surface": (0, 0, -1), "mirror_up": -0.2, "exposure": 0.5,
        "lens_mm": 135, "res": (1700, 2000), "zoom_out": 1.04,
    },
]


def hex_rgb(text):
    text = text.lstrip("#")
    return [int(text[i:i + 2], 16) / 255 for i in (0, 2, 4)]


MAP_MM = 0.02               # resolution of the copper map


def stl_triangles(path):
    data = require(path).read_bytes()
    n = struct.unpack("<I", data[80:84])[0]
    rows = np.frombuffer(data[84:84 + 50 * n], dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]))
    return rows["v"].reshape(-1, 3, 3).astype(np.float64)


def copper_map(pcb_matrix):
    """What each spot of copper looks like, as an image over the board in the
    case frame: red = under the solder mask of the F side, green = under that
    of the B side (else a bare pad, tinned), blue = an edge connector finger
    (gold). The mask meshes of the export have openings over the pads."""
    m = np.array(pcb_matrix)
    mesh = CARTRIDGE / "pcb" / "mesh"
    board = stl_triangles(mesh / "mat_19.stl").reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
    x0, y0 = board[:, 0].min() - 1, board[:, 1].min() - 1
    x1, y1 = board[:, 0].max() + 1, board[:, 1].max() + 1
    size = (int((x1 - x0) / MAP_MM), int((y1 - y0) / MAP_MM))

    def pixels(xs, ys):
        return list(zip((np.asarray(xs) - x0) / MAP_MM, (y1 - np.asarray(ys)) / MAP_MM))

    channels = []
    for stl in ("mat_17.stl", "mat_18.stl"):       # F mask, B mask
        layer = Image.new("L", size, 0)
        draw = ImageDraw.Draw(layer)
        for tri in stl_triangles(mesh / stl) @ m[:3, :3].T + m[:3, 3]:
            draw.polygon(pixels(tri[:, 0], tri[:, 1]), fill=255)
        channels.append(layer)
    fingers = Image.new("L", size, 0)
    draw = ImageDraw.Draw(fingers)
    for xa, xb, ya, yb in render.finger_pads():
        draw.rectangle(pixels((xa, xb), (yb, ya)), fill=255)
    channels.append(fingers)
    path = WORK / "photo" / "copper-map.png"
    Image.merge("RGB", channels).save(path)
    # the copper of the F side lies at a smaller case Z than that of the B side
    side_z = (m @ np.array([0.0, 0.8, 0.0, 1.0]))[2]
    return path, [x0, y0, x1, y1], side_z


def config(blender, args):
    pcb_dir = CARTRIDGE / "pcb"
    meshes = json.load(open(require(pcb_dir / "mesh" / "meshes.json")))
    # role and colour of each GLB material (mat_13.stl -> mat_13); the LEDs
    # are listed per reference (mat_0_D1.stl), with their own colours
    board = {}
    for m in sorted(meshes, key=lambda m: bool(m["ref"])):
        stem = m["file"].split(".")[0]
        board.setdefault(stem[:-len(m["ref"]) - 1] if m["ref"] else stem, m)
    leds = {m["ref"]: m["color"] for m in meshes if m["role"] == "led"}
    echo = require(CARTRIDGE / "stl" / "site" / "site.echo").read_text()
    pcb_matrix, extras = json.loads(echo[echo.index("SITE") + 4:].rstrip().rstrip('"'))
    manifest = json.load(open(require(CARTRIDGE / "cartridge.json")))
    map_path, map_bounds, side_z = copper_map(pcb_matrix)
    return {
        "copper_map": native(blender, map_path),
        "copper_map_bounds": map_bounds,
        "copper_side_z": side_z,
        "glb": native(blender, require(pcb_dir / "port2-sdcard-interface.glb")),
        "pcb_matrix": pcb_matrix,
        "board_materials": board,
        "led_colours": leds,
        "pcb_colours": manifest["pcb"],
        "case_parts": [
            {"path": native(blender, require(CARTRIDGE / "stl" / "site" /
                                             f"p2000t-sdcard-{p['name']}.stl")),
             "group": p["group"], "colour": hex_rgb(p["color"])}
            for p in manifest["parts"]],
        "pcb_extras": [
            {"path": native(blender, require(CARTRIDGE / "stl" / "site" / f"pcb_extra_{i}.stl")),
             "colour": colour, "metal": metal}
            for i, (colour, metal, used) in enumerate(extras) if used],
        "sd_case": render.SD_CASE,
        "seat": LEDS,
        "views": VIEWS,
        "samples": args.samples,
        "exposure": 0.0,
        "out_dir": native(blender, WORK / "photo"),
    }


def cropped(name):
    """The rendered frame cut to its opaque pixels."""
    with Image.open(WORK / "photo" / f"{name}.png") as frame:
        rgba = frame.convert("RGBA")
    return rgba.crop(rgba.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox())


def compose(frames):
    picture = Image.new("RGBA", SIZE, (255, 255, 255, 255))
    half = SIZE[0] // 2
    margin = int(MARGIN * SIZE[1])
    for i, frame in enumerate(frames):
        box = (half - 2 * margin, SIZE[1] - 2 * margin)
        scale = min(box[0] / frame.width, box[1] / frame.height)
        frame = frame.resize((round(frame.width * scale), round(frame.height * scale)),
                             Image.LANCZOS)
        x = i * half + (half - frame.width) // 2
        y = (SIZE[1] - frame.height) // 2
        picture.alpha_composite(frame, (x, y))
    picture.convert("RGB").save(OUTPUT, quality=92, optimize=True, progressive=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--samples", type=int, default=256)
    parser.add_argument("--compose-only", action="store_true",
                        help="only compose the frames of the last run")
    args = parser.parse_args()

    frames = WORK / "photo"
    if not args.compose_only:
        blender = render.program()
        frames.mkdir(parents=True, exist_ok=True)
        cfg = WORK / "photo.json"
        cfg.write_text(json.dumps(config(blender, args), indent=1), encoding="utf-8")
        subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1",
                        "--python", native(blender, HERE / "photo_scene.py"), "--",
                        native(blender, cfg)], check=True)
    compose([cropped(view["name"]) for view in VIEWS])
    print(f"wrote {OUTPUT.relative_to(REPO)}", flush=True)


if __name__ == "__main__":
    main()
