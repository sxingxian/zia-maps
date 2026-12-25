import json
import pathlib
import tempfile
import unittest

from test_timetable import feed  # sets the path to bus/ too
from publish import due, publish

TODAY = 20261225


class Publish(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.zips, self.prev, self.out = (pathlib.Path(t.name) / n for n in ("zips", "prev", "out"))
        for p in (self.zips, self.prev, self.out):
            p.mkdir()

    def run_it(self, *names, today=TODAY):
        publish({"box": [99, 0.5, 120, 8], "attribution": "x", "feeds": dict.fromkeys(names)}, self.zips, self.prev, self.out, today)
        return {a["name"]: a for a in json.loads((self.out / "index.json").read_text())["areas"]}

    def test_index_says_what_is_where(self):
        (self.zips / "a.zip").write_bytes(feed())
        a = self.run_it("a")["a"]
        self.assertEqual((a["file"], a["until"], a["box"]), ("a.json", 20271231, [101.64, 3.11, 101.66, 3.13]))
        self.assertEqual(a["bytes"], (self.out / "a.json").stat().st_size)

    def test_a_broken_one_is_replaced_by_the_one_before(self):
        (self.zips / "a.zip").write_bytes(feed())
        self.run_it("a")
        (self.out / "a.json").rename(self.prev / "a.json")
        (self.zips / "a.zip").write_bytes(b"<html>Too many requests</html>")
        self.assertEqual(self.run_it("a")["a"]["until"], 20271231)

    def test_mostly_broken_publishes_nothing(self):
        (self.zips / "a.zip").write_bytes(feed())
        with self.assertRaises(SystemExit):
            self.run_it("a", "b", "c")

    def test_an_old_timetable_is_left_out(self):
        (self.zips / "a.zip").write_bytes(feed())
        with self.assertRaises(SystemExit):
            self.run_it("a", today=20290101)


class Due(unittest.TestCase):
    def test_once_a_week_or_when_one_ends(self):
        index = lambda until, made=20261225, name="a": {"made": made, "areas": [{"name": name, "until": until}]}
        self.assertTrue(due(index(20270301), None, 20261225))
        self.assertFalse(due(index(20270301), index(20270201), 20261230))
        self.assertTrue(due(index(20270301), index(20270201), 20270101))
        self.assertTrue(due(index(20270301), index(20261231), 20261229))  # ends in two days
        self.assertFalse(due(index(20261231), index(20261231), 20261229))  # and nothing newer
        self.assertTrue(due(index(20270301, name="b"), index(20270201), 20261226))


if __name__ == "__main__":
    unittest.main()
