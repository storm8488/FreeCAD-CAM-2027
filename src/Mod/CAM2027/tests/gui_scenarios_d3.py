# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios d'interface du flux D3 (jour 5 : ébauche sur brut avec fraise boule, reprise des marches), appelés
par ``gui_scenarios.py``. Les aides du pilote sont passées par ``h`` (globals du script principal)."""

import os


def scenario_stockrough_ball(h, scenario, tmp):
    """Dôme sur une base : « Ajouter une opération », ébauche sur brut, fraise boule de 6 mm choisie dans le
    dialogue, « Reprise des marches » cochée dans l'éditeur ; recalcul : profil boule et niveaux de reprise dans
    le rapport ; contrôle matière sans entaille ; export."""
    import FreeCAD
    import FreeCADGui
    import Part

    tr, log, problem = h["tr"], h["log"], h["problem"]
    QtWidgets = h["QtWidgets"]
    V = FreeCAD.Vector
    dome = Part.makeSphere(20.0, V(30, 20, -8)).common(Part.makeBox(60, 40, 30, V(0, 0, 5)))
    path = os.path.join(tmp, "d3-dome.step")
    Part.makeBox(60, 40, 5).fuse(dome).removeSplitter().exportStep(path)
    h["new_project"](scenario, "Ball roughing")
    h["driver"].open_files.append(path)
    h["run_command"](scenario, "CAM2027_ImportModel")
    h["run_command"](scenario, "CAM2027_StockFixture")
    proj = h["project"]()
    if not proj.has_job:
        problem(scenario, "Stock and fixture did not create the job")
        return
    ball = [t for t in proj.library.search("6 mm ball end mill") if t.tool_type == "ballend"][0]
    asm = proj.library.assemblies_for_tool(ball.id)[0].id

    def add(dlg):
        h["combo_select"](h["find_combo_with"](dlg, "stockrough"), "stockrough")
        dlg.asm.set_assembly(asm)
        dlg._fill_presets()
        return True

    FreeCADGui.Selection.clearSelection()
    h["driver"].handlers[tr("Add operation")] = add
    h["run_command"](scenario, "CAM2027_AddOperation")
    from cam2027.gui import opeditor

    editors = list(opeditor._open_editors)
    if not editors:
        problem(scenario, "Add operation opened no editor")
        return
    ed = editors[0]
    if "StepRest" not in ed.widgets or "MaxStepHeight" not in ed.widgets:
        problem(scenario, "step rest settings missing from the editor: %s" % sorted(ed.widgets))
    else:
        box = ed.widgets["StepRest"][1]
        if not isinstance(box, QtWidgets.QCheckBox):
            problem(scenario, "step rest is not a check box: %r" % box)
        else:
            box.setChecked(True)
    h["accept_open_editors"](scenario)
    proj = h["project"]()
    ops = proj.operations()
    if len(ops) != 1:
        problem(scenario, "stock roughing not created (%d operations)" % len(ops))
        return
    h["run_command"](scenario, "CAM2027_Compute")
    op = proj.base_operation(ops[0])
    log("  report: %s" % op.Report)
    if "ball profile" not in op.Report or "step level(s)" not in op.Report:
        problem(scenario, "ball profile or step levels missing from the report: %s" % op.Report)
    seen = []
    h["driver"].handlers[tr("Verification")] = lambda dlg: (seen.append((dlg.status, dlg.rows)), True)[1]
    h["run_command"](scenario, "CAM2027_MaterialCheck")
    rep = proj.last_check() or {}
    log("  gouge %s" % rep.get("gouge_max"))
    if rep.get("gouge_max") != 0.0:
        problem(scenario, "gouge with the ball end mill: %s" % rep.get("gouge_max"))
    out = os.path.join(tmp, "%s.nc" % scenario)
    h["driver"].handlers[tr("Export G-code")] = lambda dlg: h["_export"](dlg, out)
    h["run_command"](scenario, "CAM2027_Export")
    if not os.path.isfile(out):
        problem(scenario, "G-code not exported")


def scenarios(h, files, tmp):
    return (("d3-stockrough-ball", lambda: scenario_stockrough_ball(h, "d3-stockrough-ball", tmp)),)
