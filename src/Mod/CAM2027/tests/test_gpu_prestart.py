# SPDX-License-Identifier: LGPL-2.1-or-later
"""Démarrage anticipé du processus GPU (``runner.prestart``, nuit 7 E) : le démarrage (~0,9 s : Python, pyopencl,
contexte OpenCL, auto-test) se fait dans un fil dès l'ouverture d'un projet qui a une opération rotative, sans
rien bloquer, quand le GPU est voulu (variable ``CAM2027_GPU``, préférence, ou détection réussie en automatique).
Le premier calcul attend la fin de ce démarrage au lieu d'en relancer un ; un échec coupe le GPU pour la session
comme un échec au premier calcul (calcul CPU)."""

import os
import threading
import time
import unittest

from tests.test_gpu_rotary import _bumpy_model, _Env, _gpu_available, _jobs, _Pref


def _join():
    from cam2027.gpu import runner

    t = runner._STATE.get("prestart")
    if t is not None:
        t.join(60)
        return not t.is_alive()
    return True


class TestPrestartOff(unittest.TestCase):
    def test_not_started_when_gpu_not_wanted(self):
        from cam2027.gpu import runner

        nowhere = os.path.join(os.path.dirname(__file__), "no-such-dir")
        with _Env(CAM2027_GPU="0"), _Pref(True):  # variable à 0 : jamais, même si l'utilisateur l'a activé
            self.assertFalse(runner.prestart())
            self.assertIsNone(runner._STATE.get("prestart"))
            self.assertIsNone(runner._STATE["proc"])
        with _Env(CAM2027_GPU=None, CAM2027_GPU_SITE=nowhere), _Pref(False):  # coupé par l'utilisateur
            self.assertFalse(runner.prestart())
        with _Env(CAM2027_GPU=None, CAM2027_GPU_SITE=nowhere), _Pref(None):  # automatique, carte pas reconnue
            self.assertFalse(runner.prestart())
            self.assertEqual(runner.detection()["state"], "idle")  # aucune sonde lancée par le démarrage anticipé
        with _Env(CAM2027_GPU="1", CAM2027_GPU_SITE=nowhere):  # pyopencl absent : rien à lancer
            self.assertFalse(runner.prestart())
            self.assertIsNone(runner._STATE["proc"])

    def test_failed_start_disables_for_session(self):
        from cam2027.gpu import runner
        from cam2027.project.scallop import ocl_module

        model, cutter = _bumpy_model(40, 40), ocl_module().BallCutter(6.0, 50.0)
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", CAM2027_GPU_TEST_CRASH="start"):
            if not runner.prestart():
                self.skipTest("no Python / pyopencl site to start the GPU process")
            self.assertTrue(_join())
            active, why = runner.status()
            self.assertFalse(active)
            self.assertTrue(why)
            self.assertIsNone(runner._STATE["proc"])
            self.assertFalse(runner.prestart())  # pas de nouvel essai
            t0 = time.time()
            self.assertIsNone(runner.rotary_heights(model, _jobs()[:1], cutter))  # CPU directement
            self.assertLess(time.time() - t0, 0.5)

    def test_reset_waits_for_the_start(self):
        """``reset`` (essais, ``_Env``) attend un démarrage en cours : aucun processus publié après lui."""
        from cam2027.gpu import runner

        with _Env(CAM2027_GPU="1", CAM2027_GPU_TEST_CRASH="start"):
            if not runner.prestart():
                self.skipTest("no Python / pyopencl site to start the GPU process")
            runner.reset()
            self.assertIsNone(runner._STATE.get("prestart"))
            self.assertIsNone(runner._STATE["proc"])


class TestPrestartHook(unittest.TestCase):
    def test_project_with_a_rotary_operation(self):
        """``project.prestart_gpu`` : seulement avec l'interface et une opération rotative (3D rotative, 4 axes)."""
        import FreeCAD

        from cam2027.gpu import runner
        from cam2027.project import project as projmod

        calls = []
        old_start, old_gui = runner.prestart, getattr(FreeCAD, "GuiUp", 0)

        class P(object):
            def __init__(self, kinds):
                self.registry = {str(i): {"kind": k} for i, k in enumerate(kinds)}

        runner.prestart = lambda: calls.append(1) or True
        try:
            FreeCAD.GuiUp = 1
            projmod.prestart_gpu(P(["pocket", "profile"]))
            self.assertEqual(calls, [])
            for kind in ("rotary3d", "rotary4_finish", "rotary4_rough", "rotary4_rest"):
                projmod.prestart_gpu(P(["pocket", kind]))
            self.assertEqual(len(calls), 4)
            FreeCAD.GuiUp = 0
            projmod.prestart_gpu(P(["rotary3d"]))
            self.assertEqual(len(calls), 4)
        finally:
            runner.prestart = old_start
            FreeCAD.GuiUp = old_gui


@unittest.skipUnless(_gpu_available(), "pyopencl (CAM2027_GPU_SITE) or an OpenCL GPU with double precision missing")
class TestPrestartGpu(unittest.TestCase):
    def setUp(self):
        from cam2027.project.scallop import ocl_module

        self.model = _bumpy_model(40, 40)
        self.cutter = ocl_module().BallCutter(6.0, 50.0)

    def _count_starts(self):
        from cam2027.project import workers

        starts, orig = [], workers.start

        def counted(*a, **kw):
            p = orig(*a, **kw)
            starts.append(p)
            return p

        workers.start = counted
        self.addCleanup(setattr, workers, "start", orig)
        return starts

    def test_started_in_background_then_reused(self):
        import numpy as np

        from cam2027.gpu import runner

        starts = self._count_starts()
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):
            t0 = time.perf_counter()
            self.assertTrue(runner.prestart())
            self.assertLess(time.perf_counter() - t0, 0.5)  # ne bloque pas
            self.assertTrue(_join())
            self.assertTrue(runner.status()[0])
            proc = runner._STATE["proc"]
            self.assertFalse(runner.prestart())  # déjà prêt : rien de plus
            out = runner.rotary_heights(self.model, _jobs()[:2], self.cutter)
            self.assertIsNotNone(out)
            self.assertIs(runner._STATE["proc"], proc)
            self.assertEqual(len(starts), 1)
            cpu = [self.model.heights(j[0], j[1], self.cutter, 3.5, j[2]) for j in _jobs()[:2]]
            for a, b in zip(out, cpu):
                ok = np.isfinite(a) & np.isfinite(b)
                np.testing.assert_array_equal(np.isnan(a), np.isnan(b))
                self.assertLess(float(np.abs(a[ok] - b[ok]).max()), 1e-3)

    def test_first_computation_waits_for_the_start(self):
        """Calcul lancé pendant le démarrage anticipé : il l'attend (un seul processus), sans passer au CPU ; un
        calcul relancé par l'interface pendant cette attente passe sur le CPU (comme pendant un démarrage normal)."""
        from cam2027.gpu import runner

        starts = self._count_starts()
        nested = []
        main = threading.current_thread()

        def keep_alive(gui):
            if not nested and runner._STATE.get("starting") and threading.current_thread() is main:
                nested.append(runner.rotary_heights(self.model, _jobs()[:1], self.cutter))

        old = runner._keep_alive
        runner._keep_alive = keep_alive
        try:
            with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):
                self.assertTrue(runner.prestart())
                out = runner.rotary_heights(self.model, _jobs()[:2], self.cutter)
                self.assertIsNotNone(out)
                self.assertEqual(len(starts), 1)
                self.assertTrue(runner.status()[0])
        finally:
            runner._keep_alive = old
        self.assertIn(nested, ([], [None]))  # [] : démarrage fini avant la première attente


if __name__ == "__main__":
    unittest.main()
