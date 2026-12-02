# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI proof for N6-H4 (run by on_side_screen.py): Astra M2, tray then sign.svg. The drawing lands on the stock, the
"Add operation" page follows a selection made after it opened (real FreeCAD selection events), one clicked edge of
the rectangle engraves the whole rectangle, and the navigator shows the V-bit by its angle. Writes gui_n6_h4.txt
and screenshots to H4_GUI_OUT (default: tests/screenshots)."""

import os
import shutil
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
for p in (MOD, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)
OUT = os.environ.get("H4_GUI_OUT") or os.path.join(HERE, "screenshots")
os.makedirs(OUT, exist_ok=True)

import FreeCAD
import FreeCADGui
from PySide import QtCore
from cam2027 import i18n
from cam2027.gui import addop, shell, state
from cam2027.project import jobsetup
from test_n6_fz5 import SIGN, _s3_project

evidence = []
ctx = {}


def finish(error=None):
    if error:
        evidence.append(error)
    with open(os.path.join(OUT, "gui_n6_h4.txt"), "w", encoding="utf-8") as fp:
        fp.write("\n".join(evidence) + "\n" + ("FAILED" if error else "OK") + "\n")
    QtCore.QTimer.singleShot(500, FreeCADGui.getMainWindow().close)


def step(fn):
    def run():
        try:
            fn()
        except Exception:
            finish(traceback.format_exc())
    return run


@step
def first():
    i18n.set_language("fr")
    FreeCADGui.activateWorkbench("CAM2027Workbench")
    tmp = tempfile.mkdtemp(prefix="h4gui-")
    proj, lib, _tray = _s3_project(tmp)
    state.set_library(lib)
    FreeCADGui.ActiveDocument = FreeCADGui.getDocument(proj.doc.Name)
    svg = os.path.join(tmp, "sign.svg")
    with open(svg, "w", encoding="utf-8") as fp:
        fp.write(SIGN)
    res = proj.import_model(svg)
    lines = jobsetup.place_drawing(proj, res)
    evidence.append("import message: " + " | ".join(lines))
    sb = proj.stock_bounds()
    for o in res.objects:
        bb = o.Shape.BoundBox
        evidence.append("%s: X %.1f..%.1f Y %.1f..%.1f Z %.1f (stock X %.1f..%.1f Y %.1f..%.1f top %.1f)" % (
            o.Label, bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMax, sb["xmin"], sb["xmax"], sb["ymin"], sb["ymax"], sb["zmax"]))
    ctx.update(proj=proj, shapes={o.Label: o for o in res.objects}, tmp=tmp)
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    addop.open_page(proj)
    QtCore.QTimer.singleShot(1000, opened)


@step
def opened():
    page = shell.inspector().findChild(addop.AddOperationPage)
    assert page is not None
    assert page.select_strategy("engrave")
    ctx["page"] = page
    evidence.append("engraving, nothing selected: %s | Create enabled: %s" % (page.sel_label.text(), page.primary_button.isEnabled()))
    FreeCADGui.getMainWindow().grab().save(os.path.join(OUT, "h4-1-nothing-selected.png"))
    # C100 : la vraie sélection FreeCAD, faite après l'ouverture de la page (arête du rectangle, comme le clic du testeur)
    FreeCADGui.Selection.addSelection(ctx["proj"].doc.Name, ctx["shapes"]["Rectangle"].Name, "Edge2")
    QtCore.QTimer.singleShot(800, selected)


@step
def selected():
    page = ctx["page"]
    text = page.sel_label.text()
    evidence.append("after selecting Rectangle Edge2 in FreeCAD: " + text)
    assert "Rectangle" in text and "Edge2" in text, text
    FreeCADGui.getMainWindow().grab().save(os.path.join(OUT, "h4-2-edge-selected.png"))
    page.primary_button.click()
    QtCore.QTimer.singleShot(2500, created)


@step
def created():
    proj = ctx["proj"]
    ops = [proj.doc.getObject(n) for n in proj.registry]
    assert len(ops) == 1, ops
    op = ops[0]
    evidence.append("operation %s: base %s, state %s" % (op.Label, [(o.Label, list(s)) for o, s in op.Base], proj.operation_state(op)))
    assert sorted(op.Base[0][1]) == ["Edge1", "Edge2", "Edge3", "Edge4"]
    nav = shell.navigator()
    nav.refresh()
    from cam2027.gui.qt import QtWidgets

    cells = [w.text() for w in nav.findChildren(QtWidgets.QLabel) if "T" in w.text() and ("V60" in w.text() or "Ø" in w.text())]
    items = []
    for tree in nav.findChildren(QtWidgets.QTreeWidget) + nav.findChildren(QtWidgets.QTableWidget):
        if isinstance(tree, QtWidgets.QTreeWidget):
            for i in range(tree.topLevelItemCount()):
                it = tree.topLevelItem(i)
                items.append(" / ".join(it.text(c) for c in range(tree.columnCount())))
    evidence.append("navigator rows: %s %s" % (items, cells))
    FreeCADGui.getMainWindow().grab().save(os.path.join(OUT, "h4-3-engraving.png"))
    finish()


QtCore.QTimer.singleShot(1500, first)
