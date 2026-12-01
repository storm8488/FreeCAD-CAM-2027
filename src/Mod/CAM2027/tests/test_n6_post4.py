# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6: exported rotary programs and first-approach/model regressions."""

import math
import os
import re
import tempfile
import unittest

import FreeCAD
import Part

from cam2027.project import export, rotary
from cam2027.project.machine import MachineProfile, RotaryAxis
from cam2027.project.project import Project, ExportBlocked
from cam2027.tools.library import starter_library


def project(name="N6 post"):
    lib = starter_library()
    machine = MachineProfile("N6 Grbl ESP32", controller="grbl", post_processor="grbl",
                             post_processor_args="--no-show-editor --precision=4",
                             travel_x_mm=400., travel_y_mm=400., travel_z_mm=130.,
                             max_feed_xy_mm_min=5000., max_feed_z_mm_min=3000.)
    machine.rotary = RotaryAxis(present=True, about="X", center_offset_mm=(0., 0.),
                                positive_direction="right_hand", min_deg=-100000., max_deg=100000.,
                                max_feed_deg_min=3600., chuck_diameter_mm=100.)
    proj = Project.create(name, lib, machine)
    obj = proj.doc.addObject("PartDesign::Feature", "Cylinder")
    obj.Shape = Part.makeCylinder(8., 12., FreeCAD.Vector(), FreeCAD.Vector(1, 0, 0))
    proj.create_job([obj], stock={"kind": "cylinder_x", "radius": 10., "length": 52.,
                                  "x_start": -20., "center": (0., 0.)})
    return proj, obj


def operation(proj, kind):
    tool = proj.library.search("6 mm flat end mill" if kind == "rotary4_rough" else "6 mm ball end mill")[0]
    params = {"stepover": 3., "sample": 2.}
    if kind == "rotary4_finish":
        params["tilt"] = False
    return rotary.add_operation(proj, kind, kind, proj.library.assemblies_for_tool(tool.id)[0].id,
                                tool.presets[0].id, params=params)[0]


class TestModelRevision(unittest.TestCase):
    def test_reopened_model_is_not_stale(self):
        proj, _source = project()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "roundtrip.FCStd")
            op = operation(proj, "rotary4_finish")
            name = op.Name
            proj.save(path)
            proj.close()
            proj = Project.open(path)
            try:
                self.assertIn(proj.operation_state(proj.doc.getObject(name)), ("computed", "warning"))
            finally:
                proj.close()

    def test_model_edit_marks_all_3d_rotary_paths_stale_and_blocks_export(self):
        for kind in ("rotary4_rough", "rotary4_finish", "rotary3d"):
            with self.subTest(kind=kind):
                proj, source = project()
                try:
                    op = operation(proj, kind)
                    self.assertIn(proj.operation_state(op), ("computed", "warning"))
                    # Same bounding box, different relief: a local pocket in the top of the cylinder.
                    source.Shape = source.Shape.cut(Part.makeBox(3., 4., 4., FreeCAD.Vector(4., -2., 6.)))
                    proj.doc.recompute()
                    self.assertEqual(proj.operation_state(op), "stale")
                    with tempfile.TemporaryDirectory() as tmp:
                        path = os.path.join(tmp, "stale.nc")
                        with self.assertRaises(ExportBlocked):
                            proj.export_gcode(path)
                        self.assertFalse(os.path.exists(path))
                    proj.compute()
                    self.assertIn(proj.operation_state(op), ("computed", "warning"))
                    self.assertFalse(rotary.export_issues(proj))
                finally:
                    proj.close()


def segments(text):
    """Independent modal reader: (rapid, start XYZA, end XYZA, duration in minutes)."""
    pos = dict.fromkeys("XYZA", 0.)
    inverse, motion, feed = False, 0, None
    for raw in text.splitlines():
        code = re.sub(r"\([^)]*\)", "", raw.split(";")[0])
        words = [(k.upper(), float(v)) for k, v in re.findall(r"([A-Za-z])([-+]?\d*\.?\d+)", code)]
        values = dict(words)
        for key, value in words:
            if key == "G":
                if value in (0, 1):
                    motion = int(value)
                elif value in (93, 94):
                    inverse = value == 93
        feed = values.get("F", feed)
        if not any(k in values for k in pos):
            continue
        end = {k: values.get(k, v) for k, v in pos.items()}
        distance = math.sqrt(sum((end[k] - pos[k]) ** 2 for k in pos))
        duration = 0. if motion == 0 else (1. / feed if inverse else distance / feed)
        yield motion == 0, pos, end, duration
        pos = end


class TestMixedFeed(unittest.TestCase):
    def test_surface_speed_at_cutting_radius(self):
        # R20 stock, cutting at R15: a bare F300 in G94 would be far too slow.
        moves = [("rapid", 0., 0., 5.), ("plunge", 0., 0., -5.),
                 ("cut", 10., 20. * math.pi, -5.)]
        source = "\n".join(rotary.gcode_lines(moves, 20., (0., 0.), 1., 300., 100.))
        result = export.mixed_rotary_feed(source)
        checked = 0
        for rapid, a, b, dt in segments(result):
            if not rapid and b["A"] != a["A"]:
                length = math.hypot(b["X"] - a["X"], 15. * math.radians(b["A"] - a["A"]))
                self.assertAlmostEqual(length / dt, 300., delta=0.1)
                checked += 1
        self.assertGreater(checked, 50)

    def test_unsafe_conversion_refused_and_comments_preserved(self):
        from cam2027.i18n import UserError
        for code in ("G93\nG1 A10 F2", "G0 A0\nG91\nG93\nG1 A10 F2",
                     "G0 A0\nG93\nG2 A10 F2", "G0 A0\nG93\nG1 A10"):
            with self.subTest(code=code), self.assertRaises(UserError):
                export.mixed_rotary_feed(code)
        result = export.mixed_rotary_feed("G0 A0\nG93 (keep G93 F999)\nG1 A10 F2 ; F999\nG94\n")
        self.assertIn("G94 (keep G93 F999)", result)
        self.assertIn("F20.0000 ; F999", result)

    def test_duplicate_point_keeps_modal_words(self):
        # The zero-length block carries the G1 that the next block relies on (modal motion).
        result = export.mixed_rotary_feed("G0 X0 Y0 Z5 A0\nG93\nG1 X0 Y0 Z5 A0 F100\nX0 Y0 Z4 A10 F50\nG94\n")
        moves = list(segments(result))
        self.assertFalse(moves[-1][0], result)
        self.assertNotIn("G93", result)

    def test_semicolon_inside_parenthesis_comment(self):
        result = export.mixed_rotary_feed("G0 X0 Y0 Z5 A0\n(op; 1) G93\n(op; 2) G1 A10 F2\nG94\n")
        self.assertIn("(op; 2) G1 A10 F20.0000", result)
        self.assertNotIn("G93", result)

    def test_feed_undefined_after_inverse_time_section_is_refused(self):
        # Grbl clears F when leaving G93: rewriting G93 to G94 must not hide a following G1 without F.
        from cam2027.i18n import UserError
        for code in ("G0 X0 Y0 Z5 A0\nG93\nG1 A10 F2\nG94\nG1 Z0\n",
                     "G0 X0 Y0 Z5 A0\nG93\nF10\nG1 A10 F2\n"):
            with self.subTest(code=code), self.assertRaises(UserError):
                export.mixed_rotary_feed(code)
        result = export.mixed_rotary_feed("G0 X0 Y0 Z5 A0\nG93\nG1 A10 F2\nG94\nG1 Z0 F300\n")
        self.assertIn("G1 Z0 F300", result)

    def test_existing_g94_setting_preserves_surface_time_and_a_limits(self):
        proj, _source = project()
        self.addCleanup(proj.close)
        proj.machine.feed_mode_rotary = "G94"
        for radius, offset, sign in ((10., 0., 1.), (40., 3., -1.), (2., 0., 1.)):
            with self.subTest(radius=radius, offset=offset, sign=sign):
                moves = [("rapid", 0., 0., 5., offset), ("plunge", 0., 0., -1., offset),
                         ("cut", 10., 4 * math.pi * radius, -1., offset),
                         ("rapid", 10., 4 * math.pi * radius, 5., offset)]
                # The zero-offset branch takes four-element moves.
                if not offset:
                    moves = [m[:4] for m in moves]
                source = "G21 G90 G54\nM3 S12000\n" + "\n".join(rotary.gcode_lines(
                    moves, radius, (0., 0.), sign, 600., 120., max_a_rate=900.)) + "\nM5\nM2\n"
                result = export.shorten_sections([("test", source)], proj.machine, proj.job)[0][1]
                self.assertNotIn("G93", result)
                a, b = list(segments(source)), list(segments(result))
                self.assertEqual(len(a), len(b))
                for old, new in zip(a, b):
                    self.assertEqual(old[:3], new[:3])
                    self.assertAlmostEqual(old[3], new[3], delta=max(1e-8, old[3] * 1e-4))
                    if not new[0] and new[3] > 0:
                        self.assertLessEqual(abs(new[2]["A"] - new[1]["A"]) / new[3], 900. + 1e-4)
                analysis = export.analyze_gcode(result)
                self.assertLessEqual(analysis["max_a_rate"], 900. + 1e-4)
                self.assertFalse([str(m) for level, m in export.verify(analysis, proj.machine) if level == "error"])
                self.assertIn("G94", "\n".join(export.rotary_setup_lines(proj.machine, analysis)))


class TestFirstApproach(unittest.TestCase):
    def test_legacy_rotary_enters_above_chuck_before_any_xy_or_a(self):
        proj, _source = project()
        self.addCleanup(proj.close)
        op = operation(proj, "rotary3d")
        code = "\n".join(rotary.generate(proj, op)[0])
        first = next(segments(code))
        self.assertTrue(first[0])
        self.assertGreaterEqual(first[2]["Z"], 50. + rotary.KEEPOUT_MARGIN)

    def test_indexed_rotation_clears_chuck(self):
        from cam2027.project import indexing
        proj, _source = project()
        self.addCleanup(proj.close)
        self.assertGreaterEqual(indexing.rotation_height(proj, proj.job), 52.)

    def test_wrapped_engraving_enters_above_chuck(self):
        proj, _source = project()
        self.addCleanup(proj.close)
        tool = proj.library.search("6 mm ball end mill")[0]
        draw = proj.doc.addObject("Part::Feature", "Drawing")
        draw.Shape = Part.makePolygon([FreeCAD.Vector(2, 0, 0), FreeCAD.Vector(10, 8, 0)])
        op, _rec = proj.add_wrapped_engraving("Wrap", proj.library.assemblies_for_tool(tool.id)[0].id,
                                             tool.presets[0].id, [(draw, [])], -1., 1.)
        first = next(segments("\n".join(proj._generate_wrap(op))))
        self.assertGreaterEqual(first[2]["Z"], 52.)

    def test_material_check_reports_chuck_and_holder_on_first_descent(self):
        from unittest.mock import patch
        from cam2027.project import sim_rotary
        proj, _source = project()
        self.addCleanup(proj.close)
        op = operation(proj, "rotary4_finish")
        asm, tool, holder = proj.library.resolve_assembly(proj.registry[op.Name]["assembly_id"])
        tool.geometry.flute_length = 4.
        tool.geometry.shoulder_length = 4.
        asm.stickout = 5.
        for x, z, event in ((-19., 20., "clamp"), (6., 2., "holder")):
            with self.subTest(event=event):
                # Imported/edited program: do not regenerate away the unsafe first plunge.
                op.Gcode = ["G94", "G0 Z60", "G0 X%g Y0 A0" % x, "G1 Z%g F120" % z, "G0 Z60"]
                proj.doc.recompute()
                with patch.object(proj, "compute"):
                    report = sim_rotary.material_check(proj, resolution=1.)
                events = report["collisions"]["events"]
                self.assertIn(event, [e[0] for e in events], events)
                self.assertTrue(any(level == "error" for level, _message in proj.collision_issues()))

    def _entry_events(self, states, carve=None):
        from cam2027.project import sim_rotary
        proj, _source = project()
        self.addCleanup(proj.close)
        op = operation(proj, "rotary4_finish")
        asm, tool, holder = proj.library.resolve_assembly(proj.registry[op.Name]["assembly_id"])
        tool.geometry.flute_length = 4.
        tool.geometry.shoulder_length = 4.
        asm.stickout = 30.
        stock, center, _sign = sim_rotary.rotary_stock(proj, 1.)
        if carve is not None:
            stock.r[:, carve(stock.ts)] = 3.
        return sim_rotary.first_approach_collisions(proj, stock, center, op, asm, tool, holder, states, None)

    def test_entry_shank_checks_the_stock_at_the_plunge_angle_only(self):
        # A flat already cut on top (A = 0, R3 over +-30 deg), full R10 underneath: the shank 4 mm above the tip
        # plunged into the flat is far from the material left on the other side.
        import numpy as np
        states = [(True, (6., 0., 60., 0.)), (True, (6., 0., 12., 0.)), (False, (6., 0., 3.5, 0.))]
        self.assertEqual(self._entry_events(states, lambda ts: np.abs(np.mod(ts + math.pi, 2 * math.pi) - math.pi)
                                            < math.radians(30.)), [])
        # Same plunge into the full stock: the shank rubs.
        self.assertIn("flute_length", [e[0] for e in self._entry_events(states)])

    def test_entry_ramp_is_checked_down_to_its_lowest_point(self):
        # Ramped descent (A turns while Z goes down): the check must not stop after the first step in the air.
        states = [(True, (6., 0., 60., 0.)), (True, (6., 0., 12., 0.)), (False, (6., 0., 11., 0.05)),
                  (False, (6., 0., 9., 0.1)), (False, (6., 0., 7., 0.15)), (False, (6., 0., 3., 0.2))]
        self.assertIn("flute_length", [e[0] for e in self._entry_events(states)])


FIGURINE = os.environ.get("CAM2027_N6_FIGURINE", r"C:\Users\damou\AppData\Local\Claude-Data\claude_pzs8sxrjxfjjc\side-session-notes\local_1b6a2a22-0ca4-416f-bece-1ed370ba0168\figurine.stl")


class TestExportedOperations(unittest.TestCase):
    def test_spiral_and_tool_changes(self):
        proj, _source = project()
        self.addCleanup(proj.close)
        operation(proj, "rotary4_rough")
        op = operation(proj, "rotary3d")
        rotary.update_operation(proj, op, spiral=True)
        for mode in ("G93", "G94"):
            proj.machine.feed_mode_rotary = mode
            text, analysis, issues = proj.preview_gcode()
            self.assertFalse([str(msg) for level, msg in issues if level == "error"])
            self.assertGreater(analysis["pauses"], 0)
            self.assertEqual(analysis["tool_changes"], 0)
            self.assertGreater(analysis["bbox"]["A"][1], 720.)
            for rapid, a, b, _dt in segments(text):
                if not rapid:
                    self.assertGreaterEqual(b["A"] - a["A"], -0.0001)
                    self.assertLessEqual(b["A"] - a["A"], 2.001)

    def test_cylinder(self):
        self._matrix(False)

    @unittest.skipUnless(os.path.isfile(FIGURINE), "set CAM2027_N6_FIGURINE to the user's STL")
    def test_original_figurine(self):
        self._matrix(True)

    def _matrix(self, figurine):
        proj, source = project("N6 figurine" if figurine else "N6 cylinder")
        self.addCleanup(proj.close)
        if figurine:
            import Mesh
            mesh = Mesh.Mesh(FIGURINE)
            bb = mesh.BoundBox
            scale = min(12. / bb.ZLength, 12. / math.hypot(bb.XLength, bb.YLength))
            # Stand the unmodified mesh along X, centre Y/Z, fit inside this small test stock.
            m = FreeCAD.Matrix()
            m.A11, m.A12, m.A13, m.A14 = 0., 0., scale, -bb.ZMin * scale
            m.A21, m.A22, m.A23, m.A24 = scale, 0., 0., -bb.Center.x * scale
            m.A31, m.A32, m.A33, m.A34 = 0., scale, 0., -bb.Center.y * scale
            del mesh
            imported = proj.import_model(FIGURINE, matrix=m).objects[0]
            # Replace the simple model through the job API, retaining the round stock.
            proj.job.Model.Group = [imported]
            proj.doc.recompute()
        tool = proj.library.search("6 mm flat end mill")[0]
        asm = proj.library.assemblies_for_tool(tool.id)[0]
        draw = proj.doc.addObject("Part::Feature", "Drawing")
        draw.Shape = Part.makePolygon([FreeCAD.Vector(x, y, 0) for x, y in
                                       ((2, 0), (10, 0), (10, 10), (2, 10), (2, 0))])
        for kind in ("rotary4_rough", "rotary4_finish", "rotary3d", "wrap_contour", "wrap_pocket",
                     "wrap_engrave", "indexed"):
            with self.subTest(model="figurine" if figurine else "cylinder", kind=kind):
                if kind == "wrap_engrave":
                    op, _rec = proj.add_wrapped_engraving(kind, asm.id, tool.presets[0].id,
                                                         [(draw, [])], -1., 1.)
                elif kind.startswith("wrap_"):
                    op, _rec = rotary.add_operation(proj, kind, kind, asm.id, tool.presets[0].id,
                                                    base=[(draw, [])], params={"step_down": 1., "depth": -1.})
                elif kind == "indexed":
                    line = proj.doc.addObject("Part::Feature", "IndexDrawing")
                    line.Shape = Part.makePolygon([FreeCAD.Vector(2, 8, 0), FreeCAD.Vector(10, 8, 0)])
                    op, _rec = proj.add_operation("engrave", kind, asm.id, tool.presets[0].id,
                                                  base=[(line, ["Edge1"])], index_deg=90.,
                                                  params={"StartDepth": 8., "FinalDepth": 7., "StepDown": 1.})
                    proj.compute()
                else:
                    op = operation(proj, kind)
                try:
                    for mode in ("G93", "G94"):
                        proj.machine.feed_mode_rotary = mode
                        with tempfile.TemporaryDirectory() as tmp:
                            result = proj.export_gcode(os.path.join(tmp, kind + ".nc"))
                            with open(result["files"][0], encoding="utf-8") as fp:
                                text = fp.read()
                            analysis = result["analysis"]
                            self.assertIn("A", analysis["axes"])
                            self.assertIn("G54", analysis["fixtures"])
                            self.assertEqual(analysis["units"], "mm")
                            self.assertTrue(analysis["program_end"])
                            self.assertFalse(analysis["spindle_on_at_end"])
                            self.assertTrue(analysis["spindle_speeds"])
                            self.assertEqual(analysis["tool_changes"], 0)
                            self.assertFalse(set(analysis["codes"]) - export.GRBL_ALLOWED)
                            for key in ("bad_lines", "long_lines", "undefined_feed", "g93_missing_f", "cut_spindle_off"):
                                self.assertEqual(analysis[key], 0, key)
                            self.assertIn("## A axis", result["sheet_text"])
                            self.assertIn("A range used", result["sheet_text"])
                            self.assertLessEqual(analysis["max_a_step"], 45.)
                            if mode == "G94":
                                self.assertNotIn("G93", analysis["codes"])
                            moves = list(segments(text))
                            self.assertTrue(any(not rapid for rapid, _a, _b, _dt in moves))
                            for rapid, a, b, _dt in moves:
                                if rapid and abs(b["A"] - a["A"]) > 1e-6:
                                    self.assertGreaterEqual(a["Z"], 10. - 1e-4)
                                    self.assertGreaterEqual(b["Z"], 10. - 1e-4)
                            proj.machine.rotary.present = False
                            self.assertTrue(any(level == "error" and "no rotary axis" in str(msg)
                                                for level, msg in export.verify(analysis, proj.machine)))
                            proj.machine.rotary.present = True
                            limit = proj.machine.rotary.max_deg
                            proj.machine.rotary.max_deg = analysis["bbox"]["A"][0] - 1.
                            self.assertTrue(any(level == "error" and "A range" in str(msg)
                                                for level, msg in export.verify(analysis, proj.machine)))
                            proj.machine.rotary.max_deg = limit
                finally:
                    proj.remove_operation(op)


if __name__ == "__main__":
    unittest.main()
