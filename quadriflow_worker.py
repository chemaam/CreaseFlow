# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs QuadriFlow in a separate background Blender, so a hang can be killed without freezing the user's Blender.

Usage (see analysis._quadriflow_isolated):
  blender -b --factory-startup --python-exit-code 3 --python quadriflow_worker.py -- IN.npz OUT.npz FACES SEED
"""

import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analysis  # noqa: E402

src, dst, faces, seed = sys.argv[sys.argv.index("--") + 1:]
with np.load(src) as data:
    mesh = analysis.mesh_from_arrays("quadriflow", data)
obj = bpy.data.objects.new("quadriflow", mesh)
bpy.context.scene.collection.objects.link(obj)
with bpy.context.temp_override(object=obj, active_object=obj,
                               selected_objects=[obj], selected_editable_objects=[obj]):
    result = bpy.ops.object.quadriflow_remesh(target_faces=int(faces), seed=int(seed), mode='FACES',
                                              use_preserve_sharp=True, use_preserve_boundary=True,
                                              use_mesh_symmetry=False)
if result != {'FINISHED'}:
    raise RuntimeError("QuadriFlow refused the mesh")  # --python-exit-code turns this into exit code 3
np.savez(dst, **analysis.mesh_to_arrays(obj.data))
