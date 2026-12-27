import gzip
import hashlib
import json
import pathlib
import sqlite3
import sys
import tempfile
import unittest

import osmium
from osmium.osm import mutable as m

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "roads"))
import build
from names import cell, house, names, thinned

BOX = [103.5, 1.0, 104.25, 1.75]


def town(path, border=True):
    """Two roads that cross, one of them one way, a school, a block of flats and a shop."""
    w = osmium.SimpleWriter(path, overwrite=True)
    at = [(103.80, 1.30), (103.81, 1.30), (103.82, 1.30), (103.81, 1.31), (103.81, 1.29),
          (103.802, 1.302), (103.803, 1.302), (103.803, 1.303), (103.802, 1.303)]
    for i, xy in enumerate(at, 1):
        w.add_node(m.Node(id=i, version=1, location=xy))
    w.add_node(m.Node(id=20, version=1, location=(103.805, 1.301), tags={"shop": "bakery", "name": "Kopi  Corner", "name:en": "Coffee Corner"}))
    w.add_node(m.Node(id=21, version=1, location=(103.806, 1.301), tags={"addr:housenumber": "12A", "addr:street": "Long Road", "addr:postcode": "310012"}))
    w.add_node(m.Node(id=22, version=1, location=(103.807, 1.301), tags={"amenity": "bench", "name": "A bench"}))
    w.add_node(m.Node(id=23, version=1, location=(105.0, 1.301), tags={"shop": "bakery", "name": "Outside"}))
    w.add_way(m.Way(id=1, version=1, nodes=[1, 2, 3], tags={"highway": "primary", "name": "Long Road", "name:zh": "长路", "name:ms": "Jalan Panjang"}))
    w.add_way(m.Way(id=2, version=1, nodes=[4, 2, 5], tags={"highway": "residential", "name": "Cross Street", "oneway": "yes"}))
    w.add_way(m.Way(id=3, version=1, nodes=[6, 7, 8, 9, 6], tags={"building": "school", "amenity": "school", "name": "First School"}))
    # a country around it, where people drive on the left and speak four languages
    for i, xy in enumerate([(103.6, 1.2), (104.1, 1.2), (104.1, 1.5), (103.6, 1.5)], 30):
        w.add_node(m.Node(id=i, version=1, location=xy))
    w.add_way(m.Way(id=4, version=1, nodes=[30, 31, 32, 33, 30], tags={"boundary": "administrative", "admin_level": "2"}))
    # and one with a Chinese name
    w.add_node(m.Node(id=40, version=1, location=(103.82, 1.31)))
    w.add_node(m.Node(id=41, version=1, location=(103.807, 1.3005), tags={"addr:housenumber": "200", "addr:street": "忠孝東路四段", "addr:city": "臺北市", "addr:district": "大安區"}))
    w.add_way(m.Way(id=5, version=1, nodes=[3, 40], tags={"highway": "residential", "name": "忠孝東路", "name:en": "Zhongxiao East Road"}))
    if border:
        w.add_relation(m.Relation(id=1, version=1, members=[("w", 4, "outer")], tags={
        "type": "boundary", "boundary": "administrative", "admin_level": "2", "name": "Singapore", "name:en": "Singapore", "ISO3166-1": "SG"}))
    w.close()


class Roads(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.at = pathlib.Path(self.tmp.name)
        self.pbf = str(self.at / "town.osm.pbf")
        town(self.pbf)

    def tearDown(self):
        self.tmp.cleanup()

    def test_names(self):
        rows = names(self.pbf, BOX)
        self.assertEqual(list(rows), [cell(103.81, 1.30)])
        rows = {r[0]: r[1:] for r in rows[cell(103.81, 1.30)]}
        self.assertEqual(set(rows), {"Kopi Corner", "12A Long Road", "Long Road", "Cross Street", "First School", "忠孝東路", "忠孝東路四段"})
        self.assertEqual(rows["忠孝東路四段"], ["n", "臺北市大安區", 10380700, 130050, "", "200,0,0"])
        self.assertEqual(rows["Kopi Corner"], ["p", "", 10380500, 130100, "Coffee Corner"])
        self.assertEqual(rows["12A Long Road"], ["b", "310012", 10380600, 130100])
        self.assertEqual(rows["First School"][0], "p")  # once, though it is a closed way and an area
        self.assertEqual(rows["Long Road"][0], "s")

    def test_house_numbers(self):
        self.assertEqual(house({"addr:street": "忠孝東路四段", "addr:housenumber": "200之1號"}), ("忠孝東路四段", 200))
        self.assertEqual(house({"addr:street": "中正路", "addr:housenumber": "100巷5號"}), ("中正路100巷", 5))
        self.assertEqual(house({"addr:street": "中正路100巷", "addr:housenumber": "5"}), ("中正路100巷", 5))
        for more in ("51號之1", "51-2號", "臨51號", "51附1號", "51號3樓", "51號;53號", "51、53"):
            self.assertEqual(house({"addr:street": "建國二路", "addr:housenumber": more}), ("建國二路", 51))
        self.assertEqual(house({"addr:street": "中正路10-2巷", "addr:housenumber": "5"}), ("中正路10-2巷", 5))
        self.assertIsNone(house({"addr:street": "中正路100巷"}))
        self.assertIsNone(house({"addr:street": "Long Road", "addr:housenumber": "5"}))
        row = [(n, 121.5 + n * 0.00003, 25.0) for n in range(1, 41)]  # a house each 6 m on each side
        self.assertEqual([n for n, *_ in thinned(row)], [1, 2, 11, 12, 21, 22, 31, 32, 39, 40])

    def test_signs_without_lanes(self):
        self.assertEqual(build.as_said({"destination:ref": "none|none|none|4", "destination": "Central|Central;Aberdeen", "destination:street": "none|none"}),
                         {"destination:ref": "4", "destination": "Central;Aberdeen"})
        self.assertEqual(build.as_said({"destination:ref": "4;1", "name": "a|b"}), {"destination:ref": "4;1", "name": "a|b"})

    def test_cell_is_valhallas_number(self):
        self.assertEqual(cell(103.85, 1.33), 526735)

    def test_files(self):
        self.assertEqual(build.tile_file("sg", pathlib.Path("2/000/526/735.gph")), "sg_roads_2_526735.gph.gz")
        self.assertEqual(build.tile_file("sg", pathlib.Path("0/002/050.gph")), "sg_roads_0_2050.gph.gz")
        tile = lambda path: build.inside(pathlib.Path(path), BOX)
        self.assertTrue(tile("2/000/526/735.gph") and tile("0/002/050.gph"))
        self.assertFalse(tile("2/000/526/740.gph"))  # further east
        files = [("a", b"x" * 60), ("b", b"y" * 60), ("c", b"z" * 30)]
        packs, archives = build.pack("sg", files, self.at, limit=100)
        self.assertEqual(packs, [{"file": "sg_1.pack", "bytes": 60}, {"file": "sg_2.pack", "bytes": 90}])
        for (name, data), a in zip(files, archives):
            part = (self.at / a["pack"]).read_bytes()[a["offset"]:a["offset"] + a["bytes"]]
            self.assertEqual((a["file"], part, a["sha256"]), (name, data, hashlib.sha256(data).hexdigest()))

    def test_right_side_without_a_whole_border(self):
        town(self.pbf, border=False)
        work, area = self.at / "work", {"name": "Town", "box": BOX, "right": True, "check": [[[103.801, 1.30], [103.819, 1.30], 1, 3]]}
        (work / "tiles").mkdir(parents=True)
        build.build_tiles(self.pbf, work, area)
        self.assertAlmostEqual(build.check(work, area), 2.0, delta=0.1)

    def test_tiles_give_a_way(self):
        work = self.at / "work"
        (work / "tiles").mkdir(parents=True)
        build.said_names(self.pbf, work / "both.osm.pbf")
        build.build_tiles(work / "both.osm.pbf", work, {"name": "Town", "box": BOX})
        drive = lambda a, b, least, most: build.check(work, {"name": "Town", "check": [[a, b, least, most]]})
        self.assertAlmostEqual(drive([103.801, 1.30], [103.819, 1.30], 1, 3), 2.0, delta=0.1)
        with self.assertRaises(SystemExit):  # the other side of the road
            build.check(work, {"name": "Town", "check": [[[103.801, 1.30], [103.819, 1.30], 1, 3]], "right": True})
        with self.assertRaises(SystemExit):
            drive([103.801, 1.30], [103.819, 1.30], 5, 9)
        trip = build.valhalla.Actor(str(work / "valhalla.json")).route({"locations": [{"lon": x, "lat": 1.30} for x in (103.801, 103.819)], "costing": "auto"})
        self.assertEqual(trip["trip"]["legs"][0]["maneuvers"][0]["street_names"], ["Long Road"])  # in one language
        trip = build.valhalla.Actor(str(work / "valhalla.json")).route({"locations": [{"lon": 103.82, "lat": y} for y in (1.301, 1.309)], "costing": "auto"})
        self.assertEqual(trip["trip"]["legs"][0]["maneuvers"][0]["street_names"], ["忠孝東路 Zhongxiao East Road"])
        admins = sqlite3.connect(work / "admins.sqlite").execute("select iso_code, drive_on_right from admins").fetchall()
        self.assertEqual(sorted(admins, key=str), [("SG", 0), (None, 0)])
        # as on the phone: opened gzipped
        for p in (work / "tiles").rglob("*.gph"):
            pathlib.Path(f"{p}.gz").write_bytes(gzip.compress(p.read_bytes(), mtime=0))
            p.unlink()
        self.assertAlmostEqual(drive([103.801, 1.30], [103.819, 1.30], 1, 3), 2.0, delta=0.1)


class Areas(unittest.TestCase):
    def test_boxes_lie_on_whole_tiles(self):
        areas = json.loads((pathlib.Path(build.__file__).parent / "areas.json").read_text())
        for code, a in areas.items():
            if code != "_note":
                self.assertTrue(all((x * 4).is_integer() for x in map(float, a["box"])), code)
                self.assertTrue(a["geofabrik"] and a["mirror"] and a["check"] and all(len(c) == 4 for c in a["check"]), code)


if __name__ == "__main__":
    unittest.main()
