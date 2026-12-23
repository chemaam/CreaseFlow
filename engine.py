# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs CreaseFlow's remeshing engine (source in engine/) as a separate program, so a hang or crash never reaches Blender."""

import os
import subprocess
import tempfile

import numpy as np

EXE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin", "windows-x64", "creaseflow_engine.exe")


def run(verts, tris, triangles, ridges=(), cavities=(), timeout=120):
    """Remesh one piece. Returns (vertices as an (n, 3) array, faces as lists of indices).

    ridges, cavities: lines as (k, 3) arrays. An edge loop must run on each ridge; cavities only turn the flow.
    """
    with tempfile.TemporaryDirectory(prefix="creaseflow_") as folder:
        source, result = os.path.join(folder, "in.obj"), os.path.join(folder, "out.obj")
        with open(source, "w", encoding="ascii") as f:
            f.writelines("v %.10g %.10g %.10g\n" % tuple(v) for v in verts)
            f.writelines("f %d %d %d\n" % tuple(t) for t in np.asarray(tris) + 1)
        command = [EXE, source, result, "--triangles", str(int(triangles))]
        for name, lines in (("ridges", ridges), ("cavities", cavities)):
            if len(lines):
                path = os.path.join(folder, name + ".txt")
                with open(path, "w", encoding="ascii") as f:
                    f.writelines(" ".join("%.10g" % x for x in np.ravel(line)) + "\n" for line in lines)
                command += ["--" + name, path]
        try:
            done = subprocess.run(command,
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
        return np.array(out), faces
