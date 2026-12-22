# CreaseFlow

Crease-guided automatic retopology for noisy hard-surface meshes
(photogrammetry scans and AI-generated models), as a Blender 4.2+ extension.

## Why

Detecting creases by face angle alone fails on noisy meshes: noise creates
false creases and hides real ones. CreaseFlow builds a per-vertex
**crease map** from two cues that survive noise much better:

- **Ambient occlusion** (ray-cast, no Cycles bake): finds concave areas —
  grooves, panel gaps, inner corners.
- **Signed convexity** (dihedral angle): finds convex outer edges.

Both are smoothed over neighbours, combined into a `crease_score` (0–1),
and shown as a vertex color so you can tune the parameters visually.

## Remeshing

Blender's QuadriFlow `use_preserve_sharp` does **not** read edges you mark
as Sharp: it only receives positions and triangles and detects sharp edges
itself with a hard-coded 60° dihedral angle. CreaseFlow therefore uses the
crease map to *denoise* a copy of the mesh (smoothing strongly where the
score is low, not at all where it is high), so noise falls below 60° while
real creases stay sharp. QuadriFlow then runs on that copy and the result
is shrink-wrapped onto the original surface, which keeps fine detail
("Fit to original", on by default). Turn it off to shrink-wrap onto the
denoised copy instead: smoother, but it melts fine features on organic
shapes. The original object is never modified: the result is a new object
named `<name>_CreaseFlow`.

**Reduce mesh** works on a decimated copy (Decimate Collapse, which removes
triangles in flat areas first and keeps edges). Scans have far more
vertices than their shape needs, so 0.1–0.3 is much faster and also washes
out noise: on a dense noisy test cube, analyzing a 10 % copy found 99 % of
the creases against 87 % at full size. On a 1.6 M-triangle bust, 0.2 took
22 s to analyze and 40 s to remesh to 20 000 quads. Do not reduce meshes that
are already light: thin bevels get collapsed away.

Known limit: real creases softer than 60° are not preserved by QuadriFlow.
On a 45° bevel the new edges land near the crease (within a fraction of a
quad) but zigzag instead of following it; 90° edges are followed exactly.

QuadriFlow refuses a mesh with even one non-manifold edge, which scans and
AI meshes often have (a real 1.6 M-triangle scan had 33 bad edges in 2.4 M).
Before remeshing, CreaseFlow repairs its working copy: faces on edges shared
by 3+ faces are removed and small holes (up to 16 edges) are filled. Big
openings are kept as boundaries.

QuadriFlow itself sometimes never finishes (on a test cube it hung for 3 of
6 seed / face-count combinations). CreaseFlow therefore runs it in a separate
background Blender with a time limit, and retries with another seed up to 3
times, so your Blender never freezes for good. Blender waits while it runs.

## Status

Phase 1 (prototype) in progress. Phase 2 (planar cleanup and topology for
drone city scans) planned.

## Install

Blender 4.2+: *Edit → Preferences → Get Extensions → Install from Disk*,
pick a zip built with:

```
blender --command extension build --source-dir path/to/CreaseFlow
```

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
