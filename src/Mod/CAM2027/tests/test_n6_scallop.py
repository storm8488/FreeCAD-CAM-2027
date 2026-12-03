# SPDX-License-Identifier: LGPL-2.1-or-later
"""E4: analytic cusp heights, cutter profiles and rotary operation settings."""

import math
import unittest

from cam2027.project import rotary
from cam2027.tools.model import ToolDefinition, ToolGeometry


def tool(kind, **geometry):
    values = dict(diameter=6.0, shank_diameter=12.0, flute_length=15.0, overall_length=50.0)
    values.update(geometry)
    return ToolDefinition("E4 cutter", kind, ToolGeometry(**values))


class TestAnalyticScallop(unittest.TestCase):
    def step(self, spec, height, radius=None):
        from cam2027.project.rotary_scallop import stepover
        return stepover(spec, height, radius)

    def test_ball_plane_and_cylinder(self):
        r, h = 3.0, 0.01
        spec = ("drop", 2 * r, r, 20.0)
        self.assertAlmostEqual(self.step(spec, h), 2 * math.sqrt(2 * r * h - h * h), places=10)
        for R in (0.1, 1.0, 5.7, 25.0, 1000.0):
            q = R + h
            alpha = math.acos(((R + r) ** 2 + q * q - r * r) / (2 * q * (R + r)))
            self.assertAlmostEqual(self.step(spec, h, R), 2 * R * alpha, places=7)

    def test_flat_cylinder_and_footprint_limit(self):
        h, R = 0.01, 25.0
        self.assertAlmostEqual(self.step(("cyl", 6.0, 20.0), h, R),
                               2 * R * math.acos(R / (R + h)), places=9)
        self.assertAlmostEqual(self.step(("cyl", 0.1, 20.0), h, R),
                               2 * R * math.asin(0.05 / (R + h)), places=9)
        self.assertAlmostEqual(self.step(("cyl", 6.0, 20.0), h), 6.0)

    def test_bull_plane_and_cylinder(self):
        c, flat, h, R = 1.0, 2.0, 0.3, 25.0
        spec = ("drop", 6.0, c, 20.0)
        self.assertAlmostEqual(self.step(spec, h), 2 * (flat + math.sqrt(2 * c * h - h * h)))
        alpha = self.step(spec, h, R) / (2 * R)
        # Exact circle equation for the corner, centre (flat, R + c).
        self.assertAlmostEqual(((R + h) * math.sin(alpha) - flat) ** 2
                               + ((R + h) * math.cos(alpha) - R - c) ** 2, c * c, places=10)

    def test_v_and_truncated_v(self):
        a, R, h = math.radians(30), 25.0, 0.01
        for tip in (0.0, 0.1):
            spec = ("cone", 6.0, a, 20.0) if not tip else ("cylcone", tip, 6.0, a)
            self.assertAlmostEqual(self.step(spec, h), tip + 2 * h * math.tan(a))
            alpha = self.step(spec, h, R) / (2 * R)
            self.assertAlmostEqual((R + h) * math.cos(alpha) - R,
                                   ((R + h) * math.sin(alpha) - tip / 2) / math.tan(a), places=10)

    def test_t11_uses_tip_ball_and_tangent_cone(self):
        spec, _ = rotary.cutter_spec(tool("taperedball", diameter=1.0, corner_radius=0.5,
                                         shank_diameter=3.175, taper_half_angle_deg=5.0))
        self.assertAlmostEqual(self.step(spec, 0.01), 2 * math.sqrt(2 * 0.5 * 0.01 - 0.01 ** 2))
        a, c, h = math.radians(5.0), 0.5, 0.8
        d = c * math.cos(a) + (h - c * (1 - math.sin(a))) * math.tan(a)
        self.assertAlmostEqual(self.step(spec, h), 2 * d)

    def test_taper_flat_ball_bull_profiles_match_ocl(self):
        from cam2027.project.rotary_scallop import profile_rise
        for tip in ("flat", "ball", "bullnose"):
            t = tool("taper", diameter=3.0, taper_tip=tip, corner_radius=0.4,
                     taper_half_angle_deg=10.0)
            spec, radius = rotary.cutter_spec(t)
            cutter = rotary.cutter_from_spec(spec)
            self.assertIn("taper", rotary.FINISH4_TOOLS)
            self.assertAlmostEqual(cutter.getRadius(), radius)
            for f in (0.01, 0.2, 0.45, 0.65, 0.9):
                d = radius * f
                self.assertAlmostEqual(profile_rise(spec, d), rotary._edge_rise(cutter, d), places=6,
                                       msg=(tip, spec, d))
            self.assertGreater(self.step(spec, 0.01, 25.0), 0)

    def test_constant_angle_bounds_smaller_local_cylinders(self):
        from cam2027.project.rotary_scallop import profile_rise
        specs = [("cyl", 6., 20.), ("drop", 6., 3., 20.), ("drop", 6., 1., 20.),
                 ("cone", 6., math.pi / 6, 20.), ("ballcone", 1., 3.175, math.radians(5))]
        h, outer = 0.01, 25.0
        for spec in specs:
            alpha = self.step(spec, h, outer) / (2 * outer)
            for R in (0.05, 0.5, 5.7, 15., 25.):
                q = R + h
                self.assertGreaterEqual(q * math.cos(alpha) - R + 1e-10,
                                        profile_rise(spec, q * math.sin(alpha)))

    def test_invalid_inputs_rejected(self):
        for h in (0., -0.01, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                self.step(("cyl", 6., 20.), h, 25.)
        for R in (0., -1., float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                self.step(("cyl", 6., 20.), 0.01, R)


class TestScallopSettings(unittest.TestCase):
    def test_defaults_and_legacy_manual_override(self):
        from cam2027.project.rotary_scallop import resolve_stepover
        spec = ("drop", 6., 3., 20.)
        # 0.3.0 : finition 4 axes à 0,001 mm par défaut (grain d'Aspire, ~3x plus long) ; 3D rotative inchangée
        for kind, height in (("rotary3d", 0.01), ("rotary4_finish", 0.001)):
            self.assertEqual(rotary.defaults(kind)["scallop_height"], height)
            self.assertEqual(rotary.defaults(kind)["stepover_mode"], "scallop")
        for p in ({"stepover": 1.23}, {"stepover": 1.23, "stepover_mode": "manual", "scallop_height": 0.01}):
            self.assertEqual(resolve_stepover(spec, p, 25.), 1.23)
        p = {"stepover": 99., "stepover_mode": "scallop", "scallop_height": 0.01}
        self.assertLess(resolve_stepover(spec, p, 25.), 0.5)
        self.assertGreater(resolve_stepover(spec, dict(p, spiral=True), 25.), resolve_stepover(spec, p, 25.))

    def test_dialog_default_manual_toggle_and_tool_change(self):
        from tests.test_nuit5_c4 import _app
        from tests.test_rotary_dialog import _round_project
        from cam2027.gui.rotarydlg import RotaryDialog
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        proj, lib = _round_project("E4 dialog", part_radius=5., stock_radius=10.)
        self.addCleanup(proj.close)
        dlg = RotaryDialog(proj, kind="rotary4_finish")
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.scallop.value(), 0.001)  # 0.3.0 : défaut de la finition 4 axes (était 0,01)
        self.assertFalse(dlg.manual_stepover.isChecked())
        self.assertFalse(dlg.stepover.isEnabled())
        auto = dlg.stepover.value()
        dlg.scallop.setValue(0.02)
        self.assertGreater(dlg.stepover.value(), auto)
        dlg.manual_stepover.setChecked(True)
        dlg.stepover.setValue(0.73)
        self.assertEqual(dlg.params()["stepover_mode"], "manual")
        self.assertEqual(dlg.params()["stepover"], 0.73)
        dlg.manual_stepover.setChecked(False)
        self.assertEqual(dlg.params()["stepover_mode"], "scallop")
        self.assertEqual(dlg.params()["stepover"], 0.73)  # persist the manual override separately from the result
        dlg.manual_stepover.setChecked(True)
        self.assertEqual(dlg.stepover.value(), 0.73)

    def test_user_t11_geometry(self):
        from tests.test_tapered_ball import _tool
        from cam2027.project.rotary_scallop import stepover
        spec, _r = rotary.cutter_spec(_tool())
        h, R, r = 0.01, 5.7, 0.5
        q = R + h
        want = 2 * R * math.acos(((R + r) ** 2 + q * q - r * r) / (2 * q * (R + r)))
        self.assertAlmostEqual(stepover(spec, h, R), want, places=9)

    def test_dialog_tool_and_pattern_refresh(self):
        from tests.test_nuit5_c4 import _app
        from tests.test_rotary_dialog import _round_project
        from cam2027.gui.rotarydlg import RotaryDialog
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        proj, lib = _round_project("E4 tool change", part_radius=5., stock_radius=10.)
        self.addCleanup(proj.close)
        dlg = RotaryDialog(proj, kind="rotary3d")
        self.addCleanup(dlg.deleteLater)
        ball = lib.search("6 mm ball end mill")[0]
        flat = lib.search("6 mm flat end mill")[0]
        dlg.asm.set_assembly(lib.assemblies_for_tool(ball.id)[0].id)
        ball_step = dlg.stepover.value()
        dlg.asm.set_assembly(lib.assemblies_for_tool(flat.id)[0].id)
        self.assertGreater(dlg.stepover.value(), ball_step)
        dlg.spiral.setCurrentIndex(1)
        self.assertAlmostEqual(dlg.stepover.value(), flat.geometry.diameter, places=5)

    def test_reopen_preserves_small_manual_step_and_legacy_mode(self):
        from tests.test_nuit5_c4 import _app
        from tests.test_rotary_dialog import _round_project
        from cam2027.gui.rotarydlg import RotaryDialog
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        proj, lib = _round_project("E4 reopen")
        self.addCleanup(proj.close)
        ball = lib.search("6 mm ball end mill")[0]
        op = proj.doc.addObject("App::FeaturePython", "OldFinish")
        rec = {"kind": "rotary4_finish", "assembly_id": lib.assemblies_for_tool(ball.id)[0].id,
               "preset_id": ball.presets[0].id, "params": {"stepover": 0.000123}}
        proj._save_registry({op.Name: rec})
        dlg = RotaryDialog(proj, op=op)
        self.addCleanup(dlg.deleteLater)
        self.assertTrue(dlg.manual_stepover.isChecked())
        self.assertAlmostEqual(dlg.stepover.value(), 0.000123, places=6)
        dlg.manual_stepover.setChecked(False)
        self.assertAlmostEqual(dlg.params()["stepover"], 0.000123, places=6)


class TestScallopOperations(unittest.TestCase):
    def project(self):
        import FreeCAD
        import Part
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library
        from tests.test_nuit5_c4 import rotary_machine

        lib = starter_library()
        for tip in ("flat", "bullnose", "ball"):
            t = lib.add_tool(tool("taper", diameter=2., corner_radius=0.3, taper_tip=tip,
                                  shank_diameter=6., taper_half_angle_deg=5.))
            t.name = "E4 " + tip
            lib.ensure_usable(t.id)
        from tests.test_tapered_ball import _tool
        for t in (tool("bullnose", corner_radius=0.8), _tool()):
            lib.add_tool(t)
            lib.ensure_usable(t.id)
        proj = Project.create("E4 cylinder", lib, rotary_machine())
        self.addCleanup(proj.close)
        obj = proj.doc.addObject("Part::Feature", "Cylinder")
        obj.Shape = Part.makeCylinder(5., 8., FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0))
        proj.create_job([obj], stock={"kind": "cylinder_x", "radius": 10., "length": 68., "x_start": -30.,
                                      "center": (0., 0.)})
        return proj

    def test_generated_spacing_recompute_cache_legacy_and_manual(self):
        from cam2027.project.rotary_scallop import stepover
        proj = self.project()
        ball = proj.library.search("6 mm ball end mill")[0]
        asm = proj.library.assemblies_for_tool(ball.id)[0]
        for kind in ("rotary3d", "rotary4_finish"):
            op, rec = rotary.add_operation(proj, kind, kind, asm.id, ball.presets[0].id,
                                            params={"sample": 2., "tilt": False})
            self.assertEqual(rec["params"]["stepover_mode"], "scallop")
            info = rec["info"]
            height = rotary.defaults(kind)["scallop_height"]  # 0.3.0 : 0,001 en finition 4 axes, 0,01 en 3D rotative
            self.assertAlmostEqual(info["computed_stepover"], stepover(rotary.cutter_spec(ball)[0], height, 5.), places=7)
            expected = math.ceil(2 * math.pi * 5. / info["computed_stepover"])
            self.assertEqual(info["lines"], expected)
            first = list(op.Gcode)
            rotary.generate(proj, op)  # cached
            self.assertEqual(first, list(op.Gcode))
            rotary.update_operation(proj, op, scallop_height=0.04)
            self.assertLess(proj.registry[op.Name]["info"]["lines"], expected)
            self.assertNotEqual(first, list(op.Gcode))
            rotary.update_operation(proj, op, stepover=1.1)
            self.assertEqual(proj.registry[op.Name]["info"]["computed_stepover"], 1.1)
            reg = proj.registry
            del reg[op.Name]["params"]["stepover_mode"]  # a pre-E4 saved record
            proj._save_registry(reg)
            rotary.generate(proj, op)
            self.assertEqual(proj.registry[op.Name]["info"]["computed_stepover"], 1.1)

    def test_each_cutter_generates_four_axis_finishing(self):
        proj = self.project()
        names = ["6 mm flat end mill", "6 mm ball end mill", "60° V-bit", "E4 flat", "E4 bullnose", "E4 ball",
                 "E4 cutter", "Tapered R0.5"]
        for name in names:
            t = proj.library.search(name)[0]
            asm = proj.library.assemblies_for_tool(t.id)[0]
            with self.subTest(tool=name):
                op, rec = rotary.add_operation(proj, "rotary4_finish", name, asm.id, t.presets[0].id,
                                                params={"sample": 2., "tilt": False, "scallop_height": 0.05})
                self.assertGreater(rec["info"]["computed_stepover"], 0.)
                self.assertGreater(len(op.Gcode), 30)
                self.assertEqual(rec["info"]["stepover_mode"], "scallop")

    def test_spiral_uses_axial_pitch_and_checks_a_travel(self):
        from cam2027.project.rotary_scallop import stepover
        proj = self.project()
        ball = proj.library.search("6 mm ball end mill")[0]
        asm = proj.library.assemblies_for_tool(ball.id)[0]
        p = {"sample": 2., "spiral": True, "stepover_mode": "scallop", "stepover": 99.}
        with self.assertRaisesRegex(ValueError, "spiral turns"):
            rotary.add_operation(proj, "rotary3d", "Short A", asm.id, ball.presets[0].id, params=p)
        proj.machine.rotary.min_deg = -100000.
        proj.machine.rotary.max_deg = 100000.
        op, rec = rotary.add_operation(proj, "rotary3d", "Helix", asm.id, ball.presets[0].id, params=p)
        step = stepover(rotary.cutter_spec(ball)[0], 0.01)
        self.assertAlmostEqual(rec["info"]["computed_stepover"], step)
        self.assertEqual(rec["info"]["turns"], math.ceil(8. / step) + 2)
        self.assertGreater(len(op.Gcode), 30)


if __name__ == "__main__":
    unittest.main()
