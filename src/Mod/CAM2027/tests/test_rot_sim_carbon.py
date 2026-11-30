# SPDX-License-Identifier: LGPL-2.1-or-later
"""Contrôle matière 4 axes : points de la relecture du commit 649976c3 (entaille perpendiculaire à la pièce).

- deux morceaux de pièce enlevés sur le même rayon par la fraise sous la pièce ou dedans : le plus long rase un
  flanc presque parallèle au rayon, le plus court est loin de la surface ; le plus court ne doit pas être perdu ;
- ``gouge_at`` donne le rayon de l'intervalle de la pièce qui porte l'entaille après la mesure perpendiculaire ;
- une fraise qui entre sous le plancher et ressort au-dessus du dessus : entaille de toute l'épaisseur (le morceau
  noté pour ``under`` reste dans la pièce)."""

import math
import unittest

import numpy as np

from cam2027.project import sim, sim_rotary


def _plane(p0, u, v, su, sv):
    """Deux triangles du rectangle ``p0 ± su·u ± sv·v``."""
    p0, u, v = (np.asarray(a, float) for a in (p0, u, v))
    a, b, c, d = p0 - su * u - sv * v, p0 + su * u - sv * v, p0 + su * u + sv * v, p0 - su * u + sv * v
    return [(a, b, c), (a, c, d)]


def _triangles(*planes):
    tris = [t for plane in planes for t in plane]
    return tuple(np.array([t[i] for t in tris]) for i in range(3)) + ((0.0, 0.0),)


def _small_stock():
    """Petite fenêtre autour de θ = 0 (rayon vers +Z, axe A en (0, 0))."""
    st = sim_rotary.RadialStock(0.0, 2.0, 25.0, res=0.5, t0=-0.1, t1=0.1, res_t=0.02)
    i, j = 1, int(np.argmin(np.abs(st.ts)))
    t = float(st.ts[j])
    ray = np.array([0.0, math.sin(t), math.cos(t)])
    across = np.array([0.0, math.cos(t), -math.sin(t)])
    return st, i, j, np.array([float(st.xs[i]), 0.0, 0.0]), ray, across


class TestUnderPieces(unittest.TestCase):
    def test_short_piece_far_from_the_surface_kept(self):
        st, i, j, o, ray, across = _small_stock()
        shape = st.r.shape
        part = np.full(shape, 20.0)
        st.set_part(part, np.full(shape, 10.0))
        # deux entrées sur la cellule (règle de ``_cells`` : sortie sous le dessus, pen = sortie - max(s_min, plancher))
        sb, smin = np.array([10.5, 15.2]), np.array([9.0, 14.8])
        pen = sb - np.maximum(smin, 10.0)
        st._note_under(st.under.reshape(-1), st.under_lo.reshape(-1), st.under_hi.reshape(-1),
                       np.array([i * shape[1] + j]), np.array([0]), np.array([True, False]), sb, pen)
        # flanc presque parallèle au rayon (pente 0,02) qui le coupe en s = 10, dessus perpendiculaire en s = 20
        flank = _plane(o + 10.0 * ray, [1, 0, 0], ray + 0.02 * across, 50.0, 50.0)
        top = _plane(o + 20.0 * ray, [1, 0, 0], across, 50.0, 50.0)
        tri = _triangles(flank, top)
        true = float(np.min(sim._point_triangle_distance((o + 15.2 * ray)[None], *tri[:3])))
        self.assertGreater(true, 0.1)  # 0,104 mm sous la surface
        rep = st.compare(part, 0.02, lateral=0.0, triangles=tri)
        # avant : seul le morceau le plus long (rasant, 0,01 mm) était mesuré, entaille 0
        self.assertGreaterEqual(rep["gouge_max"], true - 1e-6)
        self.assertLessEqual(rep["gouge_max"], 0.5 + 1e-9)  # jamais plus que la mesure le long du rayon


class TestGougeAt(unittest.TestCase):
    def test_radius_of_the_interval_left_after_the_normal_measure(self):
        st, i, j, o, ray, across = _small_stock()
        shape = st.r.shape
        part = np.full(shape, 20.0)
        st.set_part(part, np.full(shape, 15.0), inner=(np.full((1,) + shape, 5.0), np.full((1,) + shape, 10.0)))
        st.deep_part[i, j] = 19.9  # extérieur : 0,1 mm sous un dessus perpendiculaire au rayon
        st.deep_inner[0][i, j] = 9.0  # intérieur : 1 mm le long du rayon, sous un dessus presque parallèle
        top = _plane(o + 20.0 * ray, [1, 0, 0], across, 50.0, 50.0)
        inner_top = _plane(o + 9.5 * ray, [1, 0, 0], ray + 0.005 * across, 50.0, 1.0)
        rep = st.compare(part, 0.02, lateral=0.0, triangles=_triangles(top, inner_top))
        self.assertAlmostEqual(rep["gouge_max"], 0.1, delta=0.01)  # l'extérieur
        self.assertAlmostEqual(rep["gouge_at"][2], 20.0, delta=1e-6)  # avant : 10, le dessus de l'intérieur


class TestThroughCut(unittest.TestCase):
    def test_tool_from_under_the_floor_to_above_the_top(self):
        st = sim_rotary.RadialStock(0.0, 10.0, 20.0, res=0.5)
        shape = st.r.shape
        part = np.full(shape, 12.0)
        st.set_part(part, np.full(shape, 10.0))
        # pointe à 9 sous le plancher (10), fraise plate d 2 : les rayons ressortent de 9 jusqu'au-dessus de 12
        st.sweep_states([(False, (5.0, 0.0, 9.0, 0.0))], sim.ToolProfile("flat", 2.0))
        k = st.under > 0
        self.assertTrue(k.any())
        self.assertTrue(np.all(st.under_lo[k] >= 10.0 - 1e-9))
        self.assertTrue(np.all(st.under_hi[k] <= 12.0 + 1e-9))
        self.assertAlmostEqual(st.compare(part, 0.02, lateral=0.0)["gouge_max"], 2.0, delta=1e-6)


if __name__ == "__main__":
    unittest.main()
