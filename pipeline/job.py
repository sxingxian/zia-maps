"""Build one matrix job: one or more regions, or the island level, each into OUT/<n>/.

usage: python pipeline/job.py --job JSON --origin LON LAT --pbf country.osm.pbf --boundary b.geojson
                              --land land-polygons-split-4326.zip -o work/build

JSON is a row from regions.py: {"lods": "area,street", "regions": [{"region": "x0 y0 x1 y1", "bbox": "w s e n"}]}
(island jobs read 256 km squares with --only island). Small regions share a job so a country fits GitHub's
256-job matrix; each still gets its own extract, so memory stays per region.
"""
import argparse, glob, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def run(*cmd, quiet=False):
    print("+", " ".join(cmd)[:300], flush=True)
    r = subprocess.run(cmd, capture_output=quiet, text=True)
    if r.returncode:
        if quiet:
            sys.stderr.write((r.stdout or "")[-4000:] + (r.stderr or "")[-4000:])
        raise SystemExit(f"failed ({r.returncode}): {cmd[0]} {cmd[1] if len(cmd) > 1 else ''}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--origin", nargs=2, required=True)
    ap.add_argument("--pbf", required=True)
    ap.add_argument("--boundary", required=True)
    ap.add_argument("--land", required=True)
    ap.add_argument("--code", default="")
    ap.add_argument("--detail", help="folder of fetch_detail.sh: build the street level with detail.py")
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()
    job = json.loads(a.job)
    tmp = os.path.join(os.path.dirname(os.path.abspath(a.out)), "tmp")
    os.makedirs(tmp, exist_ok=True)
    for n, r in enumerate(job["regions"]):
        w, s, e, nn = r["bbox"].split()
        clip, land, feats = f"{tmp}/clip.osm.pbf", f"{tmp}/land.geojson", f"{tmp}/features-{n}.json.gz"
        if r["region"]:
            run("osmium", "extract", "-b", f"{w},{s},{e},{nn}", "--strategy", "smart", "--overwrite", "-o", clip, a.pbf)
        else:
            clip = a.pbf
        if os.path.exists(land):
            os.remove(land)
        run("ogr2ogr", "-f", "GeoJSON", "-spat", w, s, e, nn, "-clipsrc", "spat_extent", land,
            f"/vsizip/{a.land}/land-polygons-split-4326/land_polygons.shp")
        extra = ["--region", *r["region"].split()] if r["region"] else []
        if job["lods"] == "island":
            extra += ["--only", "island"]
        run(sys.executable, f"{HERE}/extract.py", clip, "--bbox", w, s, e, nn, "--origin", *a.origin,
            "--boundary", a.boundary, "--land", land, "--code", a.code, "-o", feats, *extra)
        out = os.path.join(a.out, str(n))
        lods = [l for l in job["lods"].split(",") if not (a.detail and l == "street")]
        run(sys.executable, f"{HERE}/build.py", feats, "-o", out, "--lods", ",".join(lods), quiet=True)
        if a.detail and "street" in job["lods"]:
            # the whole country: a flyover must have one height in every region
            run(sys.executable, f"{HERE}/detail.py", a.pbf, "--features", feats, "--data", a.detail, "--code", a.code, "-o", out)
        for lod in job["lods"].split(","):
            print(json.load(open(f"{out}/{lod}.json"))["tiles"].__len__(), lod, "tiles", flush=True)
        run("node", f"{HERE}/compress.mjs", out)
        os.remove(feats)  # kept only if this region fails


if __name__ == "__main__":
    main()
