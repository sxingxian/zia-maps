# street tiles around a few places of Singapore, for looking at before the whole island is built
import gzip, json, math, os, sys
sys.path.insert(0, "pipeline")
import detail
from geo import Proj
O = (103.845, 1.315)
p = Proj(*O)
SPOTS = {"bethesda": (103.8373, 1.3747), "amk": (103.8495, 1.3700), "jurong-east": (103.7423, 1.3331), "bugis": (103.8528, 1.3006), "sultan": (103.8590, 1.3023),
         "stadium": (103.8744, 1.3041), "waterloo": (103.8640, 1.3105), "joint-temple": (103.8416, 1.3810), "chinatown": (103.8447, 1.2820)}
todo = sorted({(math.floor((p(*q)[0] + a) / 500), math.floor((p(*q)[1] + b) / 500)) for q in SPOTS.values() for a in (-160, 160) for b in (-160, 160)})
x0, y0 = p(103.59, 1.15); x1, y1 = p(104.1, 1.48)
json.dump({"origin": O, "bbox_m": [x0, y0, x1, y1], "land": [[[[x0, y0], [x1, y0], [x1, y1], [x0, y1]]]]}, gzip.open("f.json.gz", "wt"))
detail.Country.tiles = lambda self: todo
old = detail.Country.__init__
def init(self, a):
    old(self, a)
    import collections
    print("uses", collections.Counter(r.get("u") for _, r in self.buildings.items).most_common(), flush=True)
detail.Country.__init__ = init
sys.argv = ["detail.py", "area.osm.pbf", "--features", "f.json.gz", "--data", "data", "-o", "out", "--jobs", "4"]
detail.main()
