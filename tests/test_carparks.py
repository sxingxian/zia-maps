"""Car parks get their ground from HDB's outlines, or from the lanes alone, and bays only where one fits."""
import os
import sys
import unittest

import shapely
from shapely.geometry import LineString, Point, Polygon, box

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
import carparks

none = Polygon()


class CarParks(unittest.TestCase):
    def test_open(self):
        lane = LineString([(0, 0), (60, 0)])
        bay = lambda rows: [Polygon(b) for r in rows for b in r]

        # a lane alone: a row on each side, on asphalt, clear of the lane and of each other
        ground, rows = carparks.lay_out([lane], [], [], [], none, [], [])
        boxes = bay(rows)
        assert len(rows) == 2 and 44 <= len(boxes) <= 48, (len(rows), len(boxes))
        assert all(ground.covers(b.buffer(-.05)) and b.distance(lane) > 2.4 for b in boxes)
        assert shapely.union_all(boxes).area > .99 * sum(b.area for b in boxes)

        # a building and a road in the way: no bays there
        block, road = box(20, 2, 40, 12), box(-5, -12, 65, -4)
        ground, rows = carparks.lay_out([lane], [], [], [], block, [road], [])
        assert all(not b.buffer(-.1).intersects(block.union(road)) for b in bay(rows)) and len(bay(rows)) > 10
        assert ground.intersection(block).area == 0

        # HDB's outline, in loose pieces with small gaps, and an island in it: its ground, without the island
        ring = [LineString([(-2, -10), (62, -10)]), LineString([(62, -9.7), (62, 10), (-2, 10), (-2, -9.8)])]
        island = LineString([(30, 5), (34, 5), (34, 8), (30, 8), (30, 5)])
        ground, rows = carparks.lay_out([], [lane], [], [*ring, island], none, [], [])
        assert 1150 < ground.area < 1290 and not ground.contains(Point(32, 6.5)) and len(bay(rows)) > 30, ground.area
        # the roof of a multistorey one, with nothing in the way
        assert len(bay(carparks.bays([lane], box(-2, -10, 62, 10), []))) > 40
        # an ordinary service road outside a known car park gets nothing
        assert carparks.lay_out([], [lane], [], [], none, [], [])[0].area == 0

    def test_multistorey(self):
        is_ = lambda area=2000, **t: carparks.decked(t, area)
        assert is_(building="parking") and is_(building="yes", amenity="parking") and is_(building="yes", parking="multi-storey")
        assert is_(building="yes", name="Block 12 Multi-Storey Car Park")
        assert not is_(building="garage", area=30) and not is_(building="yes", amenity="parking", parking="underground") and not is_(building="apartments")
