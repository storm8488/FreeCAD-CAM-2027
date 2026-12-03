# SPDX-License-Identifier: LGPL-2.1-or-later
"""Contrôle matière 4 axes sur la carte graphique (``cam2027.gpu.rotary_cells``) : mêmes cartes de rayon que le
CPU (``r``, ``deep``, pièce entamée, creux) à 1e-9 mm près, mêmes rapides dans la matière, même rapport sur un
vrai parcours (ébauche + finition 4 axes du champignon) ; repli CPU sans pyopencl, quand le processus GPU plante
ou ne répond plus ; ``CAM2027_GPU=0`` : la carte n'est jamais appelée.

Les comparaisons sont sautées sans pyopencl (``CAM2027_GPU_SITE``) ou sans carte OpenCL en double précision ; les
tests de repli tournent partout."""

import math
import os
import time
import unittest

from tests.test_gpu_rotary import _Env, _gpu_available

TOL = 1e-9
MAPS = ("r", "deep", "deep_part", "under", "under_lo", "under_hi", "holes_a", "holes_b", "deep_inner",
        "under_inner", "under_inner_lo", "under_inner_hi",
        # N7 : morceaux enlevés côté plancher / côté dessus, une enveloppe chacun (``RadialStock._note_under``)
        "under_low_lo", "under_low_hi", "under_high_lo", "under_high_hi", "under_inner_low_lo",
        "under_inner_low_hi", "under_inner_high_lo", "under_inner_high_hi")


def _profiles():
    from cam2027.project import sim

    return {"flat": sim.ToolProfile("flat", 6.0), "ball": sim.ToolProfile("ball", 6.0),
            "bull": sim.ToolProfile("bull", 6.0, corner_radius=1.0),
            "cone": sim.ToolProfile("cone", 6.0, tip_diameter=0.2, included_angle_deg=60.0),
            "taperball": sim.ToolProfile("taperball", 4.0, corner_radius=0.5, included_angle_deg=10.0),
            "taperbull": sim.ToolProfile("taperbull", 6.0, corner_radius=0.5, tip_diameter=1.0,
                                         included_angle_deg=20.0)}


def _stock(part=True):
    """Brut R12 sur X 0..30, pièce bosselée (plancher sur une bande, un intervalle plein plus bas ailleurs)."""
    import numpy as np

    from cam2027.project import sim_rotary

    st = sim_rotary.RadialStock(0.0, 30.0, 12.0, res=0.4)
    if part:
        X, T = np.meshgrid(st.xs, st.ts, indexing="ij")
        top = 8.0 + 1.5 * np.sin(X / 3.0) * np.cos(2 * T)
        floor = np.where((X > 10.0) & (X < 18.0), 4.0, np.nan)
        inner_hi = np.where((X > 20.0) & (np.cos(T) > 0.3), 3.0, np.nan)
        inner_lo = np.where(np.isfinite(inner_hi), 1.0, np.nan)
        st.set_part(top, floor, (inner_lo[None], inner_hi[None]))
    return st


def _states(seed=1):
    """Ébauche enroulée (A tourne, X avance, descend par passes), reprises décalées en Y (pointe sous l'axe : flanc
    pris de côté), passes indexées en X, quelques rapides qui plongent dans la matière."""
    import numpy as np

    rng = np.random.default_rng(seed)
    out = [(True, (-5.0, 0.0, 20.0, 0.0))]
    for h in (10.5, 9.0, 7.5):
        for k in range(6):
            x = 2.0 + 5.0 * k
            out.append((False, (x, 0.0, h, 0.2 * k)))
            out.append((False, (x + 2.5, 0.0, h, 0.2 * k + 2.0 * math.pi)))
    for dy, h in ((8.0, -3.0), (-9.0, -6.0), (11.0, 1.0)):
        out.append((True, (0.0, dy, 20.0, 1.0)))
        out.append((False, (0.0, dy, h, 1.0)))
        out.append((False, (30.0, dy, h, 1.0 + 0.3)))
    for phi in (0.5, 2.5, 4.5):
        out.append((True, (2.0, 0.0, 20.0, phi)))
        for x in np.linspace(2.0, 28.0, 6):
            out.append((False, (float(x), float(rng.uniform(-2.0, 2.0)), float(rng.uniform(6.0, 9.0)), phi)))
    out.append((True, (15.0, 0.0, 20.0, 3.0)))
    out.append((True, (15.0, 0.0, 5.0, 3.0)))  # rapide dans la matière
    out.append((True, (25.0, 0.0, 6.0, 3.5)))
    return out


def _sweep(profile, gpu, part=True, states=None):
    from cam2027.gpu import runner

    st = _stock(part)
    calls = []
    real = runner.cells_fetch

    def spy(*a, **k):
        res = real(*a, **k)
        calls.append(res is not None)
        return res

    runner.cells_fetch = spy
    try:
        env = dict(CAM2027_GPU="1" if gpu else "0", CAM2027_GPU_CELLS_MIN="0")
        with _Env(**env):
            hits = st.sweep_states(states or _states(), profile, 0.02)
    finally:
        runner.cells_fetch = real
    return st, hits, calls


def _same_maps(case, a, b, what):
    import numpy as np

    for name in MAPS:
        u, v = getattr(a, name, None), getattr(b, name, None)
        if u is None or v is None:
            case.assertIs(u, v, "%s %s" % (what, name))
            continue
        u, v = np.asarray(u), np.asarray(v)
        case.assertEqual(u.shape, v.shape, "%s %s" % (what, name))
        fu, fv = np.isfinite(u), np.isfinite(v)
        case.assertTrue((fu == fv).all(), "%s %s: finite cells differ" % (what, name))
        case.assertTrue((u[~fu] == v[~fv]).all() or (np.isnan(u[~fu]) == np.isnan(v[~fv])).all(), "%s %s" % (what, name))
        if fu.any():
            err = float(np.abs(u[fu] - v[fu]).max())
            case.assertLessEqual(err, TOL, "%s %s: %.3g mm" % (what, name, err))
    for name in ("rapid_hits", "buried_hits"):
        case.assertEqual(getattr(a, name), getattr(b, name), "%s %s" % (what, name))


class TestGpuCheckFallback(unittest.TestCase):
    """Repli CPU : résultat identique à ``CAM2027_GPU=0`` quand la carte n'est pas utilisable."""

    def _same_as_cpu(self, **env):
        from cam2027.gpu import runner

        prof = _profiles()["ball"]
        cpu, hits_c, calls_c = _sweep(prof, gpu=False)
        self.assertEqual(calls_c, [])  # GPU coupé : jamais demandé
        real = runner.cells_wanted
        asked = []

        def spy(*a, **k):
            res = real(*a, **k)
            asked.append(res)
            return res

        st = _stock()
        runner.cells_wanted = spy
        try:
            with _Env(CAM2027_GPU="1", CAM2027_GPU_CELLS_MIN="0", **env):
                t0 = time.time()
                hits = st.sweep_states(_states(), prof, 0.02)
                took = time.time() - t0
                why = runner._STATE["disabled"]
        finally:
            runner.cells_wanted = real
        self.assertTrue(asked and asked[0], asked)  # demandé, puis rendu au CPU
        self.assertTrue(why)
        self.assertEqual(hits, hits_c)
        _same_maps(self, cpu, st, "fallback %r" % (env,))
        return took, why

    def test_gpu_off_never_asks_the_card(self):
        from cam2027.gpu import runner

        with _Env(CAM2027_GPU="0", CAM2027_GPU_CELLS_MIN="0"):
            self.assertFalse(runner.cells_wanted((None,) * 8 + (__import__("numpy").ones(3),)))
        with _Env(CAM2027_GPU="1", CAM2027_GPU_CELLS_MIN="0"):
            self.assertTrue(runner.cells_wanted((None,) * 8 + (__import__("numpy").ones(3),)))
        with _Env(CAM2027_GPU="1", CAM2027_GPU_CELLS_MIN="10"):  # tranche trop petite : CPU
            self.assertFalse(runner.cells_wanted((None,) * 8 + (__import__("numpy").ones(3),)))

    def test_missing_pyopencl(self):
        import tempfile

        _took, why = self._same_as_cpu(CAM2027_GPU_SITE=tempfile.mkdtemp(prefix="cam2027-nocl-"))
        self.assertIn("pyopencl", why)

    def test_process_crash_during_task(self):
        if not _gpu_available():
            self.skipTest("no pyopencl / OpenCL GPU")
        _took, why = self._same_as_cpu(CAM2027_GPU_TEST_CRASH="task")
        self.assertIn("stopped", why)

    def test_process_hang_times_out(self):
        if not _gpu_available():
            self.skipTest("no pyopencl / OpenCL GPU")
        took, why = self._same_as_cpu(CAM2027_GPU_TEST_HANG="task", CAM2027_GPU_STALL_S="4")
        self.assertIn("no answer", why)
        self.assertLess(took, 60.0)

    def test_broken_task_file(self):
        if not _gpu_available():
            self.skipTest("no pyopencl / OpenCL GPU")
        _took, why = self._same_as_cpu(CAM2027_GPU_TEST_CORRUPT="cells")
        self.assertTrue(why)

    def test_kernel_constants_checked(self):
        """Échantillons / dichotomies changés côté CPU : le noyau (constantes figées) n'est pas utilisé."""
        from cam2027.gpu import runner
        from cam2027.project import sim_rotary

        old = sim_rotary.BISECT
        sim_rotary.BISECT = 20
        try:
            with _Env(CAM2027_GPU="1", CAM2027_GPU_CELLS_MIN="0"):
                st = _stock()
                win = st._windows(*(__import__("numpy").array([v]) for v in (15.0, 0.0, 7.0, 0.0)),
                                  _profiles()["ball"])
                self.assertFalse(runner.cells_wanted(win))
            sim_rotary.BISECT = old
            with _Env(CAM2027_GPU="1", CAM2027_GPU_CELLS_MIN="0"):
                self.assertTrue(runner.cells_wanted(win))
        finally:
            sim_rotary.BISECT = old


class TestGpuCheckMaps(unittest.TestCase):
    """Cartes du GPU = cartes du CPU, pour chaque fraise, avec et sans pièce donnée."""

    @classmethod
    def setUpClass(cls):
        if not _gpu_available():
            raise unittest.SkipTest("no pyopencl / OpenCL GPU")

    def _compare(self, name, part=True, states=None):
        prof = _profiles()[name]
        cpu, hits_c, _c = _sweep(prof, gpu=False, part=part, states=states)
        gpu, hits_g, calls = _sweep(prof, gpu=True, part=part, states=states)
        self.assertTrue(calls and all(calls), "GPU not used: %r" % calls)
        self.assertEqual(hits_c, hits_g)
        _same_maps(self, cpu, gpu, name)
        self.assertLess(float(cpu.r.min()), 11.0)  # le balayage a bien coupé
        return cpu, gpu

    def test_flat(self):
        self._compare("flat")

    def test_ball(self):
        cpu, _g = self._compare("ball")
        self.assertGreater(cpu.rapid_hits + cpu.buried_hits, 0)  # le rapide plongeant est vu

    def test_bull(self):
        self._compare("bull")

    def test_cone(self):
        self._compare("cone")

    def test_taperball(self):
        self._compare("taperball")

    def test_taperbull(self):
        self._compare("taperbull")

    def test_without_part(self):
        self._compare("ball", part=False)
        self._compare("taperball", part=False)

    def test_several_chunks_and_waves(self):
        """Tranches et vagues multiples (petits paquets) : la carte relit la surface du moment à chaque vague."""
        from cam2027.project import sim_rotary

        old = sim_rotary.CHUNK, sim_rotary.BATCH
        sim_rotary.CHUNK, sim_rotary.BATCH = 700, 3000
        try:
            for name in ("flat", "ball", "taperbull"):
                self._compare(name)
        finally:
            sim_rotary.CHUNK, sim_rotary.BATCH = old


class TestGpuCheckRealPath(unittest.TestCase):
    """Vrai parcours : ébauche (plate) + finition 4 axes (boule) du champignon, contrôle matière complet."""

    @classmethod
    def setUpClass(cls):
        if not _gpu_available():
            raise unittest.SkipTest("no pyopencl / OpenCL GPU")

    def test_mushroom_report_identical(self):
        from cam2027.gpu import runner
        from cam2027.project import rotary
        from tests.test_v4_v1 import _project

        proj, lib = _project("GPU check")
        self.addCleanup(proj.close)
        flat = lib.search("6 mm flat end mill")[0]
        ball = lib.search("6 mm ball end mill")[0]
        rough, _r = rotary.add_operation(proj, "rotary4_rough", "Rough", lib.assemblies_for_tool(flat.id)[0].id,
                                         flat.presets[0].id, params={"stepover": 2.0, "sample": 0.5,
                                                                     "step_down": 3.0, "leave": 0.5})
        rotary.add_operation(proj, "rotary4_finish", "Finish", lib.assemblies_for_tool(ball.id)[0].id,
                             ball.presets[0].id, params={"stepover": 1.0, "sample": 0.5, "from_rough": rough.Name})
        with _Env(CAM2027_GPU="0"):
            rep_c = proj.material_check()
            cpu = proj.last_rotary
        real = runner.cells_fetch
        calls = []

        def spy(*a, **k):
            res = real(*a, **k)
            calls.append(res is not None)
            return res

        runner.cells_fetch = spy
        try:
            with _Env(CAM2027_GPU="1", CAM2027_GPU_CELLS_MIN="0"):
                rep_g = proj.material_check()
                gpu = proj.last_rotary
        finally:
            runner.cells_fetch = real
        self.assertTrue(calls and all(calls), calls)
        _same_maps(self, cpu, gpu, "mushroom")
        for key in ("rapid_hits", "buried_rapid_hits", "gouge_cells", "simulated", "skipped", "approximations"):
            self.assertEqual(rep_c.get(key), rep_g.get(key), key)
        for key in ("gouge_max", "removed_volume", "leftover_max"):
            if rep_c.get(key) is not None:
                self.assertAlmostEqual(rep_c[key], rep_g[key], delta=1e-6, msg=key)


def _spied(gpu, run):
    """``run()`` avec la carte graphique forcée (``gpu``, toute tranche) ou coupée ; rend (résultat, appels)."""
    from cam2027.gpu import runner

    calls = []
    real = runner.cells_fetch

    def spy(*a, **k):
        res = real(*a, **k)
        calls.append(res is not None)
        return res

    runner.cells_fetch = spy
    try:
        with _Env(CAM2027_GPU="1" if gpu else "0", CAM2027_GPU_CELLS_MIN="0"):
            return run(), calls
    finally:
        runner.cells_fetch = real


class TestGpuCheckN7(unittest.TestCase):
    """Corrections de la nuit 7 (``tests/test_n7_gouge.py``) avec la carte graphique : morceaux enlevés côté
    plancher / côté dessus mesurés à part, queue et porte-outil le long du parcours : même résultat que le CPU."""

    @classmethod
    def setUpClass(cls):
        if not _gpu_available():
            raise unittest.SkipTest("no pyopencl / OpenCL GPU")

    def test_gouge_envelope_pieces_same_as_cpu(self):
        from unittest.mock import patch

        from cam2027.project import sim_rotary
        from tests.test_n7_gouge import TestGougeEnvelope

        case = TestGougeEnvelope()
        real = sim_rotary.RadialStock.compare
        for first in (10.2, 10.8):  # morceau parti du plancher / morceau près du plancher
            stocks = []

            def keep(st, *a, **k):
                stocks.append(st)
                return real(st, *a, **k)

            def run(first=first):
                with patch.object(sim_rotary.RadialStock, "compare", keep):
                    return case._measured(first)

            rep_c, _c = _spied(False, run)
            rep_g, calls = _spied(True, run)
            self.assertTrue(calls and all(calls), "GPU not used: %r" % calls)
            _same_maps(self, stocks[0], stocks[1], "envelope %g" % first)
            self.assertEqual(rep_g["gouge_max"], 0.0, rep_g)
            self.assertEqual(rep_c.get("gouge_cells"), rep_g.get("gouge_cells"))

    def _program_same_as_cpu(self, kind, lines, flute, stickout):
        from unittest.mock import patch

        from cam2027.project import sim_rotary
        from tests.test_n6_post4 import operation, project
        from tests.test_n7_gouge import _program

        out = []
        for gpu in (False, True):
            proj, _source = project()
            self.addCleanup(proj.close)
            op = operation(proj, kind)
            _program(proj, op, lines, flute=flute, stickout=stickout)

            def run(proj=proj):
                with patch.object(proj, "compute"):
                    return sim_rotary.material_check(proj, resolution=1.)

            rep, calls = _spied(gpu, run)
            if gpu:
                self.assertTrue(calls and all(calls), "GPU not used: %r" % calls)
            out.append((rep, proj.last_rotary))
        (rep_c, cpu), (rep_g, gpu) = out
        _same_maps(self, cpu, gpu, kind)
        self.assertEqual(rep_c["collisions"], rep_g["collisions"])
        for key in ("gouge_max", "gouge_cells", "leftover_max"):
            self.assertEqual(rep_c.get(key), rep_g.get(key), key)
        return rep_g

    def test_shank_rubbing_along_the_path_same_as_cpu(self):
        rep = self._program_same_as_cpu("rotary4_finish", ["G0 X6 Y0 A0", "G1 Z9.5 F120", "G1 A90", "G0 Z60",
                                                           "G0 X-6 A180", "G1 Z3", "G1 A200"], 4., 30.)
        self.assertEqual(rep["collisions"]["flute_length"], "warning")

    def test_holder_along_the_path_same_as_cpu(self):
        rep = self._program_same_as_cpu("rotary4_finish", ["G0 X6 Y0 A0", "G1 Z9.8 F120", "G1 A90", "G0 Z60",
                                                           "G0 X-6 A180", "G1 Z3", "G1 A200"], 4., 5.)
        self.assertEqual(rep["collisions"]["holder"], "collision")

    def test_shank_through_material_removed_under_the_surface_same_as_cpu(self):
        rep = self._program_same_as_cpu("rotary4_rough", ["G0 X-10 Y0 A0", "G1 Z3.5 F120", "G0 Z60", "G0 Z12",
                                                          "G1 Z1"], 7., 30.)
        self.assertEqual(rep["collisions"]["flute_length"], "ok")


if __name__ == "__main__":
    unittest.main()
