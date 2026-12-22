# SPDX-License-Identifier: GPL-3.0-or-later
"""blender -b --factory-startup --python-exit-code 1 --python tests/test_projection.py"""
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from projection import SurfaceProjector  # noqa: E402


def wall(offset):
    """2 x 2 plate, 0.02 thick (top z=+0.01, bottom z=-0.01), moved by `offset`."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1.0)
    obj = bpy.context.object
    obj.scale = (2.0, 2.0, 0.02)
    obj.location = offset
    return obj


for offset in ((0.0, 0.0, 0.0), (250000.0, 4100000.0, 600.0)):  # local + georeferenced-like
    off = np.array(offset)
    proj = SurfaceProjector(wall(offset))
    # Points inside the wall, closer to the BOTTOM face, but whose normal says TOP.
    P = np.array([[x, y, -0.005] for x in (-0.5, 0.0, 0.5) for y in (-0.5, 0.5)]) + off
    N = np.tile([0.0, 0.0, 1.0], (len(P), 1))
    Q, ok = proj.project(P, N)
    assert ok.all(), ok
    z = Q[:, 2] - off[2]
    assert np.allclose(z, 0.01, atol=1e-4), f"landed on wrong side: {z}"
    assert np.allclose(Q[:, :2], P[:, :2], atol=1e-4), "moved sideways"
    # Same points with normal -Z must go to the bottom face.
    Q2, ok2 = proj.project(P, -N)
    assert ok2.all() and np.allclose(Q2[:, 2] - off[2], -0.01, atol=1e-4), Q2[:, 2] - off[2]
    # A point whose normal fits no face nearby (sideways, far) must fail, not snap.
    Q3, ok3 = proj.project([[0.0, 0.0, 5.0] + off], [[1.0, 0.0, 0.0]], max_dist=0.5)
    assert not ok3.any(), "should have refused"

print("test_projection: OK")
