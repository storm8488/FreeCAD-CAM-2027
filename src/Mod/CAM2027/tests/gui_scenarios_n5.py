# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios du flux N5 (nuit 4 : finitions d'interface et import), appelés par ``gui_scenarios.py``.

- ``n5-navigator-320`` : navigateur Usiner ramené à 320 px, six opérations aux noms longs dans tous les états
  (calculée, à recalculer, à calculer) : colonnes État / Outil / Temps entières (rien hors du bord, texte non
  élidé), noms complets et état dans les info-bulles, boutons Modifier / Dupliquer / Supprimer / Plus… entiers
  (T2-10) ; capture à 100 et 150 %, FR et EN.
- ``n5-focus-reactivate`` : page ouverte dans le panneau, un champ au clavier, une autre fenêtre prend la main
  puis Fraiz la reprend (Alt+Tab) : le focus revient au champ, pas à la vue 3D (T2-11).
- ``n5-import-round-stock`` : import dans un brut rond : dépassement radial exact, montré en rouge.
- ``n5-import-big-mesh`` : import d'un maillage de plus de 200 000 triangles : page ouverte en moins de
  ``N5_BIG_MESH_SECONDS`` s, aperçu présent (mesuré).

À lancer en français et en anglais (``CAM2027_LANG``), à 100 et 150 % (``QT_SCALE_FACTOR``).
Captures : ``screenshots/n5/<langue>_x<échelle>_<étape>.png``.
"""

import os
import time
import traceback

import FreeCAD
import FreeCADGui

G = None
SCALE = os.environ.get("QT_SCALE_FACTOR", "1")
#: plafond mesuré pour ouvrir la page d'import d'un maillage de 200 000 triangles (lecture + aperçu)
N5_BIG_MESH_SECONDS = float(os.environ.get("N5_BIG_MESH_SECONDS", "6"))
USER_BIG_STL = r"C:\Users\damou\Downloads\Not So XL Male Nutcracker 26 (1).stl"  # 215 552 triangles
LONG_NAMES = ("Ébauche adaptative du plateau complet", "Finition 3D parallèle boule 6 mm",
              "Contour extérieur avec attaches", "Poche décalée des six logements", "Surfaçage du dessus")


def _qt():
    from PySide import QtCore, QtGui, QtWidgets

    return QtCore, QtGui, QtWidgets


def _t2():
    from tests import gui_scenarios_t2

    if gui_scenarios_t2.G is None:
        gui_scenarios_t2.G = G
    return gui_scenarios_t2


def _shell():
    from cam2027.gui import shell

    return shell.shell()


def shot(scenario, step, page=None):
    _t2().shot(scenario, step)
    if page is not None:  # page tenue par le pilote, hors de la fenêtre : capturée à part
        from cam2027.i18n import language

        os.makedirs(os.path.join(G.OUT, "n5"), exist_ok=True)
        page.grab().save(os.path.join(G.OUT, "n5", "%s_x%s_%s_page.png" % (language(), SCALE.replace(".", ""), step)))
    from cam2027.i18n import language

    folder = os.path.join(G.OUT, "n5")
    os.makedirs(folder, exist_ok=True)
    name = "%s_x%s_%s.png" % (language(), SCALE.replace(".", ""), step)
    try:
        FreeCADGui.getMainWindow().grab().save(os.path.join(folder, name))
    except Exception:
        G.problem(scenario, "N5 screenshot %s failed" % name)


def _narrow_navigator(width=320):
    """Dock du navigateur à ``width`` px (points logiques), panneau contextuel masqué."""
    QtCore, _QtGui, _QtWidgets = _qt()
    s = _shell()
    if s.insp_dock.isVisible():
        s.insp_dock.hide()
    s.nav_dock.show()
    s.mw.resizeDocks([s.nav_dock], [width], QtCore.Qt.Horizontal)
    G.pump(0.5)
    return s


def check_machine_page_fits(scenario, where):
    """Usiner : rien hors du bord droit (colonnes, boutons), colonnes État / Outil / Temps non élidées,
    nom complet et état dans l'info-bulle."""
    from cam2027.gui import navigator as navmod

    QtCore, _QtGui, QtWidgets = _qt()
    s = _shell()
    nav = s.navigator
    page = nav.pages["machine"]
    view = nav.scroll.viewport()
    tree = nav.tree
    G.pump(0.3)
    out = []
    for b in page.findChildren(QtWidgets.QAbstractButton):
        if not b.isVisibleTo(page) or not b.text():
            continue
        right = b.mapTo(view, QtCore.QPoint(b.width(), 0)).x()
        if right > view.width() + 1:
            out.append("button %r ends at %d px, viewport %d px" % (b.text()[:20], right, view.width()))
        if b.width() + 2 < b.minimumSizeHint().width():
            out.append("button %r clipped (%d < %d px)" % (b.text()[:20], b.width(), b.minimumSizeHint().width()))
    header = tree.header()
    if header.length() > tree.viewport().width() + 1:
        out.append("columns need %d px, list is %d px wide" % (header.length(), tree.viewport().width()))
    fm = tree.fontMetrics()
    icon_w = tree.iconSize().width() if tree.iconSize().isValid() else 16
    proj = G.project()
    for i in range(tree.topLevelItemCount()):
        item = tree.topLevelItem(i)
        label = item.text(navmod.COL_NAME)
        tip = item.toolTip(navmod.COL_NAME)
        op = proj.doc.getObject(item.data(navmod.COL_NAME, QtCore.Qt.UserRole)) if proj is not None else None
        full = op.Label if op is not None else label
        if not tip.startswith(full):
            out.append("row %d: tooltip does not start with the full name %r: %r" % (i, full, tip[:40]))
        for col, what in ((navmod.COL_STATE, "state"), (navmod.COL_TOOL, "tool"), (navmod.COL_TIME, "time")):
            text, icon, tip = item.text(col), item.icon(col), item.toolTip(col)
            if not text:
                continue
            need = tree.sizeHintForColumn(col)  # largeur qu'il faut au contenu de la colonne (Qt)
            if tree.columnWidth(col) < need:
                out.append("row %d: %s %r elided (%d px for %d)" % (i, what, text, tree.columnWidth(col), need))
            if what == "state" and text not in tip and i > 0:  # ligne 0 : libellé posé par le scénario
                out.append("row %d: state %r not in its tooltip" % (i, text))
    from cam2027.project.operations import COMPUTE_STATES
    from cam2027.i18n import tr

    # la colonne doit pouvoir tenir le plus long des libellés d'état, pas seulement ceux affichés
    if tree.columnWidth(navmod.COL_NAME) < 40:
        out.append("name column only %d px wide" % tree.columnWidth(navmod.COL_NAME))
    if out:  # qui impose la largeur : largeur minimale de chaque enfant de la page
        inner = nav.scroll.widget()
        G.log("  N5 widths: inner min %d hint %d; %s" % (inner.minimumSizeHint().width(), inner.sizeHint().width(), sorted(
            ((w.minimumSizeHint().width(), w.minimumWidth(), type(w).__name__, (getattr(w, "text", lambda: "")() or w.objectName())[:20])
             for w in inner.findChildren(QtWidgets.QWidget) if w.isVisibleTo(inner)), reverse=True)[:8]))
    for line in sorted(set(out))[:10]:
        G.problem(scenario, "N5 navigator at %d px, %s: %s" % (s.nav_dock.width(), where, line))
    G.log("  N5 navigator %s: dock %d px, list %d px, columns %s" % (
        where, s.nav_dock.width(), tree.viewport().width(), [tree.columnWidth(c) for c in range(tree.columnCount())]))
    return out


def scenario_navigator_320(scenario, files, tmp):
    t2 = _t2()
    t2.window_size()
    s = _shell()
    proj = G.new_project(scenario, "N5 narrow")
    if proj is None:
        return
    G.driver.open_files.append(files["step"])
    G.run_command(scenario, "CAM2027_ImportModel")
    G.run_command(scenario, "CAM2027_StockFixture")
    for kind in ("stockrough", "surface3d", "contour2027", "offsetpocket", "millface"):
        t2.add_operation(scenario, kind)
    proj = G.project()
    if not proj.has_job or len(proj.operations()) < 5:
        G.problem(scenario, "N5: 5 operations expected, got %s" % [o.Label for o in proj.operations()])
        return
    for op, name in zip(proj.operations(), LONG_NAMES):
        op.Label = name
    G.run_command(scenario, "CAM2027_Compute")
    proj = G.project()
    ops = proj.operations()
    base = proj.base_operation(ops[2])
    base.StepDown = base.StepDown.Value + 0.5  # « à recalculer »
    t2.add_operation(scenario, "contour2027")  # « à calculer »
    proj = G.project()
    proj.operations()[-1].Label = "Contour de finition des parois intérieures"
    from cam2027.gui import panels

    panels.refresh_project_panel()
    s.show_space("machine", user=True)
    _narrow_navigator(320)
    states = [(o.Label, proj.operation_state(o)) for o in proj.operations()]
    G.log("  N5 states: %s" % states)
    if not {"computed", "stale"} <= {st for _l, st in states}:
        G.log("  N5: not every state shown (%s); the column is judged on the longest state label" % states)
    check_machine_page_fits(scenario, "320 px")
    shot(scenario, "navigator-320")
    # le plus long libellé d'état (« Avertissement » en français) sur une ligne : colonnes toujours entières
    from cam2027.gui import navigator as navmod
    from cam2027.project.operations import COMPUTE_STATES
    from cam2027.i18n import tr

    tree = s.navigator.tree
    fm = tree.fontMetrics()
    longest = max((tr(label) for label, _lvl in COMPUTE_STATES.values()), key=fm.horizontalAdvance)
    tree.topLevelItem(0).setText(navmod.COL_STATE, longest)
    G.pump(0.3)
    check_machine_page_fits(scenario, "320 px, state %r" % longest)
    shot(scenario, "navigator-320-longest-state")
    s.navigator.refresh()
    # chaque espace à 320 px : contenu du navigateur dans sa largeur (colonne de droite de Dessiner rognée, T2 #7)
    for space in ("prepare", "draw", "machine", "verify"):
        s.show_space(space, user=True)
        G.pump(0.4)
        inner, view = s.navigator.scroll.widget(), s.navigator.scroll.viewport()
        G.log("  N5 navigator %s: content %d px (min %d), viewport %d px" % (
            space, inner.width(), inner.minimumSizeHint().width(), view.width()))
        if inner.width() > view.width() + 1:
            _QtCore, _QtGui, QtWidgets = _qt()
            G.log("    widest: %s" % sorted(
                ((w.minimumSizeHint().width(), w.minimumWidth(), type(w).__name__,
                  (getattr(w, "text", lambda: "")() or w.objectName())[:24])
                 for w in s.navigator.pages[space].findChildren(QtWidgets.QWidget) if w.isVisibleTo(inner)), reverse=True)[:6])
            G.problem(scenario, "N5 navigator %s at 320 px: content %d px wider than the navigator %d px (right side cut)"
                      % (space, inner.width(), view.width()))
        shot(scenario, "navigator-320-%s" % space)
    s.show_space("machine", user=True)
    _narrow_navigator(360)  # un peu plus large : toujours rien de coupé
    check_machine_page_fits(scenario, "360 px")
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenario_focus_reactivate(scenario, files, tmp):
    """Alt+Tab : une autre fenêtre prend la main, Fraiz la reprend : le focus revient au champ de la page."""
    from cam2027.gui import preparepages, inspector

    QtCore, _QtGui, QtWidgets = _qt()
    _t2().window_size()
    s = _shell()
    mw = s.mw
    proj = G.new_project(scenario, "N5 focus")
    if proj is None:
        return
    G.driver.open_files.append(files["step"])
    G.run_command(scenario, "CAM2027_ImportModel")
    mw.raise_()
    mw.activateWindow()
    G.pump(0.5)
    if QtWidgets.QApplication.activeWindow() is not mw:
        G.log("  N5 focus: SKIPPED, the main window is not active (%s)" % QtWidgets.QApplication.activeWindow())
        FreeCAD.closeDocument(proj.doc.Name)
        return
    saved = inspector.page_hook
    inspector.page_hook = None  # vraie page dans le panneau
    other = None
    try:
        page = preparepages.open_machine(proj)
        G.pump(0.5)
        if page is None or s.inspector.page is not page:
            G.problem(scenario, "N5 focus: the Machine page did not open in the panel")
            return
        field = page.first_field()
        if field is None:
            G.problem(scenario, "N5 focus: no field in the Machine page")
            return
        field.setFocus(QtCore.Qt.TabFocusReason)
        G.pump(0.3)
        if QtWidgets.QApplication.activeWindow() is not mw:  # une autre fenêtre a pris la main (autre instance)
            G.log("  N5 focus: SKIPPED, the main window is no longer active")
            return
        if QtWidgets.QApplication.focusWidget() is not field:
            G.problem(scenario, "N5 focus: the field did not take the focus (%s)" % QtWidgets.QApplication.focusWidget())
            return
        other = QtWidgets.QWidget()
        other.setWindowTitle("N5 other window")
        other.resize(300, 200)
        other.show()
        other.raise_()
        other.activateWindow()
        G.pump(0.6)
        if QtWidgets.QApplication.activeWindow() is not other:
            G.log("  N5 focus: SKIPPED, the other window could not take the focus")
            return
        mw.raise_()
        mw.activateWindow()
        G.pump(0.8)
        got = QtWidgets.QApplication.focusWidget()
        desc = "%s %r" % (type(got).__name__, (got.objectName() if got is not None else "")[:30])
        G.log("  N5 focus after reactivation: %s (expected %s)" % (desc, type(field).__name__))
        if QtWidgets.QApplication.activeWindow() is not mw:
            G.log("  N5 focus: main window not active again, check skipped")
        elif got is not field:
            G.problem(scenario, "N5 focus: after Alt+Tab the focus went to %s instead of the page field %s" % (
                desc, type(field).__name__))
        shot(scenario, "focus-reactivated")
        # retour par un clic (dans la vue 3D) : le clic décide. Les clics de QTest ne sont pas « spontanés », Qt ne
        # leur donne pas le focus : la règle est vérifiée sur la coquille (clic relevé pendant la réactivation)
        views = [v for v in mw.findChildren(QtWidgets.QGraphicsView) if v.isVisible()]
        if views and got is field:
            views[0].setFocus(QtCore.Qt.MouseFocusReason)
            G.pump(0.2)
            s._page_focus, s._clicked = (page, field), True
            s._restore_page_focus()
            after_click = QtWidgets.QApplication.focusWidget()
            G.log("  N5 focus after a click in the 3D view: %s" % type(after_click).__name__)
            if after_click is field:
                G.problem(scenario, "N5 focus: a click in the 3D view to come back gave the focus to the page field")
            s._clicked = False
        page.reject()
        G.pump(0.3)
    finally:
        inspector.page_hook = saved
        if other is not None:
            other.close()
            other.deleteLater()
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def _import_page_in_stock(scenario, path, drive):
    """Importe ``path`` dans le brut existant par la page Transformer / Position, pilotée par ``drive``."""
    seen = {}

    def handler(page):
        seen["page"] = page
        seen["opened"] = time.time()
        return drive(page)

    G.driver.handlers[G.tr("Import a 3D model")] = handler
    G.driver.open_files.append(path)
    seen["start"] = time.time()
    G.run_command(scenario, "CAM2027_ImportModel")
    return seen


def scenario_import_round_stock(scenario, files, tmp):
    """Brut rond (cylindre R 30 × 30 autour de l'origine) : une plaque de 50 × 50 dépasse du cylindre dans les
    coins (rayon 35,36 > 30) sans dépasser la boîte englobante : dépassement radial chiffré et montré en rouge."""
    import Part

    _t2().window_size()
    proj = G.new_project(scenario, "N5 round")
    if proj is None:
        return
    plate = os.path.join(tmp, "n5-plate.step")
    Part.makeBox(50, 50, 10).exportStep(plate)
    G.driver.open_files.append(files["step"])
    G.run_command(scenario, "CAM2027_ImportModel")

    def stock(page):
        G.combo_select(page.kind, "cylinder")
        page.radius.setValue(30.0)
        page.height.setValue(30.0)
        return True

    G.driver.handlers[G.tr("Stock and fixture")] = stock
    G.run_command(scenario, "CAM2027_StockFixture")
    proj = G.project()
    if not proj.has_job or not proj.has_stock():
        G.problem(scenario, "N5 round: no round stock")
        return
    sb = proj.stock_bounds()
    G.log("  N5 round stock: %s" % {k: round(v, 2) for k, v in sb.items()})

    def drive(page):
        page.primary_button.click()  # Position
        G.pump(0.6)
        text = page.overflow_label.text()
        G.log("  N5 round overflow: %r, red parts: %d" % (text, page.preview.over.getNumChildren() if page.preview else -1))
        if "5.36" not in text.replace(",", "."):
            G.problem(scenario, "N5 round: the 5.36 mm radial overflow of the corners is not reported: %r" % text)
        from cam2027.i18n import language

        if language() == "fr" and "5,36" not in text:
            G.problem(scenario, "N5 round: French text without the decimal comma: %r" % text)
        if page.preview is not None and not page.preview.over.getNumChildren():
            G.problem(scenario, "N5 round: the corners outside the cylinder are not shown in red")
        G.pump(0.5)
        shot(scenario, "import-round-overflow", page)
        page.cancel_button.click()
        return False

    seen = _import_page_in_stock(scenario, plate, drive)
    if "page" not in seen:
        G.problem(scenario, "N5 round: the import page did not open")
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenario_import_fit_size(scenario, files, tmp):
    """« Ajuster la taille au brut » : une plaque de 10 x 10 x 2 dans un brut de 100 x 50 x 20 grandit à
    50 x 50 x 10 (Y limite, proportions gardées) et s'importe à cette taille ; la figurine couchée dans le brut du
    4e axe (R 40 x 140) grandit jusqu'à toucher le cylindre sans en dépasser."""
    import Part

    _t2().window_size()
    proj = G.new_project(scenario, "Fit size")
    if proj is None:
        return
    proj.create_job([], stock={"kind": "box", "length": 100.0, "width": 50.0, "height": 20.0, "origin": [0.0, 0.0, 0.0]})
    plate = os.path.join(tmp, "fit-size-plate.step")
    Part.makeBox(10, 10, 2).exportStep(plate)
    fits = G.tr("The model fits in the stock.")
    seen = {}

    def drive_box(page):
        page.fit_size_button.click()
        G.pump(0.2)
        seen["box"] = ([round(v, 2) for v in page._applied_sizes()], page.overflow_label.text())
        return True

    _import_page_in_stock(scenario, plate, drive_box)
    G.log("  fit size, box stock: %s" % (seen.get("box"),))
    if not seen.get("box") or seen["box"][0] != [50.0, 50.0, 10.0] or seen["box"][1] != fits:
        G.problem(scenario, "fit size: plate not scaled to 50 x 50 x 10 inside the stock: %s" % (seen.get("box"),))
    proj = G.project()
    models = list(proj.job.Model.Group) if proj is not None and proj.has_job else []
    if len(models) != 1 or abs(models[0].Shape.BoundBox.XLength - 50.0) > 1e-3:
        G.problem(scenario, "fit size: imported plate not at the fitted size: %s" % [m.Shape.BoundBox for m in models])
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)

    proj = G.new_project(scenario, "Fit size round")
    if proj is None:
        return
    proj.create_job([], stock={"kind": "cylinder_x", "radius": 40.0, "length": 140.0, "x_start": -70.0,
                               "center": (0.0, 0.0)})
    figure = os.path.join(tmp, "fit-size-figure.step")
    Part.makeBox(58, 49, 120).exportStep(figure)

    def drive_round(page):
        page.fit_size_button.click()
        G.pump(0.2)
        seen["round"] = ([round(v, 2) for v in page._applied_sizes()], page.overflow_label.text())
        return True

    _import_page_in_stock(scenario, figure, drive_round)
    G.log("  fit size, round stock: %s" % (seen.get("round"),))
    # couchée : section 49 x 58 (diagonale 75,93) -> Ø 80 limite, facteur 1,0536 : longueur 126,4
    if not seen.get("round") or seen["round"][1] != fits or abs(seen["round"][0][0] - 126.43) > 0.05:
        G.problem(scenario, "fit size: figure not grown to touch the cylinder: %s" % (seen.get("round"),))
    proj = G.project()
    if proj is not None:
        FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenario_import_rotary_fit(scenario, files, tmp):
    """Brut du 4e axe (cylindre R 40 x 140 d'axe X) et figurine debout de 58 x 49 x 120 : la page d'import la
    couche le long de l'axe dès l'ouverture, centrée sur l'axe, sans dépassement ; « Dessus » la remet en
    travers (dépassement annoncé), « Ajuster dans le brut rond » la recouche. Vu par l'utilisateur : impossible
    de faire tenir son STL dans le cylindre."""
    import Part

    _t2().window_size()
    proj = G.new_project(scenario, "Rotary fit")
    if proj is None:
        return
    proj.create_job([], stock={"kind": "cylinder_x", "radius": 40.0, "length": 140.0, "x_start": -70.0,
                               "center": (0.0, 0.0)})
    figure = os.path.join(tmp, "rotary-figure.step")
    Part.makeBox(58, 49, 120).exportStep(figure)
    seen = {}

    def drive(page):
        seen["opened"] = (page.orientation, page.rotate_z, page.overflow_label.text())
        box = page._last[1]["box"]
        seen["box"] = [round(v, 3) for v in (box.XLength, (box.YMin + box.YMax) / 2, (box.ZMin + box.ZMax) / 2)]
        page.orient_buttons["top"].setChecked(True)
        G.pump(0.2)
        seen["top"] = page.overflow_label.text()
        page.fit_button.click()
        G.pump(0.2)
        seen["fit"] = (page.orientation, page.rotate_z, page.overflow_label.text())
        # taille saisie (moitié, proportions gardées) sans « Appliquer », puis « Ajuster » : elle est prise en compte
        page.size_spins[0].setValue(60.0)
        page.fit_button.click()
        G.pump(0.2)
        seen["half"] = [round(v, 2) for v in page._applied_sizes()]
        # « au ras du dessus » sur le brut rond : dessus du modèle au dessus du brut, et le reste après un changement
        page.flush_button.click()
        G.pump(0.2)
        seen["flush"] = round(page._last[1]["box"].ZMax, 3)
        page.size_spins[0].setValue(120.0)
        page.apply_size()
        G.pump(0.2)
        seen["flush_after_size"] = round(page._last[1]["box"].ZMax, 3)
        page.fit_button.click()  # retour au centrage sur l'axe avant l'import
        G.pump(0.2)
        shot(scenario, "import-rotary-fit", page)
        return True

    _import_page_in_stock(scenario, figure, drive)
    G.log("  rotary fit: opened %s, box %s, top %r, fit %s" % (seen.get("opened"), seen.get("box"), seen.get("top"),
                                                             seen.get("fit")))
    fits = G.tr("The model fits in the stock.")
    if not seen.get("opened") or seen["opened"][2] != fits:
        G.problem(scenario, "rotary fit: the model does not fit when the page opens: %s" % (seen.get("opened"),))
    if seen.get("box") != [120.0, 0.0, 0.0]:
        G.problem(scenario, "rotary fit: model not laid along the axis and centred on it: %s" % seen.get("box"))
    if seen.get("top") == fits:
        G.problem(scenario, "rotary fit: standing up across the cylinder reported as fitting")
    if not seen.get("fit") or seen["fit"][2] != fits:
        G.problem(scenario, "rotary fit: Fit in the round stock did not lay the model back: %s" % (seen.get("fit"),))
    G.log("  rotary fit: typed half size then fit %s, flush top %s, after a size change %s" % (
        seen.get("half"), seen.get("flush"), seen.get("flush_after_size")))
    if seen.get("half") != [60.0, 29.0, 24.5]:
        G.problem(scenario, "rotary fit: the size typed before Fit was lost: %s" % seen.get("half"))
    if seen.get("flush") != 40.0 or seen.get("flush_after_size") != 40.0:
        G.problem(scenario, "rotary fit: flush top not kept on the round stock: %s / %s" % (seen.get("flush"), seen.get("flush_after_size")))
    proj = G.project()
    models = list(proj.job.Model.Group) if proj is not None and proj.has_job else []
    if len(models) != 1:
        G.problem(scenario, "rotary fit: imported part not in the job")
    else:
        bb = models[0].Shape.BoundBox
        if abs(bb.XLength - 120.0) > 1e-3 or abs(bb.Center.z) > 1e-3 or abs(bb.Center.y) > 1e-3:
            G.problem(scenario, "rotary fit: imported part not along the axis: %s" % bb)
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenario_import_free_angle(scenario, files, tmp):
    """[F1 nuit 5] Brut boîte 200 x 200 x 60 ; modèle : bloc 40 x 40 x 50 au-dessus de Z 0 et plaque 300 x 300
    sous Z 0. Pouces : changer d'unité ne crée pas de taille « saisie » (arrondi à 4 décimales) et les textes sont
    en pouces ; angle libre de 30° : aucun bouton de quart de tour coché, aperçu tourné ; « rejeter sous le
    zéro » : seul le bloc gardé compte, il tient dans le brut ; importé tourné de 30°."""
    import math

    import Part

    _t2().window_size()
    proj = G.new_project(scenario, "Free angle")
    if proj is None:
        return
    proj.create_job([], stock={"kind": "box", "length": 200.0, "width": 200.0, "height": 60.0,
                               "origin": [-100.0, -100.0, -60.0]})
    path = os.path.join(tmp, "free-angle.step")
    Part.makeCompound([Part.makeBox(40, 40, 50, FreeCAD.Vector(-20, -20, 0)),
                       Part.makeBox(300, 300, 4, FreeCAD.Vector(-150, -150, -5))]).exportStep(path)
    seen = {}

    def drive(page):
        page.unit_in.setChecked(True)
        G.pump(0.2)
        seen["inch_pending"] = page._pending_size()
        seen["inch_text"] = page.transform_info.text()
        page.angle_spin.setValue(30.0)
        G.pump(0.2)
        seen["angle"] = (page.rotate_z, page.rot_group.checkedButton() is None, round(page._last[1]["box"].XLength, 2))
        page.primary_button.click()  # Position
        G.pump(0.3)
        seen["scale"] = page.scale
        seen["full"] = page.overflow_label.text()
        page.discard_check.setChecked(True)
        G.pump(0.3)
        seen["kept"] = page.overflow_label.text()
        shot(scenario, "import-free-angle", page)
        return True

    _import_page_in_stock(scenario, path, drive)
    G.log("  free angle: %s" % seen)
    if seen.get("inch_pending") is not False:
        G.problem(scenario, "free angle: switching to inches made a pending size (rounding): %r" % seen.get("inch_pending"))
    if seen.get("scale") != (1.0, 1.0, 1.0):
        G.problem(scenario, "free angle: scale changed by the inch rounding: %s" % (seen.get("scale"),))
    if "2.1654 in" not in seen.get("inch_text", "").replace(",", "."):
        G.problem(scenario, "free angle: sizes not shown in inches (4 decimals): %r" % seen.get("inch_text"))
    width = round(300 * (math.cos(math.radians(30)) + math.sin(math.radians(30))), 2)
    if seen.get("angle") != (30.0, True, width):
        G.problem(scenario, "free angle: 30 degrees not applied (rotation, buttons, width %s): %s" % (width, seen.get("angle")))
    if seen.get("full") == G.tr("The model fits in the stock."):
        G.problem(scenario, "free angle: the 300 mm plate is reported as fitting")
    if seen.get("kept") != G.tr("The model fits in the stock."):
        G.problem(scenario, "free angle: with the plate discarded, overflow still counts it: %r" % seen.get("kept"))
    proj = G.project()
    models = list(proj.job.Model.Group) if proj is not None and proj.has_job else []
    if len(models) != 1:
        G.problem(scenario, "free angle: imported part not in the job")
    else:
        bb = models[0].Shape.BoundBox
        want = 40 * (math.cos(math.radians(30)) + math.sin(math.radians(30)))
        if abs(bb.XLength - want) > 1e-3 or abs(bb.ZMax) > 1e-3 or bb.ZMin < -50 - 1e-3:
            G.problem(scenario, "free angle: imported part not turned by 30 degrees or not cut: %s" % bb)
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenario_import_both_sides(scenario, files, tmp):
    """Projet double face (« Dimensions du brut ») : la page Position propose « Créer les deux côtés », cochée ;
    Importer place la pièce et crée la face B (pièce retournée autour de X) en une étape d'annulation."""
    from cam2027.project import twosided

    _t2().window_size()

    def dims(page):
        page.ptype_buttons["double"].click()
        page.unit_buttons["mm"].click()
        page.length.setValue(120.0)
        page.width.setValue(90.0)
        page.height.setValue(20.0)
        return True

    G.driver.handlers[G.tr("Stock dimensions")] = dims
    G.driver.texts.append("N5 both sides")
    G.run_command(scenario, "CAM2027_NewProject")
    proj = G.project()
    if proj is None or not proj.has_job:
        G.problem(scenario, "N5 both sides: no job from Stock dimensions")
        return
    doc = proj.doc
    undo0 = doc.UndoCount
    seen = {}

    def drive(page):
        page.primary_button.click()  # Position
        G.pump(0.4)
        seen["shown"] = page.both_sides.isVisible()
        seen["checked"] = page.both_sides.isChecked()
        shot(scenario, "import-both-sides", page)
        page.primary_button.click()  # Importer
        G.pump(0.3)
        return True

    _import_page_in_stock(scenario, files["step"], drive)
    proj = G.project()
    G.log("  N5 both sides: option shown %s, checked %s, two-sided %s, undo steps %d" % (
        seen.get("shown"), seen.get("checked"), twosided.is_two_sided(proj), doc.UndoCount - undo0))
    if not seen.get("shown") or not seen.get("checked"):
        G.problem(scenario, "N5 both sides: option not offered (shown %s, checked %s)" % (seen.get("shown"), seen.get("checked")))
        return
    if not twosided.is_two_sided(proj):
        G.problem(scenario, "N5 both sides: side B not created")
        return
    b = twosided.jobs(proj)["B"]
    a_box, b_box = proj.job.Model.Group[0].Shape.BoundBox, b.Model.Group[0].Shape.BoundBox
    if abs(a_box.ZLength - b_box.ZLength) > 1e-6 or abs(a_box.XLength - b_box.XLength) > 1e-6:
        G.problem(scenario, "N5 both sides: side B part %s is not the flipped side A part %s" % (b_box, a_box))
    if doc.UndoCount - undo0 != 1:
        G.problem(scenario, "N5 both sides: %d undo steps instead of one" % (doc.UndoCount - undo0))
    from tests import gui_scenarios_b3 as b3

    b3._gui_undo(doc)
    G.pump(0.3)
    proj = G.project()
    if twosided.is_two_sided(proj) or list(proj.job.Model.Group):
        G.problem(scenario, "N5 both sides: Ctrl+Z did not remove the part and side B")
    b3._gui_undo(doc, redo=True)
    G.pump(0.3)
    # face A usinée, face B pas encore : l'export écrit la face A et dit que la face B n'a rien (avant : refusé,
    # « aucune opération à exporter »)
    proj = G.project()
    _t2().add_operation(scenario, "contour2027")
    G.run_command(scenario, "CAM2027_Compute")
    proj = G.project()
    out = os.path.join(tmp, "n5-both.nc")
    try:
        res = twosided.exporter(proj)(out)
    except Exception as exc:
        G.problem(scenario, "N5 both sides: export with side B still empty refused: %s" % exc)
    else:
        names = sorted(os.path.basename(f) for f in res["files"])
        warned = [m for lvl, m in res["issues"] if lvl == "warning" and "side B" in str(getattr(m, "text", m))]
        G.log("  N5 both sides export: %s, warnings %d" % (names, len(warned)))
        if not any(n.startswith("n5-both-A") for n in names) or any(n.startswith("n5-both-B") for n in names):
            G.problem(scenario, "N5 both sides: expected only the side A file, got %s" % names)
        if not warned:
            G.problem(scenario, "N5 both sides: no warning that side B was not exported")
    FreeCAD.closeDocument(doc.Name)
    G.pump(0.3)


def _big_mesh(tmp):
    """Le maillage réel de l'utilisateur (215 000 triangles) s'il existe, sinon une sphère fine du même ordre."""
    if os.path.isfile(USER_BIG_STL):
        return USER_BIG_STL
    import Mesh
    import Part

    path = os.path.join(tmp, "n5-big.stl")
    if not os.path.isfile(path):
        pts, tris = Part.makeSphere(40).tessellate(0.002)
        Mesh.Mesh([[pts[a], pts[b], pts[c]] for a, b, c in tris]).write(path)
    return path


def scenario_import_big_mesh(scenario, files, tmp):
    from tests import gui_scenarios_b

    _t2().window_size()
    proj = G.new_project(scenario, "N5 big mesh")
    if proj is None:
        return
    G.driver.open_files.append(files["step"])
    G.run_command(scenario, "CAM2027_ImportModel")
    G.driver.handlers[G.tr("Stock and fixture")] = gui_scenarios_b._stock_page(
        {"QtWidgets": _qt()[2], "combo_select": G.combo_select}, (250.0, 250.0, 40.0))
    G.run_command(scenario, "CAM2027_StockFixture")
    proj = G.project()
    if not proj.has_stock():
        G.problem(scenario, "N5 big: no stock")
        return
    path = _big_mesh(tmp)
    import Mesh

    n = Mesh.Mesh(path).CountFacets
    timings = {}

    def drive(page):
        if not page.preview_shown():
            G.problem(scenario, "N5 big: no preview for the big mesh")
        t0 = time.time()
        page.rot_buttons[90].click()
        G.pump(0.4)
        timings["rotate"] = time.time() - t0
        t0 = time.time()
        page.primary_button.click()
        G.pump(0.6)
        timings["position"] = time.time() - t0
        shot(scenario, "import-big-mesh", page)
        page.cancel_button.click()
        return False

    seen = _import_page_in_stock(scenario, path, drive)
    if "page" not in seen:
        G.problem(scenario, "N5 big: the import page did not open")
        return
    opened = seen["opened"] - seen["start"]
    G.log("  N5 big mesh %s: %d triangles, page open after %.2f s, rotate %.2f s, position %.2f s" % (
        os.path.basename(path), n, opened, timings.get("rotate", 0), timings.get("position", 0)))
    if n < 200000:
        G.log("  N5 big mesh: only %d triangles (no big file), timing not judged" % n)
    elif opened > N5_BIG_MESH_SECONDS:
        G.problem(scenario, "N5 big mesh: %.1f s to open the import page for %d triangles (limit %.0f s)" % (
            opened, n, N5_BIG_MESH_SECONDS))
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


# -- passe « comme l'utilisateur » : le parcours Aspire de bout en bout, pages réelles dans le panneau -------------


def clipped_labels(scenario, where):
    """Libellés sans retour à la ligne du panneau et du navigateur dont le texte dépasse la largeur."""
    QtCore, _QtGui, QtWidgets = _qt()
    s = _shell()
    out = []
    for root in (s.inspector, s.navigator):
        for lab in root.findChildren(QtWidgets.QLabel):
            try:
                if not lab.isVisible() or lab.wordWrap() or not lab.text() or lab.pixmap() is not None and not lab.pixmap().isNull():
                    continue
                if type(lab).__name__ == "_ElidedLabel":  # élidé exprès, texte complet en info-bulle
                    continue
                if lab.width() + 2 < lab.minimumSizeHint().width():
                    out.append("%r (%d < %d px)" % (lab.text()[:40], lab.width(), lab.minimumSizeHint().width()))
            except RuntimeError:
                continue
    for line in sorted(set(out))[:6]:
        G.problem(scenario, "N5 clipped label at %s: %s" % (where, line))


def _real_page(scenario, command, title_hint):
    """Lance ``command`` avec les pages posées dans le vrai panneau ; retourne la page ouverte."""
    from cam2027.gui import inspector

    saved = inspector.page_hook
    inspector.page_hook = None
    try:
        G.run_command(scenario, command)
    finally:
        inspector.page_hook = saved
    G.pump(0.4)
    page = _shell().inspector.page
    if page is None:
        G.problem(scenario, "N5 journey: %s did not open %s in the task panel" % (command, title_hint))
    return page


#: pages d'un autre flux (nuit 4) : écart relevé dans le journal et le bilan, pas un échec de N5
OTHER_STREAM_PAGES = {"AddOperationPage": "N3", "OperationEditor": "N3"}


def page_wider_than_panel(scenario, step):
    """Contenu d'une zone défilante de la page plus large que sa vue (barre horizontale coupée : la droite des
    champs et des boutons est cachée)."""
    _QtCore, _QtGui, QtWidgets = _qt()
    page = _shell().inspector.page
    if page is None:
        return
    for area in page.findChildren(QtWidgets.QScrollArea):
        if not area.isVisible() or area.widget() is None:
            continue
        need, have = area.widget().minimumSizeHint().width(), area.viewport().width()
        if need > have + 1:
            msg = "N5 page %r at %s: content needs %d px, panel shows %d px (right side cut)" % (
                page.windowTitle(), step, need, have)
            owner = OTHER_STREAM_PAGES.get(type(page).__name__)
            if owner:
                G.log("  %s [for %s]" % (msg, owner))
            else:
                G.problem(scenario, msg)


def journey_step(scenario, step):
    shot(scenario, "journey-" + step)
    clipped_labels(scenario, step)
    page_wider_than_panel(scenario, step)
    s = _shell()
    G.log("  N5 journey %s: space %s, page %r, next %r" % (
        step, s.space, s.inspector.page.windowTitle() if s.inspector.page else None,
        s.navigator.next_hint.text()[:80]))


#: fraise de la bibliothèque de départ choisie pour l'ébauche du parcours (18 mm de coupe pour 15 mm de brut)
JOURNEY_TOOL = "6 mm flat end mill 2F"


def scenario_journey(scenario, files, tmp):
    """Nouveau projet → Dimensions du brut → import dans le brut (Transformer, Position) → machine → deux
    opérations → calcul → contrôle matière → export, chaque page ouverte et validée dans le panneau."""
    _QtCore, _QtGui, QtWidgets = _qt()
    _t2().window_size()
    s = _shell()
    s.show_space("prepare", user=True)
    G.driver.texts.append("N5 journey")
    page = _real_page(scenario, "CAM2027_NewProject", "Stock dimensions")
    if page is None:
        return
    journey_step(scenario, "1-stock-dimensions")
    # le dernier réglage est repris (a-inches-bed laisse les pouces) : millimètres choisis comme l'utilisateur
    page.unit_buttons["mm"].click()
    page.ptype_buttons["single"].click()  # repris aussi : double face après n5-import-both-sides
    G.pump(0.1)
    page.length.setValue(120.0)
    page.width.setValue(90.0)
    page.height.setValue(15.0)  # plus haut, l'ébauche descend sous la sortie de la fraise : export bloqué à raison
    page.primary_button.click()
    G.pump(0.6)
    proj = G.project()
    if proj is None or not proj.has_job:
        G.problem(scenario, "N5 journey: OK on Stock dimensions created no job")
        return
    journey_step(scenario, "2-stock-created")

    # plateau de 12 mm : le plateau réel (30 mm) est plus profond que la sortie de la fraise de démarrage, et
    # l'export est alors bloqué à raison (porte-outil dans la matière)
    G.driver.open_files.append(files["stl"])
    page = _real_page(scenario, "CAM2027_ImportModel", "Import a 3D model")
    if page is None:
        return
    journey_step(scenario, "3-import-transform")
    page.primary_button.click()  # Position
    G.pump(0.4)
    journey_step(scenario, "4-import-position")
    page.primary_button.click()  # Importer
    G.pump(0.8)
    proj = G.project()
    if not list(proj.job.Model.Group):
        G.problem(scenario, "N5 journey: the part was not placed in the job")
        return
    journey_step(scenario, "5-imported")

    page = _real_page(scenario, "CAM2027_Machine", "Machine profile")
    if page is not None:
        journey_step(scenario, "6-machine")
        page.primary_button.click()
        G.pump(0.4)

    for i, kind in enumerate(("stockrough", "surface3d")):
        FreeCADGui.Selection.clearSelection()
        page = _real_page(scenario, "CAM2027_AddOperation", "Add operation")
        if page is None:
            return
        journey_step(scenario, "7-add-operation-%d" % i)
        G.combo_select(G.find_combo_with(page, kind), kind)
        if kind == "stockrough":
            # [M1] l'ébauche avec la fraise de départ, choisie comme l'utilisateur : sans choix, l'outil proposé dépend
            # des outils laissés par les scénarios précédents (passe complète : la fraise de 3 mm, 12 mm de coupe,
            # T2 après renumérotation, pour 15 mm de brut : export bloqué à raison)
            lib = G.project().library
            tool = [t for t in lib.search(JOURNEY_TOOL) if t.name == JOURNEY_TOOL]
            if tool:
                page.asm.set_assembly(lib.assemblies_for_tool(tool[0].id)[0].id)
                page._fill_presets()
        G.log("  N5 journey %s with %s" % (kind, page.asm.tool().name if page.asm.tool() else None))
        page.primary_button.click()
        G.pump(0.8)
        if s.inspector.page is not None:
            journey_step(scenario, "8-editor-%d" % i)
        G.accept_open_editors(scenario)
        if s.inspector.page is not None:
            s.inspector.close_page()
        G.pump(0.4)
    G.run_command(scenario, "CAM2027_Compute")
    proj = G.project()
    states = [(o.Label, proj.operation_state(o)) for o in proj.operations()]
    G.log("  N5 journey operations: %s" % states)
    if len(states) != 2 or any(st in ("failed", "todo", "stale") for _l, st in states):
        G.problem(scenario, "N5 journey: operations not computed: %s" % states)
    s.show_space("machine", user=True)
    journey_step(scenario, "9-machining")

    s.show_space("verify", user=True)
    journey_step(scenario, "10-verify")
    page = _real_page(scenario, "CAM2027_MaterialCheck", "Verification")
    if page is not None:
        journey_step(scenario, "11-material-check")
        s.inspector.close_page()
        G.pump(0.3)

    out = os.path.join(tmp, "n5-journey.nc")
    page = _real_page(scenario, "CAM2027_Export", "G-code export")
    if page is None:
        return
    page.out.setText(out)
    journey_step(scenario, "12-export")
    page.primary_button.click()
    G.pump(0.8)
    if not os.path.isfile(out):
        G.problem(scenario, "N5 journey: no G-code written (%s)" % [t[:120] for _k, t in G.driver.take()])
    else:
        G.log("  N5 journey: G-code %d lines" % sum(1 for _l in open(out, encoding="utf-8", errors="replace")))
    journey_step(scenario, "13-exported")
    from cam2027.i18n import tr

    if os.path.isfile(out) and s.navigator.next_button.text() != tr("Save the project"):
        G.problem(scenario, "N5 journey: after the export, Next still proposes %r" % s.navigator.next_button.text())
    if s.inspector.page is not None:
        s.inspector.close_page()
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def _run(scenario, fn):
    t2 = _t2()
    try:
        with t2._StandaloneLayout(), t2._ModalWatch(scenario):
            fn()
    except Exception:
        G.problem(scenario, "scenario crashed:\n%s" % traceback.format_exc())


def scenarios(h, files, tmp):
    global G
    import types

    G = types.SimpleNamespace(**h)
    return (
        ("n5-navigator-320", lambda: _run("n5-navigator-320", lambda: scenario_navigator_320("n5-navigator-320", files, tmp))),
        ("n5-focus-reactivate", lambda: _run("n5-focus-reactivate", lambda: scenario_focus_reactivate("n5-focus-reactivate", files, tmp))),
        ("n5-import-round-stock", lambda: _run("n5-import-round-stock", lambda: scenario_import_round_stock("n5-import-round-stock", files, tmp))),
        ("n5-import-rotary-fit", lambda: _run("n5-import-rotary-fit", lambda: scenario_import_rotary_fit("n5-import-rotary-fit", files, tmp))),
        ("n5-import-fit-size", lambda: _run("n5-import-fit-size", lambda: scenario_import_fit_size("n5-import-fit-size", files, tmp))),
        ("n5-import-both-sides", lambda: _run("n5-import-both-sides", lambda: scenario_import_both_sides("n5-import-both-sides", files, tmp))),
        ("n5-journey", lambda: _run("n5-journey", lambda: scenario_journey("n5-journey", files, tmp))),
        ("n5-import-big-mesh", lambda: _run("n5-import-big-mesh", lambda: scenario_import_big_mesh("n5-import-big-mesh", files, tmp))),
        ("n5-import-free-angle", lambda: _run("n5-import-free-angle", lambda: scenario_import_free_angle("n5-import-free-angle", files, tmp))),
    )
