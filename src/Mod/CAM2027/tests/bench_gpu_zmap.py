# SPDX-License-Identifier: LGPL-2.1-or-later
"""Banc : contrôle matière 3 axes CPU puis GPU (``cam2027.gpu.heightmap``) sur un dôme 160 x 110 mm (ébauche plate
en Z constant + finition boule), pas de grille ``BENCH_RES`` (0,2 mm par défaut). Affiche les durées, le gain,
l'écart maximal des cartes et les mesures du rapport.

    CAM2027_GPU_SITE=... FreeCADCmd -M <mod> <mod>/tests/bench_gpu_zmap.py
"""

import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
if MOD not in sys.path:
    sys.path.insert(0, MOD)

from tests import no_throttle  # noqa: E402

no_throttle.disable()

import FreeCAD  # noqa: E402
import Part  # noqa: E402

FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
from cam2027 import i18n  # noqa: E402

i18n.set_language("en")
import numpy as np  # noqa: E402

from cam2027.gpu import runner  # noqa: E402
from cam2027.project.machine import MachineProfile  # noqa: E402
from cam2027.project.project import Project  # noqa: E402
from cam2027.tools.library import starter_library  # noqa: E402

RES = float(os.environ.get("BENCH_RES", "0.2"))
KEYS = ("gouge_max", "gouge_cells", "leftover_max", "leftover_mean", "removed_volume", "rapid_hits", "collisions",
        "unreachable_left")


def project():
    step = os.path.join(tempfile.mkdtemp(prefix="bench-zmap-"), "dome.step")
    plate = Part.makeBox(160, 110, 5)
    dome = Part.makeSphere(70.0, FreeCAD.Vector(80, 55, -40)).common(Part.makeBox(160, 110, 40, FreeCAD.Vector(0, 0, 5)))
    plate.fuse(dome).removeSplitter().exportStep(step)
    lib = starter_library()
    proj = Project.create("Bench dome", lib, MachineProfile("test", controller="grbl", post_processor="grbl",
                                                            post_processor_args="--no-show-editor --precision=3"))
    part = proj.import_model(step, label="Dome").objects[0]
    proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
    clone = proj.job.Model.Group[0]
    em = lib.search("6 mm flat end mill")[0]
    proj.add_operation("surface3d", "Rough", lib.assemblies_for_tool(em.id)[0].id, em.presets[0].id,
                       base=[(clone, [])], params={"CutPattern": "ZigZag", "StepOver": 40, "SampleInterval": 0.5,
                                                   "StepDown": 3.0, "BoundBox": "BaseBoundBox", "FinalDepth": 5.0})
    ball = lib.search("6 mm ball end mill")[0]
    proj.add_operation("surface3d", "Finish", lib.assemblies_for_tool(ball.id)[0].id, ball.presets[0].id,
                       base=[(clone, [])], params={"CutPattern": "ZigZag", "StepOver": 10, "SampleInterval": 0.25,
                                                   "BoundBox": "BaseBoundBox", "FinalDepth": 5.0})
    proj.compute()
    return proj


def run(proj, gpu, mini=None):
    os.environ["CAM2027_GPU"] = "1" if gpu else "0"
    if mini is None:
        os.environ.pop("CAM2027_GPU_ZMAP_MIN", None)
    else:
        os.environ["CAM2027_GPU_ZMAP_MIN"] = str(mini)
    runner._STATE["disabled"] = None  # processus GPU gardé (démarré et noyau compilé par le premier passage)
    runner._STATE["zmap_tasks"] = 0
    t0 = time.perf_counter()
    rep = proj.material_check(resolution=RES)
    dt = time.perf_counter() - t0
    return dt, rep, proj.last_zmap.top.copy(), runner._STATE.get("zmap_tasks", 0), runner.status()


proj = project()
if os.environ.get("CAM2027_GPU_SITE"):
    run(proj, True, 0)  # démarrage du processus GPU et compilation du noyau hors chrono
cpu_t, cpu_rep, cpu_top, _n, _s = run(proj, False)
gpu_t, gpu_rep, gpu_top, tasks, status = run(proj, True)
print("resolution %.2f mm, %d x %d cells" % (RES, cpu_top.shape[0], cpu_top.shape[1]))
print("CPU %.2f s ; GPU %.2f s (%d GPU tasks, %s) ; gain x%.2f" % (cpu_t, gpu_t, tasks, status, cpu_t / gpu_t))
print("max map difference %.3g mm" % float(np.abs(cpu_top - gpu_top).max()))
all_t, _rep, all_top, all_tasks, _s = run(proj, True, 0)
print("GPU without size threshold %.2f s (%d GPU tasks), gain x%.2f, max map difference %.3g mm"
      % (all_t, all_tasks, cpu_t / all_t, float(np.abs(cpu_top - all_top).max())))
for k in KEYS:
    print("  %s: CPU %r / GPU %r" % (k, cpu_rep.get(k), gpu_rep.get(k)))
proj.close()
