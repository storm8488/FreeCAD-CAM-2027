# SPDX-License-Identifier: LGPL-2.1-or-later
"""Night 6 E2: K12-100 chuck (catalogue dimensions, jaws), tailstock dimensions, near-miss warnings and real
collisions of the rotary 3D finishing against the chuck / tailstock.

Rapids at the safe height that pass at exactly the chuck radius (the figurine "40.0 mm = chuck radius" case)
must never be refused by these checks: only cutting moves are checked for real collisions."""

import unittest


def _ball():
    from cam2027.project.scallop import make_cutter

    return make_cutter(6.0, 3.0, 20.0)


class TestK12Profile(unittest.TestCase):
    def test_catalogue_values(self):
        from cam2027.project.machine import K12_100

        self.assertEqual(K12_100["chuck_diameter_mm"], 100.0)
        self.assertEqual(K12_100["chuck_length_mm"], 55.0)
        self.assertEqual(K12_100["chuck_jaw_length_mm"], 19.5)  # H 74.5 - H1 55
        self.assertEqual(K12_100["jaw_count"], 4)

    def test_default_profile_prefilled_and_editable(self):
        from cam2027.project.machine import MachineProfile, lunyee_4040_nova

        m = lunyee_4040_nova()
        self.assertEqual(m.rotary.chuck_diameter_mm, 100.0)
        self.assertEqual(m.rotary.chuck_jaw_length_mm, 19.5)
        m.rotary.chuck_diameter_mm = 80.0
        m.rotary.tailstock, m.rotary.tailstock_diameter_mm, m.rotary.tailstock_length_mm = True, 40.0, 70.0
        back = MachineProfile.from_dict(m.to_dict())
        self.assertEqual(back.rotary.chuck_diameter_mm, 80.0)
        self.assertEqual((back.rotary.tailstock_diameter_mm, back.rotary.tailstock_length_mm), (40.0, 70.0))

    def test_old_profile_still_loads(self):
        from cam2027.project.machine import RotaryAxis

        old = {"name": "A", "about": "X", "chuck_diameter_mm": 80.0, "chuck_length_mm": None, "jaw_count": None,
               "tailstock": None, "present": True}
        r = RotaryAxis.from_dict(old)
        self.assertIsNone(r.chuck_jaw_length_mm)
        self.assertIsNone(r.tailstock_diameter_mm)

    def test_fill_only_empty_fields(self):
        from cam2027.project.machine import K12_100, RotaryAxis, fill_chuck

        r = RotaryAxis(chuck_diameter_mm=80.0)
        fill_chuck(r, K12_100)
        self.assertEqual(r.chuck_diameter_mm, 80.0)  # the user's value is kept
        self.assertEqual(r.chuck_length_mm, 55.0)
        fill_chuck(r, K12_100, overwrite=True)
        self.assertEqual(r.chuck_diameter_mm, 100.0)


class _Machine(object):
    def __init__(self, **kw):
        from cam2027.project.machine import RotaryAxis

        self.rotary = RotaryAxis(present=True, **kw)


class TestZones(unittest.TestCase):
    def test_legacy_profile_unchanged(self):
        from cam2027.project import rotary

        zones, _w = rotary.keepout_zones(_Machine(chuck_diameter_mm=80.0), (-50.0, 50.0), 25.0)
        self.assertEqual(zones, [(-50.0 - rotary.KEEPOUT_LENGTH, -50.0, 40.0, "chuck")])

    def test_jaws_and_body(self):
        from cam2027.project import rotary

        m = _Machine(chuck_diameter_mm=100.0, chuck_length_mm=55.0, chuck_jaw_length_mm=19.5,
                     chuck_jaw_diameter_mm=70.0)
        zones, _w = rotary.keepout_zones(m, (-50.0, 50.0), 25.0)
        self.assertEqual(zones, [(-69.5, -50.0, 35.0, "chuck jaws"), (-124.5, -69.5, 50.0, "chuck")])
        # jaw diameter not given: the body diameter (conservative)
        m.rotary.chuck_jaw_diameter_mm = None
        zones, _w = rotary.keepout_zones(m, (-50.0, 50.0), 25.0)
        self.assertEqual(zones[0], (-69.5, -50.0, 50.0, "chuck jaws"))

    def test_tailstock_dimensions(self):
        from cam2027.project import rotary

        m = _Machine(chuck_diameter_mm=80.0, tailstock=True)
        zones, _w = rotary.keepout_zones(m, (-50.0, 50.0), 25.0)
        self.assertEqual(zones[-1], (50.0, 50.0 + rotary.KEEPOUT_LENGTH, 25.0, "tailstock"))
        m.rotary.tailstock_diameter_mm, m.rotary.tailstock_length_mm = 60.0, 80.0
        zones, _w = rotary.keepout_zones(m, (-50.0, 50.0), 25.0)
        self.assertEqual(zones[-1], (50.0, 130.0, 30.0, "tailstock"))
        m.rotary.tailstock = False  # optional: dimensions kept, no zone
        zones, _w = rotary.keepout_zones(m, (-50.0, 50.0), 25.0)
        self.assertEqual([z[3] for z in zones], ["chuck"])


#: chuck R40 up to X -50 (figurine: stock R25 x 100, chuck Ø80), stock R25
FIG = [(-110.0, -50.0, 40.0, "chuck")]


class TestRealCollisions(unittest.TestCase):
    def test_safe_height_rapids_at_chuck_radius_are_not_refused(self):
        """Figurine case: rapids at the safe height (25 + 15 = 40 mm = chuck radius) over the chuck, the cuts
        far from it: no refusal from the cutting-move check."""
        from cam2027.project import rotary

        moves = [("rapid", -47.8, 0.0, 15.0), ("rapid", -60.0, 0.0, 15.0), ("rapid", -40.0, 0.0, 15.0),
                 ("plunge", -40.0, 0.0, -5.0),
                 ("cut", -30.0, 0.0, -5.0), ("rapid", -47.8, 0.0, 15.0)]
        rotary.check_keepout(moves, FIG, 25.0, 3.0, cutter=_ball(), margin=0.0, cuts_only=True)

    def test_cut_into_the_jaws_is_refused(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        moves = [("rapid", -48.0, 0.0, 20.0), ("plunge", -48.0, 0.0, -3.0), ("cut", -40.0, 0.0, -3.0)]
        with self.assertRaises(UserError) as ctx:  # ball edge 1 mm past the chuck face, 22 mm from the axis
            rotary.check_keepout(moves, FIG, 25.0, 3.0, cutter=_ball(), margin=0.0, cuts_only=True)
        self.assertIn("chuck", str(ctx.exception))

    def test_ball_edge_above_the_face_is_not_refused(self):
        """Ball axis 2.9 mm from the chuck face, tip at 39.5 mm from the axis: its edge over the face is ~2.2 mm
        above the tip, above the chuck (R40): real shape, no refusal; a flat end mill there is refused."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        moves = [("rapid", -47.1, 0.0, 20.0), ("cut", -47.1, 0.0, 14.5), ("cut", -40.0, 0.0, 14.5)]
        rotary.check_keepout(moves, FIG, 25.0, 3.0, cutter=_ball(), margin=0.0, cuts_only=True)
        with self.assertRaises(UserError):
            rotary.check_keepout(moves, FIG, 25.0, 3.0, margin=0.0, cuts_only=True)

    def test_holder_into_the_chuck_is_refused(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        moves = [("rapid", -40.0, 0.0, 20.0), ("plunge", -40.0, 0.0, -5.0), ("cut", -30.0, 0.0, -5.0)]
        rotary.check_keepout(moves, FIG, 25.0, 3.0, cutter=_ball(), margin=0.0, cuts_only=True)
        with self.assertRaises(UserError) as ctx:  # ER nut R17.5, 15 mm above the tip: reaches X -57.5 at R35
            rotary.check_keepout(moves, FIG, 25.0, 3.0, bodies=[(17.5, 15.0)], cutter=_ball(), margin=0.0,
                                 cuts_only=True)
        self.assertIn("holder", str(ctx.exception))

    def test_default_check_unchanged(self):
        """Without the new keywords: the margin and the rapids are still checked (existing behaviour)."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        moves = [("rapid", -47.8, 0.0, 15.0), ("rapid", -60.0, 0.0, 15.0)]
        with self.assertRaises(UserError):
            rotary.check_keepout(moves, FIG, 25.0, 3.0, cutter=_ball())


class TestNearMisses(unittest.TestCase):
    def test_cut_close_to_the_chuck_warns(self):
        from cam2027.project import rotary

        # flat 6 mm: tool edge 3 mm from the chuck face, tip below the chuck radius
        moves = [("rapid", -44.0, 0.0, 20.0), ("plunge", -44.0, 0.0, -5.0), ("cut", -30.0, 0.0, -5.0)]
        rotary.check_keepout(moves, FIG, 25.0, 3.0, margin=0.0, cuts_only=True)  # not a collision
        msgs = rotary.keepout_near_misses(moves, FIG, 25.0, 3.0)
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0].params["zone"], "chuck")
        self.assertAlmostEqual(msgs[0].params["d"], 3.0, places=6)
        self.assertAlmostEqual(msgs[0].params["x"], -44.0, places=6)

    def test_far_cuts_and_rapids_do_not_warn(self):
        from cam2027.project import rotary

        moves = [("rapid", -47.8, 0.0, 15.0), ("rapid", -60.0, 0.0, 15.0), ("rapid", -40.0, 0.0, 15.0),
                 ("plunge", -40.0, 0.0, -5.0),
                 ("cut", -30.0, 0.0, -5.0), ("rapid", -47.8, 0.0, 15.0)]
        self.assertEqual(rotary.keepout_near_misses(moves, FIG, 25.0, 3.0), [])

    def test_over_the_chuck_vertical_clearance(self):
        """Cut over the chuck, tip 3 mm above its radius: near miss of 3 mm; with the ball shape, measured from
        its tip too (the tip is the lowest point over the chuck)."""
        from cam2027.project import rotary

        moves = [("rapid", -55.0, 0.0, 20.0), ("cut", -55.0, 0.0, 18.0), ("cut", -52.0, 0.0, 18.0)]
        msgs = rotary.keepout_near_misses(moves, FIG, 25.0, 3.0, cutter=_ball())
        self.assertEqual(len(msgs), 1)
        self.assertAlmostEqual(msgs[0].params["d"], 3.0, places=3)

    def test_holder_near_miss(self):
        from cam2027.project import rotary

        moves = [("rapid", -30.0, 0.0, 20.0), ("plunge", -30.0, 0.0, -5.0), ("cut", -20.0, 0.0, -5.0)]
        msgs = rotary.keepout_near_misses(moves, FIG, 25.0, 3.0, bodies=[(17.5, 15.0)])
        self.assertEqual(len(msgs), 1)
        self.assertAlmostEqual(msgs[0].params["d"], 2.5, places=6)  # nut edge X -47.5, chuck face X -50
        self.assertIn("holder", msgs[0].template)


if __name__ == "__main__":
    unittest.main()


class TestGeneration(unittest.TestCase):
    """Mushroom of ``test_v4_v1`` (part from X 0 to 40, stock R25 from ``x_start``), chuck on the X min side."""

    def _rotary3d(self, x_start, chuck_d=80.0):
        from cam2027.project import rotary
        from tests.test_v4_v1 import _project

        proj, lib = _project("E2 rotary3d %g" % x_start, chuck_d=chuck_d, x_start=x_start)
        self.addCleanup(proj.close)
        ball = lib.search("6 mm ball end mill")[0]
        return proj, lambda: rotary.add_operation(proj, "rotary3d", "R3D", lib.assemblies_for_tool(ball.id)[0].id,
                                                  ball.presets[0].id, params={"stepover": 2.0, "sample": 1.0})

    def test_rotary3d_cutting_into_the_chuck_is_refused(self):
        from cam2027.i18n import UserError

        _proj, add = self._rotary3d(-1.0)  # chuck face 1 mm from the part: the 6 mm ball reaches 2 mm past it
        with self.assertRaises(UserError) as ctx:
            add()
        self.assertIn("chuck", str(ctx.exception))

    def test_rotary3d_near_the_chuck_warns(self):
        _proj, add = self._rotary3d(-6.0)  # ball edge 3 mm from the chuck face
        _op, rec = add()
        self.assertTrue(any("from the chuck" in w or "du mandrin" in w for w in rec["warnings"]), rec["warnings"])

    def test_rotary3d_far_from_the_chuck_is_quiet(self):
        # chuck as wide as the stock (Ø50): the ER20 nose (R14) passes 1 mm beside its face but far above it
        _proj, add = self._rotary3d(-15.0, chuck_d=50.0)
        _op, rec = add()
        self.assertFalse(any("from the chuck" in w or "du mandrin" in w for w in rec["warnings"]), rec["warnings"])

    def test_rotary4_holder_over_the_chuck_warns(self):
        """4-axis finishing with the ER20 nose posed on a Ø120 chuck (margin 2 mm): computed, near miss reported."""
        from cam2027.project import rotary
        from tests.test_v4_v1 import _project

        proj, lib = _project("E2 rotary4", chuck_d=120.0)
        self.addCleanup(proj.close)
        ball = lib.search("6 mm ball end mill")[0]
        _op, rec = rotary.add_operation(proj, "rotary4_finish", "F", lib.assemblies_for_tool(ball.id)[0].id,
                                        ball.presets[0].id, params={"stepover": 1.0, "sample": 0.5, "tilt": False})
        self.assertTrue(any("from the chuck" in w or "du mandrin" in w for w in rec["warnings"]), rec["warnings"])

    def test_rotary3d_unknown_chuck_warns_instead_of_refusing(self):
        """Chuck diameter not in the profile: its zone is only assumed (stock radius): the cut past the stock end
        is reported, the operation is computed (projects made before the chuck was known)."""
        _proj, add = self._rotary3d(-1.0, chuck_d=None)
        _op, rec = add()
        self.assertTrue(any("would hit the chuck" in w for w in rec["warnings"]), rec["warnings"])
