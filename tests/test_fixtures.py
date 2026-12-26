"""Bus stops face their road, signals share a pole and stand off the road, lamp posts keep clear of both."""
import os
import sys
import unittest

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon, box

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
import fixtures
from mesh import MeshBuf

road = LineString([(-200, 0), (200, 0)])  # west to east, 8 m wide
asphalt = road.buffer(4, cap_style="flat")


class Fixtures(unittest.TestCase):
    def test_stops(self):
        for side in (1, -1):
            (c, d, out), = fixtures.stops([Point(10, 5 * side)], [road], asphalt)
            assert out[1] * side > .99 and np.allclose(fixtures.left(d), out)
            assert not asphalt.intersects(Point(c).buffer(1.5)) and Point(c).distance(asphalt) < 3
        assert fixtures.stops([Point(10, 90)], [road], asphalt) == [] == fixtures.stops([Point(0, 0)], [], asphalt)

    def test_signals(self):
        walk, ground, over = "Pedestrian Signal", "Ground Signal", "Overhead Signal"
        found = fixtures.signals([(Point(0, 3), (ground, 90)), (Point(0, 3), (walk, 180)), (Point(50, 5), (over, 0)),
                                  (Point(80, 5), ("Floodlight", 0)), (Point(90, 5), (ground, None))], [road], asphalt)
        assert len(found) == 2, found
        (c, heads, arm), (_, (high,), reach) = found
        assert arm is None and len(heads) == 2 and np.allclose(heads[0][1], (1, 0)) and not asphalt.intersects(Point(c))
        # north of the road traffic drives west (on the left), so the arm points south and the light looks east
        assert np.allclose(reach, (0, -1)) and np.allclose(high[1], (1, 0))

    def test_lamps(self):
        stop = LineString([(40, 6), (60, 6)])
        found = fixtures.lamps([road], asphalt, box(-120, 4, -80, 20), [stop])
        assert 8 <= len(found) <= 12 and {round(n[1]) for _, n in found} == {1, -1}
        for c, _ in found:
            p = Point(c)
            assert not asphalt.intersects(p) and p.distance(stop) > 8 and p.distance(box(-120, 4, -80, 20)) > .5

    def test_shapes(self):
        at, east = np.array([0., 0.]), np.array([1., 0.])
        for draw in (lambda b: fixtures.bus_stop(b, at, east, fixtures.left(east)), lambda b: fixtures.lamp_post(b, at, east),
                     lambda b: fixtures.signal(b, at, [("road", east), ("walk", -east), ("over", east)], fixtures.left(east)),
                     lambda b: fixtures.signal(b, at, [("beacon", east)]), lambda b: fixtures.pavilion(b, at),
                     lambda b: fixtures.playground(b, at, east, 14), lambda b: fixtures.fitness(b, at, east, 9)):
            bufs = {"paint": MeshBuf(), "lamp": MeshBuf()}
            draw(bufs)
            v = np.array(bufs["paint"].v + bufs["lamp"].v)
            assert 0 < v[:, 2].min() and v[:, 2].max() < 9 and np.abs(v[:, :2]).max() < 9
            assert sum(len(f) - 2 for b in bufs.values() for f in b.f) < 900


if __name__ == "__main__":
    unittest.main()
