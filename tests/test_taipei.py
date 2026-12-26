import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bus"))
from taipei import build, enough, fetch, number, plain


def sign(i, line, way, seq, place, name, lat, lon="121.5"):
    return {"Id": i, "routeId": line, "goBack": way, "seqNo": seq, "stopLocationId": place, "nameEn": name, "nameZh": "站", "longitude": lon, "latitude": lat}


def answers(url):
    if "ntpcbus" in url:
        if "Route" in url:
            return [{"Id": 9, "nameEn": None, "nameZh": "藍38"}]
        return [sign(91, 9, "1", 0, 7, "Park", "25.01"), sign(92, 9, "1", 1, 8, None, "25.02")]
    if "Route" in url:
        return [{"Id": 1, "nameEn": "265Shuttle", "nameZh": "265區"}]
    return [sign(12, 1, "0", 2, 7, "The  Park", "25.01"), sign(11, 1, "0", 1, 6, "Station(North)", "25.00"), sign(13, 1, "0", 3, 7, "The Park", "25.01"),
            sign(14, 1, "0", 4, 5, "Far away", "23.0"), sign(15, 2, "0", 1, 6, "Station", "25.00"), sign(16, 1, "1", 1, 6, "Station(North)", "25.00")]


class Taipei(unittest.TestCase):
    def test_both_cities_meet_at_the_same_places(self):
        phone, server = build(*fetch(answers, {"blobbus": 1, "ntpcbus": 1}))
        self.assertEqual([s[:2] for s in phone["stops"]], [["6", "Station (North)"], ["7", "The Park"], ["8", "站"]])
        self.assertEqual([(x["no"], x["route"], x["stops"]) for x in phone["lines"]], [("265-S", "1:0", [0, 1, 1]), ("BL38", "9:1", [1, 2])])
        self.assertEqual(server["lines"], [["265-S", "1:0"], ["BL38", "9:1"]])
        self.assertEqual(server["at"], {"6": [11, 0], "7": [12, 0, 13, 0, 91, 1], "8": [92, 1]})

    def test_numbers_fit(self):
        for name, no in {"BL38": "BL38", "Nanhuan Metro Bus": "Nanhuan", "605Xintaiwu": "605-Xintai", "265Express": "265-X", "617Sub.": "617-Sub", "S9(Shuttle)": "S9-S",
                         "212Night": "212-N", "Sanchong-Neihu Tech.Park": "Sanchong", "F151-0605": "F151-0605", "F139": "F139"}.items():
            self.assertEqual(number(name), no)

    def test_names(self):
        self.assertEqual(plain("Park（Shida  Rd.）"), "Park (Shida Rd.)")

    def test_half_a_city_is_not_published(self):
        lines = lambda n: {"lines": [0] * n}
        self.assertTrue(enough(lines(1900), None))
        with self.assertRaises(SystemExit):
            fetch(answers)
        self.assertFalse(enough(lines(1900), lines(3900)))


if __name__ == "__main__":
    unittest.main()
