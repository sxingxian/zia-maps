"""Write a small made-up OSM town (no real data) plus a land polygon, for testing the pipeline.

usage: python tests/make_fixture.py DIR
Makes DIR/town.osm and DIR/land.geojson. Covers: a 12x10 grid of blocks with heights,
levels and missing heights; a building with a courtyard (multipolygon); roads of several
classes incl. a tunnel (skipped) and a bridge; a park; a pond; trees; a coastline.
"""
import json, os, random, sys

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
LON0, LAT0 = 103.85, 1.30
M = 1 / 111_320  # ~degrees per metre here
rnd = random.Random(1)
nodes, ways, rels = [], [], []
nid, wid = [0], [0]


def node(x, y, tags=None):
    nid[0] += 1
    nodes.append((nid[0], LON0 + x * M, LAT0 + y * M, tags or {}))
    return nid[0]


def way(pts, tags, closed=False):
    ids = [node(x, y) for x, y in pts]
    if closed:
        ids.append(ids[0])
    wid[0] += 1
    ways.append((wid[0], ids, tags))
    return wid[0]


def rect(x, y, w, h):
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


for i in range(12):
    for j in range(10):
        x, y = -600 + i * 100, -500 + j * 100
        t = {"building": rnd.choice(["apartments", "residential", "commercial", "house", "yes"])}
        r = rnd.random()
        if r < 0.3:
            t["height"] = str(rnd.choice([12, 45, 60, 90]))
        elif r < 0.6:
            t["building:levels"] = str(rnd.randint(2, 30))
        way(rect(x + 10, y + 10, 30, 60), dict(t), closed=True)
        way(rect(x + 55, y + 10, 30, 30), {"building": "yes"}, closed=True)

# Courtyard building: outer + inner ring in a multipolygon relation.
o = way(rect(700, -100, 80, 80), {}, closed=True)
inn = way(rect(725, -75, 30, 30), {}, closed=True)
rels.append((1, [("way", o, "outer"), ("way", inn, "inner")], {"type": "multipolygon", "building": "school", "height": "20"}))

for k in range(13):
    way([(-605 + k * 100, -520), (-605 + k * 100, 520)], {"highway": "residential"})
for k in range(11):
    way([(-620, -505 + k * 100), (620, -505 + k * 100)], {"highway": "secondary" if k == 5 else "residential"})
way([(-900, 600), (900, 600)], {"highway": "motorway", "layer": "1", "bridge": "yes"})
way([(-900, 650), (900, 650)], {"highway": "trunk", "tunnel": "yes"})
way([(-600, -540), (600, -540)], {"highway": "footway"})
way(rect(650, 200, 200, 150), {"leisure": "park"}, closed=True)
way(rect(660, 280, 80, 60), {"natural": "wood"}, closed=True)  # stacked on the park
way(rect(-560, 620, 40, 40), {"building": "office", "height": "120"}, closed=True)  # outline covered by parts
way(rect(-560, 620, 40, 40), {"building:part": "yes", "height": "20"}, closed=True)  # podium
way(rect(-550, 630, 20, 20), {"building:part": "yes", "height": "120", "min_height": "20", "building:colour": "#8899aa"}, closed=True)
for k in range(6):  # a row of shophouses, untagged roofs -> pitched
    way(rect(-400 + k * 6, 620, 6, 18), {"building": "terrace", "building:levels": "2"}, closed=True)
way(rect(-300, 620, 20, 14), {"building": "house", "roof:shape": "hipped", "roof:colour": "#7a2e26"}, closed=True)
way(rect(-420, 560, 120, 25), {"building": "train_station", "location": "underground", "layer": "-1"}, closed=True)  # not drawn
way(rect(-420, 600, 30, 12), {"building": "train_station"}, closed=True)  # one of its entrances
node(-420, 606, {"railway": "subway_entrance"})
node(-450, 600, {"railway": "station", "name": "Town", "ref": "NS1", "ref:colour": "#DC241F"})  # one station on two lines
node(-350, 600, {"railway": "station", "name": "Town", "note": "Opening date: 2020", "ref": "CC1", "ref:colour": "#fa9e0d"})
way([(-500, 610), (-300, 610)], {"railway": "subway", "tunnel": "yes"})
node(-100, 600, {"railway": "station", "name": "Later"})  # not open yet: only a track being built passes it
node(-400, 612, {"railway": "station", "name": "Later too", "note": "CR10. Opening date: around 2099"})  # beside a working line
node(-440, 612, {"railway": "station", "name": "Being built", "construction": "station"})
node(-430, 612, {"railway": "station", "name": "Planned", "proposed:railway": "station"})
way([(-100, 500), (-100, 700)], {"railway": "construction", "construction": "subway"})
node(-420, 520, {"highway": "bus_stop", "name": "Opp Town Station"})
node(-419, 521, {"highway": "bus_stop"})  # mapped twice
way(rect(-250, 620, 30, 30), {"building": "mosque", "roof:shape": "dome", "height": "18", "roof:height": "8"}, closed=True)
way(rect(-150, 620, 60, 16), {"building": "apartments", "name": "Blk 123", "building:levels": "12", "addr:housenumber": "123A", "addr:street": "Toa Payoh Central"}, closed=True)
way(rect(-50, 700, 120, 80), {"leisure": "pitch"}, closed=True)  # open field: no trees
for k in range(26):  # enough homes that this corner counts as town (street level)
    way(rect(-480 + k * 17, 880, 10, 10), {"building": "house"}, closed=True)
way(rect(700, 400, 40, 40), {"building": "yes", "height": "30"}, closed=True)
way(rect(710, 410, 40, 40), {"building": "yes", "height": "30"}, closed=True)  # overlaps, same height
way(rect(700, 230, 60, 40), {"natural": "water"}, closed=True)
for k in range(40):
    node(650 + rnd.uniform(5, 195), 200 + rnd.uniform(5, 145), {"natural": "tree"})

with open(os.path.join(out, "town.osm"), "w") as f:
    f.write('<?xml version="1.0" encoding="UTF-8"?>\n<osm version="0.6" generator="zia-fixture">\n')
    for i, lon, lat, t in nodes:
        f.write(f'<node id="{i}" version="1" lat="{lat:.7f}" lon="{lon:.7f}">')
        f.write("".join(f'<tag k="{k}" v="{v}"/>' for k, v in t.items()) + "</node>\n")
    for i, ids, t in ways:
        f.write(f'<way id="{i}" version="1">' + "".join(f'<nd ref="{n}"/>' for n in ids))
        f.write("".join(f'<tag k="{k}" v="{v}"/>' for k, v in t.items()) + "</way>\n")
    for i, mem, t in rels:
        f.write(f'<relation id="{i}" version="1">' + "".join(f'<member type="{ty}" ref="{r}" role="{ro}"/>' for ty, r, ro in mem))
        f.write("".join(f'<tag k="{k}" v="{v}"/>' for k, v in t.items()) + "</relation>\n")
    f.write("</osm>\n")

# Land: everything except a sea strip in the south-east.
land = [[LON0 + x * M, LAT0 + y * M] for x, y in [(-1000, -1000), (400, -1000), (1000, -400), (1000, 1000), (-1000, 1000), (-1000, -1000)]]
json.dump({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {},
           "geometry": {"type": "Polygon", "coordinates": [land]}}]}, open(os.path.join(out, "land.geojson"), "w"))
bbox = [LON0 - 1000 * M, LAT0 - 1000 * M, LON0 + 1000 * M, LAT0 + 1000 * M]
print(" ".join(f"{v:.6f}" for v in bbox))
