"""Blender side of the manual renders: monochrome line art in the style of an
assembly manual (flat white and grey fills, black Freestyle outlines).

Run by render.py, never directly:
    blender -b --factory-startup --python scene.py -- config.json

Frames
------
case frame   the OpenSCAD frame of the enclosure (X width, Y length with the
             edge connector at -Y, Z thickness with Z 0 the outer face of the
             top shell and Z 20 that of the bottom shell; the micro-SD slot is
             in the -X wall). All STLs use it.
Blender      case frame rotated 180 degrees about X, so the top shell faces +Z
             and the edge connector points to +Y. A view may flip the whole
             assembly once more (180 degrees about Y) to show it upside down.
"""
import json
import math
import os
import re
import sys

import bmesh
import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector

CFG = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import props  # noqa: E402

CASE_TO_BLENDER = Matrix.Rotation(math.pi, 4, "X")
FLIP = Matrix.Rotation(math.pi, 4, "Y")

# KiCad GLB -> case frame (cartridges/sdcard/pcb.scad, pcb_matrix()).
PCB_MATRIX = Matrix(CFG["pcb_matrix"])
# Blender's glTF importer turns the Y-up GLB into Z-up: b = (gx, -gz, gy).
GLTF_TO_GLB = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, -1, 0, 0), (0, 0, 0, 1)))
GLB_TO_CASE = PCB_MATRIX @ Matrix.Scale(1000.0, 4) @ GLTF_TO_GLB

GROUPS = ("top", "pcb", "bottom")          # the cartridge
PROP_GROUPS = ("computer", "laptop")        # pictogram props (props.py)
SD_CASE = Vector(CFG["sd_case"])            # micro-SD opening, case frame
REFERENCE = re.compile(r"^[A-Z]+[0-9]+$")   # KiCad reference designators: U3, SW1, ...


# --------------------------------------------------------------------------
# materials
# --------------------------------------------------------------------------
_materials = {}
_light_inputs = []   # the light direction of every shaded material: set per view


def material(grey, shade=True):
    """Flat emission material. With shade, faces turned away from a fixed
    light get one of two slightly darker tones (toon shading), which keeps the
    drawing flat but lets large white surfaces read as 3D."""
    key = (round(grey, 3), shade)
    if key in _materials:
        return _materials[key]
    mat = bpy.data.materials.new(f"grey_{grey:.2f}{'_s' if shade else ''}")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    emission = nodes.new("ShaderNodeEmission")
    links.new(emission.outputs[0], out.inputs["Surface"])
    if not shade:
        emission.inputs["Color"].default_value = (grey, grey, grey, 1)
        _materials[key] = mat
        return mat
    geometry = nodes.new("ShaderNodeNewGeometry")
    dot = nodes.new("ShaderNodeVectorMath")
    dot.operation = "DOT_PRODUCT"
    _light_inputs.append(dot.inputs[1])
    links.new(geometry.outputs["Normal"], dot.inputs[0])
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    elements = ramp.color_ramp.elements
    # remapped (n.l + 1) / 2: faces at the camera white, faces turned away
    # slightly darker
    levels = ((0.0, 0.84), (0.65, 0.93), (0.875, 1.0))
    elements[0].position, elements[1].position = levels[0][0], levels[1][0]
    elements.new(levels[2][0])
    for element, (_, value) in zip(elements, levels):
        v = value * grey
        element.color = (v, v, v, 1)
    remap = nodes.new("ShaderNodeMapRange")
    remap.inputs["From Min"].default_value = -1.0
    links.new(dot.outputs["Value"], remap.inputs["Value"])
    links.new(remap.outputs["Result"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], emission.inputs["Color"])
    _materials[key] = mat
    return mat


def paint(obj, grey, shade=True):
    obj.data.materials.clear()
    obj.data.materials.append(material(grey, shade))


# --------------------------------------------------------------------------
# scene construction
# --------------------------------------------------------------------------
def reset_scene():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for coll in list(bpy.data.collections):
        bpy.data.collections.remove(coll)


def new_collection(name, parent=None):
    coll = bpy.data.collections.new(name)
    (parent or bpy.context.scene.collection).children.link(coll)
    return coll


def move_to(obj, coll):
    for old in list(obj.users_collection):
        old.objects.unlink(obj)
    coll.objects.link(obj)


def imported(operator, **kwargs):
    before = set(bpy.data.objects)
    operator(**kwargs)
    return [obj for obj in bpy.data.objects if obj not in before]


def import_stl(path, group, grey, shade=True, lines=True):
    objs = imported(bpy.ops.wm.stl_import, filepath=path)
    for obj in objs:
        move_to(obj, COLLS[group] if lines else NOLINES)
        obj.parent = PARENTS[group]
        paint(obj, grey, shade)
    MEMBERS[group].extend(objs)
    return objs


def delete_faces(obj, keep):
    """Delete the faces of obj unless keep(p) holds for all their corners (world)."""
    mesh = obj.data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    mw = obj.matrix_world
    doomed = [f for f in bm.faces if not all(keep(mw @ v.co) for v in f.verts)]
    bmesh.ops.delete(bm, geom=doomed, context="FACES")
    bm.to_mesh(mesh)
    bm.free()


def build_pcb():
    """Import the KiCad GLB. Returns {reference: [objects]}."""
    coll, parent = COLLS["pcb"], PARENTS["pcb"]
    objs = imported(bpy.ops.import_scene.gltf, filepath=CFG["glb"])
    holder = bpy.data.objects.new("pcb_glb", None)
    coll.objects.link(holder)
    holder.parent = parent
    holder.matrix_parent_inverse = Matrix.Identity(4)
    holder.matrix_basis = GLB_TO_CASE
    refs = {}
    for obj in objs:
        move_to(obj, coll)
        if obj.parent is None:
            obj.parent = holder
            obj.matrix_parent_inverse = Matrix.Identity(4)
    bpy.context.view_layer.update()

    greys = CFG["pcb_greys"]
    kept = [holder]
    for obj in objs:
        node = obj
        while node is not None and not REFERENCE.match(node.name.split(".")[0]):
            node = node.parent
        if node is not None:
            refs.setdefault(node.name.split(".")[0], []).append(obj)
        if obj.type != "MESH":
            kept.append(obj)
            continue
        names = [slot.material.name.split(".")[0] for slot in obj.material_slots if slot.material]
        role = CFG["pcb_roles"].get(names[0] if names else "", "component")
        if role in ("mask", "drop"):
            bpy.data.objects.remove(obj, do_unlink=True)
            continue
        if role == "copper":
            # Keep only the gold fingers of the edge connector (faces inside a
            # J1 pad): traces would only clutter a line drawing. The group
            # empties are still at identity here, so world = case frame.
            pads = [(x0 - 0.02, x1 + 0.02, y0 - 0.02, y1 + 0.02)
                    for x0, x1, y0, y1 in CFG["finger_pads"]]
            delete_faces(obj, lambda p: any(x0 <= p.x <= x1 and y0 <= p.y <= y1
                                            for x0, x1, y0, y1 in pads))
        if role == "silk":
            move_to(obj, NOLINES)
        # one grey per GLB material
        for slot in obj.material_slots:
            name = slot.material.name.split(".")[0] if slot.material else ""
            grey, shade = greys.get(name, (1.0, True))
            slot.material = material(grey, shade)
        kept.append(obj)
    MEMBERS["pcb"].extend(kept)
    seat(refs, CFG.get("seat", []))
    return refs


def seat(refs, names):
    """Lower the floating bodies of THT parts (the LEDs: the KiCad model has a
    stand-off) onto the board, as scripts/glb2stl.py --seat does for the case
    project: every material of a part that stays clear of the board moves as
    one rigid piece until the lowest of them touches it; the legs stay. The
    F side faces case -Z, so 'above the board' is a smaller case Z. The group
    empties are still at identity here, so world = case frame."""
    board = (PCB_MATRIX @ Vector((0.0, 1.6, 0.0))).z     # F surface, case Z
    for name in names:
        pieces = []          # (object, material index, max case Z)
        for obj in refs.get(name, []):
            if obj.type != "MESH":
                continue
            if obj.data.users > 1:       # the LEDs share one mesh in the GLB
                obj.data = obj.data.copy()
            mw = obj.matrix_world
            by_mat = {}
            for poly in obj.data.polygons:
                z = max((mw @ obj.data.vertices[v].co).z for v in poly.vertices)
                by_mat[poly.material_index] = max(by_mat.get(poly.material_index, -1e9), z)
            pieces += [(obj, m, z) for m, z in by_mat.items()]
        floating = [p for p in pieces if p[2] < board - 0.05]
        if not floating:
            continue
        drop = board - max(z for _, _, z in floating)
        for obj, m, _ in floating:
            local = obj.matrix_world.inverted().to_3x3() @ Vector((0.0, 0.0, drop))
            mesh = obj.data
            verts = {v for poly in mesh.polygons if poly.material_index == m for v in poly.vertices}
            for v in verts:
                mesh.vertices[v].co += local
            mesh.update()
        print(f"seated {name}: {drop:.2f} mm", flush=True)


COLLS, PARENTS, MEMBERS = {}, {}, {}
NOLINES = None


def build_scene():
    """Returns {reference: [objects]} of the PCB parts."""
    global NOLINES
    reset_scene()
    NOLINES = new_collection("NoLines")   # objects drawn without outlines
    for group in GROUPS:
        COLLS[group] = new_collection(group)
        empty = bpy.data.objects.new(f"group_{group}", None)
        COLLS[group].objects.link(empty)
        PARENTS[group] = empty
        MEMBERS[group] = []

    for part in CFG["case_parts"]:
        import_stl(part["path"], part["group"], part["grey"], part.get("shade", True),
                   part.get("lines", True))
    refs = build_pcb()
    for part in CFG["pcb_extras"]:
        import_stl(part["path"], "pcb", part["grey"], part.get("shade", True),
                   part.get("lines", True))

    font = bpy.data.fonts.load(CFG["font"])
    for group in PROP_GROUPS + ("card", "slot1cart"):
        COLLS[group] = new_collection(group)
        empty = bpy.data.objects.new(f"group_{group}", None)
        COLLS[group].objects.link(empty)
        PARENTS[group] = empty
        MEMBERS[group] = []
    # a plain cartridge for SLOT 1, in the case frame like the SD cartridge
    for part in CFG["slot1_parts"]:
        import_stl(part["path"], part["group"], part["grey"])
    for group, build in (("computer", lambda b: props.build_p2000t(b, font)),
                         ("laptop", props.build_laptop),
                         ("card", props.build_card)):
        builder = props.Builder(material, COLLS[group], NOLINES, PARENTS[group])
        build(builder)
        MEMBERS[group].extend(builder.objects)
    return refs


# --------------------------------------------------------------------------
# render settings
# --------------------------------------------------------------------------
def setup_render():
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    cycles = scene.cycles
    cycles.samples = CFG["samples"]
    cycles.use_denoising = False
    cycles.max_bounces = 0
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.display_settings.display_device = "sRGB"
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"
    scene.render.resolution_percentage = 100
    world = bpy.data.worlds.new("white")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (1, 1, 1, 1)
    scene.world = world

    prefs = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = backend
            prefs.refresh_devices()
            gpus = [d for d in prefs.devices if d.type == backend]
            if gpus:
                for d in prefs.devices:
                    d.use = d.type == backend
                cycles.device = "GPU"
                print(f"Cycles on {backend}: {', '.join(d.name for d in gpus)}", flush=True)
                break
        except TypeError:
            continue

    scene.render.use_freestyle = True
    scene.render.line_thickness_mode = "ABSOLUTE"
    fs = bpy.context.view_layer.freestyle_settings
    fs.mode = "EDITOR"
    fs.crease_angle = math.radians(CFG.get("crease_angle", 140))
    fs.use_culling = False
    fs.use_smoothness = False
    for lineset in list(fs.linesets):
        fs.linesets.remove(lineset)

    def lineset(name, kinds):
        ls = fs.linesets.new(name)
        ls.select_by_visibility = True
        ls.visibility = "VISIBLE"
        ls.select_by_edge_types = True
        for attr in ("select_silhouette", "select_border", "select_crease", "select_ridge_valley",
                     "select_suggestive_contour", "select_material_boundary", "select_contour",
                     "select_external_contour", "select_edge_mark"):
            setattr(ls, attr, attr in kinds)
        ls.select_by_collection = True
        ls.collection = NOLINES
        ls.collection_negation = "EXCLUSIVE"
        style = ls.linestyle
        style.color = (0, 0, 0)
        style.caps = "ROUND"
        style.thickness_position = "CENTER"
        style.use_chaining = True
        style.chaining = "PLAIN"
        return ls

    outline = lineset("outline", {"select_silhouette", "select_border", "select_external_contour",
                                  "select_contour"})
    detail = lineset("detail", {"select_crease", "select_material_boundary"})
    return outline, detail


# --------------------------------------------------------------------------
# views
# --------------------------------------------------------------------------
def visible_points(objs):
    pts = []
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj in objs:
        if obj.type != "MESH":
            continue
        ev = obj.evaluated_get(depsgraph)
        mesh = ev.to_mesh()
        n = len(mesh.vertices)
        if n:
            co = np.empty(n * 3, dtype=np.float64)
            mesh.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)
            mw = np.array(obj.matrix_world)
            pts.append(co @ mw[:3, :3].T + mw[:3, 3])
        ev.to_mesh_clear()
    return np.concatenate(pts)


def placement(spec):
    """{"scale": s, "rotate": [[axis, degrees], ...], "at": [x, y, z]}: the
    scale, the rotations in order, then the translation. Or {"slot": n, "lift": mm}: in SLOT n of the
    P2000T, lifted by this many mm."""
    if spec and "slot" in spec:
        return props.slot_matrix(spec["slot"], spec.get("lift", 0.0))
    m = Matrix.Scale((spec or {}).get("scale", 1.0), 4)
    for axis, degrees in (spec or {}).get("rotate", []):
        m = Matrix.Rotation(math.radians(degrees), 4, axis) @ m
    return Matrix.Translation((spec or {}).get("at", (0, 0, 0))) @ m


def place_groups(view):
    root = (placement(view.get("cartridge"))
            @ (FLIP if view.get("flip") else Matrix.Identity(4)) @ CASE_TO_BLENDER)
    explode = view.get("explode", {})
    for group in GROUPS:
        offset = Vector(explode.get(group, (0, 0, 0)))
        PARENTS[group].matrix_world = root @ Matrix.Translation(offset)
    for group in PROP_GROUPS:
        PARENTS[group].matrix_world = placement(view.get("place", {}).get(group))
    PARENTS["slot1cart"].matrix_world = placement(view.get("slot1cart")) @ CASE_TO_BLENDER
    card = view.get("card", {})
    if "slot_gap" in card:
        # in front of the micro-SD slot, contact end first, contacts to the
        # top shell (case -Z)
        PARENTS["card"].matrix_world = (root @ Matrix.Translation(SD_CASE - Vector((card["slot_gap"], 0, 0)))
                                        @ Matrix.Rotation(math.pi, 4, "X"))
    else:
        PARENTS["card"].matrix_world = placement(card)
    return root


def camera_basis(direction, up):
    z = Vector(direction).normalized()
    x = Vector(up).cross(z).normalized()
    y = z.cross(x)
    return x, y, z


def resolve_anchor(spec, refs, root, view):
    """3D point of a callout anchor, in Blender coordinates."""
    if "ref" in spec:
        objs = [o for o in refs.get(spec["ref"], []) if o.type == "MESH"]
        if not objs:
            raise KeyError(f"no PCB part {spec['ref']}")
        corners = np.array([o.matrix_world @ Vector(c) for o in objs for c in o.bound_box])
        lo, hi = corners.min(0), corners.max(0)
        p = (lo + hi) / 2
        # 'face': move to the face of the bounding box that points at the camera
        if spec.get("face", True):
            z = Vector(view["direction"]).normalized()
            for axis in range(3):
                if abs(z[axis]) > 0.7:
                    p[axis] = hi[axis] if z[axis] > 0 else lo[axis]
        return Vector(p) + Vector(spec.get("nudge", (0, 0, 0)))
    if "world" in spec:
        return Vector(spec["world"])
    if spec.get("prop") in ("slot1_top", "slot2_top"):
        return props.slot_top(int(spec["prop"][4]))
    if spec.get("prop") == "card":       # middle of the card
        return PARENTS["card"].matrix_world @ Vector((-7.5, 0, 0))
    group = spec.get("group", "top")
    offset = Vector(view.get("explode", {}).get(group, (0, 0, 0)))
    return root @ (Vector(spec["case"]) + offset)


def render_view(view, refs, outline, detail, out_dir):
    scene = bpy.context.scene
    root = place_groups(view)
    shown = set(view["groups"])
    hidden = {id(o) for ref in view.get("hide_refs", []) + CFG.get("dnp", [])
              for o in refs.get(ref, [])}
    objs = []
    for group, members in MEMBERS.items():
        for obj in members:
            obj.hide_render = group not in shown or id(obj) in hidden
            if not obj.hide_render:
                objs.append(obj)
    bpy.context.view_layer.update()
    if "fit" in view:      # a fixed box of the world: crops what lies outside
        lo, hi = view["fit"]
        pts = np.array([(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1])
                        for z in (lo[2], hi[2])], dtype=np.float64)
    else:
        pts = visible_points(objs)

    x, y, z = camera_basis(view["direction"], view.get("up", (0, 0, 1)))
    u, v = pts @ np.array(x), pts @ np.array(y)
    w = visible_points(objs) @ np.array(z)   # depth: everything drawn
    margin = view.get("margin", 0.02)
    width, height = u.max() - u.min(), v.max() - v.min()
    pad = margin * max(width, height)
    width, height = width + 2 * pad, height + 2 * pad
    res_x = int(round(view["print_mm"] * CFG["px_per_mm"]))
    res_y = int(round(res_x * height / width))
    centre = x * ((u.max() + u.min()) / 2) + y * ((v.max() + v.min()) / 2) + z * (w.max() + 200)

    cam_data = bpy.data.cameras.new(view["name"])
    cam_data.type = "ORTHO"
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.ortho_scale = width
    cam_data.clip_start = 1
    cam_data.clip_end = (w.max() - w.min()) + 400
    cam = bpy.data.objects.new(view["name"], cam_data)
    scene.collection.objects.link(cam)
    cam.matrix_world = Matrix.Translation(centre) @ Matrix((x, y, z)).transposed().to_4x4()
    scene.camera = cam
    scene.render.resolution_x, scene.render.resolution_y = res_x, res_y

    # light from the upper right of the camera, mostly from the front
    light = (0.3 * x + 0.5 * y + 0.81 * z).normalized()
    for socket in _light_inputs:
        socket.default_value = light

    px = CFG["px_per_mm"]
    outline.linestyle.thickness = view.get("outline_mm", CFG["outline_mm"]) * px
    detail.linestyle.thickness = view.get("detail_mm", CFG["detail_mm"]) * px
    bpy.context.view_layer.update()

    anchors = {}
    for name, spec in view.get("anchors", {}).items():
        p = resolve_anchor(spec, refs, root, view)
        c = world_to_camera_view(scene, cam, p)
        anchors[name] = [round(c.x, 5), round(c.y, 5)]

    scene.render.filepath = f"{out_dir}/{view['name']}.png"
    print(f"Rendering {view['name']} at {res_x} x {res_y}", flush=True)
    bpy.ops.render.render(write_still=True)
    with open(f"{out_dir}/{view['name']}.json", "w", encoding="utf-8") as f:
        json.dump({"name": view["name"], "size": [res_x, res_y],
                   "print_mm": view["print_mm"], "anchors": anchors}, f, indent=1)
    bpy.data.objects.remove(cam, do_unlink=True)


def main():
    refs = build_scene()
    if CFG.get("debug_refs"):
        root = place_groups({})
        bpy.context.view_layer.update()
        for name in CFG["debug_refs"]:
            objs = [o for o in refs.get(name, []) if o.type == "MESH"]
            corners = np.array([o.matrix_world @ Vector(c) for o in objs for c in o.bound_box])
            case = [root.inverted() @ Vector(c) for c in (corners.min(0), corners.max(0))]
            print("DEBUG", name, [tuple(round(v, 2) for v in c) for c in case], flush=True)
    outline, detail = setup_render()
    selected = set(CFG.get("only", []))
    for view in CFG["views"]:
        if not selected or view["name"] in selected:
            render_view(view, refs, outline, detail, CFG["out_dir"])


if __name__ == "__main__":
    main()
