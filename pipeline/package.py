"""Bundle tiles into download archives and write the signed manifest.

usage: python pipeline/package.py out/ [part2/ ...] --code SG --name Singapore --version 2026.12.21-1 -o release/

Several build dirs (one per region) are merged into one pack. A tile appears in exactly one.

Tiles are grouped into square blocks and each block is one uncompressed zip (the glb tiles are
already Draco-compressed), so the phone fetches a neighbourhood in one request. Blocks are cut by
size, not by a fixed grid: each level starts from 256x256-tile squares, and a square over
TARGET_BYTES splits into four until it fits (or is one tile). The countryside stays in a few big,
light blocks; a city becomes many phone-sized ones. Each zip carries index.json: its tiles
(position, size, SHA-256) and street trees. The manifest lists only the archives, so it stays small.

The archives are not release files of their own: Indonesia alone has thousands, and GitHub allows
1,000 files per release and 1,000 API requests an hour per repo. They are laid end to end in a few
pack files (<cc>_N.pack, under PACK_BYTES each; GitHub's limit is 2 GiB a file). The manifest gives
each archive's pack, offset and length, and the server fetches it with an HTTP Range request.
A release is manifest.json, manifest.sig and the packs.

If ZIA_MAP_SIGNING_KEY (an Ed25519 private key, PEM) is set, manifest.json is signed into
manifest.sig (base64). The app checks it with the public key in keys/manifest-public.pem,
then checks every archive and tile against its SHA-256 in the manifest.

The 2D map (flat.py), where there is one, lies in the same packs. Its archives have a list of their own, `flat`, which apps from
before it do not read. Its tiles are the web's (zoom, column, row from the north), so its blocks count tiles of the level's first
zoom. They come uncompressed, so their zips are not.

With --onto manifest.json only the 2D map is packed, into files of its own, and added to that manifest of a pack that is already out:
the version and all of the 3D map stay as they are.
"""
import argparse, base64, datetime, hashlib, json, os, zipfile
from collections import defaultdict

from geo import FLAT, LODS

ATTRIBUTION = "© OpenStreetMap contributors (ODbL)"
# The Singapore Open Data Licence asks for this notice: which data, the day it was fetched, and a link
DETAIL = {"SG": "Contains information from LTA Lane Marking, LTA Kerb Line, LTA Bus Stop, LTA Traffic Signal Aspect, URA Master Plan 2019 Land Use, HDB Property Information and HDB Car Parks Outlines accessed on {day} from data.gov.sg, "
                "which is made available under the terms of the Singapore Open Data Licence version 1.0 (https://data.gov.sg/open-data-licence)"}
PACK_BYTES = 1_900_000_000  # GitHub release files must be under 2 GiB
TOP = 256  # tiles across the biggest block
FLAT_BYTES = 2_500_000  # the same for the 2D map, for slow phones on slow lines
TARGET_BYTES = 8_000_000  # a neighbourhood: quick on mobile data, so zooming in to a new place waits seconds


def blocks(tiles, target=TARGET_BYTES, top=TOP):
    """Split each level's tiles into square blocks of at most `target` bytes.
    Returns [(size, bi, bj, tiles)]: the block covers tiles i in [bi*size, (bi+1)*size)."""
    out, todo = [], {}
    for t in tiles:
        todo.setdefault((t["i"] // top, t["j"] // top), []).append(t)
    stack = [(top, bi, bj, g) for (bi, bj), g in todo.items()]
    while stack:
        size, bi, bj, group = stack.pop()
        if size == 1 or sum(t["bytes"] for t in group) <= target:
            out.append((size, bi, bj, group))
            continue
        half, kids = size // 2, {}
        for t in group:
            kids.setdefault((t["i"] // half, t["j"] // half), []).append(t)
        stack += [(half, ci, cj, g) for (ci, cj), g in kids.items()]
    return sorted(out, key=lambda b: (-b[0], b[1], b[2]))


def put(z, name, data):
    """Without the time of day: the same tiles give the same file, so phones keep it."""
    z.writestr(zipfile.ZipInfo(name), data, z.compression)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("build", nargs="+")
    ap.add_argument("--code", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--features", help="features.json.gz, for the origin")
    ap.add_argument("--origin", nargs=2, type=float, help="the country's origin, instead of --features")
    ap.add_argument("--onto", help="add the 2D map to this manifest")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--target", type=int, default=TARGET_BYTES, help="largest block in bytes (tests)")
    ap.add_argument("--pack-bytes", type=int, default=PACK_BYTES, help="largest pack file (tests)")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    code = a.code.lower()

    origin = a.origin
    if a.features and not origin:
        import gzip
        origin = json.load(gzip.open(a.features, "rt"))["origin"]

    tiles, where = defaultdict(list), {}
    for d in a.build:
        for lod in (*LODS, *FLAT):
            p = os.path.join(d, f"{lod}.json")
            if os.path.exists(p):
                tiles[lod] += []  # the level built, even if it has no tiles here
                for t in json.load(open(p))["tiles"]:
                    assert t["file"] not in where, f"{t['file']} built twice"
                    where[t["file"]] = d
                    # Keep each entry as its JSON text plus what blocking needs: Japan's tiles as
                    # Python dicts (street trees are lists of floats) ran the runner out of memory.
                    tiles[lod].append({"i": t["i"], "j": t["j"], "bytes": t["bytes"], "file": t["file"],
                                       "raw": json.dumps(t, separators=(",", ":"))})
    missing = [lod for lod in LODS if lod not in tiles]
    old = json.load(open(a.onto)) if a.onto else None
    if old:
        assert (old["format"], old["country"], old["version"]) == (4, a.code.upper(), a.version), "the manifest is of another pack"
        if not any(lod in tiles for lod in FLAT) or len(missing) < len(LODS):
            raise SystemExit("only a 2D map can be added")
    elif missing:  # a half-built pack must never be published
        raise SystemExit(f"no {', '.join(missing)} tiles: that level did not build")
    if any(lod in tiles for lod in FLAT) and not all(tiles.get(lod) for lod in FLAT):
        raise SystemExit("the 2D map is only half there")
    lods, archives, flat, packs = {}, [], [], []
    first = 1 + max((int(pk["file"][len(code) + 1:-5]) for pk in old["packs"]), default=0) if old else 1
    tmp = os.path.join(a.out, "archive.tmp")
    out = None
    for lod in (lod for lod in (*LODS, *FLAT) if lod in tiles):
        for size, bi, bj, group in blocks(tiles[lod], min(a.target, FLAT_BYTES) if lod in FLAT else a.target):
            group.sort(key=lambda t: t["file"])
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED if lod in FLAT else zipfile.ZIP_STORED) as z:
                for t in group:
                    put(z, t["file"], open(os.path.join(where[t["file"]], "tiles", t["file"]), "rb").read())
                head = json.dumps({"lod": lod, "size": size, "block": [bi, bj]}, separators=(",", ":"))[:-1]
                put(z, "index.json", head + ',"tiles":[' + ",".join(t["raw"] for t in group) + "]}")
            data = open(tmp, "rb").read()
            if out is None or packs[-1]["bytes"] + len(data) > a.pack_bytes:
                if out:
                    out.close()
                packs.append({"file": f"{code}_{len(packs) + first}.pack", "bytes": 0, "h": hashlib.sha256()})
                out = open(os.path.join(a.out, packs[-1]["file"]), "wb")
            pk = packs[-1]
            (flat if lod in FLAT else archives).append({"file": f"{code}_{lod}_{size}_{bi}_{bj}.zip", "lod": lod, "size": size, "block": [bi, bj],
                             "tiles": len(group), "pack": pk["file"], "offset": pk["bytes"], "bytes": len(data),
                             "sha256": hashlib.sha256(data).hexdigest()})
            out.write(data)
            pk["h"].update(data)
            pk["bytes"] += len(data)
        if lod in LODS:
            lods[lod] = {"tile": LODS[lod]["tile"]}
    if out:
        out.close()
    os.remove(tmp)
    for pk in packs:
        pk["sha256"] = pk.pop("h").hexdigest()

    manifest = {
        "format": 4,
        "country": a.code.upper(),
        "name": a.name,
        "version": a.version,
        "built": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "origin_lonlat": origin,
        "projection": "WGS84 Mercator, true scale at the origin's latitude, origin at (0, 0); see README",
        "units": "metres, x east, y north (glTF: y up, z south)",
        "attribution": ATTRIBUTION + (". " + DETAIL[a.code].format(day=datetime.date.today()) if a.code in DETAIL else ""),
        "bytes": sum(x["bytes"] for x in archives),
        "packs": packs,
        "archives": archives,
        "lods": lods,
        **({"flat": {"archives": flat, "zooms": FLAT}} if flat else {}),
    }
    if old:
        used = {x["pack"] for x in old["archives"]}  # an earlier 2D map goes, unless it shares a file with the 3D one
        manifest = {**old, "packs": [pk for pk in old["packs"] if pk["file"] in used] + packs, "flat": manifest["flat"]}
    body = json.dumps(manifest, separators=(",", ":"), ensure_ascii=False).encode()
    open(os.path.join(a.out, "manifest.json"), "wb").write(body)

    key = os.environ.get("ZIA_MAP_SIGNING_KEY")
    if key:
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        sk = load_pem_private_key(key.encode(), password=None)
        open(os.path.join(a.out, "manifest.sig"), "w").write(base64.b64encode(sk.sign(body)).decode())
        print("signed manifest")
    else:
        print("WARNING: ZIA_MAP_SIGNING_KEY not set, manifest is unsigned")
    big = max((x["bytes"] for x in archives), default=0)
    print(f"{len(archives)} archives in {len(packs)} pack(s), "
          f"{manifest['bytes'] / 1e6:.1f} MB, largest {big / 1e6:.1f} MB" + (f"; 2D: {len(flat)} archives, {sum(x['bytes'] for x in flat) / 1e6:.1f} MB" if flat else ""))


if __name__ == "__main__":
    main()
