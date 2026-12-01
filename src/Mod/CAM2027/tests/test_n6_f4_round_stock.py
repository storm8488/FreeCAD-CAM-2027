# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6 F4 : brut rond du 4e axe affiché comme un pavé. Le brut de l'utilisateur était bien un cylindre d'axe X
(R 25 x 300, réglage gardé dans ses préférences), mais le résumé et l'étape « position dans le brut » n'en donnaient
que la boîte englobante « 300 × 50 × 50 » : il l'a pris pour un pavé. Un brut rond s'affiche « Ø diamètre ×
longueur », un pavé garde ses trois cotes."""

import types
import unittest

import FreeCAD

from cam2027.project import modelplace

V = FreeCAD.Vector


def _fmt(v):
    return "%g" % round(v, 2)


class TestRoundStockText(unittest.TestCase):
    def test_round_bar_along_x_shows_diameter_and_length(self):
        stock = types.SimpleNamespace(Radius=24.5, Height=300.0,
                                      Placement=FreeCAD.Placement(V(-50, 0, 0), FreeCAD.Rotation(V(0, 1, 0), 90)))
        bounds = modelplace.round_stock_bounds(modelplace.round_stock(stock))
        self.assertEqual(modelplace.stock_size_text(stock, bounds, _fmt), "Ø49 × 300")

    def test_upright_cylinder_shows_diameter_and_height(self):
        stock = types.SimpleNamespace(Radius=30.0, Height=20.0, Placement=FreeCAD.Placement())
        bounds = modelplace.round_stock_bounds(modelplace.round_stock(stock))
        self.assertEqual(modelplace.stock_size_text(stock, bounds, _fmt), "Ø60 × 20")

    def test_box_keeps_its_three_sizes(self):
        stock = types.SimpleNamespace(Placement=FreeCAD.Placement())  # pavé : pas de Radius
        bounds = {"length": 300.0, "width": 50.0, "height": 50.0}
        self.assertEqual(modelplace.stock_size_text(stock, bounds, _fmt), "300 × 50 × 50")


if __name__ == "__main__":
    unittest.main()
