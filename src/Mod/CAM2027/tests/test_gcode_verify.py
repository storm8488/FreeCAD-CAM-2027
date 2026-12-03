# SPDX-License-Identifier: LGPL-2.1-or-later
"""Night 7: the independent G-code checker of the audit (``gcode_verify``) sees each defect it is meant to see."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gcode_verify  # noqa: E402

MACHINE = {"travel_x_mm": 400.0, "travel_y_mm": 400.0, "travel_z_mm": 130.0, "max_feed_xy_mm_min": 5000.0,
           "max_feed_z_mm_min": 1000.0, "spindle_min_rpm": 6000.0, "spindle_max_rpm": 24000.0,
           "rotary": {"min_deg": -3600.0, "max_deg": 3600.0, "max_feed_deg_min": 2000.0, "center_offset_mm": [0, 0]}}
CTX = {"machine": MACHINE, "tools": {1: {"diameter": 6.0, "feed": 1800.0, "plunge": 600.0}},
       "stock": {"xmin": 0, "xmax": 90, "ymin": 0, "ymax": 60, "zmin": 0, "zmax": 12},
       "check": {"gouge_max": 0.0, "rapid_hits": 0, "events": {}, "tolerance": 0.02}}

GOOD = """(header)
G17 G90
G21
( M6 T1 )
M3 S18000
G0 Z17.000
G0 X10.000 Y10.000
G1 Z9.000 F600.000
G1 X20.000 F1800.000
G2 X30.000 Y10.000 I5.000 J0.000 K0.000
G0 Z17.000
M5
M2
"""


def codes(text, ctx=CTX):
    return {f[1] for f in gcode_verify.verify(text, ctx) if f[0] in ("error", "warning")}


class TestGcodeVerify(unittest.TestCase):
    def test_good_program_is_clean(self):
        self.assertEqual(codes(GOOD), set())

    def test_arc_radius_mismatch(self):
        self.assertIn("arc-radius", codes(GOOD.replace("I5.000 J0.000", "I4.000 J0.000")))

    def test_cut_before_spindle(self):
        self.assertIn("cut-spindle-off", codes(GOOD.replace("M3 S18000\n", "")))

    def test_spindle_above_maximum(self):
        self.assertIn("s-max", codes(GOOD.replace("S18000", "S30000")))

    def test_spindle_below_minimum(self):
        self.assertIn("s-min", codes(GOOD.replace("S18000", "S5000")))

    def test_missing_m5_and_end(self):
        found = codes(GOOD.replace("M5\nM2\n", ""))
        self.assertIn("no-m5", found)
        self.assertIn("no-end", found)

    def test_nan_word(self):
        self.assertIn("number", codes(GOOD.replace("X20.000", "Xnan")))

    def test_m6_as_command(self):
        self.assertIn("m6", codes(GOOD.replace("( M6 T1 )", "M6 T1")))

    def test_inverse_time_without_f(self):
        prog = GOOD.replace("G1 X20.000 F1800.000", "G93\nG1 X20.000 A10 F50\nG1 X21.000 A20\nG94\nG1 X22 F1800")
        self.assertIn("g93-no-f", codes(prog, dict(CTX, rotary=True)))

    def test_feed_lost_after_g93(self):
        prog = GOOD.replace("G1 X20.000 F1800.000", "G93\nG1 X20.000 A10 F50\nG94\nG1 X22")
        self.assertIn("no-feed", codes(prog, dict(CTX, rotary=True)))

    def test_inverse_time_surface_speed(self):
        """G93 F too high for the radius: the real feed at the tool point is above the tool feed."""
        prog = GOOD.replace("K0.000\n", "K0.000\nG0 A0\nG93\nG1 A90 F100\nG94\n")  # r 13.45: 2113 mm/min
        self.assertIn("surface-feed", codes(prog, dict(CTX, rotary=True)))
        slow = prog.replace("F100", "F20")  # 422 mm/min, A 1800 deg/min: within the limits
        self.assertEqual(codes(slow, dict(CTX, rotary=True)), set())

    def test_a_out_of_range(self):
        prog = GOOD.replace("G1 X20.000 F1800.000", "G93\nG1 A4000 F0.5\nG94\nG1 X22 F1800")
        self.assertIn("a-range", codes(prog, dict(CTX, rotary=True)))

    def test_z_feed_above_machine(self):
        self.assertIn("feed-z", codes(GOOD.replace("G1 Z9.000 F600.000", "G1 Z9.000 F3000.000")))

    def test_ends_low(self):
        self.assertIn("end-z-low", codes(GOOD.replace("G0 Z17.000\nM5", "M5")))

    def test_gouge_from_material_check(self):
        ctx = dict(CTX, check={"gouge_max": 0.3, "gouge_at": (1, 2), "rapid_hits": 0, "events": {}, "tolerance": 0.02})
        self.assertIn("gouge", codes(GOOD, ctx))

    def test_inch_and_unbalanced_comment(self):
        found = codes(GOOD.replace("G21", "G20").replace("(header)", "(header"))
        self.assertIn("inch", found)
        self.assertIn("comment", found)

    def test_rapid_turning_a_inside_round_stock(self):
        """Round stock R22: a G0 that turns A with the tip at R15 is reported, the same G0 at R27 is not."""
        ctx = dict(CTX, rotary=True, stock={"xmin": -5, "xmax": 65, "radius": 22.0})
        prog = ("G21\nG90\n( M6 T1 )\nM3 S18000\nG0 X5 Y0 Z27 A0\nG0 A90\nG0 Z15\nG1 Z14 F600\nG0 Z{z}\n"
                "G0 A180\nG0 Z30\nM5\nM2\n")
        self.assertIn("rapid-in-cylinder", codes(prog.format(z=15), ctx))
        self.assertNotIn("rapid-in-cylinder", codes(prog.format(z=27), ctx))


    def test_probe_z_origin_matches_the_stock_top(self):
        """Plate 10 mm on the stock top (Z 12 in the job): the touch-off must set Z22, not Z10."""
        ctx = dict(CTX, machine=dict(MACHINE, probe={"plate_thickness_mm": 10.0}))
        prog = "G21\nG90\nG91\nG38.2 Z-20 F100\nG10 L20 P1 Z{z}\nG0 Z2\nG90\n" + GOOD.split("G21\n", 1)[1]
        self.assertIn("probe-z-origin", codes(prog.format(z="10.000"), ctx))
        self.assertNotIn("probe-z-origin", codes(prog.format(z="22.000"), ctx))


if __name__ == "__main__":
    unittest.main()
