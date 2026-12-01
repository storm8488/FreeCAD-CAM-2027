# SPDX-License-Identifier: LGPL-2.1-or-later
"""Run in a separate FreeCAD 1.1.4 GUI process with an isolated user profile.

Writes screenshots/gui_n6_e7.txt and e7-automatic-relief.png, then closes only
this test process. No CNC connection is made.
"""

import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
if MOD not in sys.path:
    sys.path.insert(0, MOD)
OUT = os.path.join(HERE, "screenshots")
os.makedirs(OUT, exist_ok=True)

import FreeCAD
import FreeCADGui
import Part
from PySide import QtCore
from cam2027 import i18n
from cam2027.gui import shell
from cam2027.project import autorecompute, rotary
from tests.test_n6_post4 import project, operation

proj = None
evidence = []


def finish(error=None):
    if error:
        evidence.append(error)
    with open(os.path.join(OUT, "gui_n6_e7.txt"), "w", encoding="utf-8") as fp:
        fp.write("\n".join(evidence) + "\n" + ("FAILED" if error else "OK") + "\n")
    autorecompute.uninstall()
    if proj is not None:
        proj.close()
    FreeCADGui.getMainWindow().close()


def verify():
    global changed
    try:
        assert not rotary.is_stale4(proj, proj.registry[op.Name])
        assert list(op.Gcode) != before
        evidence.append("GUI event loop: stale relief recalculated, toolpath changed")
        changed = list(op.Gcode)
        proj.doc.undo()
        QtCore.QTimer.singleShot(2000, verify_undo)
    except Exception:
        finish(traceback.format_exc())


def verify_undo():
    try:
        assert abs(proj.job.Model.Group[0].Shape.Volume - original_volume) < 1e-6
        assert list(op.Gcode) == before
        assert not rotary.is_stale4(proj, proj.registry[op.Name])
        evidence.append("Undo restored both the model clone and its toolpath")
        proj.doc.redo()
        QtCore.QTimer.singleShot(2000, verify_redo)
    except Exception:
        finish(traceback.format_exc())


def verify_redo():
    try:
        assert list(op.Gcode) == changed
        assert not rotary.is_stale4(proj, proj.registry[op.Name])
        evidence.append("Redo restored both the model clone and its toolpath")
        result = proj.export_gcode(os.path.join(OUT, "e7-fresh.nc"))
        assert result["gcode"]
        assert not rotary.export_issues(proj)
        evidence.append("Fresh path exported successfully")
        shell.show_space("machine")
        shell.navigator().refresh()
        shell.navigator().resize(360, 800)
        shell.navigator().grab().save(os.path.join(OUT, "e7-automatic-relief.png"))
        finish()
    except Exception:
        finish(traceback.format_exc())


def run():
    global proj, op, before, original_volume
    try:
        i18n.set_language("fr")
        FreeCADGui.activateWorkbench("CAM2027Workbench")
        assert autorecompute._observer is not None  # Installed by the actual workbench.
        assert autorecompute.enabled()
        proj, source = project("E7 GUI")
        op = operation(proj, "rotary4_finish")
        before = list(op.Gcode)
        original_volume = source.Shape.Volume
        nav = shell.navigator()
        nav.auto_rotary.click()
        assert not autorecompute.enabled()
        proj.doc.UndoMode = 1
        proj.doc.openTransaction("Edit relief before deferred recalculation")
        source.Shape = source.Shape.cut(Part.makeBox(8., 10., 4., FreeCAD.Vector(2., -5., 5.)))
        proj.doc.commitTransaction()
        proj.doc.recompute()
        assert proj.operation_state(op) == "stale"
        evidence.append("Actual navigator checkbox disables automatic refresh")
        nav.auto_rotary.click()
        assert autorecompute.enabled()
        QtCore.QTimer.singleShot(2000, verify)
    except Exception:
        finish(traceback.format_exc())


QtCore.QTimer.singleShot(1500, run)
