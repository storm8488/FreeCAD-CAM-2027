# SPDX-License-Identifier: LGPL-2.1-or-later
"""[S1] Constat C133 (nuit 6, version installée 39494dd2fd) : Fraiz « Ne répond pas » pendant l'import de la carpe koï
(étape « position dans le brut », brut Ø49×200), fenêtre « Import de Carpes_Koi_V3_D29_L200.stl... » figée, fil de
l'interface presque au repos, 8 processus de calcul de la surface (F5) vivants.

Cause : le rouge des dépassements de la page d'import (``ImportPage._update_overflow``, N6 FZ1) rend la main à
l'interface pendant son calcul (``GuiTicker`` sans fenêtre modale). Un clic sur « Importer » à ce moment est traité
DANS ce rendu de main (``keep_gui_alive`` -> ``updateGui``) : tout l'import tourne alors sous la garde de réentrance
de ``keep_gui_alive`` (``inside`` vrai), qui fait taire chacun de ses rendus de main (attente des processus F5
comprise) jusqu'à la fin de l'import : 30 à 70 s sans traiter un seul événement.

Ici, sans interface : ``FreeCADGui.updateGui`` simulé ; le premier rendu de main de l'horloge du calcul extérieur
livre « le clic », qui lance un import (``GuiTicker`` comme ``commands.busy``, puis l'attente réelle des processus de
``parallel_surface`` sur un petit maillage). Ses rendus de main doivent continuer."""

import sys
import time
import types
import unittest
import unittest.mock

import FreeCAD

from cam2027.project import operations as opsmod
from tests.test_jour4_c2 import _python_work


def _grid_mesh(n=100):
    """Grille de 2 x (n-1)² triangles (19 602 pour n = 100)."""
    import Mesh

    tris = []
    for i in range(n - 1):
        for j in range(n - 1):
            a, b = FreeCAD.Vector(i, j, 0), FreeCAD.Vector(i + 1, j, 0)
            c, d = FreeCAD.Vector(i + 1, j + 1, 0.1 * ((i + j) % 3)), FreeCAD.Vector(i, j + 1, 0)
            tris += [[a, b, c], [a, c, d]]
    return Mesh.Mesh(tris)


class _PumpedGui(object):
    """Interface simulée : ``FreeCADGui.updateGui`` compte les rendus de main ; ``on_first`` (le « clic ») est
    livré par le premier."""

    def __init__(self, on_first):
        self.pumps = []
        self.on_first = on_first
        self.delivered = False

    def update_gui(self):
        self.pumps.append(time.perf_counter())
        if not self.delivered:
            self.delivered = True
            self.on_first()

    def __enter__(self):
        fake = types.ModuleType("FreeCADGui")
        fake.updateGui = self.update_gui
        self._patches = [unittest.mock.patch.dict(sys.modules, {"FreeCADGui": fake}),
                         unittest.mock.patch.object(FreeCAD, "GuiUp", 1, create=True),
                         unittest.mock.patch.object(opsmod, "_gui_up", lambda: True)]
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *_a):
        for p in reversed(self._patches):
            p.stop()
        return False


def _outer_computation(done, limit=60.0):
    """Calcul Python sous l'horloge (le rouge des dépassements de la page d'import) jusqu'à ``done()``."""
    end = time.perf_counter() + limit
    with opsmod.GuiTicker():
        while not done() and time.perf_counter() < end:
            _python_work(0.05)


class TestActionStartedFromAPumpedEvent(unittest.TestCase):
    def tearDown(self):
        opsmod.GuiTicker._stop = False

    def test_import_clicked_during_the_overflow_computation_keeps_pumping(self):
        """BLOQUANT (C133) : l'attente des processus de la surface (F5), lancée par un clic livré pendant un rendu
        de main, doit rendre la main à l'interface comme un import lancé normalement (au moins toutes les 0,5 s)."""
        from cam2027.project import parallel_surface

        mesh = _grid_mesh()
        nested = {}

        def click_import():
            with opsmod.GuiTicker():  # ``commands.busy`` de ``ImportPage.apply``
                n0, t0 = len(gui.pumps), time.perf_counter()
                with unittest.mock.patch.object(parallel_surface, "MIN_FACETS", 1000):
                    shape = parallel_surface.surface(mesh, 0.01)
                nested.update(t0=t0, t1=time.perf_counter(), pumps=gui.pumps[n0:], shape=shape)

        with _PumpedGui(click_import) as gui:
            _outer_computation(lambda: "t1" in nested)
        self.assertIn("t1", nested, "the import was never started from the pumped event")
        self.assertIsNotNone(nested["shape"], "the parallel surface build did not run (workers unavailable?)")
        self.assertEqual(len(nested["shape"].Faces), mesh.CountFacets)
        stamps = [nested["t0"]] + nested["pumps"] + [nested["t1"]]
        worst = max(b - a for a, b in zip(stamps, stamps[1:]))
        self.assertLess(worst, 0.5, "import wait of %.1f s with %d GUI pumps, longest gap %.2f s"
                        % (nested["t1"] - nested["t0"], len(nested["pumps"]), worst))

    def test_stop_of_the_nested_action_stops_it_and_not_the_outer_computation(self):
        """« Arrêter le calcul » de l'import lancé ainsi arrête l'import (pas protégé par le rendu de main qui l'a
        livré) ; le calcul extérieur continue."""
        result = {}

        def click_import():
            try:
                with opsmod.GuiTicker():
                    opsmod.GuiTicker.stop()
                    _python_work(2.0)
                result["nested"] = "finished"
            except opsmod.ComputationStopped:
                result["nested"] = "stopped"
            result["t"] = time.perf_counter()

        with _PumpedGui(click_import):
            try:  # le calcul extérieur continue 0,6 s après l'import arrêté (plusieurs tops de l'horloge)
                _outer_computation(lambda: "t" in result and time.perf_counter() - result["t"] > 0.6, limit=8.0)
                result["outer"] = "finished"
            except opsmod.ComputationStopped:
                result["outer"] = "stopped"
        result.pop("t", None)
        self.assertEqual(result, {"nested": "stopped", "outer": "finished"})


if __name__ == "__main__":
    unittest.main()
