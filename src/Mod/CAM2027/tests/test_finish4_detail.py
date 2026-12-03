# SPDX-License-Identifier: LGPL-2.1-or-later
"""Finition 4 axes : finesse le long d'une passe (comparaison Aspire / Fraiz, carpe koï, T11 conique R0,5).

Constats sur le G-code de l'utilisateur (finition 4 axes, échantillon 0,25 mm) :
- une paroi à 66° (pente 2,24, celle des reliefs de la carpe) sortait en marches de 0,25 mm x 0,56 mm : jusqu'à
  0,55 mm de matière laissée, descentes à l'avance de plongée (``_stairs`` : pente > 2 = marche, jamais affinée) ;
- un creux étroit entre deux points calculés n'était pas suivi (le raffinement n'insérait un point que si le
  parcours entrait dans la pièce, jamais s'il restait au-dessus).

Référence indépendante du raffinement : hauteurs exactes de la fraise (``RotaryModel.heights``) tous les 0,005 mm."""

import math
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector
STOCK = 12.0
T11 = ("ballcone", 1.0, 6.35, math.radians(5.4))
TOOL_R = 6.35 / 2.0
#: profil (X, rayon) tourné autour de X : palier, paroi à 66° (pente 2,24), palier bas, creux en V de 0,6 mm,
#: épaulement vertical
WALL = (10.0, 10.0 + 3.0 / 2.24)
GROOVE = (15.125, 0.3, 0.3)  # centre (entre deux points calculés : 15,0 et 15,25), demi-largeur, profondeur
STEP_X = 25.0
PROFILE = [(0.0, 10.0), (WALL[0], 10.0), (WALL[1], 7.0), (GROOVE[0] - GROOVE[1], 7.0),
           (GROOVE[0], 7.0 - GROOVE[2]), (GROOVE[0] + GROOVE[1], 7.0), (STEP_X, 7.0), (STEP_X, 9.0), (40.0, 9.0)]


def _part():
    pts = [V(0.0, 0.0, 0.0)] + [V(x, 0.0, r) for x, r in PROFILE] + [V(40.0, 0.0, 0.0), V(0.0, 0.0, 0.0)]
    return Part.Face(Part.makePolygon(pts)).revolve(V(0, 0, 0), V(1, 0, 0), 360.0)


def _line(moves, n=0):
    """Parcours ``[(x, rayon de la pointe, genre)]`` de la ligne ``n`` (0 : A = 0) : plongée d'arrivée puis coupes."""
    ys = sorted(set(round(m[2], 9) for m in moves))
    return [(m[1], STOCK + m[3], m[0]) for m in moves if abs(m[2] - ys[n]) < 1e-9 and m[0] != "rapid"]


def _path_at(pts, xs):
    """Hauteur du parcours aux ``xs`` (marches verticales : la plus haute des deux au même X)."""
    import numpy as np

    px = np.array([p[0] for p in pts])
    pz = np.array([p[1] for p in pts])
    out = np.empty(len(xs))
    for i, x in enumerate(xs):
        k = int(np.searchsorted(px, x, side="left"))
        if k < len(px) and abs(px[k] - x) < 1e-12:
            j = k
            while j + 1 < len(px) and abs(px[j + 1] - x) < 1e-12:
                j += 1
            out[i] = max(pz[k:j + 1])
        else:
            a, b = k - 1, k
            out[i] = pz[a] + (pz[b] - pz[a]) * (x - px[a]) / (px[b] - px[a])
    return out


class TestFinish4Detail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import numpy as np

        from cam2027.project import rotary

        cls.model = rotary.RotaryModel([_part()], (0.0, 0.0))
        cls.cutter = rotary.cutter_from_spec(T11)
        # peu de lignes (pas de 15 mm) : la finesse le long de la passe ne dépend pas de leur nombre
        cls.moves, cls.info = rotary.finish_moves(cls.model, STOCK, cls.cutter, TOOL_R, 15.0, 0.25, 5.0,
                                                  x_range=(5.0, 35.0), tilt=False)
        cls.pts = _line(cls.moves)
        cls.xs = np.arange(5.5, 34.5, 0.005)
        cls.exact = np.asarray(cls.model.heights(0.0, cls.xs, cls.cutter, TOOL_R + 0.5), dtype=float)
        cls.path = _path_at(cls.pts, cls.xs)

    def _excess(self, x0, x1):
        sel = (self.xs >= x0) & (self.xs <= x1)
        return float((self.path - self.exact)[sel].max())

    def test_steep_wall_is_followed_not_stepped(self):
        """Paroi à 66° : droite le long de la paroi (à 0,02 mm près), plus de marches de 0,25 mm (0,5 mm laissé)."""
        self.assertLess(self._excess(WALL[0] - 0.5, WALL[1] + 0.5), 0.02)
        vertical = [b for a, b in zip(self.pts, self.pts[1:])
                    if abs(a[0] - b[0]) < 1e-12 and WALL[0] < b[0] < WALL[1]]
        self.assertEqual(vertical, [], "stair moves left on the 66 degree wall")
        # la droite qui descend la paroi garde l'avance de plongée de la marche qu'elle remplace (finition sans
        # ébauche : la fraise y descend dans la matière) ; la ligne suivante la remonte à l'avance de coupe
        on_wall = [(a, p) for a, p in zip(self.pts, self.pts[1:]) if WALL[0] < p[0] <= WALL[1] and p[1] < a[1]]
        down = [p for a, p in on_wall if a[1] - p[1] > 2.0 * (p[0] - a[0])]  # pente de la paroi : 2,24
        self.assertGreater(len(down), 3)
        self.assertEqual(set(p[2] for p in down), {"plunge"})
        # arrondi du haut de la paroi (la boule roule sur l'arête, pente < 2) : coupe
        self.assertEqual(set(p[2] for a, p in on_wall if a[1] - p[1] <= 2.0 * (p[0] - a[0])), {"cut"})
        back = _line(self.moves, 1)
        self.assertGreater(back[1][0], back[-1][0])  # parcourue à l'envers
        up = [p for a, p in zip(back, back[1:]) if WALL[0] <= p[0] < WALL[1] and p[1] > a[1] + 0.05]
        self.assertTrue(up)
        self.assertEqual(set(p[2] for p in up), {"cut"})

    def test_narrow_groove_between_samples_is_followed(self):
        """Creux en V de 0,6 mm centré entre deux points calculés : la boule y descend de 0,1 mm, le parcours aussi."""
        centre = GROOVE[0]
        dip = float(self.exact[abs(self.xs - centre) < 0.0026].min())
        self.assertAlmostEqual(dip, 7.0 - 0.1, delta=0.01)  # boule R0,5 posée sur les deux bords du creux
        self.assertLess(self._excess(centre - 0.5, centre + 0.5), 0.02)

    def test_whole_pass_within_tolerance_and_no_gouge(self):
        """Toute la passe : jamais plus de 0,01 mm dans la pièce, jamais plus de 0,02 mm au-dessus hors de
        l'épaulement vertical (là, marche gardée : la fraise ne peut pas suivre une paroi verticale)."""
        import numpy as np

        d = self.path - self.exact
        self.assertGreater(float(d.min()), -0.01)
        away = np.abs(self.xs - STEP_X) > 0.75  # flanc du cône (5,4°) contre l'arête : 0,65 mm
        self.assertLess(float(d[away].max()), 0.02)
        # épaulement vertical : la matière laissée par la marche reste à moins de 0,02 mm de la paroi (en X)
        near = ~away & (d > 0.02)
        if near.any():
            # hauteur exacte au même niveau que le parcours trouvée à moins de 0,02 mm en X
            for x, z in zip(self.xs[near][::7], self.path[near][::7]):
                close = np.abs(self.xs - x) <= 0.02
                self.assertTrue((self.exact[close] >= z - 0.02).any(), (x, z))

    def test_point_count_stays_small(self):
        """Raffinement là où il sert : pas plus de points qu'un échantillon uniforme de 0,05 mm."""
        self.assertLess(len(self.pts), int(30.0 / 0.05))


if __name__ == "__main__":
    unittest.main()
