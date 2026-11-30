# SPDX-License-Identifier: LGPL-2.1-or-later
"""Vrai 4 axes sur la figurine : entaille résiduelle de la finition et fausses alertes de rapide du contrôle.

- contrôle matière 4 axes : un rapide qui descend dans une colonne déjà vidée (un creux d'une coupe qui touche la
  surface) n'est pas compté ; plus bas que le creux ou à côté, il l'est ;
- entaille mesurée perpendiculairement à la pièce (et non le long du rayon) au-delà de la tolérance : un flanc pris
  de biais n'est plus une fausse entaille, une vraie entaille reste vue."""

import math
import unittest

import numpy as np

from cam2027.project import sim, sim_rotary


class TestRapidInAClearedColumn(unittest.TestCase):
    def _stock(self):
        """Brut R12 ; A (fraise plate Ø10 de flanc, pièce tournée de 90°) creuse sous la surface le long du rayon
        θ = 0 jusqu'à ~11,5 ; B (plate Ø6 droite, pointe à 9,5) abaisse la surface à 9,5 au-dessus du creux."""
        st = sim_rotary.RadialStock(0.0, 20.0, 12.0, res=0.25)
        x = float(st.xs[40])
        st.sweep_states([(False, (x, -6.5, -3.0, math.pi / 2))], sim.ToolProfile("flat", 10.0))
        st.sweep_states([(False, (x, 0.0, 9.5, 0.0))], sim.ToolProfile("flat", 6.0))
        return st, x

    def test_no_false_rapid(self):
        """Rapide de la même plate Ø6 qui descend à 6 dans cette colonne : rien à enlever (avant : 1 rapide
        compté, la surface ``r`` restée à 9,5 sans tenir compte du creux qui la touche)."""
        st, x = self._stock()
        j = int(np.argmin(np.abs(st.ts)))
        self.assertLess(float(st.surface()[40, j]), 6.0)
        st.sweep_states([(True, (x, 0.0, 15.0, 0.0)), (True, (x, 0.0, 6.0, 0.0))], sim.ToolProfile("flat", 6.0))
        self.assertEqual((st.rapid_hits, st.buried_hits), (0, 0), st.rapid_hit_at)

    def test_rapid_below_the_hole_still_counted(self):
        """Le même rapide qui descend plus bas que le creux (pointe à 1, sous ~2,3) : compté."""
        st, x = self._stock()
        st.sweep_states([(True, (x, 0.0, 15.0, 0.0)), (True, (x, 0.0, 1.0, 0.0))], sim.ToolProfile("flat", 6.0))
        self.assertEqual(st.rapid_hits, 1)

    def test_rapid_beside_the_hole_still_counted(self):
        """Rapide décalé en X de 4 mm (hors du creux de A sur une partie de la fraise), descendu à 6 : compté."""
        st, x = self._stock()
        st.sweep_states([(True, (x + 4.0, 0.0, 15.0, 0.0)), (True, (x + 4.0, 0.0, 6.0, 0.0))],
                        sim.ToolProfile("flat", 6.0))
        self.assertEqual(st.rapid_hits, 1)


class TestGougeNormalToThePart(unittest.TestCase):
    """Entaille perpendiculaire à la pièce, pas le long du rayon : la boule d'une reprise inclinée prend un flanc
    presque parallèle aux rayons (figurine : 0,042 mm le long du rayon pour 0,004 mm d'entaille, export bloqué)."""

    def _run(self, depth, overhang=False):
        import FreeCAD
        import Part

        st = sim_rotary.RadialStock(0.0, 20.0, 12.0, res=0.25)
        # pièce : y dans [2, 6] ; les rayons proches de θ = 0 entrent par la face y = 2 presque de biais
        shapes = [Part.makeBox(20.0, 4.0, 22.0, FreeCAD.Vector(0.0, 2.0, -11.0))]
        if overhang:  # un surplomb plus loin sur les mêmes rayons : la face y = 2 est dans l'intervalle du bas
            shapes.append(Part.makeBox(20.0, 0.4, 0.4, FreeCAD.Vector(0.0, 2.1, 11.2)))
        part, floor, inner = st.part_intervals(shapes, (0.0, 0.0))
        st.set_part(part, floor, inner)
        # boule Ø6 contre la face y = 2, enfoncée de ``depth`` perpendiculairement à la face (axe de la fraise
        # selon Z, centre en y = 2 - 3 + depth, z = 10 : le rayon de la colonne θ = 0,198 y entre dans la pièce)
        st.sweep_states([(False, (10.125, -1.0 + depth, 7.0, 0.0))], sim.ToolProfile("ball", 6.0))
        along = st.compare(part, 0.02)
        normal = st.compare(part, 0.02, triangles=sim._triangles(shapes, 0.005) + ((0.0, 0.0),))
        return along, normal

    def test_grazing_flank_within_tolerance(self):
        along, normal = self._run(0.008)
        self.assertGreater(along["gouge_max"], 0.02)  # le long du rayon : 0,008 / sin θ
        self.assertEqual(normal["gouge_cells"], 0, normal["gouge_max"])

    def test_grazing_flank_under_an_overhang(self):
        """Même flanc sous un surplomb (intervalle plein plus bas sur le rayon) : figurine, X -34,8 à 2,9 mm de
        l'axe, 0,032 mm le long du rayon."""
        along, normal = self._run(0.008, overhang=True)
        self.assertGreater(along["gouge_max"], 0.02)
        self.assertEqual(normal["gouge_cells"], 0, normal["gouge_max"])

    def test_real_gouge_still_reported(self):
        along, normal = self._run(0.05)
        self.assertGreater(normal["gouge_cells"], 0)
        self.assertGreater(normal["gouge_max"], 0.045)
        self.assertLessEqual(normal["gouge_max"], along["gouge_max"] + 1e-9)


if __name__ == "__main__":
    unittest.main()
