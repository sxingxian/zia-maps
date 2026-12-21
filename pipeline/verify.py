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
tiles = {t["file"]: t for lod in m["lods"].values() for t in lod["tiles"]}
seen = 0
for arc in m["archives"]:
    p = os.path.join(a.dir, arc["file"])
    data = open(p, "rb").read()
    assert hashlib.sha256(data).hexdigest() == arc["sha256"], f"archive hash: {arc['file']}"
    with zipfile.ZipFile(p) as z:
        for n in z.namelist():
            assert hashlib.sha256(z.read(n)).hexdigest() == tiles[n]["sha256"], f"tile hash: {n}"
            assert tiles[n]["archive"] == arc["file"]
            seen += 1
assert seen == len(tiles), f"{len(tiles) - seen} tiles missing from archives"
print(f"ok: {len(m['archives'])} archives, {seen} tiles, {m['bytes'] / 1e6:.1f} MB")
