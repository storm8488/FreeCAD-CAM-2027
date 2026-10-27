# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios d'interface du flux D2 (jour 5 : contrôle matière plus rapide), appelés par ``gui_scenarios.py``.

Les aides du pilote (``run_command``, ``project``, ``problem``...) sont passées par ``h`` (globals du script
principal) : ce module ne lance rien à l'import.
"""

import os
import time

import FreeCAD
import FreeCADGui

from tests.scenarios_s5 import DRAGON_PNG


def scenario_dragon_check(h, scenario):
    """Comme l'utilisateur : dragon vectorisé (94,8 mm), panneau, V-carving du tracé, calcul, puis Vérifier >
    Contrôle matière : panneau de vérification sans entaille, en moins de 2 minutes (12 à 25 min avant D2)."""
    tr, log, problem = h["tr"], h["log"], h["problem"]
    if not os.path.exists(DRAGON_PNG):
        log("  skipped: %s not found" % DRAGON_PNG)
        return
    if h["new_project"](scenario, "Dragon check") is None:
        return
    h["driver"].open_files.append(DRAGON_PNG)
    h["driver"].handlers[tr("Trace bitmap")] = lambda dlg: (dlg.width.setValue(94.8), True)[1]
    h["run_command"](scenario, "CAM2027_TraceBitmap")
    proj = h["project"]()
    traced = [o for o in proj.doc.Objects if o.Label == os.path.splitext(os.path.basename(DRAGON_PNG))[0]]
    if not traced:
        problem(scenario, "Trace bitmap created no vector")
        return
    h["driver"].handlers[tr("Stock and fixture")] = \
        lambda dlg: (h["combo_select"](h["find_combo_with"](dlg, "sheet"), "sheet"), True)[1]
    h["run_command"](scenario, "CAM2027_StockFixture")
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.Selection.addSelection(traced[0])
    h["driver"].handlers[tr("Add operation")] = \
        lambda dlg: (h["combo_select"](h["find_combo_with"](dlg, "vcarve"), "vcarve"), True)[1]
    h["run_command"](scenario, "CAM2027_AddOperation")
    h["accept_open_editors"](scenario)
    h["run_command"](scenario, "CAM2027_Compute")
    proj = h["project"]()
    moves = sum(len(o.Path.Commands) for o in proj.operations())
    seen = []
    h["driver"].handlers[tr("Verification")] = lambda dlg: (seen.append((dlg.status, dlg.rows)), True)[1]
    t = time.time()
    h["run_command"](scenario, "CAM2027_MaterialCheck")
    took = time.time() - t
    rep = h["project"]().last_check() or {}
    log("  dragon material check: %d commands, %.1f s, gouge %s, panel %s" % (
        moves, took, rep.get("gouge_max"), seen[0][0] if seen else None))
    if moves < 100000:
        problem(scenario, "V-carve of the traced dragon has only %d commands" % moves)
    if not seen:
        problem(scenario, "material check showed no verification panel")
    if rep.get("gouge_max") != 0.0:
        problem(scenario, "gouge reported on the dragon V-carve: %s" % rep.get("gouge_max"))
    if took > 120.0:
        problem(scenario, "material check of the dragon took %.0f s" % took)
    FreeCAD.closeDocument(proj.doc.Name)
    h["pump"](0.3)


def scenarios(h, files, tmp):
    """(nom, fonction) des scénarios D2 pour la boucle de ``gui_scenarios.main``."""
    return (("d2-dragon-check", lambda: scenario_dragon_check(h, "d2-dragon-check")),)
