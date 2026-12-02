# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, S3 (C135) : outil modifié dans « Choisir l'outil » puis choisi, par l'interface (``gui_scenarios.py``).

``s3-edit-then-choose`` : ébauche 4 axes à la fraise plate 6 mm (créée par le projet) ; l'opération rouverte
comme par un double-clic ; « Choisir… », diamètre 0,5 mm dans la fiche, « Appliquer les modifications », puis
« Choisir » : le bloc Outil montre Ø0,5 mm ; OK : le contrôleur d'outil et le parcours suivent la fraise de 0,5 mm.
"""

import os
import traceback

import FreeCAD

G = None


def scenario_edit_then_choose(scenario, tmp):
    from tests.gui_scenarios_c4 import _machine_with_a
    from tests.test_jour4_c4 import ROT_R, rotary_part

    h = vars(G)
    tr, QtWidgets = G.tr, G.QtWidgets
    step = os.path.join(tmp, "s3-edit.step")
    rotary_part(step)
    G.new_project(scenario, "Edit then choose")
    G.driver.open_files.append(step)
    G.run_command(scenario, "CAM2027_ImportModel")
    _machine_with_a(h)
    G.run_command(scenario, "CAM2027_Machine")

    def round_bar(dlg):
        G.combo_select(G.find_combo_with(dlg, "cylinder_x"), "cylinder_x")
        for spin in dlg.findChildren(QtWidgets.QDoubleSpinBox):
            if abs(spin.value() - 25.0) < 1e-9:  # rayon (25 par défaut)
                spin.setValue(ROT_R)
        return True

    G.driver.handlers[tr("Stock and fixture")] = round_bar
    G.run_command(scenario, "CAM2027_StockFixture")
    proj = G.project()
    if not proj.has_job:
        G.problem(scenario, "round bar job not created")
        return
    lib = proj.library
    flat6 = lib.search("6 mm flat end mill")[0]
    asm6 = lib.assemblies_for_tool(flat6.id)[0].id

    from cam2027.project import rotary

    title = tr(rotary.KINDS4["rotary4_rough"])  # le titre du dialogue suit la stratégie
    op, _rec = rotary.add_operation(proj, "rotary4_rough", "Rough", asm6, flat6.presets[0].id,
                                    params={"stepover": 3.0, "sample": 1.0, "step_down": 3.0})
    proj.doc.recompute()
    before = op.Path.toGCode()
    G.log("  S3 created: %s, TC D %.3f, %d G-code lines" % (
        G.tool_label(lib.tool(proj.registry[op.Name]["tool_id"])), float(op.ToolController.Tool.Diameter),
        len(op.Path.Commands)))

    seen = {}

    def edit_choose(dlg):
        seen["before"] = dlg.asm.name_label.text()
        dlg.asm.select_button.click()  # « Choisir… »
        G.pump(0.3)
        from cam2027.gui import panels

        win = panels.tool_library_window()
        seen["window"] = win is not None and win.isVisible() and win.is_picking()
        if not seen["window"]:
            return False
        seen["current"] = win.panel.current.name if win.panel.current is not None else None
        win.panel.geom_widgets["diameter"].setValue(0.5)
        warned = []
        old_warn, panels._warn = panels._warn, warned.append
        try:
            # onglet Fraise (celui du Porte-outil a aussi un bouton « Appliquer »)
            apply_btn = next(b for b in win.panel.tabs.widget(0).findChildren(QtWidgets.QPushButton)
                             if b.text() == tr("Apply changes"))
            apply_btn.click()  # « Appliquer les modifications »
            G.pump(0.2)
        finally:
            panels._warn = old_warn
        from cam2027.gui import state

        seen["warn"] = warned
        seen["library_d"] = state.library().tools[win.panel.current.id].geometry.diameter
        win.choose_button.click()  # « Choisir »
        G.pump(0.2)
        seen["closed"] = not win.isVisible()
        seen["after"] = dlg.asm.name_label.text()
        dlg.grab().save(os.path.join(G.OUT, "s3-edit-then-choose.png"))  # bloc Outil après « Choisir »
        dlg.stepover.setValue(0.4)
        return True

    G.driver.handlers[title] = edit_choose
    from cam2027.gui.commands import open_wrap_dialog

    open_wrap_dialog(G.project(), op)
    G.pump(0.3)
    proj = G.project()
    op = proj.doc.getObject(op.Name)
    rec = proj.registry[op.Name]
    lib = proj.library
    G.log("  S3 dialog: %s" % seen)
    G.log("  S3 after OK: %s, TC D %.3f, %d G-code lines, state %s" % (
        G.tool_label(lib.tool(rec["tool_id"])), float(op.ToolController.Tool.Diameter), len(op.Path.Commands),
        proj.operation_state(op)))
    if seen.get("library_d") != 0.5 or seen.get("warn"):
        G.problem(scenario, "tool not edited in the library: %s" % seen)
    if not seen.get("window") or not seen.get("closed"):
        G.problem(scenario, "tool window not opened or not closed on choose: %s" % seen)
    if "0.5 mm" not in seen.get("after", ""):
        G.problem(scenario, "Tool block still shows the old tool: %s" % seen.get("after"))
    if abs(lib.tool(rec["tool_id"]).geometry.diameter - 0.5) > 1e-9 \
            or abs(float(op.ToolController.Tool.Diameter) - 0.5) > 1e-6:
        G.problem(scenario, "the operation did not take the edited tool")
    if op.Path.toGCode() == before:
        G.problem(scenario, "toolpath not recomputed with the edited tool")
    if proj.operation_state(op) not in ("computed", "warning"):
        G.problem(scenario, "operation state %s after the tool change" % proj.operation_state(op))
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

    from cam2027.gui.toolpicker import tool_label

    G = types.SimpleNamespace(tool_label=tool_label, **h)
    return (
        ("s3-edit-then-choose", lambda: _run("s3-edit-then-choose",
                                              lambda: scenario_edit_then_choose("s3-edit-then-choose", tmp))),
    )
