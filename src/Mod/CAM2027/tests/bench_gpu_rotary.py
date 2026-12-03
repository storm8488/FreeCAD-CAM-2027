# SPDX-License-Identifier: LGPL-2.1-or-later
"""Banc du prototype GPU (étape 2 du plan GPU) : hauteurs de la finition 3D rotative sur la carpe et la figurine,
carte graphique contre CPU (calcul actuel : OpenCamLib dans 8 processus).

Lancement (FreeCAD 1.1.4)::

    set CAM2027_GPU_SITE=<dossier où pyopencl est installé>
    FreeCADCmd.exe -M src/Mod/CAM2027 src/Mod/CAM2027/tests/bench_gpu_rotary.py

Pour chaque cas, l'opération est générée avec le GPU (``CAM2027_GPU=1``) en notant chaque appel de
``rotary._heights`` (lignes, points, durée) ; les mêmes appels sont ensuite refaits sur le CPU (tous, ou un
échantillon de lignes tirées au hasard quand ``BENCH_CPU_FRACTION`` < 1, temps alors extrapolé au nombre de
points) : écart maximal des hauteurs, NaN différents, gain. ``BENCH_FULL_CPU=1`` : l'opération est aussi générée
entièrement sur le CPU (temps de l'opération complète, parcours comparés).

Variables : ``BENCH_CASES`` (``carp_r3d,fig_r3d,fig_finish4`` par défaut), ``BENCH_OUT`` (JSON du résultat),
``BENCH_CARP``, ``BENCH_FIGURINE`` (fichiers STL, copiés : jamais modifiés), ``BENCH_CPU_FRACTION`` (1 par défaut),
``BENCH_FULL_CPU``, ``BENCH_NO_COMPARE=1`` (pas de rejeu CPU des hauteurs), ``BENCH_PROFILE`` (fichier cProfile
de l'opération GPU chaude ; ``<fichier>.cold`` : la première), ``BENCH_DUMP`` (G-code de l'opération GPU chaude, pour comparer avant / après),
``BENCH_FP32=1`` (mêmes appels avec le noyau double puis le noyau float32 + double : identiques ? gain ;
``BENCH_FP32_CUTTERS`` : autres fraises, ``flat,t11`` par défaut)."""

import json
import os
import random
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import FreeCAD  # noqa: E402

FreeCAD._bench_n6_done = True  # le banc 4 axes ne se lance pas à l'import
from tests import bench_n6_4axes as b4  # noqa: E402

CARP = os.environ.get("BENCH_CARP", os.path.join(os.path.expanduser("~"), "Documents", "Carpes_Koi_V3_D29_L200.stl"))


def _placed_project(tmp, src, name, radius, length):
    """Pièce maillée (copie) posée et mise à l'échelle dans un brut rond d'axe X (comme ``_figurine_project``)."""
    import shutil

    import Mesh
    import numpy as np

    from cam2027.project import modelplace
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    copy = os.path.join(tempfile.mkdtemp(dir=tmp), name + ".stl")
    shutil.copyfile(src, copy)
    machine = b4._machine()
    if name.endswith("_r3d"):  # pièce à l'échelle du brut entier : la finition 3D touche le mandrin Ø80 ;
        machine.rotary.chuck_diameter_mm = 0.0  # mandrin inconnu : zone signalée, pas refusée (hauteurs mesurées)
    proj = Project.create("Bench " + name, starter_library(), machine)
    proj.create_job([], stock={"kind": "cylinder_x", "radius": radius, "length": length, "x_start": -length / 2.0,
                               "center": (0.0, 0.0)})
    print("  mesh load", flush=True)
    mesh = Mesh.Mesh(copy)
    print("  mesh: %d facets, placing" % mesh.CountFacets, flush=True)
    pts = np.array([(v.x, v.y, v.z) for v in mesh.Topology[0]], dtype=float)
    box = mesh.BoundBox
    cyl = modelplace.round_stock(proj.job.Stock)
    stock = modelplace.round_stock_bounds(cyl)
    spec = {"orientation": "top", "rotate_z": 0, "scale": (1.0, 1.0, 1.0), "center": True, "depth": None,
            "source_box": box, "stock_bounds": stock, "axis_z": modelplace.axis_z(cyl), "points": None}
    fit = modelplace.best_fit(box, pts, cyl, spec)
    spec.update(orientation=fit["orientation"], rotate_z=fit["rotate_z"], scale=fit["scale"])
    size = modelplace.fit_size(box, pts, spec, stock, cyl)
    spec["scale"] = size["scale"]
    matrix = modelplace.placement_matrix(box, spec, stock)[0]
    print("  import_model", flush=True)
    part = proj.import_model(copy, label=name, matrix=matrix).objects[0]
    print("  imported", flush=True)
    proj.job.Model.addObject(part) if part not in proj.job.Model.Group else None
    proj.doc.recompute()
    return proj


class Recorder(object):
    """Enveloppe de ``rotary._heights`` : chaque appel (jobs, hauteurs, durée) est gardé."""

    def __init__(self):
        from cam2027.project import rotary

        self.rotary = rotary
        self.orig = rotary._heights
        self.calls = []

    def __enter__(self):
        def wrapped(model, jobs, cutter, reach, spec, bodies=None):
            t0 = time.perf_counter()
            out = self.orig(model, jobs, cutter, reach, spec, bodies)
            self.calls.append(dict(model=model, jobs=list(jobs), cutter=cutter, reach=reach, spec=spec,
                                   bodies=bodies, out=out, s=time.perf_counter() - t0))
            return out

        self.rotary._heights = wrapped
        return self

    def __exit__(self, *exc):
        self.rotary._heights = self.orig


def _gen(proj, kind, tool, params):
    from cam2027.project import rotary

    rotary._MEMO.clear()
    t0 = time.perf_counter()
    op, _rec = rotary.add_operation(proj, kind, kind, tool[0], tool[1], params=params)
    return op, time.perf_counter() - t0


def _profiled(path, fn, *args):
    """``fn(*args)``, profilé (cProfile) dans le fichier ``path`` s'il est donné."""
    if not path:
        return fn(*args)
    import cProfile

    prof = cProfile.Profile()
    try:
        return prof.runcall(fn, *args)
    finally:
        prof.dump_stats(path)


def _moves_diff(a, b):
    """Écart maximal (mm) entre deux parcours de même longueur (commandes du chemin) ; None si tailles différentes."""
    ca = [c for c in a.Path.Commands if not c.Name.startswith("(")]  # commentaires (nom de l'opération) écartés
    cb = [c for c in b.Path.Commands if not c.Name.startswith("(")]
    if len(ca) != len(cb):
        return None, len(ca), len(cb)
    worst = 0.0
    for i, (x, y) in enumerate(zip(ca, cb)):
        if x.Name != y.Name:
            return "command %d: %s / %s (%s / %s)" % (i, x.Name, y.Name, x.toGCode(), y.toGCode()), len(ca), len(cb)
        px, py = x.Parameters, y.Parameters
        for k in set(px) | set(py):
            if k in ("F",):
                continue
            worst = max(worst, abs(px.get(k, 0.0) - py.get(k, 0.0)))
    return worst, len(ca), len(cb)


def _compare(calls, fraction):
    """Mêmes appels refaits sur le CPU (8 processus, comme Fraiz) ; écart et temps (extrapolé si échantillon)."""
    import numpy as np

    from cam2027.project import rotary

    worst, nan_diff, pts_all, pts_cpu, t_cpu, t_gpu = 0.0, 0, 0, 0, 0.0, 0.0
    rng = random.Random(1)
    os.environ["CAM2027_GPU"] = "0"
    try:
        for c in calls:
            n = sum(len(j[1]) for j in c["jobs"])
            pts_all += n
            t_gpu += c["s"]
            idx = list(range(len(c["jobs"])))
            if fraction < 1.0:
                idx = sorted(rng.sample(idx, max(1, min(len(idx), int(round(len(idx) * fraction))))))
            jobs = [c["jobs"][i] for i in idx]
            t0 = time.perf_counter()
            cpu = rotary._heights(c["model"], jobs, c["cutter"], c["reach"], c["spec"], c["bodies"])
            t_cpu += time.perf_counter() - t0
            pts_cpu += sum(len(j[1]) for j in jobs)
            for i, z in zip(idx, cpu):
                g = np.asarray(c["out"][i], dtype=float)
                z = np.asarray(z, dtype=float)
                nan_diff += int((np.isnan(g) != np.isnan(z)).sum())
                ok = np.isfinite(g) & np.isfinite(z)
                if ok.any():
                    worst = max(worst, float(np.abs(g[ok] - z[ok]).max()))
    finally:
        os.environ["CAM2027_GPU"] = "1"
    cpu_est = t_cpu * pts_all / max(1, pts_cpu)
    return dict(calls=len(calls), lines=sum(len(c["jobs"]) for c in calls), points=pts_all, points_cpu=pts_cpu,
                max_err_mm=worst, nan_diff=nan_diff, gpu_heights_s=round(t_gpu, 2), cpu_heights_s=round(t_cpu, 2),
                cpu_heights_est_s=round(cpu_est, 1), gain_heights=round(cpu_est / max(t_gpu, 1e-9), 1))


#: autres fraises rejouées sur les lignes de la boule (``BENCH_CUTTERS``) : description ``rotary.cutter_spec``
CUTTERS = {
    "flat": ("cyl", 6.0, 50.0),
    "bull_r1": ("drop", 6.0, 1.0, 50.0),
    "t11": ("ballcone", 1.0, 6.0, 0.2),
}


def _cutters_compare(calls, names):
    """Mêmes lignes que la boule, autres fraises : hauteurs GPU puis CPU (8 processus), écart, NaN, gain."""
    import numpy as np

    from cam2027.gpu import runner
    from cam2027.project import rotary

    res = {}
    for name in names:
        spec = CUTTERS[name]
        cutter = rotary.cutter_from_spec(spec)
        tg = tc = 0.0
        worst, nan_diff, pts = 0.0, 0, 0
        for c in calls:
            os.environ["CAM2027_GPU"] = "1"
            rotary._heights(c["model"], c["jobs"][:2], cutter, c["reach"], spec, c["bodies"])  # grille, chauffe
            t0 = time.perf_counter()
            g = rotary._heights(c["model"], c["jobs"], cutter, c["reach"], spec, c["bodies"])
            tg += time.perf_counter() - t0
            ok_gpu = runner.status()
            os.environ["CAM2027_GPU"] = "0"
            t0 = time.perf_counter()
            z = rotary._heights(c["model"], c["jobs"], cutter, c["reach"], spec, c["bodies"])  # spec : fraise des processus CPU
            tc += time.perf_counter() - t0
            for a, b in zip(g, z):
                a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
                pts += len(a)
                nan_diff += int((np.isnan(a) != np.isnan(b)).sum())
                ok = np.isfinite(a) & np.isfinite(b)
                if ok.any():
                    worst = max(worst, float(np.abs(a[ok] - b[ok]).max()))
        os.environ["CAM2027_GPU"] = "1"
        res[name] = dict(points=pts, gpu=ok_gpu, max_err_mm=worst, nan_diff=nan_diff, gpu_heights_s=round(tg, 2),
                         cpu_heights_s=round(tc, 2), gain_heights=round(tc / max(tg, 1e-9), 1))
        print("  cutter %s %s" % (name, res[name]), flush=True)
    return res


def _fp32_compare(calls, names):
    """Mêmes appels (boule, puis les fraises ``names``) sur le GPU, noyau double (``CAM2027_GPU_FP32=0``) puis
    noyau « float32 + double » : résultats identiques au bit près (mêmes NaN), temps des hauteurs (meilleur de 2)."""
    import numpy as np

    from cam2027.gpu import runner
    from cam2027.project import rotary

    res = {}
    for name in ["ball"] + list(names):
        times, outs = {}, {}
        for fp32 in ("0", "ball,cyl,ballcone"):
            os.environ["CAM2027_GPU_FP32"] = fp32
            runner.reset()  # processus GPU relancé avec le réglage
            best, out = None, None
            for _rep in range(2):
                t, out = 0.0, []
                for c in calls:
                    cutter = c["cutter"] if name == "ball" else rotary.cutter_from_spec(CUTTERS[name])
                    spec = c["spec"] if name == "ball" else CUTTERS[name]
                    rotary._heights(c["model"], c["jobs"][:2], cutter, c["reach"], spec, c["bodies"])  # chauffe
                    t0 = time.perf_counter()
                    out += rotary._heights(c["model"], c["jobs"], cutter, c["reach"], spec, c["bodies"])
                    t += time.perf_counter() - t0
                best = t if best is None else min(best, t)
            times[fp32[0]], outs[fp32[0]] = best, out
            status = runner.status()
        os.environ.pop("CAM2027_GPU_FP32", None)
        runner.reset()
        diff, nan_diff, same, pts = 0.0, 0, True, 0
        for a, b in zip(outs["0"], outs["b"]):
            a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
            pts += len(a)
            nan_diff += int((np.isnan(a) != np.isnan(b)).sum())
            ok = np.isfinite(a) & np.isfinite(b)
            same = same and bool(np.array_equal(a[ok], b[ok]))
            if ok.any():
                diff = max(diff, float(np.abs(a[ok] - b[ok]).max()))
        res[name] = dict(points=pts, gpu=status, identical=same and not nan_diff, max_diff_mm=diff, nan_diff=nan_diff,
                         f64_s=round(times["0"], 3), mixed_s=round(times["b"], 3),
                         gain=round(times["0"] / max(times["b"], 1e-9), 2))
        print("  fp32 %s %s" % (name, res[name]), flush=True)
    return res


def run_case(tmp, name, src, kind, fraction, radius, length):
    from cam2027.gpu import runner
    from cam2027.project import rotary

    out = {"source": src, "kind": kind}
    t0 = time.perf_counter()
    proj = _placed_project(tmp, src, name, radius, length)
    out["import_s"] = round(time.perf_counter() - t0, 1)
    ball = b4._tool(proj, "6 mm ball end mill")
    params = dict(rotary.defaults(kind))
    if kind == "rotary4_finish":
        flat = b4._tool(proj, "6 mm flat end mill")
        rough, out["rough_cpu_s"] = _gen(proj, "rotary4_rough", flat, rotary.defaults("rotary4_rough"))
        params["from_rough"] = rough.Name
    full = os.environ.get("BENCH_FULL_CPU") == "1"
    if full:  # opération CPU d'abord : caches de la pièce (maillage allégé...) chauds pour les deux mesures
        os.environ["CAM2027_GPU"] = "0"
        print("  CPU operation (cold)", flush=True)
        _op, out["op_cpu_cold_s"] = _gen(proj, kind, ball, params)
    os.environ["CAM2027_GPU"] = "1"
    runner.reset()
    print("  GPU operation (GPU process start)", flush=True)
    prof = os.environ.get("BENCH_PROFILE")
    with Recorder() as rec0:
        _op, out["op_gpu_first_s"] = _profiled(prof and prof + ".cold", _gen, proj, kind, ball, params)
    out["gpu_heights_first_s"] = round(sum(c["s"] for c in rec0.calls), 2)
    print("  GPU operation", flush=True)
    with Recorder() as rec:
        op_gpu, out["op_gpu_s"] = _profiled(prof, _gen, proj, kind, ball, params)
    dump = os.environ.get("BENCH_DUMP")
    if dump:  # G-code de l'opération GPU (comparaison avant / après une optimisation)
        with open(dump, "w", encoding="utf-8") as f:
            f.write("\n".join(c.toGCode() for c in op_gpu.Path.Commands))
    out["gpu"] = runner.status()
    out["gpu_heights_s"] = round(sum(c["s"] for c in rec.calls), 2)
    out["op_gpu_rest_s"] = round(out["op_gpu_s"] - out["gpu_heights_s"], 2)
    out["op_gpu_s"] = round(out["op_gpu_s"], 2)
    print("  GPU op %.1f s (heights %.1f s), %s" % (out["op_gpu_s"], out["gpu_heights_s"], out["gpu"]), flush=True)
    if os.environ.get("BENCH_NO_COMPARE") != "1":
        out["compare"] = _compare(rec.calls, fraction)
        print("  compare %s" % out["compare"], flush=True)
    cutters = [c for c in os.environ.get("BENCH_CUTTERS", "").split(",") if c]
    if cutters:
        out["cutters"] = _cutters_compare(rec.calls, cutters)
    if os.environ.get("BENCH_FP32") == "1":  # noyau float32 + double contre noyau double (mêmes appels)
        out["fp32"] = _fp32_compare(rec.calls, [c for c in os.environ.get("BENCH_FP32_CUTTERS", "flat,t11").split(",")
                                                 if c])
    if full:
        os.environ["CAM2027_GPU"] = "0"
        with Recorder() as rc:
            op_cpu, t = _gen(proj, kind, ball, params)
        out["op_cpu_s"] = round(t, 2)
        out["cpu_heights_s"] = round(sum(c["s"] for c in rc.calls), 2)
        out["op_cpu_rest_s"] = round(t - out["cpu_heights_s"], 2)
        out["gain_op"] = round(t / max(out["op_gpu_s"], 1e-9), 2)
        out["path_diff_mm"], out["cmds_gpu"], out["cmds_cpu"] = _moves_diff(op_gpu, op_cpu)
        os.environ["CAM2027_GPU"] = "1"
    proj.close()
    return out


#: cas : (fichier, opération, rayon et longueur du brut) ; carpe koï Ø50 (scénarios Astra), figurine R25 x 100
CASES = {
    "carp_r3d": lambda: (CARP, "rotary3d", 25.0, 210.0),
    "fig_r3d": lambda: (b4.FIGURINE, "rotary3d", 25.0, 100.0),
    "fig_finish4": lambda: (b4.FIGURINE, "rotary4_finish", 25.0, 100.0),
}


def main():
    FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
    from cam2027.project import parallel_rotary

    parallel_rotary._gui_up = lambda: True  # comme dans Fraiz : gros calculs CPU dans des processus à part
    fraction = float(os.environ.get("BENCH_CPU_FRACTION", "1"))
    tmp = tempfile.mkdtemp(prefix="cam2027-gpubench-")
    res = {}
    for name in os.environ.get("BENCH_CASES", "carp_r3d,fig_r3d,fig_finish4").split(","):
        src, kind, radius, length = CASES[name]()
        print("== %s (%s)" % (name, kind), flush=True)
        try:
            res[name] = run_case(tmp, name, src, kind, fraction, radius, length)
        except BaseException:
            import traceback

            print("  FAILED\n" + traceback.format_exc(), flush=True)
            raise
        print(json.dumps(res[name], ensure_ascii=False, indent=1, default=str), flush=True)
        path = os.environ.get("BENCH_OUT")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=1, default=str)
    return res


if not getattr(FreeCAD, "_bench_gpu_done", False):
    FreeCAD._bench_gpu_done = True
    main()
