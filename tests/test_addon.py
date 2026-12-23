# SPDX-License-Identifier: GPL-3.0-or-later
"""Run: blender -b --factory-startup --python-exit-code 1 --python tests/test_addon.py

Registers the add-on and presses both buttons on a subdivided cube.
"""

import importlib
import os
import sys
import time

import bmesh
import bpy

repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(repo))
addon = importlib.import_module(os.path.basename(repo))  # import the repo folder as a package, like Blender does
addon.register()

mesh = bpy.data.meshes.new("box")
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=2.0)
bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=9, use_grid_fill=True)
bm.to_mesh(mesh)
bm.free()
obj = bpy.data.objects.new("box", mesh)
obj.scale = (3, 3, 3)  # the world-space AO distance must still work on a scaled object
bpy.context.scene.collection.objects.link(obj)
bpy.context.view_layer.objects.active = obj
bpy.context.scene.creaseflow.target_faces = 1000

assert bpy.ops.creaseflow.analyze() == {'FINISHED'}
assert mesh.color_attributes.active_color_name == "crease_score"
sharp = sum(a.value for a in mesh.attributes["sharp_edge"].data)
print(f"addon: {sharp} sharp edges")
assert sharp == 12 * 10, sharp  # 12 cube edges, 10 segments each

assert bpy.ops.creaseflow.remesh() == {'FINISHED'}  # without a window it waits until it is done
result = bpy.context.view_layer.objects.active
print(f"addon: active is {result.name} with {len(result.data.polygons)} faces")
assert result.name == "box_CreaseFlow" and result.select_get() and not obj.select_get()
assert 800 < len(result.data.polygons) < 1250
assert max(abs(c) for v in result.data.vertices for c in v.co) > 2.95, "the result must be as large as the scaled original"

# The steps of the button in a window: start, wait, and finish even if the original is gone by then.
Remesh = addon.CREASEFLOW_OT_remesh
bpy.context.view_layer.objects.active = obj
bpy.context.scene.creaseflow.clean_noise = 0.5
task = addon.RemeshTask(bpy.context)
assert task.job.process.args[-1] == "0.5", task.job.process.args
bpy.data.objects.remove(obj)
while (made := task.poll(bpy.context)) is None:
    assert task.text().startswith("CreaseFlow"), task.text()
    time.sleep(0.05)
assert made.name.startswith("box_CreaseFlow") and bpy.context.view_layer.objects.active == made
assert Remesh.message(made, 1000)[0] == 'INFO'
made["creaseflow_kept_pieces"] = 2
kind, text = Remesh.message(made, 1000)
assert kind == 'WARNING' and "2" in text, text

# A model without faces gives an error message and nothing else.
empty = bpy.data.objects.new("empty", bpy.data.meshes.new("empty"))
bpy.context.scene.collection.objects.link(empty)
bpy.context.view_layer.objects.active = empty
count = len(bpy.data.objects)
try:
    bpy.ops.creaseflow.remesh()
except RuntimeError as err:
    assert "superficie" in str(err), err
else:
    raise AssertionError("expected an error")
assert len(bpy.data.objects) == count

addon.unregister()
assert not hasattr(bpy.types.Scene, "creaseflow")
print("OK")
