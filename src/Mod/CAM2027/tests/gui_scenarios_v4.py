# SPDX-License-Identifier: LGPL-2.1-or-later
"""Vrai 4 axes par l'interface, comme l'utilisateur (``gui_scenarios.py``) :

- ``v4-figurine`` : figurine de l'utilisateur (copie) ajustée dans un brut rond R 24,5 x 100, profil machine avec
  l'axe A et les courses 400 / 400 / 130 ; Usiner > Usinage rotatif > « Ébauche 4 axes » (fraise plate 6 mm,
  réglages par défaut) puis « Finition 4 axes » (fraise boule 6 mm, partant de l'ébauche, proposée d'office) ;
  la finition rouverte montre ses réglages ; simulation animée (lecture, aller à la fin) : même carte que le
  contrôle matière 4 axes ; contrôle matière : aucune entaille, aucun rapide dans la matière ; export grbl :
  fichier écrit, rien de bloquant, X Y Z dans les courses. Captures : ``V4_SHOTS`` (dossier).
"""

import os
import time
import traceback

import FreeCAD

G = None
SHOTS = os.environ.get("V4_SHOTS")
FINISH_STEPOVER = float(os.environ.get("V4_FINISH_STEPOVER", "0.6"))
FINISH_SAMPLE = float(os.environ.get("V4_FINISH_SAMPLE", "0.3"))


def _grab(widget, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        widget.grab().save(os.path.join(SHOTS, name + ".png"))


def _figurine(scenario, tmp):
    from tests import gui_scenarios_n5f5 as f5
    from tests import gui_scenarios_n6r as n6r

    n6r.G = f5.G = G
    real = __import__("tests.gui_scenarios_c4", fromlist=["*"])._machine_with_a
    try:  # même import que la simulation 4 axes, profil avec les courses
        __import__("tests.gui_scenarios_c4", fromlist=["*"])._machine_with_a = lambda h: (real(h), _wrap400(h))
        return n6r._figurine_round(scenario, tmp, radius=24.5, length=100.0, fit=True)
    finally:
        __import__("tests.gui_scenarios_c4", fromlist=["*"])._machine_with_a = real


def _wrap400(h):
    title = h["tr"]("Machine profile")
    base = h["driver"].handlers[title]

    def machine(page):
        ok = base(page)
        for key, value in (("travel_x_mm", "400"), ("travel_y_mm", "400"), ("travel_z_mm", "130")):
            page.widgets[key].setText(value)
        return ok

    h["driver"].handlers[title] = machine


def _rotary(scenario, proj, kind, tool_name, fill_more):
    """Usiner > Usinage rotatif, stratégie ``kind``, outil ``tool_name``, puis ``fill_more(dlg)`` ; OK."""
    tool = [t for t in proj.library.search(tool_name)][0]
    asm = proj.library.assemblies_for_tool(tool.id)[0].id
    seen = {}

    def fill(dlg):
        G.combo_select(G.find_combo_with(dlg, kind), kind)
        dlg.asm.user_chose = True
        dlg.asm.set_assembly(asm)
        dlg._fill_presets()
        fill_more(dlg, seen)
        _grab(dlg, "v4-dialog-%s" % kind)
        seen["t0"] = time.time()
        return True

    from cam2027.project.rotary import KINDS

    # le titre de la fenêtre suit la stratégie (G4, C049) : elle s'ouvre sur la stratégie par défaut (poche enroulée)
    G.driver.handlers[G.tr(KINDS["wrap_pocket"])] = fill
    before = set(o.Name for o in proj.wrapped_operations())
    msgs = G.run_command(scenario, "CAM2027_RotaryMachining")
    new = [o for o in proj.wrapped_operations() if o.Name not in before]
    G.log("  V4 %s: %s computed in %.1f s, messages %s" % (scenario, kind, time.time() - seen.get("t0", time.time()),
                                                         [t[:300] for _k, t in (msgs or [])]))
    if len(new) != 1:
        G.problem(scenario, "%s not created (%d new operations)" % (kind, len(new)))
        return None, seen
    rec = proj.registry[new[0].Name]
    G.log("  V4 %s: %s %s, state %s, params %s, info %s, warnings %s, G-code lines %d" % (
        scenario, kind, new[0].Label, proj.operation_state(new[0]), rec["params"], rec.get("info"),
        rec.get("warnings"), len(new[0].Gcode)))
    if proj.operation_state(new[0]) not in ("computed", "warning"):
        G.problem(scenario, "%s state %s" % (kind, proj.operation_state(new[0])))
    return new[0], seen


def scenario_figurine(scenario, tmp):
    import numpy as np

    from cam2027.gui import shell
    from cam2027.gui.commands import open_wrap_dialog
    from tests import gui_scenarios_rs as rs

    rs.G = G
    rs.SHOTS = SHOTS
    proj = _figurine(scenario, tmp)
    if proj is None:
        return
    m = proj.machine
    G.log("  V4 %s: machine travel %s / %s / %s, A %s, post %s" % (
        scenario, m.travel_x_mm, m.travel_y_mm, m.travel_z_mm, m.rotary.to_dict(), m.post_processor))

    def rough_fill(dlg, seen):
        seen["rough_fields"] = (dlg.stepover.value(), dlg.step_down.value(), dlg.sample.value(), dlg.leave.value())

    rough, _s = _rotary(scenario, proj, "rotary4_rough", "6 mm flat end mill", rough_fill)
    if rough is None:
        return
    G.log("  V4 %s: rough dialog defaults (stepover, step down, sample, leave) %s" % (scenario, _s["rough_fields"]))

    def finish_fill(dlg, seen):
        seen["from_rough"] = dlg.from_rough.currentData()
        dlg.manual_stepover.setChecked(True)  # pas saisi : « Pas manuel » coché (sinon pas tiré de la crête)
        dlg.stepover.setValue(FINISH_STEPOVER)
        dlg.sample.setValue(FINISH_SAMPLE)

    finish, seen = _rotary(scenario, proj, "rotary4_finish", "6 mm ball end mill", finish_fill)
    if finish is None:
        return
    if seen["from_rough"] != rough.Name:
        G.problem(scenario, "finish dialog did not offer the roughing (%r)" % seen["from_rough"])
    if os.environ.get("V4_SAVE"):  # projet enregistré pour une analyse hors interface
        proj.save(os.environ["V4_SAVE"])
        G.log("  V4 %s: saved %s, stock %s, part %s" % (scenario, os.environ["V4_SAVE"],
                                                        proj.job.Stock.Shape.BoundBox,
                                                        proj.job.Model.Group[0].Shape.BoundBox))

    # la finition rouverte (double-clic de la liste) : ses réglages et son ébauche ; annulée
    def check_edit(dlg):
        got = (dlg.current_kind(), dlg.from_rough.currentData(), round(dlg.stepover.value(), 3), dlg.kind.isEnabled())
        G.log("  V4 %s: finish reopened %s" % (scenario, got))
        if got != ("rotary4_finish", rough.Name, round(FINISH_STEPOVER, 3), False):
            G.problem(scenario, "finish reopened with %s" % (got,))
        _grab(dlg, "v4-dialog-edit")
        return False

    from cam2027.project.rotary import KINDS4

    G.driver.handlers[G.tr(KINDS4["rotary4_finish"])] = check_edit  # opération rouverte : titre de sa stratégie (G4, C049)
    open_wrap_dialog(proj, finish)
    G.pump(0.3)

    # simulation animée (« Simulation » d'un job à axe A)
    gaps = rs._Gaps()
    page = rs._open(scenario, proj, "CAM2027_Simulate")
    if page is None:
        return
    rs._count_ticks(page)
    from cam2027.gui.rotarysim import SPEEDS

    fps, pause, swept = rs._play(page, 6.0, [s[0] for s in SPEEDS].index("x100"), gaps)
    G.log("  V4 %s: x100 %.1f images/s, longest pause %.2f s, %d states" % (scenario, fps, pause, swept))
    if swept <= 0:
        G.problem(scenario, "simulation did not play")
    rs._shot("v4-sim-play")
    t0 = time.time()
    page.end_button.click()
    while page.player.done < page.player.count and time.time() - t0 < 3600:
        rs._loop(0.2)
    G.log("  V4 %s: go to the end %.1f s (%d / %d)" % (scenario, time.time() - t0, page.player.done,
                                                     page.player.count))
    rs._shot("v4-sim-end")
    gaps.timer.stop()
    got = page.player.stock

    # contrôle matière 4 axes par la commande (panneau de vérification)
    seen_check = []
    G.driver.handlers[G.tr("Verification")] = lambda dlg: (seen_check.append((dlg.status, dlg.rows)), True)[1]
    from cam2027.project import sim_rotary

    reports, check = [], sim_rotary.material_check
    def capture(project, *a, **k):  # la commande prend son propre objet ``Project`` : sa carte avec le rapport
        rep = check(project, *a, **k)
        reports.append((rep, project.last_rotary))
        return rep

    sim_rotary.material_check = capture
    t0 = time.time()
    try:
        G.run_command(scenario, "CAM2027_MaterialCheck")
    finally:
        sim_rotary.material_check = check
    if not reports:
        G.problem(scenario, "material check did not run")
        return
    rep, ref = reports[-1]
    same = page.player.done == page.player.count and np.array_equal(ref.r, got.r) and np.array_equal(ref.deep, got.deep)
    G.log("  V4 %s: material check %.1f s, status %s, gouge max %.3f mm (%d cells), rapids %d, hidden rapids %d, "
          "simulated %s, same map as the simulation %s" % (
              scenario, time.time() - t0, seen_check[0][0] if seen_check else None, rep["gouge_max"],
              rep["gouge_cells"], rep["rapid_hits"], rep.get("buried_rapid_hits", 0), rep["simulated"], same))
    if seen_check:
        G.log("  V4 %s: verification rows %s" % (scenario, [(c, s, r) for c, s, r, _p in seen_check[0][1]]))
    if rep["gouge_cells"]:
        G.problem(scenario, "material check: %d gouged cells (max %.3f mm at %s)" % (
            rep["gouge_cells"], rep["gouge_max"], rep["gouge_at"]))
    if rep["rapid_hits"]:
        G.problem(scenario, "material check: %d rapids in the material (at %s)" % (rep["rapid_hits"],
                                                                                  rep.get("rapid_hit_at")))
    if not same:
        G.problem(scenario, "simulation end differs from the material check")
    shell.inspector().close_page()
    G.pump(0.3)

    # export grbl, comme l'utilisateur (page Exporter)
    out = os.path.join(tmp, "%s.nc" % scenario)
    G.driver.handlers[G.tr("Export G-code")] = lambda dlg: G.__dict__["_export"](dlg, out)
    msgs = G.run_command(scenario, "CAM2027_Export")
    if not os.path.isfile(out):
        G.problem(scenario, "export wrote no file: %s" % [t[:400] for _k, t in (msgs or [])])
    else:
        _text, analysis, issues = proj.preview_gcode()
        bb = analysis["bbox"]
        G.log("  V4 %s: exported %s (%d lines), bbox X %s Y %s Z %s, max A rate %s, issues %s" % (
            scenario, out, sum(1 for _l in open(out, encoding="utf-8")), bb.get("X"), bb.get("Y"), bb.get("Z"),
            analysis.get("max_a_rate"), [(lvl, str(msg)[:160]) for lvl, msg in issues]))
        errors = [str(msg) for lvl, msg in issues if lvl == "error"]
        if errors:
            G.problem(scenario, "export issues: %s" % errors)
        travel = (m.travel_x_mm, m.travel_y_mm, m.travel_z_mm)
        for axis, t in zip("XYZ", travel):
            lo, hi = bb.get(axis, (0.0, 0.0))
            if t and hi - lo > t:
                G.problem(scenario, "%s span %.1f mm beyond the travel %.0f mm" % (axis, hi - lo, t))
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def _run(scenario, fn):
    try:
        fn()
    except Exception:
        G.problem(scenario, "scenario crashed:\n%s" % traceback.format_exc())


def scenarios(h, files, tmp):
    global G
    import types

    G = types.SimpleNamespace(**h)
    return (
        ("v4-figurine", lambda: _run("v4-figurine", lambda: scenario_figurine("v4-figurine", tmp))),
    )
