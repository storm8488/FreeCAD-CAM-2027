# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios d'interface du flux D4 (jour 5 : dialogues secondaires en pages du panneau de tâche, clavier,
mise à l'échelle), appelés par ``gui_scenarios.py``.

Pour chaque page convertie (recto-verso, imbrication, incrustation, rotatif, motif, relief, dessin, zones
interdites, perçages, palpage), la page est ouverte **pour de vrai** dans le panneau de tâche (crochet du
pilote débranché) par la commande, puis :

- largeur : panneau ramené à 360 px, aucun champ plus large que la zone visible (pas de défilement
  horizontal), capture ``screenshots/d4/<page>_x<échelle>.png`` ;
- clavier : la tabulation passe par tous les champs du dialogue puis par Appliquer et Annuler ; Échap ferme
  la page sans rien changer ; un champ modifié puis Échap pose la question ; Entrée applique ;
- réouverture : projet enregistré, fermé, rouvert : le résultat est toujours là.

Les aides du pilote sont passées par ``h`` (globals du script principal) : ce module ne lance rien à l'import.
"""

import os

import FreeCAD
import FreeCADGui

SCALE = os.environ.get("QT_SCALE_FACTOR", "1")


class _RealPages(object):
    """Pages posées dans le vrai panneau de tâche (le pilote ne les traite plus sur place) ; questions comptées."""

    def __init__(self, h):
        from cam2027.gui import inspector

        self.inspector = inspector
        self.asked = []
        self.saved = None

    def __enter__(self):
        self.saved = (self.inspector.page_hook, self.inspector.ask_hook)
        self.inspector.page_hook = None
        real_ask = self.saved[1]

        def ask(box):
            self.asked.append(box.text())
            return real_ask(box)

        self.inspector.ask_hook = ask
        return self

    def __exit__(self, *_exc):
        self.inspector.page_hook, self.inspector.ask_hook = self.saved
        return False


def _key(h, widget, key, mods=None):
    QtCore, QtGui, QtWidgets = h["QtCore"], h["QtGui"], h["QtWidgets"]
    mods = mods if mods is not None else QtCore.Qt.NoModifier
    widget.setFocus(QtCore.Qt.OtherFocusReason)
    for kind in (QtCore.QEvent.KeyPress, QtCore.QEvent.KeyRelease):
        QtWidgets.QApplication.sendEvent(widget, QtGui.QKeyEvent(kind, key, mods))
    h["pump"](0.2)


def _inputs(h, root):
    """Champs de saisie visibles et actifs du dialogue (pas les éditeurs internes des spins / listes)."""
    QtWidgets = h["QtWidgets"]
    out = []
    for w in root.findChildren(QtWidgets.QWidget):
        if not (w.isVisibleTo(root) and w.isEnabled()):
            continue
        if isinstance(w.parent(), (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox)):
            continue
        if isinstance(w, (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox, QtWidgets.QLineEdit, QtWidgets.QCheckBox,
                          QtWidgets.QRadioButton, QtWidgets.QPlainTextEdit, QtWidgets.QAbstractItemView)):
            out.append(w)
    return out


def _page(h):
    from cam2027.gui import shell

    return shell.inspector().page


def _open(h, scenario, spec):
    from cam2027.gui import dialogpage, shell

    if spec.get("select"):
        spec["select"]()
    h["run_command"](scenario, spec["command"])
    h["pump"](0.3)
    page = _page(h)
    if page is None or page.windowTitle() != h["tr"](spec["title"]):
        h["problem"](scenario, "%s: page not shown in the task panel (got %s)" % (
            spec["command"], page.windowTitle() if page is not None else None))
        return None
    if not isinstance(page, dialogpage.DialogPage):
        h["problem"](scenario, "%s: %s is not a dialog page" % (spec["command"], type(page).__name__))
    if not shell.shell().insp_dock.isVisible():
        h["problem"](scenario, "task panel hidden while the page %s is open" % page.windowTitle())
    return page


def _check_width(h, scenario, page, name):
    """Panneau à 360 px : rien de plus large que la zone visible ; capture."""
    from cam2027.gui import shell

    QtCore = h["QtCore"]
    s = shell.shell()
    s.mw.resizeDocks([s.insp_dock], [360], QtCore.Qt.Horizontal)
    h["pump"](0.4)
    area = page.scroll_area
    view = area.viewport().width()
    need = area.widget().minimumSizeHint().width()
    dock = s.insp_dock.width()
    clipped = []
    for w in _inputs(h, page.dialog):
        if any(isinstance(a, h["QtWidgets"].QAbstractItemView) for a in _ancestors(w, page.dialog)):
            continue  # champ d'un tableau : défilement propre au tableau
        right = w.mapTo(area.viewport(), QtCore.QPoint(w.width(), 0)).x()
        if right > view + 1:
            clipped.append("%s %s (right %d)" % (type(w).__name__, (getattr(w, "text", lambda: "")() or "")[:30], right))
    h["log"]("  %s: dock %d px, view %d px, body needs %d px, clipped %s" % (name, dock, view, need, clipped or "none"))
    if dock > 380:
        h["problem"](scenario, "%s: the task panel cannot narrow to 360 px (%d px)" % (name, dock))
    if need > view + 1 or clipped:
        h["problem"](scenario, "%s: wider than the panel at 360 px (needs %d, view %d, clipped %s)" % (name, need, view, clipped))
    if area.horizontalScrollBar().isVisible() and area.horizontalScrollBar().maximum() > 0:
        h["problem"](scenario, "%s: horizontal scroll in the task panel" % name)
    out = os.path.join(h["OUT"], "d4")
    os.makedirs(out, exist_ok=True)
    s.insp_dock.grab().save(os.path.join(out, "%s_x%s.png" % (name, SCALE)))


def _ancestors(w, root):
    out, p = [], w.parentWidget()
    while p is not None and p is not root:
        out.append(p)
        p = p.parentWidget()
    return out


def _focus_chain(h, page, first):
    """Chaîne de focus de ``page`` à partir de ``first``, jusqu'à sa sortie de la page. Parcourue par pointeurs C++
    (``QWidget::nextInFocusChain`` de Qt6Widgets) : l'appel Python rattachait à la page l'enveloppe PySide du
    widget suivant hors de la page (fenêtre principale, dock), invalidée par PySide à la destruction de la page —
    la fenêtre principale de la coquille devenait inutilisable plus tard dans la session de scénarios (D5, après
    traitement des suppressions différées). Seuls les widgets de la page reviennent en Python."""
    import ctypes
    import shiboken6
    import PySide6

    path = os.path.join(os.path.dirname(PySide6.__file__), "Qt6Widgets.dll")
    dll = ctypes.WinDLL(path if os.path.exists(path) else "Qt6Widgets.dll")
    nxt = getattr(dll, "?nextInFocusChain@QWidget@@QEBAPEAV1@XZ")
    nxt.restype, nxt.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    inside = {shiboken6.getCppPointer(w)[0]: w for w in page.findChildren(h["QtWidgets"].QWidget)}
    start = shiboken6.getCppPointer(first)[0]
    out, p = [first], start
    for _i in range(2000):
        p = nxt(p)
        if not p or p == start or p not in inside:
            break
        out.append(inside[p])
    return out


def _check_tabs(h, scenario, page, name):
    """La tabulation part du premier champ, passe par tous les champs du dialogue, puis Appliquer, Annuler."""
    QtCore = h["QtCore"]
    first = page.first_field()
    if first is None:
        h["problem"](scenario, "%s: no field to start typing in" % name)
        return
    chain = [w for w in _focus_chain(h, page, first)
             if w.isVisibleTo(page) and w.isEnabled() and int(w.focusPolicy()) & int(QtCore.Qt.TabFocus)]
    if page.primary_button not in chain or page.cancel_button not in chain:
        h["problem"](scenario, "%s: Apply / Cancel not reached with Tab" % name)
        return
    i_primary = chain.index(page.primary_button)
    if chain.index(page.cancel_button) < i_primary:
        h["problem"](scenario, "%s: Cancel comes before Apply in the Tab order" % name)
    missing = [type(f).__name__ for f in _inputs(h, page.dialog)
               if int(f.focusPolicy()) & int(QtCore.Qt.TabFocus) and f not in chain[:i_primary]]
    h["log"]("  %s: Tab order %d stops before Apply, missing %s" % (name, i_primary, missing or "none"))
    if missing:
        h["problem"](scenario, "%s: fields not reached with Tab before Apply: %s" % (name, missing))


def _change_a_field(h, page):
    QtWidgets = h["QtWidgets"]
    for w in _inputs(h, page.dialog):
        if isinstance(w, QtWidgets.QDoubleSpinBox) and w.value() + 1 <= w.maximum():
            w.setValue(w.value() + 1)
            return w
        if isinstance(w, QtWidgets.QSpinBox) and w.value() + 1 <= w.maximum():
            w.setValue(w.value() + 1)
            return w
    for w in _inputs(h, page.dialog):
        if isinstance(w, QtWidgets.QCheckBox):
            w.setChecked(not w.isChecked())
            return w
    return None


def _reopen(h, scenario, name):
    from cam2027.project.project import Project

    proj = h["project"]()
    path = os.path.join(h["tempfile"].gettempdir(), "d4-%s-%s.FCStd" % (name, os.getpid()))
    proj.doc.saveAs(path)
    for doc in list(FreeCAD.listDocuments()):
        FreeCAD.closeDocument(doc)
    h["pump"](0.3)
    doc = FreeCAD.openDocument(path)
    FreeCADGui.ActiveDocument = FreeCADGui.getDocument(doc.Name)
    h["pump"](0.5)
    return Project.from_document(doc)


def _alive(h, scenario, where):
    """La fenêtre principale reste utilisable par la coquille (enveloppe PySide valide)."""
    import shiboken6
    from cam2027.gui import shell

    if not shiboken6.isValid(shell.shell().mw):
        h["problem"](scenario, "main window wrapper invalid after %s" % where)
        return False
    return True


def page_cycle(h, scenario, spec):
    """Ouvrir, largeur, tabulation, croix ; Échap ; champ modifié + Échap (question) ; Entrée (appliqué) ;
    réouverture. La tabulation est relevée sur une ouverture à part : le parcours Python de la chaîne de focus
    suivi d'Échap sur la même page invalide l'enveloppe PySide de la fenêtre principale (artefact du relevé,
    pas du clavier réel : voir le bilan D4)."""
    name = spec["name"]
    QtCore = h["QtCore"]
    from cam2027.gui import shell

    with _RealPages(h) as real:
        page = _open(h, scenario, spec)
        if page is None:
            return
        _check_width(h, scenario, page, name)
        _check_tabs(h, scenario, page, name)
        shell.inspector().close_button.click()
        h["pump"](0.3)
        if _page(h) is not None:
            h["problem"](scenario, "%s: the close button did not close the page" % name)
            _page(h).done(0)
        if not _alive(h, scenario, "the close button"):
            return
        page = _open(h, scenario, spec)
        if page is None:
            return
        _key(h, page.first_field() or page, QtCore.Qt.Key_Escape)
        if not _alive(h, scenario, "Esc"):
            return
        if _page(h) is not None:
            h["problem"](scenario, "%s: Esc did not close the page" % name)
            _page(h).done(0)
        if spec["applied"](h["project"]()):
            h["problem"](scenario, "%s: Esc applied the page" % name)
        page = _open(h, scenario, spec)
        if page is None:
            return
        if _change_a_field(h, page) is not None:
            asked = len(real.asked)
            _key(h, page.first_field() or page, QtCore.Qt.Key_Escape)
            if len(real.asked) != asked + 1:
                h["problem"](scenario, "%s: Esc after a change did not ask what to do with it" % name)
            if _page(h) is not None:
                h["problem"](scenario, "%s: page still open after Esc > Discard" % name)
                _page(h).done(0)
        page = _open(h, scenario, spec)
        if page is None:
            return
        if spec.get("fill"):
            spec["fill"](page.dialog)
        h["pump"](0.2)
        if not page.primary_button.isEnabled():
            h["problem"](scenario, "%s: Apply disabled after filling the page" % name)
            page.done(0)
            return
        target = next((w for w in _inputs(h, page.dialog) if isinstance(w, (h["QtWidgets"].QAbstractSpinBox,
                                                                              h["QtWidgets"].QLineEdit))), page)
        _key(h, target, QtCore.Qt.Key_Return)
        h["pump"](0.5)
        msgs = h["driver"].take()
        if _page(h) is not None:
            status = getattr(page.dialog, "status", None)
            h["problem"](scenario, "%s: Enter did not apply and close the page (%s, status %s)" % (
                name, msgs, status.text() if status is not None else "-"))
            _page(h).done(0)
            return
    proj = h["project"]()
    if not spec["applied"](proj):
        h["problem"](scenario, "%s: nothing applied after Enter (%s)" % (name, msgs))
        return
    if any(k == "warn" for k, _t in msgs):
        h["problem"](scenario, "%s: warnings after apply: %s" % (name, msgs))
    proj = _reopen(h, scenario, name)
    ok = spec["applied"](proj)
    h["log"]("  %s: applied, still there after reopening: %s" % (name, ok))
    if not ok:
        h["problem"](scenario, "%s: result lost after save and reopen" % name)
    for doc in list(FreeCAD.listDocuments()):
        FreeCAD.closeDocument(doc)
    h["pump"](0.3)


# -- mises en place ------------------------------------------------------------------------------------------


def _solid(h, scenario, path, name):
    h["new_project"](scenario, name)
    h["driver"].open_files.append(path)
    h["run_command"](scenario, "CAM2027_ImportModel")
    h["run_command"](scenario, "CAM2027_StockFixture")
    return h["project"]()


def _with_op(h, scenario, proj, strategy):
    h["driver"].handlers[h["tr"]("Add operation")] = lambda dlg: (
        h["combo_select"](h["find_combo_with"](dlg, strategy), strategy), True)[1]
    h["run_command"](scenario, "CAM2027_AddOperation")
    h["accept_open_editors"](scenario)
    return h["project"]()


def spec_two_sided(h, scenario, tmp):
    from tests import gui_scenarios_s3 as s3
    from cam2027.project import twosided

    _solid(h, scenario, s3._two_sided_part(tmp), "D4TwoSided")
    return {"name": "two-sided", "command": "CAM2027_TwoSided", "title": "Two-sided machining",
            "applied": lambda p: twosided.is_two_sided(p)}


def spec_keepout(h, scenario, files):
    from cam2027.project import keepout

    _solid(h, scenario, files["step"], "D4KeepOut")
    return {"name": "keep-out", "command": "CAM2027_KeepOut", "title": "Keep-out zones",
            "fill": lambda dlg: dlg._add(), "applied": lambda p: len(keepout.zones(p.doc)) == 1}


def spec_nest(h, scenario, tmp):
    from cam2027.project import sheet as sheetmod

    svg = os.path.join(tmp, "d4_l_part.svg")
    with open(svg, "w", encoding="utf-8") as fp:
        fp.write('<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" width="80mm" height="80mm" '
                 'viewBox="0 0 80 80"><path d="M 5 5 L 65 5 L 65 25 L 25 25 L 25 65 L 5 65 Z" fill="none" stroke="black"/></svg>')
    h["new_project"](scenario, "D4Nest")
    h["driver"].open_files.append(svg)
    h["run_command"](scenario, "CAM2027_ImportModel")

    def fill(dlg):
        dlg.table.cellWidget(0, 2).setValue(3)
        dlg.width.setValue(300.0)
        dlg.length.setValue(220.0)

    return {"name": "nest", "command": "CAM2027_Nest", "title": "Nest parts on a sheet", "fill": fill,
            "applied": lambda p: len([o for o in sheetmod.vector_objects(p.doc) if sheetmod.closed_wires(o)]) == 3}


def spec_inlay(h, scenario, files):
    from cam2027.project import sheet as sheetmod

    h["new_project"](scenario, "D4Inlay")
    h["driver"].open_files.append(files["svg"])
    h["run_command"](scenario, "CAM2027_ImportModel")
    h["driver"].handlers[h["tr"]("Stock and fixture")] = lambda dlg: (
        h["combo_select"](h["find_combo_with"](dlg, "sheet"), "sheet"), True)[1]
    h["run_command"](scenario, "CAM2027_StockFixture")

    def select():
        proj = h["project"]()
        rect = [v for v in sheetmod.vector_objects(proj.doc) if len(v.Shape.Edges) == 4]
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(rect[0])

    def applied(p):
        return bool(p.operations())  # poche femelle (le projet n'a que le panneau avant)

    return {"name": "inlay", "command": "CAM2027_Inlay", "title": "V inlay (male / female)", "select": select,
            "applied": applied}


def spec_rotary(h, scenario, tmp):
    import math
    import Part

    rstep = os.path.join(tmp, "d4-round.step")
    Part.makeCylinder(20, 80, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0)).exportStep(rstep)
    h["new_project"](scenario, "D4Rotary")
    h["driver"].open_files.append(rstep)
    h["run_command"](scenario, "CAM2027_ImportModel")
    from tests import gui_scenarios_c4 as c4

    c4._machine_with_a(h)
    h["run_command"](scenario, "CAM2027_Machine")
    h["driver"].handlers[h["tr"]("Stock and fixture")] = lambda dlg: (
        h["combo_select"](h["find_combo_with"](dlg, "cylinder_x"), "cylinder_x"), True)[1]
    h["run_command"](scenario, "CAM2027_StockFixture")
    proj = h["project"]()
    V = FreeCAD.Vector
    circ = 2 * math.pi * 20
    dr = proj.doc.addObject("Part::Feature", "Unrolled")
    dr.Shape = Part.makePolygon([V(10, 5, 0), V(60, 5, 0), V(60, circ - 5, 0), V(10, circ - 5, 0), V(10, 5, 0)])
    proj.doc.recompute()

    def select():
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(h["project"]().doc.getObject("Unrolled"))

    from cam2027.project.rotary import KINDS

    # le titre de la page suit la stratégie (G4, C049) : elle s'ouvre sur la stratégie par défaut (poche enroulée)
    return {"name": "rotary", "command": "CAM2027_RotaryMachining", "title": KINDS["wrap_pocket"],
            "select": select, "fill": lambda dlg: h["combo_select"](h["find_combo_with"](dlg, "wrap_pocket"), "wrap_pocket"),
            "applied": lambda p: len(p.wrapped_operations()) == 1}


def spec_pattern(h, scenario, files):
    from cam2027.project import dressups as dressupmod

    proj = _solid(h, scenario, files["step"], "D4Pattern")
    clone = proj.job.Model.Group[0]
    for i, f in enumerate(clone.Shape.Faces, 1):  # fond de la première alvéole (comme s2-pattern)
        bb = f.BoundBox
        if f.Surface.__class__.__name__ == "Plane" and abs(bb.ZMax - 4.0) < 1e-6 and abs(bb.XMin - 6.0) < 1e-6 \
                and abs(bb.YMin - 6.0) < 1e-6:
            FreeCADGui.Selection.clearSelection()
            FreeCADGui.Selection.addSelection(proj.doc.Name, clone.Name, "Face%d" % i)
    proj = _with_op(h, scenario, proj, "pocket")

    def select():
        p = h["project"]()
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(p.base_operation(p.operations()[0]))

    def fill(dlg):
        dlg.columns.setValue(2)
        dlg.rows.setValue(1)
        dlg.step_x.setValue(28.0)

    return {"name": "pattern", "command": "CAM2027_Pattern", "title": "Toolpath pattern", "select": select, "fill": fill,
            "applied": lambda p: bool(p.operations()) and dressupmod.dressup_kind(p.operations()[0]) == "pattern"}


def spec_relief(h, scenario, files):
    h["new_project"](scenario, "D4Relief")

    def select():
        h["driver"].open_files.append(files["png"])

    def applied(p):
        return any(o.TypeId.startswith(("Part::", "Mesh::")) for o in p.doc.Objects)

    return {"name": "relief", "command": "CAM2027_ImportModel", "title": "Relief from image", "select": select,
            "applied": applied}


def spec_drawing(h, scenario):
    from cam2027.project import vectors as vecmod

    h["new_project"](scenario, "D4Drawing")

    def fill(dlg):
        dlg.fields["Width"].setValue(120.0)
        dlg.fields["Height"].setValue(60.0)

    return {"name": "drawing", "command": "CAM2027_DrawRectangle", "title": "Rectangle", "fill": fill,
            "applied": lambda p: any(vecmod.is_parametric(o) and o.VectorKind == "rectangle" for o in p.doc.Objects)}


def spec_holes(h, scenario, tmp):
    from tests.test_nuit_s2 import make_hole_plate

    step = os.path.join(tmp, "d4-holes.step")
    make_hole_plate(step)
    _solid(h, scenario, step, "D4Holes")
    return {"name": "holes", "command": "CAM2027_Holes", "title": "Hole recognition and drilling",
            "applied": lambda p: len(p.operations()) >= 5}


def spec_probe(h, scenario, files):
    from cam2027.project import probe as probemod

    proj = _solid(h, scenario, files["step"], "D4Probe")
    _with_op(h, scenario, proj, "profile")

    def fill(dlg):
        dlg.tip.setValue(2.0)
        h["combo_select"](dlg.mode, "corner")

    return {"name": "probe", "command": "CAM2027_Probe", "title": "Probe the origin", "fill": fill,
            "applied": lambda p: bool(p.operations()) and probemod.is_probe_op(p.operations()[0])}


def _run(h, scenario, make):
    try:
        spec = make()
    except Exception:
        import traceback

        h["problem"](scenario, "setup failed:\n%s" % traceback.format_exc())
        return
    page_cycle(h, scenario, spec)


def scenarios(h, files, tmp):
    """Un scénario par page convertie, dans l'ordre d'usage du brief."""
    return (
        ("d4-two-sided", lambda: _run(h, "d4-two-sided", lambda: spec_two_sided(h, "d4-two-sided", tmp))),
        ("d4-nest", lambda: _run(h, "d4-nest", lambda: spec_nest(h, "d4-nest", tmp))),
        ("d4-inlay", lambda: _run(h, "d4-inlay", lambda: spec_inlay(h, "d4-inlay", files))),
        ("d4-rotary", lambda: _run(h, "d4-rotary", lambda: spec_rotary(h, "d4-rotary", tmp))),
        ("d4-pattern", lambda: _run(h, "d4-pattern", lambda: spec_pattern(h, "d4-pattern", files))),
        ("d4-relief", lambda: _run(h, "d4-relief", lambda: spec_relief(h, "d4-relief", files))),
        ("d4-drawing", lambda: _run(h, "d4-drawing", lambda: spec_drawing(h, "d4-drawing"))),
        ("d4-keep-out", lambda: _run(h, "d4-keep-out", lambda: spec_keepout(h, "d4-keep-out", files))),
        ("d4-holes", lambda: _run(h, "d4-holes", lambda: spec_holes(h, "d4-holes", tmp))),
        ("d4-probe", lambda: _run(h, "d4-probe", lambda: spec_probe(h, "d4-probe", files))),
    )
