import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bus"))
from hongkong import CTB, KMB, NLB, build, enough, fetch, nice

M = 1 / 111320  # a metre north, in degrees


def answers(url):
    kmb = lambda i, name, y, x=0.0: {"stop": i, "name_en": name, "lat": str(22.3 + y * M), "long": str(114.17 + x * M)}
    row = lambda way, seq, stop: {"route": "102", "bound": way, "service_type": "1", "seq": str(seq), "stop": stop}
    ctb = {"000001": (5, 0), "000002": (470, 0), "000003": (400, 15)}
    fixed = {
        f"{KMB}/stop": {"data": [kmb("A" * 16, "MTR STATION", 0), kmb("B" * 16, "PARK ROAD", 400), kmb("D" * 16, "NOBODY STOPS HERE", 900)]},
        f"{KMB}/route-stop": {"data": [row("O", 2, "B" * 16), row("O", 1, "A" * 16)]},
        f"{CTB}/route/ctb": {"data": [{"route": "102"}]},
        f"{CTB}/route-stop/CTB/102/outbound": {"data": [{"seq": 1, "stop": "000001"}, {"seq": 2, "stop": "000002"}]},
        f"{CTB}/route-stop/CTB/102/inbound": {"data": [{"seq": 1, "stop": "000003"}, {"seq": 2, "stop": "000001"}]},
        f"{NLB}/route.php?action=list": {"routes": [{"routeId": "2", "routeNo": "1"}]},
        f"{NLB}/stop.php?action=list&routeId=2": {"stops": [{"stopId": "7", "stopName_e": "Tai O", "latitude": "22.25", "longitude": "113.86"}, {"stopId": "8", "stopName_e": "Mui Wo", "latitude": "22.26", "longitude": "114.0"}]},
    }
    if url in fixed:
        return fixed[url]
    y, x = ctb[url.rsplit("/", 1)[1]]
    return {"data": {"name_en": "Park Road, Tai Hang", "lat": str(22.3 + y * M), "long": str(114.17 + x * M)}}


class HongKong(unittest.TestCase):
    def test_signs_of_two_companies_become_one_stop_but_not_across_the_road(self):
        t = build(*fetch(answers))
        ids = [s[0] for s in t["stops"]]
        self.assertIn("K" + "B" * 16 + "+C000002", ids)
        self.assertIn("C000003", ids)  # buses go the other way there
        self.assertFalse(any("D" * 16 in i for i in ids))  # no line stops there
        self.assertEqual([s[1:] for s in t["stops"] if "A" * 16 in s[0]], [["MTR Station", 11417000, 2230000, ""]])

    def test_lines_have_the_names_the_server_uses(self):
        t = build(*fetch(answers))
        self.assertEqual([x["route"] for x in t["lines"]], ["K102:O:1", "C102:O", "C102:I", "N1:2"])
        self.assertEqual(t["lines"][0]["stops"], t["lines"][1]["stops"])
        self.assertTrue(enough(t, t))
        self.assertFalse(enough({"lines": t["lines"][:3]}, t))

    def test_names(self):
        self.assertEqual(nice("ST. PAUL'S  COLLEGE (A1)"), "St. Paul's College (A1)")
        self.assertEqual(nice("HKUGA College"), "HKUGA College")
        self.assertEqual(nice("TUEN MUN STATION(V City)"), "Tuen Mun Station (V City)")
        self.assertEqual(nice("AIRPORT (GTC)"), "Airport (GTC)")
        self.assertEqual(nice("SHEK LEI (TAI LOONG STREET) BUS TERMINUS"), "Shek Lei (Tai Loong Street) Bus Terminus")


if __name__ == "__main__":
    unittest.main()
