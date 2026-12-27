"""Turn extracted features into glTF tiles for each zoom level, with Blender (bpy).

usage: python pipeline/build.py features.json.gz -o out/ [--lods island,area,street]

Lighting is not baked: the phone lights the tiles live from the real sun and moon.
Output: out/tiles/<lod>_<i>_<j>.glb and out/<lod>.json (tile list, tree positions).
Then run pipeline/compress.mjs: the bpy wheel has no Draco library.
"""
import argparse, gzip, hashlib, json, logging, math, os, random, resource, time

import bpy
import numpy as np
import shapely
from shapely.geometry import Point, Polygon, box

import landmarks
from buildings import WALL_MATS, add_building
from geo import LODS, MAJOR, ROADS, level_rank
from mesh import MeshBuf
from stops import inside

# Material names are the contract with the app, which restyles each one (and draws windows on wall_*).
# Base colours here are for previews; buildings take their colour from COLOR_0.
GROUND = {"land": (0.93, 0.92, 0.89), "green": (0.62, 0.78, 0.55), "water": (0.55, 0.75, 0.86),
          "road": (0.80, 0.80, 0.82), "road_major": (0.98, 0.86, 0.62)}
MATERIALS = [*GROUND, *WALL_MATS, "wall_dark", "roof", "roof_pitched", "plant", "lamp"]
# Ground layers sit a little apart so they don't flicker; coarser levels need bigger gaps.
LAYER_Z = {"land": 0.0, "green": 0.04, "water": 0.06, "road": 0.10, "road_major": 0.14}
Z_SCALE = {"street": 1, "area": 3, "island": 20}
STREET_TREE_ROADS = {"primary", "secondary", "tertiary", "residential", "unclassified", "living_street",
                     "primary_link", "secondary_link", "tertiary_link"}


def polygons(rings_list):
    return [Polygon(r[0], r[1:]) for r in rings_list]


def material(name):
    m = bpy.data.materials.get(name)
    if m:
        return m
    m = bpy.data.materials.new(name)
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*GROUND.get(name, (1, 1, 1)), 1)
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
        rgba = np.ones((len(buf.c), 4), dtype=np.float32)
        rgba[:, :3] = np.asarray(buf.c, dtype=np.float32)
        col.data.foreach_set("color_srgb", rgba.ravel())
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
    whole, special = landmarks.sort_out([({k: v for k, v in rec.items() if k != "g"}, Polygon(rec["g"][0], rec["g"][1:]))
                                         for rec in feat["buildings"]], polygons(feat.get("wheels", [])))
    for rec, p in whole:
        if rec["h"] < cfg["min_height"] or p.area < cfg["min_footprint"]:
            continue
        if lod == "island":  # far away: towers as plain footprints, no courtyards
            p = Polygon(p.exterior)
        p = valid(p.simplify(tol, preserve_topology=True))
        if p is None or p.area < 4:
            continue
        b.append((rec, shapely.orient_polygons(p)))
    keep = lambda g: g.area >= cfg["min_area"]

    def simp(ps):
        # OSM often stacks areas (a wood inside a park, two lakes sharing a shore). Merge them:
        # overlapping faces at one height flicker on the phone.
        merged = as_polys(shapely.union_all([p.buffer(0) for p in ps])) if ps else []
        return [shapely.orient_polygons(p.simplify(tol, preserve_topology=True)) for p in merged if keep(p)]

    roads = [(c, layer, shapely.LineString(l)) for c, layer, l in feat["roads"]
             if level_rank(ROADS[c][1]) <= rank and len(l) >= 2]
    greens = [(g["w"], Polygon(g["g"][0], g["g"][1:])) for g in feat["green"]]
    return {
        "buildings": no_shared_roofs(b),
        "special": special,
        "land": simp(polygons(feat["land"])),
        "green": simp([p for _, p in greens]),
        "wooded": simp([p for w, p in greens if w]) if lod == "street" else [],
        "water": simp(polygons(feat["water"])),
        "roads": roads,
    }


def no_shared_roofs(buildings):
    """Cut away the part of a building that overlaps another with the same top and bottom.

    Duplicate or overlapping outlines are common in OSM; their roofs would sit in the same plane
    and flicker. Taller buildings win; different heights may overlap (a podium and its tower).
    """
    order = sorted(range(len(buildings)), key=lambda i: -buildings[i][0]["h"])
    tree = shapely.STRtree([p for _, p in buildings])
    kept, out = set(), []
    for i in order:
        rec, p = buildings[i]
        same = [buildings[j][1] for j in tree.query(p, predicate="intersects")
                if j in kept and abs(buildings[j][0]["h"] - rec["h"]) < 0.5 and not rec.get("u")]
        if same:
            rest = p.difference(shapely.union_all(same))
            if rest.area < 1:
                continue
            for q in as_polys(rest):
                if q.area >= 4:
                    out.append((rec, shapely.orient_polygons(q)))
        else:
            out.append((rec, p))
        kept.add(i)
    return out


def valid(p):
    """OSM has self-crossing outlines; GEOS refuses to union them. Fix, keep the biggest piece."""
    if p.is_empty:
        return None
    if not p.is_valid:
        p = max(as_polys(shapely.make_valid(p)), key=lambda q: q.area, default=None)
    return p if p is not None and not p.is_empty and p.geom_type == "Polygon" else None


def as_polys(g):
    if g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g]
    return [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon"]


def tile_trees(d, tb, i, j, nodes, bldg_union, road_union):
    """Tree instances for one street tile: mapped trees, woods and parks, and street trees. [x, y, scale]."""
    rnd = random.Random(i * 92821 ^ j * 68917)
    out = [[x, y, round(rnd.uniform(0.8, 1.25), 2)] for x, y in nodes]
    for idx in d["_wtree"].query(tb):
        for p in as_polys(d["wooded"][idx].intersection(tb)):
            x0, y0, x1, y1 = p.bounds
            n = min(3000, int(p.area / 90))
            for _ in range(n * 2):
                if n <= 0:
                    break
                pt = Point(rnd.uniform(x0, x1), rnd.uniform(y0, y1))
                if p.contains(pt) and not bldg_union.contains(pt):
                    out.append([round(pt.x, 1), round(pt.y, 1), round(rnd.uniform(0.8, 1.3), 2)])
                    n -= 1
    for idx in d["_rtree"].query(tb):
        c, layer, l = d["roads"][idx]
        if c not in STREET_TREE_ROADS or layer > 0:
            continue
        off = ROADS[c][0] / 2 + 2.5
        for side in (-1, 1):
            try:
                edge = l.offset_curve(side * off)
            except Exception:
                continue
            for k in range(int(edge.length // 14)):
                pt = edge.interpolate(7 + k * 14)
                if tb.contains(pt) and not bldg_union.contains(pt) and not road_union.contains(pt):
                    out.append([round(pt.x, 1), round(pt.y, 1), round(rnd.uniform(0.75, 1.1), 2)])
    return out


def build_lod(feat, lod, out_dir):
    cfg = LODS[lod]
    T = cfg["tile"]
    zs = Z_SCALE[lod]
    d = prepare(feat, lod)
    x0, y0, x1, y1 = feat.get("tiles_m") or feat["bbox_m"]  # a region builds only its own tiles
    bpts = shapely.STRtree([p.representative_point() for _, p in d["buildings"]])
    ground = {k: shapely.STRtree(d[k]) for k in ("land", "green", "water")}
    d["_rtree"] = rtree = shapely.STRtree([l for _, _, l in d["roads"]])
    d["_wtree"] = shapely.STRtree(d["wooded"])
    nodes = np.asarray(feat["trees"], dtype=np.float64).reshape(-1, 2)

    tiles = []
    for i in range(math.floor(x0 / T), math.ceil(x1 / T)):
        for j in range(math.floor(y0 / T), math.ceil(y1 / T)):
            try:
                entry = build_tile(d, lod, cfg, zs, T, i, j, bpts, ground, rtree, nodes, out_dir)
            except Exception as e:
                raise RuntimeError(f"{lod} tile {i},{j} failed") from e
            if entry:
                here = inside(feat[HOLDS[lod]], i, j, T) if lod in HOLDS else []
                tiles.append({**entry, **({HOLDS[lod]: here} if here else {})})
    json.dump({"lod": lod, "tile": T, "block": cfg["block"], "tiles": tiles},
              open(os.path.join(out_dir, f"{lod}.json"), "w"), separators=(",", ":"))
    return tiles


HOLDS = {"area": "stations", "street": "stops"}  # the signs a tile of each level brings


def build_tile(d, lod, cfg, zs, T, i, j, bpts, ground, rtree, nodes, out_dir):
    tb = box(i * T, j * T, (i + 1) * T, (j + 1) * T)
    bi = bpts.query(tb, predicate="contains")
    if lod == "street" and len(bi) < cfg["urban_min_buildings"]:
        return None  # countryside: the app stays at the Area level here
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
    unions = {}
    for k, polys in groups.items():
        if polys:
            unions[k] = u = shapely.union_all(polys).intersection(tb)
            for p in as_polys(u):
                bufs[k].add_poly(shapely.orient_polygons(p), LAYER_Z[k] * zs)
    for idx in bi:
        rec, p = d["buildings"][idx]
        add_building(bufs, rec, p, lod)
    for kind, c, shape in d["special"]:
        if i * T <= c.x < (i + 1) * T and j * T <= c.y < (j + 1) * T:
            landmarks.DRAW[kind](bufs, *shape, far=lod != "street")
    name = f"{lod}_{i}_{j}.glb"
    info = export_tile(bufs, os.path.join(out_dir, "tiles", name))
    if not info:
        return None
    entry = {"file": name, "i": i, "j": j, "x": i * T, "y": j * T, "size": T, **info}
    if lod == "street":
        inside = nodes[(nodes[:, 0] >= i * T) & (nodes[:, 0] < (i + 1) * T) & (nodes[:, 1] >= j * T) & (nodes[:, 1] < (j + 1) * T)]
        bu = shapely.union_all([d["buildings"][k][1] for k in bi]) if len(bi) else Polygon()
        ru = shapely.union_all(list(unions.values())) if unions else Polygon()
        shapely.prepare(bu)
        shapely.prepare(ru)
        t = tile_trees(d, tb, i, j, inside.round(1).tolist(), bu, ru)
        if t:
            entry["trees"] = t
    return entry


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
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6  # KB -> GB
        print(f"{lod}: {len(tiles)} tiles, {sum(x['bytes'] for x in tiles) / 1e6:.1f} MB, {time.time() - t:.0f}s, peak {peak:.1f} GB", flush=True)


if __name__ == "__main__":
    main()
