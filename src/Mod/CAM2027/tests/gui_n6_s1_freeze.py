# SPDX-License-Identifier: LGPL-2.1-or-later
"""[S1 C133] Gel à l'import de la carpe koï, étape « position dans le brut », brut rond Ø49 × 200 : « Importer »
cliqué pendant le calcul du rouge des dépassements (qui rend la main à l'interface sans fenêtre modale, N6 FZ1).

Le clic (événements souris postés sur le bouton « Importer ») est posté au début de ce calcul : il est livré par
son premier rendu de main, comme le clic de l'utilisateur. Pauses du fil de l'interface relevées par une minuterie
Qt de 10 ms, par étape (attente des processus de la surface F5 à part) ; piles ``faulthandler`` pendant une pause de
plus de ``FZ_DUMP`` s. Lancement : ``on_side_screen.py`` avec ``SIDE_SCRIPT`` = ce fichier, ``MODDIR``, ``STL``
(copie), ``FZ_LOG``, ``FZ_STACKS``."""
import faulthandler
import os
import sys
import time
import traceback
import types

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

MOD = os.environ["MODDIR"]
sys.path.insert(0, MOD)
src_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gui_scenarios.py")
if not os.path.isfile(src_path):
    src_path = os.path.join(MOD, "tests", "gui_scenarios.py")
src = open(src_path, encoding="utf-8").read().split("\ntry:\n    main()")[0]
module = types.ModuleType("side_scen")
module.__file__ = src_path
sys.modules["side_scen"] = module
exec(compile(src, src_path, "exec"), module.__dict__)
G = module
STL = os.environ["STL"]
MIN = float(os.environ.get("FZ_MIN", "0.15"))
DUMP = float(os.environ.get("FZ_DUMP", "2.0"))
STACKS = os.environ.get("FZ_STACKS")
STAGE = ["-"]
GAPS = []  # (étape, durée s)


def chk(msg):
    FreeCAD.Console.PrintMessage("CHK %s\n" % msg)
    if os.environ.get("FZ_LOG"):
        with open(os.environ["FZ_LOG"], "a", encoding="utf-8") as fp:
            fp.write("%s CHK %s\n" % (time.strftime("%H:%M:%S"), msg))


class Watch(object):
    def __init__(self):
        self.fh = open(STACKS, "w") if STACKS else None
        self.last = time.perf_counter()
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.tick)
        self.timer.start(10)

    def mark(self, text):
        if self.fh is not None:
            self.fh.write("\n=== %.3f %s\n" % (time.perf_counter(), text))
            self.fh.flush()

    def tick(self):
        now = time.perf_counter()
        gap = now - self.last
        if gap > MIN:
            GAPS.append((STAGE[0], gap))
            self.mark("gap %.0f ms in stage %s" % (gap * 1000, STAGE[0]))
            chk("  pause %5.0f ms  stage %s" % (gap * 1000, STAGE[0]))
        self.last = now
        if self.fh is not None:
            faulthandler.dump_traceback_later(DUMP, repeat=True, file=self.fh)

    def stop(self):
        self.timer.stop()
        faulthandler.cancel_dump_traceback_later()


def report(name, stages=None):
    part = [(s, g) for s, g in GAPS if stages is None or s in stages]
    chk("%s: %d pauses > %.0f ms, longest %.0f ms, total %.0f ms" % (
        name, len(part), MIN * 1000, max([g for _s, g in part] or [0]) * 1000, sum(g for _s, g in part) * 1000))


def post_click(button):
    """Clic de souris posté (livré par le prochain traitement des événements)."""
    pos = QtCore.QPointF(button.width() / 2.0, button.height() / 2.0)
    glob = QtCore.QPointF(button.mapToGlobal(pos.toPoint()))
    for kind in (QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseButtonRelease):
        try:
            ev = QtGui.QMouseEvent(kind, pos, glob, QtCore.Qt.LeftButton,
                                   QtCore.Qt.LeftButton if kind == QtCore.QEvent.MouseButtonPress else QtCore.Qt.NoButton,
                                   QtCore.Qt.NoModifier)
        except TypeError:
            ev = QtGui.QMouseEvent(kind, pos, QtCore.Qt.LeftButton, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
        QtWidgets.QApplication.postEvent(button, ev)


def main():
    from cam2027.project import modelplace, operations, parallel_surface

    G.driver.install()
    FreeCADGui.activateWorkbench("CAM2027Workbench")
    G.pump(1.0)
    watch = Watch()

    def stock(page):
        if page.proj.machine.rotary.center_offset_mm is None:
            page.proj.machine.rotary.center_offset_mm = (0.0, 0.0)
        page.kind.setCurrentIndex(page.kind.findData("cylinder_x"))
        page.diameter.setValue(49.0)
        page.length.setValue(200.0)
        G.pump(0.3)
        return True

    G.driver.texts.append("FreezeS1")
    G.driver.handlers[G.tr("Stock dimensions")] = stock
    G.run_command("stock", "CAM2027_NewProject")
    G.pump(0.5)
    proj = G.project()
    chk("job %s stock %s" % (proj.has_job, proj.job.Stock.Shape.BoundBox if proj.has_job else None))

    seen = {"overflows": 0}
    real_round = modelplace.overflow_mesh_round
    real_surface = parallel_surface.surface

    real_box = modelplace.overflow_mesh

    def armed():
        seen["overflows"] += 1
        if seen.get("arm") and not seen.get("clicked"):
            seen["clicked"] = time.perf_counter()
            post_click(seen["button"])  # « Importer » cliqué pendant le calcul du rouge
            chk("click posted during the overflow computation (GuiTicker depth %d)" % operations.GuiTicker._depth)

    def overflow_round(*a, **k):
        armed()
        return real_round(*a, **k)

    def overflow_box(*a, **k):
        armed()
        return real_box(*a, **k)

    modelplace.overflow_mesh = overflow_box

    def surface(*a, **k):
        STAGE[0] = "surface-wait"
        watch.mark("surface start")
        seen["inside_at_surface"] = operations._PUMP["inside"] if hasattr(operations, "_PUMP") else \
            operations.keep_gui_alive.__defaults__[0]["inside"]
        t0 = time.perf_counter()
        try:
            return real_surface(*a, **k)
        finally:
            seen["surface_s"] = time.perf_counter() - t0
            STAGE[0] = "import-rest"

    modelplace.overflow_mesh_round = overflow_round
    parallel_surface.surface = surface

    def drive(page):
        G.pump(0.5)
        STAGE[0] = "position"
        page.primary_button.click()  # Position >
        G.pump(2.0)  # premier rouge des dépassements calculé
        seen["button"] = page.primary_button
        seen["arm"] = True
        STAGE[0] = "import-apply"
        t0 = time.perf_counter()
        page._over_timer.start()  # nouveau calcul du rouge (pose changée) ; le clic arrive pendant
        end = time.time() + 600
        while not page.is_done() and time.time() < end:
            G.pump(0.2)
        seen["import_s"] = time.perf_counter() - t0
        STAGE[0] = "-"
        G.pump(1.0)
        return False  # déjà appliquée

    G.driver.handlers[G.tr("Import a 3D model")] = drive
    G.driver.open_files.append(STL)
    STAGE[0] = "import-open"
    G.run_command("import", "CAM2027_ImportModel")
    G.pump(0.5)
    watch.stop()
    modelplace.overflow_mesh_round = real_round
    modelplace.overflow_mesh = real_box
    parallel_surface.surface = real_surface
    proj = G.project()
    chk("overflow computations %d, click posted %s" % (seen["overflows"], "clicked" in seen))
    chk("keep_gui_alive guard at the surface wait (True = nested, silenced): %s" % seen.get("inside_at_surface"))
    chk("surface wait %.1f s, import %.1f s" % (seen.get("surface_s", -1), seen.get("import_s", -1)))
    report("import-open", {"import-open"})
    report("position", {"position"})
    report("SURFACE WAIT", {"surface-wait"})
    report("import before/after the wait", {"import-apply", "import-rest"})
    chk("END OF IMPORT (below: the scenario's own face count, a long call, not part of the import)")
    chk("models %s" % [(m.Label, len(m.Shape.Faces)) for m in proj.job.Model.Group])
    chk("messages %s" % [(k, t[:120]) for k, t in G.driver.take()])


try:
    main()
except Exception:
    chk("CRASH\n" + traceback.format_exc())
finally:
    for _name in list(FreeCAD.listDocuments()):
        try:
            FreeCAD.closeDocument(_name)
        except Exception:
            pass
    QtCore.QTimer.singleShot(500, lambda: QtWidgets.QApplication.instance().quit())
