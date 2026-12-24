# SPDX-License-Identifier: GPL-3.0-or-later
"""Run: blender -b --factory-startup --python-exit-code 1 --python tests/test_engine.py"""

import math
import os
import sys
import tempfile
import time
from collections import Counter

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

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
    out, faces = engine.run(*arrays(bm), triangles=3500, ridges=lines)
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
    out, faces = engine.run(*arrays(bm), triangles=1800, ridges=lines, timeout=30)
    bad = quality.flipped(out, faces, bm)
    coverage = quality.ridge_coverage(out, faces, lines, quad_size(bm, len(faces)))
    print("plate:", len(faces), "faces, flipped", bad, "coverage", round(coverage, 3))
    assert len(faces) > 200 and coverage >= 0.90 and bad <= len(faces) * 0.01


def test_smaller_faces_on_detail():
    """The rows of faces around a tube get thinner at the fine detail, and the total stays about the same."""
    verts, tris = arrays(shapes.beveled_cylinder(height=6.0))
    angles = np.linspace(0, math.tau, 60)
    ring = np.stack([np.cos(angles), np.sin(angles), np.zeros(60), np.full(60, 0.5)], 1)
    row, total = [], []
    for detail in ((), ring):
        out, faces = engine.run(verts, tris, triangles=5000, detail=detail)
        row.append(np.median([np.ptp(out[f][:, 2]) for f in faces if abs(out[f].mean(0)[2]) < 0.15]))
        total.append(len(faces))
    print("faces", total, "height of the row at the detail:", np.round(row, 3))
    assert row[1] < 0.8 * row[0] and abs(total[1] / total[0] - 1) < 0.15


def test_cavity_direction():
    """A cavity line only turns the flow: the edges next to it run along it."""
    bm = shapes.sphere()
    verts, tris = arrays(bm)
    angles = np.linspace(0, 2 * math.pi, 65)
    ring = np.stack([0.5 * np.cos(angles), 0.5 * np.sin(angles), np.full(65, math.sqrt(0.75))], 1)
    ring = ring @ np.array([[1, 0, 0], [0, 0.8, 0.6], [0, -0.6, 0.8]])
    deviation = []
    for cavities in ([], [ring]):
        out, faces = engine.run(verts, tris, triangles=3500, cavities=cavities)
        deviation.append(quality.line_deviation(out, faces, [ring], 0.8 * quad_size(bm, len(faces))).mean())
    print("ring deviation without and with the line:", np.round(deviation, 1))
    assert deviation[1] < 8 and deviation[1] < deviation[0] * 0.5  # a full closed loop measured 7 in the prototype


def to_object(bm, name="model"):
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def polygons(obj):
    return np.array([v.co[:] for v in obj.data.vertices]), [list(p.vertices) for p in obj.data.polygons]


def pieces(faces):
    parent = {i: i for f in faces for i in f}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for f in faces:
        for i in f[1:]:
            parent[root(i)] = root(f[0])
    return len({root(i) for i in parent})


def test_many_pieces():
    small = [(shapes.beveled_cube(size=0.04, width=0.002), Matrix.Translation((2 + i, 0, 0))) for i in range(5)]
    obj = to_object(shapes.merged((shapes.beveled_cube(), None), *small))
    result = engine.remesh(obj, 1500)
    _, faces = polygons(result)
    assert result.name.startswith("model_CreaseFlow") and pieces(faces) == 6, pieces(faces)
    assert set(edge_uses(faces).values()) == {2}


def test_small_piece_keeps_its_shape():
    screw = shapes.stepped_cylinder()
    corners = [(v.co * 0.02 + Vector((2, 0, 0))) for v in screw.verts]
    small = (screw, Matrix.Translation((2, 0, 0)) @ Matrix.Scale(0.02, 4))
    verts, faces = polygons(engine.remesh(to_object(shapes.merged((shapes.beveled_cube(), None), small)), 1500))
    tree = BVHTree.FromPolygons([tuple(v) for v in verts], faces)
    far = max(tree.find_nearest(co)[3] for co in corners) / 0.04
    print("farthest point of the screw", round(far, 3))
    assert far < 0.06, "a screw must not lose its shape because it is small"


def test_broken_piece_is_kept():
    sliver = bmesh.new()
    points = [sliver.verts.new((x, 0, 0)) for x in (0, 0.1, 0.25, 0.3, 0.5)]
    for i in range(3):
        sliver.faces.new(points[i:i + 3])
    model = to_object(shapes.merged((shapes.beveled_cube(), None), (sliver, Matrix.Translation((3, 0, 0)))))
    result = engine.remesh(model, 800)
    assert result["creaseflow_kept_pieces"] == 1
    assert max(v[0] for v in polygons(result)[0]) > 3.4, "what cannot be remeshed must stay as it was"


def test_one_failed_attempt_is_not_the_end():
    real, calls = engine.run, []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("The engine did not finish")
        return real(*args, **kwargs)

    engine.run = flaky
    try:
        result = engine.remesh(to_object(shapes.beveled_cube()), 800)
    finally:
        engine.run = real
    assert result["creaseflow_kept_pieces"] == 0


def test_ruined_piece_is_refused():
    real = engine.run

    def ruined(verts, tris, *args, **kwargs):
        random = np.random.default_rng(1)
        return random.uniform(-0.5, 0.5, (400, 3)), [[int(i) for i in random.choice(400, 4, False)] for _ in range(400)]

    engine.run = ruined
    try:
        engine.remesh(to_object(shapes.beveled_cube()), 400)
    except RuntimeError as err:
        assert "shape" in str(err)
    else:
        raise AssertionError("better the original than a wreck")
    finally:
        engine.run = real


def test_dents_are_measured():
    bm = shapes.sphere()
    verts, faces = arrays(bm)
    points = verts[::7]
    assert quality.distance(verts, faces.tolist(), points) < 1e-6
    dented = np.where(verts[:, 2:] > 0.9 * verts[:, 2].max(), verts * 0.8, verts)
    assert quality.distance(dented, faces.tolist(), points) > 0.1


def test_small_pieces_try_both_sizes():
    """On a small piece smaller faces on the detail may leave too few for the rest, so it is also tried without them."""
    real, tried = engine.run, []

    def spy(verts, tris, triangles, ridges=(), cavities=(), timeout=120, detail=()):
        tried.append(len(detail) > 0)
        return real(verts, tris, triangles, ridges, cavities, timeout, detail)

    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bmesh.ops.scale(bm, vec=(1, 1, 0.04), verts=bm.verts)
    engine.run = spy
    try:
        engine.remesh(to_object(bm), 400)
    finally:
        engine.run = real
    assert True in tried and False in tried, tried


def test_open_tube():
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, segments=48, radius1=0.5, radius2=0.5, depth=3, cap_ends=False)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    verts, faces = polygons(engine.remesh(to_object(bm), 800))
    rim = {i for edge, uses in edge_uses(faces).items() if uses == 1 for i in edge}
    assert rim and max(abs(abs(verts[i][2]) - 1.5) for i in rim) < 0.02, "open ends must stay open, and in place"
    assert {round(verts[i][2]) for i in rim} == {-2, 2}


def test_slanted_cut_stays_clean():
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, segments=48, radius1=0.5, radius2=0.5, depth=3, cap_ends=False)
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=(0, 0, 0.5), plane_no=(1, 0, 1), clear_outer=True)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    verts, faces = polygons(engine.remesh(to_object(bm), 800))
    quad = math.sqrt(math.pi * 2 / len(faces))
    rim = [e for e, uses in edge_uses(faces).items() if uses == 1]
    top = [verts[i] for e in rim for i in e if verts[i][2] > -1]
    off = max(abs(v[0] + v[2] - 0.5) for v in top) / math.sqrt(2) / quad
    length = sum(math.dist(*(verts[i] for i in e)) for e in rim)
    wanted = math.pi + math.pi * (3 * (0.5 + math.sqrt(0.5)) - math.sqrt((1.5 + math.sqrt(0.5)) * (0.5 + 3 * math.sqrt(0.5))))
    print("cut: farthest %.2f quads, rim length %.3f of %.3f" % (off, length, wanted))
    assert off < 0.1, "the edge of an opening must not look bitten"
    assert abs(length / wanted - 1) < 0.03


def test_rough_edge_is_followed():
    bm = shapes.rough_rim()
    quad = math.sqrt(sum(f.calc_area() for f in bm.faces) / 1800)
    lines, cavities = ridges.find(bm, quad)
    out, faces = engine.finish(*engine.run(*arrays(bm), triangles=4230, ridges=lines, cavities=cavities), bm, lines, quad)
    covered = quality.ridge_coverage(out, faces, lines, quad)
    print("faces", len(faces), "rough edge covered %.2f" % covered)
    assert covered > 0.8, "a chipped corner needs one clean loop, not a copy of every chip"


def test_far_and_small():
    counts = []
    for matrix in (Matrix(), Matrix.Translation((1e6, 0, 0)), Matrix.Scale(0.001, 4)):
        obj = to_object(shapes.beveled_cube())
        if matrix.to_scale()[0] == 1:
            obj.matrix_world = matrix
        else:
            obj.data.transform(matrix)
        counts.append(len(engine.remesh(obj, 800).data.polygons))
    print("faces at the origin, far away, tiny:", counts)
    assert all(abs(n - 800) <= 800 * 0.15 for n in counts)


def test_target():
    for shape in (shapes.beveled_cube, shapes.stepped_cylinder):
        faces = len(engine.remesh(to_object(shape()), 1500).data.polygons)
        print("asked for 1500, got", faces)
        assert abs(faces - 1500) <= 1500 * 0.15


def test_nothing_flipped():
    plate = bmesh.new()
    bmesh.ops.create_cube(plate, size=2.0)
    bmesh.ops.scale(plate, vec=(1, 1, 0.0225), verts=plate.verts)
    bmesh.ops.triangulate(plate, faces=plate.faces[:])
    for name, bm in (("plate", plate), ("cube", shapes.beveled_cube()), ("step", shapes.stepped_cylinder())):
        bad = quality.flipped(*polygons(engine.remesh(to_object(bm), 800)), bm)
        print("flipped on the", name, bad)
        assert bad == 0


def test_relax():
    bm = shapes.stepped_cylinder()
    quad = quad_size(bm, 1500)
    lines, cavities = ridges.find(bm, quad)
    raw, raw_faces = engine.run(*arrays(bm), triangles=2300, ridges=lines, cavities=cavities)
    verts, faces = engine.finish(raw, raw_faces, bm, lines, quad_size(bm, len(raw_faces)))
    before, after = quality.square_error(raw, raw_faces), quality.square_error(verts, faces)
    kept = [quality.ridge_coverage(*mesh, lines, quad_size(bm, len(faces))) for mesh in ((raw, raw_faces), (verts, faces))]
    print("corner error before and after:", round(before, 1), round(after, 1), "coverage", np.round(kept, 3))
    assert after < before and kept[1] > kept[0] - 0.04


def test_whole_result():
    """What the user gets: edges on the ridges, nothing flipped, no broken edges."""
    for name, shape in (("step", shapes.stepped_cylinder), ("cube", shapes.beveled_cube)):
        bm = shape()
        lines, _ = ridges.find(bm, quad_size(bm, 1500))
        verts, faces = polygons(engine.remesh(to_object(bm), 1500))
        coverage = quality.ridge_coverage(verts, faces, lines, quad_size(bm, len(faces)))
        bad = quality.flipped(verts, faces, bm)
        print("whole", name, len(faces), "faces, coverage", round(coverage, 3), "flipped", bad)
        assert coverage >= 0.90 and bad == 0 and set(edge_uses(faces).values()) == {2}


def open_edges(faces):
    return sum(count == 1 for count in edge_uses(faces).values())


def cube(size=2.0):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=size)
    return bm


def test_foreign_temp_folder():
    """Windows user names can have letters the engine cannot open by their full path."""
    with tempfile.TemporaryDirectory(prefix="\u0141ukasz \u65e5\u672c ") as folder:
        tempfile.tempdir = folder
        try:
            assert len(engine.run(*arrays(shapes.sphere()), triangles=1000)[1]) > 100
        finally:
            tempfile.tempdir = None


def test_parts_that_touch():
    """Solids that share only a corner or an edge are separate pieces: none disappears and none is torn."""
    for offset, small in (((1.075,) * 3, 0.15), ((2, 2, 0), 2.0)):
        bm = shapes.merged((cube(), None), (cube(small), Matrix.Translation(offset)))
        bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
        corner = max(v.co.x for v in bm.verts)
        verts, faces = polygons(engine.remesh(to_object(bm), 800))
        assert max(v[0] for v in verts) > corner - 0.02, "a part disappeared"
        assert pieces(faces) == 2 and open_edges(faces) == 0, (pieces(faces), open_edges(faces))


def test_a_defect_stays_local():
    """A stray flap on one part must not close the open ends of another one."""
    tube = shapes.lathe([(1, -1), (1, 1)], steps=12)
    flap = cube()
    flap.edges.ensure_lookup_table()
    a, b = flap.edges[0].verts
    flap.faces.new([a, b, flap.verts.new(b.co * 1.5), flap.verts.new(a.co * 1.5)])
    model = shapes.merged((tube, None), (flap, Matrix.Translation((5, 0, 0))))
    verts, faces = polygons(engine.remesh(to_object(model), 1500))
    ends = {i for edge, count in edge_uses(faces).items() if count == 1 for i in edge if verts[i][0] < 2}
    assert len(ends) > 10, "the tube must stay open"


def test_mixed_normals():
    """Imported models often have some faces inside out; that must not split them."""
    bm = shapes.beveled_cube()
    bmesh.ops.reverse_faces(bm, faces=[f for f in bm.faces if f.calc_center_median().z > 0.9])
    _, faces = polygons(engine.remesh(to_object(bm), 800))
    assert pieces(faces) == 1 and open_edges(faces) == 0


def test_torn_result_is_refused():
    real = engine.run

    def torn(*args, **kwargs):
        out, faces = real(*args, **kwargs)
        return out, faces[len(faces) // 10:]

    engine.run = torn
    try:
        engine.remesh(to_object(shapes.sphere()), 400)
    except RuntimeError as err:
        assert "shape" in str(err)
    else:
        raise AssertionError("a closed model must not come back with holes")
    finally:
        engine.run = real


def test_a_hole_is_not_stretched():
    """Only the open ends of the original pull the border of the result; a hole the engine left stays where it is."""
    bm = shapes.lathe([(1, -1.5), (1, -0.5), (1, 0.5), (1, 1.5)], steps=48)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    ring, rows = 40, 21
    verts = np.array([(math.cos(math.tau * i / ring), math.sin(math.tau * i / ring), 1.5 * (2 * j / (rows - 1) - 1))
                      for j in range(rows) for i in range(ring)])
    faces = [[j * ring + i, j * ring + (i + 1) % ring, (j + 1) * ring + (i + 1) % ring, (j + 1) * ring + i]
             for j in range(rows - 1) for i in range(ring)]
    hole = faces.pop(len(faces) // 2)
    out, _ = engine.finish(verts, faces, bm, [], quad_size(bm, len(faces)))
    assert np.abs(out[hole][:, 2]).max() < 0.4, out[hole][:, 2]


def test_unusable_models():
    """A clear message, and nothing left behind, for models that have no surface or broken numbers."""
    def with_coordinate(value):
        mesh = cube()
        obj = to_object(mesh)
        obj.data.vertices[0].co.x = value
        return obj

    loose, flat = bmesh.new(), bmesh.new()
    loose.edges.new([loose.verts.new((0, 0, 0)), loose.verts.new((1, 0, 0))])
    flat.faces.new([flat.verts.new((x, 0, 0)) for x in (0, 1, 2)])
    for obj in (to_object(loose), to_object(flat), with_coordinate(math.nan), with_coordinate(math.inf)):
        before = len(bpy.data.objects), len(bpy.data.meshes)
        try:
            engine.remesh(obj, 500)
        except RuntimeError as err:
            assert str(err)
        else:
            raise AssertionError("expected an error")
        assert before == (len(bpy.data.objects), len(bpy.data.meshes))


def world_points(obj):
    seen = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return np.array([(obj.matrix_world @ v.co)[:] for v in seen.data.vertices])


def test_what_you_see():
    """Modifiers and shape keys count, and stretched objects get square faces too."""
    mirrored = to_object(shapes.sphere(3))
    mirrored.modifiers.new("Array", "ARRAY").relative_offset_displace = (1.5, 0, 0)
    keyed = to_object(cube())
    keyed.shape_key_add(name="Basis")
    key = keyed.shape_key_add(name="tall")
    for point in key.data:
        point.co.z *= 3
    key.value = 1.0
    stretched = to_object(shapes.beveled_cube())
    stretched.scale = (6, 1, 1)
    for obj in (mirrored, keyed, stretched):
        bpy.context.view_layer.update()
        result = engine.remesh(obj, 1200)
        bpy.context.view_layer.update()
        wanted, got = world_points(obj), world_points(result)
        assert np.abs(np.ptp(wanted, 0) - np.ptp(got, 0)).max() < 0.05 * np.ptp(wanted, 0).max(), (np.ptp(wanted, 0), np.ptp(got, 0))
        sides = [np.linalg.norm(got[list(p.vertices)] - np.roll(got[list(p.vertices)], 1, 0), axis=1) for p in result.data.polygons]
        aspect = np.median([s.max() / s.min() for s in sides])
        assert aspect < 2, aspect


def test_placement():
    """The result lies on the original whatever its transform, faces out, and keeps no scale of its own."""
    parent = bpy.data.objects.new("parent", None)
    bpy.context.scene.collection.objects.link(parent)
    parent.scale = (3, 1, 1)
    child, flipped = to_object(shapes.beveled_cube()), to_object(shapes.beveled_cube())
    child.parent = parent
    child.rotation_euler = (0.3, 0.5, 0.7)  # inside a stretched parent this shears it
    flipped.scale, flipped.location, flipped.rotation_euler = (-1, 1, 1), (4, 5, 6), (0.2, 0, 1)
    for obj in (child, flipped):
        bpy.context.view_layer.update()
        result = engine.remesh(obj, 800)
        bpy.context.view_layer.update()
        wanted, got = world_points(obj), world_points(result)
        off = max(np.abs(wanted.min(0) - got.min(0)).max(), np.abs(wanted.max(0) - got.max(0)).max())
        # How closely a corner is followed changes from run to run, but by less than half a face.
        face = math.sqrt(sum(p.area for p in result.data.polygons) / len(result.data.polygons))
        print("placement: farthest corner off by", round(float(off / face), 2), "faces")
        assert off < 0.5 * face
        assert np.allclose(result.scale, 1, atol=1e-4)
        bm = bmesh.new()
        bm.from_mesh(result.data)
        assert bm.calc_volume(signed=True) > 0, "inside out"


def test_thin_wall():
    """A Solidify at the end is left out of the remesh and put on the result: its wall is far thinner than a face."""
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, segments=48, radius1=1.0, radius2=1.0, depth=2.0, cap_ends=False)
    bmesh.ops.subdivide_edges(bm, edges=[e for e in bm.edges if abs(e.verts[0].co.z - e.verts[1].co.z) > 1], cuts=20,
                              use_grid_fill=True)
    obj = to_object(bm)
    obj.scale = (2, 2, 2)
    wall = obj.modifiers.new("Wall", 'SOLIDIFY')
    wall.thickness, wall.offset = 0.001, -1.0
    bpy.context.view_layer.update()
    result = engine.remesh(obj, 800)
    assert wall.show_viewport, "the original must stay as it was"
    copy, = result.modifiers
    assert copy.type == 'SOLIDIFY' and abs(copy.thickness - 0.002) < 1e-6 and copy.offset == -1.0
    verts, faces = polygons(result)
    border = np.array([verts[list(edge)] for edge, count in edge_uses(faces).items() if count == 1])
    print("thin wall", len(faces), "faces, border height", border[:, :, 2].min(), border[:, :, 2].max())
    assert 650 < len(faces) < 950
    assert np.abs(np.abs(border[:, :, 2]) - 2).max() < 0.02, "the two borders must be smooth rings"

    # Not when something else depends on the wall.
    smooth = obj.modifiers.new("Smooth", 'SUBSURF')
    assert engine.walls(obj) == []
    smooth.show_viewport = False
    assert len(engine.walls(obj)) == 1
    wall.vertex_group = obj.vertex_groups.new(name="thick").name
    assert engine.walls(obj) == []


def test_job():
    """The same work in another process: reports how far it is and gives the same kind of data."""
    job = engine.Job(engine.read(to_object(shapes.beveled_cube())), 600)
    seen = []
    while (data := job.poll()) is None:
        seen.append(job.progress()[0])
        time.sleep(0.05)
    assert len(data["sizes"]) > 300 and data["kept"] == 0
    assert seen == sorted(seen) and max(seen) > 0
    assert not os.path.exists(job.folder)

    job = engine.Job(engine.read(to_object(bmesh.new())), 600)
    try:
        while job.poll() is None:
            time.sleep(0.05)
    except RuntimeError as err:
        assert "no surface" in str(err), err
    else:
        raise AssertionError("expected an error")


def test_reduce():
    """The reduced copy only changes what the engine works from."""
    bm = shapes.beveled_cube()
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    data = engine.read(to_object(bm))
    seen, split = [], engine._split
    engine._split = lambda bm: seen.append(len(bm.faces)) or split(bm)
    try:
        engine.compute(data, 600, reduce_ratio=0.5)
        engine.compute(data, 600)
    finally:
        engine._split = split
    assert 0.4 * seen[1] < seen[0] < 0.6 * seen[1], seen


def test_job_cancel():
    job = engine.Job(engine.read(to_object(shapes.sphere(3))), 3000)
    for _ in range(1200):  # the engines work inside the folder of the job
        if any(name.startswith("creaseflow_") for name in os.listdir(job.folder)):
            break
        time.sleep(0.05)
    else:
        raise AssertionError("the engine never started")
    time.sleep(0.5)
    job.cancel()
    assert job.process.poll() is not None
    assert not os.path.exists(job.folder), "Windows does not let it go while an engine is still running there"


def noisy_cube(amount):
    """A cube of size 2 with 90 degree edges and edges of about 0.033, and noise of that size on it."""
    bm = cube()
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=60, use_grid_fill=True)
    bm.normal_update()
    noise = np.random.default_rng(3).normal(0, amount, len(bm.verts))
    for v, normal, push in zip(bm.verts, [v.normal.copy() for v in bm.verts], noise):
        v.co += normal * float(push)
    return bm


def noisy_coverage(amount, clean):
    verts, faces = polygons(engine.remesh(to_object(noisy_cube(amount)), 2000, clean=clean))
    coverage = quality.ridge_coverage(verts, faces, [np.array(e, float) for e in shapes.cube_edges()], math.sqrt(24 / len(faces)))
    print("noisy cube", amount, clean, len(faces), "faces, true edges covered", round(coverage, 3))
    return coverage


def test_noisy_cube():
    """Scan-like noise (a tenth of the source edges) must not lose the 90 degree edges."""
    assert noisy_coverage(0.004, 0.0) > 0.9


def test_very_noisy_cube():
    """With noise of a third of the source edges they are only found after cleaning."""
    assert noisy_coverage(0.01, 1.0) > 0.9


def test_clean_noise():
    def off(co):  # how far from the true cube
        return np.percentile(np.abs(np.abs(co).max(1) - 1), 90)

    co, tris = arrays(noisy_cube(0.01))
    half, whole = (engine.analysis.clean_noise(co, tris, strength) for strength in (0.5, 1.0))
    print("off the true cube", off(co), off(half), off(whole))
    assert off(whole) < 0.25 * off(co) and off(whole) < off(half) < off(co)
    assert np.array_equal(engine.analysis.clean_noise(co, tris, 0.0), co)
    flat, tris = arrays(noisy_cube(0.0))
    moved = np.linalg.norm(engine.analysis.clean_noise(flat, tris) - flat, axis=1)
    assert np.percentile(moved, 99) < 1e-3, "a clean cube must stay as it is"
    assert moved.max() < 0.033, "only the very tip of a corner may sink, by less than an edge"
    fan = bmesh.new()  # one vertex with more faces than are paired, and a face without area
    bmesh.ops.create_circle(fan, cap_ends=True, cap_tris=True, segments=300, radius=1.0)
    fan.faces.new([fan.verts.new((x, 0, 1)) for x in (0, 1, 2)])
    flat, tris = arrays(fan)
    assert np.abs(engine.analysis.clean_noise(flat, tris) - flat).max() < 1e-5


def test_kept_piece_is_not_cleaned():
    """A piece that cannot be remeshed stays as it was, noise included."""
    data = engine.read(to_object(shapes.merged((noisy_cube(0.01), None), (shapes.sphere(2), Matrix.Translation((5, 0, 0))))))
    whole, size = engine._remesh_piece, []

    def only_the_sphere(part, *rest):
        size.append(len(part.verts))
        if len(part.verts) > 1000:
            raise RuntimeError("no")
        return np.array([v.co[:] for v in part.verts]), [[v.index for v in f.verts] for f in part.faces]

    engine._remesh_piece = only_the_sphere
    try:
        result = engine.compute(data, 600, clean=1.0)
    finally:
        engine._remesh_piece = whole
    assert result["kept"] == 1 and len(size) == 2
    was, now = (np.array(sorted(co[co[:, 0] < 2].round(4).tolist())) for co in (data["co"], result["co"]))
    assert was.shape == now.shape and np.abs(was.mean(0) - now.mean(0)).max() < 1e-4
    assert np.abs(np.sort(was[:, 2]) - np.sort(now[:, 2])).max() < 2e-4


def test_failure_is_clean():
    obj = to_object(shapes.beveled_cube())
    before = len(bpy.data.objects), len(bpy.data.meshes), [v.co[:] for v in obj.data.vertices]
    try:
        engine.remesh(obj, 3000, timeout=0.2)
    except RuntimeError as err:
        assert "did not finish" in str(err)
    else:
        raise AssertionError("expected a timeout")
    assert before == (len(bpy.data.objects), len(bpy.data.meshes), [v.co[:] for v in obj.data.vertices])


if __name__ == "__main__":
    wanted = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    for name, test in list(globals().items()):
        if name.startswith("test_") and (not wanted or name in wanted):
            test()
            print("ok", name, flush=True)
