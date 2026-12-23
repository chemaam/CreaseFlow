# SPDX-License-Identifier: GPL-3.0-or-later
"""Run: blender -b --factory-startup --python-exit-code 1 --python tests/test_engine.py"""

import math
import os
import sys
from collections import Counter

import bmesh
import numpy as np

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))]
import engine  # noqa: E402
import quality  # noqa: E402
import ridges  # noqa: E402
import shapes  # noqa: E402


def arrays(bm):
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.verts.index_update()
    return (np.array([v.co[:] for v in bm.verts]),
            np.array([[v.index for v in f.verts] for f in bm.faces]))


def edge_uses(faces):
    return Counter(frozenset(e) for f in faces for e in zip(f, f[1:] + f[:1]))


def test_plain_sphere():
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=5, radius=1.0)
    verts, tris = arrays(bm)
    bm.free()
    assert len(tris) == 5120
    out, faces = engine.run(verts, tris, triangles=4000)
    quads = sum(len(f) == 4 for f in faces) / len(faces)
    assert len(faces) > 500 and quads > 0.95, (len(faces), quads)
    assert set(edge_uses(faces).values()) == {2}, "the sphere must stay closed and manifold"
    assert np.abs(np.linalg.norm(out, axis=1) - 1.0).max() < 0.02


def test_bad_input():
    for verts, tris in ((np.zeros((0, 3)), np.zeros((0, 3), int)),
                        (np.zeros((3, 3)), np.array([[0, 1, 2]]))):
        try:
            engine.run(verts, tris, triangles=1000)
        except RuntimeError as err:
            assert str(err)
        else:
            raise AssertionError("an unusable mesh must raise RuntimeError")


def test_timeout():
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=5, radius=1.0)
    verts, tris = arrays(bm)
    bm.free()
    try:
        engine.run(verts, tris, triangles=200000, timeout=0.2)
    except RuntimeError as err:
        assert "did not finish" in str(err)
    else:
        raise AssertionError("expected a timeout")


def quad_size(bm, faces):
    return math.sqrt(sum(f.calc_area() for f in bm.faces) / faces)


def test_ridges_covered():
    bm = shapes.beveled_cube()
    lines, _ = ridges.find(bm, quad_size(bm, 1500))
    out, faces = engine.run(*arrays(bm), triangles=6900, ridges=lines)
    coverage = quality.ridge_coverage(out, faces, lines, quad_size(bm, len(faces)))
    bad = quality.flipped(out, faces, bm)
    print("cube:", len(faces), "faces, coverage", round(coverage, 3), "flipped", bad)
    # engine.remesh repairs the few flipped faces that may be left.
    assert coverage >= 0.90 and bad <= len(faces) * 0.01


def test_close_ridges():
    """A plate thinner than half a quad: its two rims are closer together than one face."""
    side, thick = 1.0, 0.045
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bmesh.ops.scale(bm, vec=(side, side, thick / 2), verts=bm.verts)
    corners = [(-side, -side), (side, -side), (side, side), (-side, side), (-side, -side)]
    lines = [np.array([(x, y, z) for x, y in corners]) for z in (-thick / 2, thick / 2)]
    out, faces = engine.run(*arrays(bm), triangles=3000, ridges=lines, timeout=30)
    bad = quality.flipped(out, faces, bm)
    coverage = quality.ridge_coverage(out, faces, lines, quad_size(bm, len(faces)))
    print("plate:", len(faces), "faces, flipped", bad, "coverage", round(coverage, 3))
    assert len(faces) > 200 and coverage >= 0.90 and bad <= len(faces) * 0.01


def test_cavity_direction():
    """A cavity line only turns the flow: the edges next to it run along it."""
    bm = shapes.sphere()
    verts, tris = arrays(bm)
    angles = np.linspace(0, 2 * math.pi, 65)
    ring = np.stack([0.5 * np.cos(angles), 0.5 * np.sin(angles), np.full(65, math.sqrt(0.75))], 1)
    ring = ring @ np.array([[1, 0, 0], [0, 0.8, 0.6], [0, -0.6, 0.8]])
    deviation = []
    for cavities in ([], [ring]):
        out, faces = engine.run(verts, tris, triangles=6000, cavities=cavities)
        deviation.append(quality.line_deviation(out, faces, [ring], 0.8 * quad_size(bm, len(faces))).mean())
    print("ring deviation without and with the line:", np.round(deviation, 1))
    assert deviation[1] < 8 and deviation[1] < deviation[0] * 0.5  # a full closed loop measured 7 in the prototype


if __name__ == "__main__":
    wanted = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    for name, test in list(globals().items()):
        if name.startswith("test_") and (not wanted or name in wanted):
            test()
            print("ok", name, flush=True)
