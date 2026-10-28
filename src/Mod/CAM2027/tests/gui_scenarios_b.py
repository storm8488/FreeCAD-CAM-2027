# SPDX-License-Identifier: LGPL-2.1-or-later
"""[B] Scénarios : importer un modèle 3D **dans** le brut existant (pages « Transformer » puis « Position »).

Parcours de l'utilisateur : nouveau projet, une première pièce et « Brut et repère » en boîte explicite
250 × 250 × 40 (le job avec son brut, comme aujourd'hui), puis « Importer » du plateau réel
(``bitTray3030+v7.stl``, sinon le plateau synthétique) : orientation, rotation de +90°, taille X 113 mm avec les
proportions gardées (Appliquer), aperçu dans la vue 3D à chaque changement, page Position : 5 mm sous le dessus,
dépassement montré, Retour puis Importer. Vérifié : pièce ajoutée au job à la place exacte, brut inchangé (même
objet, mêmes dimensions), aperçu retiré, Annuler n'ajoute rien, une ébauche sur brut se calcule sur la pièce
placée, enregistrement et réouverture. Captures de chaque page dans ``screenshots/aspire-b/<langue>_x<échelle>``.

Appelé par ``gui_scenarios.py`` ; les aides du pilote sont passées par ``h`` (globals du script principal)."""

import os

USER_TRAY = r"C:\Users\damou\Downloads\bitTray3030+v7.stl"
STOCK = (250.0, 250.0, 40.0)


def _bounds(box):
    return tuple(round(v, 3) for v in (box.XMin, box.XMax, box.YMin, box.YMax, box.ZMin, box.ZMax))


def _shots(h, page, name):
    """Capture de la page (et de la fenêtre : aperçu dans la vue 3D) pour la relecture FR / EN, 100 / 150 %."""
    import FreeCADGui

    from cam2027.i18n import language

    folder = os.path.join(h["OUT"], "aspire-b", "%s_x%s" % (language(), os.environ.get("QT_SCALE_FACTOR", "1")))
    os.makedirs(folder, exist_ok=True)
    h["pump"](0.3)
    page.grab().save(os.path.join(folder, "page_%s.png" % name))
    FreeCADGui.getMainWindow().grab().save(os.path.join(folder, "window_%s.png" % name))


def _stock_page(h, size):
    QtWidgets = h["QtWidgets"]

    def fill(page):
        h["combo_select"](page.kind, "box")
        page.length.setValue(size[0])
        page.width.setValue(size[1])
        page.height.setValue(size[2])
        return True

    return fill


def scenario_import_in_stock(h, scenario, files, tmp):
    import FreeCAD
    import FreeCADGui

    tr, log, problem, pump = h["tr"], h["log"], h["problem"], h["pump"]
    tray = USER_TRAY if os.path.isfile(USER_TRAY) else files["stl"]
    proj = h["new_project"](scenario, "Aspire B")
    if proj is None:
        return
    h["driver"].open_files.append(files["step"])
    h["run_command"](scenario, "CAM2027_ImportModel")  # pas encore de brut : chemin d'avant (pas de page)
    h["driver"].handlers[tr("Stock and fixture")] = _stock_page(h, STOCK)
    h["run_command"](scenario, "CAM2027_StockFixture")
    proj = h["project"]()
    if not proj.has_job:
        problem(scenario, "Stock and fixture did not create the job")
        return
    stock_name = proj.job.Stock.Name
    stock_before = _bounds(proj.job.Stock.Shape.BoundBox)
    log("  stock %s %s" % (stock_name, stock_before))
    n_models = len(proj.job.Model.Group)

    seen = {}

    def drive(page):
        from cam2027.project import modelplace

        seen["page"] = True
        if getattr(page, "step", None) != 0:
            problem(scenario, "the import does not open on the Transform page")
            return False
        if not page.preview_shown():
            problem(scenario, "no live preview of the model in the 3D view")
        _shots(h, page, "1-transform")
        before = page.matrix()
        page.rot_buttons[90].click()
        pump(0.2)
        if page.matrix() == before:
            problem(scenario, "rotation +90 did not update the preview")
        oriented = modelplace.oriented_box(page.box, "top", 90)
        if abs(page.size_spins[0].value() - oriented.XLength) > 1e-3:
            problem(scenario, "size X %.3f after the rotation, expected %.3f" % (page.size_spins[0].value(), oriented.XLength))
        if not page.keep_ratio.isChecked():
            problem(scenario, "keep proportions not checked by default")
        page.size_spins[0].setValue(oriented.XLength / 2.0)
        pump(0.1)
        want = (oriented.XLength / 2.0, oriented.YLength / 2.0, oriented.ZLength / 2.0)
        got = tuple(s.value() for s in page.size_spins)
        if any(abs(a - b) > 1e-2 for a, b in zip(got, want)):
            problem(scenario, "proportional sizes %s, expected %s" % (got, want))
        page.apply_size_button.click()
        pump(0.2)
        if abs(page.spec()["scale"][0] - 0.5) > 1e-6:
            problem(scenario, "Apply did not scale the model by 0.5: %s" % (page.spec()["scale"],))
        page.unit_in.click()
        pump(0.1)
        if abs(page.size_spins[0].value() - want[0] / 25.4) > 1e-2 or "in" not in page.size_spins[0].suffix():
            problem(scenario, "inches: X shows %s%s" % (page.size_spins[0].value(), page.size_spins[0].suffix()))
        page.unit_mm.click()
        pump(0.1)
        page.primary_button.click()  # « Position » : page 2
        pump(0.2)
        if page.step != 1:
            problem(scenario, "the Position page did not open")
            return False
        _shots(h, page, "2-position")
        page.back_button.click()
        pump(0.1)
        if page.step != 0 or abs(page.spec()["scale"][0] - 0.5) > 1e-6:
            problem(scenario, "Back lost the Transform settings: step %s scale %s" % (page.step, page.spec()["scale"]))
        page.primary_button.click()
        pump(0.1)
        page.overflow_check.setChecked(True)
        page.depth_spin.setValue(-3.0)  # 3 mm au-dessus du brut : dépassement chiffré et montré en rouge
        pump(0.5)
        log("  overflow at -3: %s" % page.overflow_label.text())
        if "3" not in page.overflow_label.text() or not page.preview.over.getNumChildren():
            problem(scenario, "3 mm above the stock top not shown as sticking out: %s" % page.overflow_label.text())
        _shots(h, page, "3-position-overflow")
        page.depth_spin.setValue(5.0)
        pump(0.5)
        log("  overflow: %s" % page.overflow_label.text())
        if page.preview.over.getNumChildren():
            problem(scenario, "overflow still shown once the model fits")
        if page.depth_slider.value() != page.slider_position(5.0):
            problem(scenario, "depth slider not following the value")
        _shots(h, page, "4-position-placed")
        seen["matrix"] = page.matrix()
        seen["oriented"] = want
        page.primary_button.click()  # Importer
        pump(0.3)
        if not page.is_done():
            problem(scenario, "Import did not close the page")
        return True

    h["driver"].handlers[tr("Import a 3D model")] = drive
    h["driver"].open_files.append(tray)
    msgs = h["run_command"](scenario, "CAM2027_ImportModel")
    if not seen.get("page"):
        problem(scenario, "importing with a stock did not open the Transform / Position pages")
        return
    proj = h["project"]()
    models = list(proj.job.Model.Group)
    if len(models) != n_models + 1:
        problem(scenario, "the placed model was not added to the job (%d -> %d)" % (n_models, len(models)))
        return
    bb = models[-1].Shape.BoundBox
    log("  placed %s %s" % (models[-1].Label, _bounds(bb)))
    if proj.job.Stock.Name != stock_name or _bounds(proj.job.Stock.Shape.BoundBox) != stock_before:
        problem(scenario, "the stock changed: %s %s" % (proj.job.Stock.Name, _bounds(proj.job.Stock.Shape.BoundBox)))
    cx, cy = (stock_before[0] + stock_before[1]) / 2, (stock_before[2] + stock_before[3]) / 2
    want = seen.get("oriented") or (0, 0, 0)
    for got, exp, what in ((bb.XLength, want[0], "X size"), (bb.YLength, want[1], "Y size"), (bb.ZLength, want[2], "Z size"),
                           ((bb.XMin + bb.XMax) / 2, cx, "X centre"), ((bb.YMin + bb.YMax) / 2, cy, "Y centre")):
        if abs(got - exp) > 0.01:
            problem(scenario, "%s %.3f, expected %.3f" % (what, got, exp))
    if tray == USER_TRAY and abs(bb.ZMax - (stock_before[5] - 5.0)) > 0.01:
        problem(scenario, "model top %.3f, expected 5 mm under the stock top (%.3f)" % (bb.ZMax, stock_before[5] - 5.0))
    from cam2027.gui import importpage

    if importpage.active_previews():
        problem(scenario, "the preview stayed in the 3D view after the import")
    if not h["steps_done"]().get("model"):
        problem(scenario, "step 'part' not checked after the import")

    # Annuler : rien d'ajouté, aperçu retiré
    before = len(proj.doc.Objects)
    h["driver"].handlers[tr("Import a 3D model")] = lambda page: (page.cancel_button.click(), False)[1]
    h["driver"].open_files.append(tray)
    h["run_command"](scenario, "CAM2027_ImportModel")
    if len(proj.doc.Objects) != before or len(proj.job.Model.Group) != n_models + 1:
        problem(scenario, "Cancel added objects (%d -> %d)" % (before, len(proj.doc.Objects)))
    if importpage.active_previews():
        problem(scenario, "the preview stayed after Cancel")

    # la pièce placée s'usine : ébauche sur brut (toute la pièce)
    FreeCADGui.Selection.clearSelection()
    h["driver"].handlers[tr("Add operation")] = lambda dlg: (h["combo_select"](h["find_combo_with"](dlg, "stockrough"), "stockrough"), True)[1]
    h["run_command"](scenario, "CAM2027_AddOperation")
    h["accept_open_editors"](scenario)
    h["run_command"](scenario, "CAM2027_Compute")
    states = [proj.operation_state(o) for o in proj.operations()]
    log("  operations %s" % states)
    if not states or any(s in ("failed", "todo") for s in states):
        problem(scenario, "stock roughing on the placed model: %s" % states)

    out = os.path.join(tmp, "aspire-b.FCStd")
    proj.save(out)
    expected = _bounds(bb)
    FreeCAD.closeDocument(proj.doc.Name)
    pump(0.3)
    doc = FreeCAD.openDocument(out)
    pump(0.5)
    from cam2027.project.project import Project

    again = Project.from_document(doc)
    if _bounds(again.job.Model.Group[-1].Shape.BoundBox) != expected:
        problem(scenario, "after reopening, model at %s instead of %s" % (_bounds(again.job.Model.Group[-1].Shape.BoundBox), expected))
    if _bounds(again.job.Stock.Shape.BoundBox) != stock_before:
        problem(scenario, "after reopening, stock %s" % (_bounds(again.job.Stock.Shape.BoundBox),))


def scenario_import_without_stock(h, scenario, files):
    """Projet sans brut (projets anciens, ou pas encore réglé) : l'import garde le chemin d'avant, sans page."""
    tr, problem = h["tr"], h["problem"]
    proj = h["new_project"](scenario, "Aspire B old")
    if proj is None:
        return
    opened = []
    h["driver"].handlers[tr("Import a 3D model")] = lambda page: (opened.append(page), True)[1]
    h["driver"].open_files.append(files["stl"])
    h["run_command"](scenario, "CAM2027_ImportModel")
    h["driver"].handlers.pop(tr("Import a 3D model"), None)
    if opened:
        problem(scenario, "the Transform page opened without a stock")
    if not h["project"]().model_candidates():
        problem(scenario, "import without a stock imported nothing")


def scenarios(h, files, tmp):
    return (("b-import-in-stock", lambda: scenario_import_in_stock(h, "b-import-in-stock", files, tmp)),
            ("b-import-without-stock", lambda: scenario_import_without_stock(h, "b-import-without-stock", files)))
