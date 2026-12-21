"""Bundle tiles into download archives and write the signed manifest.

usage: python pipeline/package.py out/ --code SG --name Singapore --version 2026.12.21-1 -o release/

Tiles are grouped into blocks (a square of tiles per zoom level) and each block is one
uncompressed zip: the glb tiles are already Draco-compressed. This keeps a release under
GitHub's 1,000-files limit and lets the phone fetch a neighbourhood in one request.

If ZIA_MAP_SIGNING_KEY (an Ed25519 private key, PEM) is set, manifest.json is signed into
manifest.sig (base64). The app checks it with the public key in keys/manifest-public.pem,
then checks every archive and tile against its SHA-256 in the manifest.
"""
import argparse, base64, datetime, hashlib, json, os, zipfile
from collections import defaultdict

from geo import LODS

ATTRIBUTION = "© OpenStreetMap contributors (ODbL)"


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("build")
    ap.add_argument("--code", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--features", help="features.json.gz, for the origin")
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    code = a.code.lower()

    origin = None
    if a.features:
        import gzip
        origin = json.load(gzip.open(a.features, "rt"))["origin"]

    lods, archives = {}, []
    for lod, cfg in LODS.items():
        p = os.path.join(a.build, f"{lod}.json")
        if not os.path.exists(p):  # a half-built pack must never be published
            raise SystemExit(f"{lod}.json is missing: the {lod} level did not build")
        meta = json.load(open(p))
        blocks = defaultdict(list)
        for t in meta["tiles"]:
            k = (t["i"] // cfg["block"], t["j"] // cfg["block"])
            blocks[k].append(t)
        for (bi, bj), tiles in sorted(blocks.items()):
            name = f"{code}_{lod}_{bi}_{bj}.zip"
            path = os.path.join(a.out, name)
            with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
                for t in tiles:
                    z.write(os.path.join(a.build, "tiles", t["file"]), t["file"])
                    t["archive"] = name
            archives.append({"file": name, "lod": lod, "block": [bi, bj], "bytes": os.path.getsize(path), "sha256": sha(path)})
        lods[lod] = {"tile": meta["tile"], "block": meta["block"], "tiles": meta["tiles"]}

    manifest = {
        "format": 1,
        "country": a.code.upper(),
        "name": a.name,
        "version": a.version,
        "built": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "origin_lonlat": origin,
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
