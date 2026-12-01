# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, lot A : défauts trouvés par la matrice et le fuzz 4 axes, chacun reproduit avant correction."""

import unittest

import FreeCAD


class TestShortFluteToolBit(unittest.TestCase):
    """Boule (ou conique à bout rond) dont la longueur de coupe ne dépasse pas le rayon de la boule (boule Ø6,
    3 mm de coupe) : l'esquisse de la forme FreeCAD devenait invalide, le document ne se recalculait plus et le
    parcours sortait vide à l'export (« no cutting move »), alors que le calcul Fraiz avait réussi."""

    def _invalid(self, tool_type, **geom):
        from cam2027.tools import bridge
        from cam2027.tools.model import ToolDefinition

        doc = FreeCAD.newDocument("N6ShortFlute")
        self.addCleanup(FreeCAD.closeDocument, doc.Name)
        tool = ToolDefinition("short", tool_type, dict(dict(shank_diameter=6, overall_length=50), **geom))
        bridge.create_toolbit(doc, tool)
        doc.recompute()
        return [o.Name for o in doc.Objects if "Invalid" in o.State]

    def test_ball_flute_equal_to_radius(self):
        self.assertEqual(self._invalid("ballend", diameter=6, flute_length=3.0), [])

    def test_ball_flute_shorter_than_radius(self):
        self.assertEqual(self._invalid("ballend", diameter=6, flute_length=2.0), [])
        self.assertEqual(self._invalid("ballend", diameter=0.5, flute_length=0.2, shank_diameter=3.175), [])

    def test_tapered_ball_flute_shorter_than_radius(self):
        self.assertEqual(self._invalid("taperedball", diameter=1.0, flute_length=0.4, corner_radius=0.5,
                                       taper_half_angle_deg=5.4, shank_diameter=3.175), [])

    def test_short_ball_exported(self):
        """Finition 3D rotative avec la boule courte : le programme exporté contient le parcours (mots A)."""
        from cam2027.project import rotary
        from tests.test_n6_matrix4 import _project

        proj = _project("N6 short flute")
        self.addCleanup(proj.close)
        lib = proj.library
        t = [t for t in lib.tools.values() if t.name == "N6 short ball 6"][0]
        rotary.add_operation(proj, "rotary3d", "P", lib.assemblies_for_tool(t.id)[0].id, t.presets[0].id,
                             params={"stepover": 3.0, "sample": 1.0})
        text, _analysis, issues = proj.preview_gcode()
        self.assertNotIn("error", [lvl for lvl, _m in issues], [str(m) for _l, m in issues])
        self.assertGreater(sum(1 for ln in text.splitlines() if ln.startswith("G1") and " A" in ln), 100)


class TestWrapLevels(unittest.TestCase):
    """Passes du contour et de la poche enroulés : un départ démesuré (1 000 000 mm au-dessus de la surface)
    donnait un million de passes (calcul sans fin, mémoire) ; NaN passait les contrôles. Refus clair à la place."""

    def test_absurd_start_refused(self):
        import time

        from cam2027.i18n import UserError
        from cam2027.project import rotary

        t = time.time()
        with self.assertRaises(UserError):
            rotary.levels(1e6, -1.0, 1.0)
        self.assertLess(time.time() - t, 1.0)

    def test_nan_refused(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        nan = float("nan")
        for args in ((0.0, nan, 1.0), (nan, -1.0, 1.0), (0.0, -1.0, nan), (0.0, -float("inf"), 1.0)):
            with self.assertRaises(UserError, msg=str(args)):
                rotary.levels(*args)

    def test_normal_levels_unchanged(self):
        from cam2027.project import rotary

        self.assertEqual(rotary.levels(0.0, -1.0, 0.4), [-0.4, -0.8, -1.0])


class TestNonFiniteStates(unittest.TestCase):
    """Contrôle matière 4 axes : un état machine avec un Y ou un A non fini (NaN, infini : G-code abîmé) donnait
    des colonnes à -9,2e18 et une IndexError brute dans ``_cells`` ; X ou Z non finis passaient en silence. Refus
    clair (``UserError`` traduite) à la place."""

    def test_refused(self):
        from cam2027.i18n import UserError
        from cam2027.project import sim, sim_rotary

        for idx in range(4):
            for bad in (float("nan"), float("inf"), -float("inf")):
                st = sim_rotary.RadialStock(0.0, 20.0, 12.0, res=0.5)
                s = [10.0, 0.0, 5.0, 0.3]
                s[idx] = bad
                with self.assertRaises(UserError, msg=(idx, bad)) as cm:
                    st.sweep_states([(False, (10.0, 0.0, 15.0, 0.0)), (False, tuple(s))], sim.ToolProfile("ball", 6.0))
                self.assertIn(cm.exception.template, __import__("tests.test_n6_matrix4", fromlist=["*"])._fr_catalog())


if __name__ == "__main__":
    unittest.main()
