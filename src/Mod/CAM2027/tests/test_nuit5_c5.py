# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux C5 (nuit 5, corrections de l'audit) : temps estimé des cycles de perçage, avance de plongée avec XY
répété, post refusé qui ne reste pas dans le job, export sans opération active, zéro de la fiche."""

import os
import tempfile
import unittest

import FreeCAD

from cam2027.i18n import UserError
from cam2027.project import export as exportmod
from cam2027.project import timing


def _cmd(name, **params):
    import Path

    return Path.Command(name, params)


class DrillCycleTimingTest(unittest.TestCase):
    """Constat 28 : les cycles G8x comptent leurs descentes à l'avance et leurs débourrages."""

    F = 100.0 / 60.0  # F100 mm/min, en mm/s (unité interne)

    def _feed_length(self, moves):
        return sum(sum((b - a) ** 2 for a, b in zip(p0, p1)) ** 0.5 for p0, p1, v in moves if v < 10.0)

    def test_g81_feeds_to_the_bottom(self):
        cmds = [_cmd("G0", Z=15.0), _cmd("G0", X=5.0, Y=5.0), _cmd("G98"),
                _cmd("G81", X=5.0, Y=5.0, Z=0.0, R=12.0, F=self.F), _cmd("G80")]
        moves, end = timing.path_moves(cmds, 3000.0)
        self.assertAlmostEqual(self._feed_length(moves), 12.0, places=6)
        self.assertEqual(end, [5.0, 5.0, 15.0])  # G98 : retour à la hauteur de départ

    def test_g83_pecks_and_retracts(self):
        cmds = [_cmd("G0", Z=15.0), _cmd("G0", X=5.0, Y=5.0), _cmd("G99"),
                _cmd("G83", X=5.0, Y=5.0, Z=0.0, R=12.0, Q=2.0, F=self.F), _cmd("G80")]
        moves, end = timing.path_moves(cmds, 3000.0)
        # six débourrages de 2 mm, chacun repris un peu au-dessus du fond précédent
        self.assertGreaterEqual(self._feed_length(moves), 12.0)
        self.assertGreater(sum(1 for m in moves if m[2] < 10.0), 5)
        self.assertEqual(end, [5.0, 5.0, 12.0])  # G99 : retour au plan R
        self.assertGreater(timing.plan_time(moves, 300.0), 12.0 / self.F)

    def test_g82_dwell_counted(self):
        timed = []
        cmds = [_cmd("G0", X=0.0, Y=0.0, Z=5.0), _cmd("G82", X=0.0, Y=0.0, Z=-1.0, R=2.0, P=1.5, F=self.F)]
        timing.path_moves(cmds, 3000.0, timed=timed)
        self.assertEqual(timed, [1.5])


class PlungeFeedTest(unittest.TestCase):
    """Constat 29 : une plongée écrite avec le même X Y (post grbl) compte dans l'avance Z maximale."""

    def test_plunge_with_repeated_xy(self):
        a = exportmod.analyze_gcode("G21\nG90\nG0 X82.121 Y62.121\nG0 Z14\nG1 X82.121 Y62.121 Z6 F600\n")
        self.assertEqual(a["max_feed_z"], 600.0)

    def test_horizontal_and_oblique_moves_not_counted(self):
        a = exportmod.analyze_gcode("G21\nG90\nG0 X0 Y0 Z5\nG1 Z0 F200\nG1 X10 Y0 F900\nG1 X20 Y0 Z-1 F900\n")
        self.assertEqual(a["max_feed_z"], 200.0)

    def test_unknown_position_not_counted(self):
        a = exportmod.analyze_gcode("G21\nG90\nG1 X1 Y1 Z-1 F900\n")
        self.assertEqual(a["max_feed_z"], 0.0)


class ZeroReferenceTest(unittest.TestCase):
    """Constat 32 : zéro Z et origine XY dits en clair (fiche, arrêt de changement d'outil)."""

    def bounds(self, xmin, ymin, zmin, length=84.0, width=64.0, height=11.0):
        return {"xmin": xmin, "xmax": xmin + length, "ymin": ymin, "ymax": ymin + width, "zmin": zmin,
                "zmax": zmin + height, "length": length, "width": width, "height": height}

    def test_bed_and_corner(self):
        z, xy = exportmod.zero_reference(self.bounds(0.0, 0.0, 0.0))
        self.assertEqual(z, "bottom of the stock")
        self.assertEqual(xy, "front left corner of the stock")

    def test_top_and_centre(self):
        z, xy = exportmod.zero_reference(self.bounds(-42.0, -32.0, -11.0))
        self.assertEqual(z, "top of the stock")
        self.assertEqual(xy, "centre of the stock")

    def test_offset(self):
        z, xy = exportmod.zero_reference(self.bounds(-2.0, -2.0, -3.0))
        self.assertEqual(z, "3.00 mm above the stock bottom")
        self.assertEqual(xy, "X0 2.00 mm from the left edge, Y0 2.00 mm from the front edge of the stock")

    def test_tool_change_stop_says_where(self):
        text = "(T1)\n(M6 T1)\nG1 X0\n(M6 T2)\nG1 X1\n"
        out, stops = exportmod.tool_change_stops(text, "on the stock top")
        self.assertEqual(stops, 1)
        self.assertIn("(Tool change: load T2, set Z zero again on the stock top, then resume)", out)
        self.assertLessEqual(max(len(line) for line in out.splitlines()), exportmod.GRBL_LINE_MAX)


class AstraPointsTest(unittest.TestCase):
    """Relecture d'Astra : Q quasi nul, arrêt du G86, sortie à l'avance du G89, G1 immobile, fichiers par section."""

    def test_tiny_peck_terminates(self):
        cmds = [_cmd("G0", X=0.0, Y=0.0, Z=5.0), _cmd("G83", X=0.0, Y=0.0, Z=-1.0, R=2.0, Q=1e-16, F=1.0)]
        moves, end = timing.path_moves(cmds, 3000.0)
        self.assertEqual(end, [0.0, 0.0, 5.0])

    def test_g86_dwell_and_g89_feed_out(self):
        timed = []
        cmds = [_cmd("G0", X=0.0, Y=0.0, Z=12.0), _cmd("G98"), _cmd("G86", X=0.0, Y=0.0, Z=-5.0, R=2.0, P=10.0, F=1.0)]
        timing.path_moves(cmds, 3000.0, timed=timed)
        self.assertEqual(timed, [10.0])
        cmds = [_cmd("G0", X=0.0, Y=0.0, Z=12.0), _cmd("G98"), _cmd("G89", X=0.0, Y=0.0, Z=-5.0, R=2.0, P=1.0, F=1.0)]
        moves, _end = timing.path_moves(cmds, 3000.0)
        self.assertEqual(moves[-1], ((0.0, 0.0, -5.0), (0.0, 0.0, 12.0), 1.0))

    def test_motionless_g1_not_a_plunge(self):
        a = exportmod.analyze_gcode("G21\nG90\nG0 X10 Y10 Z5\nG1 X10 Y10 Z5 F2500\n")
        self.assertEqual(a["max_feed_z"], 0.0)

    def test_split_outputs_listed(self):
        class Job(object):
            pass

        tmp = tempfile.mkdtemp(prefix="c5-split-")
        for name in ("part-Drill.nc", "part-Pocket.nc"):
            open(os.path.join(tmp, name), "w").close()
        job = Job()
        job.PostProcessorOutputFile = os.path.join(tmp, "part.nc")
        self.assertEqual(exportmod.sheet_outputs(job), [os.path.join(tmp, "part-Drill.nc"),
                                                         os.path.join(tmp, "part-Pocket.nc")])


class ProjectExportTest(unittest.TestCase):
    """Constats 28, 30, 31, 32 sur un projet réel (plaque, contour, perçage débourré)."""

    @classmethod
    def setUpClass(cls):
        from cam2027.project.machine import MachineProfile
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library
        from tests.test_pipeline import make_part

        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
        cls.tmp = tempfile.mkdtemp(prefix="c5-")
        step = os.path.join(cls.tmp, "plate.step")
        make_part(step)
        m = MachineProfile("t", controller="grbl", post_processor="grbl",
                           post_processor_args="--no-show-editor --precision=3", travel_x_mm=400, travel_y_mm=400,
                           travel_z_mm=80, max_feed_xy_mm_min=5000, max_feed_z_mm_min=1000, acceleration_mm_s2=300,
                           spindle_min_rpm=8000, spindle_max_rpm=24000)
        lib = cls.lib = starter_library()
        proj = cls.proj = Project.create("C5", lib, m)
        part = proj.import_model(step, label="Plate").objects[0]
        job = proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        clone = job.Model.Group[0]
        drill = lib.search("3 mm drill")[0]
        asm = lib.assemblies_for_tool(drill.id)[0]
        cls.drill, _rec = proj.add_operation("drilling", "Drill", asm.id, drill.presets[0].id, base=[(clone, [])],
                                             params={"PeckEnabled": True, "PeckDepth": 2.0})
        proj.compute()

    @classmethod
    def tearDownClass(cls):
        FreeCAD.closeDocument(cls.proj.doc.Name)

    def test_drill_estimate_counts_the_feed(self):
        text, _a, _i = self.proj.preview_gcode()
        feed = 100.0  # l'outil de démarrage : F100 dans le G-code
        self.assertIn("F%.2f" % feed, text)
        z, length = None, 0.0
        import re

        for line in text.splitlines():
            m = re.search(r"Z([-\d.]+)", line)
            if m and line.startswith(("G0", "G1")):  # pas le cycle d'origine recopié en commentaire
                if line.startswith("G1") and z is not None:
                    length += abs(float(m.group(1)) - z)
                z = float(m.group(1))
        est = timing.estimate(self.proj)
        self.assertGreater(length, 10.0)
        self.assertGreater(est["total"], length / feed * 60.0)

    def test_refused_post_arguments_not_kept(self):
        job = self.proj.job
        before = (job.PostProcessor, job.PostProcessorArgs)
        with self.assertRaises(UserError):
            self.proj.preview_gcode("grbl", "--no-show-editor --precison=3")
        self.assertEqual((job.PostProcessor, job.PostProcessorArgs), before)
        self.proj.preview_gcode()  # l'aperçu par défaut (fiche PDF) passe encore

    def test_no_active_operation_refused(self):
        path = os.path.join(self.tmp, "inactive.nc")
        self.drill.Active = False
        try:
            with self.assertRaises(UserError) as cm:
                self.proj.export_gcode(path)
            self.assertIn("no active operation", str(cm.exception))
            self.assertFalse(os.path.exists(path))
        finally:
            self.drill.Active = True

    def test_sheet_states_the_zero(self):
        res = self.proj.export_gcode(os.path.join(self.tmp, "sheet.nc"))
        sheet = res["sheet_text"]
        self.assertIn("- Z zero: bottom of the stock", sheet)
        self.assertIn("- XY origin: X0 2.00 mm from the left edge, Y0 2.00 mm from the front edge of the stock",
                      sheet)

    def test_pdf_sheet_output_is_the_gcode(self):
        job = self.proj.job
        old = job.PostProcessorOutputFile
        try:
            job.PostProcessorOutputFile = ""
            self.assertEqual(exportmod.sheet_outputs(job), ["(not exported yet)"])
            path = os.path.join(self.tmp, "out.nc")
            self.proj.export_gcode(path, write_sheet=False)
            self.assertEqual(exportmod.sheet_outputs(job), [path])
        finally:
            job.PostProcessorOutputFile = old


class TwoSidedInactiveTest(unittest.TestCase):
    """Constat 31 en recto-verso (point d'Astra) : une face toute désactivée n'est pas écrite, l'autre l'est ;
    les deux désactivées : refus avant d'écrire un fichier."""

    def test_inactive_side_skipped(self):
        from cam2027.project import twosided
        from tests.test_nuit_s3 import TestTwoSided

        helper = TestTwoSided("test_single_side_unchanged")
        TestTwoSided.setUpClass()
        proj, lib = helper._project("C5 two sides")
        try:
            op_a, op_b, _asm, _tool = helper._pockets(proj, lib)
            tmp = TestTwoSided.tmp
            op_a.Active = False
            out = twosided.export(proj, os.path.join(tmp, "c5.nc"))
            self.assertEqual(sorted(out), ["B"])
            self.assertFalse(os.path.exists(os.path.join(tmp, "c5-A.nc")))
            self.assertTrue(os.path.exists(os.path.join(tmp, "c5-B.nc")))
            op_b.Active = False
            with self.assertRaises(UserError) as cm:
                twosided.export(proj, os.path.join(tmp, "none.nc"))
            self.assertIn("no active operation", str(cm.exception))
            self.assertFalse([f for f in os.listdir(tmp) if f.startswith("none")])
        finally:
            proj.close()


if __name__ == "__main__":
    unittest.main()
