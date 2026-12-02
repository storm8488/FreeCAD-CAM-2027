# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, F7 : changer la fraise d'une opération 4 axes déjà calculée, par l'interface (``gui_scenarios.py``).

``f7-retool-4axis`` : pièce rotative du flux C4 dans un brut rond, profil avec l'axe A ; Usiner > Usinage rotatif
> « Ébauche 4 axes » à la fraise plate 6 mm ; contrôle matière ; l'opération rouverte comme par un double-clic
(``open_wrap_dialog``) : outil et préréglage modifiables, stratégie verrouillée ; fraise plate 3 mm choisie, OK :
le parcours est recalculé avec la nouvelle fraise (registre, contrôleur d'outil, G-code), le contrôle matière
d'avant est oublié, un nouveau contrôle ne trouve aucune entaille.
"""

import os
import traceback

import FreeCAD

G = None


def scenario_retool(scenario, tmp):
    from tests.gui_scenarios_c4 import _machine_with_a
    from cam2027.project.rotary import KINDS, KINDS4
    from tests.test_jour4_c4 import ROT_R, rotary_part

    h = vars(G)
    tr, QtWidgets = G.tr, G.QtWidgets
    step = os.path.join(tmp, "f7-retool.step")
    rotary_part(step)
    G.new_project(scenario, "Retool 4 axis")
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

    def asm_of(name):
        tool = lib.search(name)[0]
        return lib.assemblies_for_tool(tool.id)[0].id, tool

    asm6, flat6 = asm_of("6 mm flat end mill")
    asm3, flat3 = asm_of("3 mm flat end mill")

    def rough(dlg):
        G.combo_select(G.find_combo_with(dlg, "rotary4_rough"), "rotary4_rough")
        dlg.asm.user_chose = True
        dlg.asm.set_assembly(asm6)
        dlg._fill_presets()
        dlg.stepover.setValue(3.0)
        dlg.sample.setValue(1.0)
        dlg.step_down.setValue(3.0)
        return True

    # le titre de la fenêtre suit la stratégie (G4, C049) : elle s'ouvre sur la stratégie par défaut (poche enroulée)
    G.driver.handlers[tr(KINDS["wrap_pocket"])] = rough
    G.run_command(scenario, "CAM2027_RotaryMachining")
    proj = G.project()
    ops = [o for o in proj.wrapped_operations() if proj.registry[o.Name]["kind"] == "rotary4_rough"]
    if len(ops) != 1:
        G.problem(scenario, "4-axis roughing not created")
        return
    op = ops[0]
    before = op.Path.toGCode()
    G.log("  F7 created: tool %s, TC %s, %d G-code lines, state %s" % (
        flat6.name, op.ToolController.Name, len(op.Path.Commands), proj.operation_state(op)))
    G.driver.handlers[tr("Verification")] = lambda dlg: True
    G.run_command(scenario, "CAM2027_MaterialCheck")
    if G.project().last_check() is None:
        G.problem(scenario, "material check not recorded before the tool change")

    seen = {}

    def retool(dlg):
        seen.update(asm=dlg.asm.isEnabled(), preset=dlg.preset.isEnabled(), kind=dlg.kind.isEnabled(),
                    tip=dlg.kind.toolTip(), shown=dlg.asm.currentData())
        dlg.asm.user_chose = True
        dlg.asm.set_assembly(asm3)
        seen["preset_after"] = dlg.preset.currentData()
        return True

    G.driver.handlers[tr(KINDS4["rotary4_rough"])] = retool  # opération rouverte : titre de sa stratégie (G4, C049)
    from cam2027.gui.commands import open_wrap_dialog

    open_wrap_dialog(G.project(), op)
    G.pump(0.3)
    proj = G.project()
    op = proj.doc.getObject(op.Name)
    rec = proj.registry[op.Name]
    after = op.Path.toGCode()
    G.log("  F7 edit dialog: %s" % seen)
    G.log("  F7 after OK: tool %s, TC %s (D %.3f), %d G-code lines, state %s, check %s" % (
        lib.tool(rec["tool_id"]).name, op.ToolController.Name, float(op.ToolController.Tool.Diameter),
        len(op.Path.Commands), proj.operation_state(op), proj.last_check()))
    if not (seen.get("asm") and seen.get("preset")):
        G.problem(scenario, "tool or preset locked in the edit dialog: %s" % seen)
    if seen.get("kind") or not seen.get("tip"):
        G.problem(scenario, "strategy should stay locked with an explanation: %s" % seen)
    if seen.get("shown") != asm6:
        G.problem(scenario, "edit dialog did not show the operation's tool")
    if rec["tool_id"] != flat3.id or abs(float(op.ToolController.Tool.Diameter) - 3.0) > 1e-6:
        G.problem(scenario, "the operation did not take the new tool")
    if after == before:
        G.problem(scenario, "toolpath not recomputed with the new tool")
    if proj.operation_state(op) not in ("computed", "warning"):
        G.problem(scenario, "operation state %s after the tool change" % proj.operation_state(op))
    if proj.last_check() is not None:
        G.problem(scenario, "material check of the old tool still counted")
    G.run_command(scenario, "CAM2027_MaterialCheck")
    rep = G.project().last_check() or {}
    G.log("  F7 new material check: gouge %s" % rep.get("gouge_max"))
    if rep.get("gouge_max") is None or rep["gouge_max"] > rep.get("tolerance", 0.02):
        G.problem(scenario, "material check after the tool change: %s" % rep.get("gouge_max"))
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
        ("f7-retool-4axis", lambda: _run("f7-retool-4axis", lambda: scenario_retool("f7-retool-4axis", tmp))),
    )
