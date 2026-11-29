# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénario « rv-bittray » : recto-verso de bout en bout, comme l'utilisateur, en cliquant sur ce qui est
affiché (le surfaçage de la face B fait sur la pièce de la face A, restée affichée, partait à -30 mm).

« Nouveau projet » recto-verso, brut 240 x 250 x 32 centré, dessus Z 0 ; import d'une copie du bitTray avec
« Créer les deux faces » ; face A : surfaçage + ébauche adaptative 3D ; bouton « Face B » ; surfaçage sur la face
cliquée de la pièce affichée ; « Simuler » (brut de départ = brut laissé par la face A, retourné ; brut plein
et avertissement si la conversion échoue) ; contrôle matière enchaîné ; export des
deux fichiers (G-code de la face B sans aucun Z sous -2) ; réouverture et Ctrl+Z d'une bascule : la vue montre
toujours la face courante seule. Appelé par ``gui_scenarios.py``.
"""

import os
import re
import time
import shutil

import FreeCAD
import FreeCADGui

G = None
#: fichier de l'utilisateur, jamais modifié : le scénario en travaille une copie
USER_STL = os.environ.get("CAM2027_RV_STL", r"C:\Users\damou\Downloads\bitTray3030+v7.stl")
#: épaisseur de brut sous la pièce A (brut 32, bitTray 30) : profondeur du surfaçage de la face B
SIDE_B_DEPTH = -2.0


def _t2():
    from tests import gui_scenarios_t2

    if gui_scenarios_t2.G is None:
        gui_scenarios_t2.G = G
    return gui_scenarios_t2


def visible_shapes(doc):
    """Objets à forme affichés dans la vue 3D (hors repères et corps des outils, vérifiés à part)."""
    out = []
    for o in doc.Objects:
        vo = getattr(o, "ViewObject", None)
        sh = getattr(o, "Shape", None)
        mesh = getattr(o, "Mesh", None)  # gros maillage : le maillage montre la pièce (surface 3D masquée)
        if vo is None or not vo.Visibility:
            continue
        if mesh is not None and mesh.CountFacets and o.Name not in ("CAM2027SimStock", "CAM2027SimGouges"):
            out.append(o)
            continue
        if sh is None or sh.isNull() or not sh.Faces:
            continue
        if o.TypeId.startswith("App::") or o.TypeId in ("PartDesign::Plane", "PartDesign::Line"):
            continue
        out.append(o)
    return out


def check_display(scenario, proj, when):
    """Face courante seule à l'écran : pièce de la face visible, rien de l'autre face, pas de corps d'outil."""
    from cam2027.project import twosided

    side = twosided.current_side(proj)
    plan = twosided.display_plan(proj)
    shown = {o.Name for o in visible_shapes(proj.doc)}
    other = [o.Label for o in plan["hide"] if o.Name in shown]
    missing = [o.Label for o in plan["part"] if o.Name not in shown]
    bits = [o.Label for o in proj.doc.Objects if o.Name.startswith("Revolution") and o.ViewObject is not None
            and o.ViewObject.Visibility]
    G.log("  RV %s: side %s, shown %s" % (when, side, sorted(o.Label for o in visible_shapes(proj.doc))))
    if other:
        G.problem(scenario, "%s: side %s shows objects of the other side: %s" % (when, side, other))
    if missing:
        G.problem(scenario, "%s: the part of side %s is hidden: %s" % (when, side, missing))
    if bits:
        G.problem(scenario, "%s: tool body shown in the 3D view: %s" % (when, bits))


def click_side(scenario, side, when):
    """Bouton « Face A » / « Face B » du panneau Projet, sous l'horloge Qt de C2 : durée de la bascule (affichage
    de la pièce de la face compris, rendu de la vue forcé) et pauses de l'interface au-delà de ``FREEZE_S``."""
    import time

    from tests import gui_scenarios_c2 as c2

    if c2.G is None:
        c2.G = G
    p = G.panel()
    gdoc = FreeCADGui.ActiveDocument
    t0 = time.perf_counter()
    with c2.Heartbeat() as hb, c2.StackWatch(hb) as sw:
        p.side_bar.buttons[side].click()
        if gdoc is not None and gdoc.ActiveView is not None:
            gdoc.ActiveView.redraw()  # triangulation de ce qui vient d'apparaître : dans la bascule
        G.pump(0.5)
    G.log("  RV switch to side %s (%s): %.2f s, longest interface pause %.2f s" % (
        side, when, time.perf_counter() - t0 - 0.5, hb.worst))
    for start, gap in hb.long:
        G.problem(scenario, "RV switch to side %s (%s): interface not refreshed for %.2f s %s" % (
            side, when, gap, sw.samples.get(start, "")[:200]))


def rows_after_reading(scenario, when):
    """[F3] La bascule laisse les parcours pas encore lus au panneau Projet (lus par tranches) : la liste des
    opérations est complétée ensuite, sans pause de l'interface au-delà de ``FREEZE_S``."""
    import time

    from tests import gui_scenarios_c2 as c2

    p = G.panel()
    t0 = time.perf_counter()
    with c2.Heartbeat() as hb, c2.StackWatch(hb) as sw:
        while (p._reread or p._warm_timer.isActive()) and time.perf_counter() - t0 < 20.0:
            G.pump(0.05)
    tips = [p.tree.topLevelItem(i).toolTip(1) for i in range(p.tree.topLevelItemCount())]
    G.log("  RV %s: toolpaths read in %.2f s, longest interface pause %.2f s, rows %s" % (
        when, time.perf_counter() - t0, hb.worst, [t.splitlines()[3] for t in tips]))
    if p._reread or any("..." in t for t in tips):
        G.problem(scenario, "%s: operation rows not completed after reading the toolpaths" % when)
    for start, gap in hb.long:
        G.problem(scenario, "%s: interface not refreshed for %.2f s while reading the toolpaths %s" % (
            when, gap, sw.samples.get(start, "")[:200]))


def _pick_grid(view, n=24):
    """Ce qu'un clic donne en chaque point d'une grille de la vue : ``[((x, y), info)]``."""
    w, h = view.getSize()
    out = []
    for i in range(1, n):
        for j in range(1, n):
            pos = (int(w * i / n), int(h * j / n))
            info = view.getObjectInfo(pos)
            if info:
                out.append((pos, info))
    return out, (w, h)


def click_top_face(scenario, proj, z):
    """Vue de dessus, clic sur un point de la vue où la pièce affichée présente une face à ``z`` : souris
    réelle sur la vue 3D (sélection faite par FreeCAD), comme l'utilisateur. Retourne la sélection."""
    from PySide import QtCore
    from PySide6.QtTest import QTest

    FreeCADGui.Selection.clearSelection()
    gdoc = FreeCADGui.getDocument(proj.doc.Name)
    view = gdoc.ActiveView
    view.viewTop()
    view.fitAll()
    G.pump(0.5)
    hits, (_w, h) = _pick_grid(view)
    picked = sorted({(i["Object"], round(float(i.get("z", 0)), 2)) for _p, i in hits})
    G.log("  RV pickable at the grid points: %s" % picked[:12])
    on_z = [(p, i) for p, i in hits if abs(float(i.get("z", 1e9)) - z) < 0.05 and i.get("Component", "").startswith("Face")]
    if not on_z:
        G.problem(scenario, "no displayed face at Z %.2f under the cursor (picked: %s)" % (z, picked[:12]))
        return []
    (x, y), info = on_z[len(on_z) // 2]
    widget = view.graphicsView().viewport()
    ratio = widget.devicePixelRatioF() if hasattr(widget, "devicePixelRatioF") else 1.0
    point = QtCore.QPoint(int(x / ratio), int((h - y) / ratio))  # Coin : origine en bas à gauche
    QTest.mouseClick(widget, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, point)
    G.pump(0.4)
    sel = [(s.Object, list(s.SubElementNames)) for s in FreeCADGui.Selection.getSelectionEx(proj.doc.Name)]
    G.log("  RV clicked %s at %s: info %s.%s, selection %s" % (
        (x, y), point, info["Object"], info["Component"], [(o.Name, subs) for o, subs in sel]))
    if not sel:
        G.problem(scenario, "the mouse click on the 3D view selected nothing (picked %s.%s)" % (info["Object"], info["Component"]))
    return sel


#: outil choisi par l'utilisateur pour les trois opérations (fraise de la bibliothèque de départ, assez longue
#: pour le plateau de 30 mm) ; sans choix, l'outil proposé dépend des outils ajoutés par les scénarios précédents
TOOL = "6 mm flat end mill 2F"


def _add_operation(scenario, kind):
    def page(dlg):
        G.combo_select(G.find_combo_with(dlg, kind), kind)
        lib = G.project().library
        tool = [t for t in lib.search(TOOL) if t.name == TOOL]
        if tool:
            dlg.asm.set_assembly(lib.assemblies_for_tool(tool[0].id)[0].id)
            dlg._fill_presets()
        return True

    G.driver.handlers[G.tr("Add operation")] = page
    msgs = G.run_command(scenario, "CAM2027_AddOperation")
    G.accept_open_editors(scenario)
    return msgs


def _gcode_z(path):
    zs = []
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.split(";")[0].split("(")[0]
        m = re.search(r"\bZ(-?\d+(?:\.\d*)?)", line)
        if m and re.match(r"\s*(N\d+\s*)?G0?[0123]\b", line):
            zs.append(float(m.group(1)))
    return zs


def _sim_mesh(shape):
    """(volume, sommets) des triangles que le simulateur de FreeCAD tire de ``shape`` (face par face)."""
    import Mesh

    pts, count = [], 0
    for f in shape.Faces:
        p, facets = f.tessellate(1)
        count += len(p)
        pts += [p[k] for tri in facets for k in tri]
    return Mesh.Mesh([tuple(v) for v in pts]).Volume, count


def _labels(form):
    QLabel = __import__("PySide").QtWidgets.QLabel
    return {name: form.findChild(QLabel, name) if form is not None else None
            for name in ("Fraiz_SideBNote", "Fraiz_SideBStock")}


def check_side_b_simulator(scenario, proj):
    """« Simuler » sur la face B : brut de départ = brut laissé par la face A (volume = brut - matière enlevée par
    la face A, dans les 65 535 sommets du simulateur), ligne d'information sans l'avertissement du brut plein ;
    conversion en échec : brut plein du job et avertissement."""
    from cam2027.gui import commands
    from cam2027.project import twosided

    t0 = time.time()
    G.run_command(scenario, "CAM2027_Simulate")
    elapsed = time.time() - t0
    G.pump(1.0)
    sim = commands._simulation
    form = getattr(getattr(sim, "taskForm", None), "form", None)
    labels = _labels(form)
    note, info = labels["Fraiz_SideBNote"], labels["Fraiz_SideBStock"]
    shown = {k: (v.text() if v is not None and v.isVisible() else None) for k, v in labels.items()}
    G.log("  RV simulator (%.1f s): %s" % (elapsed, shown))
    job_b = twosided.jobs(proj)["B"]
    full = job_b.Stock.Shape.Volume
    stock = getattr(sim, "stock", None)
    if note is None or note.isVisible() or info is None or not info.isVisible():
        G.problem(scenario, "the simulator of side B does not say it starts from the stock left by side A: %s" % shown)
    if stock is None or stock is job_b.Stock.Shape or abs(stock.Volume - full) < 1e-6 * full:
        G.problem(scenario, "the simulator of side B was given the full stock")
    else:
        zmap_a = twosided.side_a_zmap(proj)
        removed = zmap_a.removed_volume()
        volume, vertices = _sim_mesh(stock)
        G.log("  RV simulator stock of side B: %d vertices, volume %.0f mm3 (full stock %.0f, removed by side A %.0f)"
              % (vertices, volume, full, removed))
        if vertices > twosided.SIM_MAX_VERTICES:
            G.problem(scenario, "side B stock too big for the simulator: %d vertices" % vertices)
        # colonnes regroupées : jamais moins de matière que la face A n'en laisse, et la face A s'y voit
        if not (full - removed - 1.0 <= volume <= full - 0.5 * removed):
            G.problem(scenario, "side B stock volume %.0f, expected between %.0f and %.0f" % (volume, full - removed, full - 0.5 * removed))
    FreeCADGui.Control.closeDialog()
    G.pump(0.5)
    # repli : la conversion échoue -> brut plein du job et avertissement
    original = twosided.side_b_sim_stock

    def broken(*_a, **_k):
        raise RuntimeError("test")

    twosided.side_b_sim_stock = broken
    try:
        G.run_command(scenario, "CAM2027_Simulate")
        G.pump(1.0)
    finally:
        twosided.side_b_sim_stock = original
    sim = commands._simulation
    form = getattr(getattr(sim, "taskForm", None), "form", None)
    labels = _labels(form)
    note, info = labels["Fraiz_SideBNote"], labels["Fraiz_SideBStock"]
    G.log("  RV simulator fallback note: %s" % (note.text() if note is not None and note.isVisible() else None))
    if note is None or not note.isVisible() or (info is not None and info.isVisible()):
        G.problem(scenario, "failed conversion: the simulator of side B does not say it starts from a full stock")
    if getattr(sim, "stock", None) is not None and abs(sim.stock.Volume - full) > 1e-6 * full:
        G.problem(scenario, "failed conversion: the simulator of side B was not given the full stock")
    FreeCADGui.Control.closeDialog()
    G.pump(0.5)


def scenario_rv_bittray(scenario, tmp):
    from cam2027.project import twosided, jobsetup

    if not os.path.isfile(USER_STL):
        G.log("  RV: %s not found, scenario skipped" % USER_STL)
        return
    stl = os.path.join(tmp, "bitTray-copy.stl")  # copie : le fichier de l'utilisateur n'est jamais ouvert en écriture
    shutil.copyfile(USER_STL, stl)
    _t2().window_size()

    def dims(page):
        page.ptype_buttons["double"].click()
        page.unit_buttons["mm"].click()
        page.length.setValue(240.0)
        page.width.setValue(250.0)
        page.height.setValue(32.0)
        page.datum_buttons["center"].click()
        page.z_buttons["top"].click()
        # réglages repris du projet précédent (passe complète : décalage 12,7, G55, résolution fine laissés par
        # d'autres scénarios) : ceux d'un premier projet
        page.use_offset.setChecked(False)
        page.fixture.setCurrentText("G54")
        page.resolution.setCurrentIndex(max(0, page.resolution.findData("standard")))
        return True

    G.driver.handlers[G.tr("Stock dimensions")] = dims
    G.driver.texts.append("RV bitTray")
    G.run_command(scenario, "CAM2027_NewProject")
    proj = G.project()
    if proj is None or not proj.has_job:
        G.problem(scenario, "no job from Stock dimensions")
        return
    G.log("  RV setup %s, stock %s" % (jobsetup.read(proj), {k: round(v, 2) for k, v in proj.stock_bounds().items()}))
    seen = {}

    def drive(page):
        page.primary_button.click()  # Position
        G.pump(0.4)
        seen["offered"] = (page.both_sides.isVisible(), page.both_sides.isChecked())
        page.both_sides.setChecked(True)
        page.primary_button.click()  # Importer
        G.pump(0.3)
        return True

    G.driver.handlers[G.tr("Import a 3D model")] = drive
    G.driver.open_files.append(stl)
    G.run_command(scenario, "CAM2027_ImportModel")
    G.pump(0.5)
    proj = G.project()
    G.log("  RV both sides offered (shown, checked) %s, two-sided %s" % (seen.get("offered"), twosided.is_two_sided(proj)))
    if not twosided.is_two_sided(proj):
        G.problem(scenario, "Create both sides checked, side B not created")
        return
    check_display(scenario, proj, "side A after import")
    # face A : surfaçage puis ébauche adaptative 3D (pièce entière, sans sélection)
    FreeCADGui.Selection.clearSelection()
    _add_operation(scenario, "millface")
    FreeCADGui.Selection.clearSelection()
    _add_operation(scenario, "rough3d")
    G.run_command(scenario, "CAM2027_Compute")
    proj = G.project()
    ops_a = [(o.Label, proj.operation_state(o)) for o in proj.operations()]
    G.log("  RV side A operations %s" % ops_a)
    if len(ops_a) != 2 or any(st == "failed" for _l, st in ops_a):
        G.problem(scenario, "side A: expected facing + adaptive roughing computed, got %s" % ops_a)
    check_display(scenario, proj, "side A with operations")
    # bouton « Face B » du panneau
    click_side(scenario, "B", "first time")
    proj = G.project()
    if twosided.current_side(proj) != "B":
        G.problem(scenario, "the Side B button did not switch to side B")
        return
    check_display(scenario, proj, "side B")
    # une face de la pièce A restée sélectionnée (ancien défaut) : refusée avec un message
    part_a = twosided._part_display_a(proj, twosided.jobs(proj)["A"])[0]
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.Selection.addSelection(part_a, "Face1")
    n_ops = len(proj.operations())
    msgs = G.run_command(scenario, "CAM2027_AddOperation")
    G.accept_open_editors(scenario)
    if len(G.project().operations()) != n_ops or not any(k in ("warn", "warning") for k, _t in msgs):
        G.problem(scenario, "a face of the side A part was not refused on side B: %s" % msgs)
    FreeCADGui.Selection.clearSelection()
    # surfaçage sur la face cliquée de la pièce affichée
    sel = click_top_face(scenario, proj, SIDE_B_DEPTH)
    if sel:
        _add_operation(scenario, "millface")
    FreeCADGui.Selection.clearSelection()
    G.run_command(scenario, "CAM2027_Compute")
    proj = G.project()
    js = twosided.jobs(proj)
    ops_b = list(js["B"].Operations.Group)
    for op in ops_b:
        base = [(b[0].Name, tuple(b[1])) for b in (op.Base or [])]
        zs = [c.Parameters["Z"] for c in op.Path.Commands if "Z" in c.Parameters]
        G.log("  RV side B %s: base %s, final %.2f, path Z %s" % (op.Label, base, op.FinalDepth.Value,
                                                                 (round(min(zs), 3), round(max(zs), 3)) if zs else None))
        if any(b[0] not in {c.Name for c in js["B"].Model.Group} | {js["B"].Stock.Name} for b in base):
            G.problem(scenario, "side B operation %s based outside the side B part: %s" % (op.Label, base))
        if zs and min(zs) < SIDE_B_DEPTH - 1e-3:
            G.problem(scenario, "side B facing goes down to Z %.3f (expected %.1f)" % (min(zs), SIDE_B_DEPTH))
    if len(ops_b) != 1:
        G.problem(scenario, "side B: expected one facing, got %s" % [o.Label for o in ops_b])
    check_display(scenario, proj, "side B with its facing")
    # « Simuler » sur la face B : le simulateur part du brut laissé par la face A (retourné), plus du brut plein
    check_side_b_simulator(scenario, proj)
    # contrôle matière enchaîné : la face B usine ce que la face A a laissé
    reports = []
    G.driver.handlers[G.tr("Verification")] = lambda page: (reports.append(page.report_text), True)[1]
    G.run_command(scenario, "CAM2027_MaterialCheck")
    proj = G.project()
    last = proj.last_check()
    report = " ".join(reports)
    # lignes « Face A : … » / « Face B : … » du rapport (``twosided.report_lines``) : contrôle enchaîné
    prefix = {s: G.tr("Side {s}: removed {v} cm3, gouge {g} mm, stock left max {m} mm", s=s, v="", g="", m="").split(":")[0]
              for s in ("A", "B")}
    lines = [ln for ln in re.split(r"<br\s*/?>|\n", report)]
    sides = {s: [re.sub(r"<[^>]+>", "", ln).strip() for ln in lines if re.search(re.escape(prefix[s]) + r"\s*:", ln)]
             for s in ("A", "B")}
    G.log("  RV material check: gouge %s, %s" % (last and round(last["gouge_max"], 3), sides))
    if last is None or not sides["A"] or not sides["B"]:
        G.problem(scenario, "material check not chained over the two sides")
    elif last["gouge_max"] > last["tolerance"]:
        G.problem(scenario, "gouge %.3f mm after the two-sided check" % last["gouge_max"])
    # export : un fichier par face, aucun Z sous -2 dans celui de la face B
    out = os.path.join(tmp, "rv-bittray.nc")
    G.driver.handlers[G.tr("Export G-code")] = lambda dlg: G._export(dlg, out)
    G.run_command(scenario, "CAM2027_Export")
    for side in ("A", "B"):
        path = os.path.join(tmp, "rv-bittray-%s.nc" % side)
        if not os.path.isfile(path):
            G.problem(scenario, "no G-code file for side %s" % side)
            continue
        zs = _gcode_z(path)
        G.log("  RV G-code side %s: %d Z words, Z %s" % (side, len(zs), (min(zs), max(zs)) if zs else None))
        if side == "B" and (not zs or min(zs) < SIDE_B_DEPTH - 1e-3):
            G.problem(scenario, "G-code of side B goes below Z %.1f: %s" % (SIDE_B_DEPTH, zs and min(zs)))
    # réouverture (enregistré sur la face B), puis Ctrl+Z d'une bascule : toujours la face courante seule
    saved = os.path.join(tmp, "rv-bittray.FCStd")
    proj.save(saved)
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.5)
    from cam2027.project import operations as opsmod

    opsmod._PATH_STATS.clear()  # [F3] comme une nouvelle session : aucun parcours déjà lu
    FreeCAD.openDocument(saved)
    G.pump(1.0)
    proj = G.project()
    if proj is None or twosided.current_side(proj) != "B":
        G.problem(scenario, "reopened project not on side B")
        return
    check_display(scenario, proj, "side B after reopening")
    click_side(scenario, "A", "reopened project")
    rows_after_reading(scenario, "side A after the switch")
    check_display(scenario, G.project(), "side A after the switch")
    from tests import gui_scenarios_b3 as b3

    b3.G = G
    b3._gui_undo(proj.doc)
    G.pump(0.5)
    proj = G.project()
    if twosided.current_side(proj) != "B":
        G.problem(scenario, "Ctrl+Z did not undo the switch to side A")
    check_display(scenario, proj, "side B after Ctrl+Z of the switch")
    _t2().shot(scenario, "side-b")
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


#: gros maillage de l'utilisateur (215 552 triangles : importé en surface 3D, pas en solide)
BIG_STL = os.environ.get("CAM2027_RV_BIG_STL", r"C:\Users\damou\Downloads\Not So XL Male Nutcracker 26 (1).stl")
#: bascule de face au-delà de laquelle l'affichage est signalé (la sonde C2 signale déjà chaque pause > 0,5 s)
SWITCH_S = 1.0


def scenario_rv_big_mesh(scenario, tmp):
    """Recto-verso sur un gros maillage (surface 3D) : import « Créer les deux faces », puis bascules B, A, B
    chronométrées ; la face B montre la pièce retournée sans la trianguler pour la vue (40 à 60 s sur 215 000
    faces), et la face courante seule."""
    import time

    from cam2027.project import twosided

    if not os.path.isfile(BIG_STL):
        G.log("  RV: %s not found, scenario skipped" % BIG_STL)
        return
    stl = os.path.join(tmp, "big-copy.stl")
    shutil.copyfile(BIG_STL, stl)
    _t2().window_size()

    def dims(page):
        page.ptype_buttons["double"].click()
        page.unit_buttons["mm"].click()
        page.length.setValue(200.0)
        page.width.setValue(200.0)
        page.height.setValue(60.0)
        page.datum_buttons["center"].click()
        page.z_buttons["top"].click()
        page.use_offset.setChecked(False)
        page.fixture.setCurrentText("G54")
        page.resolution.setCurrentIndex(max(0, page.resolution.findData("standard")))
        return True

    G.driver.handlers[G.tr("Stock dimensions")] = dims
    G.driver.texts.append("RV big mesh")
    G.run_command(scenario, "CAM2027_NewProject")
    proj = G.project()
    if proj is None or not proj.has_job:
        G.problem(scenario, "no job from Stock dimensions")
        return

    def drive(page):
        page.primary_button.click()  # Position
        G.pump(0.4)
        page.both_sides.setChecked(True)
        page.primary_button.click()  # Importer
        G.pump(0.3)
        return True

    G.driver.handlers[G.tr("Import a 3D model")] = drive
    G.driver.open_files.append(stl)
    t0 = time.perf_counter()
    G.run_command(scenario, "CAM2027_ImportModel")
    G.pump(0.5)
    proj = G.project()
    G.log("  RV big mesh import: %.1f s, two-sided %s, surfaces %s" % (
        time.perf_counter() - t0, twosided.is_two_sided(proj), [o.Label for o in proj.surface_models()]))
    if not twosided.is_two_sided(proj):
        G.problem(scenario, "Create both sides checked, side B not created")
        return
    check_display(scenario, proj, "side A after import")
    for side, when in (("B", "first time"), ("A", "back"), ("B", "again")):
        t0 = time.perf_counter()
        click_side(scenario, side, when)
        spent = time.perf_counter() - t0 - 0.5
        proj = G.project()
        if twosided.current_side(proj) != side:
            G.problem(scenario, "the Side %s button did not switch" % side)
            return
        check_display(scenario, proj, "side %s (%s)" % (side, when))
        if spent > SWITCH_S:
            G.problem(scenario, "switch to side %s (%s) took %.1f s" % (side, when, spent))
    _t2().shot(scenario, "big-mesh-side-b")
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenarios(h, files, tmp):
    global G
    import types

    G = types.SimpleNamespace(**h)

    def run(name, fn):
        t2 = _t2()
        with t2._StandaloneLayout(), t2._ModalWatch(name):
            fn(name, tmp)

    return (("rv-bittray", lambda: run("rv-bittray", scenario_rv_bittray)),
            ("rv-big-mesh", lambda: run("rv-big-mesh", scenario_rv_big_mesh)))
