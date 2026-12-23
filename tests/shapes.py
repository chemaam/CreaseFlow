# SPDX-License-Identifier: GPL-3.0-or-later
"""Generated test shapes, all triangulated."""

import math

import bmesh
from mathutils import Matrix, Vector


def _done(bm):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.normal_update()
    return bm


def beveled_cube(size=2.0, width=0.1, segments=2):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=size)
    bmesh.ops.bevel(bm, geom=bm.edges[:] + bm.verts[:], offset=width, segments=segments, profile=0.5, affect='EDGES')
    return _done(bm)


def cube_edges(size=2.0):
    h = size / 2
    corners = [Vector((x, y, z)) for x in (-h, h) for y in (-h, h) for z in (-h, h)]
    return [(a, b) for i, a in enumerate(corners) for b in corners[i + 1:] if abs((a - b).length - size) < 1e-6]


def sphere(subdivisions=5):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdivisions, radius=1.0)
    return _done(bm)


def _arc(center, radius, start, end, steps=4):
    angles = [math.radians(start + (end - start) * i / steps) for i in range(steps + 1)]
    return [(center[0] + radius * math.cos(a), center[1] + radius * math.sin(a)) for a in angles]


def lathe(profile, steps=64):
    """Revolve (radius, height) points around Z; a zero radius at the ends closes the shape."""
    bm = bmesh.new()
    verts = [bm.verts.new((r, 0, z)) for r, z in profile]
    edges = [bm.edges.new(pair) for pair in zip(verts, verts[1:])]
    bmesh.ops.spin(bm, geom=verts + edges, cent=(0, 0, 0), axis=(0, 0, 1), angle=2 * math.pi, steps=steps,
                   use_merge=True)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
    return _done(bm)


def beveled_cylinder(radius=1.0, height=2.0, width=0.1):
    h = height / 2
    return lathe([(0, -h)] + _arc((radius - width, -h + width), width, -90, 0)
                 + _arc((radius - width, h - width), width, 0, 90) + [(0, h)])


def stepped_cylinder(low=1.0, high=0.5, fillet=0.15):
    """A thin cylinder standing on a wide one; the fillet between them is a cavity at z = 0."""
    return lathe([(0, -1), (low, -1), (low, 0)]
                 + _arc((high + fillet, fillet), fillet, -90, -180) + [(high, 1), (0, 1)])


def merged(*parts):
    """One bmesh with every (bmesh, matrix) part; frees the parts."""
    import bpy
    bm = bmesh.new()
    for part, matrix in parts:
        mesh = bpy.data.meshes.new("part")
        part.transform(matrix or Matrix())
        part.to_mesh(mesh)
        part.free()
        bm.from_mesh(mesh)
        bpy.data.meshes.remove(mesh)
    bm.normal_update()
    return bm
