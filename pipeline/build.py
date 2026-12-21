"""Turn extracted features into glTF tiles for each zoom level, with Blender (bpy).

usage: python pipeline/build.py features.json.gz -o out/ [--lods island,area,street]

Lighting is not baked: the phone lights the tiles live from the real sun and moon.
Output: out/tiles/<lod>_<i>_<j>.glb and out/<lod>.json (tile list, tree positions).
Then run pipeline/compress.mjs: the bpy wheel has no Draco library.
"""
import argparse, gzip, hashlib, json, math, os, random, time

import logging

import bpy
import mapbox_earcut as earcut
import numpy as np
import shapely
from shapely.geometry import Polygon, box

from geo import LODS, MAJOR, ROADS, level_rank

# Homelight palette (linear-ish sRGB). The app may restyle by material name.
MATERIALS = {
    "land": (0.93, 0.92, 0.89), "green": (0.62, 0.78, 0.55), "water": (0.55, 0.75, 0.86),
    "road": (0.80, 0.80, 0.82), "road_major": (0.98, 0.86, 0.62),
    "building": (0.96, 0.95, 0.93), "building_tall": (0.90, 0.92, 0.95),
}
TALL = 40  # metres: towers get their own material so the app can tint them
# Ground layers sit a little apart so they don't flicker; coarser levels need bigger gaps.
LAYER_Z = {"land": 0.0, "green": 0.04, "water": 0.06, "road": 0.10, "road_major": 0.14}
Z_SCALE = {"street": 1, "area": 3, "island": 20}


def polygons(rings_list):
    return [Polygon(r[0], r[1:]) for r in rings_list]


class MeshBuf:
    """Vertices, triangles and vertex colours for one material in one tile."""

    def __init__(self):
        self.v, self.f, self.c = [], [], []

    def add_poly(self, poly, z, tint=1.0):
        rings = [poly.exterior, *poly.interiors]
        pts = [np.asarray(r.coords[:-1], dtype=np.float64) for r in rings]
        pts = [p for p in pts if len(p) >= 3]
        if not pts:
            return
        flat = np.concatenate(pts)
        ends = np.cumsum([len(p) for p in pts]).astype(np.uint32)
        tri = earcut.triangulate_float64(flat, ends)
        if len(tri) == 0:
            return
        t = tri.reshape(-1, 3)
        # Earcut doesn't promise a winding: turn every triangle to face up, or the phone
        # (which draws front faces only) would show holes where a roof or lake should be.
        a, b, c = flat[t[:, 0]], flat[t[:, 1]], flat[t[:, 2]]
        down = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]) < 0
        t[down] = t[down][:, ::-1]
        base = len(self.v)
        self.v.extend((float(x), float(y), z) for x, y in flat)
        self.c.extend([tint] * len(flat))
        self.f.extend(map(tuple, (t + base).tolist()))

    def add_walls(self, poly, h, tint):
        # Exterior is counter-clockwise and holes clockwise (orient_polygons), so walls face outward.
        for ring in [poly.exterior, *poly.interiors]:
            c = ring.coords
            for (x0, y0), (x1, y1) in zip(c[:-1], c[1:]):
                b = len(self.v)
                self.v.extend([(x0, y0, 0.0), (x1, y1, 0.0), (x1, y1, h), (x0, y0, h)])
                self.c.extend([tint * 0.9] * 4)
                self.f.append((b, b + 1, b + 2, b + 3))

    def empty(self):
        return not self.f


def material(name):
    m = bpy.data.materials.get(name)
    if m:
        return m
    m = bpy.data.materials.new(name)
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*MATERIALS[name], 1)
    bsdf.inputs["Roughness"].default_value = 0.1 if name == "water" else 0.85
    return m


def export_tile(bufs, path):
    objs = []
    for name, buf in bufs.items():
        if buf.empty():
            continue
        me = bpy.data.meshes.new(name)
        me.from_pydata(buf.v, [], buf.f)
        col = me.color_attributes.new("Col", "BYTE_COLOR", "POINT")
        rgba = np.repeat(np.asarray(buf.c, dtype=np.float32), 4).reshape(-1, 4)
        rgba[:, 3] = 1
        col.data.foreach_set("color", rgba.ravel())
        me.validate(clean_customdata=False)
        me.materials.append(material(name))
        ob = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(ob)
        objs.append(ob)
    if not objs:
        return None
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.ops.export_scene.gltf(
        filepath=path, use_selection=True, export_format="GLB", export_yup=True,
        export_vertex_color="ACTIVE", export_lights=False, export_cameras=False, export_apply=False)
    for o in objs:
        me = o.data
        bpy.data.objects.remove(o)
        bpy.data.meshes.remove(me)
    data = open(path, "rb").read()
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def prepare(feat, lod):
    """Filter and simplify features for one zoom level."""
    cfg, rank = LODS[lod], level_rank(lod)
    tol = cfg["simplify"]
    b = []
    for h, _kind, rg in feat["buildings"]:
        p = Polygon(rg[0], rg[1:])
        if h < cfg["min_height"] or p.area < cfg["min_footprint"]:
            continue
        if lod == "island":  # far away: towers as plain footprints, no courtyards
            p = Polygon(p.exterior)
        p = p.simplify(tol, preserve_topology=True)
        if p.is_empty or p.geom_type != "Polygon" or p.area < 4:
            continue
        b.append((shapely.orient_polygons(p), h))
    keep = lambda g: g.area >= cfg["min_area"]

    def simp(ps):
        # OSM often stacks areas (a wood inside a park, two lakes sharing a shore). Merge them:
        # overlapping faces at one height flicker on the phone.
        merged = as_polys(shapely.union_all([p.buffer(0) for p in ps])) if ps else []
        return [shapely.orient_polygons(p.simplify(tol, preserve_topology=True)) for p in merged if keep(p)]

    roads = [(c, layer, shapely.LineString(l)) for c, layer, l in feat["roads"]
             if level_rank(ROADS[c][1]) <= rank and len(l) >= 2]
    return {
        "buildings": no_shared_roofs(b),
        "land": simp(polygons(feat["land"])),
        "green": simp(polygons(feat["green"])),
        "water": simp(polygons(feat["water"])),
        "roads": roads,
    }


def no_shared_roofs(buildings):
    """Cut away the part of a building that overlaps another of the same height.

    Duplicate or overlapping outlines are common in OSM; their roofs would sit in the same plane
    and flicker. Taller buildings win; buildings of different heights may overlap (a podium and its tower).
    """
    order = sorted(range(len(buildings)), key=lambda i: -buildings[i][1])
    tree = shapely.STRtree([p for p, _ in buildings])
    kept, out = set(), []
    for i in order:
        p, h = buildings[i]
        same = [buildings[j][0] for j in tree.query(p, predicate="intersects")
                if j in kept and abs(buildings[j][1] - h) < 0.5]
        if same:
            rest = p.difference(shapely.union_all(same))
            if rest.area < 1:
                continue
            for q in as_polys(rest):
                if q.area >= 4:
                    out.append((shapely.orient_polygons(q), h))
        else:
            out.append((p, h))
        kept.add(i)
    return out


def as_polys(g):
    if g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g]
    return [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon"]


def build_lod(feat, lod, out_dir):
    cfg = LODS[lod]
    T = cfg["tile"]
    zs = Z_SCALE[lod]
    d = prepare(feat, lod)
    x0, y0, x1, y1 = feat["bbox_m"]
    bpts = shapely.STRtree([p.representative_point() for p, _ in d["buildings"]])
    ground = {k: shapely.STRtree(d[k]) for k in ("land", "green", "water")}
    rtree = shapely.STRtree([l for _, _, l in d["roads"]])
    trees = np.asarray(feat["trees"], dtype=np.float64).reshape(-1, 2)

    tiles = []
    for i in range(math.floor(x0 / T), math.ceil(x1 / T)):
        for j in range(math.floor(y0 / T), math.ceil(y1 / T)):
            tb = box(i * T, j * T, (i + 1) * T, (j + 1) * T)
            bi = bpts.query(tb, predicate="contains")
            if lod == "street" and len(bi) < cfg["urban_min_buildings"]:
                continue  # countryside: the app stays at the Area level here
            bufs = {k: MeshBuf() for k in MATERIALS}
            for k in ("land", "green", "water"):
                for idx in ground[k].query(tb):
                    for p in as_polys(d[k][idx].intersection(tb)):
                        bufs[k].add_poly(shapely.orient_polygons(p), LAYER_Z[k] * zs)
            groups = {"road": [], "road_major": []}
            for idx in rtree.query(tb):
                c, layer, l = d["roads"][idx]
                w = ROADS[c][0] * (1.6 if lod == "island" else 1)  # wider far away so they stay visible
                groups["road_major" if c in MAJOR else "road"].append(l.buffer(w / 2, cap_style="flat", join_style="round", quad_segs=2))
            for k, polys in groups.items():
                if polys:
                    u = shapely.union_all(polys).intersection(tb)
                    for p in as_polys(u):
                        bufs[k].add_poly(shapely.orient_polygons(p), LAYER_Z[k] * zs)
            for idx in bi:
                p, h = d["buildings"][idx]
                rnd = random.Random(int(p.centroid.x * 7 + p.centroid.y * 13))
                tint = rnd.uniform(0.86, 1.04)
                k = "building_tall" if h >= TALL else "building"
                bufs[k].add_poly(p, h, tint)
                bufs[k].add_walls(p, h, tint)
            name = f"{lod}_{i}_{j}.glb"
            info = export_tile(bufs, os.path.join(out_dir, "tiles", name))
            if not info:
                continue
            entry = {"file": name, "i": i, "j": j, "x": i * T, "y": j * T, "size": T, **info}
            if lod == "street" and len(trees):
                m = (trees[:, 0] >= i * T) & (trees[:, 0] < (i + 1) * T) & (trees[:, 1] >= j * T) & (trees[:, 1] < (j + 1) * T)
                if m.any():
                    entry["trees"] = trees[m].round(1).tolist()
            tiles.append(entry)
    json.dump({"lod": lod, "tile": T, "block": cfg["block"], "tiles": tiles},
              open(os.path.join(out_dir, f"{lod}.json"), "w"), separators=(",", ":"))
    return tiles


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("features")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--lods", default="island,area,street")
    a = ap.parse_args()
    os.makedirs(os.path.join(a.out, "tiles"), exist_ok=True)
    feat = json.load(gzip.open(a.features, "rt"))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    logging.disable(logging.INFO)  # the glTF exporter logs several lines per tile
    for lod in a.lods.split(","):
        t = time.time()
        tiles = build_lod(feat, lod, a.out)
        print(f"{lod}: {len(tiles)} tiles, {sum(x['bytes'] for x in tiles) / 1e6:.1f} MB, {time.time() - t:.0f}s", flush=True)


if __name__ == "__main__":
    main()
