# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 7 (N7-GOUGE): 4-axis material check, shank and holder against the stock left along the WHOLE path.

User case (figurine, roughing then finishing with T11): the 4-axis check said "flute length: NOT CHECKED" and
"tool holder: NOT CHECKED" for every program, because it only looked at the first descent of each operation."""

import unittest
from unittest.mock import patch

from cam2027.project import sim_rotary
from tests.test_n6_post4 import operation, project


def _check(proj):
    with patch.object(proj, "compute"):
        return sim_rotary.material_check(proj, resolution=1.)


def _program(proj, op, lines, flute, stickout):
    asm, tool, _holder = proj.library.resolve_assembly(proj.registry[op.Name]["assembly_id"])
    tool.geometry.flute_length = flute
    tool.geometry.shoulder_length = flute
    asm.stickout = stickout
    # imported/edited program: kept as written (no regeneration)
    op.Gcode = ["G94", "G0 Z60"] + lines + ["G0 Z60"]
    proj.doc.recompute()


class TestBodiesAlongThePath(unittest.TestCase):
    def test_generated_finish_with_long_flutes_is_checked_ok(self):
        # 6 mm ball, 15 mm of flutes, 35 mm stickout, round stock R10: nothing above the flutes can reach the
        # stock (the tip never goes below the A axis): both checks are done, not "not checked".
        proj, _source = project()
        self.addCleanup(proj.close)
        operation(proj, "rotary4_finish")
        proj.compute()
        col = _check(proj)["collisions"]
        self.assertEqual((col["flute_length"], col["holder"]), ("ok", "ok"), col)
        self.assertEqual([e for e in col["events"] if e[0] in ("flute_length", "holder")], [])

    def test_shank_rubbing_after_the_first_descent_is_reported(self):
        # First descent 0.5 mm deep (clear); later in the same operation a 7 mm plunge with 4 mm of flutes into
        # the full stock: the shank rubs 3 mm. Only the first descent was checked before.
        proj, _source = project()
        self.addCleanup(proj.close)
        op = operation(proj, "rotary4_finish")
        _program(proj, op, ["G0 X6 Y0 A0", "G1 Z9.5 F120", "G1 A90", "G0 Z60", "G0 X-6 A180", "G1 Z3", "G1 A200"],
                 flute=4., stickout=30.)
        rep = _check(proj)
        col = rep["collisions"]
        shank = [e for e in col["events"] if e[0] == "flute_length"]
        # user decision N7 Q4: shank rubbing is a warning (export not refused), only a real collision refuses
        self.assertEqual(col["flute_length"], "warning", col)
        self.assertEqual(len(shank), 1, shank)
        self.assertAlmostEqual(shank[0][3][0], -6., places=3)  # at the deep plunge, not the first descent
        self.assertGreater(shank[0][4], 2.5)
        self.assertEqual(col["holder"], "ok")
        levels = [level for level, _m in proj.collision_issues()]
        self.assertIn("warning", levels)
        self.assertNotIn("error", levels)

    def test_holder_in_the_stock_after_the_first_descent_is_a_collision(self):
        # Short stickout (5 mm): the first descent is clear, the 7 mm plunge later puts the holder (R14 from 5 mm
        # above the tip) 2 mm into the stock: a real collision, refused (error), not a warning.
        proj, _source = project()
        self.addCleanup(proj.close)
        op = operation(proj, "rotary4_finish")
        _program(proj, op, ["G0 X6 Y0 A0", "G1 Z9.8 F120", "G1 A90", "G0 Z60", "G0 X-6 A180", "G1 Z3", "G1 A200"],
                 flute=4., stickout=5.)
        col = _check(proj)["collisions"]
        holder = [e for e in col["events"] if e[0] == "holder"]
        self.assertEqual(col["holder"], "collision", col)
        self.assertAlmostEqual(holder[0][3][0], -6., places=3)
        self.assertIn("error", [level for level, _m in proj.collision_issues()])

    def test_shank_through_material_removed_under_the_surface_is_clear(self):
        # User case (roughing end, X 149.4): a plunge leaves, on the rays a little to the side of the tool, the
        # material removed under the surface (the ray leaves the cutter sideways before the stock surface). A deeper
        # plunge at the same place puts the shank (7 mm of flutes) there: nothing left to rub. Before, the stock was
        # taken as solid from the axis to its surface and the shank "rubbed" (false warning, 0.64 mm).
        proj, _source = project()
        self.addCleanup(proj.close)
        op = operation(proj, "rotary4_rough")
        _program(proj, op, ["G0 X-10 Y0 A0", "G1 Z3.5 F120", "G0 Z60", "G0 Z12", "G1 Z1"], flute=7., stickout=30.)
        col = _check(proj)["collisions"]
        self.assertEqual([e for e in col["events"] if e[0] == "flute_length"], [], col)
        self.assertEqual(col["flute_length"], "ok")

    def test_stock_removed_earlier_in_the_operation_is_not_a_collision(self):
        # Flat 6 mm, 4 mm of flutes, levels 2 mm apart over a band wider than the shank: each level is plunged
        # into stock that the level above already removed; checked against the stock left at that move, not the
        # stock before the operation (all moves are in one block of BODY_BLOCK).
        proj, _source = project()
        self.addCleanup(proj.close)
        op = operation(proj, "rotary4_rough")
        lines, a = ["G0 X-9 Y0 A0"], 0
        for z in (8, 6, 4, 2):
            lines.append("G1 Z%g F120" % z)
            for x in (-9, -6, -3):
                a += 360
                lines += ["G1 X%g" % x, "G1 A%d" % a]
            lines.append("G1 X-9")
        _program(proj, op, lines, flute=4., stickout=30.)
        col = _check(proj)["collisions"]
        self.assertEqual([e for e in col["events"] if e[0] in ("flute_length", "holder")], [])
        self.assertEqual((col["flute_length"], col["holder"]), ("ok", "ok"), col)


class TestRotaryStockLeft(unittest.TestCase):
    def test_stock_left_is_measured_around_the_a_axis_and_labelled_so(self):
        # Part R8, stock R10: a flat 6 mm cuts down to R8 over A 0..120 deg only. The stock left (2 mm) is measured
        # on the radius map, on the side the cut did not reach (a 3-axis top-column map cannot see it), and the
        # verification window names that measure, not the 3-axis "columns of the part top".
        import math

        from cam2027.gui import verification
        from cam2027.i18n import tr

        proj, _source = project()
        self.addCleanup(proj.close)
        op = operation(proj, "rotary4_rough")
        lines = ["G0 X3 Y0 A0", "G1 Z8 F120", "G1 A120", "G1 X6", "G1 A0", "G1 X9", "G1 A120"]
        _program(proj, op, lines, flute=18., stickout=35.)
        rep = _check(proj)
        self.assertAlmostEqual(rep["leftover_max"], 2., delta=0.1)
        x, y, z = rep["leftover_at"]
        self.assertAlmostEqual(math.hypot(y, z), 8., delta=0.1)  # on the part surface, around the axis
        # about 2 mm on the 240 deg the cutter did not reach, 0 on the 120 deg it cut: mean about 2 x 240 / 360
        self.assertAlmostEqual(rep["leftover_mean"], 4. / 3., delta=0.25)
        scopes = {row[0]: row[3] for row in verification.verification_rows(rep)}
        self.assertNotEqual(scopes[tr("Stock left on the part")], tr("columns of the part top"))
        rows = {row[0]: row[2] for row in verification.verification_rows(rep)}
        self.assertNotIn(tr("Tool holder").lower(), rows[tr("Not checked here")].lower())


class TestGougeEnvelope(unittest.TestCase):
    def _measured(self, first):
        """Two pieces removed on the rays of a small map: ball centre on the ray at ``first`` (near the floor 10) and
        at 19.3 (near the top 20), both crossing the tool sideways (exit by its side, under the top); the part
        flanks there almost parallel to the ray (slope 0.008): each piece is less than 0.02 mm deep."""
        import math

        import numpy as np

        from cam2027.project import sim

        st = sim_rotary.RadialStock(0.0, 0.5, 25.0, res=0.5, t0=-0.004, t1=0.004, res_t=0.001)
        shape = st.r.shape
        part = np.full(shape, 20.0)
        st.set_part(part, np.full(shape, 10.0))
        ball, d = sim.ToolProfile("ball", 0.8), 0.8  # the ray 0.8 rad from the tool axis (part turned by -d)

        def through(s):  # ball centre on the ray at s: the ray crosses the tool sideways, exits by its side
            return (False, (0.25, s * math.sin(d), s * math.cos(d) - 0.4, -d))

        st.sweep_states([through(first)], ball)
        st.sweep_states([through(19.3)], ball)  # inside, under the top: [18.9, 19.86]
        self.assertTrue((st.under > 0.5).all())  # both pieces under the top (``under``), not from above
        o, ray, across = np.array([0.25, 0., 0.]), np.array([0., 0., 1.]), np.array([0., 1., 0.])
        slope = (ray + 0.008 * np.array([1., 0., 0.])) / math.hypot(1., 0.008)

        def plane(at):
            p0 = o + at * ray
            a, b = p0 - 50. * across - 50. * slope, p0 + 50. * across - 50. * slope
            c, e = p0 + 50. * across + 50. * slope, p0 - 50. * across + 50. * slope
            return [(a, b, c), (a, c, e)]

        tris = plane(10.0) + plane(20.0)
        tri = tuple(np.array([t[i] for t in tris]) for i in range(3)) + ((0.0, 0.0),)
        deepest = max(float(np.min(sim._point_triangle_distance(o + s * ray, *tri[:3])))
                      for s in (first + 0.56, 18.9))
        self.assertLess(deepest, 0.02)  # each piece: less than the tolerance under the surface
        return st.compare(part, 0.02, lateral=0.0, triangles=tri)

    def test_piece_under_the_floor_and_piece_near_the_top_measured_apart(self):
        # User case (figurine ears, X 138.9, 0.06 mm reported, 0.011 real): on one ray the cutter removes a piece
        # just above the floor of the part interval (coming from under the ear) and another one just under its top
        # (tilted pass from the side): about 0.8 / 1 mm along the ray but less than 0.02 mm deep. Their single
        # envelope [floor, top] took points deep inside the wall.
        rep = self._measured(10.2)  # from under the floor: [10, 10.76]
        self.assertEqual(rep["gouge_max"], 0.0, rep)  # before: 0.12 (inside of the wall, between the two pieces)

    def test_piece_inside_near_the_floor_and_piece_near_the_top_measured_apart(self):
        # Same at X 139.4 of the user case: the piece near the floor does not start at the floor.
        rep = self._measured(10.8)  # inside, near the floor: [10.4, 11.36]
        self.assertEqual(rep["gouge_max"], 0.0, rep)


if __name__ == "__main__":
    unittest.main()
