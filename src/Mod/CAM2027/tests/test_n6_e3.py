# SPDX-License-Identifier: LGPL-2.1-or-later
"""A speed/acceleration limits measured independently on exported blocks."""

import math
import re
import unittest
from unittest.mock import patch

from cam2027.i18n import UserError
from cam2027.project import export, rotary
from cam2027.project.machine import MachineProfile, RotaryAxis, parse_grbl_settings
from tests.test_n6_post4 import segments, project, operation


def machine(rate=600., accel=5., mode="G93"):
    m = MachineProfile("E3", controller="grbl", feed_mode_rotary=mode)
    m.rotary = RotaryAxis(present=True, max_feed_deg_min=rate)
    m.rotary.acceleration_deg_s2 = accel
    return m


def finish(text, m):
    with patch.object(export, "a_turn_limits", return_value=None):
        sections = export.limit_rotary_sections([("test", text)], m)
        return export.shorten_sections(sections, m, None)[0][1]


class TestRotaryLimits(unittest.TestCase):
    def assert_limits(self, text, rate, accel):
        previous = None
        for rapid, start, end, minutes in segments(text):
            if rapid:
                previous = None
                continue
            da = end["A"] - start["A"]
            seconds = minutes * 60.
            velocity = da / seconds
            self.assertLessEqual(abs(velocity) * 60., rate + 1e-6)
            if previous is not None:
                pv, pt = previous
                # Mean angular velocities at successive block mid-times.
                self.assertLessEqual(abs(velocity - pv), accel * (pt + seconds) / 2. + 1e-6)
            previous = velocity, seconds

    def test_near_axis_and_rounding_cap_in_both_modes(self):
        # A near-axis cut, then rounded coordinates where generator limits no longer suffice.
        source = "G21 G90\nG0 X0 Y0 Z0.0001 A0\nG93\nG1 A0.001 F999999\nA0.003 F999999\nG94\n"
        for mode in ("G93", "G94"):
            with self.subTest(mode=mode):
                result = finish(source, machine(rate=12., mode=mode))
                self.assert_limits(result, 12., 5.)
                self.assertEqual([(a, b) for _, a, b, _ in segments(source)],
                                 [(a, b) for _, a, b, _ in segments(result)])

    def test_acceleration_braking_and_direction_reversal(self):
        source = ("G21 G90\nG0 X0 Y0 Z0.1 A0\nG93\nG1 A1 F600\nA2 F600\n"
                  "A2.1 F1\nA3 F600\nA4 F600\nA3 F600\nA2 F600\nG94\n")
        for mode in ("G93", "G94"):
            result = finish(source, machine(rate=36000., accel=0.1, mode=mode))
            self.assert_limits(result, 36000., 0.1)
            for old, new in zip(segments(source), segments(result)):
                self.assertGreaterEqual(new[3] + 1e-10, old[3])

    def test_unchanged_without_both_grbl_a_limits(self):
        """Décision de l'utilisateur : plafond et lissage seulement si le profil donne $113 ET $123 ; sinon
        G-code inchangé (anciens profils, anciens tests)."""
        source = "G0 X0 Y0 Z0 A0\nG93\nG1 A1 F999999\nA2 F999999\nG94\n"
        for rate, accel in ((None, None), (3600., None), (None, 30.)):
            m = machine(rate, accel)
            self.assertEqual(export.limit_rotary_feed(source, m.rotary), source, (rate, accel))
            self.assertEqual(export.limit_rotary_sections([("op", source)], m), [("op", source)], (rate, accel))
        self.assert_limits(finish(source, machine(3600., 30.)), 3600., 30.)

    def test_rapid_pause_linear_and_duplicate_preserve_geometry_and_comments(self):
        source = ("G90 G21\nG0 X0 Y0 Z1 A720\nG93 (keep F999)\nG1 A721 F900\n"
                  "A721 F900 ; duplicate\nX1 F100\nA722 F900\nM0\nA723 F900\n"
                  "G0 Z20\nG1 A724 F900\nG94\nG1 Z21 F100\n")
        result = finish(source, machine())
        strip_f = lambda text: re.sub(r"F[-+]?\d*\.?\d+", "F", text)
        self.assertEqual(strip_f(result), strip_f(source))
        self.assertIn("(keep F999)", result)
        self.assertIn("G1 Z21 F100", result)
        self.assert_limits(result, 600., 5.)

    def test_unsupported_positions_fail_closed(self):
        for source in ("G93\nG1 A1 F20", "G0 A0\nG91\nG93\nG1 A1 F20",
                       "G0 A0\nG20\nG93\nG1 A1 F20", "G0 A0\nG93\nG2 A1 F20",
                       "G0 A0\nG93\nG1 A1", "G0 A0\nG92 A0\nG93\nG1 A1 F20"):
            with self.subTest(source=source), self.assertRaises(UserError):
                finish(source, machine())

    def test_invalid_limits_are_not_silently_replaced(self):
        source = "G0 A0\nG93\nG1 A1 F20\nG94\n"
        for value in (0., -1., float("nan"), float("inf")):
            for rate, accel in ((value, 1.), (600., value)):
                with self.subTest(rate=rate, accel=accel), self.assertRaises(UserError):
                    finish(source, machine(rate, accel))

    def test_three_axis_code_is_unchanged(self):
        source = "G90 G21 G94\nG0 X0 Y0 Z10\nG1 Z0 F100\nX10 F300\nM30\n"
        self.assertEqual(finish(source, machine()), source)

    def test_compact_modal_gcode_is_limited(self):
        source = "G90G21\nG0X0Y0Z0A0\nG93G1A1F999999\nA2F999999\nG94\n"
        self.assert_limits(finish(source, machine(rate=12.)), 12., 5.)

    def test_machine_coordinate_cut_is_refused(self):
        source = "G0 A0\nG93\nG53 G1 A1 F999999\nG94\n"
        with self.assertRaises(UserError):
            finish(source, machine())

    def test_feed_below_grbl_numeric_resolution_is_refused(self):
        # Grbl read_float retains eight digits, including the zero before the decimal:
        # F0.00000002 would therefore be read as F0, despite being positive in Python.
        source = "G0 A0\nG93\nG1 A100 F1\nG94\n"
        with self.assertRaises(UserError):
            finish(source, machine(rate=0.000004))

    def test_generated_near_axis_path(self):
        source = "\n".join(rotary.gcode_lines(
            [("rapid", 0., 0., 5.), ("plunge", 0., 0., -19.99),
             ("cut", 0., 20. * math.pi, -19.99)], 20., (0., 0.), 1., 300., 100.))
        for mode in ("G93", "G94"):
            self.assert_limits(finish(source, machine(rate=30., accel=1., mode=mode)), 30., 1.)

    def test_real_post_rounding_and_export_pipeline(self):
        proj, _source = project("E3 export")
        self.addCleanup(proj.close)
        proj.machine.rotary.acceleration_deg_s2 = 0.2
        operation(proj, "rotary4_finish")
        for mode in ("G93", "G94"):
            proj.machine.feed_mode_rotary = mode
            text, analysis, issues = proj.preview_gcode()
            self.assertFalse([str(msg) for level, msg in issues if level == "error"])
            self.assert_limits(text, proj.machine.rotary.max_feed_deg_min, 0.2)


class TestRotaryProfile(unittest.TestCase):
    def test_acceleration_roundtrip_and_old_profile(self):
        m = MachineProfile("E3", rotary={"acceleration_deg_s2": 12.5})
        self.assertEqual(MachineProfile.from_dict(m.to_dict()).rotary.acceleration_deg_s2, 12.5)
        self.assertIsNone(MachineProfile.from_dict({"name": "old", "rotary": {}}).rotary.acceleration_deg_s2)

    def test_import_grbl_a_limits(self):
        self.assertEqual(parse_grbl_settings("$113=720\n$123=12.5"),
                         {"rotary.max_feed_deg_min": 720., "rotary.acceleration_deg_s2": 12.5})
        self.assertEqual(parse_grbl_settings("$113=0\n$123=-1"), {})


if __name__ == "__main__":
    unittest.main()
