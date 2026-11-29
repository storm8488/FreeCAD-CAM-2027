# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios du flux C6 (nuit 5, corrections de l'audit), appelés par ``gui_scenarios.py``.

- ``n5c6-bulk-invalid`` : « Comparer et modifier », une valeur valide et une illisible, OK : le dialogue reste
  ouvert avec un message, les saisies sont gardées ; une valeur refusée par une opération : idem.
"""

import tempfile
import traceback

import FreeCADGui

G = None


def _build(scenario, kinds):
    G.new_project(scenario, scenario)
    G.driver.open_files.append(G._s3()._two_pocket_part(tempfile.mkdtemp()))
    G.run_command(scenario, "CAM2027_ImportModel")
    G.run_command(scenario, "CAM2027_StockFixture")
    for k in kinds:
        FreeCADGui.Selection.clearSelection()
        G.driver.handlers[G.tr("Add operation")] = (lambda dlg, k=k: (G.combo_select(G.find_combo_with(dlg, k), k), True)[1])
        G.run_command(scenario, "CAM2027_AddOperation")
        G.accept_open_editors(scenario)
    G.driver.take()
    proj = G.project()
    return proj, [proj.base_operation(o) for o in proj.operations()]


def _ok(dlg):
    from cam2027.gui.qt import QtWidgets

    bb = dlg.findChild(QtWidgets.QDialogButtonBox)
    bb.button(QtWidgets.QDialogButtonBox.Ok).click()
    G.pump(0.1)


def scenario_bulk_invalid(scenario):
    from cam2027.gui import bulkedit as bulkgui

    for kinds, bad, text in ((("profile", "pocket"), "StepDown", "abc"), (("pocket", "adaptive"), "StepOver", "0")):
        proj, ops = _build(scenario, kinds)
        before = [float(o.ClearanceHeight.getValueAs("mm")) for o in ops]
        dlg = bulkgui.BulkEditDialog(proj, None, FreeCADGui.getMainWindow())
        dlg.show()
        G.pump(0.1)
        dlg.set_value("ClearanceHeight", "40")
        dlg.set_value(bad, text)
        _ok(dlg)
        if not dlg.isVisible() or dlg.result():
            G.problem(scenario, "C6 %s=%r: the dialog closed on a refused value" % (bad, text))
        elif not dlg.error.isVisible() or not dlg.error.text():
            G.problem(scenario, "C6 %s=%r: no message in the dialog" % (bad, text))
        elif dlg.value_text("ClearanceHeight") != "40" or dlg.value_text(bad) != text:
            G.problem(scenario, "C6 %s=%r: typed values lost" % (bad, text))
        else:
            G.log("  C6 %s=%r refused in the dialog: %s" % (bad, text, dlg.error.text()))
        after = [float(o.ClearanceHeight.getValueAs("mm")) for o in ops]
        if after != before:
            G.problem(scenario, "C6 %s=%r: operations changed %s -> %s" % (bad, text, before, after))
        dlg.set_value(bad, "")
        _ok(dlg)
        if dlg.isVisible() or not dlg.result():
            G.problem(scenario, "C6 %s=%r: valid values do not close the dialog" % (bad, text))
        dlg.deleteLater()
        __import__("FreeCAD").closeDocument(proj.doc.Name)
        G.pump(0.2)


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
        ("n5c6-bulk-invalid", lambda: _run("n5c6-bulk-invalid", lambda: scenario_bulk_invalid("n5c6-bulk-invalid"))),
    )
