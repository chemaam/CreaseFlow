# SPDX-License-Identifier: GPL-3.0-or-later
"""Measures of a remeshed result: the engine picks its best attempt with them and the tests check them."""

import math

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree


def _dense(segments, step):
    """(point, direction) every `step` along the segments."""
    points = []
    for a, b in segments:
        a, b = Vector(a), Vector(b)
        count = max(1, math.ceil((b - a).length / step))
        points += [(a.lerp(b, (i + 0.5) / count), (b - a).normalized()) for i in range(count)]
    return points


def _edges(verts, faces):
    pairs = {tuple(sorted(e)) for f in faces for e in zip(f, f[1:] + f[:1])}
    return [(verts[a], verts[b]) for a, b in pairs]


def line_deviation(verts, faces, lines, radius):
    """For points along `lines`: angle in degrees to the best aligned edge within `radius`, or 90 if there is none."""
    edges = _dense(_edges(verts, faces), radius * 0.5)
    tree = KDTree(len(edges))
    for i, (p, _) in enumerate(edges):
        tree.insert(p, i)
    tree.balance()
    samples = _dense([s for line in lines for s in zip(line, line[1:])], radius)
    return np.array([min((math.degrees(math.acos(min(1.0, abs(edges[i][1].dot(d)))))
                          for _, i, _ in tree.find_range(p, radius)), default=90.0) for p, d in samples])


def ridge_coverage(verts, faces, ridges, quad):
    """Share of the ridge length with an edge on top: closer than 0.12 quads and turned less than 18 degrees."""
    return float((line_deviation(verts, faces, ridges, 0.12 * quad) < 18).mean())


def distance(verts, faces, points):
    """How far the result is from the `points` of the original, leaving out the worst 1 % of them."""
    tree = BVHTree.FromPolygons([tuple(v) for v in verts], faces)
    return float(np.percentile([tree.find_nearest(p)[3] for p in points], 99))


def _normal(verts, face):
    return sum((Vector(verts[a]).cross(Vector(verts[b])) for a, b in zip(face, face[1:] + face[:1])), Vector())


def flipped(verts, faces, source_bm):
    """Faces that look away from the surface under them. Sharp edges make the nearest face ambiguous, so any near one counts."""
    source_bm.normal_update()
    tree = BVHTree.FromBMesh(source_bm)
    count = 0
    for face in faces:
        center = sum((Vector(verts[i]) for i in face), Vector()) / len(face)
        size = max((Vector(verts[a]) - Vector(verts[b])).length for a, b in zip(face, face[1:] + face[:1]))
        nearest = tree.find_nearest(center)[3]
        normal = _normal(verts, face)
        count += all(normal.dot(hit[1]) <= 0 for hit in tree.find_nearest_range(center, nearest + size * 0.1))
    return count


def square_error(verts, faces):
    """95th percentile of how far the face corners are from 90 degrees."""
    errors = []
    for f in faces:
        for a, b, c in zip(f[-1:] + f[:-1], f, f[1:] + f[:1]):
            u, v = Vector(verts[a] - verts[b]), Vector(verts[c] - verts[b])
            errors.append(abs(math.degrees(u.angle(v, 0.0)) - 90))
    return np.percentile(errors, 95)
