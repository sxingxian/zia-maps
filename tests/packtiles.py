"""Test helper: every tile entry of one level in a packaged release, read from the archives' index.json."""
import json, os, zipfile


def tiles_of(release, lod):
    m = json.load(open(os.path.join(release, "manifest.json")))
    out = []
    for arc in m["archives"]:
        if arc["lod"] == lod:
            with zipfile.ZipFile(os.path.join(release, arc["file"])) as z:
                out += json.loads(z.read("index.json"))["tiles"]
    return out
