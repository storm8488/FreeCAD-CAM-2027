# SPDX-License-Identifier: LGPL-2.1-or-later
"""[S5] Calcul imbriqué : pendant l'attente des processus d'une finition 4 axes (``workers.wait``), chaque rendu de
main à l'interface (``operations.keep_gui_alive`` -> ``FreeCADGui.updateGui``) traite les événements en attente. Un de
ces événements (minuterie du recalcul automatique E7, clic sur « Calculer ») pouvait lancer un SECOND calcul rotatif
DANS le premier : même avancement (``progress``), mêmes processus (``workers.stop_all`` d'un nouveau calcul tue ceux du
calcul extérieur), mêmes mémoires de ``rotary``. Constaté par la session GPU (IndexError dans ``rotary._refine``).

Règle : jamais de calcul imbriqué. Le recalcul automatique attend la fin du calcul en cours (puis repasse) ; une
demande de calcul livrée pendant un rendu de main est refusée avec un message clair. Un calcul appelé directement par
un autre (contrôle matière -> ``Project.compute``, recalcul automatique -> ``_generate_wrap``) reste permis.

Ici, sans interface : ``FreeCADGui.updateGui`` simulé ; le premier rendu de main de l'attente livre « l'événement »."""

import os
import sys
import types
import unittest
import unittest.mock

import FreeCAD
import Part

from tests.test_n6_post4 import project, operation
from tests.test_nuit5_c4 import _app
from cam2027.i18n import UserError
from cam2027.project import operations as opsmod
from cam2027.project import parallel_rotary, rotary


class _PumpedWait(object):
    """Interface simulée pendant le calcul extérieur : ``updateGui`` livre ``event`` au premier rendu de main.
    L'événement lui-même tourne comme dans FreeCAD en console (``GuiUp`` faux : pas de fenêtre de progression)."""

    def __init__(self, event):
        self.event = event
        self.delivered = False
        self.error = None
        self.pumps = 0

    def update_gui(self):
        self.pumps += 1
        if self.delivered:
            return
        self.delivered = True
        FreeCAD.GuiUp = 0
        try:
            self.event()
        except Exception as exc:  # la boucle Qt garde l'exception d'un gestionnaire pour elle
            self.error = exc
        finally:
            FreeCAD.GuiUp = 1

    def __enter__(self):
        fake = types.ModuleType("FreeCADGui")
        fake.updateGui = self.update_gui
        self._gui = getattr(FreeCAD, "GuiUp", 0)
        self._patches = [unittest.mock.patch.dict(sys.modules, {"FreeCADGui": fake})]
        for p in self._patches:
            p.start()
        FreeCAD.GuiUp = 1
        return self

    def __exit__(self, *_a):
        FreeCAD.GuiUp = self._gui
        for p in reversed(self._patches):
            p.stop()
        return False


class TestNoNestedRotaryComputation(unittest.TestCase):
    def setUp(self):
        from cam2027.project import autorecompute

        self.auto = autorecompute
        self.app = _app()
        self.pref = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/CAM2027")
        self.previous = self.pref.GetBool("AutoRecomputeRotary", True)
        self.pref.RemBool("AutoRecomputeRotary")
        self.observer = self.auto.install()
        self.proj, self.source = project("S5 nested computation")
        self.op = operation(self.proj, "rotary4_finish")
        rotary._MEMO.clear()
        # profondeur des calculs rotatifs en cours (``rotary.generate``) et des attentes de processus
        self.depth = {"generate": 0, "heights": 0, "max_generate": 0, "max_heights": 0}
        generate, heights = rotary.generate, parallel_rotary.heights

        def counted(name, fn):
            def run(*args, **kw):
                self.depth[name] += 1
                self.depth["max_" + name] = max(self.depth["max_" + name], self.depth[name])
                try:
                    return fn(*args, **kw)
                finally:
                    self.depth[name] -= 1
            return run

        self._patches = [unittest.mock.patch.dict(os.environ, {"CAM2027_PARALLEL_ROTARY": "1"}),
                         unittest.mock.patch.object(parallel_rotary, "MAX_WORKERS", 2),
                         unittest.mock.patch.object(rotary, "generate", counted("generate", generate)),
                         unittest.mock.patch.object(parallel_rotary, "heights", counted("heights", heights))]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self.auto.uninstall()
        self.proj.close()
        self.pref.SetBool("AutoRecomputeRotary", self.previous)

    def edit(self):
        self.source.Shape = self.source.Shape.cut(Part.makeBox(8., 10., 4., FreeCAD.Vector(2., -5., 5.)))
        self.proj.doc.recompute()

    def settle(self):
        from PySide import QtCore

        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(800, loop.quit)
        loop.exec_()

    def test_automatic_recompute_waits_for_the_running_computation(self):
        """BLOQUANT : la minuterie du recalcul automatique (E7), livrée pendant l'attente des processus d'une finition
        4 axes, ne lance pas un second calcul dedans ; le relief modifié est recalculé une fois, après."""
        self.edit()
        self.assertEqual(self.proj.operation_state(self.op), "stale")
        self.assertIn(self.proj.doc.Name, self.observer.pending)
        self.observer.timer.stop()  # livrée par le rendu de main de l'attente, pas avant
        with _PumpedWait(self.observer.drain) as gui:
            self.proj.compute()
        self.assertTrue(gui.delivered, "no GUI pump during the worker wait")
        self.assertIsNone(gui.error)
        self.assertEqual(self.depth["max_heights"], 1, "a second rotary computation ran inside the first one")
        self.assertEqual(self.depth["max_generate"], 1, "a second rotary computation ran inside the first one")
        self.assertIn(self.proj.operation_state(self.op), ("computed", "warning"))
        self.settle()  # E7 repasse après le calcul : rien de périmé, rien recalculé
        self.assertFalse(rotary.is_stale4(self.proj, self.proj.registry[self.op.Name]))
        self.assertEqual(self.depth["max_heights"], 1)

    def test_compute_requested_during_the_wait_is_refused_clearly(self):
        """BLOQUANT : « Calculer » livré pendant l'attente (aucune fenêtre modale, ex. palpage, projection) est
        refusé avec un message clair ; le calcul en cours finit normalement."""
        self.edit()
        self.observer.timer.stop()
        self.observer.pending.clear()
        with _PumpedWait(self.proj.compute) as gui:
            self.proj.compute()
        self.assertTrue(gui.delivered, "no GUI pump during the worker wait")
        self.assertEqual(self.depth["max_heights"], 1, "a second rotary computation ran inside the first one")
        self.assertIsInstance(gui.error, UserError)
        self.assertIn("already in progress", str(gui.error))
        self.assertIn(self.proj.operation_state(self.op), ("computed", "warning"))

    def test_direct_nested_call_is_still_allowed(self):
        """Un calcul appelé directement par un autre (pas livré par un rendu de main) n'est pas refusé."""
        with opsmod.computation():
            with opsmod.computation():
                self.proj.compute()
        self.assertIn(self.proj.operation_state(self.op), ("computed", "warning"))

    def test_refusal_message_is_translated(self):
        from cam2027.i18n import tr
        import json

        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(opsmod.__file__))), "i18n", "fr.json")
        with open(path, encoding="utf-8") as f:
            fr = json.load(f)
        self.assertIn(opsmod.NESTED_COMPUTATION, fr)
        self.assertTrue(tr(opsmod.NESTED_COMPUTATION))


if __name__ == "__main__":
    unittest.main()
