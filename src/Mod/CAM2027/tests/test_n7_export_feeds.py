# SPDX-License-Identifier: LGPL-2.1-or-later
"""Night 7, orchestrator decisions D1 and D2 (found by the G-code audit, ``gcode_audit.py``):

D1: a preset spindle speed below the machine minimum (the user's T11: 5000 rpm, machine 6000) is raised to the
    minimum with a warning; the export was refused. Never above the maximum.
D2: pure Z descents written at the cutting feed (FreeCAD 3D surface: Z 13 -> 5 at 1500 mm/min with a 500 mm/min
    plunge feed, export refused by a 1000 mm/min Z maximum) go out at the tool's plunge feed; ramps and XY cuts keep
    their feed."""

import os
import re
import tempfile
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector
WORD = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")


def _moves(text):
    """(line, G, start, end, F in force) of every G1 move, from absolute G90 / G94 programs."""
    pos, feed, motion, out = {}, None, None, []
    for raw in text.splitlines():
        line = re.sub(r"\(.*?\)", "", raw).split(";")[0].upper()
        words = WORD.findall(line)
        vals = {k: float(v) for k, v in words if k != "G"}
        for k, v in words:
            if k == "G" and float(v) in (0, 1, 2, 3):
                motion = int(float(v))
        if "F" in vals:
            feed = vals["F"]
        new = dict(pos, **{k: vals[k] for k in "XYZ" if k in vals})
        if motion == 1 and any(k in vals for k in "XYZ") and all(k in pos for k in "XYZ"):
            out.append((raw, dict(pos), new, feed))
        pos = new
    return out


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cam2027-n7f-")

    def project(self, machine_kw, preset_kw, part="dome"):
        from cam2027.project.machine import MachineProfile
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
        lib = starter_library()
        ball = lib.search("6 mm ball end mill")[0]
        for k, v in preset_kw.items():
            setattr(ball.presets[0], k, v)
        m = MachineProfile("n7", controller="grbl", post_processor="grbl",
                           post_processor_args="--no-show-editor --precision=3", **machine_kw)
        proj = Project.create("N7 feeds", lib, m)
        self.addCleanup(proj.close)
        step = os.path.join(self.tmp, "dome.step")
        plate = Part.makeBox(60, 40, 5)
        dome = Part.makeSphere(25.0, V(30, 20, -15)).common(Part.makeBox(60, 40, 30, V(0, 0, 5)))
        plate.fuse(dome).removeSplitter().exportStep(step)
        obj = proj.import_model(step, label="Dome").objects[0]
        job = proj.create_job([obj], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        basm = lib.assemblies_for_tool(ball.id)[0]
        proj.add_operation("surface3d", "Dome finishing", basm.id, ball.presets[0].id, base=[(job.Model.Group[0], [])],
                           params={"CutPattern": "ZigZag", "StepOver": 40, "SampleInterval": 0.5,
                                   "BoundBox": "BaseBoundBox", "FinalDepth": 5.0})
        proj.compute()
        return proj

    def export(self, proj):
        return proj.export_gcode(os.path.join(self.tmp, "out.nc"), write_sheet=False)


class TestSpindleRaisedToMinimum(_Base):
    def test_preset_below_minimum_is_raised_with_warning(self):
        proj = self.project({"spindle_min_rpm": 6000.0, "spindle_max_rpm": 24000.0}, {"spindle_rpm": 5000.0})
        res = self.export(proj)  # refused before: « spindle S5000 below minimum 6000 »
        speeds = [float(s) for s in re.findall(r"^\s*M[34]\s+S(\d+\.?\d*)", res["gcode"], re.M)]
        self.assertTrue(speeds)
        self.assertEqual(set(speeds), {6000.0})
        self.assertFalse([m for lvl, m in res["issues"] if lvl == "error"], res["issues"])
        self.assertTrue([m for lvl, m in res["issues"] if lvl == "warning" and "raised" in str(m)], res["issues"])

    def test_speed_within_range_unchanged(self):
        proj = self.project({"spindle_min_rpm": 6000.0, "spindle_max_rpm": 24000.0}, {"spindle_rpm": 18000.0})
        res = self.export(proj)
        self.assertEqual(set(float(s) for s in re.findall(r"^\s*M[34]\s+S(\d+\.?\d*)", res["gcode"], re.M)), {18000.0})
        self.assertFalse([m for lvl, m in res["issues"] if "raised" in str(m)])


class TestPureZDescentAtPlungeFeed(_Base):
    def test_descents_at_plunge_feed_cuts_unchanged(self):
        proj = self.project({"max_feed_z_mm_min": 1000.0, "max_feed_xy_mm_min": 5000.0},
                            {"feed_mm_min": 1500.0, "plunge_feed_mm_min": 500.0})
        res = self.export(proj)  # refused before: « plunge feed F1500 exceeds machine Z maximum 1000 »
        self.assertFalse([m for lvl, m in res["issues"] if lvl == "error"], res["issues"])
        moves = _moves(res["gcode"])
        descents = [m for m in moves if m[2]["Z"] < m[1]["Z"] - 1e-6 and abs(m[2]["X"] - m[1]["X"]) < 1e-9
                    and abs(m[2]["Y"] - m[1]["Y"]) < 1e-9]
        others = [m for m in moves if m not in descents]
        self.assertTrue(descents)
        self.assertTrue(all(f <= 500.0 + 1e-6 for _l, _a, _b, f in descents), descents[:3])
        # XY cuts and ramps (Z changing with X or Y): still at the cutting feed
        self.assertTrue(others)
        self.assertTrue(all(abs(f - 1500.0) < 1e-6 for _l, _a, _b, f in others), [m for m in others if m[3] != 1500][:3])
        self.assertTrue([m for lvl, m in res["issues"] if lvl == "warning" and "plunge feed" in str(m)], res["issues"])


if __name__ == "__main__":
    unittest.main()
