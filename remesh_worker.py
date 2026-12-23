# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs engine.compute in a background Blender. Started by engine.Job, which reads the lines printed here.

  blender -b --factory-startup --python-exit-code 3 --python remesh_worker.py -- FOLDER FACES REDUCE CLEAN
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine  # noqa: E402

folder, faces, reduce_ratio, clean = sys.argv[sys.argv.index("--") + 1:]
with np.load(os.path.join(folder, "in.npz")) as arrays:
    data = dict(arrays)
try:
    result = engine.compute(
        data, int(faces), reduce_ratio=float(reduce_ratio), clean=float(clean),
        report=lambda share, done, total: print(f"creaseflow progress: {share:.3f} {done} {total}", flush=True))
except Exception as err:
    print("creaseflow error:", err if isinstance(err, RuntimeError) else repr(err), flush=True)
    raise
np.savez(os.path.join(folder, "out.npz"), **result)
