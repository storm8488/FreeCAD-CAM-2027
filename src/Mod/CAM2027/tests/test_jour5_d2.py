# SPDX-License-Identifier: LGPL-2.1-or-later
"""[D2] Contrôle matière plus rapide, jour 5 : mêmes cartes qu'avant (balayage par fenêtres communes, section dorée)
et que le calcul exact (fraise posée tous les 2 µm)."""

import math
import random
import unittest

from cam2027.project import sim

from .test_jour3_b2 import reference_sweep

TOOLS = {"flat": sim.ToolProfile("flat", 6.0), "ball": sim.ToolProfile("ball", 6.0),
         "bull": sim.ToolProfile("bull", 6.0, corner_radius=1.0),
         "cone60": sim.ToolProfile("cone", 12.7, tip_diameter=0.1, included_angle_deg=60),
         "cone90": sim.ToolProfile("cone", 12.7, tip_diameter=0.1, included_angle_deg=90),
         "cone_sharp": sim.ToolProfile("cone", 6.0, included_angle_deg=30)}


def polyline(rng, n, z_choices=(-1.0, 0.5, 2.0, 4.0)):
    """Polyligne aléatoire : segments minuscules, longs, points, pentes douces et raides, plongées."""
    import numpy as np

    p = [rng.uniform(5, 45), rng.uniform(5, 45), 2.0]
    P0, P1 = [], []
    for _k in range(n):
        step = rng.choice([0.0, 0.05, 0.3, 0.3, 2.0, 30.0])
        ang = rng.uniform(0, 2 * math.pi)
        q = [min(max(p[0] + step * math.cos(ang), -2.0), 52.0), min(max(p[1] + step * math.sin(ang), -2.0), 52.0), p[2]]
        r = rng.random()
        if r < 0.4:
            q[2] = p[2] + rng.uniform(-0.3, 0.3)  # V-carving : Z qui change à chaque mouvement
        elif r < 0.5:
            q[2] = rng.choice(z_choices)
        P0.append(list(p))
        P1.append(q)
        p = q
    return np.array(P0), np.array(P1)


def window_sweep(zmap, P0, P1, tool):
    """Balayage par fenêtres communes (``_sweep_chunk``, d'avant D2), segments découpés comme avant le paquet."""
    P0, P1 = sim.split_segments(P0, P1, tool)
    for start, stop in sim.chunk_bounds(P0, P1, zmap.res, tool.radius):
        zmap._sweep_chunk(P0[start:stop], P1[start:stop], tool)


class TestPairs(unittest.TestCase):
    def test_pairs_match_windows(self):
        """Pentes et plongées balayées par paires (segment, cellule de la capsule) : même carte que par fenêtres
        communes, pour tous les profils (écart d'arrondi seulement)."""
        import numpy as np

        rng = random.Random(11)
        for name, tool in TOOLS.items():
            for trial in range(3):
                P0, P1 = polyline(rng, 400)
                ref = sim.ZMap(0, 0, 50, 50, 5.0, 0.5)
                window_sweep(ref, P0, P1, tool)
                new = sim.ZMap(0, 0, 50, 50, 5.0, 0.5)
                new.sweep_arrays(P0, P1, tool)
                self.assertLess(float(np.abs(new.top - ref.top).max()), 1e-9, (name, trial))
                self.assertLess(new.top.min(), 2.0)


class TestConeExact(unittest.TestCase):
    def test_cone_on_slopes_matches_exact_sweep(self):
        """Conique sur des pentes et en V-carving (Z qui change à chaque mouvement) : minimum exact = fraise
        posée tous les 2 µm, à 1 µm près (la section dorée laissait jusqu'à quelques µm)."""
        import numpy as np

        rng = random.Random(3)
        for name in ("cone60", "cone90", "cone_sharp"):
            tool = TOOLS[name]
            P0, P1 = [], []
            p = [10.0, 10.0, 3.0]
            for _k in range(25):
                q = [p[0] + rng.uniform(-2, 2), p[1] + rng.uniform(-2, 2), max(0.0, p[2] + rng.uniform(-1.0, 1.0))]
                P0.append(p)
                P1.append(q)
                p = q
            segs = list(zip(P0, P1))
            z = sim.ZMap(-5, -5, 25, 25, 5.0, 0.25)
            z.sweep_arrays(np.array(P0, float), np.array(P1, float), tool)
            diff = z.top - reference_sweep(z, segs, tool)
            # la référence échantillonnée est au plus haut de 2 µm × pente : la carte exacte jamais au-dessus
            self.assertLess(float(diff.max()), 1e-6, name)
            self.assertLess(float(-diff.min()), 0.004, name)


if __name__ == "__main__":
    unittest.main()
