# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from quad-retopology (scripts/blender_io.py, SurfaceProjector),
# Copyright (c) 2026 YILING0013, MIT License - see THIRD_PARTY_LICENSES.md.
"""Normal-aware projection of points onto a target mesh surface.

Unlike a plain nearest-point snap (what Shrinkwrap "Nearest Surface Point"
does), a point only lands on a face whose normal agrees with its own, so
on thin walls it does not jump to the opposite side.
"""
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def _target_triangles(obj):
    """World-space vertices (n,3) float64 and triangles (m,3) of the evaluated mesh."""
    dg = bpy.context.evaluated_depsgraph_get()
    oe = obj.evaluated_get(dg)
    me = oe.to_mesh()
    try:
        me.calc_loop_triangles()
        co = np.empty(len(me.vertices) * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        tri = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("vertices", tri)
        M = np.array(oe.matrix_world, dtype=np.float64)
        V = co.reshape(-1, 3).astype(np.float64) @ M[:3, :3].T + M[:3, 3]
        return V, tri.reshape(-1, 3)
    finally:
        oe.to_mesh_clear()


class SurfaceProjector:
    """Projects points onto `target_obj` along their normals.

    For each point: ray cast along +N and -N (up to max_dist), keep the closest
    hit whose face normal agrees with N; else nearest point under the same
    normal test; else fail (ok=False, caller keeps the old position).
    """

    def __init__(self, target_obj, max_dist=None, normal_cos=0.25):
        V, T = _target_triangles(target_obj)
        if not np.isfinite(V).all():
            bad = int(np.nonzero(~np.isfinite(V))[0][0])
            raise ValueError(f"{target_obj.name}: non-finite coordinate at vertex {bad}")
        if not len(T):
            raise ValueError(f"{target_obj.name} has no faces to project onto")
        # BVHTree is single precision: build it around a local origin so far-away
        # scans (georeferenced drone data) keep their small details.
        self.origin = ((V.min(axis=0) + V.max(axis=0)) * 0.5).astype(np.float32).astype(np.float64)
        self.bvh = BVHTree.FromPolygons([tuple(p) for p in V - self.origin], T.tolist(), all_triangles=True)
        n = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
        self.tri_n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)
        self.max_dist = max_dist
        self.normal_cos = normal_cos
        self.sign = 1.0

    def calibrate(self, P, N, samples=2000):
        """Flip the normal test if the points' normals point opposite to the target's."""
        idx = np.linspace(0, len(P) - 1, min(samples, len(P))).astype(int)
        dots = []
        for i in idx:
            loc, _, ti, _ = self.bvh.find_nearest(Vector(P[i] - self.origin))
            if loc is not None:
                dots.append(float(np.dot(self.tri_n[ti], N[i])))
        self.sign = 1.0 if (not dots or np.median(dots) >= 0) else -1.0
        return self.sign

    def project(self, P, N, max_dist=None):
        """P, N: (k,3) world positions and unit normals -> (projected (k,3), ok (k,) bool)."""
        md = max_dist if max_dist is not None else (self.max_dist or 1e30)
        P = np.asarray(P, dtype=np.float64)
        N = np.asarray(N, dtype=np.float64)
        out = P.copy()
        ok = np.zeros(len(P), dtype=bool)
        cs = self.normal_cos
        # shortcut: one Python call per point; fine for QuadriFlow outputs (~tens of k verts), vectorize if it gets slow.
        for i in range(len(P)):
            p = Vector(P[i] - self.origin)
            n = Vector(N[i])
            best, bd = None, None
            for d in (n, -n):
                loc, _, ti, dist = self.bvh.ray_cast(p, d, md)
                if loc is not None and self.sign * float(np.dot(self.tri_n[ti], N[i])) >= cs:
                    if bd is None or dist < bd:
                        best, bd = loc, dist
            if best is None:
                loc, _, ti, _ = self.bvh.find_nearest(p, md)
                if loc is not None and self.sign * float(np.dot(self.tri_n[ti], N[i])) >= cs:
                    best = loc
            if best is not None:
                out[i] = self.origin + np.asarray(best)
                ok[i] = True
        return out, ok
