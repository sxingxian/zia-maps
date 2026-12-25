"""Landmarks keep their own shape at every level, with far fewer faces from afar."""
import os
import sys
import unittest
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
import landmarks  # noqa: E402
from mesh import MeshBuf  # noqa: E402
from shapely.geometry import Point, box  # noqa: E402


class Landmarks(unittest.TestCase):
    def setUp(self):
        dome = ({"h": 38, "z0": 0, "shell": True}, Point(0, 0).buffer(45))
        trunk = ({"h": 40, "z0": 0, "m": "grass"}, Point(200, 0).buffer(4))
        wheel = box(395, -80, 405, 80)
        slices = [({"h": 80 + k * 10, "z0": 10}, box(396, k * 10, 404, k * 10 + 9)) for k in range(7)]
        self.plain = ({"h": 20, "z0": 0}, box(600, 0, 620, 20))
        self.out, self.special = landmarks.sort_out([dome, trunk, *slices, self.plain], [wheel])

    def test_found(self):
        self.assertEqual(sorted(k for k, _, _ in self.special), ["dome", "tower", "wheel"])
        self.assertEqual(self.out, [self.plain])

    def test_far_is_lighter(self):
        for kind, _, shape in self.special:
            near, far = [defaultdict(MeshBuf) for _ in range(2)]
            landmarks.DRAW[kind](near, *shape)
            landmarks.DRAW[kind](far, *shape, far=True)
            faces = [sum(len(b.f) for b in bufs.values()) for bufs in (near, far)]
            self.assertLess(0, faces[1])
            self.assertLess(faces[1] * 4, faces[0], kind)
            tops = [max(v[2] for b in bufs.values() for v in b.v) for bufs in (near, far)]
            self.assertAlmostEqual(tops[0], tops[1], delta=4)


if __name__ == "__main__":
    unittest.main()
