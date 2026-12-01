# SPDX-License-Identifier: LGPL-2.1-or-later
"""Optimisations 4 axes de la nuit 6 (lot C) : mêmes résultats, moins de calcul (banc ``bench_n6_4axes.py``)."""

import builtins
import unittest


class TestOclModuleCached(unittest.TestCase):
    def test_no_import_after_the_first_call(self):
        """OpenCamLib trouvé une fois : les appels suivants ne repassent pas par l'import (FreeCAD 1.1.4 n'a pas de
        module ``ocl`` : chaque appel refouillait tout ``sys.path`` avant ``opencamlib``, ~20 ms, à chaque angle)."""
        from cam2027.project import scallop

        first = scallop.ocl_module()
        seen = []
        real = builtins.__import__

        def spy(name, *a, **kw):
            seen.append(name)
            return real(name, *a, **kw)

        builtins.__import__ = spy
        try:
            again = [scallop.ocl_module() for _k in range(5)]
        finally:
            builtins.__import__ = real
        self.assertTrue(all(m is first for m in again))
        self.assertEqual([n for n in seen if n in ("ocl", "opencamlib")], [])


class TestRefineComputedWithTheLine(unittest.TestCase):
    """Milieux des premiers niveaux de ``_refine`` calculés dans l'appel de la ligne (``REFINE_PRE``) : parcours de
    la finition 4 axes identique au bit près, moins d'appels d'OpenCamLib (un appel coûte surtout sa surface)."""

    def test_same_moves_fewer_drops(self):
        from cam2027.project import rotary
        from tests.test_v4_v1 import BALL, STOCK, _model, _mushroom

        model = _model(_mushroom())
        ball = rotary.cutter_from_spec(BALL)
        real = rotary.RotaryModel._drop
        calls = []

        def counted(self, *a, **k):
            calls.append(1)
            return real(self, *a, **k)

        def run(depth):
            saved = rotary.REFINE_PRE
            rotary.REFINE_PRE = depth
            del calls[:]
            try:
                moves, info = rotary.finish_moves(model, STOCK, ball, 3.0, 1.0, 0.5, 5.0, x_range=(5.0, 35.0))
            finally:
                rotary.REFINE_PRE = saved
            return moves, info, len(calls)

        rotary.RotaryModel._drop = counted
        try:
            old, old_info, old_calls = run(0)
            new, new_info, new_calls = run(2)
        finally:
            rotary.RotaryModel._drop = real
        self.assertGreater(new_info["rest_segments"], 0)
        self.assertEqual(old, new)
        self.assertEqual(old_info, new_info)
        self.assertLess(new_calls, old_calls * 0.7, (new_calls, old_calls))

class TestBodiesSkippedAboveThePart(unittest.TestCase):
    def test_same_heights(self):
        """Corps au-dessus de la pointe sauté quand toutes les facettes sous lui sont plus près de l'axe que sa
        hauteur au-dessus de la pointe ; rotation de la pièce faite une fois par angle : mêmes hauteurs (NaN
        compris) que le calcul d'avant, corps bas (qui relève la pointe) et hauts, décalage Y nul ou non."""
        import numpy as np

        from cam2027.project import rotary
        from tests.test_v4_v1 import BALL, _model, _mushroom

        model = _model(_mushroom(), obstacles=[(-20.0, 0.0, 30.0)])
        ball = rotary.cutter_from_spec(BALL)
        xs = np.linspace(-6.0, 42.0, 97)
        bodies = [(4.0, 6.0), (5.0, 12.0), (8.0, 20.0), (10.0, 35.0)]
        skipped = 0
        for theta in np.linspace(0.0, 2.0 * np.pi, 13)[:-1]:
            for dy in (0.0, 2.5, -2.5):
                z = model._drop(theta, xs, ball, 3.5, dy)
                for radius, above in bodies:  # calcul d'avant, corps toujours posé
                    if above >= model._r_all() - 1e-9:
                        continue
                    bz = model._drop(theta, xs, rotary._body_cutter(radius), radius + 0.5, dy) - above
                    z = np.where(np.isnan(z), np.where(bz > 0.0, bz, np.nan), np.fmax(z, bz))
                calls = []
                real = model._drop
                model._drop = lambda *a, **k: calls.append(1) or real(*a, **k)
                try:
                    got = model.heights(theta, xs, ball, 3.5, dy, bodies)
                finally:
                    del model._drop
                skipped += 1 + len(bodies) - len(calls)
                np.testing.assert_array_equal(got, z)
        self.assertGreater(skipped, 0)


if __name__ == "__main__":
    unittest.main()
