# SPDX-License-Identifier: GPL-3.0-or-later
"""Crease analysis and remeshing. No UI code here, so it runs in background mode."""

import math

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


def repair_manifold(bm, rounds=3, max_hole=16, keep_open=False):
    """Make the mesh manifold: drop faces on edges shared by 3+ faces, fill the holes.

    Scans and AI meshes often have a few such defects (e.g. 33 bad edges in 2.4 million),
    which the engine cannot work with. Returns how many bad edges it found.
    Only small holes (up to `max_hole` edges) are filled: big openings are usually intended
    (open bottoms, scan borders).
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

    Big scans (millions of triangles) make the analysis and the remesh very slow, and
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


def clean_noise(co, tris, strength=1.0, rounds=15, steps=20, spread=0.35):
    """The vertices `co` of a triangle mesh with the scan noise flattened and the sharp edges kept.

    Each face takes the direction of the neighbours that face almost the same way; the ones across a ridge do not,
    so they do not mix. Then the vertices move until the faces look in those directions.
    To judge a direction in spite of the noise, each face looks at the calmest group of faces around its corners.
    strength: 0 leaves the mesh as it is, 1 cleans it completely. Fine bevels look like noise and get flattened too.
    """
    def total(index, values, count):
        return np.stack([np.bincount(index, column, count) for column in values.T], 1)

    def unit(vectors):
        return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-30)

    count, corners = len(tris), tris.ravel()
    face = np.repeat(np.arange(count), 3)
    uses = np.bincount(corners, minlength=len(co))
    # Every pair of faces that share a vertex.
    # shortcut: skips vertices with over 64 faces (pairs grow with the square), so a fan pairs only side by side.
    around, first = face[np.argsort(corners, kind='stable')], np.cumsum(uses) - uses
    busy = np.where(uses > 64, 0, uses)[corners]
    one = np.repeat(face, busy)
    step = np.arange(len(one)) - np.repeat(np.cumsum(busy) - busy, busy)
    pairs = np.unique(one * count + around[np.repeat(first[corners], busy) + step])
    one, other = pairs // count, pairs % count

    points = co[tris]
    normals = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
    area = np.linalg.norm(normals, axis=1) / 2
    normals, middle = unit(normals), points.mean(1)
    apart = ((middle[one] - middle[other]) ** 2).sum(1)
    near = np.exp(-apart / max(2 * np.sqrt(apart).mean() ** 2, 1e-30)) * area[other]
    for _ in range(rounds):
        group = total(corners, (normals * area[:, None])[face], len(co))
        calm = np.linalg.norm(group, axis=1) / np.maximum(np.bincount(corners, area[face], len(co)), 1e-30)
        guide = unit(group[tris[np.arange(count), calm[tris].argmax(1)]])
        alike = np.exp(-((guide[one] - guide[other]) ** 2).sum(1) / (2 * spread ** 2))
        normals = unit(total(one, normals[other] * (near * alike)[:, None], count))
    clean = co.copy()
    for _ in range(steps):
        height = ((clean[tris].mean(1)[face] - clean[corners]) * normals[face]).sum(1)
        clean += total(corners, normals[face] * height[:, None], len(co)) / np.maximum(uses, 1)[:, None]
    return co + strength * (clean - co)


def transfer_scores(src_bm, scores, dst_bm):
    """Give each dst vertex the score of the nearest src vertex."""
    tree = KDTree(len(src_bm.verts))
    for i, v in enumerate(src_bm.verts):
        tree.insert(v.co, i)
    tree.balance()
    return [scores[tree.find(v.co)[1]] for v in dst_bm.verts]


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
