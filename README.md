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

**Remesh** runs CreaseFlow's own engine, adapted from
[AutoRemesher](https://github.com/huxingyi/autoremesher) (see
[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)). It finds the ridges of
the model, makes edge loops run along them, and uses smaller faces where
ridges run close together. Windows x64 only for now.

- It works on what you see: modifiers, shape keys and object scale included.
- A Solidify modifier at the end of the stack is not remeshed, because its wall
  is thinner than a face: the surface is remeshed and gets the same Solidify.
  Thin walls that are already applied still come out badly: remove one side first.
- The original is never modified: the result is a new object named
  `<name>_CreaseFlow`. Materials and smooth shading are not copied yet.
- It runs in the background, so you can keep working; Esc cancels.
- Each loose piece is remeshed on its own and gets at least about 300 faces,
  so a model with many small pieces goes over the target count.
- A piece that cannot be remeshed stays as it was, and the message says how many.
- It takes from half a minute for one piece to several minutes for a model
  with dozens of them.

**Reduce Mesh** works on a decimated copy (Decimate Collapse). Scans have far
more vertices than their shape needs, so 0.1-0.3 is much faster and also washes
out noise. Do not reduce meshes that are already light: thin bevels get
collapsed away.

**Clean Noise** (0-1, off by default) flattens a rough surface before
remeshing without rounding its ridges. On a cube whose noise is about 30 % of
its edge length, it takes the 90 degree edges that keep a line of edges on them
from 58 % to 99 %. Leave it at 0 on clean models: it flattens fine bevels.
Not measured on real noisy scans yet.

## Status

Phase 1 (prototype) in progress. Phase 2 (planar cleanup and topology for
drone city scans) planned.

## Install

If you already installed CreaseFlow from a zip, remove that copy first, because
two copies can clash: *Edit → Preferences → Add-ons*, open **CreaseFlow** and
press *Uninstall*.

### From GitHub, with updates (recommended)

You only connect Blender to this repository once:

1. Go to *Edit → Preferences → Get Extensions*. If Blender asks, press
   *Allow Online Access*.
2. Open the *Repositories* menu at the top right, press **+** and choose
   *Add Remote Repository*.
3. Paste this URL, turn on *Check for Updates on Startup* and press *Create*:

   ```
   https://chemaam.github.io/CreaseFlow/index.json
   ```
4. Search for **CreaseFlow** in the list and press *Install*.

When there is a new version, press *Update* next to CreaseFlow in the same list.

### From a zip, without updates

1. Download the zip from the [releases page](https://github.com/chemaam/CreaseFlow/releases). Do not unzip it.
2. In *Edit → Preferences → Get Extensions*, open the menu with the down arrow
   at the top right, choose *Install from Disk* and pick the zip.

## Use

1. Select a mesh, press **N** in the 3D view and open the **CreaseFlow** tab.
2. Set *Target Faces*.
3. Rough scan or AI model? Raise *Clean Noise*, and compare 0 with 1. Leave it at
   0 on clean models. For very heavy scans, lower *Reduce Mesh* to 0.1-0.3.
4. Press *Remesh*. The result is a new object, `<name>_CreaseFlow`.

## Requirements

It allows installing on Blender 4.2 and later, but has only been tested in 5.2.
Windows x64 only.

## Build from source

```
blender --command extension build --source-dir path/to/CreaseFlow
```

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
