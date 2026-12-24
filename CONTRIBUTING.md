# Contributing to CreaseFlow

Thanks for helping! Bug reports, test meshes and pull requests are welcome.

## Reporting a problem

Open an issue with your Blender version, the parameters you used, and if
possible a small mesh (or a screenshot of the crease map) that shows it.

## Code

- Target Blender 4.2+ and its bundled Python; no extra dependencies.
- Keep the math in `analysis.py` free of UI code so it runs in
  background mode.
- Run the tests before sending a pull request:

  ```
  blender -b --factory-startup --python-exit-code 1 --python tests/test_beveled_cube.py
  blender -b --factory-startup --python-exit-code 1 --python tests/test_addon.py
  blender -b --factory-startup --python-exit-code 1 --python tests/test_projection.py
  blender -b --factory-startup --python-exit-code 1 --python tests/test_ridges.py
  blender -b --factory-startup --python-exit-code 1 --python tests/test_engine.py
  ```

- When publishing a release, update `docs/index.json` (the list Blender reads):
  run `blender --command extension server-generate --repo-dir FOLDER` on a
  folder that only has the new zip, and point `archive_url` to the release file.
- By contributing you agree your code is licensed under GPL-3.0-or-later.
