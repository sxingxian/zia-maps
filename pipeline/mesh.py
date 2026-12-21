"""Triangle buffers: one per material per tile, with a colour per vertex."""
import mapbox_earcut as earcut
import numpy as np


class MeshBuf:
    def __init__(self):
        self.v, self.f, self.c = [], [], []

    def empty(self):
        return not self.f

    def add_poly(self, poly, z, col=(1, 1, 1), down=False):
        """A flat polygon (holes allowed) at height z, facing up (or down for the underside of a part)."""
        rings = [poly.exterior, *poly.interiors]
        pts = [np.asarray(r.coords[:-1], dtype=np.float64) for r in rings]
        pts = [p for p in pts if len(p) >= 3]
        if not pts:
            return
        flat = np.concatenate(pts)
        ends = np.cumsum([len(p) for p in pts]).astype(np.uint32)
        tri = earcut.triangulate_float64(flat, ends)
        if len(tri) == 0:
            return
        t = tri.reshape(-1, 3)
        # Earcut doesn't promise a winding: turn every triangle to face up (or down), or the phone
        # (which draws front faces only) would show holes where a roof or lake should be.
        a, b, c = flat[t[:, 0]], flat[t[:, 1]], flat[t[:, 2]]
        cross = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        wrong = cross > 0 if down else cross < 0
        t[wrong] = t[wrong][:, ::-1]
        base = len(self.v)
        self.v.extend((float(x), float(y), z) for x, y in flat)
        self.c.extend([col] * len(flat))
        self.f.extend(map(tuple, (t + base).tolist()))

    def add_walls(self, poly, z0, z1, col):
        """Vertical walls around every ring. Exterior counter-clockwise and holes clockwise, so walls face out."""
        if z1 - z0 < 0.05:
            return
        for ring in [poly.exterior, *poly.interiors]:
            c = ring.coords
            for (x0, y0), (x1, y1) in zip(c[:-1], c[1:]):
                b = len(self.v)
                self.v.extend([(x0, y0, z0), (x1, y1, z0), (x1, y1, z1), (x0, y0, z1)])
                self.c.extend([col] * 4)
                self.f.append((b, b + 1, b + 2, b + 3))

    def add_faces(self, verts, faces, col):
        """Arbitrary faces (roof slopes, gable ends, domes): verts as (x, y, z), faces as index tuples."""
        b = len(self.v)
        self.v.extend(tuple(map(float, v)) for v in verts)
        self.c.extend([col] * len(verts))
        self.f.extend(tuple(i + b for i in f) for f in faces)
