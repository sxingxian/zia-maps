"""Check a built pack the way the app and server will: signature, every pack's hash, then every
archive (read from its pack at its offset, as the server's Range request does) and tile.

usage: python pipeline/verify.py release/ [--public keys/manifest-public.pem]
"""
import argparse, base64, hashlib, io, json, os, zipfile

ap = argparse.ArgumentParser()
ap.add_argument("dir")
ap.add_argument("--public")
a = ap.parse_args()
body = open(os.path.join(a.dir, "manifest.json"), "rb").read()
if a.public:
    from cryptography.hazmat.primitives.serialization import load_pem_public_key
    sig = base64.b64decode(open(os.path.join(a.dir, "manifest.sig")).read())
    load_pem_public_key(open(a.public, "rb").read()).verify(sig, body)  # raises if wrong
    print("signature ok")
m = json.loads(body)
packs = {}
for pk in m["packs"]:
    p = os.path.join(a.dir, pk["file"])
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    assert h.hexdigest() == pk["sha256"] and os.path.getsize(p) == pk["bytes"], f"pack: {pk['file']}"
    packs[pk["file"]] = p
seen, ends = set(), {}
for arc in m["archives"] + m.get("flat", {}).get("archives", []):  # in the order they lie in the packs
    assert arc["offset"] == ends.get(arc["pack"], 0), f"gap or overlap before {arc['file']}"
    ends[arc["pack"]] = arc["offset"] + arc["bytes"]
    with open(packs[arc["pack"]], "rb") as f:
        f.seek(arc["offset"])
        data = f.read(arc["bytes"])
    assert hashlib.sha256(data).hexdigest() == arc["sha256"], f"archive hash: {arc['file']}"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        idx = json.loads(z.read("index.json"))
        assert (idx["lod"], idx["size"], idx["block"]) == (arc["lod"], arc["size"], arc["block"]), f"index: {arc['file']}"
        names = set(z.namelist()) - {"index.json"}
        assert names == {t["file"] for t in idx["tiles"]} and len(names) == arc["tiles"], f"tiles: {arc['file']}"
        n, (bi, bj) = arc["size"], arc["block"]
        for t in idx["tiles"]:
            assert (t["i"] // n, t["j"] // n) == (bi, bj), f"tile outside its block: {t['file']}"
            assert hashlib.sha256(z.read(t["file"])).hexdigest() == t["sha256"], f"tile hash: {t['file']}"
            assert (arc["lod"], t["file"]) not in seen, f"tile in two archives: {t['file']}"
            seen.add((arc["lod"], t["file"]))
assert all(ends.get(f, 0) == pk["bytes"] for f, pk in ((p["file"], p) for p in m["packs"])), "pack has trailing bytes"
print(f"ok: {len(m['packs'])} packs, {len(m['archives'])} archives, {len(seen)} tiles, {m['bytes'] / 1e6:.1f} MB")
if "flat" in m:
    print(f"2D: {len(m['flat']['archives'])} archives, {sum(x['bytes'] for x in m['flat']['archives']) / 1e6:.1f} MB")
