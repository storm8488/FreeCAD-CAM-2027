# SPDX-License-Identifier: LGPL-2.1-or-later
"""Night 7 (G-code audit): probing the origin sets the work coordinates of the JOB frame.

Found by ``gcode_audit.py``: tray 90 x 60 x 12 with the job origin at the stock bottom, Z touch-off on a 10 mm plate
lying on the stock top wrote ``G10 L20 P1 Z10``: Z0 on the stock top while the program has the stock top at Z12,
every cut 12 mm too high. Same for the corner probing (X / Y edges assumed at 0 when the origin is elsewhere)."""

import os
import re
import tempfile
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector
PROBE = {"present": True, "tip_diameter_mm": 2.0, "plate_thickness_mm": 10.0, "feed_mm_min": 100.0,
         "travel_mm": 20.0, "tool_number": 99}
SET = re.compile(r"G10\s*L20(?:\.0*)?\s*P1(?:\.0*)?\s*([XYZ])(-?\d+\.?\d*)")


class TestProbeOrigin(unittest.TestCase):
    def project(self, stock):
        from cam2027.project.machine import MachineProfile
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
        m = MachineProfile("n7", controller="grbl", post_processor="grbl",
                           post_processor_args="--no-show-editor --precision=3", probe=dict(PROBE))
        proj = Project.create("N7 probe", starter_library(), m)
        self.addCleanup(proj.close)
        path = os.path.join(tempfile.mkdtemp(prefix="cam2027-n7p-"), "tray.step")
        Part.makeBox(90, 60, 12).exportStep(path)
        obj = proj.import_model(path, label="tray").objects[0]
        proj.create_job([obj], stock=stock)
        return proj

    def sets(self, proj, mode, **kw):
        from cam2027.project import probe

        op = probe.add_probe(proj, mode, **kw)
        text = "\n".join(op.Gcode)
        return [(a, float(v)) for a, v in SET.findall(text)]

    def test_z_on_the_stock_top_with_the_origin_at_the_bottom(self):
        proj = self.project(None)  # stock = part box, Z 0..12, origin at the bottom
        b = proj.stock_bounds()
        self.assertAlmostEqual(b["zmin"], 0.0, places=6)
        self.assertEqual(self.sets(proj, "z"), [("Z", b["zmax"] + 10.0)])

    def test_z_with_the_origin_on_the_top_unchanged(self):
        proj = self.project(None)
        from cam2027.project import jobsetup  # noqa: F401  (origin moved by moving the job's model and stock)

        b = proj.stock_bounds()
        proj.job.Stock.Placement.Base = proj.job.Stock.Placement.Base - V(0, 0, b["zmax"])
        proj.doc.recompute()
        self.assertAlmostEqual(proj.stock_bounds()["zmax"], 0.0, places=6)
        self.assertEqual(self.sets(proj, "z"), [("Z", 10.0)])

    def test_corner_edges_are_the_stock_edges(self):
        proj = self.project(None)
        b = proj.stock_bounds()
        got = dict(self.sets(proj, "corner", corner="back-right"))
        # tip radius 1: the probe centre stops 1 mm outside the touched edge
        self.assertAlmostEqual(got["X"], b["xmax"] + 1.0, places=3)
        self.assertAlmostEqual(got["Y"], b["ymax"] + 1.0, places=3)
        self.assertAlmostEqual(got["Z"], b["zmax"] + 10.0, places=3)
        got = dict(self.sets(proj, "corner", corner="front-left"))
        self.assertAlmostEqual(got["X"], b["xmin"] - 1.0, places=3)
        self.assertAlmostEqual(got["Y"], b["ymin"] - 1.0, places=3)

    def test_tool_change_message_gives_the_stock_top_value(self):
        """Origin at the bottom: after probing, the next tool is touched off on the stock top, at Z12 (not 0)."""
        from cam2027.project import probe

        proj = self.project(None)
        probe.add_probe(proj, "z")
        lib = proj.library
        mill = lib.search("6 mm flat end mill")[0]
        proj.add_operation("contour2027", "Contour", lib.assemblies_for_tool(mill.id)[0].id, mill.presets[0].id,
                           base=[(proj.job.Model.Group[0], [])])
        proj.compute()
        text = proj.preview_gcode()[0]
        self.assertIn("set Z zero again on the stock bottom, stock top at Z12.00, then resume", text)


if __name__ == "__main__":
    unittest.main()
