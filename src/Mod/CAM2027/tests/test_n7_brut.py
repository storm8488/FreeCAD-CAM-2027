# SPDX-License-Identifier: LGPL-2.1-or-later
"""C170: navigator stock dimensions must describe the declared round bar, not its bounding box."""

import unittest
from unittest.mock import Mock, patch

import FreeCAD
import Part

from cam2027.gui import navigator
from cam2027.project import jobsetup, modelplace
from cam2027.project.machine import MachineProfile
from cam2027.project.project import Project
from cam2027.tools.library import starter_library


class TestNavigatorStockSummary(unittest.TestCase):
    def setUp(self):
        self.proj = Project.create("N7 brut", starter_library(), MachineProfile("test"))
        part = self.proj.doc.addObject("Part::Feature", "Part")
        part.Shape = Part.makeBox(100, 10, 10, FreeCAD.Vector(10, 2, 3))
        self.proj.doc.recompute()
        self.proj.create_job([part], stock={"kind": "cylinder_x", "radius": 25.0, "length": 220.0})
        jobsetup.write(self.proj, dict(jobsetup.defaults(), project_type="rotary", kind="cylinder_x",
                                      radius=25.0, length=220.0))

    def tearDown(self):
        self.proj.close()

    def _texts(self, bounds=None):
        # Execute the actual navigator refresh with label doubles: no Qt application or GUI.
        nav = Mock(space="prepare", buttons={})
        nav.rows = {key: Mock() for key in ("model", "stock", "fixture", "machine")}
        nav.vrows = {key: Mock() for key in ("paths", "sim", "check", "export", "sheet")}
        nav.problems.count.return_value = 1
        with patch.object(navigator.state, "active_project", return_value=self.proj), \
                patch.object(navigator.theme, "set_role"), \
                patch.object(self.proj, "stock_bounds", return_value=bounds or self.proj.stock_bounds()):
            navigator.Navigator._refresh(nav)
        return nav.rows["stock"].set_state.call_args.args[1], nav.summary.setText.call_args.args[0]

    def test_round_bar_uses_declared_sizes_despite_faceted_bounds(self):
        bounds = dict(self.proj.stock_bounds(), length=220.0, width=49.8, height=50.0)
        row, summary = self._texts(bounds)
        self.assertIn("Ø50 × 220", row)
        self.assertNotIn("49.8", row)
        self.assertIn("Ø50 × 220", summary)

    def test_round_bar_after_centring_and_length_change(self):
        modelplace.center_on_axis(self.proj)
        self.proj.job.Stock.Height = 240.0
        self.proj.doc.recompute()
        row, summary = self._texts()
        self.assertIn("Ø50 × 240", row)
        self.assertIn("Ø50 × 240", summary)

    def test_upright_round_stock_uses_diameter_and_height(self):
        self.proj.set_stock({"kind": "cylinder", "radius": 30.0, "height": 20.0})
        row, summary = self._texts()
        self.assertIn("Ø60 × 20", row)
        self.assertIn("Ø60 × 20", summary)

    def test_box_keeps_three_dimensions(self):
        self.proj.set_stock({"kind": "box", "length": 220.0, "width": 50.0, "height": 40.0})
        row, summary = self._texts()
        self.assertEqual(row, "220.0 x 50.0 x 40.0 mm, G54")
        self.assertIn("220 × 50 × 40", summary)
        self.assertNotIn("Ø", row + summary)


if __name__ == "__main__":
    unittest.main()
