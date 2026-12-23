# Handleiding: SD-kaart Cartridge

Dutch user manual for the SLOT 2 SD-card cartridge (I/O port 0x40) with the EZLAUNCH browser firmware, written in LaTeX. It uses the same A4 two-column layout and monochrome line drawings as the manual of the Programmable MULTIROM Cartridge in `p2000t-cartridges`.

## Building the PDF

You need TeX Live with LuaLaTeX and `latexmk`. The Noto Sans fonts ship with TeX Live.

```sh
make            # or: latexmk
```

The PDF is written to `build/handleiding.pdf`. The `build/` folder is not tracked by git.

## Layout

| Path | Contents |
| --- | --- |
| `handleiding.tex` | Main document; `\versie` is the manual version, `\firmware` the EZLAUNCH version it describes |
| `hoofdstukken/` | One file per chapter |
| `stijl/handleiding.sty` | House style: page layout, headings, warning boxes, pictograms, LED and DIP-switch drawings, callouts |
| `img/renders/` | Blender line drawings (committed) and their callout anchors (`*-anchors.tex`, generated) |
| `img/scherm-*.png` | Greyscale copies of the EZLAUNCH screenshots in `../img/` (generated) |
| `render/` | Scripts that produce `img/renders/` and `img/scherm-*.png` |

## Regenerating the drawings

```sh
make tekeningen                     # all views
python3 render/render.py omslag     # a single view
```

`render/render.py` builds the scene from the enclosure and PCB exports of the OpenSCAD case project `p2000t-cartridges-openscad`, cartridge `sdcard`. It runs `render/scene.py` in Blender. The pictograms (`picto-*`) add the props of `render/props.py`: a stylised P2000T, a laptop and a micro-SD card, built from boxes. The SLOT 1 cartridge in the pictograms is the plain shell of the case project's `multirom` cartridge. The views are rendered with Cycles, using the GPU through OptiX or CUDA when available. Freestyle draws the outlines.

The case project must contain these exports:

- `cartridges/sdcard/stl/site/*.stl` and `pcb_extra_*.stl` (from `scripts/build_site.py`)
- `cartridges/sdcard/pcb/*.glb` and `pcb/mesh/meshes.json` (from `scripts/export_pcb.sh sdcard`)
- `cartridges/multirom/stl/site/p2000t-multirom-{top,bottom}_main.stl`

| Variable | Default |
| --- | --- |
| `P2000T_CASE_DIR` | `/mnt/d/PROGRAMMING/OpenSCAD/p2000t-cartridges-openscad` |
| `BLENDER` | the newest Windows installation under `C:\Program Files\Blender Foundation`, else `blender` |

Each view writes two files:

- `img/renders/<view>.png`: a greyscale image on white. Its resolution follows the width it is printed at in the manual (20 px/mm).
- `img/renders/<view>-anchors.tex`: TikZ coordinates of the parts the callouts point to, in units of the image width and height.

In the chapters, `\begin{tekening}{width}{renders/<view>}` loads the anchors file. The callout text is set in LaTeX, so a re-render does not move a label away from its part.

Only the edge-connector fingers (J2) are kept of the copper. The PLCC socket with the SST39SF010 (U15) and the micro-SD socket (J1) have no KiCad model; they come from the case project (`pcb_extra_*.stl`).

## Replacing the screenshots

```sh
make schermen
```

`render/schermen.py` reads `../img/ezlaunch-{folders,files,help,info,loading}.png` and writes inverted greyscale copies with a frame to `img/scherm-*.png`. After a new EZLAUNCH release, replace the screenshots in `../img/`, run `make schermen` and update `\firmware` in `handleiding.tex`, the texts that quote screen messages (`\scherm{...}`) and the key table in `hoofdstukken/05-gebruik.tex`.
