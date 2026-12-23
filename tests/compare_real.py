"""Remesh a real model, print how good every piece is and render original and result side by side.
The result is also written beside the image, as a .blend.

blender -b --factory-startup MODEL.blend --python tests/compare_real.py -- OBJECT FACES IMAGE.png [x,y,z,zoom ...]

Each x,y,z,zoom is a view: the direction the camera is in, and how close. MODEL.blend is not modified.
"""
import os
import sys
import time

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
import engine
import quality
import ridges


def report(find=ridges.find, remesh_piece=engine._remesh_piece):
    """Make the engine print the measures of every piece, against the lines it was given."""
    found, rows = [], []

    def spy(bm, quad):
        lines, cavity_lines = find(bm, quad)
        found.append((lines, quad))
        return lines, cavity_lines

    def measured(bm, target, timeout):
        start = time.time()
        verts, faces = remesh_piece(bm, target, timeout)
        lines, quad = found.pop()
        tree = BVHTree.FromPolygons([tuple(v) for v in verts], faces)
        far = max(tree.find_nearest(v.co)[3] for v in bm.verts)  # the piece has size 1
        covered = quality.ridge_coverage(verts, faces, lines, quad) if lines else 1.0
        length = sum(ridges._length(line) for line in lines) / quad
        rows.append((target, len(faces), covered, length, quality.flipped(verts, faces, bm), far))
        print("piece %d: asked %d got %d, ridges %.0f quads covered %.2f, flipped %d, farthest point %.3f, %.0f s"
              % (len(rows), target, len(faces), length, covered, rows[-1][4], far, time.time() - start), flush=True)
        return verts, faces

    ridges.find, engine._remesh_piece = spy, measured
    return rows


def picture(objects, views, path, size=1000):
    scene = bpy.context.scene
    for o in scene.objects:
        o.hide_render = True
    camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    scene.collection.objects.link(camera)
    scene.camera = camera
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Standard"
    scene.display.shading.color_type = "OBJECT"
    corners = np.array([(objects[0].matrix_world @ Vector(c))[:] for c in objects[0].bound_box])
    center, extent = Vector((corners.min(0) + corners.max(0)) / 2), float(np.linalg.norm(np.ptp(corners, axis=0)))
    camera.data.type, camera.data.clip_end = "ORTHO", extent * 10
    rows = []
    for x, y, z, zoom in views:
        toward = Vector((x, y, z)).normalized()
        camera.location = center + toward * extent * 3
        camera.rotation_euler = (-toward).to_track_quat("-Z", "Y").to_euler()
        camera.data.ortho_scale = extent / zoom
        row = []
        for o in objects:
            wire = o.copy()
            wire.data = o.data.copy()
            scene.collection.objects.link(wire)
            modifier = wire.modifiers.new("wire", "WIREFRAME")
            modifier.thickness = extent * 0.0012 / zoom
            modifier.use_even_offset = False  # it shoots spikes out of very thin triangles
            wire.color, o.color = (0.02, 0.05, 0.4, 1), (0.78, 0.78, 0.78, 1)
            wire.hide_render = o.hide_render = False
            scene.render.filepath = path
            bpy.ops.render.render(write_still=True)
            bpy.data.objects.remove(wire)
            o.hide_render = True
            image = bpy.data.images.load(path)
            pixels = np.empty(len(image.pixels), np.float32)
            image.pixels.foreach_get(pixels)
            bpy.data.images.remove(image)
            row.append(pixels.reshape(size, size, 4))
        rows.append(np.concatenate(row, 1))
    sheet = np.concatenate(rows[::-1], 0)
    image = bpy.data.images.new("sheet", sheet.shape[1], sheet.shape[0])
    image.pixels.foreach_set(sheet.ravel())
    image.filepath_raw, image.file_format = path, "PNG"
    image.save()


name, faces, path, *views = sys.argv[sys.argv.index("--") + 1:]
source = bpy.data.objects[name]
rows, start = report(), time.time()
result = engine.remesh(source, int(faces))
table = np.array(rows, float)
quads = np.mean([len(p.vertices) == 4 for p in result.data.polygons])
print("TOTAL %d pieces (+ %d kept as they were), asked %s got %d faces, %.1f%% quads, ridges covered %.3f, flipped %d, farthest point %.3f, %.0f s"
      % (len(rows), result["creaseflow_kept_pieces"], faces, len(result.data.polygons), 100 * quads,
         (table[:, 2] * table[:, 3]).sum() / max(table[:, 3].sum(), 1e-9), table[:, 4].sum(), table[:, 5].max(),
         time.time() - start), flush=True)
bpy.data.libraries.write(os.path.splitext(path)[0] + ".blend", {source, result})  # to look at it closer
picture([source, result], [tuple(map(float, v.split(","))) for v in views] or [(1, -1, 0.6, 1)], path)
