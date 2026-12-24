# SPDX-License-Identifier: GPL-3.0-or-later
"""Finds where the edge loops belong: lines along the ridges and along the middle of the cavities.

Everything is measured in quads (the side of one final face), so size and units do not matter.
"""

import math

import bmesh
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

try:
    from . import analysis
except ImportError:  # the tests load the files on their own
    import analysis

SMALL, LARGE = 1.65, 3.3  # radii that are measured, in quads
SAMPLES_PER_QUAD = 14
SHORTEST_RIDGE, SHORTEST_CAVITY = 2.5, 4.0  # shorter lines are noise, in quads; side branches need twice that
SHARP = math.radians(60)  # edges at least this sharp are ridges whatever the map says
RIDGE, CAVITY = 0.22, 0.25  # map value from which a vertex belongs to a line
# Bend (curvature x radius) a ridge must have above the rest of the piece; keeps lines off evenly round shapes.
MIN_BEND = 0.35
SMALLEST = 0.5  # share of the normal face size used on the finest detail


def on_segments(points, segments):
    """(closest point on the segments, distance) for each point. segments: (n, 2, 3) array."""
    closest, distance = np.array(points, float), np.full(len(points), np.inf)
    along = segments[:, 1] - segments[:, 0]
    length2 = np.maximum((along ** 2).sum(1), 1e-300)
    for i, p in enumerate(closest.copy()):
        t = (((p - segments[:, 0]) * along).sum(1) / length2).clip(0, 1)
        on = segments[:, 0] + along * t[:, None]
        d2 = ((on - p) ** 2).sum(1)
        k = d2.argmin()
        closest[i], distance[i] = on[k], math.sqrt(d2[k])
    return closest, distance


def _even_copy(bm, longest):
    """A triangulated copy without edges longer than `longest`, so every part has vertices to measure."""
    copy = bm.copy()
    bmesh.ops.triangulate(copy, faces=copy.faces[:])
    for _ in range(12):
        long_edges = [e for e in copy.edges if e.calc_length() > longest]
        if not long_edges:
            break
        bmesh.ops.subdivide_edges(copy, edges=long_edges, cuts=1)
        bmesh.ops.triangulate(copy, faces=[f for f in copy.faces if len(f.verts) > 3])
    copy.normal_update()
    copy.verts.index_update()
    return copy


def scatter(bm, count):
    """(points, normals) spread evenly over the surface, so dense bevels do not weigh more than flat faces."""
    corners = np.array([[v.co[:] for v in f.verts] for f in bm.faces])
    normals = np.array([f.normal[:] for f in bm.faces])
    areas = np.array([f.calc_area() for f in bm.faces])
    rng = np.random.default_rng(0)
    index = rng.choice(len(corners), count, p=areas / areas.sum())
    a, b = np.sqrt(rng.random((count, 1))), rng.random((count, 1))
    tri = corners[index]
    return tri[:, 0] * (1 - a) + tri[:, 1] * a * (1 - b) + tri[:, 2] * a * b, normals[index]


def _tree(points):
    tree = KDTree(len(points))
    for i, p in enumerate(points):
        tree.insert(p, i)
    tree.balance()
    return tree


def _steady_normals(bm, tree, normals):
    """Vertex normals averaged from nearby samples; thin triangles make the mesh's own ones unreliable."""
    result = np.zeros((len(bm.verts), 3))
    for v in bm.verts:
        near = normals[[hit[1] for hit in tree.find_n(v.co, 24)]]
        facing = near @ np.array(v.normal) > 0  # both sides of an edge, however sharp, but not the back of a thin wall
        mean = near[facing].sum(0) if facing.any() else np.array(v.normal)
        result[v.index] = mean / max(np.linalg.norm(mean), 1e-30)
    return result


def _bend(bm, points, normals, vertex_normals, radius, bins):
    """Strongest outward and inward bend per vertex. Measured per direction: a mean would cancel out on saddles."""
    tree = _tree(points)
    co = np.array([v.co[:] for v in bm.verts])
    flat = np.cross(vertex_normals, [0.0, 0.0, 1.0])
    flat[np.abs(vertex_normals[:, 2]) > 0.9] = np.cross(vertex_normals[np.abs(vertex_normals[:, 2]) > 0.9], [1.0, 0.0, 0.0])
    side = flat / np.linalg.norm(flat, axis=1, keepdims=True)
    across = np.cross(vertex_normals, side)
    out, inward = np.zeros(len(co)), np.zeros(len(co))
    for start in range(0, len(co), 4000):  # in blocks: numpy is only fast on many vertices at once
        block = range(start, min(start + 4000, len(co)))
        index, counts = [], []
        for i in block:
            near = [hit[1] for hit in tree.find_range(co[i], radius)]
            index += near
            counts.append(len(near))
        index, counts = np.array(index, int), np.array(counts)
        owner = np.repeat(np.arange(len(block)), counts)
        n = vertex_normals[owner + start]
        facing = np.einsum('ij,ij->i', normals[index], n) > 0.1
        owner, index, n = owner[facing], index[facing], n[facing]
        offset = points[index] - co[owner + start]
        height = np.einsum('ij,ij->i', offset, n)
        x = np.einsum('ij,ij->i', offset, side[owner + start])
        y = np.einsum('ij,ij->i', offset, across[owner + start])
        which = owner * bins + (np.mod(np.arctan2(y, x), np.pi) / np.pi * bins).astype(int) % bins
        shape = (len(block), bins)
        spread = np.bincount(which, x * x + y * y, len(block) * bins).reshape(shape)
        total = np.bincount(which, height, len(block) * bins).reshape(shape)
        bend = 2 * total / (spread + 0.15 * spread.mean(1, keepdims=True) + 1e-30)
        bend = (bend + 0.5 * np.roll(bend, 1, 1) + 0.5 * np.roll(bend, -1, 1)) / 2
        enough = counts >= bins * 2
        out[block] = np.where(enough, (-bend.min(1)).clip(0), 0) * radius
        inward[block] = np.where(enough, bend.max(1).clip(0), 0) * radius
    return np.array(analysis.smooth(bm, out, 2)), np.array(analysis.smooth(bm, inward, 2))


def _occlusion(bm, vertex_normals, quad, rays=32):
    tree = BVHTree.FromBMesh(bm)
    dirs = analysis._hemisphere_dirs(rays)
    ao = []
    for v in bm.verts:
        n = Vector(vertex_normals[v.index])
        turn, origin = n.to_track_quat('Z', 'Y'), v.co + n * quad * 0.1
        ao.append(sum(tree.ray_cast(origin, turn @ d, quad * 4.4)[0] is not None for d in dirs) / rays)
    return np.array(analysis.smooth(bm, ao, 2))


def _levels(values, areas, low, high, least):
    """Like Levels in Photoshop: black below the `low` share of the surface, white above the `high` one."""
    order = np.argsort(values)
    share = np.cumsum(areas[order]) / areas.sum()
    black, white = np.interp([low, high], share, values[order])
    return np.clip((values - black) / (max(white, black + least) - black), 0, 1)


def measure(bm, quad):
    """(ridges, cavities): 0-1 per vertex. The mesh needs vertices closer together than a quad."""
    bm.verts.index_update()
    bm.verts.ensure_lookup_table()
    area = sum(f.calc_area() for f in bm.faces)
    points, normals = scatter(bm, int(np.clip(SAMPLES_PER_QUAD * area / quad ** 2, 2000, 200000)))
    vertex_normals = _steady_normals(bm, _tree(points), normals)
    areas = np.array([sum(f.calc_area() for f in v.link_faces) for v in bm.verts])
    ridge, cavity = _bend(bm, points, normals, vertex_normals, SMALL * quad, 6)
    _, wide = _bend(bm, points[::3], normals[::3], vertex_normals, LARGE * quad, 8)
    ao = _occlusion(bm, vertex_normals, quad)
    return (_levels(ridge, areas, 0.70, 0.95, MIN_BEND),
            np.maximum.reduce([_levels(cavity, areas, 0.86, 0.975, MIN_BEND),
                               _levels(wide, areas, 0.72, 0.95, MIN_BEND * 2),
                               _levels(ao, areas, 0.84, 0.985, 0.2) * 0.8]))


def _connected(items, adjacent):
    seen, stack = {items[0]}, [items[0]]
    while stack:
        for j in items:
            if j not in seen and j in adjacent[stack[-1]]:
                seen.add(j)
                stack.append(j)
                break
        else:
            stack.pop()
    return len(seen) == len(items)


def _thin(marked, order, neighbors, adjacent):
    """Peel the marked band from its weakest vertices inwards, never breaking it, until one line is left."""
    changed = True
    while changed:
        changed = False
        for i in order:
            if not marked[i]:
                continue
            inside = [j for j in neighbors[i] if marked[j]]
            if not inside:
                marked[i] = False
            elif 1 < len(inside) < len(neighbors[i]) and _connected(inside, adjacent):
                marked[i] = False
                changed = True


def _cut(graph, a, b):
    graph[a].discard(b)
    graph[b].discard(a)


def _open_knots(graph, co, steps=6):
    """Neighbouring vertices can stay joined in tiny loops: cut the longest sides of those."""
    def joined(a, b):  # within a few steps, not counting the edge itself
        front, seen = {a}, {a}
        for step in range(steps):
            front = {j for i in front for j in graph[i] if j not in seen and not (step == 0 and j == b)}
            if b in front:
                return True
            seen |= front
        return False

    edges = sorted(((co[a] - co[b]).length, a, b) for a in graph for b in graph[a] if a < b)
    for _, a, b in reversed(edges):
        if joined(a, b):
            _cut(graph, a, b)


def _drop_spurs(graph, co, shortest):
    """Remove the side branches shorter than `shortest`, one per crossing. Returns whether there were any."""
    spurs = []
    for tip in graph:
        if len(graph[tip]) != 1:
            continue
        path, length = [tip], 0.0
        while length <= shortest and (len(path) == 1 or len(graph[path[-1]]) == 2):
            step = next(j for j in graph[path[-1]] if j not in path[-2:])
            length += (co[step] - co[path[-1]]).length
            path.append(step)
        if length <= shortest and len(graph[path[-1]]) > 2:
            spurs.append((length, path))
    crossings = set()
    for _, path in sorted(spurs):
        if path[-1] not in crossings:
            crossings.add(path[-1])
            for pair in zip(path, path[1:]):
                _cut(graph, *pair)
    return bool(spurs)


def _skeleton(values, threshold, neighbors, co, shortest):
    """Centre line of the band above `threshold`: {vertex: its neighbours on the line}."""
    marked = np.asarray(values) > threshold
    order = [int(i) for i in np.argsort(values, kind="stable") if marked[i]]
    _thin(marked, order, neighbors, [set(n) for n in neighbors])
    graph = {i: {j for j in neighbors[i] if marked[j]} for i in order if marked[i]}
    _open_knots(graph, co)
    while _drop_spurs(graph, co, 2 * shortest):  # false branches wander from the centre to the edge of the band
        pass
    return {i: n for i, n in graph.items() if n}


def _walk(graph, co):
    """Split the graph into long lines that carry straight on through the crossings."""
    used, found = set(), []

    def ahead(path):
        here = path[-1]
        direction = (co[here] - co[path[max(0, len(path) - 5)]]).normalized()
        best = (0.6 if len(graph[here]) != 2 else -2.0, None)
        for j in graph[here]:
            if frozenset((here, j)) not in used:
                best = max(best, (direction.dot((co[j] - co[here]).normalized()), j), key=lambda x: x[0])
        return best[1]

    for start in sorted(graph, key=lambda i: (len(graph[i]) != 1, len(graph[i]) != 2)):
        for second in list(graph[start]):
            if frozenset((start, second)) in used:
                continue
            path = [start, second]
            used.add(frozenset(path))
            for _ in range(2):  # forwards, then from the other end
                while path[0] != path[-1] and (step := ahead(path)) is not None:
                    used.add(frozenset((path[-1], step)))
                    path.append(step)
                if path[0] == path[-1]:
                    break
                path.reverse()
            found.append(path)
    return found


def _centre(points, ring, tree, co, weights, radius):
    """Shift the line sideways to the middle of the high values around it; thinning only gets it roughly there."""
    before = np.roll(points, 1, 0) if not ring else np.concatenate([points[-2:-1], points[:-1]])
    after = np.roll(points, -1, 0) if not ring else np.concatenate([points[1:], points[1:2]])
    if not ring:
        before[0], after[-1] = points[0], points[-1]
    result = points.copy()
    for i, (p, along) in enumerate(zip(points, after - before)):
        near = [hit[1] for hit in tree.find_range(p, radius)]
        weight = weights[near]
        if weight.sum() > 0:
            shift = (co[near] * weight[:, None]).sum(0) / weight.sum() - p
            along = along / max(np.linalg.norm(along), 1e-300)
            result[i] = p + shift - along * (shift @ along)
    return result


def lines(bm, values, threshold, min_length):
    """Centre lines of the areas above `threshold`, as (k, 3) arrays. Rings repeat their first point."""
    bm.verts.index_update()
    neighbors = analysis._neighbors(bm)
    co = [v.co.copy() for v in bm.verts]
    graph = _skeleton(values, threshold, neighbors, co, min_length)
    if not graph:
        return []
    surface = BVHTree.FromBMesh(bm)
    co = {i: co[i] for i in graph}
    for _ in range(25):
        co = {i: surface.find_nearest((co[i] + (co[min(n)] + co[max(n)]) / 2) / 2)[0]
              if len(n) == 2 else co[i] for i, n in graph.items()}
    everything = np.array([v.co[:] for v in bm.verts])
    tree = _tree(everything)
    weights = np.array([sum(f.calc_area() for f in v.link_faces) for v in bm.verts]) * np.asarray(values) ** 4
    result = []
    for path in _walk(graph, co):
        points = np.array([co[i][:] for i in path])
        if _length(points) < min_length:
            continue
        fixed = np.array([len(graph[i]) > 2 for i in path])  # crossings, so the lines that meet there stay together
        ring = path[0] == path[-1]
        if not ring:
            fixed[[0, -1]] = True
        for step in range(12):
            moved = _centre(points, ring, tree, everything, weights, 0.3 * min_length) if step % 2 == 0 else points
            before = np.concatenate([moved[-2:-1], moved[:-1]])
            after = np.concatenate([moved[1:], moved[1:2]])
            moved = moved / 2 + (before + after) / 4
            moved = np.array([surface.find_nearest(p)[0][:] for p in moved])
            points = np.where(fixed[:, None], points, moved)
        if ring:
            points[-1] = points[0]
        result.append(points)
    return result


def _length(line):
    return np.linalg.norm(np.diff(line, axis=0), axis=1).sum()


def _is_rough(line, quad):
    """Whether the line zigzags like the chipped corners of a scan: it is much longer than when walked in big steps."""
    along = np.append(0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1)))
    steps = np.linspace(0, along[-1], max(2, int(along[-1] / (0.5 * quad)) + 1))
    return along[-1] > 1.05 * _length(np.stack([np.interp(steps, along, line[:, i]) for i in range(3)], 1))


def _edge_lines(bm, wanted, quad):
    """The edges for which `wanted` is true, joined into lines, but for the rough ones."""
    graph, co = {}, {}
    for e in bm.edges:
        if wanted(e):
            a, b = (v.index for v in e.verts)
            graph.setdefault(a, set()).add(b)
            graph.setdefault(b, set()).add(a)
            co[a], co[b] = e.verts[0].co, e.verts[1].co
    found = [np.array([co[i][:] for i in path]) for path in _walk(graph, co)]
    return [line for line in found if _length(line) >= SHORTEST_RIDGE * quad and not _is_rough(line, quad)]


def _sharp_lines(bm, side, quad):
    """The clean sharp edges. side: 1 for the ones that stick out, -1 for the ones that go in."""
    return _edge_lines(bm, lambda e: len(e.link_faces) == 2 and e.calc_face_angle_signed(0.0) * side >= SHARP, quad)


def _add_apart(lines, extra, quad):
    """`lines` plus the parts of the `extra` ones that do not run beside them: two loops need a quad in between.

    Where an extra line carries on beyond the end of another one, it is joined to that end.
    """
    if not lines:
        return extra
    taken = np.concatenate([np.stack([line[:-1], line[1:]], 1) for line in lines])
    tips = np.array([tip for line in lines if not np.allclose(line[0], line[-1]) for tip in (line[0], line[-1])])
    tips = tips.reshape(-1, 3)
    result = list(lines)
    for line in extra:
        closest, distance = on_segments(line, taken)
        beyond = (np.abs(closest[:, None] - tips) < 1e-9).all(2).any(1)
        near = distance <= quad
        keep = ~near | beyond
        if np.allclose(line[0], line[-1]) and not keep.all():  # open the ring where it is cut
            start = int(np.argmin(keep))
            line, keep, near, closest = (np.roll(x[:-1], -start, 0) for x in (line, keep, near, closest))
        cuts = np.nonzero(np.diff(keep.astype(int)))[0] + 1
        for run in np.split(np.arange(len(line)), cuts):
            if not keep[run[0]]:
                continue
            first, last = near[run[0]], near[run[-1]]
            part = np.concatenate([closest[run[:1]][:int(first)], line[run], closest[run[-1:]][:int(last)]])
            part = part[np.append(True, np.abs(np.diff(part, axis=0)).max(1) > 1e-9)]
            if len(part) > 1 and (first and last or _length(part) >= SHORTEST_RIDGE * quad):
                result.append(part)
    return result


def fine_detail(lines, quad):
    """(n, 4) array: points of the lines that run beside another part closer than a face, and the face size wanted there.

    The size is a share of the normal one. Lines that meet at a corner, or carry on from one another, do not count.
    """
    points, along, line_of, place = [], [], [], []
    for k, line in enumerate(lines):
        steps = np.append(0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1)))
        at = np.linspace(0, steps[-1], max(2, math.ceil(steps[-1] / (0.2 * quad)) + 1))
        at = (at[1:] + at[:-1]) / 2
        segment = np.searchsorted(steps, at).clip(1, len(line) - 1)
        way = line[segment] - line[segment - 1]
        points += list(np.stack([np.interp(at, steps, line[:, i]) for i in range(3)], 1))
        along += list(way / np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-300))
        line_of += [k] * len(at)
        place += list(at)
    if not points:
        return np.zeros((0, 4))
    points, along, line_of, place = map(np.array, (points, along, line_of, place))
    tree, result = _tree(points), []
    for i, p in enumerate(points):
        near = np.array([hit[1] for hit in tree.find_range(p, quad)])
        offset = points[near] - p
        gap = np.linalg.norm(offset, axis=1)
        beside = ((np.abs(along[near] @ along[i]) > 0.8) & (np.abs(offset @ along[i]) < 0.6 * gap)
                  & ((line_of[near] != line_of[i]) | (np.abs(place[near] - place[i]) > 2 * quad)))
        if beside.any():
            result.append([*p, max(SMALLEST, gap[beside].min() / quad)])
    return np.array(result).reshape(-1, 4)


def find(bm, quad):
    """(ridge lines, cavity lines) of a model whose final faces will measure `quad`. Does not change `bm`."""
    bm.verts.index_update()
    even = _even_copy(bm, 0.6 * quad)
    try:
        ridge, cavity = measure(even, quad)
        # By importance: open borders, corners that stick out, the ridges of the map, and corners that go in where there is room.
        found = _edge_lines(bm, lambda e: e.is_boundary, quad)
        found = _add_apart(found, _sharp_lines(bm, 1, quad), quad)
        found = _add_apart(found, lines(even, ridge, RIDGE, SHORTEST_RIDGE * quad), quad)
        found = _add_apart(found, _sharp_lines(bm, -1, quad), quad)
        return (found,
                lines(even, np.where(ridge > 0.3, 0, cavity), CAVITY, SHORTEST_CAVITY * quad))
    finally:
        even.free()
