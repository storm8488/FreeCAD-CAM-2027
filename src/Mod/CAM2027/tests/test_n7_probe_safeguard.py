# SPDX-License-Identifier: LGPL-2.1-or-later
"""Night 7 interim safeguard (G-code audit): the export warns about a program whose probing sets the origin on a surface
that is not where the program has it (Z touch-off on the plate on the stock top, corner edges), with the offset in mm.
The emitted G10 values are not changed here. Level: warning (older tests export such programs)."""

import unittest

PROBE = {"present": True, "tip_diameter_mm": 2.0, "plate_thickness_mm": 10.0, "feed_mm_min": 100.0,
         "travel_mm": 20.0, "tool_number": 99}
# tray 90 x 60 x 12, job origin at the stock bottom front-left corner
STOCK = {"xmin": 0.0, "xmax": 90.0, "ymin": 0.0, "ymax": 60.0, "zmin": 0.0, "zmax": 12.0, "length": 90.0,
         "width": 60.0, "height": 12.0}
Z_PROBE = ("G21\nG90\n(Fraiz probe origin: z)\nM5\nG90\nG54\nG91\nG38.2 Z-20 F100\nG10 L20 P1 Z{z}\nG0 Z2\nG90\n"
           "M3 S18000\nG0 X0 Y0 Z15\nG1 Z11 F300\nG0 Z15\nM5\nM2\n")
CORNER = ("G21\nG90\n(Fraiz probe origin: corner front-left, start 4 to 15 mm inside both edges)\nM5\nG90\nG54\nG91\n"
          "G38.2 Z-20 F100\nG10 L20 P1 Z{z}\nG0 Z2\nG0 X-16\nG38.3 Z-5 F100\nG38.2 X11 F100\nG10 L20 P1 X{x}\n"
          "G0 X-5\nG0 Z5\nG90\nG0 X10\nG91\nG0 Y-16\nG38.3 Z-5 F100\nG38.2 Y11 F100\nG10 L20 P1 Y{y}\nG0 Y-5\n"
          "G0 Z5\nG90\nG0 X0 Y0\nM3 S18000\nG1 Z11 F300\nM5\nM2\n")


def _errors(text, stock=STOCK):
    from cam2027.project import export as exportmod
    from cam2027.project.machine import MachineProfile

    m = MachineProfile("n7", controller="grbl", post_processor="grbl", probe=dict(PROBE))
    # warning, not error: older tests export such programs (test_jour3_b5, test_jour4_c1) and must stay green
    return [str(msg) for lvl, msg in exportmod.verify(exportmod.analyze_gcode(text), m, stock) if lvl == "warning"]


class TestProbeOriginSafeguard(unittest.TestCase):
    def test_z_touch_off_on_the_stock_top_of_a_bottom_origin_job_warned(self):
        errors = [e for e in _errors(Z_PROBE.format(z="10")) if "probed surface" in e]
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("12.00 mm", errors[0])

    def test_matching_z_accepted(self):
        self.assertFalse([e for e in _errors(Z_PROBE.format(z="22")) if "probed surface" in e])

    def test_top_origin_job_accepted(self):
        top = dict(STOCK, zmin=-12.0, zmax=0.0)
        self.assertFalse([e for e in _errors(Z_PROBE.format(z="10"), top) if "probed surface" in e])

    def test_corner_edges_checked(self):
        # tip radius 1: front-left edges of the stock at X0 Y0 -> probe centre at X-1 Y-1
        self.assertFalse([e for e in _errors(CORNER.format(z="22", x="-1", y="-1")) if "probed surface" in e])
        moved = dict(STOCK, xmin=-45.0, xmax=45.0, ymin=-30.0, ymax=30.0)  # origin in the stock centre
        errors = [e for e in _errors(CORNER.format(z="22", x="-1", y="-1"), moved) if "probed surface" in e]
        self.assertEqual(len(errors), 2, errors)
        self.assertTrue(any("45.00 mm" in e for e in errors), errors)

    def test_without_stock_not_checked(self):
        """``verify`` without the stock (older callers, test_nuit_s2): no new error."""
        self.assertFalse([e for e in _errors(Z_PROBE.format(z="10"), None) if "probed surface" in e])


if __name__ == "__main__":
    unittest.main()
