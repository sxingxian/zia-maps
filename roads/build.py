"""Builds the roads and place names of an area, ready to be a release:

    python roads/build.py SG area.osm.pbf --version 2026.12.25-1 -o out

The roads are tiles of the Valhalla route finder, which runs on the phone (level 0: 4 degrees, 1: 1 degree, 2: a
quarter). Valhalla opens them gzipped, so they stay that way on the phone. The names are for finding a place without
asking a server: one file for each quarter degree (names.py).

All files lie end to end in <code>_N.pack, as the map's do (pipeline/package.py): the manifest gives offset, length
and SHA-256 of each, and the server fetches it with a Range request.
"""
import argparse
import base64
import datetime
import gzip
import hashlib
import json
import os
import pathlib
import re
import sqlite3
import subprocess
import sys

import valhalla
from valhalla.config import get_config

import osmium
from osmium.filter import KeyFilter
from osmium.osm import mutable

from names import names, only_chinese

BIN = pathlib.Path(valhalla.__file__).parent / "bin"
FAR = 10**12  # numbers no real thing on the map has
PACK_BYTES = 1_900_000_000  # GitHub release files must be under 2 GiB


def tile_file(code, path):
    """2/000/526/735.gph -> sg_roads_2_526735.gph.gz"""
    level, *digits = path.with_suffix("").parts
    return f"{code}_roads_{level}_{int(''.join(digits))}.gph.gz"


def as_said(t):
    """The tags of a road as they are shown and said: 忠孝東路 -> 忠孝東路 Zhongxiao East Road, as on the street signs, as a
    road has one name there; and a sign written lane by lane, "none|none|4", without the lanes: "4"."""
    out = dict(t)
    name, english = t.get("name", ""), t.get("name:en", "")
    if english and only_chinese(name):
        out["name"] = f"{name} {english}"
    for k, v in t.items():
        if k.startswith("destination") and "|" in v:
            out[k] = ";".join(dict.fromkeys(x for x in re.split(r"\s*[|;]\s*", v) if x not in ("", "none")))
            if not out[k]:
                del out[k]
    return out


def said_names(pbf, out):
    with osmium.SimpleWriter(str(out), overwrite=True) as w:
        for o in osmium.FileProcessor(str(pbf)).with_filter(KeyFilter("highway")).handler_for_filtered(w):
            t = dict(o.tags)
            said = as_said(t)
            w.add(o if said == t else o.replace(tags=said))


def border(area, out):
    """The box as a country of its own: a border that leaves the box is not whole in the cut map data, Kaohsiung's for one,
    and where the route finder knows no country it takes people to drive on the left."""
    w, s, e, n = area["box"]
    tags = {"type": "boundary", "boundary": "administrative", "admin_level": "2", "name": area["name"]}
    with osmium.SimpleWriter(str(out), overwrite=True) as f:
        for i, xy in enumerate([(w, s), (e, s), (e, n), (w, n)], FAR):
            f.add_node(mutable.Node(id=i, version=1, location=xy))
        f.add_way(mutable.Way(id=FAR, version=1, nodes=[*range(FAR, FAR + 4), FAR], tags={k: tags[k] for k in ("boundary", "admin_level")}))
        f.add_relation(mutable.Relation(id=FAR, version=1, members=[("w", FAR, "outer")], tags=tags))


def build_tiles(pbf, work, area):
    config = get_config(tile_extract="", tile_dir=str(work / "tiles"), verbose=False)
    m = config["mjolnir"]
    m["admin"] = str(work / "admins.sqlite")  # which side people drive on
    m["include_bicycle"] = False
    m["timezone"] = ""
    (work / "valhalla.json").write_text(json.dumps(config))
    borders = [pbf]
    if not area.get("mixed"):
        border(area, work / "border.osm.pbf")
        borders.append(work / "border.osm.pbf")
    for tool, files in (("valhalla_build_admins", borders), ("valhalla_build_tiles", [pbf])):
        if tool == "valhalla_build_tiles":
            # A country's languages would put every road's name in each of them into what is shown and said
            with sqlite3.connect(m["admin"]) as db:
                db.execute("update admins set default_language = null, supported_languages = null")
                if not area.get("mixed"):  # its own list misses countries, such as Brunei
                    db.execute("update admins set drive_on_right = ?", (int(area.get("right", False)),))
        run = subprocess.run([BIN / tool, "-c", work / "valhalla.json", *files], capture_output=True, text=True)
        if run.returncode:
            sys.exit(f"{tool} failed:\n{(run.stdout + run.stderr)[-4000:]}")


def inside(path, box):
    """Is this tile in the box? An extract has loose ends of roads far outside it."""
    level, *digits = path.with_suffix("").parts
    size = (4, 1, .25)[int(level)]
    row, col = divmod(int("".join(digits)), int(360 / size))
    w, s, e, n = box
    x, y = col * size - 180, row * size - 90
    return x < e and x + size > w and y < n and y + size > s


def check(work, area):
    """Drives across the area, so that a broken build is never published. Returns the km of the first drive."""
    actor, all_km = valhalla.Actor(str(work / "valhalla.json")), []
    for a, b, least, most in area["check"]:
        leg = actor.route({"locations": [{"lon": x, "lat": y} for x, y in (a, b)], "costing": "auto", "units": "kilometers"})["trip"]["legs"][0]
        km = leg["summary"]["length"]
        if not least <= km <= most:
            sys.exit(f"the drive across {area['name']} is {km} km: nothing is published")
        edges = actor.trace_attributes({"encoded_polyline": leg["shape"], "costing": "auto", "shape_match": "edge_walk",
                                        "filters": {"attributes": ["edge.drive_on_right"], "action": "include"}})["edges"]
        if {e["drive_on_right"] for e in edges} != {area.get("right", False)}:
            with sqlite3.connect(work / "admins.sqlite") as db:
                known = db.execute("select admin_level, name, name_en, drive_on_right from admins").fetchall()
            sys.exit(f"the drive of {km} km in {area['name']} is on the wrong side of the road: nothing is published. Known: {known}")
        all_km.append(km)
    return all_km[0]


def pack(code, files, out, limit=PACK_BYTES):
    """files: [(name, bytes)]. Returns the manifest's list of packs and of archives."""
    packs, archives, f = [], [], None
    for name, data in files:
        if f is None or packs[-1]["bytes"] + len(data) > limit:
            if f:
                f.close()
            packs.append({"file": f"{code}_{len(packs) + 1}.pack", "bytes": 0})
            f = open(out / packs[-1]["file"], "wb")
        archives.append({"file": name, "pack": packs[-1]["file"], "offset": packs[-1]["bytes"], "bytes": len(data),
                         "sha256": hashlib.sha256(data).hexdigest()})
        f.write(data)
        packs[-1]["bytes"] += len(data)
    if f:
        f.close()
    return packs, archives


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("code")
    ap.add_argument("pbf")
    ap.add_argument("--version", required=True)
    ap.add_argument("-o", "--out", required=True, type=pathlib.Path)
    ap.add_argument("--work", type=pathlib.Path, default=pathlib.Path("work/roads"))
    a = ap.parse_args()
    area = json.loads((pathlib.Path(__file__).parent / "areas.json").read_text())[a.code]
    a.out.mkdir(parents=True, exist_ok=True)
    (a.work / "tiles").mkdir(parents=True, exist_ok=True)
    code = a.code.lower()

    said_names(a.pbf, a.work / "both.osm.pbf")
    build_tiles(a.work / "both.osm.pbf", a.work, area)
    root = a.work / "tiles"
    for p in root.rglob("*.gph"):
        if not inside(p.relative_to(root), area["box"]):
            p.unlink()
    km = check(a.work, area)
    zipped = lambda b: gzip.compress(b, 9, mtime=0)  # the same roads give the same file, so phones keep it
    files = [(tile_file(code, p.relative_to(root)), zipped(p.read_bytes())) for p in sorted(root.rglob("*.gph"))]
    found = names(a.pbf, area["box"])
    files += [(f"{code}_names_{cell}.json.gz", zipped(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()))
              for cell, rows in sorted(found.items())]
    packs, archives = pack(code, files, a.out)
    manifest = {
        "format": 1, "kind": "roads", "country": a.code, "name": area["name"], "version": a.version,
        "built": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "engine": f"valhalla {valhalla.__version__}", "box": area["box"],
        "attribution": "© OpenStreetMap contributors (ODbL)",
        "bytes": sum(x["bytes"] for x in archives), "packs": packs, "archives": archives,
    }
    body = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode()
    (a.out / "manifest.json").write_bytes(body)
    if key := os.environ.get("ZIA_MAP_SIGNING_KEY"):  # as the map's manifest, see pipeline/package.py
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        sig = load_pem_private_key(key.encode(), password=None).sign(body)
        (a.out / "manifest.sig").write_text(base64.b64encode(sig).decode())
    print(f"{a.code}: {len(files)} files, {manifest['bytes'] / 1e6:.1f} MB, of it names {sum(len(b) for n, b in files if '_names_' in n) / 1e6:.1f} MB, {sum(map(len, found.values()))} places (streets with numbers: {sum(r[1] == 'n' for rows in found.values() for r in rows)}, their numbers {sum(r[6].count(';') + 1 for rows in found.values() for r in rows if r[1] == 'n')}, of them with a district {sum(r[1] == 'n' and bool(r[2]) for rows in found.values() for r in rows)}), a drive of {km:.0f} km")


if __name__ == "__main__":
    main()
