# CreaseFlow 0.2: own engine with guide lines

Status: approved on 2026-12-23.

## What and why

CreaseFlow gets a single engine of its own, based on the method of AutoRemesher.
The crease map (AO + angle) decides automatically; the artist's strokes correct it or add
what the map does not see.

Today the AO map is a blurry stain, and the marked lines never reach QuadriFlow.
That is why the results do not respect eyes, ears or folds.

## Goals

- Quads line up with the strokes; a closed stroke can give a closed ring.
- More faces where there is detail, without the user having to set it up.
- The number of faces is close to the requested one (±15 %).
- Nothing else to install: the engine goes inside the zip.

## Who decides what

| Decision | Automatic (AO + angle) | Artist's strokes |
|---|---|---|
| Where to put more faces | Yes: the gradient of `crease_score` is used as it is | Reinforce it next to the stroke |
| Where the quads point | Yes: thin lines extracted from the map | Win if there is a conflict |

The gradient works for the number of faces, which is gradual. Direction needs a line.

## The map, with Levels (the user's idea)

A single map in three tones: **black** = corners and grooves (AO + concave angle), **white** = ridges (convex
angle), **gray** = flat. AO alone is not enough: it leaves ridges and flat areas equally white.
Today `crease_score` drops the sign; it must be kept.

As in Photoshop, Levels lighten the gray and strengthen the extremes. The black and white points are computed from
percentiles of each model, with two controls to correct them. Moving the controls does not cast the rays again.
Tried on the bust: two thirds of the vertices stay neutral gray; mouth, ear, eyes and lapel are marked. Some loose
specks remain on the skin, to be filtered by size.

**How it is measured:** ridges and cavities apart, like two channels. At each point the curvature is measured by
directions (the mean cancels out curved joints, which sink one way and bulge the other), on samples spread by
area and with the average orientation of the surroundings. Cavities: two radii plus short-range AO. Tried on the bike
part: continuous ridges even when beveled, and visible cavities at the joints.

Density uses the distance to gray. The automatic lines come from the extremes.

## Ridges command (the user's drawing)

Central requirement: an edge **on** every main ridge, parallel loops on each side and rungs that cross them.

The original engine does not meet it because it only recognizes ridges by the angle of one edge (it misses beveled ones), smooths
every vertex at the end, those on the ridges included, and projects them on a simplified copy. Solution:
1. **Extract the ridges:** chain the creased edges, from the strongest to the weakest, and drop parallel ones
   closer than 0.7 quads. A bevel becomes a single line.
2. **Orient** the quads with those ridges.
3. **Pin** the nearest row of vertices to the ridge. The final smoothing does not move it.
4. **Project** the rest on the original model.
5. **Process each loose piece** with a minimum number of faces.

Tried on a bike part (~2,500-3,000 faces): ridges with an edge on them, 18 % with the original engine, 33 % with QuadriFlow, 65 %
with this method. Average distance to the original: from 0.101 to 0.061 quads. Pending: 26 flipped faces, leftover loose
ridges and the missing 35 %.

**Agreed rule:** ridges (orange) command and carry an edge. Cavities (blue) only orient, with a line
through their center and no pinned vertices.

**Lines from the map (tried):** the line comes from the center of the band of the map, and replaces the creased edges. Ridges come out
continuous. With them, 74 % of the ridges carry an edge (original engine 21 %, QuadriFlow 25 %), but pinning the vertices *after*
remeshing left 95 flipped faces, and the thin tips of the tubes disappeared. So the ridge must be a constraint
**inside** the engine (`computeCornerConstraints`), not a final touch-up. Cavity lines still come out short and loose.

**Confirmed in the prototype:** with the ridge as an inner constraint and the lines joined (18 instead of 316 bits), 91 % of the ridges carry
an edge with 2,813 faces and 96 % with 4,302. QuadriFlow: 23 % with 3,007. 7 and 13 flipped faces remain, and the engine closes open holes.

## Out of scope

- Choosing between engines in the panel.
- Mac and Linux in this version (the panel will say so).
- Architecture and cities (Phase 2, based on planes), STL and printing.
- Symmetry and interactive brushes like those of RetopoFlow.

It would be a failure if a good result needed many settings.

## How it is used

```
CreaseFlow
  1. Guides
     [ Analyze Creases ]    black / gray / white map
     Blacks (corners)       moves the black point
     Whites (ridges)        moves the white point
     [ Draw Guides ]        creates "<name>_Guides" and turns on the pencil on the surface
     [ Show Ridges ]        turns the creases into editable strokes
  2. Remesh
     Target Faces           5000
     Detail Strength        smaller quads next to the guides
     [ Remesh ]             creates "<name>_CreaseFlow"; the original does not change
  > Advanced                edge angle, reduce mesh, time limit, detection settings
```

It also works without strokes: the engine uses the crease map and the curvature.

## Approaches considered

- **A. Adapt the C++ core of AutoRemesher (chosen by the user).** Keeps its quality and
  allows adding guides. It must be compiled for each system.
- **B. Rewrite it in Python.** Cross-platform, but about 8,900 lines, slow and risky.
- **C. Stay with QuadriFlow.** In Blender it takes neither direction nor density.

For the guides, the user chose **strokes on the surface** instead of marking edges, which
zigzag on a dense scan.

## Parts

**Engine (`engine/`).** A copy of the core of AutoRemesher 1.2.0 without its interface, with its dependencies
(Eigen, TBB, meshoptimizer, isotropicremesher) and a console program. It takes a mesh, `crease_score` and guides. Two changes:
1. `framefield.cpp`: faces near a guide take its direction as fixed.
2. `parameterizer.cpp`: the quad size shrinks with `crease_score` and next to the guides.

Guides are applied by distance after the triangles are rebuilt, so they are not lost in
that step. They only affect faces that look the same way as the surface of the stroke, so that in thin areas
(ear, eyelid) they do not reach the other side. The radius comes from the quad size.

**Executable.** `bin/windows-x64/creaseflow_engine.exe`, included in the repo and in the zip.
The manifest is limited to `windows-x64`. The source code does not go in the zip.

**Python.** The add-on runs the engine in another process, with a time limit, as it already does with
QuadriFlow. It reads the evaluated curves, in the local space of the mesh. If the number of faces is
off by more than 15 %, it corrects the target and repeats only once.

**Kept:** crease detection, mesh repair and the reduction beforehand.
**Removed:** QuadriFlow, its worker, its test, the cleaning beforehand and its settings. Only once the new
engine passes the tests, the noisy cube included.

## Errors

The original is never modified. If the engine fails, runs out of time or returns an empty mesh, the
temporary data is deleted and a clear message is shown. If a guide is far from the surface, the user is told.

## Steps (one by one, each approved)

1. Engine compiled in `engine/`, with automatic ridges and pinned vertices. Validated from the console with the bike part:
   at least 90 % of the ridges carry an edge, and no flipped faces.
2. Remesh button with the new engine, piece by piece; remove QuadriFlow.
3. Signed map and Levels: controls the density and which ridges count.
4. Artist's strokes: add or correct ridges, and adjust the density (in the eye test, the extra density broke the ring).
5. Licenses, README, version 0.2.0 and zip.

## Tests

- Beveled cube and noisy cube: keep the 90° edges as well as today.
- Sphere with a circular stroke: at least one closed ring must come out; compare without the stroke.
- Object with scale and rotation: the guides land in their place.
- Time limit and invalid mesh: a clear error and no half-made object.
- Visual comparison with the bust; then, the church.

## Known risks

- AO has not been tried with this engine yet, neither for density nor for direction.
- Hard surface: tried on a bike frame (53 pieces, clean quad mesh, ~15,000 output faces). Neither the new
  engine nor QuadriFlow keeps screws, rings and small pieces; QuadriFlow stays a little closer to the original. Lowering the
  edge angle to 35° helped little and left more triangles and open edges. A minimum of faces per piece is needed.
- The map misses ridges that are already beveled: it splits the angle among several edges. Curvature must be measured by distance and
  percentiles computed by area, not by vertex.
- Only one eye of one bust has been tried. Closed ring: yes with a guide, no without it.
- Hard 90° edges have not been tried: the original engine uses that same angle as its limit,
  so it will have to be lowered.
- An unsigned `.exe` can trigger Windows warnings, and the official Blender extensions site will probably
  not accept it. It would be distributed from GitHub, as until now.

## Licenses

AutoRemesher, isotropicremesher and meshoptimizer: MIT. TBB: Apache 2.0. Eigen: MPL 2.0. Compatible with GPL 3 or
later; their notices are added to `THIRD_PARTY_LICENSES.md`.
