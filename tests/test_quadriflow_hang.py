# SPDX-License-Identifier: GPL-3.0-or-later
"""Run: blender -b --factory-startup --python-exit-code 1 --python tests/test_quadriflow_hang.py

Slow (about a minute): uses a cube on which QuadriFlow hangs with seeds 0 and 1 at 3000 faces.
"""

import os
import sys
import time

import bmesh
import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import analysis  # noqa: E402

bm = bmesh.new()
bmesh.ops.create_cube(bm, size=2.0)
bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=19, use_grid_fill=True)
sharp = [e for e in bm.edges if e.calc_face_angle(0.0) > 1.0]
bmesh.ops.bevel(bm, geom=sharp + list({v for e in sharp for v in e.verts}),
                offset=0.15, segments=1, profile=0.5, affect='EDGES')
analysis.analyze(bm, rays=32, distance=0.3)
mesh = bpy.data.meshes.new("hang_cube")
bm.to_mesh(mesh)
bm.free()
obj = bpy.data.objects.new("hang_cube", mesh)
bpy.context.scene.collection.objects.link(obj)
objects_before = len(bpy.data.objects)

# One try: the hang must be detected and reported, not freeze Blender.
t = time.time()
try:
    analysis.remesh(obj, target_faces=3000, timeout=20, tries=1)
    raise AssertionError("seed 0 was expected to hang on this cube")
except RuntimeError as err:
    print(f"hang detected after {time.time() - t:.0f} s: {err}")
    assert "did not finish" in str(err)
assert len(bpy.data.objects) == objects_before, "a failed remesh must not leave objects behind"

# Three tries: recovers by moving on to another seed.
t = time.time()
result = analysis.remesh(obj, target_faces=3000, timeout=20, tries=3)
print(f"recovered in {time.time() - t:.0f} s: {len(result.data.polygons)} quads")
assert all(len(p.vertices) == 4 for p in result.data.polygons)
print("OK")
