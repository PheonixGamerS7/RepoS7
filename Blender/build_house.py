# Blender/build_house.py
# Builds the smart house: walls, gable roof, front door, front-door CCTV camera,
# status light and sign, plus a visitor figure. Blender 5.3.
#
# How to run: Scripting workspace > Text Editor > Open this file > Run Script.
# Safe to run again: it removes the previous house first.
# Then save the scene as Blender/house_security.blend (File > Save As) and run door_controller.py.
import math

import bmesh
import bpy
from mathutils import Vector

# ---------- 1. Remove the previous build ----------
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj, do_unlink=True)
for blocks in (bpy.data.meshes, bpy.data.curves, bpy.data.materials,
               bpy.data.cameras, bpy.data.lights, bpy.data.worlds):
    for block in list(blocks):
        blocks.remove(block)

scene = bpy.context.scene
scene.render.fps = 24
scene.frame_start = 1
scene.frame_end = 720                       # 30 seconds for the demo timeline
scene.render.resolution_x = 1280
scene.render.resolution_y = 720
collection = bpy.context.collection

# ---------- 2. Materials ----------
def make_material(name, rgb, roughness=0.6, glow=None, glow_strength=0.0):
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:               # Blender 5.x creates the node tree automatically
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
    bsdf.inputs["Roughness"].default_value = roughness
    if glow is not None:
        bsdf.inputs["Emission Color"].default_value = (*glow, 1.0)
        bsdf.inputs["Emission Strength"].default_value = glow_strength
    return mat

WALL = make_material("WallMaterial", (0.86, 0.83, 0.76))
FLOOR = make_material("FloorMaterial", (0.35, 0.28, 0.22))
ROOF = make_material("RoofMaterial", (0.45, 0.15, 0.12))
DOOR = make_material("DoorMaterial", (0.38, 0.22, 0.12), roughness=0.5)
GLASS = make_material("WindowMaterial", (0.2, 0.4, 0.55), roughness=0.1)
GROUND = make_material("GroundMaterial", (0.22, 0.45, 0.2), roughness=0.9)
PATH = make_material("PathMaterial", (0.6, 0.6, 0.58), roughness=0.8)
HOUSING = make_material("CameraMaterial", (0.04, 0.04, 0.04), roughness=0.4)
VISITOR = make_material("VisitorMaterial", (0.18, 0.25, 0.45))
# The controller changes these two materials at run time
STATUS = make_material("StatusMaterial", (0.02, 0.02, 0.02), glow=(0.0, 1.0, 0.1), glow_strength=0.0)
TEXT = make_material("TextMaterial", (0.02, 0.02, 0.02), glow=(0.9, 0.9, 0.9), glow_strength=0.0)

# ---------- 3. Geometry helpers ----------
def build_object(name, parts, material, location=(0.0, 0.0, 0.0)):
    """parts: ('box', center, size) or ('sphere', center, radius). Everything becomes one mesh."""
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    for kind, center, dims in parts:
        if kind == "box":
            verts = bmesh.ops.create_cube(bm, size=1.0)["verts"]
            bmesh.ops.scale(bm, vec=dims, verts=verts)
        else:
            verts = bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=8, radius=dims)["verts"]
        bmesh.ops.translate(bm, vec=center, verts=verts)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    collection.objects.link(obj)
    return obj


def build_gable_roof():
    """Two sloping roof faces and two gable ends, with small overhangs."""
    x0, x1 = -4.3, 4.3          # ends (walls are at +-4.1)
    y_front, y_back = -3.4, 3.4
    z_eave, z_ridge = 3.0, 4.1
    mesh = bpy.data.meshes.new("Roof")
    bm = bmesh.new()
    a = bm.verts.new((x0, y_front, z_eave))
    b = bm.verts.new((x1, y_front, z_eave))
    e = bm.verts.new((x0, y_back, z_eave))
    f = bm.verts.new((x1, y_back, z_eave))
    r0 = bm.verts.new((x0, 0.0, z_ridge))
    r1 = bm.verts.new((x1, 0.0, z_ridge))
    bm.faces.new((a, b, r1, r0))          # front slope
    bm.faces.new((r0, r1, f, e))          # back slope
    bm.faces.new((a, r0, e))              # left gable
    bm.faces.new((b, f, r1))              # right gable
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(ROOF)
    obj = bpy.data.objects.new("Roof", mesh)
    collection.objects.link(obj)
    return obj

# ---------- 4. Ground, path and house ----------
build_object("Ground", [("box", (0.0, 0.0, -0.27), (80.0, 80.0, 0.5))], GROUND)
build_object("Path", [("box", (0.0, -6.45, 0.0), (1.2, 5.1, 0.04))], PATH)     # street to porch
build_object("Porch", [("box", (0.0, -3.45, 0.0), (2.2, 0.9, 0.04))], PATH)    # in front of the door
build_object("Floor", [("box", (0.0, 0.0, -0.1), (7.8, 5.8, 0.2))], FLOOR)

build_object("Walls", [                # pieces touch but never overlap
    ("box", (-2.3, -3.0, 1.5), (3.6, 0.2, 3.0)),     # front wall, left of the door
    ("box", (2.3, -3.0, 1.5), (3.6, 0.2, 3.0)),      # front wall, right of the door
    ("box", (0.0, -3.0, 2.55), (1.0, 0.2, 0.9)),     # lintel above the door opening
    ("box", (-4.0, 0.1, 1.5), (0.2, 6.0, 3.0)),      # left wall
    ("box", (4.0, 0.1, 1.5), (0.2, 6.0, 3.0)),       # right wall
    ("box", (0.0, 3.0, 1.5), (7.8, 0.2, 3.0)),       # back wall
    ("box", (-2.4, 0.0, 1.5), (3.0, 0.12, 3.0)),     # interior wall (left rooms)
    ("box", (2.4, 0.0, 1.5), (3.0, 0.12, 3.0)),      # interior wall (right rooms)
], WALL)

build_object("Windows", [
    ("box", (-4.12, -1.2, 1.7), (0.04, 1.2, 0.9)),
    ("box", (4.12, -1.2, 1.7), (0.04, 1.2, 0.9)),
    ("box", (4.12, 1.3, 1.7), (0.04, 1.2, 0.9)),
], GLASS)

build_gable_roof()

# ---------- 5. Front door: hinge at its left edge (x = -0.5 in world space) ----------
# The door origin sits on the hinge, so rotating about Z swings the door into the house.
build_object("EntranceDoor", [
    ("box", (0.5, 0.0, 1.05), (1.0, 0.06, 2.1)),        # door panel
    ("box", (0.85, -0.045, 1.0), (0.07, 0.05, 0.22)),   # handle on the free edge
], DOOR, location=(-0.5, -3.0, 0.0))

# ---------- 6. Front-door CCTV camera, status light and sign ----------
# The CCTV sits on a bracket on the front wall, just above the right side of the door,
# and looks down at the visitor's spot and the door. This gave the largest, most face-on
# view of the door in testing.
CAM_POS = (0.6, -3.6, 2.8)
CAM_TARGET = (0.0, -3.8, 1.2)

build_object("FrontDoorCam_Housing", [                    # body is above and behind the lens
    ("box", (0.6, -3.45, 2.9), (0.22, 0.2, 0.14)),        # camera body
    ("box", (0.6, -3.22, 2.9), (0.08, 0.26, 0.08)),       # bracket to the wall
], HOUSING)

cam_data = bpy.data.cameras.new("FrontDoorCam")
cam_data.lens = 18.0                    # wide CCTV view
cam_data.clip_end = 60.0
cam = bpy.data.objects.new("FrontDoorCam", cam_data)
cam.location = CAM_POS
direction = Vector(CAM_TARGET) - Vector(CAM_POS)
cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
collection.objects.link(cam)
scene.camera = cam                      # the active camera is the security camera

# A second camera from the street, for watching the whole front (switch with Ctrl+Numpad 0 / outliner)
overview_data = bpy.data.cameras.new("OverviewCam")
overview_data.lens = 35.0
overview = bpy.data.objects.new("OverviewCam", overview_data)
overview.location = (4.6, -10.5, 4.3)
overview_direction = Vector((0.0, -3.2, 1.4)) - Vector(overview.location)
overview.rotation_euler = overview_direction.to_track_quat("-Z", "Y").to_euler()
collection.objects.link(overview)

# Status light: a small panel beside the door (green = granted, red = denied)
build_object("StatusLight", [("box", (-0.8, -3.14, 1.35), (0.16, 0.04, 0.16))], STATUS)

sign_curve = bpy.data.curves.new("StatusText", type="FONT")
sign_curve.body = "SECURE"
sign_curve.size = 0.16
sign_curve.align_x = "CENTER"
sign_curve.align_y = "CENTER"
sign_curve.materials.append(TEXT)
sign = bpy.data.objects.new("StatusText", sign_curve)
sign.location = (0.0, -3.13, 2.62)
sign.rotation_euler = (math.radians(90), 0.0, 0.0)     # readable from the street
collection.objects.link(sign)

# ---------- 7. Visitor figure (hidden until an event starts) ----------
visitor = build_object("Visitor", [
    ("box", (0.0, 0.0, 1.10), (0.44, 0.26, 0.70)),      # torso
    ("box", (-0.30, 0.0, 1.10), (0.13, 0.14, 0.66)),    # arms
    ("box", (0.30, 0.0, 1.10), (0.13, 0.14, 0.66)),
    ("box", (-0.11, 0.0, 0.39), (0.19, 0.22, 0.78)),    # legs
    ("box", (0.11, 0.0, 0.39), (0.19, 0.22, 0.78)),
    ("sphere", (0.0, 0.0, 1.66), 0.14),                 # head
], VISITOR, location=(0.0, -8.0, 0.0))
visitor.hide_viewport = True
visitor.hide_render = True

# ---------- 8. Lighting and world ----------
sun_data = bpy.data.lights.new("Sun", type="SUN")
sun_data.energy = 3.0
sun = bpy.data.objects.new("Sun", sun_data)
sun.rotation_euler = (math.radians(50), 0.0, math.radians(35))
collection.objects.link(sun)

world = bpy.data.worlds.new("World")
background = world.node_tree.nodes["Background"]
background.inputs["Color"].default_value = (0.55, 0.7, 0.92, 1.0)
background.inputs["Strength"].default_value = 1.0
scene.world = world

scene.frame_set(1)
print("House built. Next: save it as Blender/house_security.blend, then run door_controller.py")
