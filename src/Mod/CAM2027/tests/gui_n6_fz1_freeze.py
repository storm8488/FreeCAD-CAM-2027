# SPDX-License-Identifier: LGPL-2.1-or-later
"""[N6 FZ1] Pauses du fil de l'interface, comme le relevé à la souris de l'utilisateur : « OK » de la page
« Dimensions du brut » (barre ronde Ø50 × 200 sur l'axe A, projet vide), puis import de la carpe koï
(1 152 960 triangles) par Fichier > Importer : ouverture de la page (après la boîte de fichier), « Position > »,
puis « Importer » (surface 3D, processus F5).

Chaque pause de plus de ``FZ_MIN`` s (minuterie Qt de 10 ms) est relevée avec l'étape en cours ; pendant une pause
de plus de ``FZ_DUMP`` s, ``faulthandler`` écrit la pile du fil de l'interface (fichier ``FZ_STACKS``) : on voit ce
qui tourne. Lancement : ``on_side_screen.py`` avec ``SIDE_SCRIPT`` = ce fichier, ``MODDIR``, ``STL`` (copie)."""
import faulthandler
import os
import sys
import time
import traceback
import types

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

MOD = os.environ["MODDIR"]
sys.path.insert(0, MOD)
src_path = os.path.join(MOD, "tests", "gui_scenarios.py")
src = open(src_path, encoding="utf-8").read().split("\ntry:\n    main()")[0]
module = types.ModuleType("side_scen")
module.__file__ = src_path
sys.modules["side_scen"] = module
exec(compile(src, src_path, "exec"), module.__dict__)
G = module
STL = os.environ["STL"]
MIN = float(os.environ.get("FZ_MIN", "0.15"))
DUMP = float(os.environ.get("FZ_DUMP", "0.25"))
STACKS = os.environ.get("FZ_STACKS")
STAGE = ["-"]
GAPS = []  # (étape, durée s)


def chk(msg):
    FreeCAD.Console.PrintMessage("CHK %s\n" % msg)
    if os.environ.get("FZ_LOG"):
        with open(os.environ["FZ_LOG"], "a", encoding="utf-8") as fp:
            fp.write("CHK %s\n" % msg)


class Watch(object):
    """Minuterie de 10 ms : pauses relevées ; ``faulthandler`` réarmé à chaque tic (pile écrite seulement si le
    fil de l'interface ne revient pas avant ``DUMP``)."""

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
            chk("  pause %4.0f ms  stage %s" % (gap * 1000, STAGE[0]))
        self.last = now
        if self.fh is not None:
            faulthandler.dump_traceback_later(DUMP, repeat=True, file=self.fh)

    def stop(self):
        self.timer.stop()
        faulthandler.cancel_dump_traceback_later()


def stage(name, watch):
    STAGE[0] = name
    watch.mark("stage " + name)


def report(name, first):
    part = GAPS[first:]
    chk("%s: %d pauses > %.0f ms, longest %.0f ms, total %.0f ms" % (
        name, len(part), MIN * 1000, max([g for _s, g in part] or [0]) * 1000, sum(g for _s, g in part) * 1000))
    return len(GAPS)


def main():
    G.driver.install()
    FreeCADGui.activateWorkbench("CAM2027Workbench")
    G.pump(1.0)
    watch = Watch()
    # -- 1. « Dimensions du brut » : barre ronde Ø50 × 200 sur l'axe A, OK -------------------------------------
    t = {}

    def stock(page):
        if page.proj.machine.rotary.center_offset_mm is None:
            page.proj.machine.rotary.center_offset_mm = (0.0, 0.0)
        page.kind.setCurrentIndex(page.kind.findData("cylinder_x"))
        page.diameter.setValue(50.0)
        page.length.setValue(200.0)
        G.pump(0.3)
        stage("stock-ok", watch)
        t["stock0"] = time.perf_counter()
        return True

    G.driver.texts.append("Freeze")
    G.driver.handlers[G.tr("Stock dimensions")] = stock
    first = len(GAPS)
    G.run_command("stock", "CAM2027_NewProject")
    G.pump(0.5)
    stage("-", watch)
    first = report("stock OK", first)
    proj = G.project()
    chk("job %s stock %s" % (proj.has_job, proj.job.Stock.Shape.BoundBox if proj.has_job else None))
    # -- 2. import ------------------------------------------------------------------------------------------
    seen = {}

    def drive(page):
        seen["fit"] = (page.orientation, page.rotate_z, page.overflow_label.text())
        G.pump(0.5)
        nonlocal_first[0] = report("import: open page", nonlocal_first[0])
        stage("import-next", watch)
        page.primary_button.click()  # Position >
        G.pump(1.0)
        stage("-", watch)
        nonlocal_first[0] = report("import: Position >", nonlocal_first[0])
        stage("import-apply", watch)
        t0 = time.perf_counter()
        page.primary_button.click()  # Importer
        seen["import_s"] = time.perf_counter() - t0
        G.pump(1.0)
        stage("-", watch)
        return False  # déjà appliquée

    nonlocal_first = [len(GAPS)]
    G.driver.handlers[G.tr("Import a 3D model")] = drive
    G.driver.open_files.append(STL)
    stage("import-open", watch)
    G.run_command("import", "CAM2027_ImportModel")
    G.pump(0.5)
    stage("-", watch)
    report("import: Import click", nonlocal_first[0])
    watch.stop()
    proj = G.project()
    chk("fit at open %s" % (seen.get("fit"),))
    chk("import click %.1f s" % seen.get("import_s", -1))
    chk("models %s" % [(m.Label, len(m.Shape.Faces)) for m in proj.job.Model.Group])
    chk("messages %s" % [(k, t[:120]) for k, t in G.driver.take()])


try:
    main()
except Exception:
    chk("CRASH\n" + traceback.format_exc())
finally:
    for _name in list(FreeCAD.listDocuments()):  # sans « Enregistrer les modifications ? » à la fermeture
        try:
            FreeCAD.closeDocument(_name)
        except Exception:
            pass
    QtCore.QTimer.singleShot(500, lambda: QtWidgets.QApplication.instance().quit())
