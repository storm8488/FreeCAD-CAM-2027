# SPDX-License-Identifier: LGPL-2.1-or-later
"""[S5] Calcul imbriqué, vraie interface FreeCAD : pendant un long recalcul 4 axes (finition, processus de calcul,
fenêtre « Calcul des parcours » du recalcul automatique E7), on modifie le relief puis on lance « Calculer » du
navigateur (``navigator._compute``, comme son bouton) depuis des minuteries Qt, livrées par les rendus de main de
l'attente des processus. Attendu : aucun second calcul dans le premier, « Calculer » refusé avec un message clair,
pas de plantage ; après la fin, le recalcul automatique reprend le relief modifié une fois.

Lancement : ``FreeCAD.exe -M <module> <ce fichier>`` (profil isolé ``FREECAD_USER_HOME``), journal ``S5_LOG``,
capture ``S5_PNG``. Fenêtres tenues sur l'écran 2 (``S5_SCREEN`` = x,y,l,h)."""
import os
import sys
import time
import traceback

import FreeCAD
import FreeCADGui
import Part
from PySide import QtCore, QtWidgets

MOD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, MOD)
LOG = os.environ.get("S5_LOG")
PNG = os.environ.get("S5_PNG")
SCREEN = [int(v) for v in os.environ.get("S5_SCREEN", "-1410,-1080,2560,1080").split(",")]


def chk(msg):
    line = "%s CHK %s" % (time.strftime("%H:%M:%S"), msg)
    FreeCAD.Console.PrintMessage(line + "\n")
    if LOG:
        with open(LOG, "a", encoding="utf-8") as fp:
            fp.write(line + "\n")


def keep_on_screen():
    x, y, w, h = SCREEN
    for win in QtWidgets.QApplication.topLevelWidgets():
        if not win.isVisible():
            continue
        g = win.frameGeometry()
        if not (x <= g.x() < x + w and y <= g.y() < y + h):
            if win.isMaximized() or win.isFullScreen():
                win.showNormal()
            win.move(x + max(0, (w - min(g.width(), w)) // 2), y + 40)


_screen_timer = QtCore.QTimer()
_screen_timer.timeout.connect(keep_on_screen)
_screen_timer.start(100)

STATE = {"depth": 0, "max_depth": 0, "events": [], "refusals": [], "errors": []}


def main():
    from cam2027.project import autorecompute, operations, parallel_rotary, rotary, workers
    from cam2027.gui import navigator
    from tests.test_n6_post4 import project

    os.environ["CAM2027_PARALLEL_ROTARY"] = "1"
    generate = rotary.generate

    def counted(*args, **kw):
        STATE["depth"] += 1
        STATE["max_depth"] = max(STATE["max_depth"], STATE["depth"])
        chk("rotary.generate start, depth %d" % STATE["depth"])
        if STATE.get("armed") and STATE["depth"] == 1:  # long recalcul E7 lancé : événements livrés pendant lui
            STATE["armed"] = False
            QtCore.QTimer.singleShot(1500, STATE["edit_event"])
            QtCore.QTimer.singleShot(3000, STATE["click_event"])
        try:
            return generate(*args, **kw)
        finally:
            STATE["depth"] -= 1
            chk("rotary.generate end, depth %d" % STATE["depth"])

    rotary.generate = counted
    proj, source = project("S5 nested GUI")
    tool = proj.library.search("6 mm ball end mill")[0]
    op = rotary.add_operation(proj, "rotary4_finish", "rotary4_finish", proj.library.assemblies_for_tool(tool.id)[0].id,
                              tool.presets[0].id, params={"stepover": 0.1, "sample": 0.1, "tilt": False})[0]
    chk("operation created: %s, state %s" % (op.Label, proj.operation_state(op)))
    STATE["max_depth"] = 0
    observer = autorecompute.install()
    computing = getattr(operations, "computing", lambda: None)  # absent avant S5 (passage de comparaison)

    def edit(dx):
        source.Shape = source.Shape.cut(Part.makeBox(4., 10., 3., FreeCAD.Vector(dx, -5., 6.)))
        proj.doc.recompute()

    def during_edit():
        STATE["events"].append(("edit", STATE["depth"], computing()))
        chk("relief edited DURING the computation (depth %d, computing %s, progress dialog %s)"
            % (STATE["depth"], computing(), bool(QtWidgets.QApplication.activeModalWidget())))
        edit(4.)

    def during_compute_click():
        STATE["events"].append(("compute", STATE["depth"], computing()))
        chk("Calculer requested DURING the computation (depth %d)" % STATE["depth"])
        try:
            del getattr(navigator, "_REFUSAL", [])[:]
            navigator._compute(proj)
            boxes = [b.text() for b in getattr(navigator, "_REFUSAL", []) if b.isVisible()]
            if boxes:  # refus montré dans une fenêtre non modale
                STATE["refusals"].append(boxes[0])
                chk("Calculer: refused, message window shown: %s" % boxes[0])
            else:
                chk("Calculer: ran (nested)")
        except Exception as exc:
            STATE["refusals"].append(str(exc))
            chk("Calculer: refused: %s" % exc)
        if PNG:
            try:
                x, y, w, h = SCREEN
                QtWidgets.QApplication.primaryScreen().grabWindow(0, x, y, w, h).save(PNG)
            except Exception as exc:
                chk("screenshot failed: %s" % exc)

    t0 = time.time()
    edit(-2.)  # premier changement : le recalcul automatique lance le long calcul (fenêtre de progression)
    chk("relief edited: E7 pending %s" % sorted(observer.pending))
    STATE.update(armed=True, edit_event=during_edit, click_event=during_compute_click)

    def finish():
        if STATE["depth"] or computing() or observer.running or time.time() - t0 < 6:
            QtCore.QTimer.singleShot(500, finish)
            return
        if observer.pending and time.time() - t0 < 600:  # relief modifié pendant le calcul : repassé après
            QtCore.QTimer.singleShot(500, finish)
            return
        stale = rotary.is_stale4(proj, proj.registry[op.Name])
        chk("events delivered during the computation: %s" % STATE["events"])
        chk("max nesting of rotary.generate: %d" % STATE["max_depth"])
        chk("refusals: %s" % STATE["refusals"])
        chk("final state %s, stale %s, workers alive %d, elapsed %.1f s"
            % (proj.operation_state(op), stale, len(workers.live()), time.time() - t0))
        ok = (STATE["max_depth"] == 1 and len(STATE["refusals"]) == 1 and not stale
              and proj.operation_state(op) in ("computed", "warning") and not workers.live()
              and all(e[2] for e in STATE["events"]))
        chk("RESULT %s" % ("OK" if ok else "FAIL"))
        QtCore.QTimer.singleShot(500, lambda: os._exit(0 if ok else 1))

    QtCore.QTimer.singleShot(1000, finish)


def _start():
    try:
        main()
    except Exception:
        chk("ERROR %s" % traceback.format_exc())
        os._exit(2)


QtCore.QTimer.singleShot(500, _start)
