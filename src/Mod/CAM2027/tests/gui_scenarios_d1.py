# SPDX-License-Identifier: LGPL-2.1-or-later
"""[D1] Scénario « ajouter un contour CAM2027 » de bout en bout : pièce en L importée, brut, « Ajouter une
opération » -> contour CAM2027 (premier de « Contour et découpe »), sections de l'éditeur (entrée et attaches,
stratégie), 3 attaches et surépaisseur réglées dans l'éditeur, calcul, contrôle matière sans entaille,
enregistrement et réouverture du projet."""

import os

import FreeCAD
import FreeCADGui


def _part(tmp):
    import Part

    V = FreeCAD.Vector
    pts = [(0, 0), (60, 0), (60, 25), (25, 25), (25, 50), (0, 50)]
    ell = Part.Face(Part.makePolygon([V(x, y, 0) for x, y in pts] + [V(0, 0, 0)])).extrude(V(0, 0, 8))
    path = os.path.join(tmp, "d1-ell.step")
    ell.exportStep(path)
    return path


def scenario_contour(G, scenario, tmp):
    from cam2027.gui import opeditor
    from cam2027.project import families

    if families.FAMILIES[2][3][0] != "contour2027":
        G.problem(scenario, "contour2027 is not the first strategy of Contour and cut-out")
    proj = G.new_project(scenario, "D1Contour")
    if proj is None:
        return
    G.driver.open_files.append(_part(tmp))
    G.run_command(scenario, "CAM2027_ImportModel")
    G.run_command(scenario, "CAM2027_StockFixture")
    proj = G.project()
    if proj is None or not proj.has_job:
        G.problem(scenario, "no job on the L part")
        return
    FreeCADGui.Selection.clearSelection()
    G.driver.handlers[G.tr("Add operation")] = lambda dlg: (G.combo_select(G.find_combo_with(dlg, "contour2027"), "contour2027"), True)[1]
    G.run_command(scenario, "CAM2027_AddOperation")
    editors = list(opeditor._open_editors)
    if not editors:
        G.problem(scenario, "Add operation (contour2027) opened no editor")
        return
    ed = editors[-1]
    titles = [ed.tabs.tabText(i) for i in range(ed.tabs.count())]
    for wanted in ("Entry, exit and tabs", "Strategy settings"):
        if G.tr(wanted) not in titles:
            G.problem(scenario, "editor section %r missing: %s" % (wanted, titles))
    for name, value in (("TabCount", 3), ("StockToLeave", 0.2)):
        if name not in ed.widgets:
            G.problem(scenario, "editor has no field %s" % name)
            continue
        ed.widgets[name][1].setValue(value)
    G.accept_open_editors(scenario)
    proj = G.project()
    ops = [o for o in proj.operations() if (proj.registry.get(proj.base_operation(o).Name) or {}).get("kind") == "contour2027"]
    if not ops:
        G.problem(scenario, "no contour2027 operation after the editor")
        return
    op = proj.base_operation(ops[0])
    G.run_command(scenario, "CAM2027_Compute")
    G.log("  D1 %s: %d commands, %s" % (op.Label, len(op.Path.Commands), op.Report))
    if int(op.TabCount) != 3 or "3 tab(s)" not in op.Report or "1 finishing pass(es)" not in op.Report:
        G.problem(scenario, "editor values not applied: TabCount %s, report %s" % (op.TabCount, op.Report))
    if not any(c.Name in ("G2", "G3") for c in op.Path.Commands):
        G.problem(scenario, "no arc in the contour toolpath")
    rep = proj.material_check()
    G.log("  D1 check: gouge %s, rapids %s" % (rep["gouge_max"], rep["collisions"]["rapids"]))
    if (rep["gouge_max"] or 0.0) > 0.02:
        G.problem(scenario, "contour gouges the part: %.3f mm" % rep["gouge_max"])
    path = os.path.join(tmp, "d1-contour.FCStd")
    proj.doc.saveAs(path)
    name = proj.doc.Name
    FreeCAD.closeDocument(name)
    G.pump(0.3)
    doc = FreeCAD.openDocument(path)
    G.pump(0.5)
    again = [o for o in doc.Objects if getattr(o, "Proxy", None) is not None and type(o.Proxy).__name__ == "ObjectContour"]
    if not again:
        G.problem(scenario, "contour2027 operation lost on reopening")
    else:
        n = len(again[0].Path.Commands)
        doc.recompute()
        if abs(len(again[0].Path.Commands) - n) > 0 or n == 0:
            G.problem(scenario, "toolpath changed on reopening: %d -> %d" % (n, len(again[0].Path.Commands)))
    FreeCAD.closeDocument(doc.Name)
    G.pump(0.3)


def scenarios(g, files, tmp):
    """(nom, fonction) des scénarios D1."""
    import types

    G = types.SimpleNamespace(**g)
    return (("d1-contour", lambda: scenario_contour(G, "d1-contour", tmp)),)
