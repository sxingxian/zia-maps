"""Render built (uncompressed) tiles of one level from above at an angle, to eyeball the geometry.

usage: python tests/render_check.py BUILD_DIR LOD OUT.png
"""
import glob, math, sys
import bpy

d, lod, out = sys.argv[1:4]
bpy.ops.wm.read_factory_settings(use_empty=True)
for f in sorted(glob.glob(f"{d}/tiles/{lod}_*.glb")):
    bpy.ops.import_scene.gltf(filepath=f)
sc = bpy.context.scene
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
sc.collection.objects.link(cam)
sc.camera = cam
r = {"street": 1400, "area": 2200, "island": 3000}[lod]
cam.location = (r * 0.55, -r * 0.75, r * 0.7)
cam.rotation_euler = (math.radians(55), 0, math.radians(36))
cam.data.clip_end = 1e5
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
sun.data.energy = 3
sun.rotation_euler = (math.radians(40), math.radians(20), math.radians(30))
sc.collection.objects.link(sun)
w = bpy.data.worlds.new("w"); w.color = (0.55, 0.62, 0.72); sc.world = w
sc.render.engine = "CYCLES"; sc.cycles.samples = 12; sc.cycles.use_denoising = False
sc.render.resolution_x, sc.render.resolution_y = 900, 600
sc.render.filepath = out
bpy.ops.render.render(write_still=True)
