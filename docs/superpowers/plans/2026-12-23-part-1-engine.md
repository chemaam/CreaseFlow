# Part 1: own engine with inner ridges — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A CreaseFlow engine that builds the quads from the ridges of the model, validated from the console.

**Architecture:** `ridges.py` measures the map of ridges and cavities and turns it into lines. A C++ executable (adapted core of AutoRemesher) takes mesh and lines, embeds the ridges as edges and forces a loop on them. `engine.py` runs the executable for each piece and fits the result to the original.

**Tech Stack:** Python of Blender 5.2 (bmesh, numpy, mathutils), C++14, MSVC 2022 BuildTools with its CMake and Ninja, static TBB, Eigen.

**Spec:** `docs/superpowers/specs/2026-12-23-own-engine-guides-design.md`
**Prototype (reference, not product):** `docs/superpowers/prototype/` — `engine.patch` against AutoRemesher, `lines.py`, `poly.py`, `ev.py`.

## Global Constraints

- The original object is never modified. No temporary object or mesh stays in the scene if something fails.
- Do not touch the panel or QuadriFlow in this part. `tests/test_beveled_cube.py`, `test_addon.py` and `test_projection.py` keep passing.
- Only `windows-x64`. No new dependency for the user to install.
- The repo is public: do not upload the bike, the bust or data derived from them. The tests in the repo use generated shapes.
- The MIT, Apache 2.0 and MPL 2.0 notices of each dependency are added to `THIRD_PARTY_LICENSES.md` in the same commit as its code.
- Commits with the local author of the repo (chemaam), never the global identity.
- Each test ends in less than a minute.

## Review Focus

- Mesh without any ridge (sphere): remeshes anyway, without errors. → Task 3
- Model with several pieces, some tiny: none disappears. → Task 4
- Open holes (tube without caps): they stay open; the prototype closed them. → Task 4
- Two ridges closer than a quad: no flipped faces and no hang. → Task 3
- Model very far from the origin (georeferenced scan) or very small: same result as centered. → Task 4

---

### Task 1: Engine compiled in the repo

**Files:**
- Create: `engine/` (from AutoRemesher, commit pinned in `engine/README.md`: `src/AutoRemesher`, `include`, `thirdparty/{eigen/Eigen,tbb,meshoptimizer,isotropicremesher}` with their licenses), `engine/CMakeLists.txt`, `engine/build.bat`, `engine/src/main.cpp`, `bin/windows-x64/creaseflow_engine.exe`
- Create: `engine.py`; Test: `tests/test_engine.py`
- Modify: `blender_manifest.toml` (leave `engine/`, `docs/`, `tests/` out of the zip), `THIRD_PARTY_LICENSES.md`, `.gitignore` (`engine/build/`)

**Interfaces:**
- Produces: CLI `creaseflow_engine IN.obj OUT.obj --triangles N [--ridges R.txt] [--cavities C.txt] [--sharp 60]`; exit code 0 success, 2 failure with the reason in stderr. The `.txt` files have one line per polyline: `x y z x y z ...`
- Produces: `engine.run(verts: ndarray(n,3), tris: ndarray(m,3), triangles: int, ridges: list[ndarray], cavities: list[ndarray], timeout: int) -> tuple[ndarray, list[list[int]]]`; raises `RuntimeError` with the reason.

- [ ] Failing test, `test_plain_sphere`: icosphere of 5,120 faces, `triangles=4000` → over 95 % quads, 0 non-manifold edges. `test_bad_input`: empty mesh → `RuntimeError`.
- [ ] Bring the code and `CMakeLists.txt` from the prototype, without the guide changes; `main.cpp` with the options above.
- [ ] Compile with `engine\build.bat`, which copies the `.exe` to `bin/`; pass the tests; commit.

### Task 2: From the model to the lines

**Files:** Create: `ridges.py`; Test: `tests/test_ridges.py`

**Interfaces:**
- Produces: `ridges.measure(bm, quad: float) -> tuple[ndarray, ndarray]` (ridges and cavities, 0-1 per vertex)
- Produces: `ridges.lines(bm, values, threshold: float, min_length: float) -> list[ndarray(k,3)]` (rings repeat the first point)
- Produces: `ridges.find(bm, quad: float) -> tuple[list, list]` (ridges, cavities), using the previous two

Decisions settled by the prototype (`lines.py`, `poly.py`): curvature by directions, not the mean; samples spread by area; average orientation of the 24 nearest samples; percentiles by area; skeleton of the band, open triangles, prune branches shorter than a quad and go straight on at crossings. Radii are given in quads: 1.65 and 3.3. Thresholds: ridges 0.22, cavities 0.25.

- [ ] Failing tests:
  - `test_beveled_cube`: cube of side 2 with a bevel of 0.1 and 2 segments → every point of a line closer than 0.1 to an ideal edge, and at least 90 % of the length of the 12 edges covered.
  - `test_saddle`: two cylinders joined with a fillet → there is a cavity at the joint.
  - `test_sphere`: no lines. Percentiles always mark something, so an absolute minimum of curvature is needed too.
  - `test_continuous`: a beveled cylinder gives exactly 2 closed rings.
- [ ] Implement, pass the tests and commit.

### Task 3: Mandatory ridges inside the engine

**Files:** Create: `engine/src/AutoRemesher/guides.{h,cpp}`; Modify: `autoremesher`, `framefield`, `quadparameterizer`, `singularitysimplifier`, `quadextractor` (`.cpp`/`.h`); Test: `tests/test_engine.py`

**Interfaces:**
- Consumes: CLI from task 1; `ridges.find` from task 2.
- Produces: `struct Guides` passed as a parameter to each piece. No global state: the prototype's only works for one piece.
- Produces in `tests/quality.py`: `ridge_coverage(verts, faces, ridges, quad) -> float` and `flipped(verts, faces, source_bm) -> int`, with the criterion of `ev.py` (edge closer than 0.12 quads and turned less than 18°).

- [ ] Failing tests: `test_ridges_covered` (beveled cube, about 1,500 faces: coverage ≥ 0.90 and 0 flipped), `test_no_ridges` (sphere without lines), `test_close_ridges` (plate with two ridges 0.4 quads apart: it ends, 0 flipped).
- [ ] Port `engine.patch`: embed the ridge in the triangles, hard constraint, and the final smoothing slides those vertices along the ridge. Cavities only fix the direction.
- [ ] Compile, pass the tests and commit.

### Task 4: Complete result on the original

**Files:** Modify: `engine.py`; Test: `tests/test_engine.py`

**Interfaces:**
- Produces: `engine.remesh(obj, target_faces: int, timeout: int = 120) -> bpy.types.Object`, creates `<name>_CreaseFlow`.

Sharing out: faces per piece by its area, with a minimum of 60. Each piece is centered on the origin and scaled to size 1 before the engine. If the total is off by more than 15 %, correct it and repeat only once. The final fit projects everything but the ridges on the original and relaxes the flipped faces, without letting go of the ridges unless there is no other way.

**Final relax (asked for by the user on seeing the prototype):** after projecting, even out the quads by sliding the vertices on the surface; those on
the ridges only slide along the ridge. Areas to watch on the bike: the corner next to the step and the wave where the bridge meets the tube.
Test `test_relax`: lowers the 95th percentile of the angle deviation from 90°, without the ridge coverage dropping below 0.90.

- [ ] Failing tests: `test_many_pieces` (a large cube and 5 cubes of 1/50: 6 pieces come out), `test_open_tube` (2 open borders before and after), `test_far_and_small` (1e6 away from the origin and at scale 0.001: same number of faces ±2 %), `test_target` (within ±15 %), `test_failure_is_clean` (time limit reached: an error and the same number of objects and meshes).
- [ ] Implement, pass every test of the repo and commit.

### Task 5: Validation with the real models

**Files:** Create: `tests/compare_real.py` (takes the path as an argument; keeps no paths or data in the repo)

- [ ] Bike part, about 2,800 faces: coverage ≥ 0.90, 0 flipped and the tips of the tubes present.
- [ ] Whole bike: 53 pieces, without losing screws or rings. Bust: face and ear at least as good as in the trial.
- [ ] Comparison images for the user. Stop here until they approve; then, the plan of part 2.
