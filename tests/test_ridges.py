# SPDX-License-Identifier: GPL-3.0-or-later
"""Run: blender -b --factory-startup --python-exit-code 1 --python tests/test_ridges.py"""

import math
import os
import sys

import numpy as np
from mathutils import Vector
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


if __name__ == "__main__":
    wanted = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    for name, test in list(globals().items()):
        if name.startswith("test_") and (not wanted or name in wanted):
            test()
            print("ok", name, flush=True)
