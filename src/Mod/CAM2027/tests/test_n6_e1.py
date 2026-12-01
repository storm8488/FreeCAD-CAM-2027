# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, E1 : profondeur bornée à la longueur de coupe (goujures) dans les parcours 4 axes.

Choix de l'utilisateur : « alerter et limiter ». Les générateurs 4 axes (ébauche, finition, finition 3D rotative,
contour et poche enroulés) ne descendent jamais plus bas que la longueur de coupe de la fraise sous la matière
restante : la coupe est bornée, la zone non usinée est donnée (où, quelle profondeur), une fraise plus longue de la
bibliothèque est proposée, et l'export n'est PAS bloqué (avertissement dans le compte rendu de l'opération et dans la
fiche d'export). Cas réel : la figurine descend à 19,3 mm avec une goujure de 15 mm."""

import math
import os
import tempfile
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector
STOCK = 25.0
BALL = ("drop", 6.0, 3.0, 24.0)
FLAT = ("cyl", 6.0, 24.0)
#: boîte 60 x 10 x 10 centrée sur l'axe : faces à 5 mm de l'axe, 20 mm sous la surface du brut R25
BOX = ((-30.0, -5.0, -5.0), (30.0, 5.0, 5.0), 0.0)


def _box_model(spec=BOX):
    from cam2027.project import rotary
    from tests.test_rot_k1 import _box

    return rotary.RotaryModel([_box(spec)], (0.0, 0.0))


def _cuts(moves):
    return [m for m in moves if m[0] != "rapid"]


class TestRotaryLinesClamped(unittest.TestCase):
    """Passes le long de l'axe (finition 3D rotative, finition radiale 4 axes) : pointe jamais plus bas que la
    goujure sous la matière restante ; zone laissée décrite ; sans goujure donnée, rien de changé."""

    @classmethod
    def setUpClass(cls):
        from cam2027.project import rotary

        cls.model = _box_model()
        cls.ball = rotary.cutter_from_spec(BALL)

    def _moves(self, **kw):
        from cam2027.project import rotary

        return rotary.rotary_moves(self.model, STOCK, self.ball, 3.0, 2.0, 1.0, 5.0, x_range=(-20.0, 20.0), **kw)

    def test_without_flute_unchanged(self):
        moves, info = self._moves()
        self.assertLess(min(m[3] for m in _cuts(moves)), -19.9)  # faces à 20 mm sous le brut
        self.assertNotIn("flute_limit", info)

    def test_clamped_at_the_flute_length(self):
        from tests.test_rot_k1 import ball_gouge

        moves, info = self._moves(flute=15.0)
        self.assertGreaterEqual(min(m[3] for m in _cuts(moves)), -15.0 - 1e-6)
        self.assertLessEqual(info["engagement"], 15.0 + 1e-6)
        lim = info["flute_limit"]
        self.assertAlmostEqual(lim["flute"], 15.0)
        self.assertAlmostEqual(lim["depth"], 5.0, delta=0.05)  # 20 mm demandés, 15 coupés
        self.assertAlmostEqual(lim["needed"], 20.0, delta=0.05)
        self.assertTrue(lim["zones"])
        z = lim["zones"][0]
        self.assertLessEqual(z["x0"], -19.0)
        self.assertGreaterEqual(z["x1"], 19.0)
        self.assertAlmostEqual(z["depth"], 5.0, delta=0.05)
        self.assertGreaterEqual(z["a1"] - z["a0"], 300.0)  # tout le tour : la boîte est sous 15 mm partout
        # bornée au-dessus de la pièce : jamais d'entaille
        self.assertLess(ball_gouge(moves, (BOX,), STOCK, 3.0), 0.05)

    def test_deep_flute_no_limit(self):
        moves, info = self._moves(flute=25.0)
        self.assertNotIn("flute_limit", info)
        self.assertEqual(moves, self._moves()[0])

    def test_partial_zone_and_angles(self):
        """Boîte décentrée vers +Z : seul le dessus (A 0°, face à 15 mm de l'axe, 10 mm sous le brut) reste dans la
        goujure ; la zone laissée fait le reste du tour, autour de A 180° (face à 3 mm de l'axe)."""
        from cam2027.project import rotary

        model = _box_model(((-10.0, -5.0, -3.0), (10.0, 5.0, 15.0), 0.0))
        moves, info = rotary.rotary_moves(model, STOCK, self.ball, 3.0, 2.0, 1.0, 5.0, x_range=(-10.0, 10.0),
                                          flute=15.0)
        lim = info["flute_limit"]
        self.assertAlmostEqual(lim["depth"], 7.0, delta=0.1)  # face à 3 mm de l'axe : 22 demandés
        z = lim["zones"][0]
        self.assertLess(z["a0"], 180.0)
        self.assertGreater(z["a1"], 180.0)
        self.assertGreater(z["a0"], 10.0)  # pas le dessus
        self.assertLess(z["a1"], 350.0)
        self.assertGreaterEqual(min(m[3] for m in _cuts(moves)), -15.0 - 1e-6)

    def test_roughing_step_down_capped(self):
        from cam2027.project import rotary

        flat = rotary.cutter_from_spec(FLAT)
        moves, info, _stock = rotary.rough_moves(self.model, STOCK, flat, 3.0, 2.0, 1.0, 5.0, step_down=20.0,
                                                 x_range=(-20.0, 20.0), flute=12.0)
        self.assertAlmostEqual(info["step_down_capped"], 12.0)
        self.assertLessEqual(info["engagement"], 12.0 + 1e-6)
        _m, plain, _s = rotary.rough_moves(self.model, STOCK, flat, 3.0, 2.0, 1.0, 5.0, step_down=20.0,
                                           x_range=(-20.0, 20.0))
        self.assertGreater(plain["engagement"], 12.0)  # sans goujure donnée : la passe de 20 mm d'avant
        self.assertNotIn("step_down_capped", plain)

    def test_finish_from_given_stock(self):
        """Finition depuis le brut d'une ébauche : bornée à la goujure sous CETTE matière (pas sous le brut rond)."""
        import numpy as np

        from cam2027.project import rotary

        thetas = np.arange(8) * (2.0 * math.pi / 8)
        xs = np.linspace(-40.0, 40.0, 9)
        stock = rotary.RotaryStock(thetas, xs, np.full((8, 9), -2.0))
        moves, info = rotary.finish_moves(self.model, STOCK, self.ball, 3.0, 2.0, 1.0, 5.0, x_range=(-20.0, 20.0),
                                          start=stock, tilt=False, flute=15.0)
        self.assertGreaterEqual(min(m[3] for m in _cuts(moves)), -17.0 - 1e-6)
        self.assertLess(min(m[3] for m in _cuts(moves)), -16.9)
        self.assertAlmostEqual(info["flute_limit"]["depth"], 3.0, delta=0.05)


class TestTiltedRestClamped(unittest.TestCase):
    """Reprise inclinée : jamais plus de la goujure sous la passe radiale (bornée), sans entaille."""

    def test_rest_depth_bounded(self):
        import numpy as np

        from cam2027.project import rotary
        from tests.test_v4_v1 import _model, _mushroom, _sdf_mushroom, ball_centres

        model = _model(_mushroom())
        ball = rotary.cutter_from_spec(BALL)
        _m, free = rotary.finish_moves(model, STOCK, ball, 3.0, 1.0, 0.5, 5.0, x_range=(5.0, 35.0))
        self.assertGreater(free["rest_depth"], 3.0, free)
        moves, info = rotary.finish_moves(model, STOCK, ball, 3.0, 1.0, 0.5, 5.0, x_range=(5.0, 35.0), flute=3.0)
        self.assertLessEqual(info["rest_depth"], 3.0 + 1e-6, info)
        self.assertGreater(info["rest_segments"], 0)
        self.assertIn("flute_limit", info)
        radial = [m for m in _cuts(moves) if len(m) == 4]
        self.assertGreaterEqual(min(m[3] for m in radial), -3.0 - 1e-6)
        C = ball_centres(moves, STOCK, 3.0)
        self.assertGreater(float(_sdf_mushroom(C).min()), 3.0 - 0.05)
        self.assertTrue(np.isfinite(info["flute_limit"]["depth"]))


def _long_ball(lib, flute=30.0, name="6 mm ball end mill long"):
    from cam2027.tools.model import ToolDefinition

    return lib.add_tool(ToolDefinition(name, "ballend", dict(diameter=6, shank_diameter=6, overall_length=60,
                                                             flute_length=flute)))


class TestProjectOperations(unittest.TestCase):
    """Dans un projet : avertissement (zone, fraise plus longue proposée) dans le compte rendu de l'opération et
    dans la fiche d'export ; l'export n'est pas bloqué."""

    def _check_warned(self, proj, op, rec, flute, long_name):
        gen = " ".join(rec["generated_warnings"])
        self.assertIn("cutting length", gen)
        self.assertIn(long_name, gen)
        self.assertIn("X ", gen)  # où : étendue en X et en A
        self.assertIn("A ", gen)
        _t, _a, issues = proj.preview_gcode()
        self.assertNotIn("error", [lvl for lvl, _m in issues], [str(m) for _l, m in issues])
        warned = [str(m) for lvl, m in issues if lvl == "warning" and op.Label in str(m) and "cutting length" in str(m)]
        self.assertTrue(warned, [str(m) for _l, m in issues])
        self.assertIn(long_name, warned[0])

    def test_rotary3d_clamped_and_exported(self):
        from cam2027.project import rotary
        from tests.test_rot_k1 import box_project

        proj, asm, ball = box_project("E1 rotary3d", size=(60.0, 10.0, 10.0))
        self.addCleanup(proj.close)
        long_ball = _long_ball(proj.library)
        op, rec = rotary.add_operation(proj, "rotary3d", "Deep", asm.id, ball.presets[0].id,
                                       params={"stepover": 2.0, "sample": 1.0})
        _l, moves = rotary.generate(proj, op)
        self.assertGreaterEqual(min(m[3] for m in _cuts(moves)), -15.0 - 1e-6)
        rec = proj.registry[op.Name]
        self.assertAlmostEqual(rec["flute_limit"]["depth"], 5.0, delta=0.1)
        self._check_warned(proj, op, rec, 15.0, long_ball.name)
        out = proj.export_gcode(os.path.join(tempfile.mkdtemp(prefix="cam2027-e1-"), "deep.nc"))
        self.assertIn("cutting length", out["sheet_text"])
        self.assertIn(long_ball.name, out["sheet_text"])
        # goujure allongée dans la bibliothèque : recalcul sans borne (la mémoire des calculs ne la cache pas)
        proj.library.tool(ball.id).geometry.flute_length = 25.0
        _l, moves = rotary.generate(proj, op)
        self.assertLess(min(m[3] for m in _cuts(moves)), -19.5)
        rec = proj.registry[op.Name]
        self.assertNotIn("flute_limit", rec)
        self.assertFalse(any("cutting length" in w for w in rec["generated_warnings"]), rec["generated_warnings"])
        _t, _a, issues = proj.preview_gcode()
        self.assertFalse(any("cutting length" in str(m) for _l, m in issues))

    def test_rotary4_finish_and_rough(self):
        from cam2027.project import rotary
        from tests.test_rot_k1 import box_project

        proj, asm, ball = box_project("E1 4 axes", size=(60.0, 10.0, 10.0))
        self.addCleanup(proj.close)
        long_ball = _long_ball(proj.library)
        op, rec = rotary.add_operation(proj, "rotary4_finish", "Finish", asm.id, ball.presets[0].id,
                                       params={"stepover": 2.0, "sample": 1.0, "tilt": False})
        _l, moves = rotary.generate(proj, op)
        self.assertGreaterEqual(min(m[3] for m in _cuts(moves)), -15.0 - 1e-6)
        rec = proj.registry[op.Name]
        self._check_warned(proj, op, rec, 15.0, long_ball.name)
        # ébauche à passe plus grande que la goujure : passe réduite, dit
        flat = proj.library.search("6 mm flat end mill")[0]
        rop, rrec = rotary.add_operation(proj, "rotary4_rough", "Rough", proj.library.assemblies_for_tool(flat.id)[0].id,
                                         flat.presets[0].id, params={"stepover": 2.0, "sample": 1.0,
                                                                     "step_down": 25.0, "leave": 0.5})
        self.assertLessEqual(rrec["info"]["engagement"], 18.0 + 1e-6)
        self.assertTrue(any("step down" in w and "18" in w for w in rrec["generated_warnings"]),
                        rrec["generated_warnings"])

    def test_wrapped_pocket_clamped(self):
        from cam2027.project import rotary
        from tests import test_jour4_c4 as C4

        step = os.path.join(tempfile.mkdtemp(prefix="cam2027-e1w-"), "radial.step")
        C4.rotary_part(step)
        proj, lib = C4.rotary_project("E1 wrap", step)
        self.addCleanup(proj.close)
        lib = proj.library  # celle du projet (le projet garde sa propre bibliothèque)
        flat = lib.search("3 mm flat end mill")[0]
        flat.geometry.flute_length = 8.0
        from cam2027.tools.model import ToolDefinition
        longer = lib.add_tool(ToolDefinition("3 mm flat end mill long", "endmill",
                                             dict(diameter=3, shank_diameter=3, overall_length=50, flute_length=20)))
        drawing = C4.pocket_drawing(proj)
        op, rec = rotary.add_operation(proj, "wrap_pocket", "Pocket", lib.assemblies_for_tool(flat.id)[0].id,
                                       flat.presets[0].id, base=[(drawing, [])],
                                       params={"depth": -12.0, "step_down": 3.0, "stepover": 0.4})
        _l, moves = rotary.generate(proj, op)
        self.assertAlmostEqual(min(m[3] for m in _cuts(moves)), -8.0, delta=1e-6)
        rec = proj.registry[op.Name]
        lim = rec["flute_limit"]
        self.assertAlmostEqual(lim["depth"], 4.0, delta=1e-6)
        z = lim["zones"][0]
        self.assertAlmostEqual(z["x0"], C4.POCKET_X[0], delta=0.01)
        self.assertAlmostEqual(z["x1"], C4.POCKET_X[1], delta=0.01)
        self.assertLess(z["a0"], 180.0)
        self.assertGreater(z["a1"], 180.0)
        self._check_warned(proj, op, rec, 8.0, longer.name)


class TestToolSuggestion(unittest.TestCase):
    def test_same_type_long_enough_closest_diameter(self):
        from cam2027.project import flutelimit
        from cam2027.tools.library import starter_library

        lib = starter_library()
        ball = lib.search("6 mm ball end mill")[0]
        self.assertEqual(flutelimit.longer_tools(lib, ball, 20.0), [])
        a = _long_ball(lib, 30.0, "ball 6 long")
        _long_ball(lib, 18.0, "ball 6 too short")
        from cam2027.tools.model import ToolDefinition
        b = lib.add_tool(ToolDefinition("ball 10 long", "ballend", dict(diameter=10, overall_length=80,
                                                                         flute_length=40)))
        self.assertEqual([t.name for t in flutelimit.longer_tools(lib, ball, 20.0)], [a.name, b.name])


if __name__ == "__main__":
    unittest.main()
