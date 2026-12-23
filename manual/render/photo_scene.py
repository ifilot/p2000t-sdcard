"""Blender side of photo.py: the cartridge in colour, with physical materials
and studio lights, for the README picture. Frames as in scene.py, whose import
and seating helpers it uses.

Run by photo.py, never directly:
    blender -b --factory-startup --python photo_scene.py -- photo.json
"""
import json
import math
import os
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scene  # noqa: E402  (reads the same config: pcb_matrix, sd_case)
from scene import CASE_TO_BLENDER, GLB_TO_CASE, REFERENCE, camera_basis, imported, move_to, new_collection  # noqa: E402

CFG = scene.CFG
GROUPS = ("top", "pcb", "bottom")


# --------------------------------------------------------------------------
# materials
# --------------------------------------------------------------------------
def linear(c):
    """sRGB component -> linear."""
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


_materials = {}


# Surface finishes. Lengths in mm (one Blender unit).
#   print   FDM print: layer lines along the case Z (the shells are printed
#           with their outer face on the bed) and a fine grain on top
#   grain   a fine, irregular grain: moulded IC bodies, silkscreen
#   mask    the orange peel of a solder mask: a soft bump, roughness that varies
BEVEL_MM = 0.12
LAYER_MM = 0.2


def principled(name, colour, metal=False, rough=0.5, alpha=1.0, coat=0.0, specular=0.5,
               finish=None, transmission=0.0, bevel=BEVEL_MM):
    key = (name, tuple(round(c, 4) for c in colour), metal, rough, alpha, coat, specular,
           finish, transmission, bevel)
    if key in _materials:
        return _materials[key]
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*[linear(c) for c in colour[:3]], 1.0)
    bsdf.inputs["Metallic"].default_value = 1.0 if metal else 0.0
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Alpha"].default_value = alpha
    bsdf.inputs["Specular IOR Level"].default_value = specular
    if coat:
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.08
    if transmission:
        bsdf.inputs["Transmission Weight"].default_value = transmission
        bsdf.inputs["IOR"].default_value = 1.55

    # rounded edges: catch a highlight as real edges do
    normal = None
    if bevel:
        bev = nodes.new("ShaderNodeBevel")
        bev.samples = 8
        bev.inputs["Radius"].default_value = bevel
        normal = bev.outputs["Normal"]
    if finish:
        coords = nodes.new("ShaderNodeTexCoord").outputs["Object"]
        grain = nodes.new("ShaderNodeTexNoise")
        grain.inputs["Scale"].default_value = {"print": 6.0, "grain": 9.0, "mask": 1.6}[finish]
        grain.inputs["Detail"].default_value = 6.0
        links.new(coords, grain.inputs["Vector"])
        height = grain.outputs["Fac"]
        strength = {"print": 0.12, "grain": 0.1, "mask": 0.06}[finish]
        if finish == "print":
            layers = nodes.new("ShaderNodeTexWave")
            layers.wave_type = "BANDS"
            layers.bands_direction = "Z"
            # Blender's bands: sin(10 * scale * z) -> one band per LAYER_MM
            layers.inputs["Scale"].default_value = 2 * math.pi / (10 * LAYER_MM)
            layers.inputs["Distortion"].default_value = 0.4
            layers.inputs["Detail"].default_value = 1.0
            links.new(coords, layers.inputs["Vector"])
            mix = nodes.new("ShaderNodeMath")
            mix.operation = "MULTIPLY_ADD"
            mix.inputs[1].default_value = 0.35
            links.new(grain.outputs["Fac"], mix.inputs[0])
            links.new(layers.outputs["Fac"], mix.inputs[2])
            height = mix.outputs[0]
        if finish == "mask":
            # roughness from 0.8x to 1.3x the base
            ramp = nodes.new("ShaderNodeMapRange")
            ramp.inputs["To Min"].default_value = rough * 0.8
            ramp.inputs["To Max"].default_value = rough * 1.3
            links.new(grain.outputs["Fac"], ramp.inputs["Value"])
            links.new(ramp.outputs["Result"], bsdf.inputs["Roughness"])
        bump = nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = strength
        bump.inputs["Distance"].default_value = 0.05
        links.new(height, bump.inputs["Height"])
        if normal is not None:
            links.new(normal, bump.inputs["Normal"])
        normal = bump.outputs["Normal"]
    if normal is not None:
        links.new(normal, bsdf.inputs["Normal"])
        if coat:
            links.new(normal, bsdf.inputs["Coat Normal"])
    _materials[key] = mat
    return mat


def node_math(nodes, links, operation, a, b=None, c=None):
    """A Math node; each input a socket or a number."""
    node = nodes.new("ShaderNodeMath")
    node.operation = operation
    for i, value in enumerate((a, b, c)):
        if value is None:
            continue
        if isinstance(value, (int, float)):
            node.inputs[i].default_value = value
        else:
            links.new(value, node.inputs[i])
    return node.outputs[0]


def bsdf(nodes, colour, metal, rough):
    node = nodes.new("ShaderNodeBsdfPrincipled")
    node.inputs["Base Color"].default_value = (*[linear(c) for c in colour], 1.0)
    node.inputs["Metallic"].default_value = metal
    node.inputs["Roughness"].default_value = rough
    return node


def copper_material():
    """The copper layers. What a spot looks like depends on where it lies,
    which the copper map of photo.py tells: under the solder mask plain
    copper (the mask on top tints it), a bare pad tinned (HASL), an edge
    connector finger gold. The PCB group does not move, so world coordinates
    are the case frame rotated 180 degrees about X: case = (x, -y, -z)."""
    mat = bpy.data.materials.new("copper")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    pos = nodes.new("ShaderNodeSeparateXYZ")
    links.new(nodes.new("ShaderNodeNewGeometry").outputs["Position"], pos.inputs[0])
    x0, y0, x1, y1 = CFG["copper_map_bounds"]
    w, h = x1 - x0, y1 - y0
    uv = nodes.new("ShaderNodeCombineXYZ")
    links.new(node_math(nodes, links, "MULTIPLY_ADD", pos.outputs["X"], 1 / w, -x0 / w), uv.inputs[0])
    links.new(node_math(nodes, links, "MULTIPLY_ADD", pos.outputs["Y"], -1 / h, -y0 / h), uv.inputs[1])
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(CFG["copper_map"])
    tex.image.colorspace_settings.name = "Non-Color"
    tex.interpolation = "Closest"
    tex.extension = "CLIP"
    links.new(uv.outputs[0], tex.inputs["Vector"])
    rgb = nodes.new("ShaderNodeSeparateColor")
    links.new(tex.outputs["Color"], rgb.inputs[0])
    # B side: case Z beyond the middle of the board, i.e. Blender z < -side_z
    b_side = node_math(nodes, links, "LESS_THAN", pos.outputs["Z"], -CFG["copper_side_z"])
    f_cover, b_cover = rgb.outputs["Red"], rgb.outputs["Green"]
    covered = node_math(nodes, links, "MULTIPLY_ADD", b_side,
                        node_math(nodes, links, "SUBTRACT", b_cover, f_cover), f_cover)

    under_mask = bsdf(nodes, hex_rgb(COPPER), 0.35, 0.4)
    tin = bsdf(nodes, hex_rgb(TIN), 1.0, 0.28)
    gold = bsdf(nodes, hex_rgb(GOLD), 1.0, 0.25)
    bare = nodes.new("ShaderNodeMixShader")
    links.new(rgb.outputs["Blue"], bare.inputs[0])
    links.new(tin.outputs[0], bare.inputs[1])
    links.new(gold.outputs[0], bare.inputs[2])
    final = nodes.new("ShaderNodeMixShader")
    links.new(covered, final.inputs[0])
    links.new(bare.outputs[0], final.inputs[1])
    links.new(under_mask.outputs[0], final.inputs[2])
    links.new(final.outputs[0], out.inputs["Surface"])
    return mat


def mask_material():
    """Solder mask: a thin, green, partly clear lacquer with a glossy top.
    Light crosses it twice, so what lies below shows through tinted green:
    the copper of the tracks as a lighter green than the bare laminate."""
    mat = bpy.data.materials.new("mask")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    # orange peel: a soft, irregular bump
    grain = nodes.new("ShaderNodeTexNoise")
    grain.inputs["Scale"].default_value = 1.6
    grain.inputs["Detail"].default_value = 6.0
    links.new(nodes.new("ShaderNodeTexCoord").outputs["Object"], grain.inputs["Vector"])
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.06
    bump.inputs["Distance"].default_value = 0.05
    links.new(grain.outputs["Fac"], bump.inputs["Height"])
    normal = bump.outputs["Normal"]

    pigment = nodes.new("ShaderNodeBsdfDiffuse")
    pigment.inputs["Color"].default_value = (*[linear(c) for c in hex_rgb(MASK)], 1.0)
    clear = nodes.new("ShaderNodeBsdfTransparent")
    clear.inputs["Color"].default_value = (*MASK_TINT, 1.0)
    body = nodes.new("ShaderNodeMixShader")
    body.inputs[0].default_value = MASK_OPACITY
    links.new(clear.outputs[0], body.inputs[1])
    links.new(pigment.outputs[0], body.inputs[2])
    gloss = nodes.new("ShaderNodeBsdfGlossy")
    gloss.inputs["Roughness"].default_value = 0.16
    fresnel = nodes.new("ShaderNodeFresnel")
    fresnel.inputs["IOR"].default_value = 1.5
    for node in (pigment, gloss, fresnel):
        links.new(normal, node.inputs["Normal"])
    top = nodes.new("ShaderNodeMixShader")
    links.new(fresnel.outputs[0], top.inputs[0])
    links.new(body.outputs[0], top.inputs[1])
    links.new(gloss.outputs[0], top.inputs[2])
    links.new(top.outputs[0], out.inputs["Surface"])
    return mat


def led_material(ref, colour):
    """A diffused 3 mm LED, switched off: coloured, translucent epoxy."""
    return principled(f"led_{ref}", colour, rough=0.25, transmission=0.55, coat=0.5)


def board_material(stem):
    """Material of one GLB material, by its role in meshes.json."""
    info = CFG["board_materials"].get(stem)
    if info is None:
        return None
    role = info["role"]
    if role == "copper":
        if "copper" not in _materials:
            _materials["copper"] = copper_material()
        return _materials["copper"]
    if role == "mask":
        if "mask" not in _materials:
            _materials["mask"] = mask_material()
        return _materials["mask"]
    if role == "board":        # FR-4 laminate
        return principled("board", hex_rgb(LAMINATE), rough=0.6)
    if role == "silk":
        return principled("silk", (0.93, 0.93, 0.9), rough=0.7, finish="grain", bevel=0)
    if role == "led":
        return led_material("led", info["color"])
    # components: moulded bodies with a fine grain, tinned leads
    if info["metal"]:
        return principled(stem, info["color"], metal=True, rough=0.25)
    return principled(stem, info["color"], rough=0.5, finish="grain")


# The board of the photo: green solder mask over FR-4, tinned (HASL) pads and
# gold edge connector fingers.
MASK = "#1f7a35"              # pigment of the solder mask
MASK_TINT = (0.5, 0.86, 0.45)  # what passes through it, once (linear)
MASK_OPACITY = 0.4            # pigment against clear lacquer
LAMINATE = "#9a9460"          # FR-4
COPPER = "#d9956a"            # copper below the mask
TIN = "#d8dadc"               # HASL pads
GOLD = "#f0c565"              # hard gold fingers


def hex_rgb(text):
    text = text.lstrip("#")
    return [int(text[i:i + 2], 16) / 255 for i in (0, 2, 4)]


# --------------------------------------------------------------------------
# scene
# --------------------------------------------------------------------------
PARENTS, MEMBERS = {}, {}


def import_stl(path, group, mat):
    objs = imported(bpy.ops.wm.stl_import, filepath=path)
    for obj in objs:
        move_to(obj, COLL[group])
        obj.parent = PARENTS[group]
        obj.data.materials.clear()
        obj.data.materials.append(mat)
    MEMBERS[group].extend(objs)


def build_pcb():
    objs = imported(bpy.ops.import_scene.gltf, filepath=CFG["glb"])
    holder = bpy.data.objects.new("pcb_glb", None)
    COLL["pcb"].objects.link(holder)
    holder.parent = PARENTS["pcb"]
    holder.matrix_basis = GLB_TO_CASE
    refs, owner = {}, {}
    for obj in objs:
        move_to(obj, COLL["pcb"])
        if obj.parent is None:
            obj.parent = holder
            obj.matrix_parent_inverse = Matrix.Identity(4)
        node = obj
        while node is not None and not REFERENCE.match(node.name.split(".")[0]):
            node = node.parent
        if node is not None:
            owner[obj] = node.name.split(".")[0]
            refs.setdefault(owner[obj], []).append(obj)
    bpy.context.view_layer.update()
    scene.seat(refs, CFG["seat"])     # copies the shared LED mesh, so each LED has its own

    for obj in objs:
        if obj.type != "MESH":
            continue
        for slot in obj.material_slots:
            stem = slot.material.name.split(".")[0] if slot.material else ""
            role = CFG["board_materials"].get(stem, {}).get("role")
            ref = owner.get(obj)
            if role == "led" and ref in CFG["led_colours"]:
                # one GLB material for all LEDs: each gets its own colour
                slot.link = "OBJECT"
                slot.material = led_material(ref, CFG["led_colours"][ref])
                continue
            mat = board_material(stem)
            if mat is not None:
                slot.material = mat
    MEMBERS["pcb"].extend([holder] + objs)


def build_scene():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    global COLL
    COLL = {}
    for group in GROUPS:
        COLL[group] = new_collection(group)
        PARENTS[group] = bpy.data.objects.new(f"group_{group}", None)
        COLL[group].objects.link(PARENTS[group])
        MEMBERS[group] = []
    for part in CFG["case_parts"]:
        # PLA: a satin sheen, the inlays a little more matt
        dark = sum(part["colour"]) < 0.6
        import_stl(part["path"], part["group"],
                   principled(os.path.basename(part["path"]), part["colour"],
                              rough=0.5 if dark else 0.6, specular=0.5 if dark else 0.35,
                              finish="print", bevel=0.25))
    build_pcb()
    for i, part in enumerate(CFG["pcb_extras"]):
        import_stl(part["path"], "pcb",
                   principled(f"extra_{i}", part["colour"], metal=part["metal"],
                              rough=0.35 if part["metal"] else 0.5,
                              finish=None if part["metal"] else "grain"))


# --------------------------------------------------------------------------
# render
# --------------------------------------------------------------------------
def setup_render():
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = CFG["samples"]
    sc.cycles.use_denoising = True
    sc.cycles.transparent_max_bounces = 16
    sc.render.film_transparent = True
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA"
    sc.render.image_settings.color_depth = "16"
    sc.render.resolution_percentage = 100
    # Khronos PBR Neutral: keeps the base colours as they are (AgX and Filmic
    # wash saturated greens and golds out), for product renders
    sc.view_settings.view_transform = "Khronos PBR Neutral"
    sc.view_settings.look = "None"
    sc.view_settings.exposure = CFG.get("exposure", 0.0)
    # mm as Blender units, so that the depth of field is that of a real camera
    sc.unit_settings.scale_length = 0.001
    sc.cycles.max_bounces = 12
    # the studio HDRI that ships with Blender: reflections and soft fill
    world = bpy.data.worlds.new("studio")
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    env = nodes.new("ShaderNodeTexEnvironment")
    hdri = os.path.join(bpy.utils.system_resource("DATAFILES", path="studiolights/world"),
                        "studio.exr")
    env.image = bpy.data.images.load(hdri)
    mapping = nodes.new("ShaderNodeMapping")
    mapping.inputs["Rotation"].default_value = (0, 0, math.radians(CFG.get("hdri_rotation", 30)))
    links.new(nodes.new("ShaderNodeTexCoord").outputs["Generated"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], env.inputs["Vector"])
    bg = nodes["Background"]
    links.new(env.outputs["Color"], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = CFG.get("hdri_strength", 0.15)
    sc.world = world

    prefs = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = backend
            prefs.refresh_devices()
            gpus = [d for d in prefs.devices if d.type == backend]
            if gpus:
                for d in prefs.devices:
                    d.use = d.type == backend
                sc.cycles.device = "GPU"
                print(f"Cycles on {backend}: {', '.join(d.name for d in gpus)}", flush=True)
                break
        except TypeError:
            continue


def softbox(name, target, direction, distance, size, irradiance, colour):
    """A square area light facing target from direction, bright enough to
    give about this irradiance (W/m2, as a sun's strength) at the target. Its
    rim (the strip lights) is a long, thin rectangle."""
    data = bpy.data.lights.new(name, "AREA")
    data.shape = "RECTANGLE"
    strip = name.startswith(("rim", "mirror"))
    data.size, data.size_y = (3 * size, size) if strip else (size, size)
    data.color = colour
    data.energy = irradiance * math.pi * distance ** 2
    obj = bpy.data.objects.new(name, data)
    obj.visible_camera = False        # the mirror box sits between camera and board
    bpy.context.scene.collection.objects.link(obj)
    d = Vector(direction).normalized()
    obj.location = target + d * distance
    obj.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    return obj


def corners(objs):
    pts = []
    for obj in objs:
        if obj.type == "MESH" and not obj.hide_render:
            pts += [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    return pts


def render_view(view):
    sc = bpy.context.scene
    root = CASE_TO_BLENDER
    for group in GROUPS:
        offset = Vector(view.get("explode", {}).get(group, (0, 0, 0)))
        PARENTS[group].matrix_world = root @ Matrix.Translation(offset)
        for obj in MEMBERS[group]:
            obj.hide_render = group not in view["groups"]
    bpy.context.view_layer.update()

    x, y, z = camera_basis(view["direction"], view["up"])
    sc.render.resolution_x, sc.render.resolution_y = view["res"]
    cam_data = bpy.data.cameras.new(view["name"])
    cam_data.clip_start, cam_data.clip_end = 1, 1e5
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.lens = view.get("lens_mm", 50)
    cam = bpy.data.objects.new(view["name"], cam_data)
    sc.collection.objects.link(cam)
    cam.matrix_world = Matrix((x, y, z)).transposed().to_4x4()
    sc.camera = cam
    bpy.context.view_layer.update()

    pts = corners([o for g in GROUPS for o in MEMBERS[g]])
    flat = [c for p in pts for c in p]
    location, _ = cam.camera_fit_coords(bpy.context.evaluated_depsgraph_get(), flat)
    centre = sum(pts, Vector()) / len(pts)
    cam.location = centre + (Vector(location) - centre) * view.get("zoom_out", 1.06)
    if view.get("fstop"):
        # focus on the middle of the scene (the board of the exploded view)
        cam_data.dof.use_dof = True
        cam_data.dof.aperture_fstop = view["fstop"]
        cam_data.dof.focus_distance = (cam.location - centre).dot(z)

    # Studio rig, relative to the camera (x right, y up, z towards it). Metal
    # only reads as metal when it mirrors something bright, so the softboxes
    # are placed where the gold, the leads and the edges reflect them.
    size = max((p - centre).length for p in pts)
    # The board is mostly flat: what it mirrors lies along the camera ray
    # reflected in the board (view["surface"], its normal towards the camera).
    n = Vector(view["surface"]).normalized()
    mirror = 2 * n.dot(z) * n - z
    rig = [  # name, direction, size, irradiance, colour
        ("key", -0.55 * x + 0.6 * y + 0.6 * z, 0.8, 3.4, (1.0, 0.97, 0.92)),
        ("mirror", mirror + view.get("mirror_up", 0.0) * y, 0.7, view.get("mirror", 1.0),
         (1.0, 1.0, 1.0)),
        ("rim_cool", -1.0 * x - 0.1 * y + 0.35 * z, 0.35, 3.0, (0.75, 0.86, 1.0)),
        ("rim_warm", 1.0 * x + 0.35 * y + 0.3 * z, 0.35, 2.6, (1.0, 0.86, 0.7)),
    ]
    lights = [softbox(name, centre, d, 4 * size, s_ * 2 * size, e, c)
              for name, d, s_, e, c in rig]
    sc.view_settings.exposure = view.get("exposure", CFG.get("exposure", 0.0))
    sc.render.filepath = f"{CFG['out_dir']}/{view['name']}.png"
    print(f"Rendering {view['name']} at {view['res'][0]} x {view['res'][1]}", flush=True)
    bpy.ops.render.render(write_still=True)
    for obj in lights + [cam]:
        bpy.data.objects.remove(obj, do_unlink=True)


def main():
    build_scene()
    setup_render()
    for view in CFG["views"]:
        render_view(view)


main()
