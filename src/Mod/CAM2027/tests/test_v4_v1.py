# SPDX-License-Identifier: LGPL-2.1-or-later
"""Vrai 4 axes (V1) : hauteurs avec fraise décalée en Y, corps au-dessus de la pointe (porte-outil, pince),
reprise inclinée X Y Z A, ébauche puis finition depuis le brut laissé, zones interdites du mandrin et de la
contre-pointe, écriture G93 avec Y."""

import math
import os
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector
STOCK = 25.0
BALL = ("drop", 6.0, 3.0, 24.0)
FLAT = ("cyl", 6.0, 24.0)


def _cyl_x(r, x0, x1):
    return Part.makeCylinder(r, x1 - x0, V(x0, 0, 0), V(1, 0, 0))


def _box(lo, hi):
    return Part.makeBox(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], V(*lo))


def _model(shapes, **kw):
    from cam2027.project import rotary

    return rotary.RotaryModel(shapes, (0.0, 0.0), **kw)


#: champignon sur un noyau : noyau R8 (X 0..40), pied |Y| <= 2 jusqu'à Z 15, chapeau |Y| <= 6, Z 15..18
#: (X 10..30) : sous le chapeau, la fraise radiale ne descend pas le long du pied ; inclinée, elle y entre
CORE = (8.0, 0.0, 40.0)
STEM = ((10.0, -2.0, 0.0), (30.0, 2.0, 15.0))
CAP = ((10.0, -6.0, 15.0), (30.0, 6.0, 18.0))


def _mushroom():
    return [_cyl_x(*CORE), _box(*STEM), _box(*CAP)]


def _sdf_mushroom(P):
    """Distance signée des points ``P`` (n, 3) au champignon (négative dedans)."""
    import numpy as np

    def box(lo, hi):
        lo, hi = np.array(lo), np.array(hi)
        d = np.abs(P - (lo + hi) / 2.0) - (hi - lo) / 2.0
        return np.linalg.norm(np.maximum(d, 0.0), axis=1) + np.minimum(d.max(axis=1), 0.0)

    r, x0, x1 = CORE
    dr = np.hypot(P[:, 1], P[:, 2]) - r
    dx = np.maximum(x0 - P[:, 0], P[:, 0] - x1)
    cyl = np.hypot(np.maximum(dr, 0.0), np.maximum(dx, 0.0)) + np.minimum(np.maximum(dr, dx), 0.0)
    return np.minimum.reduce([cyl, box(*STEM), box(*CAP)])


def ball_centres(moves, radius, rt, step=0.1):
    """Centres de la boule (repère pièce) le long des mouvements, rapides compris, interpolés comme la machine
    (X, A, Z, Y linéaires) : décalage Y (``dy``) compris."""
    import numpy as np

    from cam2027.project import rotary

    out, prev = [], None
    for m in moves:
        q = tuple(m[1:4]) + ((m[4] if len(m) > 4 else 0.0),)
        if prev is not None:
            n = max(1, int(math.ceil(max(abs(a - b) for a, b in zip(q, prev)) / step)))
            for k in range(1, n + 1):
                t = float(k) / n
                x, y, z, dy = (p + (c - p) * t for p, c in zip(prev, q))
                out.append(rotary._tip(x, y, z + rt, dy, radius))
        prev = q
    return np.array(out)


class TestOffsetHeights(unittest.TestCase):
    """Étape 1 : hauteurs ``heights(..., dy)`` (fraise décalée en Y) : dy = 0 inchangé, dy ≠ 0 = calcul exact."""

    def test_dy_on_cylinder_matches_analytic(self):
        import numpy as np

        from cam2027.project import rotary

        rc = 15.0
        model = _model([_cyl_x(rc, 0.0, 40.0)])
        xs = np.linspace(8.0, 32.0, 13)
        ball, flat = rotary.cutter_from_spec(BALL), rotary.cutter_from_spec(FLAT)
        for theta in (0.0, 0.7, 2.5):
            base = model.heights(theta, xs, ball, 3.5)
            self.assertTrue(np.array_equal(base, model.heights(theta, xs, ball, 3.5, dy=0.0)))
            for dy in (0.0, 5.0, -10.0, 16.0):
                got = model.heights(theta, xs, ball, 3.5, dy=dy)
                want = math.sqrt((rc + 3.0) ** 2 - dy * dy) - 3.0  # centre de la boule à rc + 3 de l'axe
                self.assertLess(float(np.abs(got - want).max()), 0.01, (theta, dy, got, want))
                got = model.heights(theta, xs, flat, 3.5, dy=dy)
                near = max(0.0, abs(dy) - 3.0)  # point du fond plat le plus proche de l'axe
                want = math.sqrt(rc * rc - near * near)
                self.assertLess(float(np.abs(got - want).max()), 0.01, (theta, dy, got, want))
        # fraise à côté de la pièce : rien sous elle
        self.assertTrue(np.isnan(model.heights(0.3, xs, ball, 3.5, dy=19.0)).all())

    def test_bodies_lift_the_tip(self):
        """Porte-outil (corps plat R15 à 5 mm au-dessus de la pointe) : posé sur la collerette R20 (X 30..40) jusqu'à
        15 mm d'elle, il relève la pointe à 20 - 5 ; plus loin la boule descend sur le noyau R10."""
        import numpy as np

        from cam2027.project import rotary

        model = _model([_cyl_x(10.0, 0.0, 40.0), _cyl_x(20.0, 30.0, 40.0)])
        xs = np.array([5.0, 10.0, 14.0, 16.0, 20.0, 25.0])
        ball = rotary.cutter_from_spec(BALL)
        for dy in (0.0, 4.0):
            free = model.heights(0.4, xs, ball, 3.5, dy=dy)
            core = math.sqrt(13.0 ** 2 - dy * dy) - 3.0
            self.assertLess(float(np.abs(free[:5] - core).max()), 0.01, free)
            got = model.heights(0.4, xs, ball, 3.5, dy=dy, bodies=[(15.0, 5.0)])
            ring = math.sqrt(400.0 - max(0.0, abs(dy) - 15.0) ** 2) - 5.0
            np.testing.assert_allclose(got[:3], free[:3], atol=1e-9)  # X <= 14 : corps à plus de 15 de la collerette
            self.assertLess(float(np.abs(got[3:] - ring).max()), 0.01, got)
            # corps plus haut que toute la pièce : sauté, hauteurs inchangées
            np.testing.assert_array_equal(model.heights(0.4, xs, ball, 3.5, dy=dy, bodies=[(15.0, 25.0)]), free)

    def test_parallel_same_as_serial(self):
        """Processus à part (``parallel_rotary``) : mêmes hauteurs qu'en série, décalage Y et corps compris."""
        import numpy as np

        from cam2027.project import parallel_rotary, rotary

        if parallel_rotary._python() is None:
            self.skipTest("python.exe de FreeCAD introuvable")
        model = _model(_mushroom())
        xs = np.linspace(5.0, 35.0, 31)
        jobs = [(0.2, xs), (1.3, xs, 6.0), (4.0, xs, -9.0)]
        bodies = [(10.0, 12.0)]
        cutter = rotary.cutter_from_spec(BALL)
        serial = [model.heights(j[0], j[1], cutter, 3.5, j[2] if len(j) > 2 else 0.0, bodies) for j in jobs]
        par = parallel_rotary.heights(model, jobs, BALL, 3.5, bodies=bodies)
        self.assertIsNotNone(par)
        for a, b in zip(serial, par):
            np.testing.assert_array_equal(a, b)


class TestTiltedRest(unittest.TestCase):
    """Étapes 2 et 3 : reprise inclinée ± α (A tourné, Y décalé), gardée là où elle descend sous la passe radiale."""

    @classmethod
    def setUpClass(cls):
        from cam2027.project import rotary

        cls.model = _model(_mushroom())
        cls.ball = rotary.cutter_from_spec(BALL)

    def _finish(self, **kw):
        from cam2027.project import rotary

        return rotary.finish_moves(self.model, STOCK, self.ball, 3.0, 1.0, 0.5, 5.0, x_range=(5.0, 35.0), **kw)

    def test_rest_goes_under_the_cap_without_gouge(self):
        import numpy as np

        from cam2027.project import rotary

        radial, rinfo = self._finish(tilt=False)
        moves, info = self._finish(tilt_deg=30.0, rest_threshold=0.2)
        self.assertEqual(moves[:len(radial)], radial)  # la passe radiale d'abord, inchangée
        rest = moves[len(radial):]
        self.assertTrue(rest and all(len(m) == 5 for m in rest))
        self.assertTrue(rotary.has_y_offset(moves))
        self.assertGreater(info["rest_segments"], 0)
        self.assertGreater(info["rest_depth"], 1.0, info)  # sous le chapeau : bien plus bas que la passe radiale
        self.assertAlmostEqual(abs(rest[0][4]), info["tilt_offset"], places=9)
        # aucune entaille : centre de la boule à au moins son rayon de la pièce, liaisons et rapides compris
        for mv in (radial, moves):
            C = ball_centres(mv, STOCK, 3.0)
            self.assertGreater(float(_sdf_mushroom(C).min()), 3.0 - 0.05)
        # pointe jamais de l'autre côté du plan de l'axe
        self.assertGreaterEqual(min(m[3] for m in moves if m[0] != "rapid"), -STOCK)
        # la reprise entre sous le chapeau (centre de la boule entre le noyau et le chapeau, contre le pied), où la
        # passe radiale n'arrive pas
        def under_cap(mv):
            C = ball_centres([m for m in mv if 10.0 < m[1] < 30.0], STOCK, 3.0)
            sel = (np.abs(C[:, 1]) < 5.5) & (C[:, 2] > 8.0) & (C[:, 2] < 11.9) & (C[:, 0] > 12) & (C[:, 0] < 28)
            return int(sel.sum())

        self.assertEqual(under_cap(radial), 0)
        self.assertGreater(under_cap(rest), 20)

    def test_threshold_and_tilt_limits(self):
        from cam2027.i18n import UserError

        _m, few = self._finish(rest_threshold=3.0)
        _m, many = self._finish(rest_threshold=0.2)
        self.assertLess(few["rest_points"], many["rest_points"])
        for bad in (0.0, 75.0):
            with self.assertRaises(UserError):
                self._finish(tilt_deg=bad)
        with self.assertRaises(UserError):
            self._finish(rest_threshold=-0.1)


class TestRoughThenFinish(unittest.TestCase):
    """Ébauche 4 axes par niveaux (fraise plate) puis finition depuis le brut qu'elle laisse."""

    def test_finish_from_rough_stock(self):
        import numpy as np

        from cam2027.project import rotary

        model = _model(_mushroom())
        flat, ball = rotary.cutter_from_spec(FLAT), rotary.cutter_from_spec(BALL)
        rough, rinfo, stock = rotary.rough_moves(model, STOCK, flat, 3.0, 2.0, 0.5, 5.0, step_down=3.0, leave=0.5,
                                                 x_range=(5.0, 35.0))
        self.assertGreater(rinfo["levels"], 3)
        cuts = [m for m in rough if m[0] != "rapid"]
        self.assertTrue(cuts)
        # pas de passe de finition : rien sous la surépaisseur (hauteurs de la fraise plate + 0,5)
        self.assertGreaterEqual(min(m[3] for m in cuts), -STOCK + 8.0 + 0.5 - 0.01)  # triangulation du noyau
        self.assertLess(stock.top(), 0.0)  # la surface du brut est partie partout sur la pièce
        self.assertEqual(float(stock.at(0.0, 0.0)), 0.0)  # hors des X de l'ébauche : brut entier
        # plus de matière que la pièce sur la ligne du dessus (chapeau à 18 de l'axe, laissé 0,5)
        self.assertGreaterEqual(float(stock.at(0.0, 20.0)), 18.0 + 0.5 - STOCK - 1e-6)
        _m, alone = rotary.finish_moves(model, STOCK, ball, 3.0, 1.0, 0.5, 5.0, x_range=(5.0, 35.0), tilt=False)
        moves, after = rotary.finish_moves(model, STOCK, ball, 3.0, 1.0, 0.5, 5.0, x_range=(5.0, 35.0), start=stock)
        # sans ébauche, la finition prend toute l'épaisseur du brut ; après elle, ce qu'elle a laissé seulement
        self.assertGreater(alone["engagement"], 10.0)
        # (au bord du chapeau, la matière restante est prise sur la plus haute des lignes voisines de l'ébauche)
        self.assertLess(after["engagement"], alone["engagement"] - 4.0, after)
        # pièce lisse : la finition n'enlève que la surépaisseur laissée (plus le bord de la fraise entre les lignes)
        smooth = _model([_cyl_x(12.0, 0.0, 40.0)])
        _r, _i, st = rotary.rough_moves(smooth, STOCK, flat, 3.0, 2.0, 0.5, 5.0, step_down=3.0, leave=0.5,
                                        x_range=(5.0, 35.0))
        _m, fin = rotary.finish_moves(smooth, STOCK, ball, 3.0, 1.0, 0.5, 5.0, x_range=(5.0, 35.0), start=st)
        self.assertLess(fin["engagement"], 0.5 + 0.3, fin)
        self.assertEqual(fin["rest_segments"], 0)  # rien à reprendre sur un cylindre
        # approches plus basses : au-dessus du brut laissé, pas de la surface du brut
        approaches = [m[3] for m in moves if m[0] == "rapid" and m[3] < 4.9]
        self.assertTrue(approaches and max(approaches) < 0.0)
        C = ball_centres(moves, STOCK, 3.0)
        self.assertGreater(float(_sdf_mushroom(C).min()), 3.0 - 0.05)
        self.assertTrue(np.isfinite(after["rest_depth"]))

    def test_rough_refuses_bad_values(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        model = _model([_cyl_x(10.0, 0.0, 20.0)])
        flat = rotary.cutter_from_spec(FLAT)
        for kw in ({"step_down": 0.0}, {"step_down": 2.0, "leave": -1.0}):
            with self.assertRaises(UserError):
                rotary.rough_moves(model, STOCK, flat, 3.0, 2.0, 0.5, 5.0, **kw)


if __name__ == "__main__":
    unittest.main()
