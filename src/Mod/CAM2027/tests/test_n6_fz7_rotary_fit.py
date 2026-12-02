# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6 FZ7 (C039, C040) : un modèle que l'import déclare tenir dans le brut rond (sommets à moins du rayon)
doit aussi passer le contrôle du calcul 4 axes. Le maillage allégé pour le calcul (``meshlod``, 0,02 mm) pousse
ses sommets un peu vers l'extérieur (figurine ajustée à Ø50 : « rayon 25,01 mm ») : le contrôle se fait sur les
sommets de la vraie pièce. Une pièce vraiment plus grande que le brut reste refusée, et le message nomme
l'opération calculée (et plus « finition rotative » pour une ébauche)."""

import json
import math
import os
import unittest
from unittest import mock

import numpy as np


def _sphere(r, n_lat=160, n_lon=200):
    """Sphère maillée (63 600 triangles, assez pour être allégée), sommets exactement à ``r`` du centre."""
    v = [(0.0, 0.0, r), (0.0, 0.0, -r)]
    for i in range(1, n_lat):
        t = math.pi * i / n_lat
        for j in range(n_lon):
            p = 2 * math.pi * j / n_lon
            v.append((r * math.sin(t) * math.cos(p), r * math.sin(t) * math.sin(p), r * math.cos(t)))

    def idx(i, j):
        return 2 + (i - 1) * n_lon + (j % n_lon)

    f = []
    for j in range(n_lon):
        f.append((0, idx(1, j), idx(1, j + 1)))
        f.append((1, idx(n_lat - 1, j + 1), idx(n_lat - 1, j)))
    for i in range(1, n_lat - 1):
        for j in range(n_lon):
            a, b, c, d = idx(i, j), idx(i, j + 1), idx(i + 1, j + 1), idx(i + 1, j)
            f += [(a, d, c), (a, c, b)]
    return np.array(v), np.array(f)


def _model(r):
    from cam2027.project import meshlod, rotary

    v, f = _sphere(r)
    shape = object()
    with mock.patch("cam2027.project.sim._mesh_source", lambda s: (v, f) if s is shape else None):
        return rotary.RotaryModel([shape], (0.0, 0.0), mesh_tol=meshlod.DEFAULT_TOL), v


class TestRotaryFit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model, cls.points = _model(25.0)

    def test_import_says_it_fits(self):
        import FreeCAD

        from cam2027.project import modelplace

        cyl = {"base": FreeCAD.Vector(-60, 0, 0), "axis": FreeCAD.Vector(1, 0, 0), "radius": 25.0, "length": 120.0}
        self.assertEqual(modelplace.radial_overflow(self.points, cyl), 0.0)

    def test_reduced_mesh_goes_out(self):
        # le cas réel : le maillage allégé dépasse le rayon de la pièce (sinon ce test ne prouve rien)
        self.assertIsNotNone(self.model.mesh_info)
        self.assertGreater(self.model.r_max, 25.0 + 1e-6)

    def test_engine_agrees_with_import(self):
        from cam2027.project import rotary

        self.assertAlmostEqual(self.model.r_part, 25.0, places=9)
        rotary._check_part_in_stock(self.model.r_part, 25.0, "Ébauche 4 axes")  # ne lève pas

    def test_bigger_part_still_refused(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        model, _v = _model(25.05)
        with self.assertRaises(UserError) as ctx:
            rotary._check_part_in_stock(model.r_part, 25.0, "Ébauche 4 axes")
        text = str(ctx.exception)
        self.assertIn("Ébauche 4 axes", text)
        self.assertNotIn("finishing", text)
        self.assertNotIn("finition", text)

    def test_french_catalog(self):
        from cam2027 import i18n
        from cam2027.project import rotary

        with open(os.path.join(os.path.dirname(i18n.__file__), "i18n", "fr.json"), encoding="utf-8") as fp:
            catalog = json.load(fp)
        self.assertIn(rotary.PART_OUT_OF_STOCK, catalog)
        self.assertNotIn("finition", catalog[rotary.PART_OUT_OF_STOCK])


if __name__ == "__main__":
    unittest.main()
