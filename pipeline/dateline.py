"""Turn a country that lies on both sides of the 180th meridian half way round the globe, so the build sees it in one piece.

usage: python pipeline/dateline.py work/   (country.osm.pbf, boundary.geojson, land-east.geojson and land-west.geojson)

Every longitude becomes lon - 180, wrapped, so 180 and -180 both land on 0. Only the build works in these
turned longitudes: the manifest keeps the true origin. Writes land.geojson and replaces the other two files.
"""
import json, os, sys

import numpy as np
import osmium
import shapely
from shapely.geometry import mapping, shape

turn = lambda lon: lon % 360 - 180


def turned(g):
    return shapely.transform(g, lambda xy: np.column_stack((turn(xy[:, 0]), xy[:, 1])))


class Turn(osmium.SimpleHandler):
    def __init__(self, out):
        super().__init__()
        self.out = out

    def node(self, n):
        self.out.add_node(n.replace(location=(turn(n.location.lon), n.location.lat)) if n.location.valid() else n)

    def way(self, w):
        self.out.add_way(w)

    def relation(self, r):
        self.out.add_relation(r)


def main(d):
    src, tmp = os.path.join(d, "country.osm.pbf"), os.path.join(d, "turned.osm.pbf")
    out = osmium.SimpleWriter(tmp)
    Turn(out).apply_file(src)
    out.close()
    os.replace(tmp, src)

    path = os.path.join(d, "boundary.geojson")
    b = json.load(open(path))
    for f in b["features"]:
        halves = [turned(p) for p in shapely.get_parts(shape(f["geometry"]))]
        f["geometry"] = mapping(shapely.union_all([p.buffer(1e-6) for p in halves]))  # closes the seam
    json.dump(b, open(path, "w"))

    land = []
    for side in ("east", "west"):
        for f in json.load(open(os.path.join(d, f"land-{side}.geojson")))["features"]:
            land.append({"type": "Feature", "properties": {}, "geometry": mapping(turned(shape(f["geometry"])))})
    json.dump({"type": "FeatureCollection", "features": land}, open(os.path.join(d, "land.geojson"), "w"))
    print(f"turned: {len(land)} land polygons")


if __name__ == "__main__":
    main(sys.argv[1])
