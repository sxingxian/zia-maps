"""Test helper: every tile entry of one level in a packaged release, read from the archives' index.json."""
import io, json, os, zipfile


def tiles_of(release, lod):
    m = json.load(open(os.path.join(release, "manifest.json")))
    out = []
    for arc in m["archives"]:
        if arc["lod"] == lod:
            with open(os.path.join(release, arc["pack"]), "rb") as f:
                f.seek(arc["offset"])
                data = f.read(arc["bytes"])
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                out += json.loads(z.read("index.json"))["tiles"]
    return out
