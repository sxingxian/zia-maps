"""What a building is for is found from its tags, a point in it, the grounds and the land use plan, and shows in its shape."""
import os
import sys
import unittest
from collections import defaultdict

from shapely.affinity import rotate, translate
from shapely.geometry import Point, Polygon, box

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
import shapes  # noqa: E402
from geo import Proj, finished, meant  # noqa: E402
from mesh import MeshBuf  # noqa: E402
from uses import Uses, faith, look, made, title  # noqa: E402


def settle(items, code="SG", spots=(), grounds=(), plan=()):
    u = Uses(Proj(103.8, 1.35), code)
    for t, x, y in spots:
        u.node(t, x, y)
    for t, g in grounds:
        assert Uses.is_ground(t)
        u.ground(t, g)
    found = [(u.note(t, {"h": 10.0, "z0": 0, "s": "house"}), g) for t, g in items]
    u.settle(found, plan)
    assert not any("_" in rec for rec, _ in found)
    return [rec for rec, _ in found]


HALL = box(0, 0, 26, 30)


class Uses_(unittest.TestCase):
    def test_a_church_however_it_is_mapped(self):
        worship = {"amenity": "place_of_worship", "religion": "christian"}
        for rec in (settle([({"building": "church"}, HALL)]), settle([({"building": "yes", **worship}, HALL)]),
                    settle([({"building": "yes"}, HALL)], spots=[(worship, 5, 5)]),
                    settle([({"building": "yes"}, HALL), ({"building": "yes"}, box(40, 0, 48, 9))], grounds=[(worship, box(-9, -9, 60, 60))]),
                    settle([({"building": "yes", "name": "Bethesda Mall (AMK)"}, HALL)], plan=[(box(-3, -3, 40, 40), "PLACE OF WORSHIP")]),
                    settle([({"building": "yes", "name": "St Paul's Church"}, HALL)])):
            self.assertEqual(rec[0].get("u"), "church")
            self.assertNotIn("u", rec[-1] if len(rec) > 1 else {})

    def test_what_only_sounds_like_one(self):
        for t in ({"building": "yes", "name": "Church Street Point"}, {"building": "retail", "name": "The Old Chapel"}, {"building": "yes", "name": "Temple Street Food"}):
            self.assertNotIn("u", settle([(t, HALL)])[0], t)
        # rented rooms in a mall do not make it a church
        mall = settle([({"building": "yes", "building:levels": "9"}, HALL)], spots=[({"amenity": "place_of_worship", "religion": "christian"}, 5, 5)])[0]
        self.assertNotIn("u", mall)

    def test_custom_of_the_country(self):
        temple = {"building": "temple"}
        for code, religion, want in (("SG", "taoist", "chinese"), ("TH", "buddhist", "wat"), ("JP", "shinto", "japanese"), ("NP", "hindu", "tiers"),
                                     ("SG", "hindu", "gopuram"), ("LK", "buddhist", "stupa"), ("GB", "buddhist", None), ("GR", "roman", None), ("SG", "sikh", "gurdwara")):
            self.assertEqual(look(religion, temple if religion != "roman" else {}, code, 1), want, (code, religion))
        self.assertEqual(look("hindu", temple, "IN", 28), "shikhara")
        self.assertEqual(look("christian", {"denomination": "greek_orthodox"}, "GR", 38), "orthodox")
        self.assertEqual([faith(n) for n in ("Masjid Al-Muttaqin", "天后宮", "Iglesia de San Juan", "Block 12")], ["muslim", "taoist", "christian", None])

    def test_grounds_and_shophouses(self):
        school = settle([({"building": "yes"}, HALL)], grounds=[({"amenity": "school"}, box(-50, -50, 90, 90))])[0]
        self.assertEqual((school["s"], school["h"]), ("civic", 14))
        cafe = settle([({"building": "yes", "amenity": "cafe"}, box(0, 0, 6, 18))])[0]
        self.assertEqual(cafe["s"], "house")
        house = settle([({"building": "yes"}, box(0, 0, 6, 18))], plan=[(box(-1, -1, 7, 20), "COMMERCIAL")])[0]
        self.assertEqual(house["s"], "house")
        self.assertEqual(settle([({"building": "yes", "leisure": "stadium"}, Point(0, 0).buffer(90))])[0]["u"], "stadium")
        self.assertEqual(settle([({"building": "yes", "leisure": "stadium"}, box(0, 0, 150, 24))])[0]["u"], "stand")
        self.assertIsNone(made({"building": "yes", "man_made": "storage_tank"}, box(0, 0, 90, 9)))
        self.assertEqual(made({"building": "yes", "man_made": "storage_tank"}, Point(0, 0).buffer(9)), "tank")


    def test_public_buildings(self):
        use = lambda amenity: {"building": "yes", "amenity": amenity}
        for amenity, want in (("police", "police"), ("fire_station", "fire"), ("community_centre", "community"), ("library", "library"), ("courthouse", "court"),
                              ("hospital", "hospital"), ("clinic", "clinic"), ("school", "school"), ("marketplace", "market")):
            named = {"name": "Kebun Baru Community Club"}
            for rec in (settle([({**use(amenity), **named}, HALL)]), settle([({"building": "public", "amenity": amenity, **named}, HALL)]),
                        settle([({"building": "yes"}, HALL), ({"building": "yes"}, box(40, 0, 60, 9))], grounds=[({"amenity": amenity, **named}, box(-9, -9, 90, 60))])):
                self.assertEqual((rec[0]["u"], rec[0]["t"]), (want, "KEBUN BARU COMMUNITY CLUB"), amenity)
                self.assertNotIn("t", rec[-1] if len(rec) > 1 else {})
        post = {"amenity": "police", "name": "Bishan East Neighbourhood Police Centre"}
        self.assertEqual(settle([({"building": "yes"}, HALL)], spots=[(post, 5, 5)])[0]["t"], "BISHAN EAST NPC")
        for t, spot in (({"building": "yes", "building:levels": "12"}, post), ({"building": "yes", "name": "Junction 9"}, post), ({"building": "apartments"}, post),
                        ({"building": "yes"}, {**post, "name": "Yishun Neighbourhood Police Post"})):
            self.assertNotIn("u", settle([(t, HALL)], spots=[(spot, 5, 5)])[0], (t, spot))
        self.assertNotIn("u", settle([(use("police"), box(0, 0, 6, 18))])[0])  # in a shophouse
        self.assertEqual(meant({"building": "fire_station"}), {"building": "public", "amenity": "fire_station"})

    def test_names_our_letters_can_write(self):
        self.assertEqual([title({"name": n}) for n in ("École Saint-Exupéry", "Łódź", "區議會", "Toa Payoh West CC (Annex)")], ["ECOLE SAINT-EXUPERY", "LODZ", None, "TOA PAYOH WEST CC"])
        self.assertEqual(title({"name": "東涌消防局", "name:en": "Tung Chung Fire Station"}), "TUNG CHUNG FIRE STATION")

    def test_petrol_station_and_building_site(self):
        roof, pumps = {"building": "roof"}, {"amenity": "fuel"}
        for rec in (settle([({**roof, **pumps}, HALL)]), settle([(roof, HALL)], spots=[(pumps, 5, 5)]), settle([(roof, HALL)], grounds=[(pumps, box(-9, -9, 60, 60))])):
            self.assertEqual(rec[0]["u"], "fuel")
        self.assertNotIn("u", settle([(roof, HALL)], spots=[(pumps, 95, 5)])[0])
        site = {"building": "construction", "building:levels": "20"}
        self.assertEqual([finished(t)["building"] for t in ({**site, "construction": "house"}, site, {"building": "construction"}, {"building": "school"})],
                         ["house", "apartments", "construction", "school"])


class Shapes(unittest.TestCase):
    PLANS = {"small": box(0, 0, 4, 5), "square": box(0, 0, 26, 30), "long": rotate(box(0, 0, 16, 62), 33), "sliver": box(0, 0, 40, 1.4),
             "bent": Polygon([(0, 0), (22, 0), (22, 12), (40, 12), (40, 34), (10, 34), (10, 20), (0, 20)]),
             "court": box(0, 0, 90, 70).difference(box(20, 20, 70, 50)), "odd": Point(0, 0).buffer(30).difference(box(0, 0, 40, 40))}

    def test_every_shape_on_every_plan(self):
        for kind, draw in shapes.DRAW.items():
            for name, plan in self.PLANS.items():
                if kind in ("water_tower", "lighthouse", "windmill", "cooling_tower", "tank") and name != "square":
                    continue  # made() lets only round ones through
                p = translate(plan, 5000, -3000)
                for h in (4.5, 24) if kind == "entrance" else (0, 9.5, 31):
                    b = {"h": h, "z0": 0, "s": "civic", "c": None, "rc": None, "r": None, "n": 3 if h == 31 else 0, "cc": "SG", "t": "KEBUN BARU COMMUNITY CLUB" if h else None}
                    size = []
                    for far in (False, True):
                        bufs = defaultdict(MeshBuf)
                        draw(bufs, b, p, far)
                        v = [q for buf in bufs.values() for q in buf.v]
                        size.append(sum(len(buf.f) for buf in bufs.values()))
                        x0, y0, x1, y1 = p.buffer(16).bounds
                        self.assertTrue(v and all(x0 < x < x1 and y0 < y < y1 and -1 < z < 130 for x, y, z in v), (kind, name, h, far))
                        self.assertTrue(set(bufs) <= {"wall_plain", "wall_civic", "wall_tower", "wall_dark", "roof", "roof_pitched", "plant", "lamp"}, bufs.keys())
                    self.assertLess(size[0], 6000, (kind, name))
                    self.assertLessEqual(size[1], size[0], (kind, name))


if __name__ == "__main__":
    unittest.main()
