# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6 M4 : les arêtes du brut deviennent discrètes (décision C111) : fines (1), gris clair, brut semi-transparent.
Le ViewObject n'existe pas sans interface : on teste avec un faux objet de vue."""

import types
import unittest

from cam2027.project import jobsetup


def _vo():
    return types.SimpleNamespace(ShapeColor=(0.5, 0.5, 0.5), LineColor=(1.0, 0.5, 0.0), LineWidth=2.0, Transparency=0)


class TestStockEdges(unittest.TestCase):
    def test_edges_thin_light_grey_semi_transparent(self):
        vo = _vo()
        jobsetup.style_stock_view(vo, "#ff8000")
        self.assertEqual(vo.LineWidth, 1.0)
        self.assertEqual(vo.LineColor, jobsetup.STOCK_EDGE_COLOR)
        self.assertTrue(all(c >= 0.7 for c in vo.LineColor[:3]) and abs(vo.LineColor[0] - vo.LineColor[1]) < 0.01)
        self.assertEqual(vo.Transparency, jobsetup.STOCK_TRANSPARENCY)
        self.assertGreater(vo.Transparency, 0)

    def test_face_colour_still_applied_and_not_on_edges(self):
        vo = _vo()
        jobsetup.style_stock_view(vo, "#ff8000")
        self.assertAlmostEqual(vo.ShapeColor[0], 1.0)
        self.assertAlmostEqual(vo.ShapeColor[1], 128 / 255.0)
        self.assertNotEqual(vo.LineColor[:3], vo.ShapeColor[:3])

    def test_no_colour_still_makes_edges_discreet(self):
        vo = _vo()
        jobsetup.style_stock_view(vo, None)
        self.assertEqual(vo.ShapeColor, (0.5, 0.5, 0.5))
        self.assertEqual(vo.LineWidth, 1.0)
        self.assertEqual(vo.LineColor, jobsetup.STOCK_EDGE_COLOR)
