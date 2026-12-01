# SPDX-License-Identifier: LGPL-2.1-or-later
"""Optimisations 4 axes de la nuit 6 (lot C) : mêmes résultats, moins de calcul (banc ``bench_n6_4axes.py``)."""

import builtins
import unittest


class TestOclModuleCached(unittest.TestCase):
    def test_no_import_after_the_first_call(self):
        """OpenCamLib trouvé une fois : les appels suivants ne repassent pas par l'import (FreeCAD 1.1.4 n'a pas de
        module ``ocl`` : chaque appel refouillait tout ``sys.path`` avant ``opencamlib``, ~20 ms, à chaque angle)."""
        from cam2027.project import scallop

        first = scallop.ocl_module()
        seen = []
        real = builtins.__import__

        def spy(name, *a, **kw):
            seen.append(name)
            return real(name, *a, **kw)

        builtins.__import__ = spy
        try:
            again = [scallop.ocl_module() for _k in range(5)]
        finally:
            builtins.__import__ = real
        self.assertTrue(all(m is first for m in again))
        self.assertEqual([n for n in seen if n in ("ocl", "opencamlib")], [])


class TestRotaryWorkersMemory(unittest.TestCase):
    def test_workers_single_blas_thread(self):
        """Processus des hauteurs 4 axes lancés avec ``OPENBLAS_NUM_THREADS=1`` : importer numpy y engageait
        2,9 Go (tampons OpenBLAS par fil), 8 processus ≈ 23 Go sur la figurine, pour des calculs élément par
        élément seulement (aucun produit matriciel : mêmes hauteurs) ; 0,1 Go mesuré avec un seul fil."""
        import numpy as np

        from cam2027.project import parallel_rotary, rotary, workers
        from tests.test_v4_v1 import BALL, _model, _mushroom

        seen = []

        class Proc(object):
            returncode = 0

            def poll(self):
                return 0

        real_start, real_wait = workers.start, workers.wait
        workers.start = lambda args, **kw: seen.append(kw) or Proc()
        workers.wait = lambda *a, **k: None  # arrêté : le calcul se fait en série
        try:
            out = parallel_rotary.heights(_model(_mushroom()), [(0.0, np.linspace(0.0, 40.0, 5))], BALL, 3.5)
        finally:
            workers.start, workers.wait = real_start, real_wait
        self.assertIsNone(out)
        self.assertTrue(seen)
        for kw in seen:
            self.assertEqual(kw["env"]["OPENBLAS_NUM_THREADS"], "1")
            self.assertIn("PATH", {k.upper() for k in kw["env"]})


class TestWorkersBlasThreads(unittest.TestCase):
    def test_one_blas_thread_unless_chosen(self):
        """Tous les processus de calcul (``workers.start``) : un fil OpenBLAS par défaut (2,9 Go engagés par
        processus avant, 0,05 à 0,3 Go après ; G-code du Z constant et de la crête constante identique au md5) ;
        une valeur déjà choisie (environnement donné ou de FreeCAD) est gardée."""
        import os
        import subprocess
        import sys

        from cam2027.project import workers

        exe = os.path.join(os.path.dirname(sys.executable), "python.exe")
        if not os.path.isfile(exe):
            import FreeCAD

            exe = os.path.join(FreeCAD.getHomePath(), "bin", "python.exe")
        code = "import os; print(os.environ.get('OPENBLAS_NUM_THREADS'))"

        def run(**kw):
            p = workers.start([exe, "-I", "-c", code], stdout=subprocess.PIPE, **kw)
            return p.communicate(timeout=60)[0].decode().strip()

        saved = os.environ.pop("OPENBLAS_NUM_THREADS", None)
        try:
            self.assertEqual(run(), "1")
            self.assertEqual(run(env=dict(os.environ, OPENBLAS_NUM_THREADS="4")), "4")
            os.environ["OPENBLAS_NUM_THREADS"] = "3"
            self.assertEqual(run(), "3")
        finally:
            os.environ.pop("OPENBLAS_NUM_THREADS", None)
            if saved is not None:
                os.environ["OPENBLAS_NUM_THREADS"] = saved


class TestRestLinksOnTheSameLine(unittest.TestCase):
    """Reprise inclinée de la finition 4 axes : deux morceaux d'une même ligne reliés au-dessus de la matière
    restante (comme la passe radiale) au lieu de remonter au plan de sécurité entre les deux. Mêmes coupes."""

    @classmethod
    def setUpClass(cls):
        from cam2027.project import rotary
        from tests.test_v4_v1 import BALL, FLAT, STOCK, _model, _mushroom

        cls.stock_r = STOCK
        cls.model = _model(_mushroom())
        cls.ball = rotary.cutter_from_spec(BALL)
        _r, _i, cls.rough = rotary.rough_moves(cls.model, STOCK, rotary.cutter_from_spec(FLAT), 3.0, 2.0, 0.5, 5.0,
                                               step_down=4.0, leave=0.5, x_range=(5.0, 35.0))

    def _both(self, start):
        from cam2027.project import rotary

        def run():
            return rotary.finish_moves(self.model, self.stock_r, self.ball, 3.0, 1.0, 0.5, 5.0, x_range=(5.0, 35.0),
                                       start=start)[0]

        new = run()
        real = rotary._rest_link
        rotary._rest_link = lambda *a, **k: None
        try:
            old = run()
        finally:
            rotary._rest_link = real
        return old, new

    def _check(self, start):
        import numpy as np

        from cam2027.project import sim, sim_rotary

        old, new = self._both(start)
        self.assertEqual([m for m in old if m[0] != "rapid"], [m for m in new if m[0] != "rapid"])
        safe = [m for m in old if m[0] == "rapid" and m[3] >= 5.0 - 1e-9]
        safe_new = [m for m in new if m[0] == "rapid" and m[3] >= 5.0 - 1e-9]
        self.assertLess(len(safe_new), len(safe) - 10, (len(safe_new), len(safe)))
        top = 0.0 if start is None else start.top(5.0 - 3.0, 35.0 + 3.0)
        self.assertGreaterEqual(min(m[3] for m in new if m[0] == "rapid"), top + 1.0 - 1e-9)
        # balayées sur le brut (rond, ou laissé par l'ébauche) : pas de rapide de plus dans la matière, même brut final
        stocks, hits = [], []
        for moves in (old, new):
            st = sim_rotary.RadialStock(0.0, 40.0, self.stock_r, res=0.25)
            if start is not None:
                st.sweep_moves(self._rough_moves, sim.ToolProfile("flat", 6.0))
            before = (st.rapid_hits, st.buried_hits)
            st.sweep_moves(moves, sim.ToolProfile("ball", 6.0))
            hits.append((st.rapid_hits - before[0], st.buried_hits - before[1], before, st.rapid_hit_at))
            stocks.append(st.r.copy())
        # appel direct sans étendue du brut : quelques rapides de la passe radiale déjà comptés avant ; aucun de plus
        self.assertEqual(hits[1][:2], hits[0][:2], hits)
        if start is None:
            self.assertEqual(hits[1][:2], (0, 0), hits)
        self.assertTrue(np.array_equal(stocks[0], stocks[1]))

    def test_link_above_a_narrow_obstacle_between_samples(self):
        """Relecture Mammouth : une zone interdite étroite (mors, ~0,1 mm) plus haute que le brut, entre deux points
        calculés de l'écart, n'est vue par aucune hauteur échantillonnée ; la liaison passe au-dessus de toutes les
        facettes (pièce et zones) sous la fraise sur l'écart, sinon reste au plan de sécurité."""
        import numpy as np

        from cam2027.project import rotary
        from tests.test_v4_v1 import FLAT, STOCK, _cyl_x, _model

        model = _model([_cyl_x(10.0, 0.0, 40.0)], obstacles=[(20.10, 20.15, 27.0)])
        cutter = rotary.cutter_from_spec(FLAT)
        rise = rotary._rise_table(cutter)
        xs = np.linspace(0.0, 40.0, 81)
        h = np.full(len(xs), 10.0)  # hauteurs échantillonnées : le noyau seul (la zone passe entre deux points)
        link = rotary._rest_link((30, -15.0), 50, xs, h, STOCK, rise, 1.0, None, model, 3.0)
        self.assertGreaterEqual(link, 27.0 - STOCK + 1.0 - 1e-9)
        far = rotary._rest_link((2, -15.0), 6, xs, h, STOCK, rise, 1.0, None, model, 3.0)
        self.assertEqual(far, 1.0)  # loin de la zone : au-dessus du brut seulement

    def test_from_round_stock(self):
        self._check(None)

    def test_from_the_roughing(self):
        from cam2027.project import rotary
        from tests.test_v4_v1 import FLAT

        self._rough_moves = rotary.rough_moves(self.model, self.stock_r, rotary.cutter_from_spec(FLAT), 3.0, 2.0,
                                               0.5, 5.0, step_down=4.0, leave=0.5, x_range=(5.0, 35.0))[0]
        self._check(self.rough)


class TestRefineComputedWithTheLine(unittest.TestCase):
    """Milieux des premiers niveaux de ``_refine`` calculés dans l'appel de la ligne (``REFINE_PRE``) : parcours de
    la finition 4 axes identique au bit près, moins d'appels d'OpenCamLib (un appel coûte surtout sa surface)."""

    def test_same_moves_fewer_drops(self):
        from cam2027.project import rotary
        from tests.test_v4_v1 import BALL, STOCK, _model, _mushroom

        model = _model(_mushroom())
        ball = rotary.cutter_from_spec(BALL)
        real = rotary.RotaryModel._drop
        calls = []

        def counted(self, *a, **k):
            calls.append(1)
            return real(self, *a, **k)

        def run(depth):
            saved = rotary.REFINE_PRE
            rotary.REFINE_PRE = depth
            del calls[:]
            try:
                moves, info = rotary.finish_moves(model, STOCK, ball, 3.0, 1.0, 0.5, 5.0, x_range=(5.0, 35.0))
            finally:
                rotary.REFINE_PRE = saved
            return moves, info, len(calls)

        rotary.RotaryModel._drop = counted
        try:
            old, old_info, old_calls = run(0)
            new, new_info, new_calls = run(2)
        finally:
            rotary.RotaryModel._drop = real
        self.assertGreater(new_info["rest_segments"], 0)
        self.assertEqual(old, new)
        self.assertEqual(old_info, new_info)
        self.assertLess(new_calls, old_calls * 0.7, (new_calls, old_calls))


class TestBodiesSkippedAboveThePart(unittest.TestCase):
    def test_same_heights(self):
        """Corps au-dessus de la pointe sauté quand toutes les facettes sous lui sont plus près de l'axe que sa
        hauteur au-dessus de la pointe ; rotation de la pièce faite une fois par angle : mêmes hauteurs (NaN
        compris) que le calcul d'avant, corps bas (qui relève la pointe) et hauts, décalage Y nul ou non."""
        import numpy as np

        from cam2027.project import rotary
        from tests.test_v4_v1 import BALL, _model, _mushroom

        model = _model(_mushroom(), obstacles=[(-20.0, 0.0, 30.0)])
        ball = rotary.cutter_from_spec(BALL)
        xs = np.linspace(-6.0, 42.0, 97)
        bodies = [(4.0, 6.0), (5.0, 12.0), (8.0, 20.0), (10.0, 35.0)]
        skipped = 0
        for theta in np.linspace(0.0, 2.0 * np.pi, 13)[:-1]:
            for dy in (0.0, 2.5, -2.5):
                z = model._drop(theta, xs, ball, 3.5, dy)
                for radius, above in bodies:  # calcul d'avant, corps toujours posé
                    if above >= model._r_all() - 1e-9:
                        continue
                    bz = model._drop(theta, xs, rotary._body_cutter(radius), radius + 0.5, dy) - above
                    z = np.where(np.isnan(z), np.where(bz > 0.0, bz, np.nan), np.fmax(z, bz))
                calls = []
                real = model._drop
                model._drop = lambda *a, **k: calls.append(1) or real(*a, **k)
                try:
                    got = model.heights(theta, xs, ball, 3.5, dy, bodies)
                finally:
                    del model._drop
                skipped += 1 + len(bodies) - len(calls)
                np.testing.assert_array_equal(got, z)
        self.assertGreater(skipped, 0)


class TestRestSidesWithoutATurn(unittest.TestCase):
    """Reprise inclinée : le côté - parcouru dans l'ordre des angles ou à l'envers, celui qui repart le plus près
    (en A) de la fin du côté + ; chaque ligne gardée telle quelle (mêmes coupes, même sens)."""

    @staticmethod
    def _block(y, dy, x0=0.0, x1=10.0):
        return [("rapid", x0, y, 5.0, dy), ("plunge", x0, y, -1.0, dy), ("cut", x1, y, -1.0, dy),
                ("rapid", x1, y, 5.0, dy)]

    def test_reversed_when_closer(self):
        from cam2027.project import rotary

        plus = [self._block(10.0, 2.0), [], self._block(100.0, 2.0)]
        minus = [self._block(20.0, -2.0), self._block(60.0, -2.0, 10.0, 0.0), self._block(110.0, -2.0)]
        out = rotary._join_sides(plus, minus)
        self.assertEqual(out, plus[0] + plus[2] + minus[2] + minus[1] + minus[0])

    def test_kept_in_order_when_closer(self):
        from cam2027.project import rotary

        plus = [self._block(10.0, 2.0), self._block(30.0, 2.0)]
        minus = [self._block(40.0, -2.0), self._block(150.0, -2.0)]
        self.assertEqual(rotary._join_sides(plus, minus), plus[0] + plus[1] + minus[0] + minus[1])
        self.assertEqual(rotary._join_sides([], minus), minus[0] + minus[1])

    def test_finish_has_both_sides(self):
        from cam2027.project import rotary
        from tests.test_v4_v1 import BALL, STOCK, _model, _mushroom

        moves, _info = rotary.finish_moves(_model(_mushroom()), STOCK, rotary.cutter_from_spec(BALL), 3.0, 1.0, 0.5,
                                           5.0, x_range=(5.0, 35.0))
        sides = [m[4] > 0 for m in moves if len(m) > 4 and m[0] == "cut"]
        self.assertTrue(any(sides) and not all(sides))
        self.assertEqual(sides, sorted(sides, reverse=True))  # côté + d'abord, puis côté -


if __name__ == "__main__":
    unittest.main()
