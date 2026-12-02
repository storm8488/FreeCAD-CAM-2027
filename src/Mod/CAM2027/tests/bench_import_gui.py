# SPDX-License-Identifier: LGPL-2.1-or-later
"""Opt-in F5 GUI check: exact STL placement, Position button, Import button.

Run on the side screen with the shared GUI/heavy locks held. FRAIZ_IMPORT_MODEL
selects the STL; FRAIZ_IMPORT_GUI_OUT selects a private output directory.
Only this test's own document and application are closed. No machining is run.
"""
import json
import os
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets
from tests import no_throttle

OUT = Path(os.environ.get("FRAIZ_IMPORT_GUI_OUT", "f5-gui"))
OUT.mkdir(parents=True, exist_ok=True)
result = {"pid": os.getpid(), "version": FreeCAD.Version(), "stages": {}, "warnings": []}


def save():
    (OUT / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


def measure(name, fn):
    started = time.perf_counter()
    value = fn()
    result["stages"][name] = time.perf_counter() - started
    save()
    return value


def main():
    no_throttle.disable()
    proj = None
    try:
        assert FreeCAD.Version()[:3] == ["1", "1", "4"]
        mw = FreeCADGui.getMainWindow()
        mw.move(-1820, 40)
        mw.resize(1500, 950)
        mw.showNormal()
        FreeCADGui.activateWorkbench("CAM2027Workbench")
        from cam2027.project.project import Project
        from cam2027.project import modelplace, importers, sim
        from cam2027.tools.library import starter_library
        from cam2027.gui import importpage, shell, commands
        from cam2027 import i18n
        i18n.set_language("fr")

        # Record informational messages; do not leave modal boxes waiting for a user.
        commands._info = lambda text: result["warnings"].append(str(text))
        commands._warn = lambda text: result.setdefault("errors", []).append(str(text))
        proj = Project.create("F5ImportGUI", starter_library())
        proj.create_job([], stock={"kind": "box", "length": 300., "width": 50., "height": 50.,
                                   "origin": [0., -25., -25.]})
        source = os.environ.get("FRAIZ_IMPORT_MODEL", r"C:\Users\damou\Documents\Carpes_Koi_V3_D29_L200.stl")
        box, mesh = measure("read", lambda: modelplace.read_source(source))
        original_bounds = str(mesh.BoundBox)
        original_facets = mesh.CountFacets
        shell.show_space("prepare")
        page = measure("preview_page", lambda: importpage.ImportPage(proj, source, box, mesh))
        shell.inspector().show_page(page)
        assert page.preview_shown(), "No visible preview"
        # Lay the 200 mm model along X, with its top at the top of the test stock.
        page.orient_buttons["left"].click()
        QtWidgets.QApplication.processEvents()
        measure("position_button", page.primary_button.click)
        assert page.step == 1
        measure("overflow_preview", page._update_overflow)
        FreeCADGui.activeDocument().activeView().viewAxonometric()
        FreeCADGui.activeDocument().activeView().fitAll()
        QtWidgets.QApplication.processEvents()
        mw.grab().save(str(OUT / "position.png"))
        stock = str(proj.job.Stock.Shape.BoundBox)
        measure("import_button", page.primary_button.click)
        assert not result.get("errors"), result.get("errors")
        assert not importpage.active_previews(), "Import preview leaked"
        models = proj.surface_models()
        assert len(models) == 1, len(models)
        shape = models[0].Shape
        assert shape.countElement("Face") == original_facets
        assert str(mesh.BoundBox) == original_bounds and mesh.CountFacets == original_facets
        assert str(proj.job.Stock.Shape.BoundBox) == stock
        # The downstream calculation still obtains all original facets from the imported surface.
        topology = measure("calculation_source", lambda: sim._mesh_source(shape))
        assert topology is not None and len(topology[1]) == original_facets
        result["faces"] = shape.countElement("Face")
        result["area"] = shape.Area
        result["bounds"] = str(shape.BoundBox)
        result["passed"] = True
        QtWidgets.QApplication.processEvents()
        FreeCADGui.activeDocument().activeView().fitAll()
        mw.grab().save(str(OUT / "imported.png"))
        save()
    except BaseException:
        result["passed"] = False
        result["error"] = traceback.format_exc()
        save()
    finally:
        if proj is not None:
            proj.close()
        QtCore.QTimer.singleShot(500, QtWidgets.QApplication.instance().quit)


QtCore.QTimer.singleShot(1500, main)
