# SPDX-License-Identifier: GPL-3.0-or-later
"""Run: blender -b --factory-startup --python-exit-code 1 --python tests/test_beveled_cube.py"""

import math
import os
import random
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import analysis  # noqa: E402


def test_ao_inner_corner():
    # A unit box standing on a floor grid: floor verts next to the wall are occluded, open ones are not.
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=20, y_segments=20, size=2.0)
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0, 0, 0.5)))
    ao = analysis.vertex_ao(bm, rays=64, distance=0.5)

    near_wall = value_at(bm, ao, -0.6, 0.0, 0.0)
    far_floor = value_at(bm, ao, 2.0, 2.0, 0.0)
    box_top = value_at(bm, ao, 0.5, 0.5, 1.0)
    print(f"AO near wall={near_wall:.2f} far floor={far_floor:.2f} box top={box_top:.2f}")
    assert near_wall > 0.2, near_wall
    assert far_floor == 0.0, far_floor
    assert box_top == 0.0, box_top
    bm.free()


def beveled_cube():
    """2 m cube, faces subdivided into a 0.2 m grid, outer edges beveled 0.1 m with one segment (45 degree joints)."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=9, use_grid_fill=True)
    sharp = [e for e in bm.edges if e.calc_face_angle(0.0) > 1.0]
    bmesh.ops.bevel(bm, geom=sharp + list({v for e in sharp for v in e.verts}),
                    offset=0.1, segments=1, profile=0.5, affect='EDGES')
    return bm


def value_at(bm, values, x, y, z):
    # value of the vertex closest to (x, y, z); values are in bm.verts order
    return min(zip(bm.verts, values), key=lambda p: (p[0].co - Vector((x, y, z))).length)[1]


def test_angle_beveled_cube():
    bm = beveled_cube()
    angles = analysis.vertex_crease_angle(bm)
    bevel_edge = value_at(bm, angles, 1.0, 0.9, 0.0)  # where a flat face meets the bevel
    face_center = value_at(bm, angles, 1.0, 0.0, 0.0)
    print(f"angle bevel edge={bevel_edge:.3f} rad, face center={face_center:.3f} rad")
    assert abs(bevel_edge - 0.785) < 0.05, bevel_edge  # 45 degrees
    assert face_center < 0.01, face_center
    bm.free()


def test_concave_valley():
    # Floor that bends up 45 degrees at x=0: an open concave fold. AO barely sees it, the angle must.
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=20, y_segments=20, size=2.0)
    for v in bm.verts:
        if v.co.x > 0:
            v.co.z = v.co.x
    angle = value_at(bm, analysis.vertex_crease_angle(bm), 0, 0, 0)
    print(f"valley angle={angle:.3f} rad")
    assert abs(angle + 0.785) < 0.05, angle  # -45 degrees: concave keeps its sign
    scores = analysis.analyze(bm, rays=64, distance=0.5)
    valley, flat = value_at(bm, scores, 0, 0, 0), value_at(bm, scores, -0.8, 0, 0)
    print(f"valley score={valley:.2f} flat score={flat:.2f}")
    assert valley > 0.5 and flat < 0.1, (valley, flat)
    bm.free()


def test_score_beveled_cube():
    bm = beveled_cube()
    scores = analysis.analyze(bm, rays=32, distance=0.5)
    edge, center = value_at(bm, scores, 1.0, 0.9, 0.0), value_at(bm, scores, 1.0, 0.0, 0.0)
    print(f"cube score bevel edge={edge:.2f} face center={center:.2f}")
    assert edge > 0.5 and center < 0.1, (edge, center)

    # The score must reach the Blender mesh as a per-vertex color the viewport can show.
    mesh = bpy.data.meshes.new("cube")
    bm.to_mesh(mesh)
    attr = mesh.color_attributes["crease_score"]
    assert (attr.domain, attr.data_type) == ('POINT', 'FLOAT_COLOR'), (attr.domain, attr.data_type)
    assert max(c.color[0] for c in attr.data) > 0.5
    bm.free()


def edge_at(bm, x, y, z):
    # the edge whose midpoint is closest to (x, y, z)
    return min(bm.edges, key=lambda e: ((e.verts[0].co + e.verts[1].co) / 2 - Vector((x, y, z))).length)


def test_mark_sharp_beveled_cube():
    bm = beveled_cube()
    scores = analysis.analyze(bm, rays=32, distance=0.5)
    count = analysis.mark_sharp(bm, scores)
    joint = edge_at(bm, 1.0, 0.9, 0.1)        # along the face/bevel joint
    band = edge_at(bm, 1.0, 0.8, 0.1)         # flat, but inside the high-score band
    across = edge_at(bm, 1.0, 0.85, 0.0)      # crosses the band
    center = edge_at(bm, 1.0, 0.0, 0.1)
    print(f"sharp edges={count} of {len(bm.edges)}")
    assert not joint.smooth, "joint edge should be Sharp"
    assert band.smooth and across.smooth and center.smooth, "only the crease line should be Sharp"

    mesh = bpy.data.meshes.new("cube_sharp")
    bm.to_mesh(mesh)
    assert sum(a.value for a in mesh.attributes["sharp_edge"].data) == count
    bm.free()


def test_remesh_sharp_cube():
    # 90 degree edges: above QuadriFlow's fixed 60 degree sharp angle, so they must survive exactly.
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=9, use_grid_fill=True)
    analysis.analyze(bm, rays=32, distance=0.5)
    mesh = bpy.data.meshes.new("sharp_cube")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new("sharp_cube", mesh)
    bpy.context.scene.collection.objects.link(obj)
    faces_before, objects_before = len(mesh.polygons), len(bpy.data.objects)

    result = analysis.remesh(obj, target_faces=2000)

    polys = result.data.polygons
    assert all(len(p.vertices) == 4 for p in polys), "result should be all quads"
    assert len(mesh.polygons) == faces_before, "original must stay untouched"
    assert len(bpy.data.objects) == objects_before + 1, "only the result object should be added"

    rb = bmesh.new()
    rb.from_mesh(result.data)
    rb.normal_update()
    on_cube_edge = lambda co: sorted(abs(c) for c in co)[1] > 0.99  # two coords at +-1
    sharp = [e for e in rb.edges if abs(e.calc_face_angle_signed(0.0)) > math.radians(30)]
    print(f"remesh: {len(polys)} quads, {len(sharp)} sharp edges")
    assert len(sharp) > 150, len(sharp)  # 12 edges of 2 m with ~0.11 m quads
    assert all(on_cube_edge(v.co) for e in sharp for v in e.verts), "sharp edges must sit on the cube edges"
    rb.free()

    # Reduced copy + shrinkwrap onto the original: still all quads, still on the cube's edges.
    small = analysis.remesh(obj, target_faces=1000, reduce_ratio=0.3)
    rb = bmesh.new()
    rb.from_mesh(small.data)
    rb.normal_update()
    sharp = [e for e in rb.edges if abs(e.calc_face_angle_signed(0.0)) > math.radians(30)]
    print(f"remesh reduced: {len(small.data.polygons)} quads, {len(sharp)} sharp edges")
    assert all(len(p.vertices) == 4 for p in small.data.polygons)
    assert sharp and all(on_cube_edge(v.co) for e in sharp for v in e.verts)
    rb.free()

    # A cube with scan-style defects: an extra face on an edge (3 faces there) and a small hole.
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=9, use_grid_fill=True)
    bm.verts.ensure_lookup_table()
    edge = next(e for e in bm.edges if e.calc_face_angle(0.0) < 0.1)
    bm.faces.new((edge.verts[0], edge.verts[1], bm.verts.new(edge.verts[0].co + Vector((0, 0, 0.3)))))
    bmesh.ops.delete(bm, geom=[next(f for f in bm.faces if f.calc_center_median().z > 0.99)], context='FACES_ONLY')
    bad = sum(1 for e in bm.edges if len(e.link_faces) != 2)
    analysis.analyze(bm, rays=16, distance=0.5)
    damaged = bpy.data.meshes.new("damaged")
    bm.to_mesh(damaged)
    bm.free()
    damaged_obj = bpy.data.objects.new("damaged", damaged)
    bpy.context.scene.collection.objects.link(damaged_obj)
    fixed = analysis.remesh(damaged_obj, target_faces=1000)
    print(f"damaged cube: {bad} bad edges repaired -> {len(fixed.data.polygons)} quads")
    assert bad > 0 and all(len(p.vertices) == 4 for p in fixed.data.polygons)

    # Nothing left after repair (every face sat on a 3-face edge): must fail with a clear message.
    fan = bpy.data.meshes.new("fan")
    fan.from_pydata([(0, 0, 0), (0, 0, 1), (1, 0, 0), (0, 1, 0), (-1, 0, 0)], [], [(0, 1, 2), (0, 1, 3), (0, 1, 4)])
    fan.color_attributes.new("crease_score", 'FLOAT_COLOR', 'POINT')
    fan_obj = bpy.data.objects.new("fan", fan)
    bpy.context.scene.collection.objects.link(fan_obj)
    try:
        analysis.remesh(fan_obj, target_faces=100)
        assert False, "an unrepairable mesh should fail"
    except RuntimeError as err:
        print(f"unrepairable: {err}")

    bare = bpy.data.objects.new("bare", bpy.data.meshes.new("bare"))
    try:
        analysis.remesh(bare)
        assert False, "remesh without analysis should fail"
    except ValueError:
        pass


def test_noisy_beveled_cube():
    # Photogrammetry-like noise: every vertex pushed up to +-2 cm along its normal, on a 10 cm grid.
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=19, use_grid_fill=True)
    sharp = [e for e in bm.edges if e.calc_face_angle(0.0) > 1.0]
    # 15 cm, not 10: a 10 cm bevel lands exactly on the next grid row and makes zero-area faces
    bmesh.ops.bevel(bm, geom=sharp + list({v for e in sharp for v in e.verts}),
                    offset=0.15, segments=1, profile=0.5, affect='EDGES')
    bm.normal_update()
    clean = [v.co.copy() for v in bm.verts]
    rng = random.Random(1)
    for v in bm.verts:
        v.co += v.normal * rng.uniform(-0.02, 0.02)

    # second-largest |coordinate| of the clean position: 0.85+ = on a bevel, under 0.6 = well inside a face
    zone = lambda co: sorted(abs(c) for c in co)[1]
    near_crease = lambda co: zone(co) >= 0.7  # noise may pick the parallel edge one or two rows over
    flat = lambda co: zone(co) < 0.6
    scores = analysis.analyze(bm, rays=32, distance=0.3)
    found = [s >= 0.5 for s, c in zip(scores, clean) if zone(c) > 0.85]
    quiet = [s < 0.5 for s, c in zip(scores, clean) if flat(c)]
    count = analysis.mark_sharp(bm, scores)
    bm.verts.index_update()
    wrong = sum(1 for e in bm.edges if not e.smooth and not all(near_crease(clean[v.index]) for v in e.verts))
    print(f"noisy cube: creases found {sum(found) / len(found):.0%}, flat left clean {sum(quiet) / len(quiet):.0%}, "
          f"sharp {count} ({wrong} away from creases)")
    assert sum(found) / len(found) > 0.95
    assert sum(quiet) / len(quiet) > 0.95
    assert wrong == 0, wrong
    bm.free()


def test_reduced_dense_cube():
    # A scan has far more verts than its shape needs and its noise comes as bumps several verts wide.
    # Analyzing a 10% copy must find the creases at least as well, without false Sharp edges.
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=59, use_grid_fill=True)
    sharp = [e for e in bm.edges if e.calc_face_angle(0.0) > 1.0]
    bmesh.ops.bevel(bm, geom=sharp + list({v for e in sharp for v in e.verts}),
                    offset=0.15, segments=1, profile=0.5, affect='EDGES')
    bm.normal_update()
    clean = [v.co.copy() for v in bm.verts]
    for v in bm.verts:
        c = v.co
        v.co += v.normal * 0.02 * math.sin(c.x * 15 + 1) * math.sin(c.y * 15 + 2) * math.sin(c.z * 15 + 3)
    zone = lambda co: sorted(abs(c) for c in co)[1]
    scores = analysis.analyze(bm, rays=32, distance=0.3, reduce_ratio=0.1)
    found = [s >= 0.5 for s, c in zip(scores, clean) if zone(c) > 0.85]
    quiet = [s < 0.5 for s, c in zip(scores, clean) if zone(c) < 0.6]
    analysis.mark_sharp(bm, scores)
    bm.verts.index_update()
    wrong = sum(1 for e in bm.edges if not e.smooth and not all(zone(clean[v.index]) >= 0.7 for v in e.verts))
    print(f"dense cube reduced to 10%: creases found {sum(found) / len(found):.0%}, "
          f"flat left clean {sum(quiet) / len(quiet):.0%}, {wrong} false sharp")
    assert sum(found) / len(found) > 0.95 and sum(quiet) / len(quiet) > 0.95 and wrong == 0
    bm.free()


test_ao_inner_corner()
test_angle_beveled_cube()
test_noisy_beveled_cube()
test_reduced_dense_cube()
test_concave_valley()
test_score_beveled_cube()
test_mark_sharp_beveled_cube()
test_remesh_sharp_cube()
print("OK")
