# SPDX-License-Identifier: LGPL-2.1-or-later
"""Banc de mesure des fonctions 4 axes (nuit 6, lot C) : temps de génération, check, simulation
animée, longueur de parcours, levées et liaisons, durée d'usinage estimée, empreinte du parcours.

Lancement (FreeCAD 1.1.4)::

    FreeCADCmd.exe -M src/Mod/CAM2027 src/Mod/CAM2027/tests/bench_n6_4axes.py

Variables : ``BENCH_OUT`` (fichier JSON du résultat), ``BENCH_CASES`` (``fig,cyl,mush`` par défaut),
``BENCH_PROFILE`` (dossier : un ``.prof`` cProfile par mesure), ``BENCH_FIGURINE`` (STL de la figurine),
``BENCH_FIG_PARAMS`` (JSON ``{"rough": {...}, "finish": {...}}`` : réglages de la figurine),
``BENCH_SERIAL`` (calcul des hauteurs en série, pour le profilage ; sinon comme dans Fraiz).
Le fichier de l'utilisateur n'est jamais modifié : il est copié dans un dossier temporaire."""

import hashlib
import json
import math
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import FreeCAD  # noqa: E402
import Part  # noqa: E402

V = FreeCAD.Vector
NOTES = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Claude-Data", "claude_pzs8sxrjxfjjc", "side-session-notes",
                     "local_1b6a2a22-0ca4-416f-bece-1ed370ba0168")
FIGURINE = os.environ.get("BENCH_FIGURINE", os.path.join(NOTES, "figurine.stl"))
RAPID = 5000.0  # mm/min, avance des rapides pour la durée estimée
PROFILE = os.environ.get("BENCH_PROFILE")


def _machine():
    from cam2027.project.machine import MachineProfile, RotaryAxis

    m = MachineProfile("bench", controller="grbl", post_processor="grbl",
                       post_processor_args="--no-show-editor --precision=4", travel_x_mm=400.0, travel_y_mm=400.0,
                       travel_z_mm=130.0, max_feed_xy_mm_min=RAPID, max_feed_z_mm_min=3000.0)
    m.rotary = RotaryAxis(present=True, about="X", center_offset_mm=(0.0, 0.0), positive_direction="right_hand",
                          min_deg=-100000.0, max_deg=100000.0, max_feed_deg_min=3600.0, chuck_diameter_mm=80.0)
    return m


def _timed(name, fn, out):
    """Exécute ``fn`` (profilée si ``BENCH_PROFILE``) ; temps en secondes dans ``out[name]``."""
    t0 = time.perf_counter()
    if PROFILE:
        import cProfile

        os.makedirs(PROFILE, exist_ok=True)
        prof = cProfile.Profile()
        res = prof.runcall(fn)
        prof.dump_stats(os.path.join(PROFILE, name.replace(" ", "_") + ".prof"))
    else:
        res = fn()
    out[name] = round(time.perf_counter() - t0, 3)
    print("  %-34s %8.2f s" % (name, out[name]), flush=True)
    return res


def path_metrics(obj):
    """Longueurs (coupe, liaisons), levées, durée estimée et empreinte des commandes d'une opération.

    Longueur d'un mouvement : XYZ plus l'arc de A au rayon moyen de la pointe (distance à l'axe X)."""
    cut = link = 0.0
    lifts = rapids = 0
    t_min = 0.0
    g93 = False
    pos = {"X": 0.0, "Y": 0.0, "Z": 0.0, "A": 0.0}
    started = False
    h = hashlib.md5()
    for c in obj.Path.Commands:
        name = c.Name
        p = c.Parameters
        h.update((name + repr(sorted((k, round(v, 6)) for k, v in p.items()))).encode())
        if name == "G93":
            g93 = True
            continue
        if name == "G94":
            g93 = False
            continue
        if name not in ("G0", "G00", "G1", "G01"):
            continue
        new = dict(pos)
        for k in "XYZA":
            if k in p:
                new[k] = float(p[k])
        if not started:
            pos, started = new, True
            continue
        r0 = math.hypot(pos["Y"], pos["Z"])
        r1 = math.hypot(new["Y"], new["Z"])
        arc = math.radians(new["A"] - pos["A"]) * 0.5 * (r0 + r1)
        d = math.sqrt((new["X"] - pos["X"]) ** 2 + (new["Y"] - pos["Y"]) ** 2 + (new["Z"] - pos["Z"]) ** 2 + arc ** 2)
        if name in ("G0", "G00"):
            link += d
            rapids += 1
            if new["Z"] > pos["Z"] + 1e-6:
                lifts += 1
            t_min += d / RAPID
        else:
            f = float(p.get("F", 0.0) or 0.0)
            if g93 and f > 0:
                t_min += 1.0 / f / 60.0  # G93 : F inverse du temps, stockée /60 comme les mm/s
            elif f > 0:
                t_min += d / f / 60.0  # F des commandes FreeCAD : mm/s
            cut += d
        pos = new
    return {"cut_mm": round(cut, 1), "link_mm": round(link, 1), "rapids": rapids, "lifts": lifts,
            "time_min": round(t_min, 2), "commands": len(obj.Path.Commands), "md5": h.hexdigest()[:12]}


def _tool(proj, name):
    lib = proj.library
    t = [t for t in lib.search(name) if t.name.startswith(name)][0]
    return lib.assemblies_for_tool(t.id)[0].id, t.presets[0].id


def _figurine_project(tmp):
    """Figurine de l'utilisateur (copie) posée et mise à l'échelle dans un brut rond R25 x 100 (comme les
    scénarios fc-*) ; None si le fichier manque."""
    import Mesh
    import numpy as np

    from cam2027.project import modelplace
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    if not os.path.isfile(FIGURINE):
        print("figurine absente : %s" % FIGURINE)
        return None
    copy = os.path.join(tmp, "figurine.stl")
    shutil.copyfile(FIGURINE, copy)
    proj = Project.create("Bench figurine", starter_library(), _machine())
    proj.create_job([], stock={"kind": "cylinder_x", "radius": 25.0, "length": 100.0, "x_start": -50.0,
                               "center": (0.0, 0.0)})
    mesh = Mesh.Mesh(copy)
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
    part = proj.import_model(copy, label="Figurine", matrix=matrix).objects[0]
    proj.job.Model.addObject(part) if part not in proj.job.Model.Group else None
    proj.doc.recompute()
    return proj


def _bar_project(tmp):
    """Cylindre R25 x 100 (barre) avec un dessin à enrouler (rectangle + cercle)."""
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    proj = Project.create("Bench bar", starter_library(), _machine())
    step = os.path.join(tmp, "bar.step")
    Part.makeCylinder(25.0, 100.0, V(-50, 0, 0), V(1, 0, 0)).exportStep(step)
    part = proj.import_model(step, label="Bar").objects[0]
    proj.create_job([part], stock={"kind": "cylinder_x", "radius": 25.0, "length": 100.0, "x_start": -50.0,
                                   "center": (0.0, 0.0)})
    poly = Part.makePolygon([V(-40, 30, 0), V(-10, 30, 0), V(-10, 60, 0), V(-40, 60, 0), V(-40, 30, 0)])
    circ = Part.Wire(Part.makeCircle(12.0, V(20, 100, 0)))
    obj = proj.doc.addObject("Part::Feature", "Drw")
    obj.Shape = Part.Compound([poly, circ])
    proj.doc.recompute()
    return proj, obj


def _clear_memo():
    from cam2027.project import rotary

    rotary._MEMO.clear()


def _check_and_play(proj, out, key):
    from cam2027.project import sim_rotary_play

    rep = _timed(key + " check", lambda: proj.material_check(), out["times"])
    out["check"] = {k: rep.get(k) for k in ("rapid_hits", "gouge_cells", "gouge_max", "buried_hits")}

    def play():
        p = sim_rotary_play.RotaryPlayer.from_project(proj)
        k = 0
        step = max(1, p.count // 200)  # 200 images, comme une lecture
        while p.done < p.count:
            k = min(p.count, k + step)
            p.advance(k)
        return p

    _timed(key + " play", play, out["times"])


def run_fig3d(tmp):
    """Figurine : finition 3D rotative seule (sans l'ébauche et la finition 4 axes)."""
    from cam2027.project import rotary

    out = {"times": {}, "ops": {}}
    proj = _timed("fig import", lambda: _figurine_project(tmp), out["times"])
    if proj is None:
        return None
    ball = _tool(proj, "6 mm ball end mill")
    _clear_memo()
    extra = json.loads(os.environ.get("BENCH_FIG_PARAMS", "{}")).get("r3d", {})
    r3d, _3 = _timed("fig rotary3d", lambda: rotary.add_operation(
        proj, "rotary3d", "R3D", ball[0], ball[1], params=dict(rotary.defaults("rotary3d"), **extra)), out["times"])
    out["ops"]["rotary3d"] = path_metrics(r3d)
    proj.doc.recompute()
    _check_and_play(proj, out, "fig r3d")
    proj.close()
    return out


def run_fig(tmp):
    from cam2027.project import rotary

    out = {"times": {}, "ops": {}}
    proj = _timed("fig import", lambda: _figurine_project(tmp), out["times"])
    if proj is None:
        return None
    flat = _tool(proj, "6 mm flat end mill")
    ball = _tool(proj, "6 mm ball end mill")
    _clear_memo()
    extra = json.loads(os.environ.get("BENCH_FIG_PARAMS", "{}"))  # réglages plus légers : {"rough": {}, "finish": {}}
    rp = dict(rotary.defaults("rotary4_rough"), **extra.get("rough", {}))
    rough, _r = _timed("fig rough4", lambda: rotary.add_operation(
        proj, "rotary4_rough", "Rough", flat[0], flat[1], params=rp), out["times"])
    fp = dict(rotary.defaults("rotary4_finish"), from_rough=rough.Name, **extra.get("finish", {}))
    finish, _f = _timed("fig finish4", lambda: rotary.add_operation(
        proj, "rotary4_finish", "Finish", ball[0], ball[1], params=fp), out["times"])
    out["ops"]["rough"] = path_metrics(rough)
    out["ops"]["finish"] = path_metrics(finish)
    _check_and_play(proj, out, "fig 4axes")
    # rotary3d seule (même figurine), ébauche et finish4 désactivées
    rough.Active = finish.Active = False
    r3d, _3 = _timed("fig rotary3d", lambda: rotary.add_operation(
        proj, "rotary3d", "R3D", ball[0], ball[1],
        params=dict(rotary.defaults("rotary3d"), **json.loads(os.environ.get("BENCH_FIG_PARAMS", "{}")).get("r3d", {}))),
        out["times"])
    out["ops"]["rotary3d"] = path_metrics(r3d)
    proj.doc.recompute()
    _check_and_play(proj, out.setdefault("r3d", {"times": out["times"]}), "fig r3d")
    proj.close()
    return out


def run_cyl(tmp):
    from cam2027.project import rotary

    out = {"times": {}, "ops": {}}
    proj, drw = _bar_project(tmp)
    flat = _tool(proj, "6 mm flat end mill")
    for kind in ("wrap_pocket", "wrap_contour"):
        op, _rec = _timed("cyl " + kind, lambda: rotary.add_operation(
            proj, kind, kind, flat[0], flat[1], base=[(drw, [])], params={"depth": -1.0, "radial_walls": True}),
            out["times"])
        out["ops"][kind] = path_metrics(op)
    proj.doc.recompute()
    _check_and_play(proj, out, "cyl wrap")
    proj.close()
    return out


def run_mush(tmp):
    """Champignon des tests V4 (pièce à surplomb, brut R25 x 60) : ébauche + finish4."""
    from cam2027.project import rotary
    from tests.test_v4_v1 import _project

    out = {"times": {}, "ops": {}}
    proj, lib = _project("Bench mushroom")
    flat = lib.search("6 mm flat end mill")[0]
    ball = lib.search("6 mm ball end mill")[0]
    _clear_memo()
    rough, _r = _timed("mush rough4", lambda: rotary.add_operation(
        proj, "rotary4_rough", "Rough", lib.assemblies_for_tool(flat.id)[0].id, flat.presets[0].id,
        params=rotary.defaults("rotary4_rough")), out["times"])
    fp = dict(rotary.defaults("rotary4_finish"), from_rough=rough.Name)
    finish, _f = _timed("mush finish4", lambda: rotary.add_operation(
        proj, "rotary4_finish", "Finish", lib.assemblies_for_tool(ball.id)[0].id, ball.presets[0].id, params=fp),
        out["times"])
    out["ops"]["rough"] = path_metrics(rough)
    out["ops"]["finish"] = path_metrics(finish)
    _check_and_play(proj, out, "mush")
    proj.close()
    return out


def main():
    FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
    if os.environ.get("BENCH_FAULT"):  # trace Python d'un plantage natif
        import faulthandler

        fault = open(os.environ["BENCH_FAULT"], "w")
        faulthandler.enable(fault, all_threads=True)
        import atexit
        import traceback

        atexit.register(lambda: (fault.write("atexit" + chr(10) + "".join(traceback.format_stack())), fault.flush()))
    if not os.environ.get("BENCH_SERIAL"):
        from cam2027.project import parallel_rotary

        parallel_rotary._gui_up = lambda: True  # comme dans Fraiz : gros calculs dans des processus à part
    cases = os.environ.get("BENCH_CASES", "fig,cyl,mush").split(",")
    tmp = tempfile.mkdtemp(prefix="cam2027-bench-")
    res = {}
    for name in cases:
        print("== %s" % name, flush=True)
        try:
            res[name] = globals()["run_" + name](tmp)
        except BaseException:
            import traceback

            print("BENCH EXCEPTION " + traceback.format_exc(), flush=True)
            raise
        print(json.dumps(res[name], ensure_ascii=False, indent=1), flush=True)
    path = os.environ.get("BENCH_OUT")
    if path:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    return res


# FreeCADCmd peut exécuter le fichier deux fois (script puis ouverture) : une seule mesure
if not getattr(FreeCAD, "_bench_n6_done", False):
    FreeCAD._bench_n6_done = True
    main()
