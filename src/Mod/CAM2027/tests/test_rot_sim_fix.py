# SPDX-License-Identifier: LGPL-2.1-or-later
"""Contrôle matière 4 axes : trois faux positifs vus sur la figurine (diagnostic du 29/11).

- entaille fantôme : la pièce n'est pas pleine depuis l'axe (bouts de la figurine) ; la fraise qui passe entre
  l'axe et la pièce n'entaille rien ;
- rapides fantômes : une position pointe sur l'axe (Z0) coupe aussi ;
- reste exagéré : au pied d'une paroi raide, le reste se mesure à la tolérance latérale près."""

import math
import unittest

import FreeCAD
import numpy as np

from cam2027.project import sim, sim_rotary
from tests.test_rot_sim_a import SequentialStock


def _half_tube():
    """Tube r 6..9 le long de X (0..20) sans son dessus (z > 4,5) : la fraise peut descendre jusqu'à l'axe par
    le haut sans toucher la pièce."""
    import Part

    v = FreeCAD.Vector
    tube = Part.makeCylinder(9.0, 20.0, v(0, 0, 0), v(1, 0, 0)).cut(Part.makeCylinder(6.0, 20.0, v(0, 0, 0), v(1, 0, 0)))
    return tube.cut(Part.makeBox(30.0, 30.0, 10.0, v(-5, -15, 4.5)))


class TestPartFloor(unittest.TestCase):
    def test_floor_of_the_outer_solid_interval(self):
        import numpy as np

        st = sim_rotary.RadialStock(0.0, 20.0, 10.0, res=0.5)
        part, floor = st.part_radius([_half_tube()], (0.0, 0.0), with_floor=True)
        j = int(np.argmin(np.abs(st.ts - math.pi)))  # dessous : paroi entière
        self.assertAlmostEqual(float(np.nanmedian(part[:, j])), 9.0, delta=0.02)
        self.assertAlmostEqual(float(np.nanmedian(floor[:, j])), 6.0, delta=0.02)
        self.assertTrue(np.isnan(part[:, 0]).all() and np.isnan(floor[:, 0]).all())  # dessus : rien
        full = sim_rotary.RadialStock(0.0, 20.0, 10.0, res=0.5)
        import Part

        rod = Part.makeCylinder(8.0, 20.0, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0))
        p2, f2 = full.part_radius([rod], (0.0, 0.0), with_floor=True)
        self.assertTrue(np.isfinite(p2).all())
        self.assertTrue((f2 == 0.0).all())  # pleine jusqu'à l'axe
        self.assertTrue(np.array_equal(p2, full.part_radius([rod], (0.0, 0.0))))


class TestTouchingSolids(unittest.TestCase):
    def test_interface_between_two_solids_is_not_a_floor(self):
        """Relecture d'Astra : deux tubes coaxiaux qui se touchent (r 3..6 et 6..9), en deux formes ou en un
        composé : un seul intervalle plein [3, 9], plancher 3 (pas l'interface à 6)."""
        import Part

        v = FreeCAD.Vector

        def tube(a, b):
            return Part.makeCylinder(b, 20.0, v(0, 0, 0), v(1, 0, 0)).cut(Part.makeCylinder(a, 20.0, v(0, 0, 0),
                                                                                           v(1, 0, 0)))

        inner, outer = tube(3.0, 6.0), tube(6.0, 9.0)
        for shapes in ([inner, outer], [outer, inner], [Part.makeCompound([inner, outer])],
                       [tube(3.0, 7.0), outer]):  # deux formes qui se chevauchent
            st = sim_rotary.RadialStock(0.0, 20.0, 10.0, res=0.5)
            part, floor = st.part_radius(shapes, (0.0, 0.0), with_floor=True)
            self.assertAlmostEqual(float(np.nanmedian(part)), 9.0, delta=0.02)
            self.assertAlmostEqual(float(np.nanmedian(floor)), 3.0, delta=0.02, msg=len(shapes))
            self.assertTrue(np.array_equal(part, st.part_radius(shapes, (0.0, 0.0))))


class TestFloorCrossings(unittest.TestCase):
    """2e relecture d'Astra : traversées confondues et interfaces en série."""

    def floor(self, rows):
        idx = np.array([i for i, z, f in rows], dtype=np.int64)
        zz = np.array([z for i, z, f in rows], dtype=float)
        facing = np.array([f for i, z, f in rows], dtype=bool)
        return sim_rotary.RadialStock._floor_of(4, idx, zz, facing)

    def test_crossing_rules(self):
        E, S = True, False  # entrée (face tournée vers l'extérieur), sortie
        got = self.floor([
            (0, 9.0, E), (0, 3.0, S), (0, 3.0, S),  # arête commune au fond : une sortie
            (1, 10.0, E)] + [(1, z, f) for z in range(4, 10) for f in (E, S)] + [(1, 3.0, S)] + [  # 6 interfaces
            (2, 9.0, S), (2, 6.0, E), (2, 2.0, S), (2, 1.0, E)] + [  # triangulation retournée
            (3, 9.0, E), (3, 7.0, E), (3, 6.0, S), (3, 3.0, S)])  # deux solides qui se chevauchent
        self.assertEqual(got.tolist(), [3.0, 3.0, 6.0, 3.0])
        self.assertEqual(self.floor([(0, 9.0, E), (0, 5.0, S), (0, 4.0, S)]).tolist()[0], 0.0)  # incohérent
        self.assertEqual(self.floor([(0, 9.0, E)]).tolist()[0], 0.0)  # pleine jusqu'à l'axe

    def test_box_and_stacked_boxes(self):
        import Part

        v = FreeCAD.Vector
        boxes = [Part.makeBox(3.0, 2.0, 1.0, v(0, -1, z)) for z in range(3, 10)]
        for shapes in ([Part.makeBox(3.0, 2.0, 6.0, v(0, -1, 3))], [Part.makeCompound(boxes)]):
            st = sim_rotary.RadialStock(0.0, 3.0, 12.0, res=0.25, t0=-0.05, t1=0.05, res_t=0.01)
            part, floor = st.part_radius(shapes, (0.0, 0.0), with_floor=True)
            self.assertTrue(np.isfinite(part).all())
            self.assertAlmostEqual(float(floor.min()), 3.0, delta=0.01)
            self.assertAlmostEqual(float(floor.max()), 3.0, delta=0.01)


class TestExactExit(unittest.TestCase):
    def test_cone_exit_is_not_below_the_true_exit(self):
        """2e relecture d'Astra : cône Ø5 pointu (demi-angle atan 0,5), pointe sur l'axe, dy 1, rayon à
        (sin, cos) = (0,6 ; 0,8) : la fraise occupe [1, 5] ; la sortie calculée n'est pas sous 5 (sinon un brut de
        rayon 4,99998 ne descendrait pas)."""
        cone = sim.ToolProfile("cone", 5.0, tip_diameter=0.0, included_angle_deg=math.degrees(2 * math.atan(0.5)))
        one = np.ones(1)
        sb = one * (1.0 + 2.5) / 0.6
        out = sim_rotary.RadialStock._last_inside(cone, one, sb, 0 * one, 0.6 * one, 0.8 * one, one, 0 * one)
        self.assertGreaterEqual(float(out[0]), 5.0 - 1e-9)
        self.assertLess(float(out[0]), 5.0 + 1e-3)

    def test_surface_not_lowered_through_material_above_the_ball(self):
        """Relecture d'Astra : boule Ø18 pointe sur l'axe ; le rayon à 60° de sa verticale sort de la boule à 9,
        la sortie du cylindre (10,4) est au-delà du brut (10) : la matière 9..10 reste, la surface ne descend pas
        à 0."""
        for cls in (sim_rotary.RadialStock, SequentialStock):
            st = cls(0.0, 20.0, 10.0, res=0.5)
            st.sweep_states([(False, (10.0, 0.0, 0.0, 0.0))], sim.ToolProfile("ball", 18.0))
            i = int(np.argmin(np.abs(st.xs - 10.0)))
            j = int(np.argmin(np.abs(st.ts - math.pi / 3)))
            self.assertLess(float(st.deep[i, j]), 0.5, cls)  # la boule passe bien sur ce rayon
            self.assertGreater(float(st.r[i, j]), 9.9, cls)


class TestPhantomGouge(unittest.TestCase):
    def _check(self, cls, states):
        st = cls(0.0, 20.0, 10.0, res=0.5)
        part, floor = st.part_radius([_half_tube()], (0.0, 0.0), with_floor=True)
        st.set_part(part, floor)
        st.sweep_states(states, sim.ToolProfile("ball", 2.0))
        return st, st.compare(part)

    def test_tool_between_the_axis_and_the_part(self):
        """Boule Ø2 pointe sur l'axe, sous le dessus ouvert du tube : elle passe dans le vide sous la paroi (rayons
        à 60..82° de sa verticale) : pas d'entaille (avant : ~9 mm, toute l'épaisseur depuis l'axe)."""
        states = [(False, (2.0, 0.0, 0.01, -0.3)), (False, (18.0, 0.0, 0.01, -0.3)), (False, (18.0, 0.0, 0.01, 0.3)),
                  (False, (2.0, 0.0, 0.01, 0.3))]
        for cls in (sim_rotary.RadialStock, SequentialStock):
            st, rep = self._check(cls, states)
            self.assertLess(float(st.deep[:, 20].min()), 3.0, cls)  # la fraise passe bien sous la paroi
            self.assertLessEqual(rep["gouge_max"], 0.02, cls)

    def test_tool_in_the_wall(self):
        """Témoin : la même boule, pointe à 7 dans la paroi du dessous : entaille de 2 mm."""
        states = [(False, (2.0, 0.0, 7.0, math.pi)), (False, (18.0, 0.0, 7.0, math.pi))]
        for cls in (sim_rotary.RadialStock, SequentialStock):
            _st, rep = self._check(cls, states)
            self.assertAlmostEqual(rep["gouge_max"], 2.0, delta=0.05)

    def test_floor_between_the_ball_and_its_cylinder(self):
        """Figurine (bout X -45,8) : boule Ø6 pointe sur l'axe, rayons à 60..70° de sa verticale ; la paroi
        intérieure de la pièce (3,2) est hors de la boule mais sous la sortie du cylindre de la fraise (3/sin) :
        pas d'entaille (la sortie du rayon est celle de la boule, pas du cylindre)."""
        import Part

        v = FreeCAD.Vector
        tube = Part.makeCylinder(9.0, 20.0, v(0, 0, 0), v(1, 0, 0)).cut(Part.makeCylinder(3.2, 20.0, v(0, 0, 0),
                                                                                         v(1, 0, 0)))
        s, c = 30.0 * math.sin(math.pi / 3), 30.0 * math.cos(math.pi / 3)
        wedge = Part.Face(Part.makePolygon([v(-5, 0, 0), v(-5, s, c), v(-5, s, 40), v(-5, -s, 40), v(-5, -s, c),
                                            v(-5, 0, 0)])).extrude(v(30, 0, 0))
        part_shape = tube.cut(wedge)  # sans le secteur |thêta| < 60° autour du dessus
        for dy in (0.0, 0.5):
            states = [(False, (2.0, dy, 0.0, 0.0)), (False, (18.0, dy, 0.0, 0.0))]
            for cls in (sim_rotary.RadialStock, SequentialStock):
                st = cls(0.0, 20.0, 10.0, res=0.5)
                part, floor = st.part_radius([part_shape], (0.0, 0.0), with_floor=True)
                j = int(np.argmin(np.abs(st.ts - math.radians(62.0))))
                self.assertAlmostEqual(float(np.nanmedian(floor[:, j])), 3.2, delta=0.02)
                st.set_part(part, floor)
                st.sweep_states(states, sim.ToolProfile("ball", 6.0))
                self.assertLess(float(np.median(st.deep[:, j])), 0.1, cls)  # elle passe bien sous la paroi
                rep = st.compare(part)
                if dy == 0.0:
                    self.assertLessEqual(rep["gouge_max"], 0.02, cls)
                else:  # décalée de 0,5 vers la paroi : la boule y mord par-dessous de quelques dixièmes, pas
                    # de toute l'épaisseur (5,8)
                    self.assertGreater(rep["gouge_max"], 0.2, cls)
                    self.assertLess(rep["gouge_max"], 1.0, cls)

    def test_same_maps_with_a_floor(self):
        """Moteur par paquets et référence séquentielle : mêmes cartes et mêmes entailles avec un plancher."""
        import numpy as np
        from tests.test_rot_sim_a import R, _lines

        ref, new = SequentialStock(0.0, 30.0, R, res=0.4), sim_rotary.RadialStock(0.0, 30.0, R, res=0.4)
        X, T = np.meshgrid(new.xs, new.ts, indexing="ij")
        floor = np.where(np.cos(T) > 0.0, R - 4.5 + np.sin(X), 0.0)
        part = np.where(np.cos(T) > 0.0, R - 1.0 + 0.5 * np.sin(X / 2.0), R - 2.0)
        for st in (ref, new):
            st.set_part(part, floor)
            st.sweep_states(_lines(5), sim.ToolProfile("ball", 3.0))
        self.assertLess(float(np.abs(ref.r - new.r).max()), 1e-9)
        self.assertTrue((new.deep_part > new.deep + 1e-6).any())  # le plancher compte
        self.assertTrue((new.under > 0.1).any())  # fraise sous le dessus, sans ressortir
        a, b = ref.compare(part), new.compare(part)
        self.assertGreater(b["gouge_cells"], 0)
        self.assertTrue((ref.gouge_mask() == new.gouge_mask()).all())
        self.assertAlmostEqual(a["gouge_max"], b["gouge_max"], places=6)


class TestRapidFromTheAxis(unittest.TestCase):
    def test_retract_from_a_tip_on_the_axis(self):
        """Niveau d'ébauche à h = 1 sur un tour, descente en G1 jusqu'à la pointe sur l'axe (Z0), dégagement G0 :
        pas de rapide dans la matière (avant : la position Z0 était ignorée)."""
        ball = sim.ToolProfile("ball", 6.0)
        two = 2.0 * math.pi
        states = [(True, (10.0, 0.0, 15.0, 0.0)), (False, (10.0, 0.0, 1.0, 0.0)), (False, (10.0, 0.0, 1.0, two)),
                  (False, (10.0, 0.0, 0.02, two)), (False, (10.25, 0.0, 0.0, two)), (True, (10.25, 0.0, 3.0, two))]
        for cls in (sim_rotary.RadialStock, SequentialStock):
            st = cls(0.0, 20.0, 10.0, res=0.5)
            self.assertEqual(st.sweep_states(states, ball), 0, cls)
            self.assertEqual(st.rapid_hits, 0, cls)
            self.assertLess(float(st.r.min()), 0.3, cls)  # le fond à l'axe est enlevé

    def test_rapid_in_fresh_stock_still_counted(self):
        ball = sim.ToolProfile("ball", 6.0)
        for cls in (sim_rotary.RadialStock, SequentialStock):
            st = cls(0.0, 20.0, 10.0, res=0.5)
            st.sweep_states([(True, (-10.0, 0.0, 0.5, 0.0)), (True, (15.0, 0.0, 0.5, 0.0))], ball)
            self.assertEqual(st.rapid_hits, 1, cls)
            st = cls(0.0, 20.0, 10.0, res=0.5)
            st.sweep_states([(True, (-10.0, 0.0, 0.0, 0.0)), (True, (15.0, 0.0, 0.0, 0.0))], ball)
            self.assertEqual(st.rapid_hits, 1, cls)  # pointe sur l'axe : vérifiée aussi


class TestLeftoverAtWalls(unittest.TestCase):
    def test_lamella_at_the_foot_of_a_steep_wall(self):
        """Paroi radiale (pièce 9 sur thêta 0..90°, 5 ailleurs), 0,3 mm de reste partout et une lamelle d'une cellule
        au pied de la paroi restée à la hauteur du mur : reste ~ 0,3 (avant : 4, la hauteur du mur)."""
        import numpy as np

        st = sim_rotary.RadialStock(0.0, 20.0, 10.0, res=0.5)
        X, T = np.meshgrid(st.xs, st.ts, indexing="ij")
        part = np.where(T < math.pi / 2, 9.0, 5.0)
        st.r = part + 0.3
        st.deep = part.copy()
        j = int(np.searchsorted(st.ts, math.pi / 2))  # première colonne au pied de la paroi
        st.r[:, j] = 9.0
        rep = st.compare(part)
        self.assertAlmostEqual(rep["leftover_max"], 0.3, delta=1e-6)
        self.assertAlmostEqual(rep["leftover_mean"], 0.3, delta=0.01)
        self.assertEqual(rep["gouge_max"], 0.0)
        far = st.compare(part, lateral=0.0)  # sans tolérance latérale : la lamelle compte
        self.assertAlmostEqual(far["leftover_max"], 4.0, delta=1e-6)


if __name__ == "__main__":
    unittest.main()
