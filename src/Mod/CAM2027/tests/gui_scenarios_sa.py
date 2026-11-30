# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios de la simulation de Fraiz pour tous les jobs (``gui/rotarysim.py``, ``project/sim_play.py``), appelés
par ``gui_scenarios.py``. Chacun ouvre la simulation par « Simulation » (aucun message attendu) :

- ``sa-pocket`` : grande poche 3 axes (plaque 300 x 200, poche 260 x 160 x 12, fraise plate 6) ;
- ``sa-3d`` : finition 3D d'un dôme (boule 6) ;
- ``sa-two-sided`` : recto-verso (une poche par face) : face A, retournement du brut, face B ;
- ``sa-indexed`` : barre sur brut rond, poche indexée à A90.

Mesures : ouverture, « Aller à la fin » dès l'ouverture (durée, pause) face au contrôle matière (durée), carte finale
identique, images/s et plus longue pause en lecture (×100, Max, simulation rouverte) ; captures (``SA_SHOTS``).
Plafonds : images/s ``SA_MIN_FPS`` (20), pause en lecture ``SA_MAX_PAUSE`` (1 s, comme le contrôle matière).
"""

import math
import os
import time
import traceback

import FreeCAD
import FreeCADGui

G = None
MIN_FPS = float(os.environ.get("SA_MIN_FPS", "20"))
MAX_PAUSE = float(os.environ.get("SA_MAX_PAUSE", "1.0"))
SHOTS = os.environ.get("SA_SHOTS")


def _rs():
    from tests import gui_scenarios_rs as rs

    rs.G = G
    return rs


def _shot(name):
    """Captures rendues par Fraiz (vue 3D ``saveImage`` et panneau ``grab``), jamais l'écran."""
    if not SHOTS:
        return
    from cam2027.gui import shell

    os.makedirs(SHOTS, exist_ok=True)
    view = FreeCADGui.ActiveDocument.ActiveView
    path = os.path.join(SHOTS, name + "-3d.png")
    view.saveImage(path, 1280, 900, "Current")
    shell.inspector().grab().save(os.path.join(SHOTS, name + "-panel.png"))
    G.log("  SA capture %s" % path)


def _open(scenario, proj):
    from cam2027.gui import shell
    from cam2027.gui.rotarysim import SimulationPage

    FreeCAD.setActiveDocument(proj.doc.Name)
    G.pump(0.3)
    gaps = _rs()._Gaps()
    t0 = time.time()
    msgs = G.run_command(scenario, "CAM2027_Simulate")
    page = shell.inspector().page
    if msgs:
        G.problem(scenario, "Simulate showed a message: %s" % msgs)
    if not isinstance(page, SimulationPage):
        G.problem(scenario, "simulation page not shown (%r)" % page)
        return None, gaps
    p = page.player
    G.log("  SA %s: %s opened in %.1f s (longest pause %.2f s), %d steps, %d operations, path %.0f mm, display %s, "
          "skipped %s" % (scenario, type(p).__name__, time.time() - t0, gaps.worst, p.count, len(p.ops), p.length,
                          page.scene.shown.shape, p.skipped))
    _rs()._count_ticks(page)
    return page, gaps


def _maps(player):
    if hasattr(player, "zmaps"):
        return [z.top for z in player.zmaps]
    return [player.stock.r, player.stock.deep]


def _check_maps(proj, rep):
    if "two_sided" in rep:
        return [proj.last_two_sided["zmap_A"].top, proj.last_two_sided["zmap_B"].top]
    if rep.get("rotary"):
        return [proj.last_rotary.r, proj.last_rotary.deep]
    return [proj.last_zmap.top]


def _shown_objects(proj):
    """Objets du document visibles (la simulation les masque tous)."""
    return [o.Name for o in proj.doc.Objects if getattr(o, "ViewObject", None) is not None and o.ViewObject.Visibility]


def measure(scenario, proj, tag, flip=False):
    """« Aller à la fin » depuis l'ouverture (durée, pause) face au contrôle matière (durée, carte identique), puis
    lecture ×100 et Max, chacune sur une simulation rouverte (images/s, pause) ; recto-verso : retournement
    montré."""
    import numpy as np
    from cam2027.gui.rotarysim import SPEEDS

    rs = _rs()
    page, gaps = _open(scenario, proj)
    if page is None:
        return
    p = page.player
    G.pump(0.5)
    shown = _shown_objects(proj)
    if shown:
        G.problem(scenario, "document objects shown during the simulation: %s" % shown)
    _shot("%s-01-open" % tag)
    gaps.reset()
    t0 = time.time()
    page.end_button.click()
    while (p.done < p.count or page.seeking) and time.time() - t0 < 3600:
        rs._loop(0.2)
    t_end = time.time() - t0
    G.log("  SA %s: go to the end %.1f s from the opening, longest pause %.2f s (%d / %d)" % (
        scenario, t_end, gaps.worst, p.done, p.count))
    if gaps.worst > MAX_PAUSE:
        G.problem(scenario, "go to the end: interface paused %.2f s (> %.2f)" % (gaps.worst, MAX_PAUSE))
    _shot("%s-02-end" % tag)
    got = [a.copy() for a in _maps(p)]
    t0 = time.time()
    rep = proj.material_check()
    t_check = time.time() - t0
    same = all(np.array_equal(a, b) for a, b in zip(got, _check_maps(proj, rep)))
    G.log("  SA %s: material check %.1f s (go to the end / check = %.2f), same map %s, gouge max %.3f mm" % (
        scenario, t_check, t_end / max(t_check, 1e-9), same, rep.get("gouge_max", 0.0)))
    if not same:
        G.problem(scenario, "final map differs from the material check")
    from cam2027.gui import shell

    gaps.timer.stop()
    shell.inspector().close_page()
    G.pump(0.3)
    # lecture : chaque vitesse sur une simulation rouverte (aucun instantané de la fin déjà calculée), mesurée
    # tant que la lecture dure
    for k, (label, seconds) in enumerate((("x100", 6.0), ("Max", 6.0))):
        page, gaps = _open(scenario, proj)
        if page is None:
            return
        p = page.player
        page.speed.setCurrentIndex([s[0] for s in SPEEDS].index(label))
        page.play_button.click()
        gaps.reset()
        before, frames0, t0 = p.done, page.ticks, time.time()
        while page.playing and time.time() - t0 < seconds:
            rs._loop(0.05)
        dt = time.time() - t0
        fps, pause, swept = (page.ticks - frames0) / dt, gaps.worst, p.done - before
        G.log("  SA %s: %s %.1f images/s over %.1f s, longest pause %.2f s, %d steps, at %.1f %%" % (
            scenario, label, fps, dt, pause, swept, 100.0 * page.shown / max(p.length, 1e-9)))
        if fps < MIN_FPS and dt >= 2.0:  # lecture finie plus tôt : trop peu d'images pour juger
            G.problem(scenario, "%s: %.1f images/s (< %.0f)" % (label, fps, MIN_FPS))
        if pause > MAX_PAUSE:
            G.problem(scenario, "%s: interface paused %.2f s (> %.2f)" % (label, pause, MAX_PAUSE))
        _shot("%s-%02d-%s" % (tag, k + 3, label.lower()))
        if page.playing:
            page.play_button.click()
        gaps.timer.stop()
        if not flip or label != "Max":
            shell.inspector().close_page()
            G.pump(0.3)
    if flip:  # recto-verso : face A usinée, au milieu du retournement, puis juste après
        s = p.ops[p.flip_op][2]
        for name, d in (("side-a", p.distance[s - 1]), ("flip", 0.5 * (p.distance[s - 1] + p.distance[s])),
                        ("side-b", p.distance[s] + 1e-6)):
            page._request(d)
            t0 = time.time()
            while page.seeking and time.time() - t0 < 120:
                rs._loop(0.1)
            rs._loop(0.3)
            turn = p.pose(page.shown)[0][3]
            G.log("  SA %s: %s at %.1f %%, turn %.2f, block shown %d, document objects shown %s" % (
                scenario, name, 100.0 * page.shown / p.length, turn, page.scene.active, _shown_objects(proj)))
            if name == "flip" and not 0.0 < turn < 1.0 or name == "side-b" and page.scene.active != 1:
                G.problem(scenario, "stock turn-over not shown (%s: turn %.2f, block %d)" % (name, turn,
                                                                                          page.scene.active))
            if _shown_objects(proj):
                G.problem(scenario, "document objects shown during the simulation (%s)" % name)
            _shot("%s-%s" % (tag, name))
        shell.inspector().close_page()
        G.pump(0.3)


def _new(name, shape, stock=None, two_sided=None):
    from cam2027.project.project import Project
    from cam2027.project import twosided
    from cam2027.tools.library import starter_library
    from tests.test_nuit_s3 import machine

    path = os.path.join(G_TMP, name.replace(" ", "_") + ".step")
    shape.exportStep(path)
    proj = Project.create(name, starter_library(), machine())
    part = proj.import_model(path, label="Part").objects[0]
    proj.create_job([part], stock=stock or {"kind": "box_margins", "xy": 10.0, "z_top": 0.0, "z_bottom": 0.0})
    if two_sided:
        twosided.enable(proj, two_sided)
    return proj


def _tool(proj, name):
    t = proj.library.search(name)[0]
    return proj.library.assemblies_for_tool(t.id)[0].id, t.presets[0].id


def scenario_pocket(scenario):
    import Part

    V = FreeCAD.Vector
    plate = Part.makeBox(300, 200, 30).cut(Part.makeBox(260, 160, 12, V(20, 20, 18)))
    proj = _new("SA pocket", plate)
    clone = proj.job.Model.Group[0]
    floor = ["Face%d" % i for i, f in enumerate(clone.Shape.Faces, 1)
             if f.Surface.__class__.__name__ == "Plane" and abs(f.BoundBox.ZMax - 18) < 1e-6
             and abs(f.BoundBox.ZMin - 18) < 1e-6][0]
    asm, pre = _tool(proj, "6 mm flat end mill")
    proj.add_operation("pocket", "Big pocket", asm, pre, base=[(clone, [floor])],
                       params={"StepDown": 1.0, "StepOver": 30, "OffsetPattern": "Offset",
                               "ClearingPattern": "Offset"})
    proj.compute()
    measure(scenario, proj, "sa-pocket")


def scenario_3d(scenario):
    import Part

    V = FreeCAD.Vector
    dome = Part.makeSphere(70.0, V(60, 40, -45)).common(Part.makeBox(120, 80, 40, V(0, 0, 5)))
    proj = _new("SA 3D", Part.makeBox(120, 80, 5).fuse(dome).removeSplitter())
    clone = proj.job.Model.Group[0]
    asm, pre = _tool(proj, "6 mm ball end mill")
    proj.add_operation("surface3d", "Dome finishing", asm, pre, base=[(clone, [])],
                       params={"CutPattern": "ZigZag", "StepOver": 4, "SampleInterval": 0.1})
    proj.compute()
    measure(scenario, proj, "sa-3d")


def scenario_two_sided(scenario):
    from cam2027.project import twosided
    from tests.test_nuit_s3 import POCKET_A, POCKET_B, make_two_sided_part, planar_face_at

    path = os.path.join(G_TMP, "sa-two-sided.step")
    shape = make_two_sided_part(path)
    proj = _new("SA two sided", shape, {"kind": "box_margins", "xy": 15.0, "z_top": 0.0, "z_bottom": 0.0}, "Y")
    asm, pre = _tool(proj, "6 mm flat end mill")
    params = {"StepDown": 1.5, "StepOver": 40, "OffsetPattern": "Offset", "ClearingPattern": "Offset"}
    clone_a = twosided.jobs(proj)["A"].Model.Group[0]
    face_a = planar_face_at(clone_a, 10 - POCKET_A[3], math.pi * POCKET_A[2] ** 2)
    proj.add_operation("pocket", "Pocket A", asm, pre, base=[(clone_a, [face_a])], params=params)
    twosided.set_side(proj, "B")
    clone_b = proj.job.Model.Group[0]
    face_b = planar_face_at(clone_b, 10 - POCKET_B[3], math.pi * POCKET_B[2] ** 2)
    proj.add_operation("pocket", "Pocket B", asm, pre, base=[(clone_b, [face_b])], params=params)
    proj.compute()
    measure(scenario, proj, "sa-two-sided", flip=True)


def scenario_indexed(scenario):
    from tests.test_sim_all import _rotary_project

    proj = _rotary_project("SA indexed", True)
    proj.compute()
    measure(scenario, proj, "sa-indexed")


G_TMP = None


def _run(scenario, fn):
    try:
        fn(scenario)
    except Exception:
        G.problem(scenario, "scenario crashed:\n%s" % traceback.format_exc())


def scenarios(h, files, tmp):
    global G, G_TMP
    import types

    G = types.SimpleNamespace(**h)
    G_TMP = tmp
    return tuple((name, (lambda name=name, fn=fn: _run(name, fn))) for name, fn in (
        ("sa-pocket", scenario_pocket), ("sa-3d", scenario_3d), ("sa-two-sided", scenario_two_sided),
        ("sa-indexed", scenario_indexed)))
