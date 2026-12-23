# SPDX-License-Identifier: GPL-3.0-or-later
"""Crease analysis and remeshing. No UI code here, so it runs in background mode."""

import math
import os
import subprocess
import tempfile

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree


def _hemisphere_dirs(count):
    """Evenly spread, cosine-weighted directions around +Z (Fibonacci spiral)."""
    golden = math.pi * (3.0 - math.sqrt(5.0))
    dirs = []
    for i in range(count):
        u = (i + 0.5) / count
        r = math.sqrt(u)
        phi = i * golden
        dirs.append(Vector((r * math.cos(phi), r * math.sin(phi), math.sqrt(1.0 - u))))
    return dirs


def vertex_ao(bm, rays=32, distance=1.0):
    """Ambient occlusion per vertex: 0 = fully open, 1 = fully enclosed.

    Works in the mesh's local space, so `distance` is in local units.
    """
    # shortcut: pure-Python loop (verts * rays ray casts); fine up to ~100k verts, move to numpy/batched if too slow.
    bm.normal_update()
    tree = BVHTree.FromBMesh(bm)
    dirs = _hemisphere_dirs(rays)
    eps = distance * 1e-4  # lift ray start off the surface so it doesn't hit its own faces
    ao = []
    for v in bm.verts:
        n = v.normal
        if n.length_squared == 0.0:
            ao.append(0.0)
            continue
        rot = n.to_track_quat('Z', 'Y')  # rotates +Z onto the vertex normal
        origin = v.co + n * eps
        hits = sum(1 for d in dirs if tree.ray_cast(origin, rot @ d, distance)[0] is not None)
        ao.append(hits / rays)
    return ao


def vertex_crease_angle(bm):
    """Signed crease angle per vertex, in radians: its edge angle of largest magnitude.

    + convex, - concave (AO alone barely sees open concave folds, e.g. 0.08 at 45 degrees).
    Keep the sign until after smoothing: scan noise flips sign at random and averages out,
    a real crease keeps one sign along its length. An absolute value would never average out.
    Edges with other than two faces count as 0.
    """
    bm.normal_update()  # dihedral angles read face normals, which go stale when verts move
    angles = [0.0] * len(bm.verts)
    bm.verts.index_update()
    for e in bm.edges:
        angle = e.calc_face_angle_signed(0.0)
        for v in e.verts:
            if abs(angle) > abs(angles[v.index]):
                angles[v.index] = angle
    return angles


def _neighbors(bm):
    bm.verts.index_update()
    return [[e.other_vert(v).index for e in v.link_edges] for v in bm.verts]


def smooth(bm, values, iterations):
    """Average each value with its edge neighbours, `iterations` times, to wash out scan noise."""
    neighbors = _neighbors(bm)
    for _ in range(iterations):
        values = [(values[i] + sum(values[j] for j in nb)) / (1 + len(nb))
                  for i, nb in enumerate(neighbors)]
    return values


def crease_score(ao, angles, ao_full, angle_full):
    """0-1 per vertex: the stronger of the two cues, occlusion (grooves, gaps) and crease angle.

    ao_full: AO value that already counts as a full crease.
    angle_full: crease angle (radians) that already counts as a full crease.
    angles may be signed (see vertex_crease_angle); only their size counts here.
    """
    return [min(1.0, max(a / ao_full, abs(c) / angle_full)) for a, c in zip(ao, angles)]


def write_score(bm, scores, name="crease_score"):
    """Store the score as a grey vertex color (white = crease) so it shows in the viewport."""
    layer = bm.verts.layers.float_color.get(name) or bm.verts.layers.float_color.new(name)
    for v, s in zip(bm.verts, scores):
        v[layer] = (s, s, s, 1.0)


def mark_sharp(bm, scores, threshold=0.5, min_angle=math.radians(20)):
    """Mark edges Sharp where both ends score >= threshold and the edge itself bends >= min_angle.

    The smoothed score finds the crease *area* (noise-proof, but a few verts wide);
    the edge's own angle picks the actual line inside that area.
    Replaces every existing Sharp mark on the mesh. Returns how many edges were marked.
    """
    bm.normal_update()
    bm.verts.index_update()
    count = 0
    for e in bm.edges:
        v1, v2 = e.verts
        sharp = (min(scores[v1.index], scores[v2.index]) >= threshold
                 and abs(e.calc_face_angle_signed(0.0)) >= min_angle)
        e.smooth = not sharp
        count += sharp
    return count


def denoise(bm, scores, iterations=10, strength=0.5):
    """Move each vertex toward its neighbours' average, weighted by (1 - score).

    Flat/noisy areas (score 0) get smoothed, creases (score 1) stay put, so noise
    drops under QuadriFlow's fixed 60 degree sharp-detection angle while real edges don't.
    """
    neighbors = _neighbors(bm)
    verts = list(bm.verts)
    for _ in range(iterations):
        new = []
        for v, nb, s in zip(verts, neighbors, scores):
            if not nb:
                new.append(v.co.copy())
                continue
            avg = sum((verts[j].co for j in nb), Vector()) / len(nb)
            new.append(v.co.lerp(avg, strength * (1.0 - s)))
        for v, co in zip(verts, new):
            v.co = co


def repair_manifold(bm, rounds=3, max_hole=16, keep_open=False):
    """Make the mesh manifold for QuadriFlow: drop faces on edges shared by 3+ faces, fill the holes.

    Scans and AI meshes often have a few such defects (e.g. 33 bad edges in 2.4 million),
    and a single one makes QuadriFlow refuse the whole mesh. Returns how many bad edges it found.
    Only small holes (up to `max_hole` edges) are filled: big openings are usually intended
    (open bottoms, scan borders) and QuadriFlow keeps those as boundaries.
    keep_open: only fill the holes left by the dropped faces, not the ones the mesh already had.
    """
    already_open = {e for e in bm.edges if e.is_boundary} if keep_open else set()
    bad_edges = sum(1 for e in bm.edges if len(e.link_faces) != 2)
    for _ in range(rounds):
        bad = {f for e in bm.edges if len(e.link_faces) > 2 for f in e.link_faces}
        bmesh.ops.delete(bm, geom=list(bad), context='FACES')
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
        bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary and e not in already_open], sides=max_hole)
        if all(len(e.link_faces) <= 2 for e in bm.edges):
            break
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    return bad_edges


def decimate_bm(bm, ratio):
    """A reduced copy of bm (Decimate Collapse): flat areas lose triangles first, edges survive.

    Big scans (millions of triangles) make the analysis and QuadriFlow very slow, and
    finding the main creases doesn't need every small bump. Caller frees the result.
    """
    mesh = bpy.data.meshes.new("_creaseflow_decimate")
    bm.to_mesh(mesh)
    obj = bpy.data.objects.new(mesh.name, mesh)
    bpy.context.scene.collection.objects.link(obj)  # the depsgraph only evaluates linked objects
    try:
        mod = obj.modifiers.new("Decimate", 'DECIMATE')
        mod.ratio = ratio
        small = bmesh.new()
        small.from_object(obj, bpy.context.evaluated_depsgraph_get())
    finally:
        bpy.data.objects.remove(obj)
        bpy.data.meshes.remove(mesh)
    return small


def transfer_scores(src_bm, scores, dst_bm):
    """Give each dst vertex the score of the nearest src vertex."""
    tree = KDTree(len(src_bm.verts))
    for i, v in enumerate(src_bm.verts):
        tree.insert(v.co, i)
    tree.balance()
    return [scores[tree.find(v.co)[1]] for v in dst_bm.verts]


def mesh_to_arrays(mesh):
    """Positions and faces as numpy arrays, to hand a mesh to another Blender process."""
    co = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", co)
    corners = np.empty(len(mesh.loops), np.int32)
    mesh.loops.foreach_get("vertex_index", corners)
    sizes = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("loop_total", sizes)
    return {"co": co, "corners": corners, "sizes": sizes}


def mesh_from_arrays(name, data):
    faces = np.split(data["corners"], np.cumsum(data["sizes"])[:-1]) if len(data["sizes"]) else []
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(data["co"].reshape(-1, 3).tolist(), [], [f.tolist() for f in faces])
    return mesh


def _quadriflow_isolated(obj, target_faces, timeout, tries):
    """QuadriFlow in a separate background Blender: it sometimes never finishes, and an
    in-process call can't be stopped. Kill it after `timeout` seconds and retry with the next seed.
    Replaces obj.data with the result."""
    worker = os.path.join(os.path.dirname(os.path.abspath(__file__)), "quadriflow_worker.py")
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = os.path.join(tmp, "in.npz"), os.path.join(tmp, "out.npz")
        np.savez(src, **mesh_to_arrays(obj.data))
        for seed in range(tries):
            cmd = [bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "3",
                   "--python", worker, "--", src, dst, str(target_faces), str(seed)]
            try:
                proc = subprocess.run(cmd, timeout=timeout, capture_output=True)
            except subprocess.TimeoutExpired:  # run() has already killed the hung Blender
                continue
            if proc.returncode != 0:  # not seed-dependent, so don't retry
                log = (proc.stdout + proc.stderr).decode(errors="replace").splitlines()
                if any("QuadriFlow refused" in line for line in log):
                    reason = next((l for l in log if "QuadriFlow:" in l), "").split("QuadriFlow:")[-1].strip()
                    raise RuntimeError(f"QuadriFlow refused the mesh: {reason or 'it must be manifold'}. "
                                       "Check Select > All by Trait > Non Manifold")
                errors = [l for l in log if "Error" in l] or log[-1:]
                raise RuntimeError(f"QuadriFlow worker failed (exit {proc.returncode}): {' | '.join(errors[-2:])}")
            with np.load(dst) as data:
                new = mesh_from_arrays(obj.data.name, data)
            old, obj.data = obj.data, new
            bpy.data.meshes.remove(old)
            return
    raise RuntimeError(f"QuadriFlow did not finish in {tries} tries of {timeout} s: "
                       "raise the time limit or change the target face count")


def remesh(obj, target_faces=5000, denoise_iterations=10, denoise_strength=0.5, timeout=120, tries=3,
           reduce_ratio=1.0, fit_original=True):
    """Option A remesh: denoise a copy guided by crease_score, QuadriFlow it, shrinkwrap the result.

    reduce_ratio < 1 decimates the copy first (much faster on big scans).
    fit_original: shrinkwrap onto the original surface (keeps detail) instead of the denoised copy
    (smoother, but melts fine features on organic shapes).
    The original object is never modified. Returns the new object "<name>_CreaseFlow".
    """
    if "crease_score" not in obj.data.color_attributes:
        raise ValueError("Run the crease analysis first (no 'crease_score' attribute)")

    bm = bmesh.new()
    bm.from_mesh(obj.data)
    if reduce_ratio < 1.0:
        layer = bm.verts.layers.float_color["crease_score"]
        small = decimate_bm(bm, reduce_ratio)
        write_score(small, transfer_scores(bm, [v[layer][0] for v in bm.verts], small))
        bm.free()
        bm = small
    # QuadriFlow rejects zero-area faces (stacked verts, common in scans/AI meshes) as "non-manifold".
    size = max((max(v.co[i] for v in bm.verts) - min(v.co[i] for v in bm.verts) for i in range(3)), default=0.0)
    bmesh.ops.dissolve_degenerate(bm, dist=size * 1e-5, edges=bm.edges[:])
    repair_manifold(bm)
    layer = bm.verts.layers.float_color["crease_score"]  # stored in the mesh, so it survives the repairs
    denoise(bm, [v[layer][0] for v in bm.verts], denoise_iterations, denoise_strength)
    clean = bpy.data.meshes.new(obj.name + "_denoised")
    bm.to_mesh(clean)
    bm.free()

    collection = obj.users_collection[0]
    target = bpy.data.objects.new(clean.name, clean)
    result = bpy.data.objects.new(obj.name + "_CreaseFlow", clean.copy())
    for o in (target, result):
        o.matrix_world = obj.matrix_world
        collection.objects.link(o)

    try:
        _quadriflow_isolated(result, target_faces, timeout, tries)
        quads = sum(len(p.vertices) == 4 for p in result.data.polygons)
        if quads < 0.9 * len(result.data.polygons):
            raise RuntimeError(f"QuadriFlow returned only {quads} quads of {len(result.data.polygons)} faces")

        # Stick the new verts onto the clean surface, then bake the modifier into the mesh.
        mod = result.modifiers.new("CreaseFlow Shrinkwrap", 'SHRINKWRAP')
        mod.target = obj if fit_original else target
        depsgraph = bpy.context.evaluated_depsgraph_get()
        applied = bpy.data.meshes.new_from_object(result.evaluated_get(depsgraph))
        old = result.data
        result.modifiers.remove(mod)
        result.data = applied
        applied.name = result.name
        bpy.data.meshes.remove(old)
    except Exception:
        mesh = result.data  # don't leave a half-made object behind
        bpy.data.objects.remove(result)
        bpy.data.meshes.remove(mesh)
        raise
    finally:
        bpy.data.objects.remove(target)
        bpy.data.meshes.remove(clean)
    return result


def analyze(bm, rays=32, distance=1.0, iterations=2, ao_full=0.3, angle_full=math.radians(30), reduce_ratio=1.0):
    """Full crease analysis; writes the crease_score color attribute and returns the scores.

    reduce_ratio < 1 analyzes a decimated copy (far fewer rays) and copies the scores back to bm.
    """
    work = decimate_bm(bm, reduce_ratio) if reduce_ratio < 1.0 else bm
    ao = smooth(work, vertex_ao(work, rays, distance), iterations)
    angles = smooth(work, vertex_crease_angle(work), iterations)
    scores = crease_score(ao, angles, ao_full, angle_full)
    if work is not bm:
        scores = transfer_scores(work, scores, bm)
        work.free()
    write_score(bm, scores)
    return scores
