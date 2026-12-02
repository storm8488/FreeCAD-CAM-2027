# SPDX-License-Identifier: LGPL-2.1-or-later
"""[N6 V1] Pauses du fil de l'interface pendant la finition 3D rotative de la figurine (constat C137, scénario
``r-rotary-figurine`` : 3,1 s puis 4,3 s dans ``generate``) : figurine importée dans le brut rond R40 x 144, axe A,
« Usinage rotatif » > finition 3D rotative, fraise boule 6 mm (``gui_scenarios_n6r.measure``).

Chaque pause de plus de ``FZ_MIN`` s (minuterie Qt de 10 ms) est relevée avec l'étape en cours ; pendant une pause
de plus de ``FZ_DUMP`` s, ``faulthandler`` écrit la pile du fil de l'interface (fichier ``FZ_STACKS``).
Lancement : ``on_screen2.py`` avec ``SIDE_SCRIPT`` = ce fichier, ``MODDIR``, ``STL`` (copie), ``FZ_TMP``."""
import os
import sys
import time
import traceback
import types

import FreeCAD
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
# minuterie, piles, relevé des pauses : ceux de ``gui_n6_fz3_freeze`` (sans son ``main``)
fz3 = types.ModuleType("side_fz3")
_fz3_path = os.path.join(MOD, "tests", "gui_n6_fz3_freeze.py")
_fz3_src = open(_fz3_path, encoding="utf-8").read().split("\ndef main():")[0]
_fz3_src = _fz3_src.split("\nsrc_path = ")[0] + "\nMIN = " + _fz3_src.split("\nMIN = ", 1)[1]  # sans son banc
exec(compile(_fz3_src, _fz3_path, "exec"), fz3.__dict__)
fz3.G = G
STL = os.environ["STL"]
TMP = os.environ.get("FZ_TMP") or os.path.dirname(STL)


def main():
    import FreeCADGui

    from tests import gui_scenarios_n5f5 as f5
    from tests import gui_scenarios_n6r as n6r

    n6r.G = f5.G = G
    G.driver.install()
    FreeCADGui.activateWorkbench("CAM2027Workbench")
    G.pump(1.0)
    f5.FIGURINE = STL
    proj = n6r._figurine_round("v1", TMP)
    if proj is None:
        fz3.chk("no project")
        return
    watch = fz3.Watch()
    real_note = f5.note

    def note(text):  # étapes de ``_Stages`` (> 1 s) aussi dans le fichier des piles
        watch.mark(text)
        return real_note(text)

    f5.note = note
    first = len(fz3.GAPS)
    fz3.stage("compute", watch)
    t0 = time.perf_counter()
    seen = n6r.measure("v1", proj)
    fz3.stage("-", watch)
    fz3.chk("compute %.1f s, stages %s" % (time.perf_counter() - t0, seen.get("stages")))
    fz3.chk("pauses %s" % (seen.get("pauses"),))
    fz3.report("rotary 3D finishing", first)
    ops = [o for o in proj.operations()]
    fz3.chk("operations %s" % [(o.Label, len(getattr(o, "Gcode", []) or [])) for o in ops])
    watch.stop()
    fz3.chk("messages %s" % [(k, t[:160]) for k, t in G.driver.take()])


try:
    main()
except Exception:
    fz3.chk("CRASH\n" + traceback.format_exc())
finally:
    for _name in list(FreeCAD.listDocuments()):  # sans « Enregistrer les modifications ? » à la fermeture
        try:
            FreeCAD.closeDocument(_name)
        except Exception:
            pass
    QtCore.QTimer.singleShot(500, lambda: QtWidgets.QApplication.instance().quit())
