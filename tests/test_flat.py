"""The 2D map of the made-up town: what is in its tiles, and how they are packed."""
import json, os, pathlib, re, shutil, subprocess, sys, tarfile, tempfile, unittest, zipfile, io

HERE = pathlib.Path(__file__).parent
PIPE = HERE.parent / "pipeline"
W, S, E, N = 103.83, 1.285, 103.87, 1.315


def decode(path, z, x, y):
    out = json.loads(subprocess.run(["tippecanoe-decode", path, str(z), str(x), str(y)], check=True, capture_output=True, text=True).stdout)
    return {layer["properties"]["layer"]: [f["properties"] for f in layer["features"]] for layer in out["features"]}


class Flat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = cls.t = pathlib.Path(cls.tmp.name)
        run = lambda *a: subprocess.run([sys.executable, *map(str, a)], check=True, capture_output=True, text=True)
        run(HERE / "make_fixture.py", t)
        (t / "b.geojson").write_text(json.dumps({"features": [{"geometry": {"type": "Polygon", "coordinates": [[[W, S], [E, S], [E, N], [W, N], [W, S]]]}}]}))
        town = (t / "town.osm").read_text()  # a farm track where a railway was: Malaysia has them, and neither is drawn
        a, b = re.findall(r'<node id="(-?\d+)"', town)[:2]
        (t / "town.osm").write_text(town.replace("</osm>", f'<way id="999999" version="1"><nd ref="{a}"/><nd ref="{b}"/><tag k="highway" v="track"/><tag k="railway" v="abandoned"/></way></osm>'))
        run(PIPE / "flat.py", t / "town.osm", "--boundary", t / "b.geojson", "--land", t / "land.geojson", "-o", t / "build")
        (t / "build/tiles/x").write_bytes(b"3D")
        for lod in ("island", "area", "street"):
            (t / f"build/{lod}.json").write_text('{"tiles":[]}')
        for out in ("one", "two"):
            run(PIPE / "package.py", t / "build", "--code", "TT", "--name", "Town", "--version", "test", "--origin", 103.85, 1.3, "-o", t / out)
        cls.said = run(PIPE / "verify.py", t / "one").stdout
        cls.m = json.loads((t / "one/manifest.json").read_text())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def all(self, level, zoom, layer):
        out = []
        for p in sorted((self.t / "build/tiles").glob(f"{level}-{zoom}-*.pbf")):
            _, z, x, y = p.stem.split("-")
            out += decode(p, z, x, y).get(layer, [])
        return out

    def test_what_is_there(self):
        self.assertIn("station", [n["kind"] for n in self.all("near", 12, "names")])
        self.assertIn("Town", [n["name"] for n in self.all("near", 14, "names")])
        self.assertTrue(self.all("near", 14, "built"))
        self.assertFalse(self.all("near", 13, "built"))
        self.assertTrue(self.all("near", 14, "water"))
        self.assertEqual({"motorway", "trunk"} - {r["c"] for r in self.all("wide", 8, "roads")}, set())
        self.assertNotIn("street", {r["c"] for r in self.all("wide", 11, "roads")})
        self.assertIn(True, [r.get("t") for r in self.all("near", 14, "roads")])

    def test_blocks(self):
        flat = self.m["flat"]
        self.assertEqual(self.m["archives"], [])
        self.assertEqual({a["lod"] for a in flat["archives"]}, {"wide", "near"})
        self.assertEqual(flat["zooms"], {"wide": [8, 11], "near": [12, 14]})
        self.assertIn("2D:", self.said)
        for a in flat["archives"]:
            self.assertRegex(a["file"], r"^tt_(wide|near)_\d+_\d+_\d+\.zip$")
            with open(self.t / "one" / a["pack"], "rb") as f:
                f.seek(a["offset"])
                z = zipfile.ZipFile(io.BytesIO(f.read(a["bytes"])))
            for name in set(z.namelist()) - {"index.json"}:
                level, zoom, x, y = name.removesuffix(".pbf").split("-")
                up = int(zoom) - flat["zooms"][level][0]
                self.assertEqual([(int(v) >> up) // a["size"] for v in (x, y)], a["block"])

    def test_added_to_a_pack_that_is_out(self):
        t, run = self.t, lambda *a: subprocess.run([sys.executable, *map(str, a)], check=True, capture_output=True, text=True)
        old = {k: v for k, v in self.m.items() if k != "flat"} | {"packs": [{"file": "tt_1.pack", "bytes": 5, "sha256": "x"}], "archives": [{"file": "tt_area_1_0_0.zip", "pack": "tt_1.pack"}]}
        (t / "only/tiles").mkdir(parents=True)
        for level in ("wide", "near"):
            shutil.copy(t / f"build/{level}.json", t / "only")
        for p in (t / "build/tiles").glob("*.pbf"):
            shutil.copy(p, t / "only/tiles")
        out = lambda n, onto: run(PIPE / "package.py", t / "only", "--onto", onto, "--code", "TT", "--name", "Town", "--version", "test", "-o", t / n)
        (t / "old.json").write_text(json.dumps(old))
        out("added", t / "old.json")
        self.assertIn("2D:", run(PIPE / "verify.py", t / "added", "--added").stdout)
        m = json.loads((t / "added/manifest.json").read_text())
        self.assertEqual({k: v for k, v in m.items() if k not in ("flat", "packs")}, {k: v for k, v in old.items() if k != "packs"})
        self.assertEqual([p["file"] for p in m["packs"]], ["tt_1.pack", "tt_2.pack"])
        self.assertEqual([a["sha256"] for a in m["flat"]["archives"]], [a["sha256"] for a in self.m["flat"]["archives"]])
        out("again", t / "added/manifest.json")  # a new 2D map takes the place of the earlier one
        self.assertEqual([p["file"] for p in json.loads((t / "again/manifest.json").read_text())["packs"]], ["tt_1.pack", "tt_3.pack"])

    def test_turned_back(self):
        subprocess.run([sys.executable, str(PIPE / "flat.py"), str(self.t / "town.osm"), "--boundary", str(self.t / "b.geojson"), "--land", str(self.t / "land.geojson"), "--turned", "-o", str(self.t / "turned")], check=True)
        first = lambda d: [(t["i"], t["j"], t["sha256"]) for t in json.loads((self.t / d / "wide.json").read_text())["tiles"]]
        self.assertEqual(sorted(first("turned")), sorted(((i + 128) % 256, j, s) for i, j, s in first("build")))

    def test_open_sea_is_left_to_the_wide_map(self):
        (self.t / "sea.geojson").write_text(json.dumps({"features": [{"geometry": {"type": "Polygon", "coordinates": [[[W - .3, S - .3], [E, S - .3], [E, N], [W - .3, N], [W - .3, S - .3]]]}}]}))
        subprocess.run([sys.executable, str(PIPE / "flat.py"), str(self.t / "town.osm"), "--boundary", str(self.t / "sea.geojson"), "--land", str(self.t / "land.geojson"), "-o", str(self.t / "sea")], check=True)
        near = [t for t in json.loads((self.t / "sea/near.json").read_text())["tiles"] if "-14-" in t["file"]]
        same = max(sum(t["sha256"] == o["sha256"] for o in near) for t in near)
        self.assertLessEqual(same, 8)
        self.assertLess(len(near), 200)  # about 300 lie there
        have = {(t["file"], t["sha256"]) for t in near}
        towns = [t["file"] for t in json.loads((self.t / "build/near.json").read_text())["tiles"] if "-14-" in t["file"] and t["bytes"] > 600]
        self.assertTrue(towns and set(towns) <= {f for f, _ in have})

    def test_straight_into_one_file(self):
        subprocess.run([sys.executable, str(PIPE / "flat.py"), str(self.t / "town.osm"), "--boundary", str(self.t / "b.geojson"), "--land", str(self.t / "land.geojson"), "-o", str(self.t / "one.tar")], check=True)
        with tarfile.open(self.t / "one.tar") as tar:
            inside = {m.name: tar.extractfile(m).read() for m in tar}
        self.assertEqual(inside.keys(), {"wide.json", "near.json"} | {f"tiles/{p.name}" for p in (self.t / "build/tiles").glob("*.pbf")})
        for name, data in inside.items():
            self.assertEqual(data, (self.t / "build" / name).read_bytes())

    def test_the_same_tiles_give_the_same_file(self):
        two = json.loads((self.t / "two/manifest.json").read_text())
        self.assertEqual([a["sha256"] for a in self.m["flat"]["archives"]], [a["sha256"] for a in two["flat"]["archives"]])


if __name__ == "__main__":
    unittest.main()
