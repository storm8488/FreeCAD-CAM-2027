# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios d'interface du flux A (façon Aspire : le brut d'abord), appelés par ``gui_scenarios.py``. Les aides du
pilote sont passées par ``h`` (globals du script principal).

« Nouveau projet » ouvre « Dimensions du brut » : type de projet, taille et unités, zéro Z, origine XY (9 positions,
décalage), résolution du contrôle matière, couleur du brut. OK crée le job sans pièce, le brut se voit ; la pièce
importée ensuite est posée dans le brut ; « Brut et montage » se rouvre avec les mêmes blocs et les mêmes
valeurs ; opération, recalcul, contrôle matière à la résolution choisie, export."""

import os

TITLE = "Stock dimensions"


def _check_blocks(h, scenario, page):
    """Les blocs de la page et leurs réglages (un par ligne, OK / Annuler en bas)."""
    QtWidgets = h["QtWidgets"]
    tr, problem = h["tr"], h["problem"]
    titles = [b.title() for b in page.findChildren(QtWidgets.QGroupBox)]
    for want in ("Project type", "Job size", "Z zero position", "XY origin", "Material check resolution", "Material"):
        if tr(want) not in titles:
            problem(scenario, "A block %r missing from %s: %s" % (want, page.windowTitle(), titles))
    for attr, n in (("ptype_buttons", 3), ("datum_buttons", 9), ("z_buttons", 2), ("unit_buttons", 2)):
        if len(getattr(page, attr, {}) or {}) != n:
            problem(scenario, "A %s: %d choices instead of %d" % (attr, len(getattr(page, attr, {}) or {}), n))
    if page.resolution.count() != 3:
        problem(scenario, "A resolution: %d choices" % page.resolution.count())
    if not page.points.text():
        problem(scenario, "A resolution: number of points not shown")
    pics = [lab for lab in page.findChildren(QtWidgets.QLabel) if lab.pixmap() is not None and not lab.pixmap().isNull()]
    if len(pics) < 6:
        problem(scenario, "A blocks: %d pictograms (one per block expected)" % len(pics))


def _shot(h, page, name):
    """Capture de la page entière (``CAM2027_A_SHOTS`` : dossier), à la largeur du panneau (420 px)."""
    out = os.environ.get("CAM2027_A_SHOTS")
    if not out:
        return
    os.makedirs(out, exist_ok=True)
    body = page.scroll_area.widget()
    bar = page.primary_button.parentWidget()
    page.resize(420, body.sizeHint().height() + bar.sizeHint().height() + 8)
    h["pump"](0.2)
    page.grab().save(os.path.join(out, "%s-%s.png" % (name, __import__("cam2027.i18n", fromlist=["x"]).language())))


def scenario_stock_first(h, scenario, tmp, files):
    import FreeCAD
    import FreeCADGui

    tr, log, problem, driver = h["tr"], h["log"], h["problem"], h["driver"]
    from cam2027.project import jobsetup
    from cam2027.project.project import Project

    seen = {}

    def dims(page):
        seen["title"] = page.windowTitle()
        seen["primary"] = page.primary_button.text() if page.primary_button else None
        _check_blocks(h, scenario, page)
        _shot(h, page, "a-new-project")
        page.length.setValue(120.0)
        page.width.setValue(80.0)
        page.height.setValue(15.0)
        page.datum_buttons["center"].setChecked(True)
        page.z_buttons["top"].setChecked(True)
        page.resolution.setCurrentIndex(page.resolution.findData("fine"))
        page.fixture.setCurrentText("G55")
        seen["points"] = page.points.text()
        return True

    driver.handlers[tr(TITLE)] = dims
    driver.texts.append("A stock first")
    h["run_command"](scenario, "CAM2027_NewProject")
    proj = h["project"]()
    if proj is None:
        problem(scenario, "A New project created no project")
        return
    if seen.get("title") != tr(TITLE):
        problem(scenario, "A New project did not open %r first (pages: %s)" % (tr(TITLE), driver.dialogs[-3:]))
        return
    if seen.get("primary") != tr("OK"):
        problem(scenario, "A primary button %r instead of OK" % seen.get("primary"))
    log("  page: %s, %s" % (seen["title"], seen.get("points")))
    if not proj.has_job:
        problem(scenario, "A OK did not create the job")
        return
    if list(proj.job.Model.Group):
        problem(scenario, "A job created with a part: %s" % [m.Label for m in proj.job.Model.Group])
    sb = proj.stock_bounds()
    got = [round(sb[k], 3) for k in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")]
    log("  stock %s, fixtures %s, label %s" % (got, list(proj.job.Fixtures), proj.job.Stock.Label))
    if got != [-60, 60, -40, 40, -15, 0]:
        problem(scenario, "A stock around the centre origin expected [-60, 60, -40, 40, -15, 0], got %s" % got)
    if list(proj.job.Fixtures) != ["G55"]:
        problem(scenario, "A work offset %s instead of G55" % list(proj.job.Fixtures))
    vo = proj.job.Stock.ViewObject
    if vo is None or not vo.Visibility:
        problem(scenario, "A stock not visible right after OK")
    else:
        log("  stock colour %s, transparency %s, display %s" % (tuple(round(c, 2) for c in vo.ShapeColor[:3]),
                                                               vo.Transparency, getattr(vo, "DisplayMode", None)))
        if vo.Transparency > 60:
            problem(scenario, "A stock hard to see right after OK (transparency %s)" % vo.Transparency)
    if os.environ.get("CAM2027_A_SHOTS"):  # vue 3D : le brut seul, avant tout import
        h["pump"](0.5)
        mw = FreeCADGui.getMainWindow()
        mw.grab().save(os.path.join(os.environ["CAM2027_A_SHOTS"], "a-window-stock-only.png"))
    p = h["panel"]()
    rows = getattr(p, "rows", {})
    order = sorted(rows, key=lambda k: rows[k].parentWidget().layout().indexOf(rows[k]))
    log("  Prepare rows: %s" % order)
    if order[:4] != ["stock", "model", "machine", "fixture"]:
        problem(scenario, "A Prepare order %s instead of stock, model, machine, fixture" % order)
    steps = h["steps_done"]()
    if not steps.get("stock") or steps.get("model"):
        problem(scenario, "A steps after OK: %s" % steps)
    hint = getattr(p, "next_hint", None)
    if hint is not None and tr("Import the part or the drawing: it is placed in the stock.") != hint.text():
        problem(scenario, "A next step %r" % hint.text())

    msgs = h["run_command"](scenario, "CAM2027_AddOperation")  # pas encore de pièce : refus annoncé
    if not any(k == "warn" and tr("Import the part or the drawing first: it is placed in the stock.") == t for k, t in msgs):
        problem(scenario, "A Add operation without a part: %s" % msgs)

    driver.open_files.append(files["step"])
    h["run_command"](scenario, "CAM2027_ImportModel")
    proj = h["project"]()
    models = list(proj.job.Model.Group)
    if len(models) != 1:
        problem(scenario, "A imported part not in the job: %s" % [m.Label for m in models])
        return
    bb = models[0].Shape.BoundBox
    log("  part in the stock: %s" % [round(v, 3) for v in (bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMin, bb.ZMax)])
    if abs(bb.Center.x) > 1e-3 or abs(bb.Center.y) > 1e-3 or abs(bb.ZMax) > 1e-3:
        problem(scenario, "A part not centred in the stock with its top on the stock top: %s" % bb)
    if not h["steps_done"]().get("model"):
        problem(scenario, "A part step not checked after import")
    if os.environ.get("CAM2027_A_SHOTS"):  # la pièce posée dans le brut
        h["pump"](0.5)
        FreeCADGui.getMainWindow().grab().save(os.path.join(os.environ["CAM2027_A_SHOTS"], "a-window-part-in-stock.png"))
    if [round(v, 3) for v in proj.stock_bounds().values()][:6] != [round(v, 3) for v in sb.values()][:6]:
        problem(scenario, "A import changed the stock: %s" % proj.stock_bounds())

    reopened = {}

    def reopen(page):
        reopened.update(title=page.windowTitle(), unsaved=page.has_unsaved_changes(), setup=page.setup())
        _check_blocks(h, scenario, page)
        _shot(h, page, "a-reopened")
        return True

    driver.handlers[tr("Stock and fixture")] = reopen
    h["run_command"](scenario, "CAM2027_StockFixture")
    s = reopened.get("setup") or {}
    log("  reopened: %s %s %s x %s x %s %s %s" % (reopened.get("title"), s.get("kind"), s.get("length"),
                                                 s.get("width"), s.get("height"), s.get("datum"), s.get("resolution")))
    if (s.get("kind"), s.get("length"), s.get("width"), s.get("height"), s.get("datum"), s.get("resolution"),
            s.get("fixture")) != ("box", 120.0, 80.0, 15.0, "center", "fine", "G55") or reopened.get("unsaved"):
        problem(scenario, "A Stock and fixture reopened with other values: %s (unsaved %s)" % (s, reopened.get("unsaved")))
    proj = h["project"]()
    if [round(v, 3) for v in proj.stock_bounds().values()] != [round(v, 3) for v in sb.values()]:
        problem(scenario, "A stock changed by Apply without change: %s" % proj.stock_bounds())
    if len(proj.job.Model.Group) != 1:
        problem(scenario, "A part lost by Apply")

    reports = []
    original = Project.material_check

    def spy(self, *a, **k):
        rep = original(self, *a, **k)
        reports.append(rep)
        return rep

    Project.material_check = spy
    try:
        FreeCADGui.Selection.clearSelection()
        driver.handlers[tr("Add operation")] = lambda dlg: (h["combo_select"](h["find_combo_with"](dlg, "profile"), "profile"), True)[1]
        h["run_command"](scenario, "CAM2027_AddOperation")
        h["accept_open_editors"](scenario)
        proj = h["project"]()
        if not proj.operations():
            problem(scenario, "A no operation created")
            return
        h["run_command"](scenario, "CAM2027_Compute")
        states = [proj.operation_state(o) for o in proj.operations()]
        log("  operations %s" % states)
        if any(st in ("failed", "todo") for st in states):
            problem(scenario, "A operation states %s" % states)
        driver.handlers[tr("Verification")] = lambda dlg: True
        h["run_command"](scenario, "CAM2027_MaterialCheck")
    finally:
        Project.material_check = original
    if not reports:
        problem(scenario, "A material check not run")
    else:
        log("  material check: %s mm grid, gouge %.3f, removed %.0f mm3" % (
            reports[-1]["resolution"], reports[-1]["gouge_max"], reports[-1]["removed_volume"]))
        if reports[-1]["resolution"] != jobsetup.resolution_mm("fine"):
            problem(scenario, "A material check at %s mm instead of the chosen fine resolution" % reports[-1]["resolution"])
    out = os.path.join(tmp, "%s.nc" % scenario)
    driver.handlers[tr("Export G-code")] = lambda dlg: h["_export"](dlg, out)
    h["run_command"](scenario, "CAM2027_Export")
    if os.path.isfile(out):
        log("  G-code %d lines" % len(open(out, encoding="utf-8", errors="replace").read().splitlines()))
    path = os.path.join(tmp, "a-stock-first.FCStd")
    proj.save(path)
    FreeCAD.closeDocument(proj.doc.Name)
    h["pump"](0.3)
    doc = FreeCAD.openDocument(path)
    again = Project.from_document(doc)
    if jobsetup.read(again).get("datum") != "center" or len(again.job.Model.Group) != 1:
        problem(scenario, "A setup or part lost after save and reopen")
    FreeCAD.closeDocument(doc.Name)


def scenario_cancel_keeps_the_old_order(h, scenario, files):
    """Annuler « Dimensions du brut » : projet sans job, import puis « Brut et montage » comme avant."""
    import FreeCAD

    tr, problem, driver = h["tr"], h["problem"], h["driver"]
    driver.handlers[tr(TITLE)] = lambda page: False
    driver.texts.append("A cancel")
    h["run_command"](scenario, "CAM2027_NewProject")
    proj = h["project"]()
    if proj is None or proj.has_job:
        problem(scenario, "A Cancel: project %s, job %s" % (proj, proj and proj.has_job))
        return
    driver.open_files.append(files["step"])
    h["run_command"](scenario, "CAM2027_ImportModel")
    h["run_command"](scenario, "CAM2027_StockFixture")
    proj = h["project"]()
    if not proj.has_job or len(proj.job.Model.Group) != 1:
        problem(scenario, "A old order: job %s" % proj.has_job)
        return
    sb = proj.stock_bounds()
    h["log"]("  old order: stock label %s" % proj.job.Stock.Label)
    if abs(sb["length"] - 94.0) > 1e-3 or abs(sb["zmin"]) > 1e-3:  # boîte autour de la pièce, marges 2 mm
        problem(scenario, "A old order: stock %s" % sb)
    FreeCAD.closeDocument(proj.doc.Name)


def scenario_inches_and_bed(h, scenario):
    import FreeCAD

    tr, log, problem, driver = h["tr"], h["log"], h["problem"], h["driver"]

    def dims(page):
        page.unit_buttons["in"].setChecked(True)
        if page.length.suffix().strip() != "in":
            problem(scenario, "A inches: suffix %r" % page.length.suffix())
        page.length.setValue(4.0)
        page.width.setValue(3.0)
        page.height.setValue(0.75)
        page.datum_buttons["front_left"].setChecked(True)
        page.z_buttons["bed"].setChecked(True)
        page.use_offset.setChecked(True)
        page.off_x.setValue(0.5)
        page.off_y.setValue(0.0)
        return True

    driver.handlers[tr(TITLE)] = dims
    driver.texts.append("A inches")
    h["run_command"](scenario, "CAM2027_NewProject")
    proj = h["project"]()
    if proj is None or not proj.has_job:
        problem(scenario, "A inches: no job")
        return
    sb = proj.stock_bounds()
    got = [round(sb[k], 3) for k in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")]
    log("  stock %s" % got)
    if got != [-12.7, 88.9, 0.0, 76.2, 0.0, 19.05]:
        problem(scenario, "A 4 x 3 x 0.75 in on the bed, origin 0.5 in from the front left corner: %s" % got)
    from cam2027.project import jobsetup

    if jobsetup.read(proj)["units"] != "in":
        problem(scenario, "A units not kept")
    FreeCAD.closeDocument(proj.doc.Name)


def scenario_rotary_needs_the_axis(h, scenario):
    """Projet rotatif sans centre de l'axe A dans le profil machine : refus annoncé, aucun job (rien n'est supposé)."""
    import FreeCAD

    tr, problem, driver = h["tr"], h["problem"], h["driver"]
    state = {}

    def dims(page):
        page.ptype_buttons["rotary"].click()
        state["kind"] = page.kind.currentData()
        return True

    driver.handlers[tr(TITLE)] = dims
    driver.texts.append("A rotary")
    msgs = h["run_command"](scenario, "CAM2027_NewProject")
    proj = h["project"]()
    if state.get("kind") != "cylinder_x":
        problem(scenario, "A rotary project type did not choose the round bar: %s" % state)
    centre = proj.machine.rotary.center_offset_mm if proj is not None else None
    if centre is None:
        if proj.has_job or not any(k == "warn" for k, _t in msgs):
            problem(scenario, "A rotary without A centre: job %s, messages %s" % (proj.has_job, msgs))
    elif not proj.has_job or getattr(proj.job.Stock, "Radius", None) is None:
        problem(scenario, "A rotary with A centre %s: no round bar" % (centre,))
    FreeCAD.closeDocument(proj.doc.Name)


def scenario_reopen_old(h, scenario, path):
    """Projet d'une version d'avant (``CAM2027_A_OLD`` : chemins séparés par « ; ») : ouvert sans rien écrire,
    « Brut et montage » rouvert avec les valeurs de son brut, appliqué sans changement : même brut, même pièce,
    même parcours."""
    import FreeCAD
    import FreeCADGui

    tr, log, problem, driver = h["tr"], h["log"], h["problem"], h["driver"]
    from cam2027.project import jobsetup

    doc = FreeCAD.openDocument(path)
    FreeCADGui.ActiveDocument = FreeCADGui.getDocument(doc.Name)
    h["pump"](0.5)
    proj = h["project"]()
    if proj is None or not proj.has_job:
        problem(scenario, "A old project not opened as a Fraiz project with a job")
        return

    def snapshot():
        p = h["project"]()
        st = p.job.Stock
        return {"bounds": [round(v, 6) for v in p.stock_bounds().values()],
                "model": [tuple(round(c, 6) for c in m.Shape.BoundBox.Center) for m in p.job.Model.Group],
                "gcode": [o.Path.toGCode() for o in p.operations()], "stock_kind": type(st.Proxy).__name__,
                "fixtures": list(p.job.Fixtures)}

    before = snapshot()
    props = list(proj.info.PropertiesList)
    if jobsetup.SETUP_PROP in props:
        problem(scenario, "A old project already has a job setup (not an old project?)")
    seen = {}

    def reopen(page):
        seen.update(unsaved=page.has_unsaved_changes(), setup=page.setup(), title=page.windowTitle())
        _check_blocks(h, scenario, page)
        return True

    if list(h["project"]().info.PropertiesList) != props:
        problem(scenario, "A opening the old project wrote: %s" % sorted(set(h["project"]().info.PropertiesList) - set(props)))
    driver.handlers[tr("Stock and fixture")] = reopen
    h["run_command"](scenario, "CAM2027_StockFixture")
    s = seen.get("setup") or {}
    log("  %s: %s, %s, origin %s %s offset %s %s" % (os.path.basename(path), s.get("kind"), before["bounds"][:6],
                                                     s.get("datum"), s.get("z_zero"), s.get("use_offset"), s.get("offset")))
    if seen.get("unsaved"):
        problem(scenario, "A old project: page opened with unsaved changes")
    h["run_command"](scenario, "CAM2027_Compute")
    after = snapshot()
    for key in before:
        if before[key] != after[key]:
            problem(scenario, "A old project %s changed by Apply without change: %s -> %s" % (
                key, str(before[key])[:200], str(after[key])[:200]))
    FreeCAD.closeDocument(doc.Name)


def scenarios(h, files, tmp):
    old = [p for p in os.environ.get("CAM2027_A_OLD", "").split(";") if p and os.path.isfile(p)]
    return (("a-stock-first", lambda: scenario_stock_first(h, "a-stock-first", tmp, files)),
            ("a-cancel", lambda: scenario_cancel_keeps_the_old_order(h, "a-cancel", files)),
            ("a-inches-bed", lambda: scenario_inches_and_bed(h, "a-inches-bed")),
            ("a-rotary", lambda: scenario_rotary_needs_the_axis(h, "a-rotary"))) \
        + tuple(("a-reopen-old-%d" % i, (lambda p=p, i=i: scenario_reopen_old(h, "a-reopen-old-%d" % i, p)))
                for i, p in enumerate(old))
