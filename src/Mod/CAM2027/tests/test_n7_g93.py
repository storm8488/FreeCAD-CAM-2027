# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 7, constat C154 (décision Q6) : l'export du projet carpe 4 axes était refusé, « des plongées en temps inverse
(G93) atteignent 1813 mm/min, au-delà du maximum Z de la machine 1000 ».

Cause : la conversion G93 est juste (F = 1 / durée, distance linéaire + arc au rayon de coupe, vérifié ci-dessous à la
main) ; l'ébauche 4 axes remonte en Z seul à l'avance de coupe (1800 mm/min, 1813 après l'arrondi du post à 3
décimales), au-delà du maximum Z du profil. Décision : l'avance de ces mouvements en Z seul est plafonnée au maximum Z
du profil et un avertissement le dit ; l'export n'est plus refusé."""

import math
import unittest

from cam2027.project import export as exportmod


def _machine(z=1000.0):
    from cam2027.project.machine import MachineProfile, RotaryAxis

    m = MachineProfile("G93", controller="grbl", post_processor="grbl",
                       post_processor_args="--no-show-editor --precision=3", max_feed_xy_mm_min=5000.0,
                       max_feed_z_mm_min=z)
    m.rotary = RotaryAxis(present=True, about="X", center_offset_mm=(0.0, 0.0), positive_direction="right_hand",
                          min_deg=-3600.0, max_deg=3600.0, max_feed_deg_min=2000.0)
    return m


def _g1(lines):
    """[(X, A, Z, F)] des lignes G1 de ``wrap_moves``."""
    import re

    out = []
    for ln in lines:
        if ln.startswith("G1"):
            w = dict((k, float(v)) for k, v in re.findall(r"([XAZF])(-?\d+\.?\d*)", ln))
            out.append((w["X"], w["A"], w["Z"], w["F"]))
    return out


class TestInverseTimeByHand(unittest.TestCase):
    """F = 1 / durée (min) ; durée = longueur parcourue au rayon de coupe / avance, calculée ici à la main."""

    R = 20.0

    def test_plunge(self):
        from cam2027.project import wrap

        lines = wrap.wrap_moves([("rapid", 0.0, 0.0, 5.0), ("plunge", 0.0, 0.0, -2.0)], self.R, (0.0, 0.0), 1,
                                1800.0, 600.0)
        (x, a, z, f), = _g1(lines)
        # de Z = R + 5 (rapide) à R - 2 : 7 mm à 600 mm/min = 7 / 600 min, F = 600 / 7
        self.assertAlmostEqual(f, 600.0 / 7.0, places=3)
        self.assertAlmostEqual(abs(z - (self.R + 5.0)) * f, 600.0, delta=0.01)  # vitesse Z réelle = avance

    def test_combined_linear_and_angular(self):
        from cam2027.project import wrap

        # 3 mm en X et 10 mm déroulés en Y (à la surface du brut) à 1 mm sous la surface : l'arc au rayon de coupe
        # (19 mm) mesure 10 × 19 / 20 = 9,5 mm ; longueur = √(3² + 9,5²) ; durée = longueur / 1000 mm/min
        moves = [("rapid", 0.0, 0.0, 5.0), ("plunge", 0.0, 0.0, -1.0), ("cut", 3.0, 10.0, -1.0)]
        lines = wrap.wrap_moves(moves, self.R, (0.0, 0.0), 1, 1000.0, 300.0)
        cuts = _g1(lines)[1:]
        minutes = sum(1.0 / f for _x, _a, _z, f in cuts)
        self.assertAlmostEqual(minutes, math.hypot(3.0, 9.5) / 1000.0, delta=1e-6)
        self.assertAlmostEqual(cuts[-1][1], math.degrees(10.0 / self.R), places=3)


#: remontée en Z seul à 1800 mm/min (C154 : 0,067 mm × F27057,383 = 1813 mm/min), rotation non touchée
CARP = """G21
G90
M3 S12000
G0 X144.5 Y0 Z30 A165.246
G93
G1 X144.500 Z13.475 A165.246 F30.000
G1 X144.375 Z13.475 A165.246 F14400.000
G1 X144.375 Z13.542 A165.246 F27057.383 (rise)
G1 X144.000 Z13.542 A170.000 F300.000
G1 X144.000 Z13.000 A170.000 F2000
G94
M30
"""


class TestPlungeCap(unittest.TestCase):
    """Les mouvements G93 en Z seul plus rapides que le maximum Z du profil sont ralentis à ce maximum."""

    def test_capped_and_warned(self):
        sections, issues = exportmod.limit_g93_plunges([("Op", CARP)], _machine())
        text = sections[0][1]
        analysis = exportmod.analyze_gcode(text)
        self.assertLessEqual(analysis["max_feed_z_g93"], 1000.0)
        self.assertGreater(analysis["max_feed_z_g93"], 999.0)  # ralenti juste ce qu'il faut
        self.assertIn("G1 X144.375 Z13.542 A165.246 F14925.373 (rise)", text)  # 1000 / 0,067, arrondi vers le bas
        self.assertIn("F300.000", text)  # X, Z et A ensemble : pas une plongée
        self.assertIn("F14400.000", text)  # X seul
        self.assertIn("F30.000", text)  # plongée sous le maximum : 16,525 mm × 30 = 496 mm/min
        self.assertFalse([m for lvl, m in exportmod.verify(analysis, _machine()) if lvl == "error"])
        (level, msg), = issues
        self.assertEqual(level, "warning")
        self.assertIn("1000", str(msg))
        self.assertIn("1813", str(msg))

    def test_within_limits_unchanged(self):
        sections, issues = exportmod.limit_g93_plunges([("Op", CARP)], _machine(z=3000.0))
        self.assertEqual(sections[0][1], CARP)
        self.assertEqual(issues, [])

    def test_unknown_limit_unchanged(self):
        m = _machine()
        m.max_feed_z_mm_min = None
        sections, issues = exportmod.limit_g93_plunges([("Op", CARP)], m)
        self.assertEqual(sections[0][1], CARP)
        self.assertEqual(issues, [])


class TestProjectExportNotRefused(unittest.TestCase):
    """Projet 4 axes dont les plongées dépassent le maximum Z du profil : export accepté, avertissement (Q6)."""

    def test_rotary_plunges_capped(self):
        from cam2027.project import rotary
        from test_rot_k1 import box_project

        proj, asm, ball = box_project("N7 G93 plunge cap")
        self.addCleanup(proj.close)
        m = proj.machine
        m.max_feed_z_mm_min = 50.0  # sous l'avance de plongée du réglage : chaque plongée G93 dépasse
        proj.set_machine(m)
        rotary.add_operation(proj, "rotary3d", "Finish", asm.id, ball.presets[0].id,
                             params={"stepover": 4.0, "sample": 1.0})
        text, analysis, issues = proj.preview_gcode()
        self.assertFalse([str(msg) for lvl, msg in issues if lvl == "error"], issues)
        self.assertLessEqual(analysis["max_feed_z_g93"], 50.0)
        self.assertTrue([msg for lvl, msg in issues if lvl == "warning" and "50" in str(msg) and "G93" in str(msg)],
                        issues)


if __name__ == "__main__":
    unittest.main()
