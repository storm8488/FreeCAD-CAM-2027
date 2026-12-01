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
