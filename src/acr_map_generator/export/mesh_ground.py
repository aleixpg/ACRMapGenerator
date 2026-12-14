"""Heights on the ground as it is built: the triangles of the stage's collision mesh, with its ditches, verges and road,
where the terrain model (even with the banks shaped) has the land as it was. For what is put on that ground piece by
piece (the rally day's signs, bales, people): some thousand points against a mesh of some million triangles."""

from __future__ import annotations

import numpy as np

CELL = 2.0  # m: the grid that finds the triangles near the points
CHUNK = 2_000_000  # point-triangle pairs at a time


class MeshGround:
    """pos (n, 3), prims {material: (m, 3) indices}: the collision mesh in the Stage IR's frame (x east, y up, z south of
    `origin` E, N)."""

    def __init__(self, pos: np.ndarray, prims: dict[str, np.ndarray], origin):
        self.pos, self.tri = np.asarray(pos, float), np.vstack([np.asarray(v).reshape(-1, 3) for v in prims.values()])
        self.origin = origin

    def height(self, xy, near) -> np.ndarray:
        """The ground's height at each point (E, N): of the surfaces over it the one nearest to `near` (a road over
        another), NaN where there is none."""
        p = np.atleast_2d(np.asarray(xy, float))[:, :2]
        q = np.column_stack([p[:, 0] - self.origin[0], self.origin[1] - p[:, 1]])
        near = np.broadcast_to(np.asarray(near, float), len(q))
        out = np.full(len(q), np.nan)
        if not len(q):
            return out
        k = self._beside(q)
        a, b, c = (self.pos[self.tri[k, j]] for j in range(3))
        u, v = b - a, c - a
        den = u[:, 0] * v[:, 2] - u[:, 2] * v[:, 0]
        flat = np.abs(den) > 1e-9  # not upright: that has no height
        k, a, u, v, den = k[flat], a[flat], u[flat], v[flat], den[flat]
        n = max(1, CHUNK // max(len(k), 1))
        for i in range(0, len(q), n):
            w = q[i : i + n, None] - a[None, :, [0, 2]]
            s = (w[..., 0] * v[:, 2] - w[..., 1] * v[:, 0]) / den
            t = (u[:, 0] * w[..., 1] - u[:, 2] * w[..., 0]) / den
            j, f = np.nonzero((s >= -1e-6) & (t >= -1e-6) & (s + t <= 1 + 1e-6))
            y = a[f, 1] + s[j, f] * u[f, 1] + t[j, f] * v[f, 1]
            d = np.abs(y - near[i + j])
            o = np.argsort(-d, kind="stable")  # the nearest last: it stays
            out[i + j[o]] = y[o]
        return out

    def _beside(self, q: np.ndarray) -> np.ndarray:
        """The triangles whose box, to the grid's cell, has a point in it."""
        lo = q.min(0)
        size = ((q.max(0) - lo) // CELL).astype(int) + 1
        count = np.zeros(size + 1, np.int32)  # summed up over both axes: the points in a box by its corners
        np.add.at(count, tuple(((q - lo) // CELL).astype(int).T + 1), 1)
        count = count.cumsum(0).cumsum(1)
        box = []
        for axis, low, n in ((0, lo[0], size[0]), (2, lo[1], size[1])):
            # each vertex's cell, one past the grid at either end; then each triangle's first and last
            c = np.clip(np.floor((self.pos[:, axis] - low) / CELL), -1, n).astype(np.int32) + 1
            i, j, k = (c[self.tri[:, v]] for v in range(3))
            box += [np.maximum(np.minimum(np.minimum(i, j), k) - 1, 0), np.minimum(np.maximum(np.maximum(i, j), k), n)]
        x0, x1, z0, z1 = box
        return np.flatnonzero(count[x1, z1] - count[x0, z1] - count[x1, z0] + count[x0, z0] > 0)
