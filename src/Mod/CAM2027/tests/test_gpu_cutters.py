# SPDX-License-Identifier: LGPL-2.1-or-later
"""Hauteurs de la finition 3D rotative sur la carte graphique avec les fraises autres que la boule : plate
(``CylCutter``), torique (``BullCutter``, ellipse décalée d'OpenCamLib) et conique à bout rond (T11,
``BallConeCutter`` : boule, cône et corps comme ``CompositeCutter``). Mêmes hauteurs que le CPU (OpenCamLib) à
0,001 mm près, mêmes points sans contact ; fraises non prises en charge : CPU.

Les comparaisons sont sautées sans pyopencl (``CAM2027_GPU_SITE``) ou sans carte OpenCL en double précision ; les
tests de description des fraises tournent partout."""

import math
import unittest

from tests.test_gpu_rotary import TOL, _bumpy_model, _Env, _gpu_available, _jobs

#: fraises comparées (description ``rotary.cutter_spec``) : plate, toriques, coniques à bout rond (T11 : boule
#: de 1 mm tangente à un cône de 11,5° jusqu'à 6 mm ; boule de 0,5 mm, 5,4° par côté jusqu'à 3,175 mm)
SPECS = {
    "flat": ("cyl", 6.0, 50.0),
    "bull_r1": ("drop", 6.0, 1.0, 50.0),
    "bull_r2.5": ("drop", 6.0, 2.5, 50.0),
    "t11": ("ballcone", 1.0, 6.0, 0.2),
    "t11_fine": ("ballcone", 0.5, 3.175, math.radians(5.4)),
}


def _radius(spec):
    return spec[2] / 2.0 if spec[0] == "ballcone" else spec[1] / 2.0


def single_cases(R):
    """Facettes construites à la main pour une fraise de rayon ``R`` : ``(nom, sommets par trois, xs)``."""
    d = R + 5e-10
    return [
        # |nz| < 1e-7 : facette sautée comme OpenCamLib (sinon hauteur du plan amplifiée par 1/nz)
        ("near_vertical", [(1 - 5e-8, -10, 10), (1 + 5e-8, -10, 110), (1, 10, 60)], [0.0, 0.5]),
        # arête à R + 5e-10 : pas de contact (d <= R), NaN des deux côtés
        ("edge_out_of_reach", [(0.0, math.sqrt(2) * d, 10.0), (math.sqrt(2) * d, 0.0, 10.0), (2 * R, 2 * R, 10.0)],
         [0.0]),
        # arêtes exactement à la distance R (contact tangent)
        ("edge_at_reach", [(-3.0, R, 6.0), (3.0, R, 6.5), (0.0, R + 3.0, 1.0)], [0.0, 1.0, 2.5, 3.0 + R, 3.2 + R]),
        # sommet exactement à la distance R
        ("vertex_at_reach", [(R, 0.0, 6.0), (R + 2.0, -1.0, 1.0), (R + 2.0, 1.0, 1.0)], [0.0, -1e-9, 1e-9]),
        # plan horizontal (cas à part d'OpenCamLib), bords compris
        ("horizontal_facet", [(-2.0, -2.0, 7.0), (2.0, -2.0, 7.0), (0.0, 3.0, 7.0)],
         [-6.0 + 0.5 * i for i in range(25)]),
        # grande facette peu inclinée : contact sur la facette
        ("shallow_facet", [(-20.0, -20.0, 5.0), (20.0, -20.0, 5.0), (0.0, 20.0, 9.0)], [-10.0 + i for i in range(21)]),
        # facette raide : contact au bord de la fraise
        ("steep_facet", [(-20.0, -1.0, 0.5), (20.0, -1.0, 0.5), (0.0, 2.0, 30.0)], [-10.0 + i for i in range(21)]),
        # arête horizontale (cas à part de la torique), facette qui descend de part et d'autre
        ("horizontal_edge", [(-5.0, 1.0, 8.0), (5.0, 1.0, 8.0), (0.0, 4.0, 2.0), (-5.0, 1.0, 8.0), (5.0, 1.0, 8.0),
                             (0.0, -3.0, 2.0)], [-7.0 + 0.5 * i for i in range(29)]),
        # arête de faîte inclinée : contact sur l'arête (ellipse décalée de la torique, hyperbole du cône)
        ("sloped_ridge", [(-6.0, 0.7, 4.0), (6.0, 0.7, 9.0), (0.0, -4.0, 1.0), (-6.0, 0.7, 4.0), (6.0, 0.7, 9.0),
                          (0.0, 5.0, 1.0)], [-8.0 + 0.5 * i for i in range(33)]),
        # arête presque horizontale (|dz| juste au-dessus de 1e-7 : ellipse très allongée)
        ("almost_flat_ridge", [(-6.0, 0.4, 6.0), (6.0, 0.4, 6.0 + 3e-7), (0.0, -4.0, 2.0), (-6.0, 0.4, 6.0),
                               (6.0, 0.4, 6.0 + 3e-7), (0.0, 5.0, 2.0)], [-8.0 + 0.5 * i for i in range(33)]),
        # arête raide le long de X
        ("steep_ridge", [(-1.0, 0.3, 2.0), (1.0, 0.3, 12.0), (0.0, -4.0, 1.0), (-1.0, 0.3, 2.0), (1.0, 0.3, 12.0),
                         (0.0, 4.0, 1.0)], [-4.0 + 0.25 * i for i in range(33)]),
    ]


def bull_cases(R, r1):
    """Facettes difficiles pour la torique de rayon ``R`` et d'anneau ``r1`` : ``(nom, sommets par trois, xs)``."""
    import random

    xs = [-R - 1.0 + 0.125 * i for i in range(int(16 * (R + 1.0)) + 1)]
    cases = [
        # arête presque parallèle à l'axe de la fraise (|ex| juste au-dessus de 1e-7, montée de 10 mm)
        ("almost_vertical_edge", [(0.5, 1.0, 2.0), (0.5 + 3e-7, 1.0, 12.0), (-3.0, -2.0, 1.0)], xs),
        ("almost_vertical_edge_y", [(0.2, 0.6, 2.0), (0.2, 0.6 + 2e-7, 9.0), (3.0, 2.5, 1.0)], xs),
    ]
    # arêtes raides (80°, 89°, 89,99°) le long de X et en biais
    for deg in (80.0, 89.0, 89.99):
        run = 1.0 / math.tan(math.radians(deg))
        cases.append(("steep_%g" % deg, [(-run, 0.4, 3.0), (run, 0.4, 5.0), (0.0, -4.0, 1.0),
                                          (-run, 0.4, 3.0), (run, 0.4, 5.0), (0.0, 4.0, 1.0)], xs))
        cases.append(("steep_skew_%g" % deg, [(-run, -run + 0.3, 3.0), (run, run + 0.3, 5.0), (2.0, -3.0, 1.0)], xs))
    # arête inclinée à la distance d de la ligne des points (limite de portée et bord de l'anneau)
    for tag, d in (("R", R), ("R-1e-9", R - 1e-9), ("R-1e-6", R - 1e-6), ("r1", r1), ("r1+1e-9", r1 + 1e-9),
                   ("r1-1e-9", r1 - 1e-9), ("0", 0.0)):
        cases.append(("reach_%s" % tag, [(-4.0, d, 4.0), (4.0, d, 6.0), (0.0, d + 3.0, 0.5)], xs))
    # deux faîtes presque superposés (1e-7 mm) : le rejet par borne ne doit jamais écarter le plus haut
    cases.append(("stacked_ridges", [(-5.0, 0.7, 4.0), (5.0, 0.7, 8.0), (0.0, -4.0, 1.0),
                                     (-5.0, 0.7 + 1e-7, 4.0 + 1e-7), (5.0, 0.7 + 1e-7, 8.0 + 1e-7), (0.0, 4.0, 1.0),
                                     (-5.0, -0.9, 4.0 - 1e-7), (5.0, -0.9, 8.0 + 1e-7), (0.0, 4.5, 1.0)], xs))
    # soupe de facettes au hasard (graine fixe), petites et grandes, toutes orientations
    rng = random.Random(7)
    soup = []
    for _ in range(300):
        cx, cy, cz = rng.uniform(-R - 2, R + 2), rng.uniform(-R - 1, R + 1), rng.uniform(1.0, 6.0)
        size = rng.choice((0.05, 0.5, 2.0, 6.0))
        soup += [(cx + rng.uniform(-size, size), cy + rng.uniform(-size, size), cz + rng.uniform(-size, size))
                 for _ in range(3)]
    cases.append(("random_soup", soup, xs))
    return cases


def _model(pts):
    import numpy as np

    from cam2027.project import rotary

    v = np.array(pts, dtype=float)
    m = rotary.RotaryModel.__new__(rotary.RotaryModel)
    m.v, m.f = v, np.arange(len(v), dtype=np.int64).reshape(-1, 3)
    m.y, m.z = v[:, 1], v[:, 2]
    m.r = np.hypot(m.y, m.z)
    return m


class TestCutterShape(unittest.TestCase):
    """Paramètres du noyau : ceux des constructeurs d'OpenCamLib ; fraises non prises en charge : CPU."""

    def test_supported(self):
        from cam2027.gpu import drop, runner
        from cam2027.project import rotary

        self.assertEqual(runner.cutter_shape(rotary.cutter_from_spec(SPECS["flat"])), (1, 3.0, []))
        self.assertEqual(runner.cutter_shape(rotary.cutter_from_spec(SPECS["bull_r1"])), (2, 3.0, [2.0, 1.0]))
        self.assertEqual(runner.cutter_shape(rotary.cutter_from_spec(("drop", 6.0, 3.0, 50.0)))[:2], (0, 3.0))
        kind, R, p = runner.cutter_shape(rotary.cutter_from_spec(SPECS["t11"]))
        self.assertEqual((kind, R), (drop.KINDS["ballcone"], 3.0))
        self.assertEqual(len(p), 7)

    def test_ballcone_params_like_opencamlib(self):
        """Rayon de raccord, hauteurs et décalages : ceux que BallConeCutter affiche (6 chiffres)."""
        import re

        from cam2027.gpu import runner
        from cam2027.project import rotary

        for name in ("t11", "t11_fine"):
            c = rotary.cutter_from_spec(SPECS[name])
            _k, R, (r1, rc, off, h2, ch, ln, tana) = runner.cutter_shape(c)
            text = str(c)
            vals = {k: float(v) for k, v in re.findall(r"(radius\[0\]|height\[1\]|zoffset\[1\]|zoffset\[2\])=([-0-9.e]+)",
                                                       text)}
            self.assertAlmostEqual(vals["radius[0]"], rc, delta=1e-5 * max(1.0, rc), msg=text)
            self.assertAlmostEqual(vals["zoffset[1]"], off, delta=1e-5 * max(1.0, abs(off)), msg=text)
            self.assertAlmostEqual(vals["zoffset[2]"], h2, delta=1e-5 * max(1.0, h2), msg=text)
            self.assertAlmostEqual(vals["height[1]"], h2, delta=1e-5 * max(1.0, h2), msg=text)
            length = float(re.search(r"ConeCutter \(d=[^,]*, angle=[^,]*, L=([-0-9.e]+)\)", text).group(1))
            self.assertAlmostEqual(length, ln, delta=1e-5 * ln, msg=text)

    def test_unsupported_stay_on_cpu(self):
        """V pointu, cylindre-cône, torique-cône, torique sans description exacte : CPU, aucun processus lancé."""
        from cam2027.gpu import runner
        from cam2027.project import rotary
        from cam2027.project.scallop import ocl_module

        ocl = ocl_module()
        model = _bumpy_model(40, 40)
        others = [rotary.cutter_from_spec(("cone", 6.0, 0.5, 50.0)),
                  rotary.cutter_from_spec(("cylcone", 1.0, 6.0, 0.3)),
                  rotary.cutter_from_spec(("bullcone", 2.0, 0.5, 6.0, 0.3)),
                  ocl.BullCutter(6.0, 1.0, 50.0)]
        stale = rotary.cutter_from_spec(SPECS["bull_r1"])
        stale.cam2027_shape = ("drop", 8.0, 1.0, 50.0)  # description d'une autre fraise : écartée
        others.append(stale)
        for c in others:
            self.assertIsNone(runner.cutter_shape(c), str(c))
            with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", CAM2027_GPU_BULL="1"):
                self.assertIsNone(runner.rotary_heights(model, _jobs()[:2], c))
                self.assertEqual(runner.status(), (False, "not started"))

    def test_bull_on_gpu_by_default(self):
        """Torique : sur la carte par défaut (noyau en deux passes, plus rapide que le CPU sur la carpe et la
        figurine) ; ``CAM2027_GPU_BULL=0`` la renvoie sur le CPU (aucun processus lancé)."""
        from cam2027.gpu import runner
        from cam2027.project import rotary

        model = _bumpy_model(40, 40)
        bull = rotary.cutter_from_spec(SPECS["bull_r1"])
        self.assertIsNotNone(runner.cutter_shape(bull))
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", CAM2027_GPU_BULL=None):
            self.assertTrue(runner.wanted(model, _jobs()[:2], bull))
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", CAM2027_GPU_BULL="1"):
            self.assertTrue(runner.wanted(model, _jobs()[:2], bull))
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", CAM2027_GPU_BULL="0"):
            self.assertFalse(runner.wanted(model, _jobs()[:2], bull))
            self.assertIsNone(runner.rotary_heights(model, _jobs()[:2], bull))
            self.assertEqual(runner.status(), (False, "not started"))


@unittest.skipUnless(_gpu_available(), "pyopencl (CAM2027_GPU_SITE) or an OpenCL GPU with double precision missing")
class TestGpuCuttersMatchCpu(unittest.TestCase):
    """Mêmes hauteurs que ``RotaryModel.heights`` (OpenCamLib) à 0,001 mm, mêmes NaN, pour chaque fraise : pièce
    bosselée (plusieurs angles, dy 0 et 1,5, avec et sans corps), facettes longues et à travers l'axe, facettes
    construites à la main (tangences, plans horizontaux, presque verticaux, arêtes à la limite de portée)."""

    @classmethod
    def setUpClass(cls):
        cls.model = _bumpy_model()
        cls.worst = {}

    @classmethod
    def tearDownClass(cls):
        print("\nGPU cutters, worst |GPU - CPU| (mm): %s" % ", ".join("%s %.2e" % kv for kv in sorted(cls.worst.items())))

    def _note(self, name, a, b):
        import numpy as np

        ok = np.isfinite(a)
        if ok.any():
            self.worst[name] = max(self.worst.get(name, 0.0), float(np.abs(a[ok] - b[ok]).max()))

    def _compare(self, name, model, jobs, bodies, tight=TOL):
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import rotary

        spec = SPECS[name]
        cutter = rotary.cutter_from_spec(spec)
        reach = _radius(spec) + 0.5
        cpu = [model.heights(j[0], j[1], cutter, reach, j[2], bodies) for j in jobs]
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", CAM2027_GPU_BULL="1"):
            gpu = runner.rotary_heights(model, jobs, cutter, bodies)
            self.assertIsNotNone(gpu, runner.status())
            self.assertTrue(runner.status()[0])
        for (th, xs, dy), a, b in zip(jobs, cpu, gpu):
            msg = "%s theta %g dy %g" % (name, th, dy)
            np.testing.assert_array_equal(np.isnan(a), np.isnan(b), msg)
            ok = np.isfinite(a)
            if ok.any():
                self.assertLessEqual(float(np.abs(a[ok] - b[ok]).max()), tight, msg)
            self._note(name, a, b)
        return cpu

    def _bumpy(self, name, bodies):
        import numpy as np

        cpu = self._compare(name, self.model, _jobs(), bodies)
        self.assertTrue(all(np.isfinite(a).any() for a in cpu))

    def _long_and_axis_model(self):
        import numpy as np

        from cam2027.project import rotary

        base = self.model
        na = 8
        t = np.linspace(0.0, 2 * np.pi, na, endpoint=False)
        ring = np.stack([np.cos(t), np.sin(t)], axis=1)
        extra = [np.c_[np.full(na, 8.0), 14.0 * ring], np.c_[np.full(na, 52.0), 14.0 * ring]]
        cross = np.array([[20.0, -6.0, -1.0], [24.0, 6.0, 0.5], [22.0, 0.3, 13.0],
                          [30.0, -2.0, 2.5], [34.0, 2.0, 2.4], [32.0, 0.0, -15.0],
                          [40.0, -30.0, 3.0], [41.0, 30.0, 3.0], [40.5, 0.0, -2.0]])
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
        return m

    def _singles(self, name):
        import numpy as np

        R = _radius(SPECS[name])
        for case, pts, xs in single_cases(R):
            with self.subTest(case=case):
                self._compare(name, _model(pts), [(0.0, np.asarray(xs, dtype=float), 0.0)], None)

    # -- plate
    def test_flat(self):
        self._bumpy("flat", None)

    def test_flat_with_bodies(self):
        self._bumpy("flat", [(4.0, 6.0), (8.0, 30.0), (20.0, 500.0)])

    def test_flat_long_and_axis_facets(self):
        self._compare("flat", self._long_and_axis_model(), _jobs(), [(4.0, 6.0)])

    def test_flat_single_facets(self):
        self._singles("flat")

    # -- torique
    def test_bull(self):
        self._bumpy("bull_r1", None)
        self._bumpy("bull_r2.5", None)

    def test_bull_with_bodies(self):
        self._bumpy("bull_r1", [(4.0, 6.0), (8.0, 30.0), (20.0, 500.0)])

    def test_bull_long_and_axis_facets(self):
        self._compare("bull_r1", self._long_and_axis_model(), _jobs(), [(4.0, 6.0)])

    def test_bull_single_facets(self):
        self._singles("bull_r1")
        self._singles("bull_r2.5")

    def test_bull_hard_edges(self):
        """Arêtes difficiles pour le solveur d'ellipse et le rejet par borne de hauteur : presque parallèles à l'axe
        de la fraise, très raides, à la limite de portée (d = R, R - 1e-9) ou du bord de l'anneau (d = r1 ± 1e-9),
        faîtes presque superposés (1e-7 mm d'écart), soupe de facettes au hasard. Écart tenu : 1e-7 mm (près d'une
        tangence, la hauteur varie comme la racine de la distance : le solveur de Brent d'OpenCamLib lui-même n'y est
        juste qu'à ~3e-8 mm ; l'ancien noyau GPU par dichotomie en était au même point)."""
        import numpy as np

        for name in ("bull_r1", "bull_r2.5"):
            spec = SPECS[name]
            for case, pts, xs in bull_cases(_radius(spec), _radius(spec) - spec[2]):
                with self.subTest(cutter=name, case=case):
                    jobs = [(th, np.asarray(xs, dtype=float), dy) for th in (0.0, 0.05) for dy in (0.0, 0.3)]
                    self._compare(name, _model(pts), jobs, None, tight=1e-7)

    # -- conique à bout rond (T11)
    def test_t11(self):
        self._bumpy("t11", None)
        self._bumpy("t11_fine", None)

    def test_t11_with_bodies(self):
        self._bumpy("t11", [(4.0, 6.0), (8.0, 30.0), (20.0, 500.0)])

    def test_t11_long_and_axis_facets(self):
        self._compare("t11", self._long_and_axis_model(), _jobs(), [(4.0, 6.0)])

    def test_t11_single_facets(self):
        self._singles("t11")
        self._singles("t11_fine")

    def test_t11_isolated_facet_never_below_cpu(self):
        """Facette seule, peu inclinée, sous le cône : OpenCamLib (``dropCutter``) prend le contact du corps posé sur
        le plan dès qu'il soulève la fraise et ne regarde plus les arêtes, plus hautes ici (fraise composée, non
        convexe pour ce test) ; le CPU (``rotary._drop``) refait une passe au-dessus de ce contact pour les voir. Le
        GPU prend toujours le plus haut des contacts valides : jamais plus bas que le CPU (pas d'entaille)."""
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import rotary

        spec = ("ballcone", 2.0, 6.0, 0.6)
        cutter = rotary.cutter_from_spec(spec)
        m = _model([(0.34620165001261416, 2.6506784892359967, 5.0707268778869095),
                    (-1.4367126592173567, 2.733962627257589, 5.743842118667121),
                    (-0.7572604447591131, 1.404326205325349, 5.0)])
        xs = np.linspace(-3.0, 3.0, 61)
        cpu = m.heights(0.0, xs, cutter, 3.5, 0.0)
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", CAM2027_GPU_BULL="1"):
            gpu = runner.rotary_heights(m, [(0.0, xs, 0.0)], cutter)
            self.assertIsNotNone(gpu, runner.status())
        np.testing.assert_array_equal(np.isnan(cpu), np.isnan(gpu[0]))
        ok = np.isfinite(cpu)
        self.assertTrue(ok.any())
        self.assertGreaterEqual(float((gpu[0][ok] - cpu[ok]).min()), -TOL)


if __name__ == "__main__":
    unittest.main()
