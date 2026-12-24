# SPDX-License-Identifier: GPL-3.0-or-later
"""Run: blender -b --factory-startup --python-exit-code 1 --python tests/test_ridges.py"""

import math
import os
import sys

import bmesh
import numpy as np
from mathutils import Matrix, Vector
from mathutils.geometry import intersect_point_line

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))]
import ridges  # noqa: E402
import shapes  # noqa: E402


def to_segment(p, a, b):
    t = min(1.0, max(0.0, intersect_point_line(p, a, b)[1])) if (b - a).length else 0.0
    return (p - a.lerp(b, t)).length


def to_lines(p, lines):
    return min(to_segment(p, Vector(a), Vector(b)) for line in lines for a, b in zip(line, line[1:]))


def quad_size(bm, faces):
    return math.sqrt(sum(f.calc_area() for f in bm.faces) / faces)


def test_open_borders():
    """Where the model ends there must be a loop, even though nothing is sharp there."""
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, segments=48, radius1=0.5, radius2=0.5, depth=3, cap_ends=False)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    found, _ = ridges.find(bm, 0.1)
    assert len(found) == 2 and all(np.allclose(line[0], line[-1]) for line in found), len(found)
    assert sorted(round(float(line[:, 2].mean()), 3) for line in found) == [-1.5, 1.5]


def test_beveled_cube():
    bm = shapes.beveled_cube()
    quad = quad_size(bm, 1500)
    count = len(bm.verts)
    lines, _ = ridges.find(bm, quad)
    assert len(bm.verts) == count, "the model must not change"
    ideal = shapes.cube_edges()
    far = max(min(to_segment(Vector(p), a, b) for a, b in ideal) for line in lines for p in line)
    assert far < 0.1, far
    samples = [a.lerp(b, (i + 0.5) / 20) for a, b in ideal for i in range(20)]
    covered = np.mean([to_lines(p, lines) < quad for p in samples])
    assert covered >= 0.9, covered
    ends = [Vector(p) for line in lines for p in (line[0], line[-1])]
    corners = {tuple(p) for edge in ideal for p in edge}
    loose = max(min((end - Vector(c)).length for c in corners) for end in ends)
    assert loose < 2 * quad, f"every line must run from corner to corner, one ends {loose:.2f} away"


def test_sharp_edges():
    """Edges without any bevel, where the two faces share no direction at all."""
    bm = shapes.stepped_cylinder()
    lines, _ = ridges.find(bm, quad_size(bm, 1500))
    for radius, z in ((1.0, 0.0), (1.0, -1.0), (0.5, 1.0)):
        ring = [Vector((radius * math.cos(a), radius * math.sin(a), z)) for a in np.linspace(0, 2 * math.pi, 24, False)]
        covered = np.mean([to_lines(p, lines) < 0.08 for p in ring]) if lines else 0
        assert covered >= 0.9, (radius, z, covered)
    assert len(lines) == 3, len(lines)


def test_saddle():
    bm = shapes.stepped_cylinder()
    _, cavities = ridges.find(bm, quad_size(bm, 1500))
    ring = [Vector((0.55 * math.cos(a), 0.55 * math.sin(a), 0.05)) for a in np.linspace(0, 2 * math.pi, 24, False)]
    covered = np.mean([to_lines(p, cavities) < 0.15 for p in ring]) if cavities else 0
    assert covered >= 0.9, covered


def test_sphere():
    for faces in (300, 1500):
        bm = shapes.sphere()
        lines, cavities = ridges.find(bm, quad_size(bm, faces))
        assert not lines and not cavities, (faces, len(lines), len(cavities))


def test_continuous():
    bm = shapes.beveled_cylinder()
    lines, _ = ridges.find(bm, quad_size(bm, 1500))
    assert len(lines) == 2, len(lines)
    for line in lines:
        assert np.allclose(line[0], line[-1]), "a ring must repeat its first point"
        assert abs(np.linalg.norm(np.diff(line, axis=0), axis=1).sum() - 2 * math.pi * 0.97) < 0.3


def test_rough_rim():
    """The corner of a scan with a cut base: sharp in some places, chipped in others, but one single rim."""
    bm = shapes.rough_rim()
    quad = 0.08
    found, _ = ridges.find(bm, quad)
    segments = np.concatenate([np.stack([x[:-1], x[1:]], 1) for x in found])
    angles = np.arange(720) * math.tau / 720
    rim = np.stack([np.cos(angles), np.sin(angles), angles * 0], 1)
    share = (ridges.on_segments(rim, segments)[1] < 0.4 * quad).mean()
    print("rough rim: lines", len(found), "share of the rim with a line %.2f" % share)
    assert share > 0.95, "the line of a chipped corner must not have gaps"


def test_fine_detail():
    """Two edges closer together than a face ask for smaller faces; corners where edges meet do not."""
    quad = 0.1
    square = np.array([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 0)], float)
    assert len(ridges.fine_detail([square], quad)) == 0, "a plain square has no fine detail"
    corner = [np.array([(0, 0, 0), (1, 0, 0)], float), np.array([(1, 0, 0), (2, 0, 0)], float), np.array([(1, 0, 0), (1, 1, 0)], float)]
    assert len(ridges.fine_detail(corner, quad)) == 0, "lines that meet are not a thin wall"
    wall = ridges.fine_detail([square, square + (0, 0, 0.07)], quad)
    assert len(wall) and np.allclose(wall[:, 3], 0.7, atol=0.02), wall[:, 3]
    thin = ridges.fine_detail([square, square + (0, 0, 0.01)], quad)
    assert np.allclose(thin[:, 3], ridges.SMALLEST)


def test_wedge():
    """The thinner the wedge, the clearer its edge has to be on the map."""
    quad = 0.08
    for degrees in (90, 45, 25):
        bm = bmesh.new()
        height = math.tan(math.radians(degrees / 2))
        bmesh.ops.create_cone(bm, segments=96, radius1=1, radius2=0, depth=height)
        bmesh.ops.create_cone(bm, segments=96, radius1=0, radius2=1, depth=height, matrix=Matrix.Translation((0, 0, -height)))
        bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if len(f.verts) > 4], context="FACES_ONLY")
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        even = ridges._even_copy(bm, 0.6 * quad)
        ridge, _ = ridges.measure(even, quad)
        rim = [ridge[v.index] for v in even.verts if v.co.xy.length > 0.9999]
        print("wedge of", degrees, "degrees: map on the edge %.2f" % np.percentile(rim, 10))
        assert np.percentile(rim, 10) > 2 * ridges.RIDGE, "a line must be drawn there without doubt"


if __name__ == "__main__":
    wanted = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    for name, test in list(globals().items()):
        if name.startswith("test_") and (not wanted or name in wanted):
            test()
            print("ok", name, flush=True)
