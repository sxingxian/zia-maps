"""Bundle tiles into download archives and write the signed manifest.

usage: python pipeline/package.py out/ [part2/ ...] --code SG --name Singapore --version 2026.12.21-1 -o release/

Several build dirs (one per region) are merged into one pack. A tile appears in exactly one.

Tiles are grouped into blocks (a square of tiles per zoom level) and each block is one
uncompressed zip: the glb tiles are already Draco-compressed. Each zip carries index.json: its
tiles (position, size, SHA-256) and street trees. The manifest lists only the archives, so it
stays small for big countries (Malaysia's per-tile manifest was 168 MB). This keeps a release under
GitHub's 1,000-files limit (blocks grow for big countries until it does) and lets the phone fetch a neighbourhood in one request.

If ZIA_MAP_SIGNING_KEY (an Ed25519 private key, PEM) is set, manifest.json is signed into
manifest.sig (base64). The app checks it with the public key in keys/manifest-public.pem,
then checks every archive and tile against its SHA-256 in the manifest.
"""
import argparse, base64, datetime, hashlib, json, os, zipfile
from collections import defaultdict

from geo import LODS

ATTRIBUTION = "© OpenStreetMap contributors (ODbL)"
MAX_ARCHIVES = 900  # GitHub allows 1,000 assets per release; leave room for the manifest


def block_sizes(tiles):
    """Start from each level's block size; double the level with most archives until they fit."""
    size = {lod: LODS[lod]["block"] for lod in tiles}
    count = lambda lod: len({(t["i"] // size[lod], t["j"] // size[lod]) for t in tiles[lod]})
    while sum(count(l) for l in size) > MAX_ARCHIVES:
        size[max(size, key=count)] *= 2
    return size


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("build", nargs="+")
    ap.add_argument("--code", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--features", help="features.json.gz, for the origin")
    ap.add_argument("--origin", nargs=2, type=float, help="the country's origin, instead of --features")
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    code = a.code.lower()

    origin = a.origin
    if a.features and not origin:
        import gzip
        origin = json.load(gzip.open(a.features, "rt"))["origin"]

    tiles, where = defaultdict(list), {}
    for d in a.build:
        for lod in LODS:
            p = os.path.join(d, f"{lod}.json")
            if os.path.exists(p):
                tiles[lod] += []  # the level built, even if it has no tiles here
                for t in json.load(open(p))["tiles"]:
                    assert t["file"] not in where, f"{t['file']} built twice"
                    where[t["file"]] = d
                    tiles[lod].append(t)
    missing = [lod for lod in LODS if lod not in tiles]
    if missing:  # a half-built pack must never be published
        raise SystemExit(f"no {', '.join(missing)} tiles: that level did not build")
    block = block_sizes(tiles)

    lods, archives = {}, []
    for lod, cfg in LODS.items():
        blocks = defaultdict(list)
        for t in sorted(tiles[lod], key=lambda t: t["file"]):
            k = (t["i"] // block[lod], t["j"] // block[lod])
            blocks[k].append(t)
        for (bi, bj), group in sorted(blocks.items()):
            name = f"{code}_{lod}_{bi}_{bj}.zip"
            path = os.path.join(a.out, name)
            with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
                for t in group:
                    z.write(os.path.join(where[t["file"]], "tiles", t["file"]), t["file"])
                z.writestr("index.json", json.dumps({"lod": lod, "block": [bi, bj], "tiles": group}, separators=(",", ":")))
            archives.append({"file": name, "lod": lod, "block": [bi, bj], "tiles": len(group),
                             "bytes": os.path.getsize(path), "sha256": sha(path)})
        lods[lod] = {"tile": cfg["tile"], "block": block[lod]}

    manifest = {
        "format": 2,
        "country": a.code.upper(),
        "name": a.name,
        "version": a.version,
        "built": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "origin_lonlat": origin,
        "projection": "WGS84 Mercator, true scale at the origin's latitude, origin at (0, 0); see README",
        "units": "metres, x east, y north (glTF: y up, z south)",
        "attribution": ATTRIBUTION,
        "bytes": sum(x["bytes"] for x in archives),
        "archives": archives,
        "lods": lods,
    }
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
    print(f"{len(archives)} archives, {manifest['bytes'] / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
