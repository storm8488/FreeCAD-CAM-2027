# SPDX-License-Identifier: LGPL-2.1-or-later
"""Contrôle matière 4 axes par paquets numpy : mêmes cartes que l'ancien balayage (un appel numpy par pas de
fraise, des millions sur la figurine : 25 à 50 min), plusieurs fois plus vite ; « Arrêter » sort proprement.

L'ancien moteur séquentiel est gardé ici comme référence (``SequentialStock``)."""

import math
import time
import unittest

from cam2027.project import operations, sim, sim_rotary


class SequentialStock(sim_rotary.RadialStock):
    """Le moteur d'avant : une position de la fraise à la fois (``cut``), dans l'ordre."""

    def cut(self, X, dy, h, phi, profile, rapid=False, tolerance=0.02):
        import numpy as np

        rt = profile.radius
        R = self.radius
        if h >= R or h <= -1e-9:  # pointe sur l'axe (Z0) comprise
            return False
        h = max(h, 0.0)
        i0, i1 = np.searchsorted(self.xs, [X - rt, X + rt])
        if i0 >= i1:
            return False
        dlo = min(math.atan2(dy - rt, h), math.atan2(dy - rt, R))
        dhi = max(math.atan2(dy + rt, h), math.atan2(dy + rt, R))
        d_all = np.mod(self.ts - phi + math.pi, 2.0 * math.pi) - math.pi
        cols = np.nonzero((d_all >= dlo - self.res_t) & (d_all <= dhi + self.res_t))[0]
        if not len(cols):
            return False
        dx = (self.xs[i0:i1] - X)[:, None]
        d = d_all[cols][None, :]
        sd, cd = np.sin(d), np.cos(d)
        w2 = rt * rt - dx * dx
        w = np.sqrt(np.maximum(w2, 0.0))
        small = np.abs(sd) < 1e-12
        safe_sd = np.where(small, 1.0, sd)
        s1, s2 = (dy - w) / safe_sd, (dy + w) / safe_sd
        sa = np.where(small, 0.0, np.minimum(s1, s2))
        sb = np.where(small, np.where(abs(dy) <= w, np.inf, -np.inf), np.maximum(s1, s2))
        sa = np.maximum(sa, 0.0)
        safe_cd = np.where(cd > 1e-9, cd, 1.0)
        lo = np.maximum(sa, h / safe_cd)
        valid = (w2 >= 0.0) & (cd > 1e-9) & (lo <= sb)
        if not valid.any():
            return False
        if profile.kind == "flat":
            smin = lo
        else:
            smin, found = self._old_first_inside(profile, dx, sd, safe_cd, dy, h, sa, sb, lo)
            valid &= found
            # sortie exacte (``sb`` : sortie du cylindre) : dichotomie entre s_min (dedans) et sb
            def inside(s):
                q = np.sqrt(dx * dx + (s * sd - dy) ** 2)
                return (q <= rt + 1e-9) & (s * safe_cd - h >= profile.lift(np.minimum(q, rt)) - 1e-12)

            fin = np.isfinite(sb)
            a, b = smin.copy(), np.where(fin, sb, smin)
            for _ in range(sim_rotary.BISECT):
                m = (a + b) / 2.0
                im = inside(m)
                a, b = np.where(im, m, a), np.where(im, b, m)
            if profile.kind == "ball":  # sortie par la sphère (centre à h + rt sur l'axe de la fraise)
                c = h + rt
                p = sd * dy + safe_cd * c
                b = np.clip(p + np.sqrt(np.maximum(p * p - (dy * dy + c * c + dx * dx - rt * rt), 0.0)), smin,
                            np.where(fin, sb, smin))
            sb = np.where(fin & ~inside(np.where(fin, sb, 0.0)), b, sb)  # (dichotomie : borne haute)
        sub_r = self.r[i0:i1][:, cols]
        connected = sb >= sub_r - 1e-6
        hit = False
        if rapid and (valid & connected & (smin < sub_r - tolerance)).any():
            hit = True
            if self.rapid_hit_at is None:
                self.rapid_hit_at = (X, dy, h, phi)
        deep = self.deep[i0:i1][:, cols]
        self.deep[i0:i1, cols] = np.where(valid, np.minimum(deep, smin), deep)
        if self.floor is not None:  # intervalle plein extérieur de la pièce [plancher, dessus]
            fl, top = self.floor[i0:i1][:, cols], self.part_top[i0:i1][:, cols]
            dp, un = self.deep_part[i0:i1][:, cols], self.under[i0:i1][:, cols]
            exit_ = sb
            noted = valid & (lo < sub_r) & (exit_ > fl)  # comme le moteur par paquets : sous la surface du moment
            above = (fl <= 0.0) | (exit_ >= top - 1e-9)
            low = np.maximum(smin, fl)
            self.deep_part[i0:i1, cols] = np.where(noted & above, np.minimum(dp, low), dp)
            self.under[i0:i1, cols] = np.where(noted & ~above, np.maximum(un, exit_ - low), un)
        lower = valid & connected & (smin < sub_r)
        if lower.any():
            self.r[i0:i1, cols] = np.where(lower, smin, sub_r)
        return hit

    @staticmethod
    def _old_first_inside(profile, dx, sd, cd, dy, h, sa, sb, lo):
        import numpy as np

        rt = profile.radius
        top = float(profile.lift(np.array([rt]))[0])
        hi = np.minimum(np.maximum(sa, (h + top) / cd), sb)
        hi = np.maximum(hi, lo)

        def inside(s):
            q = np.sqrt(dx[..., None] * dx[..., None] + (s * sd[..., None] - dy) ** 2) if s.ndim == 3 else \
                np.sqrt(dx * dx + (s * sd - dy) ** 2)
            cdx = cd[..., None] if s.ndim == 3 else cd
            return (q <= rt + 1e-9) & (s * cdx - h >= profile.lift(np.minimum(q, rt)) - 1e-12)

        f = np.linspace(0.0, 1.0, sim_rotary.SAMPLES)
        S = lo[..., None] + (hi - lo)[..., None] * f
        ins = inside(S)
        found = ins.any(axis=2)
        first = np.argmax(ins, axis=2)
        b = np.take_along_axis(S, first[..., None], axis=2)[..., 0]
        a = np.take_along_axis(S, np.maximum(first - 1, 0)[..., None], axis=2)[..., 0]
        # rayons qui ne traversent la fraise qu'entre deux échantillons : même reprise que le moteur par paquets
        # (``RadialStock._missed``, vérifiée à part contre un échantillonnage fin dans ``test_n6_rapid_taper``)
        shape, n = found.shape, S.shape[-1]
        q = np.sqrt(dx[..., None] * dx[..., None] + (S * sd[..., None] - dy) ** 2)
        M = S * cd[..., None] - h - profile.lift(np.minimum(q, rt))
        flat = [np.broadcast_to(v, shape).reshape(-1) for v in (dx, sd, cd, dy, h)]
        m, peak, before = sim_rotary.RadialStock._missed(profile, S.reshape(-1, n), M.reshape(-1, n),
                                                         np.nonzero(~found.reshape(-1))[0], *flat)
        rescued = np.zeros(found.size, dtype=bool)
        rescued[m] = True
        rescued = rescued.reshape(shape)
        a, b = a.copy().reshape(-1), b.copy().reshape(-1)
        a[m], b[m] = before, peak
        a, b = a.reshape(shape), b.reshape(shape)
        found = found | rescued
        for _ in range(sim_rotary.BISECT):
            m = (a + b) / 2.0
            im = inside(m)
            b = np.where(im, m, b)
            a = np.where(im, a, m)
        return np.where((first == 0) & ~rescued, lo, b), found

    def sweep_states(self, states, profile, tolerance=0.02, resume=False):
        step = min(self.res_x, self.res_t * self.radius) / 2.0
        R = self.radius
        hits = 0
        prev = None
        xlo, xhi = self.xs[0] - profile.radius - self.res_x, self.xs[-1] + profile.radius + self.res_x
        for rapid, s in states:
            if prev is None:
                prev = s
                if not resume and self.cut(s[0], s[1], s[2], s[3], profile, rapid, tolerance):
                    hits += 1
                    self.rapid_hits += 1
                continue
            (x0, y0, h0, p0), (x1, y1, h1, p1) = prev, s
            prev = s
            if min(h0, h1) >= R or max(x0, x1) < xlo or min(x0, x1) > xhi:
                continue
            n = max(1, int(math.ceil(max(abs(x1 - x0), abs(y1 - y0), abs(h1 - h0), abs(p1 - p0) * R) / step)))
            hit = False
            for k in range(1, n + 1):
                t = float(k) / n
                hit |= self.cut(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, h0 + (h1 - h0) * t, p0 + (p1 - p0) * t,
                                profile, rapid, tolerance)
            if hit:
                hits += 1
                self.rapid_hits += 1
        return hits


R = 12.0


def _profiles():
    return {"flat": sim.ToolProfile("flat", 3.0), "ball": sim.ToolProfile("ball", 3.0),
            "bull": sim.ToolProfile("bull", 4.0, corner_radius=0.8),
            "cone": sim.ToolProfile("cone", 4.0, tip_diameter=0.2, included_angle_deg=60.0)}


def _lines(seed, n=60, x0=1.0, x1=29.0):
    """Finition « en lignes » : passes le long de X à hauteur variable, un pas d'angle entre deux, remontées
    rapides, plongées et quelques rapides dans la matière."""
    import random

    rnd = random.Random(seed)
    st = [(True, (x0, 0.0, R + 5.0, 0.0))]
    phi = 0.0
    for i in range(n):
        h = rnd.uniform(R - 4.0, R - 0.5)
        xa, xb = (x0, x1) if i % 2 == 0 else (x1, x0)
        st.append((False, (xa, 0.0, h, phi)))
        for k in range(1, 5):
            st.append((False, (xa + (xb - xa) * k / 4.0, rnd.uniform(-0.3, 0.3), h + rnd.uniform(-1.5, 1.0), phi)))
        if i % 7 == 3:  # rapide dans la matière
            st.append((True, (rnd.uniform(x0, x1), 0.0, R - 1.0, phi + 0.2)))
        st.append((True, (xb, 0.0, R + 2.0, phi)))
        phi += 0.15
    return st


def _wrapped(seed):
    """Rainure enroulée : X, h et A ensemble sur deux tours, plongée et remontée (mouvements ``sweep_moves``)."""
    import random

    rnd = random.Random(seed)
    moves = [("rapid", 5.0, 0.0, 3.0), ("feed", 5.0, 0.0, -1.0)]
    y = 0.0
    for k in range(40):
        y += 2.0 * math.pi * R / 20.0
        moves.append(("feed", 5.0 + k * 0.5, y, -rnd.uniform(0.5, 3.0)))
    moves.append(("rapid", 25.0, y, 3.0))
    moves.append(("rapid", 15.0, y * 0.5, -2.0))  # rapide dans la matière
    return moves


def _indexed():
    """Opérations indexées : poche à A fixe (parois en Y, dy non nul), puis A tourné de 90° et on recommence."""
    st = [(True, (5.0, -4.0, R + 3.0, 0.0))]
    for a in (0.0, math.pi / 2, math.pi, 1.5 * math.pi):
        for lvl in (R - 1.0, R - 2.5):
            for y in (-4.0, -2.0, 0.0, 2.0, 4.0):
                st.append((False, (5.0, y, lvl, a)))
                st.append((False, (25.0, y, lvl, a)))
        st.append((True, (25.0, 4.0, R + 3.0, a)))
        st.append((True, (5.0, -4.0, R + 3.0, a + math.pi / 2)))
    return st


def _part(stock):
    import numpy as np

    X, T = np.meshgrid(stock.xs, stock.ts, indexing="ij")
    part = R - 2.5 + 0.8 * np.sin(X / 3.0) * np.cos(2 * T)
    part[(X < 2.0) | (X > 28.0)] = np.nan
    return part


class TestBatchedSweep(unittest.TestCase):
    def _same(self, ref, new, label):
        import numpy as np

        self.assertTrue(np.allclose(np.minimum(ref.deep, ref.r), np.minimum(new.deep, new.r), rtol=0, atol=1e-9),
                        label)
        err = float(np.abs(ref.r - new.r).max())
        self.assertLess(err, 1e-9, label)
        self.assertEqual(ref.rapid_hits, new.rapid_hits, label)
        self.assertEqual(ref.rapid_hit_at, new.rapid_hit_at, label)
        part = _part(ref)
        rep_a, rep_b = ref.compare(part), new.compare(part)
        self.assertTrue((ref.gouge_mask() == new.gouge_mask()).all(), label)
        self.assertAlmostEqual(rep_a["gouge_max"], rep_b["gouge_max"], places=9, msg=label)
        self.assertEqual(rep_a["gouge_cells"], rep_b["gouge_cells"], label)
        return err

    def _pair(self, **kw):
        kw.setdefault("res", 0.4)
        return SequentialStock(0.0, 30.0, R, **kw), sim_rotary.RadialStock(0.0, 30.0, R, **kw)

    def test_same_maps_as_the_sequential_sweep(self):
        """Lignes, enroulé, indexé ; plate, boule, torique, conique : mêmes cartes, mêmes rapides dans la matière,
        mêmes entailles."""
        profiles = _profiles()
        cases = [("lines", _lines(1), None), ("lines2", _lines(2, n=30), None), ("indexed", _indexed(), None),
                 ("wrapped", None, _wrapped(3))]
        for kind, profile in sorted(profiles.items()):
            for label, states, moves in cases:
                ref, new = self._pair()
                if moves is not None:
                    a, b = ref.sweep_moves(moves, profile), new.sweep_moves(moves, profile)
                else:
                    a, b = ref.sweep_states(states, profile), new.sweep_states(states, profile)
                self.assertEqual(a, b, (kind, label))
                self._same(ref, new, (kind, label))
        self.assertGreater(ref.rapid_hits, 0)  # le cas couvre bien des rapides dans la matière

    def test_small_batches_and_slices(self):
        """Paquets minuscules (un segment coupé entre deux paquets) et appels par tranches consécutives
        ``states[i - 1:j]`` (animation) : mêmes cartes."""
        profile = _profiles()["ball"]
        states = _lines(4, n=25)
        ref, new = self._pair()
        ref.sweep_states(states, profile)
        saved = sim_rotary.CHUNK, sim_rotary.BATCH
        sim_rotary.CHUNK, sim_rotary.BATCH = 37, 900
        try:
            new.sweep_states(states, profile)
        finally:
            sim_rotary.CHUNK, sim_rotary.BATCH = saved
        self._same(ref, new, "small batches")
        # tranches (chacune reprend l'état d'arrivée de la précédente) : comme l'ancien moteur appelé de même
        sliced = sim_rotary.RadialStock(0.0, 30.0, R, res=0.4)
        ref2 = SequentialStock(0.0, 30.0, R, res=0.4)
        cuts = [0, 1, 9, 10, 57, 140, len(states)]
        for stock in (sliced, ref2):
            stock.sweep_states(iter(states[:1]), profile)  # un itérable suffit
            for i, j in zip(cuts[1:-1], cuts[2:]):
                stock.sweep_states(states[i - 1:j], profile)
        self._same(ref2, sliced, "slices")
        # reprise (``resume``) : la première position de chaque tranche n'est pas recoupée
        sliced = sim_rotary.RadialStock(0.0, 30.0, R, res=0.4)
        ref2 = SequentialStock(0.0, 30.0, R, res=0.4)
        for stock in (sliced, ref2):
            stock.sweep_states(states[:1], profile)
            for i, j in zip(cuts[1:-1], cuts[2:]):
                stock.sweep_states(states[i - 1:j], profile, resume=True)
        self._same(ref2, sliced, "resumed slices")
        one = sim_rotary.RadialStock(0.0, 30.0, R, res=0.4)
        self.assertEqual(one.sweep_states([(True, (15.0, 0.0, R - 2.0, 0.0))], profile, resume=True), 0)
        self.assertTrue((one.r == R).all())  # premier état seul, en reprise : rien de coupé
        self.assertEqual(one.sweep_states([(True, (15.0, 0.0, R - 2.0, 0.0))], profile), 1)

    def test_bounded_pieces_and_split_fixed_point(self):
        """Fenêtres larges (pointe près de l'axe) : pas plus de ``BATCH`` cellules candidates (plus celles d'une
        position) par morceau ; point fixe coupé en deux moitiés (``FIXED_POINT`` dépassé) : mêmes cartes."""
        profile = _profiles()["flat"]
        states = [(True, (2.0, 0.0, R + 1.0, 0.0)), (False, (2.0, 0.0, 1.5, 0.0)), (False, (28.0, 0.3, 1.0, 9.0)),
                  (False, (3.0, -0.4, 4.0, 2.0))]
        real, seen = sim_rotary.RadialStock._cells, []

        def spy(self, win, a, b, profile):
            seen.append((int(win[8][a:b].sum()), int(win[8][a:b].max())))
            return real(self, win, a, b, profile)

        saved = sim_rotary.BATCH, sim_rotary.RadialStock._cells
        sim_rotary.BATCH, sim_rotary.RadialStock._cells = 3000, spy
        try:
            new = sim_rotary.RadialStock(0.0, 30.0, R, res=0.4)
            new.sweep_states(states, profile)
        finally:
            sim_rotary.BATCH, sim_rotary.RadialStock._cells = saved
        self.assertTrue(seen and all(tot <= 3000 + one for tot, one in seen), seen)
        self.assertGreater(max(one for _t, one in seen), 300)  # fenêtres larges (pointe à 1 mm de l'axe)
        ref = SequentialStock(0.0, 30.0, R, res=0.4)
        ref.sweep_states(states, profile)
        self._same(ref, new, "near the axis")
        for limit in (1, 2):
            states = _lines(7, n=20)
            ref, new = self._pair()
            ref.sweep_states(states, _profiles()["ball"])
            saved = sim_rotary.FIXED_POINT
            sim_rotary.FIXED_POINT = limit
            try:
                new.sweep_states(states, _profiles()["ball"])
            finally:
                sim_rotary.FIXED_POINT = saved
            self._same(ref, new, ("fixed point", limit))

    def test_fine_grid_and_wide_window(self):
        """Grille fine (plus de 50 000 surfaces distinctes dans un paquet : rangs sur 64 bits) ; fenêtre de deux
        tours."""
        profile = _profiles()["ball"]
        ball6 = sim.ToolProfile("ball", 6.0)
        states = [(False, (0.87, 0.7, 7.0, 0.123)), (False, (0.87, 0.7, 7.0, 0.123))]
        ref = SequentialStock(0.0, 2.0, 10.0, res=0.015)
        new = sim_rotary.RadialStock(0.0, 2.0, 10.0, res=0.015)
        ref.sweep_states(states, ball6)
        new.sweep_states(states, ball6)
        self.assertTrue((ref.r == new.r).all())
        states = [(False, (10.0, 0.0, R - 1.0, phi)) for phi in (0.2, 4.5, 7.0, 11.0, -3.0)]
        ref = SequentialStock(5.0, 25.0, R, res=0.4, t0=0.0, t1=4 * math.pi)
        new = sim_rotary.RadialStock(5.0, 25.0, R, res=0.4, t0=0.0, t1=4 * math.pi)
        ref.sweep_states(states, profile)
        new.sweep_states(states, profile)
        self.assertTrue((ref.r == new.r).all())
        self.assertLess(float(new.r.min()), R - 0.5)

    def test_tangent_contact(self):
        """Bord de la fraise au centre d'une cellule en fin de rapide : même contact que l'ancien moteur (position
        interpolée, pas l'état d'arrivée exact)."""
        profile = sim.ToolProfile("flat", 0.25)
        ref = SequentialStock(0.25, 0.5, 12.0, res=0.25)
        new = sim_rotary.RadialStock(0.25, 0.5, 12.0, res=0.25)
        states = [(True, (-0.29, 0.0, 5.0, float(ref.ts[0]))), (True, (0.25, 0.0, 5.0, float(ref.ts[0])))]
        self.assertEqual(ref.sweep_states(states, profile), new.sweep_states(states, profile))
        self.assertTrue((ref.r == new.r).all())
        self.assertEqual(ref.rapid_hit_at, new.rapid_hit_at)
        self.assertEqual(ref.rapid_hits, 1)

    def test_angular_window(self):
        """Brut limité à une fenêtre angulaire (comme le contrôle d'une paroi) et A sur plusieurs tours."""
        profile = _profiles()["flat"]
        states = [(True, (10.0, 0.0, R + 2.0, 0.1)), (False, (10.0, 0.0, R - 2.0, 0.1)),
                  (False, (20.0, 0.5, R - 2.5, 0.1 + 6 * math.pi)), (False, (20.0, -0.5, R - 1.0, -0.2)),
                  (True, (15.0, 0.0, R - 0.5, 0.05))]
        ref = SequentialStock(5.0, 25.0, R, res=0.1, t0=-0.3, t1=0.3)
        new = sim_rotary.RadialStock(5.0, 25.0, R, res=0.1, t0=-0.3, t1=0.3)
        self.assertEqual(ref.sweep_states(states, profile), new.sweep_states(states, profile))
        self._same(ref, new, "window")

    def test_faster_than_the_sequential_sweep(self):
        """Finition boule en lignes : au moins 5 fois plus rapide que l'ancien balayage (mesuré ici, même
        machine)."""
        profile = _profiles()["ball"]
        states = _lines(5, n=40)
        ref, new = self._pair(res=0.25)
        t0 = time.perf_counter()
        ref.sweep_states(states, profile)
        t1 = time.perf_counter()
        new.sweep_states(states, profile)
        t2 = time.perf_counter()
        self._same(ref, new, "speed")
        self.assertLess(t2 - t1, (t1 - t0) / 5.0, "batched %.2f s, sequential %.2f s" % (t2 - t1, t1 - t0))

    def test_path_digest_from_the_commands(self):
        """Empreinte du parcours calculée commande par commande (contrôle 4 axes : sans le long appel
        ``toGCode``) : la même que depuis le G-code d'un bloc."""
        import FreeCAD
        import Path

        doc = FreeCAD.newDocument("RotSimDigest")
        self.addCleanup(FreeCAD.closeDocument, doc.Name)
        obj = doc.addObject("Path::Feature", "Op")
        obj.Path = Path.Path("\n".join(["(start)", "G0 Z5", "G1 X1.5 Y2 F100.123456", "G2 X3 Y4 I1 J0 K0",
                                        "G1 A12.5", "M3 S1000"] + ["G1 X%.4f A%.3f" % (i * 0.1, i) for i in range(50)]))
        whole = operations.path_digest(obj)
        operations.path_cache(obj).clear()
        self.assertEqual(operations.path_digest(obj, obj.Path.Commands), whole)
        operations.path_cache(obj).clear()
        empty = doc.addObject("Path::Feature", "Empty")
        self.assertEqual(operations.path_digest(empty, empty.Path.Commands), operations.path_digest(empty))

    def test_stop_leaves_cleanly(self):
        """« Arrêter » (``ComputationStopped`` levée pendant le balayage) : l'exception sort telle quelle, le
        balayage suivant marche."""
        profile = _profiles()["ball"]
        stock = sim_rotary.RadialStock(0.0, 30.0, R, res=0.4)
        real = sim_rotary.RadialStock._apply
        calls = []

        def stop(self, *a, **k):
            calls.append(1)
            if len(calls) == 2:
                raise operations.ComputationStopped()
            return real(self, *a, **k)

        saved = sim_rotary.BATCH
        sim_rotary.RadialStock._apply, sim_rotary.BATCH = stop, 2000
        try:
            with self.assertRaises(operations.ComputationStopped):
                stock.sweep_states(_lines(6, n=20), profile)
        finally:
            sim_rotary.RadialStock._apply, sim_rotary.BATCH = real, saved
        self.assertEqual(len(calls), 2)
        again = sim_rotary.RadialStock(0.0, 30.0, R, res=0.4)
        ref = SequentialStock(0.0, 30.0, R, res=0.4)
        self.assertEqual(again.sweep_states(_lines(6, n=20), profile), ref.sweep_states(_lines(6, n=20), profile))
        self._same(ref, again, "after stop")


if __name__ == "__main__":
    unittest.main()
