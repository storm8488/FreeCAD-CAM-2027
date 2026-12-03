# SPDX-License-Identifier: LGPL-2.1-or-later
"""Contrôle du mandrin en 4 axes avec la vraie forme de la fraise : la boule et la fraise conique à bout rond (fine
à la pointe) passent au-dessus du mandrin plus bas qu'une fraise plate de même rayon ; le contrôle final les
prenait pour un cylindre de leur plus grand rayon posé sur la pointe et refusait la finition 4 axes que le calcul
venait de poser sur le mandrin (figurine, fraise conique R0,5 - 5,4° : « la fraise toucherait le mandrin vers
X -47.7 » après 19 min de calcul)."""

import math
import unittest

from tests.test_tapered_ball import _round_project, _tool

#: mandrin R20 jusqu'à X -2, brut R20 ; grossi de la marge (2 mm) : R22 jusqu'à X 0
ZONES = [(-60.0, -2.0, 20.0, "chuck")]
NEED = 22.0 - 0.1  # rayon grossi, moins la tolérance du contrôle


def _ball():
    from cam2027.project.scallop import make_cutter

    return make_cutter(6.0, 3.0, 20.0)


def _at(x, h):
    """Rapide haut, la pointe à ``h`` de l'axe en X ``x``, rapide haut (brut R20 : Z = h - 20)."""
    return [("rapid", x, 0.0, 10.0), ("cut", x, 0.0, h - 20.0), ("rapid", x, 0.0, 10.0)]


class TestKeepoutToolShape(unittest.TestCase):
    def test_ball_clears_the_chuck_by_its_shape(self):
        """Boule R3, axe à 0,75 mm du mandrin grossi : son bord y est 0,095 au-dessus de la pointe ; pointe 0,05
        sous la limite : acceptée (la boule garde la marge), refusée comme cylindre, refusée 0,25 plus bas."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        lift = 3.0 - math.sqrt(9.0 - 0.75 ** 2)
        h = NEED - lift + 0.05
        rotary.check_keepout(_at(0.75, h), ZONES, 20.0, 3.0, cutter=_ball())
        with self.assertRaises(UserError):  # fraise plate de même rayon : son dessous est plat
            rotary.check_keepout(_at(0.75, h), ZONES, 20.0, 3.0)
        with self.assertRaises(UserError):
            rotary.check_keepout(_at(0.75, h - 0.25), ZONES, 20.0, 3.0, cutter=_ball())

    def test_margin_kept_along_x(self):
        """Axe de la fraise dans la marge en X (X -1, mandrin jusqu'à -2, grossi jusqu'à 0) : pointe 0,04 sous la
        limite refusée, comme le calcul qui grossit l'obstacle dans les deux sens."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        with self.assertRaises(UserError):
            rotary.check_keepout(_at(-1.0, NEED - 0.04), ZONES, 20.0, 3.0, cutter=_ball())
        rotary.check_keepout(_at(-1.0, NEED + 0.01), ZONES, 20.0, 3.0, cutter=_ball())

    def test_exact_edge_where_the_table_is_coarse(self):
        """Fraise conique, axe à 0,47 mm du mandrin grossi (bout de la boule R0,5, juste avant le cône) : la table
        minorée de 64 pas y est trop prudente ; le contrôle (table fine) accepte une pointe 0,01 au-dessus du bord
        exact, refuse 0,05 dessous."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        spec, radius = rotary.cutter_spec(_tool())
        cutter = rotary.cutter_from_spec(spec)
        d = 0.47
        lift = rotary._edge_rise(cutter, d)
        self.assertAlmostEqual(lift, 0.5 - math.sqrt(0.25 - d * d), places=3)
        self.assertLess(float(rotary._rise_below(rotary._rise_table(cutter), d)), lift - 0.01)
        rotary.check_keepout(_at(d, NEED - lift + 0.01), ZONES, 20.0, radius, cutter=cutter)
        with self.assertRaises(UserError):
            rotary.check_keepout(_at(d, NEED - lift - 0.05), ZONES, 20.0, radius, cutter=cutter)

    def test_rise_below_never_above_the_edge(self):
        """La table minorée reste sous le bord exact (boule, fraise conique, V)."""
        import numpy as np
        from cam2027.project import rotary

        tapered = rotary.cutter_from_spec(rotary.cutter_spec(_tool())[0])
        vbit = rotary.cutter_from_spec(("cone", 12.7, math.radians(5.0), 100.0))
        for cutter in (_ball(), tapered, vbit):
            R = float(cutter.getRadius())
            ds = np.linspace(0.0, R * 0.999, 97)
            below = rotary._rise_below(rotary._rise_table(cutter), ds)
            exact = np.array([rotary._edge_rise(cutter, float(d)) for d in ds])
            self.assertTrue((below <= exact + 1e-6).all(), (ds[below > exact + 1e-6], R))

    def test_body_at_the_tip_stays_a_cylinder(self):
        """Corps de rayon 5 posé à 0 mm de la pointe (queue sans longueur de coupe) : pas de bord de boule pour lui."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        with self.assertRaises(UserError):
            rotary.check_keepout(_at(0.75, NEED - 0.04), ZONES, 20.0, 3.0, bodies=[(5.0, 0.0)], cutter=_ball())

    def test_tapered_ball_tip_next_to_the_chuck(self):
        """Fraise conique R0,5 - 5,4° (haut du cône R3,175), axe à 0,6 mm du mandrin grossi : son bord y est
        ~1,5 mm au-dessus de la pointe (cône raide) ; la pointe peut descendre d'autant sous la limite, pas plus."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        spec, radius = rotary.cutter_spec(_tool())
        cutter = rotary.cutter_from_spec(spec)
        lift = rotary._edge_rise(cutter, 0.6)
        self.assertGreater(lift, 1.0)
        self.assertLess(lift, 2.0)
        rotary.check_keepout(_at(0.6, NEED - lift + 0.05), ZONES, 20.0, radius, cutter=cutter)
        with self.assertRaises(UserError):
            rotary.check_keepout(_at(0.6, NEED - lift - 0.2), ZONES, 20.0, radius, cutter=cutter)

    def test_tilted_pass_offset_in_y(self):
        """Passe inclinée (fraise décalée de 9 mm en Y, 5e élément du mouvement), fraise conique dont l'axe est à
        0,9 mm du mandrin grossi, pointe à 16,5 mm de l'axe : son dessous reste à plus de 22 mm de l'axe (figurine :
        « la fraise toucherait le mandrin vers X -47.1 (à 21.5 mm de l'axe) ») ; décalée de 2 mm seulement, ou sans
        décalage, ou un segment qui passe d'un côté à l'autre : refusée."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        spec, radius = rotary.cutter_spec(_tool())
        cutter = rotary.cutter_from_spec(spec)
        x, z = 0.9, 16.5 - 20.0

        def tilted(*dys):
            return [("rapid", x, 0.0, 10.0, dys[0])] + [("cut", x, 0.0, z, d) for d in dys] + [
                ("rapid", x, 0.0, 10.0, dys[-1])]

        rotary.check_keepout(tilted(9.0), ZONES, 20.0, radius, cutter=cutter)
        for dys in ((2.0,), (0.0,), (9.0, -9.0)):
            with self.assertRaises(UserError, msg=dys):
                rotary.check_keepout(tilted(*dys), ZONES, 20.0, radius, cutter=cutter)

    def test_v_bit_first_step_and_y_bands(self):
        """Fraise en V à 5° (Ø12,7), cas de la relecture : axe à 0,012 mm du mandrin grossi, pointe à 21,87 (dessous
        à 22,007 de l'axe) acceptée — le premier pas de la table ne compte plus un bord nul ; décalée de 9 mm en Y,
        axe à 0,5 mm, pointe à 14,2545431295 (dessous à 21,89992, sous la limite 21,9 entre deux échantillons de Y)
        refusée."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        cutter = rotary.cutter_from_spec(("cone", 12.7, math.radians(5.0), 100.0))
        rotary.check_keepout(_at(0.012, 21.87), ZONES, 20.0, 6.35, cutter=cutter)
        moves = [("rapid", 0.5, 0.0, 10.0, 9.0), ("cut", 0.5, 0.0, 14.2545431295 - 20.0, 9.0),
                 ("rapid", 0.5, 0.0, 10.0, 9.0)]
        with self.assertRaises(UserError):
            rotary.check_keepout(moves, ZONES, 20.0, 6.35, cutter=cutter)

    def test_segment_along_its_length(self):
        """Figurine (brut R25, mandrin jusqu'à X -50) : coupe de X -46,823 (pointe à 21,529) à X -47,073 (pointe
        0,03 au-dessus de ce que le bord demande), chaque bout dégagé ; le contrôle prenait la pointe la plus basse
        d'un bout avec l'écart le plus petit de l'autre (« vers X -47.1 (à 21.5 mm de l'axe) »). Accepté ; un
        segment dont les deux bouts sont dégagés mais qui plonge au milieu (cône raide) : refusé."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        spec, radius = rotary.cutter_spec(_tool())
        cutter = rotary.cutter_from_spec(spec)
        zones = [(-110.0, -50.0, 25.0, "chuck")]
        need = 27.0 - 0.1
        z_end = need - rotary._edge_rise(cutter, 0.927) + 0.03 - 25.0
        moves = [("rapid", -46.823, 0.0, 10.0), ("plunge", -46.823, 0.0, -3.471), ("cut", -47.073, 0.0, z_end),
                 ("rapid", -47.073, 0.0, 10.0)]
        rotary.check_keepout(moves, zones, 25.0, radius, cutter=cutter)
        a = need + 0.05 - 25.0  # X -48 (bout de la zone grossie), bord nul
        b = need - rotary._edge_rise(cutter, 1.0) + 0.05 - 25.0  # X -47, bord du cône à 1 mm
        dip = [("rapid", -48.0, 0.0, 10.0), ("plunge", -48.0, 0.0, a), ("cut", -47.0, 0.0, b),
               ("rapid", -47.0, 0.0, 10.0)]
        with self.assertRaises(UserError):
            rotary.check_keepout(dip, zones, 25.0, radius, cutter=cutter)

    def test_four_axis_finishing_with_tapered_ball_next_to_the_chuck(self):
        """Pièce R15 à 2 mm du mandrin : ébauche 4 axes (plate 6) puis finition 4 axes avec la fraise conique,
        calculée ; chaque position garde la marge au mandrin grossi (bord exact de la fraise, tolérance 0,1)."""
        from cam2027.project import rotary

        proj, tool = _round_project("4-axis tapered ball by the chuck")
        self.addCleanup(proj.close)
        lib = proj.library
        flat = [t for t in lib.tools.values() if t.name.startswith("6 mm flat")][0]
        rough, _r = rotary.add_operation(proj, "rotary4_rough", "Rough", lib.assemblies_for_tool(flat.id)[0].id,
                                         flat.presets[0].id, params={})
        op, rec = rotary.add_operation(proj, "rotary4_finish", "Finish", lib.assemblies_for_tool(tool.id)[0].id,
                                       tool.presets[0].id, params={"from_rough": rough.Name, "stepover": 1.0,
                                                                   "sample": 0.5})
        self.assertIn(proj.operation_state(op), ("computed", "warning"))
        _l, moves = rotary.generate(proj, op)
        spec, radius = rotary.cutter_spec(tool)
        cutter = rotary.cutter_from_spec(spec)
        x0, x1, r, _n = ZONES[0]
        m_ = rotary.KEEPOUT_MARGIN
        memo = {}

        def edge(d):
            key = round(d, 4)
            if key not in memo:
                memo[key] = rotary._edge_rise(cutter, key - 5e-5)  # bord monotone : arrondi par défaut
            return memo[key]

        near = tilted = 0
        prev = moves[0]
        for m in moves[1:]:
            lo, hi = min(m[1], prev[1]), max(m[1], prev[1])
            if max(x0 - m_ - hi, lo - x1 - m_, 0.0) < radius:
                near += 1
                d0, d1 = (prev[4] if len(prev) > 4 else 0.0), (m[4] if len(m) > 4 else 0.0)
                dy = min(abs(d0), abs(d1)) if d0 * d1 > 0 else 0.0
                tilted += dy > 0
                # le long du segment (X et Z interpolés, 401 points) : à chaque point, écart en X au mandrin grossi
                # et dessous de la fraise (bord exact) à cet écart, point par point en Y (descente raide en droite
                # près du mandrin : sa pointe la plus basse n'est pas au bout le plus proche du mandrin)
                for j in range(401):
                    t = j / 400.0
                    x = prev[1] + t * (m[1] - prev[1])
                    gap = max(x0 - m_ - x, x - x1 - m_, 0.0)
                    if gap >= radius:
                        continue
                    h = 20.0 + prev[3] + t * (m[3] - prev[3])
                    w = math.sqrt(max(radius * radius - gap * gap, 0.0)) * (1.0 - 1e-6)
                    low = min(math.hypot(dy + v, h + edge(math.hypot(gap, v)))
                              for v in [w * (i / 16.0 - 1.0) for i in range(33)] + [max(-w, min(w, -dy))])
                    self.assertGreaterEqual(low, r + m_ - 0.1 - 1e-6, (prev, m, t))
            prev = m
        self.assertGreater(near, 10)

    def test_steep_diagonals_keep_an_extra_margin_by_the_chuck(self):
        """Finition 4 axes (descentes raides suivies en droite, e3b12c8c28) près du mandrin : une diagonale raide
        gardée reste à la marge du mandrin + ``DIAGONAL_KEEPOUT_EXTRA`` (0,5 mm) tout le long ; sinon le calcul
        remet la marche d'avant (palier puis descente verticale). Avant : 0,09 mm au-dessus du seuil du contrôle
        (21,988 mm de l'axe pour 21,9)."""
        from cam2027.project import rotary

        self.assertEqual(rotary.DIAGONAL_KEEPOUT_EXTRA, 0.5)
        proj, tool = _round_project("4-axis tapered ball, diagonals by the chuck")
        self.addCleanup(proj.close)
        lib = proj.library
        flat = [t for t in lib.tools.values() if t.name.startswith("6 mm flat")][0]
        rough, _r = rotary.add_operation(proj, "rotary4_rough", "Rough", lib.assemblies_for_tool(flat.id)[0].id,
                                         flat.presets[0].id, params={})
        op, _rec = rotary.add_operation(proj, "rotary4_finish", "Finish", lib.assemblies_for_tool(tool.id)[0].id,
                                        tool.presets[0].id, params={"from_rough": rough.Name, "stepover": 1.0,
                                                                    "sample": 0.5})
        _l, moves = rotary.generate(proj, op)
        spec, radius = rotary.cutter_spec(tool)
        cutter = rotary.cutter_from_spec(spec)
        x0, x1, r, _n = ZONES[0]
        m_ = rotary.KEEPOUT_MARGIN
        need = r + m_ + rotary.DIAGONAL_KEEPOUT_EXTRA - 1e-6
        memo = {}

        def edge(d):
            key = round(d, 4)
            if key not in memo:
                memo[key] = rotary._edge_rise(cutter, key - 5e-5)
            return memo[key]

        diagonals, worst = 0, float("inf")
        prev = moves[0]
        for m in moves[1:]:
            dx, dz = m[1] - prev[1], m[3] - prev[3]
            flat_y = (len(m) < 5 or m[4] == 0.0) and (len(prev) < 5 or prev[4] == 0.0)
            near = max(x0 - m_ - max(m[1], prev[1]), min(m[1], prev[1]) - x1 - m_, 0.0) < radius
            if (m[0] != "rapid" and flat_y and near and abs(dx) > 1e-9 and abs(m[2] - prev[2]) < 1e-9
                    and abs(dz) > rotary.STEEP_SLOPE * abs(dx)):
                diagonals += 1
                for j in range(401):
                    t = j / 400.0
                    x = prev[1] + t * dx
                    gap = max(x0 - m_ - x, x - x1 - m_, 0.0)
                    if gap >= radius:
                        continue
                    h = 20.0 + prev[3] + t * dz
                    w = math.sqrt(max(radius * radius - gap * gap, 0.0)) * (1.0 - 1e-6)
                    low = min(abs(h + edge(math.hypot(gap, v))) if abs(v) < 1e-12 else
                              math.hypot(v, h + edge(math.hypot(gap, v)))
                              for v in [w * (i / 16.0 - 1.0) for i in range(33)])
                    worst = min(worst, low)
                    self.assertGreaterEqual(low, need, (prev, m, t))
            prev = m
        self.assertGreater(len(moves), 100)


    def test_steep_clear_keeps_or_refuses_a_diagonal(self):
        """``_steep_clear`` directement (boule R3, mandrin grossi R22 jusqu'à X 0, brut R20) : une descente raide
        gardée en droite reste droite à 22,5 mm de l'axe ou plus tout le long, redevient une marche en dessous ;
        loin du mandrin, ou pas raide, elle n'est pas touchée."""
        from cam2027.project import rotary

        grown = [(-62.0, 0.0, 22.0)]
        cutter = _ball()

        def kept(xa, ha, xb, hb, obstacles=grown):
            run = [(xa, 0.0, ha - 20.0), (xb, 0.0, hb - 20.0)]
            return rotary._steep_clear(run, [False, True], obstacles, cutter, [], 20.0, 3.0)[1]

        self.assertTrue(kept(0.5, 24.0, 0.75, 23.0))  # 23 mm et plus de l'axe : au-dessus de 22,5
        self.assertFalse(kept(0.5, 22.6, 0.75, 21.5))  # bout bas à 21,5 (+ bord de la boule) : sous 22,5
        self.assertFalse(kept(0.5, 23.0, 0.75, 22.4))  # 22,4 + 0,095 de bord à 0,75 mm : 22,495, juste sous 22,5
        self.assertTrue(kept(0.5, 23.2, 0.75, 22.6))  # 22,6 + bord : au-dessus
        self.assertTrue(kept(30.5, 22.6, 30.75, 21.5))  # loin du mandrin (plus d'un rayon de fraise)
        self.assertTrue(kept(0.5, 21.9, 1.0, 21.8))  # pente douce : jamais remise en marche
        run = [(0.5, 0.0, 2.6), (0.75, 0.0, 1.5)]
        self.assertEqual(rotary._steep_clear(run, [False, False], grown, cutter, [], 20.0, 3.0), [False, False])

if __name__ == "__main__":
    unittest.main()
