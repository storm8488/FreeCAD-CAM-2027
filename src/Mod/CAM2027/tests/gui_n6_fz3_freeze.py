# SPDX-License-Identifier: LGPL-2.1-or-later
"""[N6 FZ3] Pauses du fil de l'interface relevées par Astra (C007, C010) : brut rond Ø50 x 200 sur l'axe A, carpe koï
importée (1 152 960 triangles, ajustée au brut), « Usinage rotatif » > « Ébauche 4 axes » avec la fraise conique,
puis, dans l'arbre, clic droit sur la fraise (ToolBit sous le contrôleur d'outil) > « Propriétés »
(``Std_Properties``).

Chaque pause de plus de ``FZ_MIN`` s (minuterie Qt de 10 ms) est relevée avec l'étape en cours ; pendant une pause
de plus de ``FZ_DUMP`` s, ``faulthandler`` écrit la pile du fil de l'interface (fichier ``FZ_STACKS``).
Lancement : ``on_side_screen.py`` avec ``SIDE_SCRIPT`` = ce fichier, ``MODDIR``, ``STL`` (copie), ``FZ_TMP``.
``FZ_SKIP_COMPUTE`` = 1 : opération créée sans calcul long (pas grossier, ``FC_STEPOVER`` / ``FC_SAMPLE``)."""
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
src_path = os.path.join(MOD, "tests", "gui_scenarios.py")
src = open(src_path, encoding="utf-8").read().split("\ntry:\n    main()")[0]
module = types.ModuleType("side_scen")
module.__file__ = src_path
sys.modules["side_scen"] = module
exec(compile(src, src_path, "exec"), module.__dict__)
G = module
STL = os.environ["STL"]
TMP = os.environ.get("FZ_TMP") or os.path.dirname(STL)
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
    """Minuterie de 10 ms : pauses relevées ; pile écrite si le fil de l'interface ne revient pas avant ``DUMP``."""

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
    if watch is not None:
        watch.mark("stage " + name)


def report(name, first):
    part = GAPS[first:]
    chk("%s: %d pauses > %.0f ms, longest %.0f ms, total %.0f ms" % (
        name, len(part), MIN * 1000, max([g for _s, g in part] or [0]) * 1000, sum(g for _s, g in part) * 1000))
    return len(GAPS)


class _Probe(QtCore.QObject):
    """Pendant le calcul : durée de chaque ``FreeCADGui.updateGui`` (rendu de main du calcul) et événements de
    dessin par classe de widget (la vue 3D redessinée à chaque rendu de main ?)."""

    def __init__(self):
        super(_Probe, self).__init__()
        self.slow, self.calls, self.paints = [], 0, {}
        self.real = FreeCADGui.updateGui

        def timed():
            t = time.perf_counter()
            try:
                return self.real()
            finally:
                dt = time.perf_counter() - t
                self.calls += 1
                if dt > 0.1:
                    self.slow.append(round(dt * 1000))

        FreeCADGui.updateGui = timed
        QtWidgets.QApplication.instance().installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Paint:
            name = obj.metaObject().className()
            self.paints[name] = self.paints.get(name, 0) + 1
        return False

    def stop(self):
        FreeCADGui.updateGui = self.real
        QtWidgets.QApplication.instance().removeEventFilter(self)
        chk("probe: updateGui %d calls, %d over 100 ms %s" % (self.calls, len(self.slow), self.slow[:60]))
        chk("probe: paints %s" % sorted(self.paints.items(), key=lambda kv: -kv[1])[:12])


def _tree_menu(doc_name, obj_name):
    """Menu contextuel de l'arbre ouvert sur ``obj_name`` (événement clavier, sans souris) : ``(texte, visible)`` des
    entrées « Propriétés » / « Mode avancé », menu refermé aussitôt."""
    tree = [w for w in FreeCADGui.getMainWindow().findChildren(QtWidgets.QWidget)
            if w.metaObject().className() == "Gui::TreeWidget"]
    if not tree:
        return "no tree"
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.Selection.addSelection(doc_name, obj_name)
    seen = []

    def look():
        menu = QtWidgets.QApplication.activePopupWidget()
        if menu is None:
            seen.append("no menu")
            return
        seen.extend((a.text(), a.isVisible()) for a in menu.actions()
                    if a.text() and ("ropri" in a.text() or "avanc" in a.text().lower()))
        menu.close()

    QtCore.QTimer.singleShot(400, look)
    event = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Keyboard, QtCore.QPoint(5, 5))
    QtWidgets.QApplication.sendEvent(tree[0], event)  # menu modal : refermé par ``look``
    G.pump(0.2)
    return seen


def _docks():
    mw = FreeCADGui.getMainWindow()
    out = {}
    for d in mw.findChildren(QtWidgets.QDockWidget):
        if d.objectName() in ("Model", "Property view", "CAM2027_Inspector", "Tasks"):
            out[d.objectName()] = d.isVisible()
    views = [w.isVisible() for w in mw.findChildren(QtWidgets.QWidget)
             if w.metaObject().className() == "Gui::PropertyView"]
    return out, views


def main():
    from tests import gui_scenarios_c4 as c4
    from tests import gui_scenarios_fc as fc
    from tests import gui_scenarios_n5f5 as f5
    from tests import gui_scenarios_n6r as n6r
    from tests import gui_scenarios_v4 as v4

    fc.G = v4.G = n6r.G = f5.G = G
    G.driver.install()
    FreeCADGui.activateWorkbench("CAM2027Workbench")
    G.pump(1.0)
    fc._user_library()
    f5.FIGURINE = STL  # carpe koï (copie) à la place de la figurine
    real = c4._machine_with_a
    try:
        c4._machine_with_a = lambda h: (real(h), v4._wrap400(h))
        proj = n6r._figurine_round("fz3", TMP, radius=25.0, length=200.0, fit=True)
    finally:
        c4._machine_with_a = real
    if proj is None:
        chk("no project")
        return
    tapered = fc._ensure_tapered(proj)
    chk("tool %s" % tapered.name)
    watch = Watch()

    def fill(dlg, seen):
        if os.environ.get("FC_STEPOVER"):
            dlg.stepover.setValue(float(os.environ["FC_STEPOVER"]))
            dlg.sample.setValue(float(os.environ["FC_SAMPLE"]))
        stage("compute", watch)

    probe = _Probe()
    first = len(GAPS)
    t0 = time.perf_counter()
    op, _seen = v4._rotary("fz3", proj, "rotary4_rough", tapered.name, fill)
    probe.stop()
    G.pump(0.5)
    stage("-", watch)
    chk("compute %.1f s" % (time.perf_counter() - t0))
    first = report("4-axis roughing", first)
    if op is None:
        chk("no operation")
        watch.stop()
        return
    from cam2027.project import operations

    chk("gui ticks %s" % (operations.GUI_STATS,))
    # -- C010 : clic droit sur la fraise > « Propriétés » -------------------------------------------------------
    tb = op.ToolController.Tool
    chk("toolbit %s %s" % (tb.Name, tb.Label))
    chk("docks before %s" % (_docks(),))
    FreeCADGui.Selection.clearSelection()
    FreeCADGui.Selection.addSelection(proj.doc.Name, tb.Name)
    G.pump(0.5)
    first = len(GAPS)
    stage("properties", watch)
    t0 = time.perf_counter()
    FreeCADGui.runCommand("Std_Properties")
    G.pump(1.0)
    stage("-", watch)
    chk("Std_Properties %.1f s" % (time.perf_counter() - t0 - 1.0))
    report("Std_Properties", first)
    chk("docks after %s" % (_docks(),))
    chk("dialogs %s" % [w.windowTitle() for w in QtWidgets.QApplication.topLevelWidgets()
                        if w.isVisible() and isinstance(w, QtWidgets.QDialog)])
    # -- C010, logiciel autonome : « Propriétés » du menu contextuel de l'arbre seulement en mode avancé ----------
    from cam2027.gui import standalone

    real_sa = standalone.is_standalone
    standalone.is_standalone = lambda: True
    try:
        for on in (False, True):
            standalone.apply_advanced_mode(on)
            G.pump(0.3)
            chk("tree menu, advanced mode %s: %s" % (on, _tree_menu(proj.doc.Name, tb.Name)))
        standalone.apply_advanced_mode(False)
    finally:
        standalone.is_standalone = real_sa
    chk("path commands %d, document modified %s" % (len(op.Path.Commands), FreeCADGui.getDocument(proj.doc.Name).Modified))
    idle = float(os.environ.get("FZ_IDLE", "0"))  # attente sans rien faire (récupération automatique de FreeCAD)
    if idle:
        first = len(GAPS)
        stage("idle", watch)
        G.pump(idle)
        stage("-", watch)
        report("idle %.0f s" % idle, first)
    watch.stop()
    chk("messages %s" % [(k, t[:160]) for k, t in G.driver.take()])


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
