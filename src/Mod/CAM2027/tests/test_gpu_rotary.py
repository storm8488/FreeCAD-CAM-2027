# SPDX-License-Identifier: LGPL-2.1-or-later
"""Hauteurs de la finition 3D rotative sur la carte graphique (``cam2027.gpu``) : mêmes hauteurs que le CPU
(OpenCamLib) à 0,001 mm près (résolution du G-code Grbl), mêmes points sans contact ; repli automatique sur le
CPU sans GPU, sans pyopencl, quand le processus GPU plante ou ne répond plus.

Les comparaisons sont sautées sans pyopencl (``CAM2027_GPU_SITE`` : dossier où il est installé) ou sans carte
OpenCL en double précision ; les tests de repli tournent partout."""

import os
import time
import unittest

TOL = 1e-3


def _bumpy_model(nx=120, na=100):
    """Cylindre bosselé le long de X (rayon 12 ± 4, 60 mm), ouvert aux deux bouts : ``RotaryModel``."""
    import numpy as np

    from cam2027.project import rotary

    x = np.linspace(0.0, 60.0, nx)
    t = np.linspace(0.0, 2 * np.pi, na, endpoint=False)
    X, T = np.meshgrid(x, t, indexing="ij")
    r = 12.0 + 3.0 * np.sin(X / 5.0) * np.cos(3 * T) + 1.0 * np.sin(X * 1.3 + 5 * T)
    v = np.stack([X.ravel(), (r * np.cos(T)).ravel(), (r * np.sin(T)).ravel()], axis=1)
    i, j = np.meshgrid(np.arange(nx - 1), np.arange(na), indexing="ij")
    a, b = (i * na + j).ravel(), (i * na + (j + 1) % na).ravel()
    c, d = ((i + 1) * na + j).ravel(), ((i + 1) * na + (j + 1) % na).ravel()
    m = rotary.RotaryModel.__new__(rotary.RotaryModel)
    m.v = v
    m.f = np.vstack([np.stack([a, b, c], 1), np.stack([b, d, c], 1)]).astype(np.int64)
    m.y, m.z = v[:, 1], v[:, 2]
    m.r = np.hypot(m.y, m.z)
    return m


def _jobs():
    import numpy as np

    xs = np.linspace(-5.0, 65.0, 701)
    return [(th, xs, dy) for th in (0.0, 0.3, 1.7, 3.14159, 5.0, 6.2) for dy in (0.0, 1.5)]


class _Env(object):
    """Variables d'environnement posées le temps d'un test (``None`` : retirée)."""

    def __init__(self, **values):
        self.values = values

    def __enter__(self):
        self.old = {k: os.environ.get(k) for k in self.values}
        for k, v in self.values.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        from cam2027.gpu import runner

        runner.reset()
        return self

    def __exit__(self, *exc):
        from cam2027.gpu import runner

        runner.reset()
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _site():
    return os.environ.get("CAM2027_GPU_SITE", "")


def _gpu_available():
    """pyopencl trouvable et une carte OpenCL double précision (essai dans un processus à part)."""
    import subprocess
    import sys

    site = _site()
    if not site or not os.path.isdir(os.path.join(site, "pyopencl")):
        return False
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import pyopencl as cl; "
            "sys.exit(0 if any(d.double_fp_config for p in cl.get_platforms() for d in p.get_devices()) else 1)")
    from cam2027.gpu import runner

    exe = runner._python()
    try:
        return subprocess.run([exe, "-I", "-c", code, site], timeout=120, capture_output=True).returncode == 0
    except Exception:
        return False


class TestGpuFallback(unittest.TestCase):
    """Sans GPU utilisable : None (l'appelant calcule sur le CPU), aucune exception, GPU coupé pour la session."""

    def setUp(self):
        from cam2027.project.scallop import ocl_module

        self.model = _bumpy_model(40, 40)
        self.cutter = ocl_module().BallCutter(6.0, 50.0)

    def test_off_by_default(self):
        from cam2027.gpu import runner

        with _Env(CAM2027_GPU=None):
            self.assertIsNone(runner.rotary_heights(self.model, _jobs(), self.cutter))
        with _Env(CAM2027_GPU="0", CAM2027_GPU_MIN="0"):
            self.assertIsNone(runner.rotary_heights(self.model, _jobs(), self.cutter))

    def test_other_cutters_stay_on_cpu(self):
        from cam2027.gpu import runner
        from cam2027.project.scallop import ocl_module

        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):  # V pointu : pas encore sur le GPU (test_gpu_cutters)
            self.assertIsNone(runner.rotary_heights(self.model, _jobs(), ocl_module().ConeCutter(6.0, 0.5, 50.0)))
            self.assertEqual(runner.status(), (False, "not started"))  # ni processus lancé, ni GPU coupé

    def _falls_back(self, **env):
        """Le calcul par ``rotary._heights`` donne les hauteurs du CPU, le GPU est coupé avec une raison."""
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import rotary

        jobs = _jobs()[:3]
        cpu = [self.model.heights(j[0], j[1], self.cutter, 3.5, j[2]) for j in jobs]
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", **env):
            t0 = time.time()
            self.assertIsNone(runner.rotary_heights(self.model, jobs, self.cutter))
            took = time.time() - t0
            active, why = runner.status()
            self.assertFalse(active)
            self.assertTrue(why)
            self.assertIsNone(runner._STATE["proc"])
            out = rotary._heights(self.model, jobs, self.cutter, 3.5, None)  # GPU coupé : CPU directement
            for a, b in zip(cpu, out):
                np.testing.assert_array_equal(a, b)
        return took, why

    def test_missing_pyopencl(self):
        self._falls_back(CAM2027_GPU_SITE=os.path.join(os.path.dirname(__file__), "no-such-dir"))

    def test_no_pyopencl_in_python(self):
        self._falls_back(CAM2027_GPU_SITE="")

    def test_process_crash_at_start(self):
        self._falls_back(CAM2027_GPU_TEST_CRASH="start")

    def test_process_crash_during_task(self):
        self._falls_back(CAM2027_GPU_TEST_CRASH="task")

    def test_process_hang_times_out(self):
        took, why = self._falls_back(CAM2027_GPU_TEST_HANG="task", CAM2027_GPU_STALL_S="4")
        if "no answer" in why:  # processus GPU démarré, puis figé : arrêté au bout du délai
            self.assertLess(took, 4.0 + 60.0)

    def test_stall_delay_is_finite(self):
        """Délai NaN, infini, nul ou négatif : délai par défaut (un processus figé est toujours arrêté)."""
        from cam2027.gpu import runner

        for bad in ("nan", "inf", "-inf", "0", "-3", "abc"):
            with _Env(CAM2027_GPU_STALL_S=bad):
                self.assertEqual(runner._stall_s(), runner.STALL_S, bad)
        with _Env(CAM2027_GPU_STALL_S="4"):
            self.assertEqual(runner._stall_s(), 4.0)

    def test_failure_disables_for_session(self):
        from cam2027.gpu import runner

        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", CAM2027_GPU_TEST_CRASH="start"):
            self.assertIsNone(runner.rotary_heights(self.model, _jobs()[:1], self.cutter))
            os.environ.pop("CAM2027_GPU_TEST_CRASH")
            t0 = time.time()
            self.assertIsNone(runner.rotary_heights(self.model, _jobs()[:1], self.cutter))  # pas de nouvel essai
            self.assertLess(time.time() - t0, 0.5)
            self.assertIsNone(runner._STATE["proc"])


@unittest.skipUnless(_gpu_available(), "pyopencl (CAM2027_GPU_SITE) or an OpenCL GPU with double precision missing")
class TestGpuMatchesCpu(unittest.TestCase):
    """Mêmes hauteurs que ``RotaryModel.heights`` (OpenCamLib) à 0,001 mm, mêmes NaN : boule, décalage ``dy``,
    corps plats au-dessus de la pointe, bouts de la pièce (contacts tangents)."""

    @classmethod
    def setUpClass(cls):
        from cam2027.project.scallop import ocl_module

        cls.model = _bumpy_model()
        cls.cutter = ocl_module().BallCutter(6.0, 50.0)

    def _compare(self, bodies):
        import numpy as np

        from cam2027.gpu import runner

        jobs = _jobs()
        cpu = [self.model.heights(j[0], j[1], self.cutter, 3.5, j[2], bodies) for j in jobs]
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):
            gpu = runner.rotary_heights(self.model, jobs, self.cutter, bodies)
            self.assertIsNotNone(gpu, runner.status())
            self.assertTrue(runner.status()[0])
        for (th, xs, dy), a, b in zip(jobs, cpu, gpu):
            np.testing.assert_array_equal(np.isnan(a), np.isnan(b), "theta %g dy %g" % (th, dy))
            ok = np.isfinite(a)
            self.assertTrue(ok.any())
            self.assertLessEqual(float(np.abs(a[ok] - b[ok]).max()), TOL, "theta %g dy %g" % (th, dy))

    def test_ball(self):
        self._compare(None)

    def test_ball_with_bodies(self):
        self._compare([(4.0, 6.0), (8.0, 30.0), (20.0, 500.0)])

    def test_long_and_axis_facets(self):
        """Facettes longues en X (zones interdites : cylindres triangulés d'un bout à l'autre), facettes qui
        traversent l'axe ou passent tout près (gardées pour tous les angles, devant et derrière l'axe)."""
        import numpy as np

        from cam2027.project import rotary

        base = self.model
        na = 8  # 16 facettes longues : moins de 0,1 % du maillage, donc dans la liste des longues
        t = np.linspace(0.0, 2 * np.pi, na, endpoint=False)
        ring = np.stack([np.cos(t), np.sin(t)], axis=1)
        extra = [np.c_[np.full(na, 8.0), 14.0 * ring], np.c_[np.full(na, 52.0), 14.0 * ring]]  # long cylindre R14
        cross = np.array([[20.0, -6.0, -1.0], [24.0, 6.0, 0.5], [22.0, 0.3, 13.0],  # traverse l'axe
                          [30.0, -2.0, 2.5], [34.0, 2.0, 2.4], [32.0, 0.0, -15.0],
                          [40.0, -30.0, 3.0], [41.0, 30.0, 3.0], [40.5, 0.0, -2.0]])  # très large, près de l'axe
        v = np.vstack([base.v] + extra + [cross])
        n0 = len(base.v)
        i = np.arange(na)
        cyl = np.r_[np.c_[n0 + i, n0 + (i + 1) % na, n0 + na + i], np.c_[n0 + (i + 1) % na, n0 + na + (i + 1) % na,
                                                                         n0 + na + i]]
        k = n0 + 2 * na
        m = rotary.RotaryModel.__new__(rotary.RotaryModel)
        m.v = v
        m.f = np.vstack([base.f, cyl, [[k, k + 1, k + 2], [k + 3, k + 4, k + 5], [k + 6, k + 7, k + 8]]])
        m.y, m.z = v[:, 1], v[:, 2]
        m.r = np.hypot(m.y, m.z)
        old = type(self).model
        type(self).model = m
        try:
            self._compare([(4.0, 6.0)])
        finally:
            type(self).model = old

    def _single(self, pts, xs, theta=0.0, bodies=None, R=1.0):
        """Une ou plusieurs facettes (sommets ``pts``, par trois) : mêmes hauteurs et mêmes NaN que le CPU."""
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import rotary
        from cam2027.project.scallop import ocl_module

        v = np.array(pts, dtype=float)
        m = rotary.RotaryModel.__new__(rotary.RotaryModel)
        m.v, m.f = v, np.arange(len(v), dtype=np.int64).reshape(-1, 3)
        m.y, m.z = v[:, 1], v[:, 2]
        m.r = np.hypot(m.y, m.z)
        cutter = ocl_module().BallCutter(2.0 * R, 50.0)
        jobs = [(theta, np.asarray(xs, dtype=float), 0.0)]
        cpu = m.heights(theta, jobs[0][1], cutter, 3.5, 0.0, bodies)
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):
            gpu = runner.rotary_heights(m, jobs, cutter, bodies)
            self.assertIsNotNone(gpu, runner.status())
        np.testing.assert_array_equal(np.isnan(cpu), np.isnan(gpu[0]), "CPU %s GPU %s" % (cpu, gpu[0]))
        ok = np.isfinite(cpu)
        if ok.any():
            self.assertLessEqual(float(np.abs(cpu[ok] - gpu[0][ok]).max()), TOL, "CPU %s GPU %s" % (cpu, gpu[0]))
        return cpu

    def test_near_vertical_facet_skipped_like_opencamlib(self):
        """|nz| < 1e-7 : facette sautée comme OpenCamLib (sinon hauteur du plan amplifiée par 1/nz : ~25 mm)."""
        self._single([(1 - 5e-8, -10, 10), (1 + 5e-8, -10, 110), (1, 10, 60)], [0.0, 0.5])

    def test_edge_just_out_of_reach(self):
        """Arête à R + 5e-10 du point : pas de contact (OpenCamLib : d <= R), donc NaN des deux côtés."""
        import math

        d = 1.0 + 5e-10
        self._single([(0.0, math.sqrt(2) * d, 10.0), (math.sqrt(2) * d, 0.0, 10.0), (2.0, 2.0, 10.0)], [0.0])

    def test_body_radius_rounded_like_cpu(self):
        """Rayon de corps arrondi au millionième comme ``rotary._body_cutter``."""
        self._single([(4.0000002, 0.0, 10.0), (4.1, -0.1, 10.0), (4.1, 0.1, 10.0)], [0.0], bodies=[(4.0000004, 6.0)])

    def test_body_cutoff_keeps_facets_just_above(self):
        """Facette à peine au-dessus de la hauteur du corps : gardée (seuil de la grille arrondi vers le bas)."""
        h = 6.0000008
        self._single([(2.9, -0.0001, h), (3.1, -0.0001, h), (3.0, 0.0001, h)], [0.0], bodies=[(4.0, 6.0000006)])

    def test_huge_angle_sector(self):
        """Angle très grand (1e16 rad) : secteur pris sur l'angle réellement appliqué (atan2 des cos / sin)."""
        import math

        th = 1e16
        s, c = math.sin(th), math.cos(th)
        cy, cz = 10.0 * s, 10.0 * c  # tourné : (0, 10)
        py, pz = c, -s  # direction tournée vers +Y
        pts = [(-0.3, cy - 0.3 * py, cz - 0.3 * pz), (0.3, cy - 0.3 * py, cz - 0.3 * pz), (0.0, cy + 0.3 * py, cz + 0.3 * pz)]
        z = self._single(pts, [0.0], theta=th)
        self.assertTrue(math.isfinite(z[0]))

    def test_result_read_error_falls_back(self):
        """Erreur ordinaire côté Fraiz (fichier de résultat illisible) : None, GPU coupé, pas d'exception."""
        import numpy as np

        from cam2027.gpu import runner

        orig = np.load

        def broken(*a, **k):
            raise EOFError("truncated")

        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):
            np.load = broken
            try:
                self.assertIsNone(runner.rotary_heights(self.model, _jobs()[:2], self.cutter))
            finally:
                np.load = orig
            active, why = runner.status()
            self.assertFalse(active)
            self.assertIn("EOFError", why)

    def test_heights_entry_point(self):
        """``rotary._heights`` passe par le GPU (processus gardé d'un appel à l'autre) et rend les mêmes hauteurs."""
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import rotary

        jobs = _jobs()
        cpu = rotary._heights(self.model, jobs, self.cutter, 3.5, None)
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):
            g1 = rotary._heights(self.model, jobs, self.cutter, 3.5, None)
            p1 = runner._STATE["proc"]
            g2 = rotary._heights(self.model, jobs[:2], self.cutter, 3.5, None)
            self.assertIs(runner._STATE["proc"], p1)
        for a, b in zip(cpu, g1):
            np.testing.assert_array_equal(np.isnan(a), np.isnan(b))
            self.assertLessEqual(float(np.nanmax(np.abs(a - b))), TOL)
        for a, b in zip(g1[:2], g2):
            np.testing.assert_array_equal(a, b)


if __name__ == "__main__":
    unittest.main()
