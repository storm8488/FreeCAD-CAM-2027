# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI proof for N6-F2 (run by on_side_screen.py): the "Add operation" panel shows the 4-axis group first when the
job has an A axis, and a button opens the rotary dialog on the right strategy. Writes screenshots/gui_n6_f2.txt."""

import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
if MOD not in sys.path:
    sys.path.insert(0, MOD)
OUT = os.path.join(HERE, "screenshots")
os.makedirs(OUT, exist_ok=True)

import FreeCADGui
from PySide import QtCore
from cam2027 import i18n
from cam2027.gui import addop, shell
from tests.test_n6_post4 import project

evidence = []
proj = None


def finish(error=None):
    if error:
        evidence.append(error)
    with open(os.path.join(OUT, "gui_n6_f2.txt"), "w", encoding="utf-8") as fp:
        fp.write("\n".join(evidence) + "\n" + ("FAILED" if error else "OK") + "\n")
    FreeCADGui.getMainWindow().close()


def second():
    try:
        page = shell.inspector().current_page() if hasattr(shell.inspector(), "current_page") else None
        evidence.append("page after click: %s" % type(page).__name__)
        FreeCADGui.getMainWindow().grab().save(os.path.join(OUT, "f2-rotary-dialog.png"))
        dlg = None
        for w in shell.inspector().findChildren(__import__("PySide.QtWidgets", fromlist=["QComboBox"]).QComboBox):
            if w.currentText() == "Ébauche 4 axes":
                dlg = w
        assert dlg is not None, "rotary dialog strategy combo not found on 'Ébauche 4 axes'"
        evidence.append("rotary dialog opened with strategy: %s" % dlg.currentText())
        finish()
    except Exception:
        finish(traceback.format_exc())


def first():
    try:
        i18n.set_language("fr")
        FreeCADGui.activateWorkbench("CAM2027Workbench")
        global proj
        proj, _src = project("F2 GUI")
        addop.open_page(proj)
        QtCore.QTimer.singleShot(1500, shot)
    except Exception:
        finish(traceback.format_exc())


def shot():
    try:
        page = shell.inspector().findChild(addop.AddOperationPage)
        assert page is not None and page.four_axis_group is not None
        evidence.append("4-axis buttons: " + ", ".join(b.text() for b in page.four_axis_buttons.values()))
        evidence.append("first family button: " + list(page.family_buttons.values())[0].text())
        vp = page.scroll_area.viewport()
        for b in list(page.four_axis_buttons.values()) + list(page.family_buttons.values()):
            right = b.mapTo(vp, QtCore.QPoint(b.width(), 0)).x()
            assert right <= vp.width(), "clipped: %s (%d > %d)" % (b.text(), right, vp.width())
        evidence.append("no button clipped (viewport %d px): %s" % (vp.width(), "; ".join(
            b.text() for b in list(page.four_axis_buttons.values()) + list(page.family_buttons.values()))))
        FreeCADGui.getMainWindow().grab().save(os.path.join(OUT, "f2-add-operation.png"))
        page.four_axis_buttons["rotary4_rough"].click()
        QtCore.QTimer.singleShot(1500, second)
    except Exception:
        finish(traceback.format_exc())


QtCore.QTimer.singleShot(1500, first)
