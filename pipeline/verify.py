"""Check a built pack the way the app will: signature, then every archive and tile hash.

usage: python pipeline/verify.py release/ [--public keys/manifest-public.pem]
"""
import argparse, base64, hashlib, json, os, sys, zipfile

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
seen = set()
for arc in m["archives"]:
    p = os.path.join(a.dir, arc["file"])
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    assert h.hexdigest() == arc["sha256"], f"archive hash: {arc['file']}"
    with zipfile.ZipFile(p) as z:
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
print(f"ok: {len(m['archives'])} archives, {len(seen)} tiles, {m['bytes'] / 1e6:.1f} MB")
