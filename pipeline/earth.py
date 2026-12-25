"""The Earth from space, close up: NASA's day and night pictures cut into tiles, packed like a country's map.

usage: python pipeline/earth.py src/ --version 2026.12.25-1 -o release/

src/ holds NASA's eight squares of 90 degrees (A1..D2, 21,600 pixels wide) as day-A1.jpg and night-A1.jpg.
The pack's code is XE, which no country has. Every archive holds one square of 1,024 pixels: day.webp, and
night.webp where people have lights. `block` counts squares east from 180 W and south from the North Pole.
Open sea has no square of its own on the finer levels: the coarser one shows the same.
The same pictures, small, are the app's own: earth.webp and earth-lights.webp.
"""
import argparse, base64, hashlib, io, json, os, zipfile
from multiprocessing import Pool

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None
LEVELS = {"island": 4, "area": 8, "street": 16}  # squares across one of NASA's
PX = 1024
SQUARES = [c + r for r in "12" for c in "ABCD"]


def webp(im, q):
    b = io.BytesIO()
    im.save(b, "WEBP", quality=q, method=5)
    return b.getvalue()


def pack(names):  # the same bytes every time
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_STORED) as z:
        for name, data in {**names, "index.json": b'{"tiles":[]}'}.items():
            z.writestr(zipfile.ZipInfo(name), data)
    return b.getvalue()


def open_sea(day, night):
    return np.asarray(day.convert("L").resize((128, 128), Image.BOX)).std() < 2.5 and np.asarray(night).max() < 40


def square(job):
    src, name, full = job
    day0 = Image.open(f"{src}/day-{name}.jpg").convert("RGB")
    night0 = Image.open(f"{src}/night-{name}.jpg").convert("L")
    if day0.size != (full, full) or night0.size != (full, full):
        raise SystemExit(f"{name}: expected {full} pixels, got {day0.size} and {night0.size}")
    col, row = "ABCD".index(name[0]), int(name[1]) - 1
    out = []
    for lod, n in LEVELS.items():
        size = (n * PX, n * PX)
        day, night = (im.resize(size, Image.LANCZOS, reducing_gap=3) for im in (day0, night0))
        for j in range(n):
            for i in range(n):
                box = (i * PX, j * PX, (i + 1) * PX, (j + 1) * PX)
                d, k = day.crop(box), night.crop(box)
                if lod != "island" and open_sea(d, k):
                    continue
                files = {"day.webp": webp(d, 80)}
                if np.asarray(k).max() >= 40:
                    files["night.webp"] = webp(k, 76)
                out.append((lod, col * n + i, row * n + j, pack(files)))
    small = (1024, 1024)
    return name, out, day0.resize(small, Image.LANCZOS), night0.resize(small, Image.LANCZOS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("--version", required=True)
    ap.add_argument("--pixels", type=int, default=21600, help="how wide NASA's squares are (tests)")
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    day, night = Image.new("RGB", (4096, 2048)), Image.new("L", (4096, 2048))
    archives, at, whole = [], 0, hashlib.sha256()
    with open(f"{a.out}/xe_1.pack", "wb") as f, Pool(2) as pool:  # two at a time: each holds about 3 GB
        for name, squares, d, k in pool.imap(square, [(a.src, s, a.pixels) for s in SQUARES]):
            corner = ("ABCD".index(name[0]) * 1024, (int(name[1]) - 1) * 1024)
            day.paste(d, corner)
            night.paste(k, corner)
            for lod, i, j, data in squares:
                archives.append({"file": f"xe_{lod}_1_{i}_{j}.zip", "lod": lod, "size": 1, "block": [i, j], "pack": "xe_1.pack",
                                 "offset": at, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
                f.write(data)
                whole.update(data)
                at += len(data)
            print(name, len(squares), "squares", f"{at / 1e6:.0f} MB so far", flush=True)
    day.save(f"{a.out}/earth.webp", quality=84, method=6)
    night.save(f"{a.out}/earth-lights.webp", quality=84, method=6)
    body = json.dumps({
        "format": 4, "country": "XE", "name": "Earth from space", "version": a.version, "origin_lonlat": [0, 0],
        "projection": "plate carree; tile = degrees across a square",
        "attribution": "NASA Earth Observatory (Blue Marble Next Generation, Black Marble 2016)",
        "bytes": at, "packs": [{"file": "xe_1.pack", "bytes": at, "sha256": whole.hexdigest()}], "archives": archives,
        "lods": {lod: {"tile": 90 / n} for lod, n in LEVELS.items()},
    }, separators=(",", ":")).encode()
    with open(f"{a.out}/manifest.json", "wb") as f:
        f.write(body)
    key = os.environ.get("ZIA_MAP_SIGNING_KEY")
    if key:
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        with open(f"{a.out}/manifest.sig", "w") as f:
            f.write(base64.b64encode(load_pem_private_key(key.encode(), password=None).sign(body)).decode())
    print(f"{len(archives)} squares, {at / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
