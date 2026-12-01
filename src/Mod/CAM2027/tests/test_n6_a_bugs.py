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


class TestNonFiniteSettings(unittest.TestCase):
    """Réglage NaN ou infini d'une opération rotative (script, projet abîmé) : les contrôles ``x <= 0`` le laissaient
    passer ; poche enroulée au pas NaN : calcul sans fin ; finition 3D rotative à l'intervalle NaN : ValueError
    brute de ``math.ceil``. Refus clair à l'entrée du calcul, l'opération n'est pas créée."""

    @classmethod
    def setUpClass(cls):
        import math

        import Part

        from tests.test_n6_matrix4 import R, _drawing, _project

        cls.proj = _project("N6 nan settings")
        circ = 2.0 * math.pi * R
        cls.dr = _drawing(cls.proj, "N6Rect", Part.makePolygon([FreeCAD.Vector(*p) for p in (
            (5, 10, 0), (30, 10, 0), (30, circ / 3, 0), (5, circ / 3, 0), (5, 10, 0))]))

    @classmethod
    def tearDownClass(cls):
        cls.proj.close()

    def test_refused(self):
        import time

        from cam2027.i18n import UserError
        from cam2027.project import rotary
        from tests.test_n6_matrix4 import _fr_catalog

        fr = _fr_catalog()
        lib = self.proj.library
        cases = [("wrap_pocket", "N6 flat 6", {"depth": -1.0, "step_down": 1.0, "stepover": float("nan")}),
                 ("rotary3d", "N6 ball 6", {"stepover": 3.0, "sample": float("nan")}),
                 ("rotary4_rough", "N6 flat 6", {"stepover": 3.0, "sample": 1.0, "step_down": 3.0,
                                                 "leave": float("inf")}),
                 ("rotary4_finish", "N6 ball 6", {"stepover": 3.0, "sample": 1.0, "rest_threshold": float("nan")})]
        for kind, name, params in cases:
            t = [t for t in lib.tools.values() if t.name == name][0]
            t0 = time.time()
            with self.assertRaises(UserError, msg=kind) as cm:
                rotary.add_operation(self.proj, kind, "N", lib.assemblies_for_tool(t.id)[0].id, t.presets[0].id,
                                     base=[(self.dr, [])] if kind.startswith("wrap") else None, params=params)
            self.assertLess(time.time() - t0, 30.0, kind)
            self.assertIn(cm.exception.template, fr)
        self.assertEqual(self.proj.registry, {})


class TestWrapDeterministic(unittest.TestCase):
    """Constat du lot C : poche et contour enroulés (parois radiales) donnaient un G-code différent à chaque calcul
    du même projet. Le décalage OpenCascade d'un contour mis à l'échelle (cercle -> ellipse) commence sur l'un de
    ses points de quadrant selon les adresses mémoire. Même G-code attendu à chaque calcul."""

    def test_same_gcode(self):
        import hashlib

        import Part

        from cam2027.project import rotary
        from tests.test_n6_matrix4 import _drawing, _project

        V = FreeCAD.Vector
        proj = _project("N6 determinism", part="cylinder")
        self.addCleanup(proj.close)
        drw = _drawing(proj, "Drw", Part.Compound([
            Part.makePolygon([V(2, 30, 0), V(18, 30, 0), V(18, 60, 0), V(2, 60, 0), V(2, 30, 0)]),
            Part.Wire(Part.makeCircle(8.0, V(28, 100, 0)))]))
        lib = proj.library
        t = [t for t in lib.tools.values() if t.name == "N6 flat 6"][0]
        asm, pre = lib.assemblies_for_tool(t.id)[0].id, t.presets[0].id
        for kind in ("wrap_contour", "wrap_pocket"):
            seen = set()
            for rep in range(4):
                junk = [Part.makeBox(1, 1, 1) for _ in range(rep * 17)]  # d'autres adresses à chaque calcul
                op, _rec = rotary.add_operation(proj, kind, kind, asm, pre, base=[(drw, [])],
                                                params={"depth": -1.0, "step_down": 0.5, "radial_walls": True})
                seen.add(hashlib.md5("\n".join(op.Gcode).encode()).hexdigest())
                proj.remove_operation(op)
                del junk
            self.assertEqual(len(seen), 1, kind)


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


class TestChuckRetract(unittest.TestCase):
    """Constat du lot C (cas réel : figurine, brut R25, mandrin Ø80) : la finition 4 axes était refusée « la fraise
    toucherait le mandrin ... (à 40,0 mm de l'axe, rayon du mandrin 40,0 mm) », même avec 15 mm de hauteur de
    sécurité. Les coupes passaient bien au-dessus du mandrin (obstacle du calcul), mais les remontées rapides se
    faisaient à la hauteur de sécurité (brut + marge), sous le rayon du mandrin + sa marge, là où la fraise déborde
    au-dessus de ses mors. Les remontées près du mandrin doivent passer au-dessus de lui ; une vraie collision reste
    refusée."""

    def test_finish_near_chuck_accepted(self):
        from cam2027.project import rotary
        from tests.test_n6_matrix4 import R, _project

        proj = _project("N6 chuck retract", stock_len=60.0, x_start=-1.0)
        self.addCleanup(proj.close)
        lib = proj.library
        t = [t for t in lib.tools.values() if t.name == "N6 ball 6"][0]
        for safe in (5.0, 15.0):
            op, _rec = rotary.add_operation(proj, "rotary4_finish", "F%g" % safe, lib.assemblies_for_tool(t.id)[0].id,
                                            t.presets[0].id,
                                            params={"stepover": 3.0, "sample": 1.0, "safe_margin": safe})
            zones, _w = rotary.keepout_zones(proj.machine, (-1.0, 59.0), R)
            moves = rotary._MEMO[next(reversed(rotary._MEMO))][1]
            low = [m for m in moves if m[0] == "rapid" and m[1] - 3.0 < -1.0 + rotary.KEEPOUT_MARGIN
                   and R + m[3] < zones[0][2] + rotary.KEEPOUT_MARGIN - 0.1]
            self.assertEqual(low, [], safe)
            proj.remove_operation(op)

    def test_real_collision_still_refused(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        zones = [(-60.0, -1.0, 40.0, "chuck")]
        # coupe à 30 mm de l'axe, la fraise (R3) déborde de 2 mm au-dessus du mandrin (rayon 40)
        moves = [("rapid", 0.0, 0.0, 20.0), ("cut", 1.0, 0.0, 5.0), ("cut", 5.0, 0.0, 5.0)]
        with self.assertRaises(UserError):
            rotary.check_keepout(rotary._lift_rapids(moves, zones, 25.0, 15.0, 3.0), zones, 25.0, 3.0)

    def test_retract_lifted_cuts_unchanged(self):
        """Relecture gpt-6-astra (5) : le test d'avant ne passait jamais par la remontée (rapide à 20, sécurité 15).
        Rapide à la hauteur de sécurité (15) au-dessus du mandrin : remonté au rayon du mandrin + marge
        (40 + 2 - 25 = 17), coupes inchangées, accepté ; sans la remontée, refusé ; loin du mandrin, rien ne bouge."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        zones = [(-60.0, -1.0, 40.0, "chuck")]
        moves = [("rapid", 0.0, 0.0, 15.0), ("cut", 1.0, 0.0, 20.0), ("cut", 5.0, 0.0, 20.0),
                 ("rapid", 5.0, 0.0, 15.0)]
        lifted = rotary._lift_rapids(moves, zones, 25.0, 15.0, 3.0)
        self.assertEqual([m[3] for m in lifted if m[0] == "rapid"], [17.0, 17.0])
        self.assertEqual([m for m in lifted if m[0] != "rapid"], moves[1:3])
        rotary.check_keepout(lifted, zones, 25.0, 3.0)
        with self.assertRaises(UserError):
            rotary.check_keepout(moves, zones, 25.0, 3.0)
        far = [(m[0], m[1] + 30.0) + tuple(m[2:]) for m in moves]
        self.assertEqual(rotary._lift_rapids(far, zones, 25.0, 15.0, 3.0), far)
        # une vraie collision (coupe sous le mandrin) reste refusée après la remontée
        hit = [("rapid", 0.0, 0.0, 15.0), ("cut", 1.0, 0.0, 5.0), ("cut", 5.0, 0.0, 5.0)]
        with self.assertRaises(UserError):
            rotary.check_keepout(rotary._lift_rapids(hit, zones, 25.0, 15.0, 3.0), zones, 25.0, 3.0)


class TestLevelsNoProgress(unittest.TestCase):
    """Relecture gpt-6-astra (1) : profondeurs démesurées, z - pas == z en flottants (1e16) : la boucle des passes
    ne finissait jamais (le contrôle du nombre de passes ne voit que l'écart, 4 mm)."""

    def test_refused(self):
        import time

        from cam2027.i18n import UserError
        from cam2027.project import rotary

        from tests.test_n6_matrix4 import _fr_catalog

        t = time.time()
        with self.assertRaises(UserError) as cm:
            rotary.levels(-1e16, -1e16 - 4.0, 0.5)
        self.assertLess(time.time() - t, 1.0)
        self.assertIn(cm.exception.template, _fr_catalog())

    def test_tiny_step_refused(self):
        """Relecture gpt-6-astra (2) : pas de 1e-320, nombre de passes infini : OverflowError brute de
        ``math.ceil``."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary
        from tests.test_n6_matrix4 import _fr_catalog

        with self.assertRaises(UserError) as cm:
            rotary.levels(0.0, -1.0, 1e-320)
        self.assertIn(cm.exception.template, _fr_catalog())


class TestStartTieBreak(unittest.TestCase):
    """Relecture gpt-6-astra (3) : deux départs d'arête aux mêmes (Y, X) arrondis (contour qui repasse par son point
    le plus bas) : le départ choisi dépendait encore de l'arête par laquelle OpenCascade fait commencer le fil."""

    def test_cyclic_permutations(self):
        from cam2027.project import rotary

        keys = [(0.0, 0.0), (2.0, -1.0), (2.0, 1.0), (0.0, 0.0), (3.0, 2.0), (1.0, 3.0)]
        seen = set()
        for k in range(len(keys)):
            rot = keys[k:] + keys[:k]
            i = rotary._start_index(rot)
            seen.add(tuple(rot[i:] + rot[:i]))
        self.assertEqual(len(seen), 1)

    def test_real_wire_rotations(self):
        """Fil fermé réel : chaque permutation circulaire de ses arêtes recommence au même sommet."""
        import Part

        from cam2027.project import rotary

        V = FreeCAD.Vector
        pts = [V(0, 0, 0), V(4, 1, 0), V(5, 4, 0), V(1, 5, 0), V(-2, 3, 0)]
        edges = [Part.LineSegment(pts[i], pts[(i + 1) % len(pts)]).toShape() for i in range(len(pts))]
        firsts = set()
        for k in range(len(edges)):
            w = rotary._canonical_start(Part.Wire(edges[k:] + edges[:k]))
            p = w.OrderedEdges[0].firstVertex(True).Point
            firsts.add((round(p.x, 6), round(p.y, 6)))
        self.assertEqual(firsts, {(0.0, 0.0)})


class TestAWordsBench(unittest.TestCase):
    """Relecture gpt-6-astra (4) : ``a_words`` du banc 4 axes laissait passer « Xnan Ainf » (``\\b`` ne sépare pas
    X de nan) : chaque mot d'axe doit être un nombre fini."""

    def test_every_axis_word_checked(self):
        from tests.test_n6_matrix4 import _Matrix

        m = _Matrix("tool")
        for bad in ("G1 Xnan A10\nG1 X1 A20", "G1 X1 Ainf\nG1 X1 A20", "G1 X1 Y-inf A10\nG1 X2 A20"):
            with self.assertRaises(AssertionError, msg=bad):
                m.a_words(bad, "case")
        m.a_words("G1 X1 A10\nG1 X2.5 Y-1e-3 Z0.2 A20 F100\n(Ainf in a comment)", "case")


if __name__ == "__main__":
    unittest.main()
