"""Props for the pictograms, built from boxes in Blender: a stylised Philips
P2000T, a laptop and a micro-SD card. Imported by scene.py.

All sizes in mm, Blender coordinates: +Z up, the front of each object faces -Y.

P2000T     x -200..200, y -170..170, z 0..85: a steep wedge. The cartridge
           housing stands upright on the sloping deck, on its left: SLOT 1 is the
           front pocket, SLOT 2 the one behind it (slot_matrix, slot_top).
laptop     x 0..300, y 0..205, base 13 thick, lid tilted back; a card reader
           slot in the right side wall.
card       a micro-SD card: x -15..0 with the contact end at x 0, y -5.5..5.5,
           z -0.5..0.5 with the contacts on the +z face.
"""
import math

import bmesh
import bpy
from mathutils import Matrix, Vector

DARK = 0.58     # P2000T keyboard deck and housing (black in reality)
BASE = 0.45     # P2000T base under the beige shell
KEY = 1.0       # keys (beige in reality)

# P2000T side profile (y, z), from photos and a video of the machine: a steep
# wedge, thin at the front. The dark deck is a panel on top of the beige shell.
# Behind it the beige top cover: a flat, level block. Its top has a smooth strip
# and then louvers across the full width, which come out as slots in both end
# walls. The back face is vertical: a beige lip over a dark recess with the
# connectors, between beige legs.
FRONT = (-170.0, 14.0)             # front top edge of the shell
JUNCTION = (25.0, 76.0)            # back edge of the deck, front of the top cover:
                                   # the cover is some 42% of the depth (side view)
COVER_TOP = 81.0
LOUVERS = [97.0 + 8.5 * k for k in range(8)]    # y of the louver slots in the top
BACK_PANEL = (163.0, 8.0, 52.0)    # y of the recessed back panel, its z range
PLATE = 3.0                        # thickness of the dark deck panel
DECK_ANGLE = math.atan2(JUNCTION[1] - FRONT[1], JUNCTION[0] - FRONT[0])
DECK_LENGTH = math.hypot(JUNCTION[1] - FRONT[1], JUNCTION[0] - FRONT[0])
# cartridge housing: upright on the sloping deck, vertical walls and slots,
# a level top. Cartridges go in vertically.
HOUSING_Y = (JUNCTION[0] - 73.0, JUNCTION[0] - 1.0)
HOUSING_TOP = COVER_TOP + 4.0
SLOT1_Y = HOUSING_Y[0] + 22.0      # middle of the SLOT 1 pocket
SLOT_PITCH = 36.0                  # SLOT 2 lies this far behind SLOT 1
SLOT_DEPTH = 72.0                  # connector end below the rim: the USB-C port is hidden


def deck_u(y):
    """Distance along the deck from its front edge, at world y."""
    return (y - FRONT[0]) / math.cos(DECK_ANGLE)


def deck_z(y):
    """Height of the top of the deck panel at world y."""
    return FRONT[1] + PLATE / math.cos(DECK_ANGLE) + (y - FRONT[0]) * math.tan(DECK_ANGLE)


class Builder:
    """Makes meshes in one collection, painted with scene.py's materials."""

    def __init__(self, material, coll, nolines, parent):
        self.material, self.coll, self.nolines, self.parent = material, coll, nolines, parent
        self.objects = []

    def _link(self, name, mesh, grey, shade, lines, matrix, bevel):
        obj = bpy.data.objects.new(name, mesh)
        (self.coll if lines else self.nolines).objects.link(obj)
        obj.parent = self.parent
        obj.matrix_parent_inverse = Matrix.Identity(4)
        obj.matrix_basis = matrix
        mesh.materials.append(self.material(grey, shade))
        if bevel:
            mod = obj.modifiers.new("bevel", "BEVEL")
            mod.width, mod.segments, mod.limit_method = bevel, 3, "ANGLE"
        self.objects.append(obj)
        return obj

    def boxes(self, name, boxes, grey, shade=True, lines=True, matrix=None, bevel=0.0):
        """One mesh of axis-aligned boxes ((x0, x1), (y0, y1), (z0, z1))."""
        bm = bmesh.new()
        for (x0, x1), (y0, y1), (z0, z1) in boxes:
            geom = bmesh.ops.create_cube(bm, size=1.0)["verts"]
            bmesh.ops.scale(bm, vec=(x1 - x0, y1 - y0, z1 - z0), verts=geom)
            bmesh.ops.translate(bm, vec=((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), verts=geom)
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        bm.free()
        return self._link(name, mesh, grey, shade, lines, matrix or Matrix.Identity(4), bevel)

    def prism(self, name, profile, x0, x1, grey, shade=True, bevel=0.0, axis="x"):
        """Extrude a profile from x0 to x1: a (y, z) profile along X, or with
        axis 'y' an (x, z) profile along Y."""
        bm = bmesh.new()
        if axis == "x":
            ring0 = [bm.verts.new((x0, y, z)) for y, z in profile]
            ring1 = [bm.verts.new((x1, y, z)) for y, z in profile]
        else:
            ring0 = [bm.verts.new((x, x0, z)) for x, z in profile]
            ring1 = [bm.verts.new((x, x1, z)) for x, z in profile]
        bm.faces.new(list(reversed(ring0)))
        bm.faces.new(ring1)
        n = len(profile)
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((ring0[i], ring0[j], ring1[j], ring1[i]))
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        bm.free()
        return self._link(name, mesh, grey, shade, True, Matrix.Identity(4), bevel)

    def text(self, name, body, font, size, matrix, grey):
        curve = bpy.data.curves.new(name, "FONT")
        curve.body, curve.font, curve.size = body, font, size
        curve.align_x, curve.align_y = "CENTER", "CENTER"
        curve.extrude = 0.2
        obj = bpy.data.objects.new(name, curve)
        self.nolines.objects.link(obj)
        obj.parent = self.parent
        obj.matrix_basis = matrix
        curve.materials.append(self.material(grey, False))
        self.objects.append(obj)
        return obj

    def subtract(self, obj, cutter_boxes):
        cutter = self.boxes(obj.name + "_cut", cutter_boxes, 1.0)
        self.objects.remove(cutter)
        cutter.hide_render = True
        cutter.display_type = "WIRE"
        mod = obj.modifiers.new("cut", "BOOLEAN")
        mod.operation, mod.solver, mod.object = "DIFFERENCE", "EXACT", cutter
        # the boolean first, then the bevel
        if "bevel" in obj.modifiers:
            obj.modifiers.move(len(obj.modifiers) - 1, 0)


def deck_matrix():
    """Frame on the deck panel: x across, u along the deck from its front edge,
    n normal to it (n 0 is the top of the panel)."""
    return (Matrix.Translation((0.0, FRONT[0], FRONT[1]))
            @ Matrix.Rotation(DECK_ANGLE, 4, "X") @ Matrix.Translation((0, 0, PLATE)))


def slot_y(slot):
    return SLOT1_Y + (slot - 1) * SLOT_PITCH


def slot_matrix(slot, lift=0.0):
    """Where a cartridge goes in SLOT 1 or 2, upright, front label to the front:
    maps the cartridge in Blender frame (top +Z, edge connector +Y)."""
    floor = HOUSING_TOP - SLOT_DEPTH
    return (Matrix.Translation((-100.0, slot_y(slot) - 10.0, floor + 55.0 + lift))
            @ Matrix.Rotation(math.pi, 4, "Z") @ Matrix.Rotation(-math.pi / 2, 4, "X"))


def slot_top(slot):
    """Middle of the opening of a slot, world."""
    return Vector((-100.0, slot_y(slot), HOUSING_TOP))


def basis(origin, ex, ez):
    """Matrix with local x along ex and local z along ez (both unit, at right angles)."""
    ex, ez = Vector(ex).normalized(), Vector(ez).normalized()
    ey = ez.cross(ex)
    m = Matrix((ex, ey, ez)).transposed().to_4x4()
    m.translation = origin
    return m


def build_p2000t(b, font):
    b.boxes("base", [((-195, 195), (-166, 166), (0, 6))], BASE)
    # the beige shell: wedge under the deck, top cover behind it
    b.prism("shell", [(FRONT[0], 6), (JUNCTION[0], 6), JUNCTION, FRONT], -200, 200, 1.0)
    cover = b.boxes("cover", [((-200, 200), (JUNCTION[0], 170), (6, COVER_TOP))], 1.0)
    yp, z0, z1 = BACK_PANEL
    b.subtract(cover, [((-165, 165), (yp, 175), (z0, z1))])
    b.boxes("back_panel", [((-165, 165), (yp - 0.5, yp + 0.3), (z0, z1))], BASE)
    b.boxes("connectors", [((-130, -95), (yp, yp + 3), (18, 30)), ((-20, 30), (yp, yp + 3), (16, 25)),
                           ((80, 110), (yp, yp + 3), (18, 30))], DARK)
    # louvers: dark slots across the top, ending in slots in both end walls
    b.boxes("louvers", [((-197, 197), (y, y + 3), (COVER_TOP, COVER_TOP + 0.3)) for y in LOUVERS]
            + [((x0, x0 + 0.3), (y, y + 3), (COVER_TOP - 24, COVER_TOP - 3))
               for y in LOUVERS for x0 in (-200.3, 200.0)], 0.40, shade=False)
    b.boxes("power", [((128, 146), (128, 146), (COVER_TOP, COVER_TOP + 3))], DARK)

    deck = deck_matrix()
    b.boxes("panel", [((-199, 199), (1, DECK_LENGTH - 0.5), (-PLATE, 0))], DARK, matrix=deck)

    # cartridge housing, upright: SLOT 1 in front, SLOT 2 behind it
    y0, y1 = HOUSING_Y
    housing = b.boxes("housing", [((-165, -35), (y0, y1), (deck_z(y0) - 30, HOUSING_TOP))], DARK,
                      bevel=1.2)
    b.subtract(housing, [((-152, -48), (y - 12, y + 12), (HOUSING_TOP - 28, HOUSING_TOP + 5))
                         for y in (slot_y(1), slot_y(2))])
    b.text("label", "P2000T", font, 13,
           Matrix.Translation((-100, y0 - 0.3, (deck_z(y0) + HOUSING_TOP) / 2))
           @ Matrix.Rotation(math.pi / 2, 4, "X"), 0.97)
    for number, y in (("1", slot_y(1)), ("2", slot_y(2))):
        b.text(f"slot{number}", number, font, 11, Matrix.Translation((-41.5, y, HOUSING_TOP + 0.1)),
               0.97)

    # cassette drive, on the deck beside the housing
    u0, u1 = deck_u(y0), deck_u(y1)
    b.boxes("cassette", [((-15, 180), (u0, u1), (0, 3))], DARK, matrix=deck)
    b.boxes("cassette_window", [((5, 165), (u0 + 5, u0 + 24), (3, 3.8))], 0.88, matrix=deck)
    b.boxes("cassette_door", [((95, 165), (u0 + 32, u1 - 6), (3, 4.5)),
                              ((30, 46), (u0 + 45, u0 + 57), (3, 7))], DARK, matrix=deck)
    # keyboard: four rows of fourteen, a row with the space bar, a numeric pad
    pitch, size, keys = 19.0, 15.0, []

    def key(col, row, width=1):
        x0 = -178 + col * pitch
        y0 = 12 + row * pitch
        keys.append(((x0, x0 + size + (width - 1) * pitch), (y0, y0 + size), (0, 6)))

    for row in range(1, 5):
        for col in range(14):
            key(col, row)
    key(0, 0), key(1, 0), key(3, 0, 8), key(12, 0), key(13, 0)
    for row in range(5):
        for col in range(3):
            x0 = 108 + col * pitch
            y0 = 12 + row * pitch
            keys.append(((x0, x0 + size), (y0, y0 + size), (0, 6)))
    b.boxes("keys", keys, KEY, matrix=deck, bevel=1.5)


def build_laptop(b):
    b.boxes("base", [((0, 300), (0, 205), (0, 13))], 1.0, bevel=3)
    b.boxes("keyplate", [((22, 278), (88, 190), (13, 13.5))], 0.82)
    keys = [((24.5 + c * 18, 24.5 + c * 18 + 15), (93 + r * 18.5, 93 + r * 18.5 + 14), (13.5, 15))
            for r in range(5) for c in range(14)]
    b.boxes("keys", keys, 1.0)
    b.boxes("touchpad", [((105, 195), (18, 76), (13, 13.4))], 0.9)
    # card reader slot in the right side wall
    b.boxes("reader", [((299.5, 300.2), (40, 56), (5.5, 7.5))], 0.4, shade=False)

    tilt = Matrix.Translation((0, 200, 13)) @ Matrix.Rotation(math.radians(-16), 4, "X")
    b.boxes("lid", [((0, 300), (0, 7), (0, 200))], 1.0, matrix=tilt, bevel=3)
    b.boxes("screen", [((12, 288), (-0.4, 0), (14, 188))], 0.35, shade=False, matrix=tilt)
    # a file window on the screen: a title bar, icons and names
    b.boxes("window", [((40, 260), (-0.7, -0.4), (40, 170))], 1.0, shade=False, matrix=tilt)
    b.boxes("titlebar", [((40, 260), (-0.9, -0.7), (158, 170))], 0.6, shade=False, matrix=tilt)
    rows = list(range(132, 44, -18))
    b.boxes("icons", [((52, 64), (-0.9, -0.7), (z, z + 10)) for z in rows], 0.55, shade=False,
            matrix=tilt)
    b.boxes("names", [((72, 72 + w), (-0.9, -0.7), (z + 3, z + 7))
                      for z, w in zip(rows, (120, 90, 140, 70, 110))], 0.75, shade=False,
            matrix=tilt)


def build_card(b):
    """micro-SD card, contact end at x 0, contacts on the +z face."""
    # the body: a step on the +y side near the contact end, a grip ridge at the back
    b.boxes("card", [((-15, -6.4), (-5.5, 5.5), (-0.5, 0.5)),
                     ((-6.4, 0), (-5.5, 4.2), (-0.5, 0.5))], 0.55, bevel=0.15)
    b.boxes("card_grip", [((-15, -14.2), (-5.5, 5.5), (-0.75, -0.5))], 0.55)
    contacts = [((-4.2, -0.9), (-4.9 + k * 1.1, -4.9 + k * 1.1 + 0.75), (0.5, 0.56))
                for k in range(8)]
    b.boxes("card_contacts", contacts, 0.93, shade=False, lines=False)
