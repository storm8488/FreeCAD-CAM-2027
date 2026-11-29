# SPDX-License-Identifier: LGPL-2.1-or-later
"""Correctifs 4 axes K4 (2026-11-29) : vitesses réelles en G93 contrôlées (constat 26), temps des rotations rapides
de A (27), rotations rapides à l'angle équivalent le plus proche (28), portée du contrôle matière rotatif dans le
récapitulatif (29), section « A axis » de la fiche (30)."""

import math
import os
import re
import tempfile
import unittest

import FreeCAD

from cam2027.project import export as exportmod


def _machine(amin=-720.0, amax=720.0, afeed=3600.0, xy=3000.0, z=1000.0):
    from cam2027.project.machine import MachineProfile, RotaryAxis

    m = MachineProfile("K4", controller="grbl", post_processor="grbl",
                       post_processor_args="--no-show-editor --precision=3",
                       travel_x_mm=400, travel_y_mm=400, travel_z_mm=100, max_feed_xy_mm_min=xy,
                       max_feed_z_mm_min=z, acceleration_mm_s2=300, spindle_min_rpm=1000, spindle_max_rpm=24000)
    m.rotary = RotaryAxis(present=True, about="X", center_offset_mm=(0.0, 0.0), positive_direction="right_hand",
                          min_deg=amin, max_deg=amax, max_feed_deg_min=afeed)
    return m


def _rapid_a(text):
    """Rotations rapides de A : [(A avant, A après)]."""
    out, motion, a = [], None, None
    for raw in text.splitlines():
        line = re.sub(r"\(.*?\)", "", raw).strip()
        for g in re.findall(r"G(\d+)", line):
            if g in ("0", "00", "1", "01", "2", "3"):
                motion = int(g)
        m = re.search(r"A([-+]?[\d.]+)", line)
        if m:
            v = float(m.group(1))
            if motion == 0 and a is not None and abs(v - a) > 1e-9:
                out.append((a, v))
            a = v
    return out


G93_PROGRAM = """G21
G90
G54
M3 S18000
G0 X50 Y0.5 Z25 A30
G0 Z19.5
G93
G1 X50.5 Y0 Z19.5 A33 F140440
G1 X50.5 Y0 Z19.75 A33 F800
G94
G0 X5 Z25 A2.865
G93
G1 X5 Z19.75 A2.865 F57.143
G94
M5
M30
"""


class TestG93Feeds(unittest.TestCase):
    """[26] en G93, la vitesse X/Y/Z (distance × F) et celle des plongées sont comparées au profil."""

    def test_linear_speed_measured(self):
        a = exportmod.analyze_gcode(G93_PROGRAM)
        self.assertAlmostEqual(a["max_feed_g93"], math.hypot(0.5, 0.5) * 140440, delta=1.0)
        self.assertAlmostEqual(a["max_feed_z_g93"], 5.25 * 57.143, places=2)
        self.assertEqual(a["max_feed"], 0.0)  # aucun F en G94 : inchangé

    def test_verify_reports_g93_speeds(self):
        a = exportmod.analyze_gcode(G93_PROGRAM)
        text = [str(m) for _l, m in exportmod.verify(a, _machine(z=200.0))]
        self.assertTrue(any("inverse-time (G93) moves reach 99306 mm/min" in t for t in text), text)
        self.assertTrue(any("inverse-time (G93) plunges reach 300 mm/min" in t for t in text), text)

    def test_z_following_the_surface_is_not_a_plunge(self):
        """Finition rotative : Z change pendant que A tourne, X fixe ; pas une plongée (comme une rampe en G94)."""
        a = exportmod.analyze_gcode("G21\nG90\nG0 X5 Z25 A0\nG93\nG1 X5 Z19 A10 F300\nG94\n")
        self.assertEqual(a["max_feed_z_g93"], 0.0)
        self.assertAlmostEqual(a["max_feed_g93"], 6.0 * 300, places=6)

    def test_relative_g93_measured(self):
        a = exportmod.analyze_gcode("G21\nG91\nG93\nG1 X10 F1000\nG94\nG90\n")
        self.assertAlmostEqual(a["max_feed_g93"], 10000.0, places=6)

    def test_within_limits_silent(self):
        a = exportmod.analyze_gcode(G93_PROGRAM.replace("F140440", "F2000"))
        text = [str(m) for _l, m in exportmod.verify(a, _machine())]
        self.assertFalse([t for t in text if "G93" in t and "reach" in t], text)

    def test_unknown_max_feed_no_f0(self):
        m = _machine()
        m.max_feed_xy_mm_min = None
        text = [str(m) for _l, m in exportmod.verify(exportmod.analyze_gcode(G93_PROGRAM), m)]
        self.assertFalse([t for t in text if "F0 not checked" in t], text)
        self.assertTrue([t for t in text if "inverse-time (G93) moves up to 99306 mm/min" in t], text)


class TestShortestTurn(unittest.TestCase):
    """[28] une rotation rapide va à l'angle équivalent le plus proche, la suite décalée du même tour."""

    LIMITS = (-720.0, 720.0, 20.0)

    def test_pass_return(self):
        text = ("G0 Z25\nG0 X5 A2.865\nG93\nG1 X15 A357.135 Z19.5 F10\nG94\nG0 Z25\nG0 X5.000 A2.865\n"
                "G93\nG1 X15 A357.135 Z19.25 F10\nG94\nG0 Z25\nG0 A90.000\n")
        out = exportmod.shorten_a_rapids(text, self.LIMITS)
        self.assertEqual(_rapid_a(out), [(357.135, 362.865), (717.135, 450.0)])
        self.assertIn("G1 X15 A717.135 Z19.25 F10", out)  # la passe suit, même position de la pièce
        self.assertIn("G0 A450.000", out)  # même nombre de décimales

    def test_range_respected(self):
        text = "G0 Z25\nG0 A0\nG93\nG1 A700 Z19 F10\nG94\nG0 Z25\nG0 A10\nG93\nG1 A20 Z19 F10\nG94\nG0 Z25\nG0 A90\n"
        out = exportmod.shorten_a_rapids(text, self.LIMITS)
        lo_hi = [v for _a, v in _rapid_a(out)]
        self.assertEqual(lo_hi[0], 370.0)  # A730 (le plus proche de A700) sortirait de la plage : un tour de moins
        self.assertIn("G1 A380 Z19 F10", out)
        self.assertEqual(lo_hi[1], 450.0)

    def test_low_z_unchanged(self):
        """Fraise sous le Z sûr : la rotation reste celle du programme d'origine."""
        text = "G0 Z25\nG0 A350\nG0 Z15\nG0 A5\n"
        self.assertEqual(exportmod.shorten_a_rapids(text, self.LIMITS), text)
        text = "G0 Z25\nG0 A350\nG28\nG0 A5\n"  # hauteur inconnue après un retour machine
        self.assertEqual(exportmod.shorten_a_rapids(text, self.LIMITS), text)

    def test_untracked_programs_unchanged(self):
        for text in ("G0 Z25\nG0 A350\nG91\nG0 A5\n", "G0 Z25\nG0 A350\nG92 A0\nG0 A5\n"):
            self.assertEqual(exportmod.shorten_a_rapids(text, self.LIMITS), text)
        self.assertEqual(exportmod.shorten_a_rapids("G0 Z25\nG0 A350\nG0 A5\n", None), "G0 Z25\nG0 A350\nG0 A5\n")
        for text in ("G0 Z25\nG0 A350\nG9(note)1\nG0 A5\n", "G0 Z25 A350\nG0 A-12(note).9\n"):  # mot coupé
            self.assertEqual(exportmod.shorten_a_rapids(text, self.LIMITS), text)

    def test_reset_after_home_offset_or_fixture(self):
        """Après G28, G92, G54..., palpage : la suite reprend les angles d'origine (pas un tour de trop en coupe)."""
        for reset in ("G28", "G55", "G38.2 Z-5 F100", "G10 L20 P1 Z0"):
            text = "G0 Z25\nG0 A350\nG0 A5\n%s\nG0 Z25\nG93\nG1 A6 F60\nG94\n" % reset
            out = exportmod.shorten_a_rapids(text, self.LIMITS)
            self.assertIn("G0 A365", out, reset)
            self.assertIn("G1 A6 F60", out, reset)

    def test_tool_length_offset_forgets_z(self):
        text = "G0 Z15 A350\nG43.1 Z25\nG0 A5\n"  # la fraise reste à Z15
        self.assertEqual(exportmod.shorten_a_rapids(text, self.LIMITS), text)

    def test_widest_range_used(self):
        """Le nombre de tours est cherché dans toute la plage (pas seulement ±1 tour)."""
        text = "G0 Z25\nG0 A0\nG93\nG1 A1080 Z19 F10\nG94\nG0 Z25\nG0 A0\nG93\nG1 A710 Z19 F10\nG94\n"
        out = exportmod.shorten_a_rapids(text, (-1080.0, 1080.0, 20.0))
        self.assertIn("G1 A1070 Z19 F10", out)  # A0 -> A360 : la coupe tient dans la plage


class TestSheetRotary(unittest.TestCase):
    """[30] la fiche d'un programme 4 axes décrit le montage rotatif."""

    def test_section(self):
        a = exportmod.analyze_gcode(G93_PROGRAM.replace("F140440", "F2000"))
        lines = "\n".join(exportmod.rotary_setup_lines(_machine(), a))
        for text in ("## A axis", "Y0 and Z0 on the A axis", "A0: the part as modelled",
                     "right-hand rule about +X", "inverse time (G93)", "A range used: A2.865 .. A33.000",
                     "machine profile: A-720.000 .. A720.000", "3600 deg/min", "4-axis firmware"):
            self.assertIn(text, lines)

    def test_g93_without_a_is_not_wrap(self):
        a = exportmod.analyze_gcode("G21\nG90\nG0 Z25\nG0 A90\nG93\nG1 X1 F1\nG94\n")
        lines = "\n".join(exportmod.rotary_setup_lines(_machine(), a))
        self.assertIn("A positioned by rapid moves only", lines)

    def test_no_section_without_a(self):
        a = exportmod.analyze_gcode("G21\nG90\nG0 X1\n")
        self.assertEqual(exportmod.rotary_setup_lines(_machine(), a), [])


def _engrave_index_project(name):
    """Barreau dans un brut rond R22 : gravure enroulée sur tout le tour puis poche indexée à A90 (R4 api4)."""
    import Part
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    V = FreeCAD.Vector
    tmp = tempfile.mkdtemp(prefix="cam2027-k4-")
    step = os.path.join(tmp, "bar.step")
    Part.makeBox(80, 30, 30, V(0, -15, -15)).cut(Part.makeBox(30, 5, 10, V(25, 10, -5))).exportStep(step)
    lib = starter_library()
    proj = Project.create(name, lib, _machine())
    part = proj.import_model(step, label="Bar").objects[0]
    proj.create_job([part], stock={"kind": "cylinder_x", "radius": 22.0, "length": 84.0, "x_start": -2.0,
                                   "center": (0.0, 0.0)})
    flat = lib.search("3 mm flat end mill")[0]
    asm = lib.assemblies_for_tool(flat.id)[0].id
    d = proj.doc.addObject("Part::Feature", "Txt")
    d.Shape = Part.makePolygon([V(5, 1, 0), V(15, 2 * math.pi * 22 - 1, 0)])
    proj.doc.recompute()
    proj.add_wrapped_engraving("Engrave", asm, flat.presets[0].id, [(d, [])], -0.5, 0.5)
    clone = proj.job.Model.Group[0]
    side = ["Face%d" % i for i, f in enumerate(clone.Shape.Faces, 1)
            if f.Surface.__class__.__name__ == "Plane" and abs(f.BoundBox.YMin - 10) < 1e-6
            and abs(f.BoundBox.YMax - 10) < 1e-6 and abs(f.Area - 300) < 1e-3][0]
    proj.add_operation("pocket2d", "Side90", asm, flat.presets[0].id, base=[(clone, [side])],
                       params={"StepDown": 2.0, "StartDepth": 15.0, "FinalDepth": 10.0}, index_deg=90)
    return proj, tmp


class TestProjectRotary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proj, cls.tmp = _engrave_index_project("K4 rotary")
        cls.res = cls.proj.export_gcode(os.path.join(cls.tmp, "idx.nc"))

    @classmethod
    def tearDownClass(cls):
        cls.proj.close()

    def test_no_long_rapid_turn(self):
        """[28] ni la 2e passe ni l'index A90 ne refont presque un tour."""
        turns = _rapid_a(self.res["gcode"])
        self.assertTrue(turns)
        self.assertFalse([t for t in turns if abs(t[1] - t[0]) > 180.0], turns)
        self.assertIn("G0 A450.000", self.res["gcode"])

    def test_rapid_rotation_timed(self):
        """[27] la rotation de l'index compte (|450 - 357,4| à 3600 deg/min), comme les retours de passe."""
        from cam2027.project import timing

        est = timing.estimate(self.proj)
        rows = dict(est["operations"])
        self.assertAlmostEqual(rows["Index A90"], (450.0 - 357.396) / 60.0, delta=0.05)
        self.assertEqual([a for a in est["assumed"] if "A rapid" in a], [])

    def test_sheet_has_a_axis(self):
        """[30]"""
        self.assertIn("## A axis", self.res["sheet_text"])
        self.assertIn("moves with A in inverse time (G93)", self.res["sheet_text"])  # gravure enroulée

    def test_summary_rotary_scope(self):
        """[29] après un contrôle matière rotatif, le récapitulatif parle de la carte de rayon autour de A."""
        self.proj.material_check()
        stored = self.proj.last_check()
        self.assertIs(stored["rotary"], True)  # portée enregistrée dans le document
        # résultat sans défaut (celui de ce barreau n'importe pas ici) : seul le libellé est vérifié
        clean = dict(stored, events=[], gouge_max=0.0)
        self.proj.last_check = lambda: clean
        try:
            rows = exportmod.export_summary(self.proj, self.res["analysis"], self.res["issues"])
            check = [r for r in rows if r[0] == "Material and collision check"][0]
            self.assertEqual(check[1:3], ("done: no gouge or collision found (radius map around the A axis)", "ok"))
            self.proj.last_check = lambda: dict(clean, rotary=False)
            rows = exportmod.export_summary(self.proj, self.res["analysis"], self.res["issues"])
            check = [r for r in rows if r[0] == "Material and collision check"][0]
            self.assertEqual(check[1], "done: no gouge or collision found (height map, 3 axes)")
            # contrôle rotatif : rapide dans la matière noté seulement dans l'état, sans événement
            hit = dict(clean, status=dict(clean["status"], rapids="collision"))
            self.proj.last_check = lambda: hit
            rows = exportmod.export_summary(self.proj, self.res["analysis"], self.res["issues"])
            check = [r for r in rows if r[0] == "Material and collision check"][0]
            self.assertEqual(check[2:4], ("error", {"n": 1}))
        finally:
            del self.proj.last_check


class TestTimingAssumedARate(unittest.TestCase):
    def test_path_moves_records_a(self):
        import Path
        from cam2027.project import timing

        cmds = [Path.Command("G0", {"X": 0.0, "Y": 0.0, "Z": 25.0}), Path.Command("G0", {"A": 90.0}),
                Path.Command("G1", {"X": 5.0, "F": 10.0})]
        a_moves = []
        timing.path_moves(cmds, 3000.0, a_moves=a_moves)
        self.assertEqual(a_moves, [(True, 90.0, 25.0, 0.0)])


if __name__ == "__main__":
    unittest.main()
