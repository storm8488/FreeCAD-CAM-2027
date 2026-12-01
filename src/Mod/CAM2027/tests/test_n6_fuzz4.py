# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, lot A : réglages des opérations 4 axes poussés aux limites (zéro, négatif, énorme, NaN, infini, bornes
des champs du dialogue). Chaque valeur : parcours valide (mots A finis et continus) ou refus par une ``UserError``
traduite en français ; jamais une exception brute ni un calcul sans fin."""

import math
import unittest

import FreeCAD
import Part

from tests.test_n6_matrix4 import R, _Matrix, _drawing, _project

V = FreeCAD.Vector
NAN, INF = float("nan"), float("inf")
NUM = (0.0, -1.0, -1e-9, 1e6, NAN, INF, -INF)

#: opération -> (fraise, réglages de base grossiers, {réglage: valeurs essayées})
CASES = {
    "rotary4_rough": ("N6 flat 6", {"stepover": 3.0, "sample": 1.0, "step_down": 4.0},
                      {"stepover": NUM, "sample": NUM, "step_down": NUM, "leave": NUM + (50.0,),
                       "safe_margin": NUM + (0.5,)}),
    "rotary4_finish": ("N6 ball 6", {"stepover": 3.0, "sample": 1.0},
                       {"stepover": NUM, "sample": NUM, "tilt_deg": NUM + (90.0, 0.01), "rest_threshold": NUM,
                        "tilt": (False,), "from_rough": ("NoSuchOperation",), "safe_margin": NUM}),
    "rotary3d": ("N6 V 60", {"stepover": 3.0, "sample": 1.0},
                 {"stepover": NUM, "sample": NUM, "step_down": NUM, "leave": NUM + (50.0,), "safe_margin": NUM,
                  "spiral": (True,)}),
    "wrap_contour": ("N6 flat 6", {"depth": -1.0, "step_down": 1.0},
                     {"depth": NUM + (-100.0,), "step_down": NUM, "start": NUM + (-2.0,), "safe_margin": NUM,
                      "side": ("inside", "on", "bogus"), "radial_walls": (True,)}),
    "wrap_pocket": ("N6 flat 6", {"depth": -1.0, "step_down": 1.0, "stepover": 0.5},
                    {"stepover": NUM + (2.0, 1.0), "depth": NUM, "step_down": NUM, "safe_margin": NUM}),
}


class TestFuzz4(_Matrix):
    @classmethod
    def setUpClass(cls):
        super(TestFuzz4, cls).setUpClass()
        cls.proj = _project("N6 fuzz")
        circ = 2.0 * math.pi * R
        cls.dr = _drawing(cls.proj, "N6Rect", Part.makePolygon([V(5, 10, 0), V(30, 10, 0), V(30, circ / 3, 0),
                                                                 V(5, circ / 3, 0), V(5, 10, 0)]))

    @classmethod
    def tearDownClass(cls):
        cls.proj.close()

    def _fuzz(self, kind):
        tool, base, grid = CASES[kind]
        for key, values in grid.items():
            for value in values:
                with self.subTest(kind=kind, param=key, value=value):
                    params = dict(base, **{key: value})
                    self.run_case(self.proj, kind, tool, params, base=[(self.dr, [])] if kind.startswith("wrap") else None,
                                  check=False)

    def test_rough(self):
        self._fuzz("rotary4_rough")

    def test_finish(self):
        self._fuzz("rotary4_finish")

    def test_rotary3d(self):
        self._fuzz("rotary3d")

    def test_wrap_contour(self):
        self._fuzz("wrap_contour")

    def test_wrap_pocket(self):
        self._fuzz("wrap_pocket")


if __name__ == "__main__":
    unittest.main()
