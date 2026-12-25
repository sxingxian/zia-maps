import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bus"))
from london import TFL, build, enough, fetch


def stop(i, lat, letter=None, lon=-0.1):
    return {"id": i, "name": f"Stop  {i}", "lat": lat, "lon": lon, **({"stopLetter": letter} if letter else {})}


def answers(url):
    if url.startswith(f"{TFL}/Line/Mode/bus/Route"):
        return [{"id": "n8", "name": "N8"}]
    there = [stop("490A", 51.50, "CM"), stop("490B", 51.51, "->N"), stop("490C", 51.52), stop("FAR", 53.0)]
    back = [stop("490D", 51.52), stop("490A", 51.50, "CM")]
    return {
        "stopPointSequences": [{"direction": "inbound", "stopPoint": back}, {"direction": "outbound", "stopPoint": there}],
        "orderedLineRoutes": [{"naptanIds": ["490B", "490C"]}, {"naptanIds": ["490D", "490A"]}, {"naptanIds": ["490A", "490B", "490C", "FAR", "UNKNOWN"]}],
    }


class London(unittest.TestCase):
    def test_ways_get_their_direction_and_the_longest_comes_first(self):
        t = build(*fetch(answers))
        ids = [s[0] for s in t["stops"]]
        self.assertEqual([(x["no"], x["route"], [ids[i] for i in x["stops"]]) for x in t["lines"]],
                         [("N8", "n8:inbound:1", ["490D", "490A"]), ("N8", "n8:outbound:1", ["490A", "490B", "490C"]), ("N8", "n8:outbound:2", ["490B", "490C"])])
        self.assertEqual(t["lines"][1]["to"], "Stop 490C")
        self.assertNotIn("FAR", ids)

    def test_only_letters_are_signs(self):
        self.assertEqual([s[4] for s in build(*fetch(answers))["stops"]], ["CM", "", "", ""])

    def test_a_short_answer_is_not_published(self):
        lines = lambda n: {"lines": [{"no": str(i)} for i in range(n)]}
        self.assertTrue(enough(lines(670), None))
        self.assertFalse(enough(lines(399), None))
        self.assertFalse(enough(lines(450), lines(1000)))


if __name__ == "__main__":
    unittest.main()
