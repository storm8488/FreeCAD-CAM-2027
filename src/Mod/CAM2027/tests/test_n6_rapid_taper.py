# SPDX-License-Identifier: LGPL-2.1-or-later
"""Contrôle matière 4 axes : rapides « dans la matière » fantômes en fin de passe (fc-4axes-tapered, nuit 6).

Figurine, finition 4 axes inclinée avec la fraise conique à bout rond de l'utilisateur (R0,5, 5,4° par côté,
Ø6,35) : le contrôle signalait 5 rapides dans la matière, les remontées verticales (X et A fixes) à la fin des
morceaux de reprise inclinés. Une remontée le long de l'axe de la fraise ne balaie que ce que la fraise occupait
déjà à la dernière position de coupe (le rayon de la fraise ne diminue pas en montant) : fausse alerte. Cause :
l'entrée du rayon dans la fraise (``_first_inside``) était cherchée par 8 échantillons entre le plan du bout et
le haut du cône (28 mm ici) ; un rayon qui ne traverse le cône que sur 0,7 mm passait entre deux échantillons,
la coupe n'enlevait rien sur cette cellule, et la remontée (échantillons décalés) y trouvait la matière."""

import math
import unittest

import numpy as np

from cam2027.project import sim, sim_rotary

#: dernière position de coupe du morceau signalé (repro de la figurine) : X, décalage Y, pointe au-dessus de l'axe
X, DY, H = 37.36118674278259, 6.656651398024584, 3.129458969162595


def _taper():
    """Fraise de l'utilisateur telle que la simule le contrôle : boule R0,5 tangente au cône de 10,8° (inclus),
    queue Ø6,35."""
    return sim.ToolProfile("taperball", 6.35, corner_radius=0.5, included_angle_deg=10.8)


def _dense(profile, dx, d, dy, h, s_max=40.0, n=400001):
    """Intervalle exact (échantillonnage fin) du rayon d'angle ``d`` (depuis la verticale de la fraise) dans la
    fraise : ``(entrée, sortie)`` ou None."""
    s = np.linspace(0.0, s_max, n)
    q = np.sqrt(dx * dx + (s * math.sin(d) - dy) ** 2)
    ins = (q <= profile.radius) & (s * math.cos(d) - h >= profile.lift(np.minimum(q, profile.radius)))
    return (float(s[ins].min()), float(s[ins].max())) if ins.any() else None


def _first(profile, dx, d, dy, h):
    """``_first_inside`` sur un rayon, bornes calculées comme ``_cells`` (cylindre de la fraise, plan du bout)."""
    sd, cd = math.sin(d), math.cos(d)
    w = math.sqrt(profile.radius ** 2 - dx * dx)
    sa = max(min((dy - w) / sd, (dy + w) / sd), 0.0)
    sb = max((dy - w) / sd, (dy + w) / sd)
    lo = max(sa, h / cd)
    a = lambda v: np.array([v], dtype=float)  # noqa: E731
    smin, found = sim_rotary.RadialStock._first_inside(profile, a(dx), a(sd), a(cd), a(dy), a(h), a(sa), a(sb),
                                                       a(lo))
    return float(smin[0]), bool(found[0])


class TestTaperEntry(unittest.TestCase):
    def test_thin_crossing_of_the_cone_is_found(self):
        """Le rayon de la cellule signalée (X - 0,611, 0,8876 rad de la verticale de la fraise) traverse le cône sur
        [8,285, 9,015] : l'entrée doit être trouvée (avant : aucun échantillon dedans, rien de coupé)."""
        p = _taper()
        exact = _dense(p, -0.611, 0.8876, DY, H)
        self.assertIsNotNone(exact)
        smin, found = _first(p, -0.611, 0.8876, DY, H)
        self.assertTrue(found)
        self.assertAlmostEqual(smin, exact[0], delta=1e-3)

    def test_entry_matches_dense_sampling_on_many_rays(self):
        """Rayons au hasard autour de la position signalée, fraise conique, conique à méplat et en V : entrée
        trouvée dès qu'un point du rayon est dans la fraise, au même endroit (à 1e-3 mm près)."""
        rng = np.random.default_rng(6)
        profiles = [_taper(), sim.ToolProfile("taperbull", 6.35, corner_radius=0.3, tip_diameter=0.4,
                                              included_angle_deg=10.8),
                    sim.ToolProfile("cone", 6.35, tip_diameter=0.2, included_angle_deg=20.0)]
        missed = []
        for p in profiles:
            for _ in range(150):
                dx = rng.uniform(-0.95, 0.95) * p.radius
                d = rng.uniform(0.3, 1.3)
                h = rng.uniform(0.5, 6.0)
                exact = _dense(p, dx, d, DY, h, n=200001)
                if exact is None or exact[1] - exact[0] < 1e-3:
                    continue
                smin, found = _first(p, dx, d, DY, h)
                if not found or abs(smin - exact[0]) > 1e-3:
                    missed.append((p.kind, round(dx, 3), round(d, 4), round(h, 3), exact, smin, found))
        self.assertEqual(missed, [])


class TestBallAndBullEntry(unittest.TestCase):
    """Même défaut, plus petit, avec la boule et la torique (décision de l'utilisateur : étendre la correction) :
    rayon presque parallèle à l'axe de la fraise qui ne traverse le bout qu'entre les deux derniers échantillons
    (0,118 mm d'écart sur la carte de ``test_same_maps_with_a_floor``, boule Ø3)."""

    def test_grazing_ray_of_the_floor_test(self):
        """Rayon de ce test (boule Ø3, pointe à h 10,248, dy 0,020) : dedans autour de 11,73, entre les
        échantillons 11,537 et 11,749 (avant : rien trouvé)."""
        p = sim.ToolProfile("ball", 3.0)
        exact = _dense(p, -1.3722222222222222, -0.04986655005698104, 0.02014891577172745, 10.247931475713157)
        self.assertIsNotNone(exact)
        smin, found = _first(p, -1.3722222222222222, -0.04986655005698104, 0.02014891577172745,
                             10.247931475713157)
        self.assertTrue(found)
        self.assertAlmostEqual(smin, exact[0], delta=1e-3)

    def test_entry_matches_dense_sampling_for_ball_and_bull(self):
        rng = np.random.default_rng(7)
        profiles = [sim.ToolProfile("ball", 3.0), sim.ToolProfile("ball", 6.0),
                    sim.ToolProfile("bull", 6.0, corner_radius=1.0)]
        missed = []
        for p in profiles:
            for _ in range(400):  # rayons près du bord du cylindre de la fraise, presque parallèles à son axe
                dx = rng.choice([-1.0, 1.0]) * rng.uniform(0.85, 0.99) * p.radius
                d = rng.uniform(-0.3, 0.3)
                dy = rng.uniform(-0.3, 0.3)
                h = rng.uniform(4.0, 12.0)
                exact = _dense(p, dx, d, dy, h, s_max=20.0, n=100001)
                if exact is None or exact[1] - exact[0] < 1e-3:
                    continue
                smin, found = _first(p, dx, d, dy, h)
                if not found or abs(smin - exact[0]) > 1e-3:
                    missed.append((p.kind, round(dx, 3), round(d, 4), round(dy, 3), round(h, 3), exact, smin, found))
        self.assertEqual(missed, [])


class TestRetractAlongTheToolAxis(unittest.TestCase):
    def test_vertical_retract_after_the_last_cut_is_not_in_material(self):
        """Pièce déjà ébauchée (rayon 8,871 partout, celui de la cellule signalée), dernière position de coupe de
        la figurine puis remontée verticale au plan de sécurité : aucun rapide dans la matière."""
        st = sim_rotary.RadialStock(30.0, 45.0, 25.0, res=0.5)
        st.r[:] = 8.871
        p = _taper()
        cut = (X, DY, H, 2.5731139829402117)
        up = (X, DY, 26.0, 2.5731139829402117)
        st.sweep_states([(False, cut)], p)
        self.assertEqual(st.sweep_states([(False, cut), (True, up)], p, resume=True), 0)
        self.assertEqual((st.rapid_hits, st.buried_hits), (0, 0))


if __name__ == "__main__":
    unittest.main()
