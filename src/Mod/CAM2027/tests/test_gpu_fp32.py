# SPDX-License-Identifier: LGPL-2.1-or-later
"""Noyau « float32 + double » (``cam2027/gpu/kernels32.py``) : mêmes hauteurs que le noyau double au bit près
(mêmes NaN) sur des cas construits difficiles (tangences à 1e-7 / 1e-5 près, facettes presque verticales, arêtes
presque horizontales, grands rayons, pièce loin de l'origine, facettes à fleur de l'axe, soupe de facettes au
hasard) ; mêmes hauteurs que le CPU (OpenCamLib) à 0,001 mm sur les tangences ; repli sur le noyau double
(``CAM2027_GPU_FP32=0``, noyau mixte non compilé) ; torique jamais en float32.

Les comparaisons sont sautées sans pyopencl (``CAM2027_GPU_SITE``) ou sans carte OpenCL en double précision."""

import json
import math
import os
import pickle
import subprocess
import tempfile
import unittest

from tests.test_gpu_cutters import SPECS, _model, _radius, single_cases
from tests.test_gpu_rotary import TOL, _bumpy_model, _Env, _gpu_available, _jobs, _site

HERE = os.path.dirname(os.path.abspath(__file__))


class TestFloatSource(unittest.TestCase):
    """Source float32 tirée du noyau double : aucune constante double (calcul promu en double, lent), noms
    suffixés ; torique hors du noyau mixte ; variable ``CAM2027_GPU_FP32``."""

    def test_float_helpers_have_no_double_constant(self):
        import re

        from cam2027.gpu import drop, kernels32

        src = kernels32.float_helpers(drop.KERNEL)
        self.assertNotIn("real", re.findall(r"\b\w+\b", src))
        self.assertIsNone(re.search(r"(?<![\w.])(\d+\.\d*(?:[eE][-+]?\d+)?|\d+[eE][-+]?\d+)(?![\w.f])", src), src)
        for name in ("contact_f(", "ball_edge_f(", "cone_edge_f(", "facet_tip_f(", "cutter_height_f("):
            self.assertIn(name, src)
        self.assertNotIn("double", src)

    def test_bull_never_mixed(self):
        from cam2027.gpu import drop, kernels32

        self.assertEqual(sorted(kernels32.MIXED_KINDS),
                         sorted([drop.KINDS["ball"], drop.KINDS["cyl"], drop.KINDS["ballcone"]]))

    def test_switch(self):
        from cam2027.gpu import drop

        with _Env(CAM2027_GPU_FP32=None):
            self.assertTrue(drop.fp32_wanted())
        with _Env(CAM2027_GPU_FP32="0"):
            self.assertFalse(drop.fp32_wanted())
        with _Env(CAM2027_GPU_FP32="1"):
            self.assertEqual(drop.fp32_kinds(), tuple(drop.KINDS[n] for n in drop.FP32_DEFAULT))
        with _Env(CAM2027_GPU_FP32="ball, ballcone,bull,nope"):  # torique jamais, noms inconnus ignorés
            self.assertEqual(drop.fp32_kinds(), (drop.KINDS["ball"], drop.KINDS["ballcone"]))
        self.assertNotIn("bull", drop.FP32_DEFAULT)


def _case(name, v, f, jobs, cutter, bodies=None):
    from cam2027.gpu import drop

    kind, R, params = drop.cutter_params(*cutter)
    return {"name": name, "v": v, "f": f, "jobs": jobs, "kind": kind, "R": R, "params": list(params),
            "bodies": bodies}


#: fraises du noyau mixte (``drop.cutter_params``) : boule (petite, moyenne, grande), plate, T11
CUTTERS = {
    "ball0.5": ("ball", 1.0),
    "ball3": ("ball", 6.0),
    "ball10": ("ball", 20.0),
    "flat3": ("cyl", 6.0),
    "t11": ("ballcone", 1.0, 6.0, 0.2),
    "t11_fine": ("ballcone", 0.5, 3.175, math.radians(5.4)),
}


def _tangent_models(R):
    """Arêtes de faîte et sommets à la distance R ± δ (δ de 1e-9 à 1e-4) de la ligne des points ; facettes presque
    verticales (nz de 1e-8 à 1e-5 autour du seuil 1e-7) ; arête presque horizontale ; facettes à fleur de l'axe."""
    out = []
    for d in (-1e-4, -1e-5, -1e-7, -1e-9, 0.0, 1e-9, 1e-7, 1e-5, 1e-4):
        y = R + d
        out.append(("ridge_%g" % d, [(-6.0, y, 6.0), (6.0, y, 8.0), (0.0, y + 4.0, 1.0),
                                     (-6.0, y, 6.0), (6.0, y, 8.0), (0.0, y - 0.01, 1.0)]))
        out.append(("vertex_%g" % d, [(y, 0.0, 6.0), (y + 2.0, -1.0, 1.0), (y + 2.0, 1.0, 1.0),
                                      (-y, 0.0, 5.0), (-y - 2.0, 1.0, 1.0), (-y - 2.0, -1.0, 1.0)]))
        out.append(("flat_ridge_%g" % d, [(-6.0, y, 6.0), (6.0, y, 6.0 + 3e-7), (0.0, y + 4.0, 2.0)]))
    for nz in (1e-8, 5e-8, 1e-7, 2e-7, 1e-6, 1e-5):
        dx = nz * 100.0
        out.append(("near_vertical_%g" % nz, [(1.0 - dx, -10.0, 10.0), (1.0 + dx, -10.0, 110.0), (1.0, 10.0, 60.0),
                                              (0.5, -0.4, 4.0), (0.7, 0.4, 4.2), (0.3, 0.0, 3.0)]))
    for z in (-1e-9, 0.0, 1e-9, 1e-6):
        out.append(("axis_%g" % z, [(-3.0, -2.0, z), (3.0, -2.0, z), (0.0, 2.0, z - 1.0),
                                    (-3.0, 0.5, z - 0.5), (3.0, 0.5, z), (0.0, -1.0, z)]))
    return out


def _soup(n=3000, seed=7):
    """Facettes au hasard (tailles de 0,01 à 8 mm, toutes orientations) dans une coque de rayon 5 à 30."""
    import numpy as np

    rng = np.random.default_rng(seed)
    c = np.c_[rng.uniform(0.0, 60.0, n), np.zeros(n), np.zeros(n)]
    r = rng.uniform(5.0, 30.0, n)
    a = rng.uniform(0.0, 2 * math.pi, n)
    c[:, 1], c[:, 2] = r * np.sin(a), r * np.cos(a)
    size = np.exp(rng.uniform(math.log(0.01), math.log(8.0), n))
    v = (c[:, None, :] + rng.standard_normal((n, 3, 3)) * size[:, None, None]).reshape(-1, 3)
    return v, np.arange(3 * n, dtype=np.int64).reshape(-1, 3)


def _cases():
    import numpy as np

    cases = []
    m = _bumpy_model()
    jobs = [(th, xs.tolist(), dy) for th, xs, dy in _jobs()]
    bodies = [(4.0, 6.0), (8.0, 30.0), (20.0, 500.0)]
    for name, cutter in CUTTERS.items():
        cases.append(_case("bumpy_" + name, m.v, m.f, jobs, cutter))
    cases.append(_case("bumpy_ball3_bodies", m.v, m.f, jobs, CUTTERS["ball3"], bodies))
    cases.append(_case("bumpy_t11_bodies", m.v, m.f, jobs, CUTTERS["t11"], bodies))
    # pièce loin de l'origine et 10 fois plus grande (rayon ~120, X de 1000 à 1600)
    big = m.v * 10.0
    big[:, 0] += 1000.0
    big_jobs = [(th, (np.linspace(950.0, 1650.0, 2801)).tolist(), dy) for th, _xs, dy in _jobs()[::2]]
    for name in ("ball3", "ball10", "flat3", "t11"):
        cases.append(_case("far_big_" + name, big, m.f, big_jobs, CUTTERS[name]))
    # soupe de facettes
    v, f = _soup()
    soup_jobs = [(2 * math.pi * k / 36 + 0.01, np.linspace(-5.0, 65.0, 1401).tolist(), (0.0, 0.7, -2.3)[k % 3])
                 for k in range(36)]
    for name in ("ball0.5", "ball3", "flat3", "t11", "t11_fine"):
        cases.append(_case("soup_" + name, v, f, soup_jobs, CUTTERS[name]))
    # facettes construites : celles des tests des fraises et les tangences
    for name, cutter in CUTTERS.items():
        R = drop_radius(cutter)
        built = [(c, p) for c, p, _xs in single_cases(R)] + _tangent_models(R)
        xs = np.r_[np.linspace(-8.0 - R, 8.0 + R, 801), [-R, R, 0.0, 1e-9, -1e-9]].tolist()
        for case, pts in built:
            pts = np.array(pts, dtype=float)
            fj = [(0.0, xs, 0.0), (1e-7, xs, 0.0), (-1e-7, xs, 1e-7), (0.25, xs, -1e-5)]
            cases.append(_case("built_%s_%s" % (name, case), pts, np.arange(len(pts)).reshape(-1, 3), fj, cutter))
    return cases


def drop_radius(cutter):
    from cam2027.gpu import drop

    return drop.cutter_params(*cutter)[1]


def _run(cases, *extra):
    import sys

    from cam2027.gpu import runner

    tmp = tempfile.mkdtemp(prefix="cam2027_fp32_")
    path = os.path.join(tmp, "cases.pkl")
    with open(path, "wb") as fh:
        pickle.dump(cases, fh)
    mod = os.path.dirname(HERE)
    p = subprocess.run([runner._python(), "-I", os.path.join(HERE, "gpu_fp32_compare.py"), _site(), mod, path]
                       + list(extra), capture_output=True, text=True, timeout=1800)
    lines = [json.loads(line) for line in p.stdout.splitlines() if line.startswith("{")]
    if p.returncode != 0 or not lines:
        raise AssertionError("compare process failed (%s): %s" % (p.returncode, p.stderr[-3000:]))
    sys.stdout.write("")
    return lines[0], lines[1:]


@unittest.skipUnless(_gpu_available(), "pyopencl (CAM2027_GPU_SITE) or an OpenCL GPU with double precision missing")
class TestFp32MatchesDouble(unittest.TestCase):
    """Noyau mixte = noyau double au bit près (mêmes NaN), noyau mixte réellement utilisé."""

    def test_identical_to_double(self):
        cases = _cases()
        head, rows = _run(cases)
        self.assertTrue(head["mixed"], head)
        self.assertTrue(head["off"], head)
        self.assertEqual(len(rows), len(cases))
        bad = [r for r in rows if not r["identical"]]
        self.assertEqual(bad, [])
        for r in rows:
            self.assertGreater(r["stats"][0], 0, r)  # groupes passés par le noyau mixte
        finite = sum(r["finite"] for r in rows)
        redo = sum(r["stats"][1] for r in rows)
        groups = sum(r["stats"][0] for r in rows)
        print("\nfp32: %d cases, %d finite heights, %d / %d groups redone in double" % (len(rows), finite, redo,
                                                                                         groups))
        self.assertGreater(finite, 100000)

    def test_bull_stays_double(self):
        m = _bumpy_model(40, 40)
        jobs = [(th, xs.tolist(), dy) for th, xs, dy in _jobs()[:3]]
        head, rows = _run([_case("bull", m.v, m.f, jobs, ("bull", 6.0, 1.0))])
        self.assertTrue(rows[0]["identical"], rows[0])
        self.assertEqual(rows[0]["stats"][0], 0)  # jamais le noyau mixte

    def test_broken_mixed_kernel_falls_back_to_double(self):
        m = _bumpy_model(40, 40)
        jobs = [(th, xs.tolist(), dy) for th, xs, dy in _jobs()[:3]]
        head, rows = _run([_case("ball", m.v, m.f, jobs, CUTTERS["ball3"])], "broken")
        self.assertFalse(head["mixed"])
        self.assertTrue(head["error"])
        self.assertTrue(rows[0]["identical"], rows[0])


@unittest.skipUnless(_gpu_available(), "pyopencl (CAM2027_GPU_SITE) or an OpenCL GPU with double precision missing")
class TestFp32MatchesCpu(unittest.TestCase):
    """Tangences et facettes presque verticales par Fraiz (processus GPU, float32 actif) : mêmes hauteurs que le
    CPU (OpenCamLib) à 0,001 mm, mêmes NaN."""

    def test_tangent_cases_against_cpu(self):
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import rotary

        worst = 0.0
        for name in ("flat", "t11", "t11_fine"):
            spec = SPECS[name]
            cutter = rotary.cutter_from_spec(spec)
            R = _radius(spec)
            xs = np.linspace(-8.0 - R, 8.0 + R, 321)
            for case, pts in _tangent_models(R):
                with self.subTest(cutter=name, case=case):
                    m = _model(pts)
                    jobs = [(0.0, xs, 0.0), (1e-7, xs, 0.0)]
                    cpu = [m.heights(th, x, cutter, R + 0.5, dy) for th, x, dy in jobs]
                    with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", CAM2027_GPU_FP32="1"):
                        gpu = runner.rotary_heights(m, jobs, cutter)
                        self.assertIsNotNone(gpu, runner.status())
                    for a, b in zip(cpu, gpu):
                        np.testing.assert_array_equal(np.isnan(a), np.isnan(b))
                        ok = np.isfinite(a)
                        if ok.any():
                            d = float(np.abs(a[ok] - b[ok]).max())
                            worst = max(worst, d)
                            self.assertLessEqual(d, TOL)
        print("\nfp32 tangent cases, worst |GPU - CPU| (mm): %.2e" % worst)

    def test_status_names_the_kernel(self):
        """État du GPU dans Fraiz : `` + float32`` quand le noyau mixte tourne, rien avec ``CAM2027_GPU_FP32=0``."""
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import rotary

        cutter = rotary.cutter_from_spec(("drop", 6.0, 3.0, 50.0))
        m = _bumpy_model(40, 40)
        for flag, suffix in (("1", True), ("0", False)):
            with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", CAM2027_GPU_FP32=flag):
                self.assertIsNotNone(runner.rotary_heights(m, [(0.0, np.linspace(0.0, 60.0, 61), 0.0)], cutter),
                                     runner.status())
                ok, name = runner.status()
                self.assertTrue(ok, name)
                self.assertEqual(name.endswith(" + float32"), suffix, name)

    def test_ball_tangent_cases_against_cpu(self):
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import rotary

        cutter = rotary.cutter_from_spec(("drop", 6.0, 3.0, 50.0))
        R = 3.0
        xs = np.linspace(-11.0, 11.0, 321)
        for case, pts in _tangent_models(R):
            with self.subTest(case=case):
                m = _model(pts)
                cpu = m.heights(0.0, xs, cutter, R + 0.5, 0.0)
                with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", CAM2027_GPU_FP32="1"):
                    gpu = runner.rotary_heights(m, [(0.0, xs, 0.0)], cutter)
                    self.assertIsNotNone(gpu, runner.status())
                np.testing.assert_array_equal(np.isnan(cpu), np.isnan(gpu[0]))
                ok = np.isfinite(cpu)
                if ok.any():
                    self.assertLessEqual(float(np.abs(cpu[ok] - gpu[0][ok]).max()), TOL)


if __name__ == "__main__":
    unittest.main()
