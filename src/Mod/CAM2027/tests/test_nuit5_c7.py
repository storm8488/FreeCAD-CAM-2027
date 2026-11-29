# SPDX-License-Identifier: LGPL-2.1-or-later
"""[Nuit 5, C7] Relief en tuiles (une copie de la surface entière par tuile), bancs bridés par Windows."""

import os
import sys
import time
import unittest

import FreeCAD

from cam2027.project import relief


def _grid(nx, ny):
    import math

    return [[2.0 + math.sin(i * 0.21) * math.cos(j * 0.17) for j in range(ny)] for i in range(nx)]


def _surface(nx, ny):
    import Part

    surf = Part.BSplineSurface()
    surf.interpolate(_grid(nx, ny), 0.0, 0.5, 0.0, 0.5)
    return surf


class TestReliefTiles(unittest.TestCase):
    def test_tiles_are_the_same_surface(self):
        """Mêmes tuiles qu'en coupant chaque fois la surface entière (référence d'avant)."""
        import random

        surf = _surface(41, 27)
        faces = relief.top_tiles(surf, 41, 27)
        nu, nv = 5, 4
        u0, u1, v0, v1 = surf.bounds()
        self.assertEqual(len(faces), nu * nv)
        rnd = random.Random(7)
        for k, face in enumerate(faces):
            a, b = divmod(k, nv)
            ref = surf.copy()
            ref.segment(u0 + (u1 - u0) * a / nu, u0 + (u1 - u0) * (a + 1) / nu,
                        v0 + (v1 - v0) * b / nv, v0 + (v1 - v0) * (b + 1) / nv)
            tile = face.Surface
            self.assertEqual(tile.bounds(), ref.bounds())
            self.assertEqual((tile.NbUPoles, tile.NbVPoles), (ref.NbUPoles, ref.NbVPoles))
            fu0, fu1, fv0, fv1 = ref.bounds()
            for _ in range(5):
                u, v = fu0 + (fu1 - fu0) * rnd.random(), fv0 + (fv1 - fv0) * rnd.random()
                self.assertLess((tile.value(u, v) - ref.value(u, v)).Length, 1e-9)

    def test_large_relief_tiles_quickly(self):
        """400 × 300 points (maximum de la boîte) : 1900 tuiles ; avant, chacune coupait la surface entière (10 s)."""
        surf = _surface(400, 300)
        start = time.process_time()
        faces = relief.top_tiles(surf, 400, 300)
        spent = time.process_time() - start
        self.assertEqual(len(faces), 50 * 38)
        self.assertLess(spent, 3.0, "top_tiles: %.1f s CPU" % spent)


@unittest.skipUnless(os.name == "nt", "Windows only")
class TestNoThrottle(unittest.TestCase):
    def test_test_process_is_not_throttled(self):
        """run_all.py coupe le bridage EcoQoS avant les tests : vitesse d'exécution contrôlée, état non bridé."""
        from tests import no_throttle

        if not any(a.endswith("run_all.py") for a in sys.argv):
            self.skipTest("only under run_all.py, which turns the throttling off")
        st = no_throttle.state()
        if st is None:
            self.skipTest("Windows does not report power throttling")
        control, state = st
        self.assertTrue(control & no_throttle.EXECUTION_SPEED, "throttling not controlled: %r" % (st,))
        self.assertFalse(state & no_throttle.EXECUTION_SPEED, "process throttled: %r" % (st,))


if __name__ == "__main__":
    unittest.main()
