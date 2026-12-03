# SPDX-License-Identifier: LGPL-2.1-or-later
"""C156 (nuit 7) : finition 4 axes refusée parce que la queue ou le porte-outil frotterait la matière laissée par
l'ébauche. Le refus compare le corps à la matière restante AUTOUR de lui (plus à la matière la plus haute de tout
le brut), et le message dit de combien de mm sortir l'outil (porte-outil) ou allonger sa partie utile (queue)."""

import math
import unittest

STOCK = 30.0


def _stock(full_from=80.0):
    """Ébauche : matière laissée à R10 (profondeur -20) de X 0 à ``full_from``, brut entier (R30) au-delà."""
    from cam2027.project import rotary
    import numpy as np

    thetas = np.linspace(0.0, 2.0 * math.pi, 360, endpoint=False)
    xs = np.arange(0.0, 100.0 + 1e-9, 1.0)
    z = np.where(xs[None, :] < full_from, -20.0, 0.0) * np.ones((len(thetas), 1))
    return rotary.RotaryStock(thetas, xs, z, 0.0, 3.0)


def _line(x0, x1, z, y=0.0, dy=None):
    extra = () if dy is None else (dy,)
    return [("rapid", x0, y, 5.0) + extra, ("plunge", x0, y, z) + extra, ("cut", x1, y, z) + extra,
            ("rapid", x1, y, 5.0) + extra]


class TestBodiesAgainstLocalStock(unittest.TestCase):
    def test_body_clear_of_the_stock_around_it_is_accepted(self):
        """Pointe à R1, queue R3,2 à 28,8 mm au-dessus (R29,8) : là où elle passe, l'ébauche a laissé R10. Avant, le
        refus comparait au brut entier resté plus loin (R30, X 80..100) : faux refus."""
        from cam2027.project import rotary

        moves = _line(10.0, 20.0, 1.0 - STOCK)
        rotary.check_bodies_clear_stock(moves, [(3.175, 28.8)], STOCK, _stock(), stickout=35.0)
        tilted = _line(10.0, 20.0, 1.0 - STOCK, y=4.0, dy=3.0)
        rotary.check_bodies_clear_stock(tilted, [(3.175, 28.8)], STOCK, _stock(), stickout=35.0)

    def test_body_over_the_stock_left_is_refused_with_the_mm_to_add(self):
        """Porte-outil (au-dessus de la sortie d'outil) à 20 mm de la pointe : R21 contre le brut entier R30 près de
        X 80 : 9 mm qui manquent, arrondis au mm au-dessus avec 0,5 mm de marge : 10 mm."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        moves = _line(70.0, 79.0, 1.0 - STOCK)
        with self.assertRaises(UserError) as cm:
            rotary.check_bodies_clear_stock(moves, [(10.0, 20.0)], STOCK, _stock(), stickout=20.0)
        text = str(cm.exception)
        self.assertIn("10 mm", text)
        self.assertIn("stickout", text)
        self.assertNotIn("\n", text)

    def test_shank_refusal_asks_for_more_reach_not_more_stickout(self):
        """Queue de l'outil (sous la sortie d'outil) : sortir l'outil ne la remonte pas, il faut une partie utile
        plus longue."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        moves = _line(70.0, 79.0, 1.0 - STOCK)
        with self.assertRaises(UserError) as cm:
            rotary.check_bodies_clear_stock(moves, [(10.0, 20.0)], STOCK, _stock(), stickout=35.0)
        self.assertIn("10 mm", str(cm.exception))
        self.assertIn("reach", str(cm.exception))


class TestBodiesFullStockMessage(unittest.TestCase):
    def test_full_stock_refusal_gives_the_mm(self):
        """Sans ébauche (brut entier R25) : pointe à R8, porte-outil R14 à 10 mm : R18, 7 mm qui manquent : 8 mm."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        moves = [("rapid", 10.0, 0.0, 5.0), ("plunge", 10.0, 0.0, -17.0), ("cut", 20.0, 0.0, -17.0)]
        with self.assertRaises(UserError) as cm:
            rotary.check_bodies_clear(moves, [(14.0, 10.0)], 25.0, stickout=10.0)
        self.assertIn("8 mm", str(cm.exception))
        self.assertIn("stickout", str(cm.exception))


class TestFrenchRefusals(unittest.TestCase):
    def test_refusals_translated(self):
        import json
        import os

        from cam2027.project import rotary

        path = os.path.join(os.path.dirname(rotary.__file__), "..", "i18n", "fr.json")
        with open(path, encoding="utf-8") as f:
            fr = json.load(f)
        for key in (rotary.BODIES_HOLDER_REFUSAL, rotary.BODIES_SHANK_REFUSAL):
            self.assertIn(key, fr)
            self.assertIn("{e}", fr[key])


if __name__ == "__main__":
    unittest.main()
