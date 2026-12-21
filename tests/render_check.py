"""Preview built (uncompressed) tiles roughly the way the phone will draw them.

usage: python tests/render_check.py BUILD_DIR LOD OUT.png [--at X Y] [--from DX DY DZ] [--lens MM]

Each material name gets a look: wall_<style> draws windows and floor lines from the wall's
position and direction (the phone's shader does the same), roofs and ground get flat colours,
and tree instances from <lod>.json are placed as simple crowns.
"""
import argparse, glob, json, math, os

import bpy
from mathutils import Vector

ap = argparse.ArgumentParser()
ap.add_argument("build"); ap.add_argument("lod"); ap.add_argument("out")
ap.add_argument("--at", nargs=2, type=float, default=[0, 0])
ap.add_argument("--from", dest="off", nargs=3, type=float, default=[650, -900, 620])
ap.add_argument("--lens", type=float, default=30)
ap.add_argument("--tiles", default="*")
a = ap.parse_args()

# window pattern per wall style: (along-wall period, glass from, to, floor height, glass from, to, glass colour)
WINDOWS = {
    "tower": (1.6, 0.05, 0.95, 3.8, 0.08, 0.96, (0.10, 0.16, 0.20)),
    "office": (2.6, 0.15, 0.85, 3.6, 0.25, 0.85, (0.12, 0.16, 0.20)),
    "residential": (3.0, 0.25, 0.75, 3.0, 0.30, 0.80, (0.14, 0.16, 0.18)),
    "hdb": (2.8, 0.22, 0.70, 2.8, 0.30, 0.75, (0.12, 0.13, 0.15)),
    "house": (3.2, 0.30, 0.70, 3.2, 0.30, 0.80, (0.14, 0.15, 0.16)),
    "industrial": (8.0, 0.40, 0.60, 6.0, 0.70, 0.85, (0.20, 0.22, 0.24)),
    "civic": (3.4, 0.25, 0.75, 4.0, 0.25, 0.85, (0.13, 0.15, 0.18)),
}
GROUND = {"land": (0.56, 0.55, 0.52), "road": (0.16, 0.16, 0.17), "road_major": (0.13, 0.13, 0.14),
          "green": (0.24, 0.40, 0.16), "water": (0.06, 0.20, 0.24)}


def new_mat(name):
    m = bpy.data.materials.new(name); m.use_nodes = True
    m.node_tree.nodes.clear()
    return m, m.node_tree.nodes, m.node_tree.links


def flat(name, col, rough=0.85, use_vc=False):
    m, N, L = new_mat(name)
    b = N.new("ShaderNodeBsdfPrincipled"); o = N.new("ShaderNodeOutputMaterial")
    b.inputs["Roughness"].default_value = rough
    if use_vc:
        vc = N.new("ShaderNodeVertexColor"); vc.layer_name = ""; L.new(vc.outputs["Color"], b.inputs["Base Color"])
    else:
        b.inputs["Base Color"].default_value = (*col, 1)
    L.new(b.outputs[0], o.inputs[0])
    return m


def wall(style):
    pu, u0, u1, pz, z0, z1, gc = WINDOWS[style]
    m, N, L = new_mat("wall_" + style)
    geo = N.new("ShaderNodeNewGeometry"); vc = N.new("ShaderNodeVertexColor"); vc.layer_name = ""
    up = N.new("ShaderNodeCombineXYZ"); up.inputs[2].default_value = 1
    cr = N.new("ShaderNodeVectorMath"); cr.operation = "CROSS_PRODUCT"; L.new(geo.outputs["Normal"], cr.inputs[0]); L.new(up.outputs[0], cr.inputs[1])
    nm = N.new("ShaderNodeVectorMath"); nm.operation = "NORMALIZE"; L.new(cr.outputs[0], nm.inputs[0])
    dt = N.new("ShaderNodeVectorMath"); dt.operation = "DOT_PRODUCT"; L.new(geo.outputs["Position"], dt.inputs[0]); L.new(nm.outputs[0], dt.inputs[1])
    sep = N.new("ShaderNodeSeparateXYZ"); L.new(geo.outputs["Position"], sep.inputs[0])
    nz = N.new("ShaderNodeSeparateXYZ"); L.new(geo.outputs["Normal"], nz.inputs[0])

    def op(o, x, y=None):
        n = N.new("ShaderNodeMath"); n.operation = o
        for k, v in enumerate((x, y)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[k].default_value = v
            else:
                L.new(v, n.inputs[k])
        return n.outputs[0]

    def band(x, period, lo, hi):
        f = op("FRACT", op("DIVIDE", x, period))
        return op("MULTIPLY", op("GREATER_THAN", f, lo), op("LESS_THAN", f, hi))

    u, z = dt.outputs["Value"], sep.outputs[2]
    win = op("MULTIPLY", band(u, pu, u0, u1), band(z, pz, z0, z1))
    win = op("MULTIPLY", win, op("GREATER_THAN", z, 4.6))
    if style in ("office", "tower", "civic", "residential"):  # shopfronts at street level
        shop = op("MULTIPLY", op("MULTIPLY", op("LESS_THAN", z, 4.0), op("GREATER_THAN", z, 0.4)), band(u, 4.0, 0.06, 0.94))
        win = op("MAXIMUM", win, shop)
    win = op("MULTIPLY", win, op("LESS_THAN", op("ABSOLUTE", nz.outputs[2]), 0.5))  # walls only
    wb = N.new("ShaderNodeBsdfPrincipled"); L.new(vc.outputs["Color"], wb.inputs["Base Color"]); wb.inputs["Roughness"].default_value = 0.85
    gb = N.new("ShaderNodeBsdfPrincipled"); gb.inputs["Base Color"].default_value = (*gc, 1)
    gb.inputs["Roughness"].default_value = 0.06; gb.inputs["Metallic"].default_value = 0.35
    mx = N.new("ShaderNodeMixShader"); L.new(win, mx.inputs[0]); L.new(wb.outputs[0], mx.inputs[1]); L.new(gb.outputs[0], mx.inputs[2])
    o = N.new("ShaderNodeOutputMaterial"); L.new(mx.outputs[0], o.inputs[0])
    return m


bpy.ops.wm.read_factory_settings(use_empty=True)
for f in sorted(glob.glob(f"{a.build}/tiles/{a.lod}_{a.tiles}.glb")):
    bpy.ops.import_scene.gltf(filepath=f)
mats = {**{k: flat("g_" + k, c, 0.05 if k == "water" else 0.9) for k, c in GROUND.items()},
        **{"wall_" + s: wall(s) for s in WINDOWS},
        "roof": flat("r", None, use_vc=True), "roof_pitched": flat("rp", None, use_vc=True), "plant": flat("pl", (0.62, 0.62, 0.60))}
sc = bpy.context.scene
for o in list(sc.objects):
    if o.type == "MESH" and o.data.materials:
        base = o.data.materials[0].name.split(".")[0]
        if base in mats:
            o.data.materials[0] = mats[base]

meta = json.load(open(os.path.join(a.build, f"{a.lod}.json")))
crown = bpy.data.meshes.new("crown")
import bmesh
bm = bmesh.new(); bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1); bm.to_mesh(crown); bm.free()
crown.materials.append(flat("leaf", (0.12, 0.27, 0.09), 0.9))
for t in meta["tiles"]:
    for x, y, s in t.get("trees", []):
        o = bpy.data.objects.new("tree", crown); sc.collection.objects.link(o)
        r = 4.2 * s; o.scale = (r, r, r * 0.85); o.location = (x, y, r * 1.25)

cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
tgt = Vector((a.at[0], a.at[1], 0)); cam.location = tgt + Vector(a.off); cam.data.lens = a.lens
cam.rotation_euler = (tgt - cam.location).to_track_quat("-Z", "Y").to_euler(); cam.data.clip_end = 1e5
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN")); sun.data.energy = 4.2; sun.data.angle = 0.02
sun.data.color = (1.0, 0.93, 0.82); sun.rotation_euler = (math.radians(52), math.radians(12), math.radians(140)); sc.collection.objects.link(sun)
w = bpy.data.worlds.new("w"); w.use_nodes = True; bg = w.node_tree.nodes["Background"]
bg.inputs[0].default_value = (0.55, 0.68, 0.86, 1); bg.inputs[1].default_value = 1.1; sc.world = w
sc.render.engine = "CYCLES"; sc.cycles.samples = 32; sc.cycles.use_denoising = True
sc.view_settings.view_transform = "AgX"; sc.view_settings.look = "AgX - Medium High Contrast"
sc.render.resolution_x, sc.render.resolution_y = 1200, 800; sc.render.filepath = a.out
bpy.ops.render.render(write_still=True)
