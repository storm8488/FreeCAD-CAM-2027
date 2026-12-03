# SPDX-License-Identifier: LGPL-2.1-or-later
"""C244: applying a round-stock diameter must preserve its declared length and exact dimensions."""

import unittest
from unittest.mock import Mock, patch

import FreeCAD
import Part

from cam2027.project import jobsetup, stock
from cam2027.project.machine import MachineProfile, RotaryAxis
from cam2027.project.project import Project
from cam2027.tools.library import starter_library


class TestRoundStockDimensions(unittest.TestCase):
    def setUp(self):
        machine = MachineProfile("test", rotary=RotaryAxis(present=True, center_offset_mm=(0.0, 0.0)))
        self.proj = Project.create("N7 brutlen", starter_library(), machine)
        setup = dict(jobsetup.defaults(), project_type="rotary", kind="cylinder_x", radius=20.0,
                     length=220.0, xy=2.0)
        jobsetup.create_job(self.proj, setup, (0.0, 0.0))
        self.part = self.proj.doc.addObject("Part::Feature", "Part")
        self.part.Shape = Part.makeBox(200, 10, 10, FreeCAD.Vector(10, -5, -5))
        self.proj.doc.recompute()
        self.proj.add_models_to_job([self.part])

    def tearDown(self):
        self.proj.close()

    def _apply_page(self, **changes):
        # Execute the real apply method against the project API, without constructing a Qt widget.
        from cam2027.gui import commands, preparepages

        setup = dict(jobsetup.read(self.proj), radius=25.0)
        setup.update(changes)
        page = Mock(proj=self.proj, has_models=True)
        page.setup.return_value = setup
        gui = Mock()
        gui.Selection.getSelection.return_value = []
        with patch.object(preparepages, "FreeCADGui", gui), patch.object(commands, "_after_change"), \
                patch.object(commands, "_warn") as warn:
            self.assertTrue(preparepages.StockPage.apply(page))
            warn.assert_not_called()

    def _assert_dimensions(self, length):
        self.assertAlmostEqual(self.proj.job.Stock.Height.Value, length)
        self.assertEqual(2.0 * self.proj.job.Stock.Radius.Value, 50.0)
        bounds = self.proj.stock_bounds()
        self.assertAlmostEqual(bounds["length"], length)
        self.assertAlmostEqual(bounds["width"], 50.0)
        self.assertAlmostEqual(bounds["height"], 50.0)

    def test_project_api_diameter_keeps_declared_length_and_exact_bounds(self):
        setup = dict(jobsetup.read(self.proj), radius=25.0)
        jobsetup.apply_stock(self.proj, jobsetup.stock_spec(setup, (0.0, 0.0)))
        self._assert_dimensions(220.0)

    def test_apply_page_keeps_220_for_a_200_part(self):
        self._apply_page()
        self._assert_dimensions(220.0)
        self.assertEqual(jobsetup.read(self.proj)["length"], 220.0)
        self._apply_page()
        self._assert_dimensions(220.0)

    def test_apply_page_accepts_a_changed_length(self):
        self._apply_page(length=210.0)
        self._assert_dimensions(210.0)
        self.assertEqual(jobsetup.read(self.proj)["length"], 210.0)

    def test_apply_page_still_enlarges_for_a_longer_part(self):
        self.part.Shape = Part.makeBox(230, 10, 10, FreeCAD.Vector(10, -5, -5))
        self.proj.doc.recompute()
        self._apply_page()
        self._assert_dimensions(234.0)
        self.assertEqual(jobsetup.read(self.proj)["length"], 234.0)


class TestExactRoundBounds(unittest.TestCase):
    def test_round_dimensions_ignore_faceted_shape_bounds(self):
        cylinder = Mock(Radius=25.0, Height=220.0,
                        Placement=FreeCAD.Placement(FreeCAD.Vector(),
                                                    FreeCAD.Rotation(FreeCAD.Vector(0, 1, 0), 90)))
        cylinder.Shape.BoundBox = FreeCAD.BoundBox(0, -24.95, -25, 220, 24.95, 25)
        bounds = stock.stock_bounds(Mock(Stock=cylinder))
        self.assertAlmostEqual(bounds["length"], 220.0)
        self.assertAlmostEqual(bounds["width"], 50.0)
        self.assertAlmostEqual(bounds["height"], 50.0)


if __name__ == "__main__":
    unittest.main()
