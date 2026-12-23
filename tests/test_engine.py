# SPDX-License-Identifier: GPL-3.0-or-later
"""Run: blender -b --factory-startup --python-exit-code 1 --python tests/test_engine.py"""

import os
import sys
from collections import Counter

import bmesh
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import engine  # noqa: E402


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


if __name__ == "__main__":
    wanted = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    for name, test in list(globals().items()):
        if name.startswith("test_") and (not wanted or name in wanted):
            test()
            print("ok", name, flush=True)
