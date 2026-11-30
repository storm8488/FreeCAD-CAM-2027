# SPDX-License-Identifier: LGPL-2.1-or-later
"""Vrai 4 axes (V2) : contrôle matière et simulation avec Y décalé (X, Y, Z, A ensemble).

- pointe sous le niveau de l'axe (flanc pris de côté) : la position coupe (avant : ignorée) ;
- plusieurs intervalles de matière par rayon : creux sous la surface (``holes``), surface exacte ;
- pièce à plusieurs intervalles par rayon (surplomb) : entaille dans l'intervalle du bas, matière laissée dans le
  creux, rapide qui traverse de la matière sous le surplomb ;
- lecteur animé : mêmes cartes et mêmes creux par tranches, avec reculs."""

import math
import time
import unittest

import FreeCAD
import numpy as np

from cam2027.project import sim, sim_rotary

R = 12.0


def _cell(st, x, t):
    return int(np.argmin(np.abs(st.xs - x))), int(np.argmin(np.abs(st.ts - t)))


def _expected(t, a, b, R=R):
    """Matière ``[0, R]`` moins l'intervalle ``[a, b]`` (vide si a >= b)."""
    if a >= b or a >= R:
        return [(0.0, R)]
    out = [(0.0, a)] if a > 0 else []
    if b < R:
        out.append((b, R))
    return out


def _same_intervals(test, got, want, delta, msg):
    test.assertEqual(len(got), len(want), (msg, got, want))
    for (a, b), (c, d) in zip(got, want):
        test.assertAlmostEqual(a, c, delta=delta, msg=(msg, got, want))
        test.assertAlmostEqual(b, d, delta=delta, msg=(msg, got, want))


class TestTipBelowTheAxis(unittest.TestCase):
    def test_flat_side_cut(self):
        """Plate Ø6 décalée en Y de 10, pointe 3 sous le niveau de l'axe : sur chaque rayon, la fraise occupe
        [7 / sin, 13 / sin] borné par le plan de la pointe (s <= 3 / |cos| sous l'horizontale) : la surface descend
        là où la fraise ressort du brut, un creux sinon."""
        st = sim_rotary.RadialStock(0.0, 20.0, R, res=0.25)
        i = int(np.argmin(np.abs(st.xs - 10.0)))
        st.sweep_states([(False, (float(st.xs[i]), 10.0, -3.0, 0.0))], sim.ToolProfile("flat", 6.0))
        for deg in (60.0, 90.0, 100.0, 110.0, 120.0):
            _i, j = _cell(st, 10.0, math.radians(deg))
            t = float(st.ts[j])
            a, b = 7.0 / math.sin(t), 13.0 / math.sin(t)
            if math.cos(t) < 0:
                b = min(b, 3.0 / -math.cos(t))
            _same_intervals(self, st.intervals(i, j), _expected(t, a, b), 1e-6, deg)
        self.assertLess(float(st.r[i, _cell(st, 10.0, math.pi / 2)[1]]), 7.01)  # ressort du brut : surface

    def test_ball_side_cut(self):
        """Boule Ø6, même position : sous l'horizontale, seule la sphère (centre (10, 0)) coupe : s² - 20 sin s +
        91 <= 0 (entrée et sortie par dichotomie)."""
        st = sim_rotary.RadialStock(0.0, 20.0, R, res=0.25)
        i = int(np.argmin(np.abs(st.xs - 10.0)))
        st.sweep_states([(False, (float(st.xs[i]), 10.0, -3.0, 0.0))], sim.ToolProfile("ball", 6.0))
        for deg in (95.0, 100.0, 105.0, 115.0):
            _i, j = _cell(st, 10.0, math.radians(deg))
            t = float(st.ts[j])
            p = 10.0 * math.sin(t)
            disc = p * p - 91.0
            a, b = (p - math.sqrt(disc), p + math.sqrt(disc)) if disc > 0 else (1.0, 0.0)
            _same_intervals(self, st.intervals(i, j), _expected(t, a, b), 2e-3, deg)

    def test_tool_around_the_axis(self):
        """Plate Ø6 sur l'axe en Y, pointe 3 sous l'axe : tout le dessus enlevé, en dessous [0, 3] seulement."""
        st = sim_rotary.RadialStock(0.0, 20.0, R, res=0.25)
        i = int(np.argmin(np.abs(st.xs - 10.0)))
        st.sweep_states([(False, (float(st.xs[i]), 0.0, -3.0, 0.0))], sim.ToolProfile("flat", 6.0))
        _i, j = _cell(st, 10.0, math.pi)
        _same_intervals(self, st.intervals(i, j), [(3.0, R)], 0.02, "down")
        _i, j = _cell(st, 10.0, 0.0)
        self.assertEqual(st.intervals(i, j), [])


class TestHoles(unittest.TestCase):
    def test_hole_then_surface_through_it(self):
        """Plate Ø3 pointe à 10 : le rayon à ~8° traverse la fraise sur [10 / cos, 1,5 / sin] sans ressortir (creux) ;
        une passe à 10,3 centrée sur ce rayon ressort : la matière s'arrête au bas du creux (la carte ``r`` de
        l'ancien moteur reste à 10,3)."""
        st = sim_rotary.RadialStock(0.0, 20.0, R, res=0.25, res_t=0.01)
        i, j = _cell(st, 10.0, 0.14)
        t = float(st.ts[j])
        x = float(st.xs[i])
        flat = sim.ToolProfile("flat", 3.0)
        st.sweep_states([(False, (x, 0.0, 10.0, 0.0))], flat)
        _same_intervals(self, st.intervals(i, j), _expected(t, 10.0 / math.cos(t), 1.5 / math.sin(t)), 1e-6, "hole")
        volume = st.removed_volume()
        st.sweep_states([(False, (x, 0.0, 10.3, t))], flat)
        self.assertAlmostEqual(float(st.r[i, j]), 10.3, delta=1e-9)
        self.assertAlmostEqual(float(st.surface()[i, j]), 10.0 / math.cos(t), delta=1e-6)
        self.assertGreater(st.removed_volume(), volume)

    def test_overflow_stays_on_the_safe_side(self):
        """Plus de ``HOLES`` creux sur un rayon : les plus petits oubliés (matière supposée, jamais du vide en
        trop)."""
        st = sim_rotary.RadialStock(0.0, 20.0, R, res=0.25)
        i, j = _cell(st, 10.0, math.pi / 2)
        x = float(st.xs[i])
        flat = sim.ToolProfile("flat", 2.0)
        # le rayon horizontal (+Y) traverse la fraise décalée de dy sur [dy - 1, dy + 1] (pointe à -0,5)
        for dy in (2.0, 4.5, 7.0, 9.5):
            st.sweep_states([(False, (x, dy, -0.5, 0.0))], flat)
        got = st.intervals(i, j)
        self.assertAlmostEqual(got[0][1], 1.0, delta=1e-3)
        self.assertEqual(got[-1][1], R)
        air = sum(c - b for (_a, b), (c, _d) in zip(got[:-1], got[1:]))
        self.assertAlmostEqual(air, 2.0 * sim_rotary.HOLES, delta=1e-2)
        st.sweep_states([(False, (x, 11.5, -0.5, 0.0))], flat)  # ressort du brut : surface à 10,5
        self.assertLessEqual(float(st.surface()[i, j]), 10.5 + 1e-2)
        self.assertGreaterEqual(float(st.surface()[i, j]), 8.5 - 1e-2)


def _overhang():
    """Noyau r 5 le long de X (0..20) et coque r 9..10 sur |θ| < 20° autour du dessus : sous la coque, un creux."""
    import Part

    v = FreeCAD.Vector
    core = Part.makeCylinder(5.0, 20.0, v(0, 0, 0), v(1, 0, 0))
    ring = Part.makeCylinder(10.0, 20.0, v(0, 0, 0), v(1, 0, 0)).cut(Part.makeCylinder(9.0, 20.0, v(0, 0, 0),
                                                                                       v(1, 0, 0)))
    s, c = 15.0 * math.sin(math.radians(20.0)), 15.0 * math.cos(math.radians(20.0))
    wedge = Part.Face(Part.makePolygon([v(-1, 0, 0), v(-1, s, c), v(-1, -s, c), v(-1, 0, 0)])).extrude(v(22, 0, 0))
    return [core, ring.common(wedge)]


class TestOverhang(unittest.TestCase):
    def _stock(self):
        st = sim_rotary.RadialStock(0.0, 20.0, R, res=0.25)
        part, floor, inner = st.part_intervals(_overhang(), (0.0, 0.0))
        st.set_part(part, floor, inner)
        return st, part

    def test_part_intervals(self):
        st, part = self._stock()
        i, j = _cell(st, 10.0, 0.0)
        self.assertAlmostEqual(float(part[i, j]), 10.0, delta=0.01)
        self.assertAlmostEqual(float(st.floor[i, j]), 9.0, delta=0.01)
        self.assertAlmostEqual(float(st.inner_hi[0, i, j]), 5.0, delta=0.01)
        self.assertEqual(float(st.inner_lo[0, i, j]), 0.0)
        i, j = _cell(st, 10.0, math.pi / 2)  # hors de la coque : le noyau est l'intervalle extérieur
        self.assertAlmostEqual(float(part[i, j]), 5.0, delta=0.01)
        self.assertTrue(np.isnan(st.inner_hi[0, i, j]))

    def _pass(self, z):
        """Plate Ø2 prise de côté sous la coque (A tourné de 90°, Y = -z, pointe à Y pièce -2), le long de X."""
        return [(False, (3.0, -z, -2.0, math.pi / 2)), (False, (17.0, -z, -2.0, math.pi / 2))]

    def test_gouge_in_the_core_under_the_overhang(self):
        """Fraise à z 4,8..6,8 sous la coque : elle mord le noyau de 0,2 (avant : intervalle extérieur seul, rien)."""
        st, part = self._stock()
        st.sweep_states(self._pass(5.8), sim.ToolProfile("flat", 2.0))
        rep = st.compare(part)
        self.assertAlmostEqual(rep["gouge_max"], 0.2, delta=0.03)
        self.assertAlmostEqual(rep["gouge_at"][2], 5.0, delta=0.05)
        i, j = _cell(st, 10.0, 0.0)
        self.assertAlmostEqual(float(st.hidden[i, j]), 9.0 - 6.8, delta=0.05)  # sous la coque

    def test_clear_pass_and_hidden_leftover(self):
        """Fraise à z 5,5..7,5 : pas d'entaille ; dans le creux restent 0,5 sur le noyau et 1,5 sous la coque
        (2 mm de matière dans le creux)."""
        st, part = self._stock()
        before = st.compare(part)
        self.assertAlmostEqual(before["hidden_leftover_max"], 4.0, delta=0.05)  # creux plein
        i, j = _cell(st, 10.0, 0.0)
        st.sweep_states(self._pass(6.5), sim.ToolProfile("flat", 2.0))
        rep = st.compare(part)
        self.assertLessEqual(rep["gouge_max"], 0.02)
        self.assertAlmostEqual(float(st.hidden[i, j]), 2.0, delta=0.05)
        # z 5,05..8,4 vidé (la coque descend à 8,46 sur son bord) : 0,05 sur le noyau et 0,6 sous la coque
        st.sweep_states(self._pass(6.05) + self._pass(7.4), sim.ToolProfile("flat", 2.0))
        rep = st.compare(part)
        self.assertLessEqual(rep["gouge_max"], 0.02)
        self.assertAlmostEqual(float(st.hidden[i, j]), 0.65, delta=0.05)
        st2, _p = self._stock()
        for z in (6.0, 8.0):  # Ø1 : 5,5..6,5 et 7,5..8,5
            st2.sweep_states(self._pass(z), sim.ToolProfile("flat", 1.0))
        st2.compare(part)
        self.assertAlmostEqual(float(st2.hidden[i, j]), 2.0, delta=0.05)  # îlot 6,5..7,5 au milieu compté
        self.assertAlmostEqual(rep["hidden_leftover_max"], 4.0, delta=0.05)  # ailleurs (bouts en X) : creux plein

    def test_rapid_through_the_material_under_the_overhang(self):
        """Brut ébauché à 5 hors de la coque : un rapide sous la coque traverse le creux plein sans que la fraise
        ressorte (avant : pas vu) ; après une passe qui l'a vidé, le même rapide et la sortie le long de l'axe de la
        fraise ne touchent rien (paires dans un même paquet)."""
        flat = sim.ToolProfile("flat", 2.0)
        for cleared in (False, True):
            st, _part = self._stock()
            outside = np.abs(np.mod(st.ts + math.pi, 2 * math.pi) - math.pi) > math.radians(20.0)
            st.r[:, outside] = 5.0
            states = self._pass(6.5) if cleared else [(True, (3.0, -6.5, -2.0, math.pi / 2))]
            states = states + [(True, (17.0, -6.5, -2.0, math.pi / 2)), (True, (3.0, -6.5, -2.0, math.pi / 2)),
                               (True, (3.0, -6.5, R + 5.0, math.pi / 2))]
            st.sweep_states(states, flat)
            self.assertEqual(st.rapid_hits, 0, cleared)
            if cleared:
                self.assertEqual(st.buried_hits, 0)
            else:  # sur place, le long de X (le retour par le même chemin compte aussi : prudent)
                self.assertGreaterEqual(st.buried_hits, 2)
            if not cleared:
                self.assertEqual(st.buried_hit_at[1:3], (-6.5, -2.0))


class TestAstraReview(unittest.TestCase):
    def test_no_column_lost_at_the_seam(self):
        """Plate Ø6 autour de l'axe, pointe 3 sous l'axe, A sur chaque colonne : le rayon opposé est coupé sur
        [0, 3] (avant : colonne perdue à ±180° pour une orientation sur trois)."""
        flat = sim.ToolProfile("flat", 6.0)
        probe = sim_rotary.RadialStock(0.0, 20.0, R, res=0.25)
        nt = len(probe.ts)
        i = int(np.argmin(np.abs(probe.xs - 10.0)))
        for k in range(0, nt, 3):
            st = sim_rotary.RadialStock(0.0, 20.0, R, res=0.25)
            phi = float(st.ts[k])
            st.sweep_states([(False, (float(st.xs[i]), 0.0, -3.0, phi))], flat)
            j = int(np.argmin(np.abs(np.mod(st.ts - phi - math.pi + math.pi, 2 * math.pi) - math.pi)))
            got = st.intervals(i, j)
            self.assertEqual(len(got), 1, (k, got))
            self.assertAlmostEqual(got[0][0], 3.0, delta=0.02, msg=k)

    def test_rapid_creeping_along_the_ray(self):
        """Rapide qui avance le long du rayon par bouchées plus petites que la tolérance (grille 0,01) : vu."""
        flat = sim.ToolProfile("flat", 2.0)
        st = sim_rotary.RadialStock(9.9, 10.1, R, res=0.01, t0=math.pi / 2 - 0.05, t1=math.pi / 2 + 0.05)
        x = float(st.xs[len(st.xs) // 2])
        st.sweep_states([(False, (x, 3.0, -0.5, 0.0))], flat)  # creux [2, 4] sur le rayon horizontal
        st.sweep_states([(True, (x, 3.0, -0.5, 0.0)), (True, (x, 8.0, -0.5, 0.0))], flat, resume=True)
        self.assertEqual(st.rapid_hits + st.buried_hits, 1)

    def test_ball_grazing_ray(self):
        """Boule Ø6, Y 3, pointe à -0,2514 ; rayon à 95° : elle n'occupe que [2,699 ; 2,799] (avant : aucun des
        échantillons dedans, rien de coupé)."""
        st = sim_rotary.RadialStock(0.0, 20.0, R, res=0.25)
        i, j = _cell(st, 10.0, 2.0)
        phi = float(st.ts[j]) - math.radians(95.0)
        st.sweep_states([(False, (float(st.xs[i]), 3.0, -0.251424765, phi))], sim.ToolProfile("ball", 6.0))
        _same_intervals(self, st.intervals(i, j), [(0.0, 2.69903), (2.79903, R)], 2e-4, "graze")

    def test_union_of_shapes_extends_the_outer_interval(self):
        """Forme A pleine sur [4, 7] et [9, 10], forme B sur [6, 9,5] : réunion [4, 10], plancher 4, rien plus bas
        (avant : plancher 6, [4, 7] oublié)."""
        import Part

        v = FreeCAD.Vector

        def tube(a, b):
            return Part.makeCylinder(b, 20.0, v(0, 0, 0), v(1, 0, 0)).cut(Part.makeCylinder(a, 20.0, v(0, 0, 0),
                                                                                           v(1, 0, 0)))

        st = sim_rotary.RadialStock(0.0, 20.0, R, res=0.5)
        part, floor, inner = st.part_intervals([tube(4.0, 7.0).fuse(tube(9.0, 10.0)), tube(6.0, 9.5)], (0.0, 0.0))
        self.assertAlmostEqual(float(np.nanmax(part)), 10.0, delta=0.02)
        self.assertAlmostEqual(float(np.nanmax(floor)), 4.0, delta=0.02)
        self.assertTrue(len(inner[1]) == 0 or not np.isfinite(inner[1]).any())


def _xyza(seed=3, n=24):
    """Finition 4 axes synthétique : passes le long de X, Y et A qui changent ensemble (passes inclinées),
    pointe parfois sous le niveau de l'axe, rapides de dégagement et de liaison."""
    import random

    rnd = random.Random(seed)
    st = [(True, (2.0, 0.0, R + 5.0, 0.0))]
    phi = 0.0
    for k in range(n):
        dy = rnd.uniform(-9.0, 9.0)
        h = rnd.uniform(-2.0, R - 2.0) if abs(dy) > 6.0 else rnd.uniform(4.0, R - 1.0)
        st.append((True, (2.0, dy, R + 3.0, phi)))
        st.append((False, (2.0, dy, h, phi)))
        for q in range(1, 6):
            st.append((False, (2.0 + 26.0 * q / 5.0, dy + rnd.uniform(-1.0, 1.0), h + rnd.uniform(-0.8, 0.8),
                               phi + rnd.uniform(-0.15, 0.15))))
        st.append((True, (28.0, dy, R + 3.0, phi)))
        phi += rnd.uniform(0.2, 0.6)
    return st


class TestPlayerXYZA(unittest.TestCase):
    def test_slices_and_seeks_same_maps_and_holes(self):
        from cam2027.project import sim_rotary_play

        saved = sim_rotary_play.SNAPSHOT_SECONDS
        sim_rotary_play.SNAPSHOT_SECONDS = 0.0
        self.addCleanup(setattr, sim_rotary_play, "SNAPSHOT_SECONDS", saved)
        ball = sim.ToolProfile("ball", 4.0)
        states = _xyza()
        ref = sim_rotary.RadialStock(0.0, 30.0, R, res=0.4)
        ref.sweep_states(states, ball)
        self.assertIsNotNone(ref.holes_a)  # le cas fait bien des creux
        self.assertTrue((ref.surface() < ref.r - 1e-6).any())
        stock = sim_rotary.RadialStock(0.0, 30.0, R, res=0.4)
        p = sim_rotary_play.RotaryPlayer(stock, [("XYZA", ball, states, None)], (0.0, 0.0), 1, snapshots=4)
        k, back = 0, True
        while p.done < p.count:
            k = min(p.count, k + 7)
            p.advance(k)
            if k >= 35 and back:
                p.seek(10)  # recul : instantané d'avant les creux, puis rebalayage
                k, back = p.done, False
        p.seek(0)
        p.advance(p.count)
        for name in ("r", "deep", "holes_a", "holes_b"):
            self.assertTrue(np.array_equal(getattr(ref, name), getattr(stock, name)), name)
        self.assertEqual((ref.rapid_hits, ref.buried_hits), (stock.rapid_hits, stock.buried_hits))
        self.assertTrue(np.array_equal(ref.surface(), stock.surface()))

    def test_speed_with_holes(self):
        """Suivi des creux : au plus 60 % de plus que le balayage sans lui (même cas XYZA, grille 0,25)."""
        ball = sim.ToolProfile("ball", 4.0)
        states = _xyza(5, n=30)
        real = sim_rotary.RadialStock._dig
        times = []
        for dig in (False, True):
            st = sim_rotary.RadialStock(0.0, 30.0, R, res=0.25)
            if not dig:
                sim_rotary.RadialStock._dig = lambda *a, **k: None
            try:
                t0 = time.perf_counter()
                st.sweep_states(states, ball)
                times.append(time.perf_counter() - t0)
            finally:
                sim_rotary.RadialStock._dig = real
        self.assertLess(times[1], 1.6 * times[0], times)


if __name__ == "__main__":
    unittest.main()
