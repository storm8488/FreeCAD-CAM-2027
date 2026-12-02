# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, F6 point 8 : avancement réel des calculs 4 axes (angles faits dans les processus de calcul) et temps
restant estimé, l'estimation d'avant le lancement corrigée par la vitesse mesurée."""

import math
import os
import unittest

from tests.test_rotary_speed import _mesh_project


class TestProgressState(unittest.TestCase):
    def setUp(self):
        from cam2027.project import progress

        self.p = progress
        self.now = [100.0]
        self._clock = progress._clock
        progress._clock = lambda: self.now[0]
        self.addCleanup(self._restore)

    def _restore(self):
        self.p._clock = self._clock
        self.p.end()

    def test_remaining_blends_estimate_and_measured_rate(self):
        """Avant tout résultat : estimation d'avant le lancement ; ensuite la vitesse mesurée pèse d'autant plus
        que le travail avance ; fini : 0 s restante, 100 %."""
        p = self.p
        self.assertIsNone(p.current())
        p.begin("Finish", total=100, estimate=200.0)
        st = p.current()
        self.assertEqual((st["done"], st["total"], st["fraction"]), (0, 100, 0.0))
        self.assertAlmostEqual(st["remaining"], 200.0)
        self.now[0] += 50.0
        self.assertAlmostEqual(p.current()["remaining"], 150.0)  # rien de fait : estimation moins le temps passé
        p.advance(50)  # moitié faite en 50 s : 100 s mesurées au total, 200 estimées
        st = p.current()
        self.assertAlmostEqual(st["fraction"], 0.5)
        self.assertAlmostEqual(st["remaining"], 0.5 * 200.0 + 0.5 * 100.0 - 50.0)
        p.advance(100)
        st = p.current()
        self.assertAlmostEqual(st["fraction"], 1.0)
        self.assertAlmostEqual(st["remaining"], 0.0)
        p.end()
        self.assertIsNone(p.current())

    def test_without_estimate_and_growing_total(self):
        """Sans estimation : temps restant mesuré seulement (inconnu avant le premier résultat) ; le total grandit
        si le calcul demande plus de travail que prévu, l'avancement ne recule jamais au-delà du fait."""
        p = self.p
        p.begin("Rough", total=10)
        self.assertIsNone(p.current()["remaining"])
        self.now[0] += 10.0
        p.advance(5)
        self.assertAlmostEqual(p.current()["remaining"], 10.0)
        p.add_work(10)  # passe de plus (subdivisions, passes inclinées)
        st = p.current()
        self.assertEqual(st["total"], 20)
        self.assertAlmostEqual(st["fraction"], 0.25)
        p.advance(30)
        self.assertEqual(p.current()["total"], 30)

    def test_listeners_and_text(self):
        """Les écouteurs (fenêtre de progression) reçoivent chaque changement ; texte lisible FR/EN."""
        p = self.p
        seen = []
        p.add_listener(seen.append)
        self.addCleanup(p.remove_listener, seen.append)
        p.begin("Finish", total=4, estimate=600.0)
        p.advance(1)
        self.assertEqual([s["done"] for s in seen], [0, 1])
        self.assertIn("25 %", p.text(seen[-1]))
        self.assertIn("min", p.text(seen[-1]))


class TestRotaryProgress(unittest.TestCase):
    def test_parallel_workers_report_angles(self):
        """Processus de calcul : chacun écrit les angles qu'il a faits ; l'avancement suit pendant l'attente et
        finit au nombre d'angles demandés ; mêmes hauteurs qu'en série."""
        import numpy as np
        from cam2027.project import parallel_rotary, progress, rotary

        proj, surf, mesh, kind = _mesh_project("F6 progress")
        self.addCleanup(proj.close)
        shapes = [o.Shape for o in proj.job.Model.Group]
        model = rotary.RotaryModel(shapes, (0.0, 0.0))
        ball = proj.library.search("6 mm ball end mill")[0]
        spec, tool_r = rotary.cutter_spec(ball)
        xs = np.linspace(model.x_min, model.x_max, 81)
        jobs = [(2 * math.pi * k / 24, xs) for k in range(24)]
        seen = []
        listener = (lambda st: seen.append(st["done"]))
        progress.add_listener(listener)
        self.addCleanup(progress.remove_listener, listener)
        progress.begin("Rotary", total=24, estimate=10.0)
        self.addCleanup(progress.end)
        old = os.environ.get(parallel_rotary.ENV_SWITCH)
        os.environ[parallel_rotary.ENV_SWITCH] = "1"
        try:
            par = parallel_rotary.heights(model, jobs, spec, tool_r + 0.5)
        finally:
            if old is None:
                os.environ.pop(parallel_rotary.ENV_SWITCH, None)
            else:
                os.environ[parallel_rotary.ENV_SWITCH] = old
        self.assertIsNotNone(par)
        self.assertEqual(progress.current()["done"], 24)
        self.assertEqual(seen, sorted(seen))
        cutter = rotary.cutter_from_spec(spec)
        for (t, x), z in zip(jobs, par):
            np.testing.assert_array_equal(z, model.heights(t, x, cutter, tool_r + 0.5))

    def test_serial_heights_and_operation_progress(self):
        """En série aussi, un angle fait avance l'avancement ; un calcul 4 axes ouvre l'avancement avec son
        estimation et le ferme à la fin, tout le travail fait (100 %)."""
        from cam2027.project import progress, rotary
        from tests.test_v4_v1 import _project

        proj, lib = _project("F6 op progress")
        self.addCleanup(proj.close)
        flat = lib.search("6 mm flat end mill")[0]
        states = []
        listener = (lambda st: states.append(dict(st)))
        progress.add_listener(listener)
        self.addCleanup(progress.remove_listener, listener)
        rotary._MEMO.clear()
        params = dict(rotary.defaults("rotary4_rough"), stepover=4.0, sample=2.0, step_down=8.0)
        rotary.add_operation(proj, "rotary4_rough", "Rough", lib.assemblies_for_tool(flat.id)[0].id,
                             flat.presets[0].id, params=params)
        self.assertIsNone(progress.current())  # fermé après le calcul
        self.assertTrue(states)
        self.assertEqual(states[0]["done"], 0)
        self.assertIsNotNone(states[0]["estimate"])
        self.assertEqual(states[0]["label"], "Rough")
        last = states[-1]
        self.assertEqual(last["done"], last["total"])
        self.assertGreater(last["done"], 0)


if __name__ == "__main__":
    unittest.main()
