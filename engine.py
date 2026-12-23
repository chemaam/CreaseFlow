# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs CreaseFlow's remeshing engine (source in engine/) as a separate program, so a hang or crash never reaches Blender."""

import math
import os
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

try:
    from . import analysis, quality, ridges
except ImportError:  # the tests load the files on their own
    import analysis
    import quality
    import ridges

MIN_PIECE_FACES = 300  # below this a screw or a ring loses its shape, so models with many small pieces go over the target
TRIANGLES_PER_FACE = 2.35  # what the engine must be asked for, in triangles
ATTEMPTS = (0.93, 1.0, 1.05, 1.1, 0.96, 1.03, 1.07, 1.13)  # tiny changes of density change the flow a lot: keep the best
FEW_ROUNDS = 5  # of relaxing, enough to tell which attempt is the best
MANY_TRIANGLES = 20000  # above this only half of the attempts are made, or it takes too long
DETAIL_REACH = 6  # faces it takes to go from nothing to the normal size around fine detail
EXE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin", "windows-x64", "creaseflow_engine.exe")


def run(verts, tris, triangles, ridges=(), cavities=(), timeout=120, detail=()):
    """Remesh one piece. Returns (vertices as an (n, 3) array, faces as lists of indices).

    ridges, cavities: lines as (k, 3) arrays. An edge loop must run on each ridge; cavities only turn the flow.
    detail: rows of x, y, z and the share of the normal face size wanted there; the faces around grow back gradually.
    """
    with tempfile.TemporaryDirectory(prefix="creaseflow_") as folder:
        source, result = os.path.join(folder, "in.obj"), os.path.join(folder, "out.obj")
        with open(source, "w", encoding="ascii") as f:
            f.writelines("v %.10g %.10g %.10g\n" % tuple(v) for v in verts)
            f.writelines("f %d %d %d\n" % tuple(t) for t in np.asarray(tris) + 1)
        # Bare names, run from inside the folder: the engine cannot open paths with letters foreign to this Windows.
        command = [EXE, "in.obj", "out.obj", "--triangles", str(int(triangles))]
        for name, lines in (("ridges", ridges), ("cavities", cavities)):
            if len(lines):
                path = os.path.join(folder, name + ".txt")
                with open(path, "w", encoding="ascii") as f:
                    f.writelines(" ".join("%.10g" % x for x in np.ravel(line)) + "\n" for line in lines)
                command += ["--" + name, name + ".txt"]
        if len(detail):
            path = os.path.join(folder, "detail.txt")
            np.savetxt(path, detail, "%.10g")
            points = np.asarray(verts)[np.asarray(tris)]
            area = np.linalg.norm(np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]), axis=1).sum() / 2
            command += ["--detail", "detail.txt", "--reach", "%.10g" % (DETAIL_REACH * math.sqrt(area * TRIANGLES_PER_FACE / triangles))]
        try:
            done = subprocess.run(command, cwd=folder,
                                  capture_output=True, text=True, errors="replace", timeout=timeout,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"The engine did not finish in {timeout:g} s") from None
        except OSError as err:
            raise RuntimeError(f"The engine could not start: {err}") from err
        if done.returncode:
            reasons = [line[7:] for line in done.stderr.splitlines() if line.startswith("error: ")]
            raise RuntimeError("The engine failed: " + (reasons[-1] if reasons else f"it crashed (code {done.returncode})"))
        out, faces = [], []
        with open(result, encoding="ascii") as f:
            for line in f:
                kind, *values = line.split()
                if kind == "v":
                    out.append([float(x) for x in values])
                else:
                    faces.append([int(x) - 1 for x in values])
        if not np.isfinite(out).all():
            raise RuntimeError("The engine failed: broken numbers in the result")
        return np.array(out), list({frozenset(f): f for f in faces}.values())  # it sometimes writes a face twice


class _Surface:
    """The original piece, to put vertices back on it."""

    def __init__(self, bm, quad):
        self.tree, self.reach = BVHTree.FromBMesh(bm), 1.5 * quad

    def project(self, points, normals):
        """(points on the surface, surface normals). Prefers surface facing the same way: thin walls have two sides."""
        out, facing = np.array(points), np.array(normals)
        for i, (p, n) in enumerate(zip(points, normals)):
            n = Vector(n)
            hit = self.tree.find_nearest(p)
            if n.dot(hit[1]) < 0.2:
                same_side = [h for h in self.tree.find_nearest_range(p, self.reach) if n.dot(h[1]) >= 0.2]
                if not same_side:
                    continue
                hit = min(same_side, key=lambda h: h[3])
            out[i], facing[i] = hit[0], hit[1]
        return out, facing


def _corner_normals(points, polys):
    """Normal at every corner of every face; polys: (n, sides) index array."""
    p = points[polys]
    return np.cross(np.roll(p, -1, 1) - p, np.roll(p, 1, 1) - p)


def finish(verts, faces, bm, ridge_lines, quad, release=False, rounds=20):
    """Put the result back on the original surface and even out its faces.

    Vertices on a ridge or on an open border only slide along it; where several meet they stay still.
    release: let turned faces leave the ridge halfway through if that is what it takes to unfold them.
    """
    points = np.array(verts, float)
    groups = [np.array([f for f in faces if len(f) == n]) for n in sorted({len(f) for f in faces})]
    surface = _Surface(bm, quad)

    uses, links = {}, [set() for _ in points]
    for f in faces:
        for a, b in zip(f, f[1:] + f[:1]):
            uses[frozenset((a, b))] = uses.get(frozenset((a, b)), 0) + 1
            links[a].add(b)
            links[b].add(a)
    rails = [np.stack([line[:-1], line[1:]], 1) for line in ridge_lines]
    borders = [[v.co[:] for v in e.verts] for e in bm.edges if e.is_boundary]
    rail = np.zeros(len(points), bool)
    if rails:
        rail = ridges.on_segments(points, np.concatenate(rails))[1] < 0.06 * quad
    if borders:
        rails.append(np.array(borders))
        edge_of_result = np.array(sorted({i for edge, count in uses.items() if count == 1 for i in edge}), int)
        # It comes out of the engine beside the original border; farther away it is a hole that should not be there.
        rail[edge_of_result[ridges.on_segments(points[edge_of_result], rails[-1])[1] < quad]] = True
    segments = np.concatenate(rails) if rails else None
    still = np.array([rail[i] and sum(rail[j] for j in links[i]) != 2 for i in range(len(points))], bool)

    def vertex_normals(co):
        total = np.zeros_like(co)
        for polys in groups:
            face = _corner_normals(co, polys).sum(1)
            for k in range(polys.shape[1]):
                np.add.at(total, polys[:, k], face)
        return total / np.maximum(np.linalg.norm(total, axis=1, keepdims=True), 1e-300)

    def onto_model(co, normals, held):
        free = ~held
        co, normals = co.copy(), normals.copy()
        co[free], normals[free] = surface.project(co[free], normals[free])
        if held.any():  # on a sharp edge the surface faces two ways at once, so take the average of the faces there
            co[held] = ridges.on_segments(co[held], segments)[0]
            normals[held] = vertex_normals(co)[held]
        return co, normals

    def turned(co, normals):
        """Faces with a corner that looks away from the surface."""
        return [(np.einsum('ijk,ijk->ij', _corner_normals(co, polys), normals[polys]) <= 0).any(1) for polys in groups]

    if rail.any():  # borders come out of the engine beside the original one
        points[rail] = ridges.on_segments(points[rail], segments)[0]
    points, normals = onto_model(points, vertex_normals(points), rail)
    for step in range(rounds):
        # The regular polygon that fits each face best says where its corners should be.
        goal, count = np.zeros_like(points), np.zeros(len(points))
        for polys in groups:
            n = polys.shape[1]
            p = points[polys]
            center = p.mean(1, keepdims=True)
            axis = normals[polys].sum(1)
            axis /= np.maximum(np.linalg.norm(axis, axis=1, keepdims=True), 1e-300)

            def turn(v, k):
                a = 2 * math.pi * k / n
                return v * math.cos(a) + np.cross(axis, v) * math.sin(a) + axis * (axis * v).sum(1, keepdims=True) * (1 - math.cos(a))
            arm = sum(turn(p[:, k] - center[:, 0], -k) for k in range(n)) / n
            for k in range(n):
                np.add.at(goal, polys[:, k], center[:, 0] + turn(arm, k))
                np.add.at(count, polys[:, k], 1)
        goal /= np.maximum(count, 1)[:, None]

        # Turned faces are unfolded by averaging their neighbours.
        bad = turned(points, normals)
        broken = np.zeros(len(points), bool)
        for polys, flags in zip(groups, bad):
            broken[polys[flags].ravel()] = True
        loose = release and step >= rounds // 2
        fixed = still & ~(broken & loose)
        held = rail & ~(broken & loose)
        for i in np.nonzero(broken)[0]:
            goal[i] = points[list(links[i])].mean(0)
        move = (goal - points) * 0.5
        move -= normals * (move * normals).sum(1, keepdims=True)
        move[fixed] = 0
        moved, new_normals = onto_model(points + move, normals, held)
        moved[fixed] = points[fixed]
        # Never turn a face that was right.
        for _ in range(3):
            undo = np.zeros(len(points), bool)
            for polys, was, now in zip(groups, bad, turned(moved, new_normals)):
                undo[polys[now & ~was].ravel()] = True
            if not undo.any():
                break
            moved[undo], new_normals[undo] = points[undo], normals[undo]
        points, normals = moved, new_normals
    return points, faces


def _split(bm):
    """The connected pieces of a mesh, as separate triangulated bmeshes that are manifold and face one way.

    Faces are connected through the edges that only two of them share, so solids that touch at a corner or
    along an edge are separate pieces, and a stray flap is a piece of its own.
    """
    bm.faces.index_update()
    piece = [-1] * len(bm.faces)
    count = 0
    for seed in bm.faces:
        if piece[seed.index] >= 0:
            continue
        piece[seed.index] = count
        stack = [seed]
        while stack:
            for e in stack.pop().edges:
                if len(e.link_faces) == 2:
                    for other in e.link_faces:
                        if piece[other.index] < 0:
                            piece[other.index] = count
                            stack.append(other)
        count += 1
    parts, copies = [bmesh.new() for _ in range(count)], [{} for _ in range(count)]
    for f in bm.faces:  # in the original order
        k = piece[f.index]
        for v in f.verts:
            if v not in copies[k]:
                copies[k][v] = parts[k].verts.new(v.co)
        parts[k].faces.new([copies[k][v] for v in f.verts])
    for part in parts:
        if any(len(e.link_faces) > 2 for e in part.edges):
            analysis.repair_manifold(part, keep_open=True)
        elif any(len(e.link_faces) == 2 and not e.is_contiguous for e in part.edges):
            bmesh.ops.recalc_face_normals(part, faces=part.faces[:])
    for part in parts:
        bmesh.ops.triangulate(part, faces=part.faces[:])
        part.normal_update()
        part.verts.index_update()
    return parts


def _remesh_piece(bm, target, timeout):
    """One connected piece, already centred and scaled to size 1."""
    quad = math.sqrt(sum(f.calc_area() for f in bm.faces) / target)
    ridge_lines, cavity_lines = ridges.find(bm, quad)
    detail = ridges.fine_detail(ridge_lines, quad)
    verts = [v.co[:] for v in bm.verts]
    tris = [[v.index for v in f.verts] for f in bm.faces]
    points = ridges.scatter(bm, min(20000, 4 * target))[0]

    errors = []

    def attempt(plan):
        triangles, wanted = plan
        # Four run at once, and time grows with the size; a broken piece should not take long to give up on.
        limit = timeout or 30 + (triangles + len(tris) / 10) / 100
        try:
            return run(verts, tris, triangles, ridge_lines, cavity_lines, limit, wanted)
        except RuntimeError as err:
            errors.append(err)
            return None

    borders = np.array([[v.co[:] for v in e.verts] for e in bm.edges if e.is_boundary]).reshape(-1, 2, 3)

    def score(result):
        out, faces = result
        uses = Counter(frozenset(e) for f in faces for e in zip(f, f[1:] + f[:1]))
        torn = np.array([out[list(edge)].mean(0) for edge, count in uses.items() if count == 1]).reshape(-1, 3)
        if len(borders):
            torn = torn[ridges.on_segments(torn, borders)[1] > 0.5 * quad]
        broken = quality.flipped(out, faces, bm) + sum(count > 2 for count in uses.values()) + len(torn)
        covered = quality.ridge_coverage(out, faces, ridge_lines, quad) if ridge_lines else 1.0
        value = (covered - 0.05 * broken - max(0.0, abs(len(faces) / target - 1) - 0.1) * 2
                 - quality.square_error(out, faces) / 200 - 0.3 * quality.distance(out, faces, points) / quad)
        return value, covered < 0.5 and broken > 0.01 * len(faces) or len(torn) > 0.01 * len(faces)

    triangles = target * TRIANGLES_PER_FACE
    # Small faces on the detail leave few for the rest, which on small pieces can be worse, so those try both ways.
    plans = [(factor, detail) for factor in ATTEMPTS[:4]]
    if triangles < MANY_TRIANGLES:
        plans = [(factor, wanted) for wanted in ([detail, ()] if len(detail) else [()]) for factor in ATTEMPTS]
    with ThreadPoolExecutor() as pool:
        results = [r for r in pool.map(attempt, [(triangles * factor, wanted) for factor, wanted in plans]) if r]
        if not results:
            raise errors[0]
        got = min((len(faces) for _, faces in results), key=lambda n: abs(n - target))
        if abs(got - target) > 0.1 * target:
            triangles *= min(3.0, max(1 / 3, target / got))
            results += [r for r in pool.map(attempt, [(triangles * factor, wanted) for factor, wanted in plans]) if r]
    # Relaxing is slow: the better half gets a few rounds, and only the best of those the whole treatment.
    results = sorted(results, key=lambda r: score(r)[0], reverse=True)[:math.ceil(len(results) / 2)]
    tries = [(result, False) for result in results]
    finished = [finish(*result, bm, ridge_lines, quad, rounds=FEW_ROUNDS) for result in results]
    for result, done in zip(results, finished[:]):
        if quality.flipped(*done, bm):
            tries.append((result, True))
            finished.append(finish(*result, bm, ridge_lines, quad, True, FEW_ROUNDS))
    scores = [score(result) for result in finished]
    result, release = tries[max(range(len(finished)), key=lambda i: scores[i][0])]
    finished.append(finish(*result, bm, ridge_lines, quad, release))
    scores.append(score(finished[-1]))
    best = max(range(len(finished)), key=lambda i: scores[i][0])
    if scores[best][1]:
        raise RuntimeError("The result does not keep the shape of the model")
    return finished[best]


def remesh(obj, target_faces, timeout=None):
    """Quads with loops along the ridges of `obj`, as a new object "<name>_CreaseFlow". `obj` is not modified.

    A piece that cannot be remeshed stays as it was; the result has their number in "creaseflow_kept_pieces".
    timeout: seconds allowed for each run of the engine; by default it depends on the size of the piece.
    """
    bm = bmesh.new()
    parts = []
    try:
        bm.from_mesh(obj.data)
        if not all(math.isfinite(x) for v in bm.verts for x in v.co):
            raise RuntimeError("The mesh has vertices with broken coordinates")
        size = max((max(v.co[i] for v in bm.verts) - min(v.co[i] for v in bm.verts) for i in range(3)), default=0.0)
        if not size > 0:
            raise RuntimeError("The mesh has no surface to remesh")
        bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=size * 1e-6)  # imported models are often split at the edges
        parts = _split(bm)
        areas = [sum(f.calc_area() for f in part.faces) for part in parts]
        if not sum(areas) > 0:
            raise RuntimeError("The mesh has no surface to remesh")
        all_verts, all_faces, kept = [], [], 0
        for part, area in zip(parts, areas):
            corner = [[pick(v.co[i] for v in part.verts) for i in range(3)] for pick in (min, max)]
            center = (Vector(corner[0]) + Vector(corner[1])) / 2
            extent = max((Vector(corner[1]) - Vector(corner[0])))
            part.transform(Matrix.Scale(1 / extent, 4) @ Matrix.Translation(-center))
            part.normal_update()
            target = max(MIN_PIECE_FACES, round(target_faces * area / sum(areas)))
            try:
                if area < 1e-4 * extent * extent:
                    raise RuntimeError("The piece has no surface to remesh")
                verts, faces = _remesh_piece(part, target, timeout)
            except RuntimeError:
                kept += 1
                if kept == len(parts):
                    raise
                verts = np.array([v.co[:] for v in part.verts])
                faces = [[v.index for v in f.verts] for f in part.faces]
            start = len(all_verts)
            all_verts += (verts * extent + np.array(center)).tolist()
            all_faces += [[i + start for i in f] for f in faces]
    finally:
        bm.free()
        for part in parts:
            part.free()
    mesh = bpy.data.meshes.new(obj.name + "_CreaseFlow")
    mesh.from_pydata(all_verts, [], all_faces)
    result = bpy.data.objects.new(mesh.name, mesh)
    result["creaseflow_kept_pieces"] = kept
    result.matrix_world = obj.matrix_world
    obj.users_collection[0].objects.link(result)
    return result
