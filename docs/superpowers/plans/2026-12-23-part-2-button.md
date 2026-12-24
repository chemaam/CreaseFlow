# Part 2: Remesh button with the own engine

**Goal:** The Remesh button uses `engine.py`, without freezing Blender and with a way to cancel; QuadriFlow is removed.

**Spec:** `docs/superpowers/specs/2026-12-23-own-engine-guides-design.md`, part 2.

**Architecture:** `engine.read` takes the data of what is seen, `engine.compute` works without touching the scene and
`engine.build` creates the object. `engine.Job` runs `compute` in another Blender (`remesh_worker.py`); the modal
operator asks for its progress.

## Decisions

- The evaluated mesh (modifiers, shape keys) is remeshed with the scale already applied: with scale (10, 1, 1) the quads
  must come out square too. The result has the position and rotation of the original, and scale 1.
- The user can keep working meanwhile; Esc cancels and leaves no processes or objects behind.
- The operator keeps names, not references: the user may delete the original or undo in the meantime.
- Remesh settings: Target Faces and Reduce Mesh. Cleaning, fit to the original and time limit belonged to QuadriFlow.

## Review Focus

- Object with negative scale: faces outwards.
- Parent with non-uniform scale and a rotated child: the result matches in its place.
- Cancel halfway: no engines left running.
- Original deleted during the work.
- Model where every piece is impossible: a clear message.

## Tasks

- [x] 1. `read`/`compute`/`build`, with `remesh(obj, faces)` as a shortcut. Tests: `test_what_you_see`, `test_placement`.
- [x] 2. `Job` and `remesh_worker.py`. Tests: `test_job`, `test_job_cancel`.
- [x] 3. Noisy cube: 90° edges at least as good as QuadriFlow. Test: `test_noisy_cube`.
  Noise of 0.004 (12 % of the edge): 99 % against 100 %. Noise of 0.01 (30 %): 58 % against 86 %; with Reduce Mesh
  at 0.1, 79 % against 81 %. Solved with the Clean Noise control
  (`analysis.clean_noise`, off by default because it flattens fine bevels): 99 %.
- [x] 4a. Modal operator, panel, README and manifest. Test: `test_addon.py`.
- [x] 4b. Delete QuadriFlow (code, worker and test).
- [x] 5. Zip installed in a clean Blender and button tried with the real part.
