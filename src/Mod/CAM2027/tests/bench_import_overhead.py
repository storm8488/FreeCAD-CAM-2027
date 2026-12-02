# SPDX-License-Identifier: LGPL-2.1-or-later
"""Paired F5 STL timings, excluding the unchanged OpenCascade conversion.

Run with FreeCADCmd -M <module> this_file.py from the worktree. The baseline
comes from git show (no checkout). FRAIZ_IMPORT_BASE can override its revision;
FRAIZ_IMPORT_MODEL selects the read-only STL and FRAIZ_IMPORT_REPORT the JSON.
This isolates reading, placement and classification; it is NOT a full import.
"""
import cProfile
import json
import os
from pathlib import Path
import pstats
import shutil
import subprocess
import sys
import time
import types

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import FreeCAD
from tests import no_throttle
from cam2027.project import importers, modelplace

no_throttle.disable()
revision = os.environ.get("FRAIZ_IMPORT_BASE", "fdd2bd9000555281d70fa767fcae5a7d66ffc162")
git = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"
source = subprocess.check_output([git, "show", revision + ":src/Mod/CAM2027/cam2027/project/importers.py"])
baseline = types.ModuleType("cam2027.project._f5_baseline")
baseline.__package__ = "cam2027.project"
exec(compile(source.decode("utf-8"), "<baseline-importers>", "exec"), baseline.__dict__)
# Same placeholder on both sides: no face construction, no surface rendering.
baseline.mesh_to_surface = lambda doc, obj: obj
importers.mesh_to_surface = lambda doc, obj: obj
path = os.environ.get("FRAIZ_IMPORT_MODEL", r"C:\Users\damou\Documents\Carpes_Koi_V3_D29_L200.stl")
report = Path(os.environ.get("FRAIZ_IMPORT_REPORT", "import-overhead.json"))
box, mesh = modelplace.read_source(path)
matrix, _ = modelplace.placement_matrix(box, {"orientation": "top"},
                                       dict(xmin=0., xmax=300., ymin=-25., ymax=25., zmin=-25., zmax=25.))
rows = []
for run, name in enumerate(("before", "after", "after", "before", "before", "after")):
    doc = FreeCAD.newDocument("ImportOverhead")
    profiler = cProfile.Profile()
    try:
        start, cpu = time.perf_counter(), time.process_time()
        profiler.enable()
        if name == "before":
            result = baseline.import_file(doc, path, matrix=matrix)
        else:
            result = importers.import_file(doc, path, matrix=matrix, source_mesh=mesh)
        profiler.disable()
        row = dict(run=run, mode=name, wall_s=time.perf_counter() - start, cpu_s=time.process_time() - cpu,
                   facets=result.objects[0].Mesh.CountFacets)
        row["isSolid"] = [dict(function=str(key), calls=v[1], seconds=v[3])
                          for key, v in pstats.Stats(profiler).stats.items() if "isSolid" in str(key)]
        rows.append(row)
        report.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        print(row, flush=True)
    finally:
        FreeCAD.closeDocument(doc.Name)
sys.exit(0)
