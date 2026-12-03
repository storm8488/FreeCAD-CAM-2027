# SPDX-License-Identifier: LGPL-2.1-or-later
"""Contrôle matière 3 axes sur la carte graphique (``cam2027.gpu.heightmap``) : même carte de hauteur que le CPU
(``sim.ZMap.sweep_arrays``) à 1e-9 mm près pour toutes les formes de fraise, même fermeture par les fraises
(``sim.reachable_heights``, identique au bit près), même rapport du contrôle matière ; repli automatique sur le CPU
sans pyopencl ou quand le processus GPU plante ; ``CAM2027_GPU=0`` : le GPU n'est jamais sollicité.

Les comparaisons sont sautées sans pyopencl (``CAM2027_GPU_SITE``) ou sans carte OpenCL en double précision ; les
tests de repli tournent partout."""

import math
import os
import unittest

from tests.test_gpu_rotary import _Env, _gpu_available

TOL = 1e-9


class _GpuOn(_Env):
    """GPU imposé, sans seuil de taille ; compteur des tâches de carte de hauteur remis à zéro."""

    def __init__(self):
        _Env.__init__(self, CAM2027_GPU="1", CAM2027_GPU_ZMAP_MIN="0")

    def __enter__(self):
        _Env.__enter__(self)
        from cam2027.gpu import runner

        runner._STATE["zmap_tasks"] = 0
        return self


def _naive_hypot():
    """``numpy.hypot`` calculé comme ``sqrt(x*x + y*y)`` (cas de numpy 1.26 sous Windows) : le noyau GPU fait de
    même, ses cartes sont alors identiques au bit près à celles du CPU."""
    import numpy as np

    rng = np.random.RandomState(0)
    x, y = rng.uniform(-60, 60, 200000), rng.uniform(-60, 60, 200000)
    return bool((np.hypot(x, y) == np.sqrt(x * x + y * y)).all())


def _profiles():
    from cam2027.project import sim

    return [sim.ToolProfile("flat", 6.0),
            sim.ToolProfile("ball", 6.0),
            sim.ToolProfile("bull", 6.0, corner_radius=1.0),
            sim.ToolProfile("cone", 6.0, included_angle_deg=90.0),
            sim.ToolProfile("cone", 6.0, tip_diameter=0.4, included_angle_deg=60.0),
            sim.ToolProfile("taperball", 6.0, corner_radius=1.0, included_angle_deg=20.0),
            sim.ToolProfile("taperbull", 6.0, corner_radius=0.5, tip_diameter=1.0, included_angle_deg=30.0)]


def _segments(seed=7, n=900):
    """Segments mêlés : coupes à plat (plusieurs niveaux), pentes, plongées verticales, remontées, points, arcs
    découpés ; quelques-uns hors de la carte."""
    import numpy as np

    rng = np.random.RandomState(seed)
    P0 = np.column_stack([rng.uniform(-5, 65, n), rng.uniform(-5, 55, n), -rng.choice([0.5, 1.0, 2.5], n)])
    P1 = P0 + np.column_stack([rng.uniform(-8, 8, n), rng.uniform(-8, 8, n), np.zeros(n)])
    slope = rng.rand(n) < 0.4
    P1[slope, 2] = P0[slope, 2] - rng.uniform(-1.5, 1.5, slope.sum())
    vert = rng.rand(n) < 0.08
    P1[vert, :2] = P0[vert, :2]
    P1[vert, 2] = P0[vert, 2] - rng.uniform(-3, 3, vert.sum())
    point = rng.rand(n) < 0.02
    P1[point] = P0[point]
    # arc découpé (cordes courtes en pente : hélice)
    t = np.linspace(0, 4 * math.pi, 120)
    hel = np.column_stack([30 + 5 * np.cos(t), 25 + 5 * np.sin(t), -0.2 - 0.1 * t])
    P0 = np.vstack([P0, hel[:-1]])
    P1 = np.vstack([P1, hel[1:]])
    # grille alignée : segment pile sur les centres des colonnes, à la distance exacte du rayon
    P0 = np.vstack([P0, [[10.125, 10.125, -1.0], [10.125, 30.125, -1.0]]])
    P1 = np.vstack([P1, [[40.125, 10.125, -1.0], [10.125, 30.125, -3.0]]])
    return P0, P1


def _sweep(profile, gpu, P0, P1, res=0.25):
    from cam2027.project import sim

    z = sim.ZMap(0, 0, 60, 50, 0.0, res)
    if gpu:
        with _GpuOn():
            z.sweep_arrays(P0.copy(), P1.copy(), profile)
            from cam2027.gpu import runner

            active, why = runner.status()
            used = runner._STATE.get("zmap_tasks", 0)
        return z, active, why, used
    with _Env(CAM2027_GPU="0"):
        z.sweep_arrays(P0.copy(), P1.copy(), profile)
    return z


def _heights(nx=180, ny=140):
    """Pièce en marches avec coins intérieurs serrés et trous (hors pièce : -inf)."""
    import numpy as np

    x = np.arange(nx)[:, None] * 0.2
    y = np.arange(ny)[None, :] * 0.2
    h = 2.0 + 0.5 * np.sin(x / 3.0) * np.cos(y / 2.0) + np.where((x > 10) & (y > 8), 3.0, 0.0)
    h = h + np.where(((x - 25) ** 2 + (y - 18) ** 2) < 4, -2.5, 0.0)
    h = np.where((x < 1.0) | ((x > 30) & (y < 4)), -np.inf, h)
    return h


def dome_check():
    """Contrôle matière d'un dôme (ébauche plate en Z constant + finition boule) : ``(rapport, carte finale)``."""
    import tempfile

    import FreeCAD
    import Part

    from cam2027.project.machine import MachineProfile
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
    step = os.path.join(tempfile.mkdtemp(prefix="gpu-zmap-"), "dome.step")
    plate = Part.makeBox(60, 40, 5)
    dome = Part.makeSphere(25.0, FreeCAD.Vector(30, 20, -15)).common(Part.makeBox(60, 40, 30, FreeCAD.Vector(0, 0, 5)))
    plate.fuse(dome).removeSplitter().exportStep(step)
    lib = starter_library()
    proj = Project.create("Gpu dome", lib, MachineProfile("test", controller="grbl", post_processor="grbl",
                                                          post_processor_args="--no-show-editor --precision=3"))
    try:
        part = proj.import_model(step, label="Dome").objects[0]
        proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        clone = proj.job.Model.Group[0]
        em = lib.search("6 mm flat end mill")[0]
        proj.add_operation("surface3d", "Rough", lib.assemblies_for_tool(em.id)[0].id, em.presets[0].id,
                           base=[(clone, [])], params={"CutPattern": "ZigZag", "StepOver": 40, "SampleInterval": 0.5,
                                                       "StepDown": 3.0, "BoundBox": "BaseBoundBox", "FinalDepth": 5.0})
        ball = lib.search("6 mm ball end mill")[0]
        proj.add_operation("surface3d", "Finish", lib.assemblies_for_tool(ball.id)[0].id, ball.presets[0].id,
                           base=[(clone, [])], params={"CutPattern": "ZigZag", "StepOver": 20, "SampleInterval": 0.5,
                                                       "BoundBox": "BaseBoundBox", "FinalDepth": 5.0})
        rep = proj.material_check(resolution=0.25)
        return rep, proj.last_zmap.top.copy()
    finally:
        proj.close()


@unittest.skipUnless(_gpu_available(), "pyopencl (CAM2027_GPU_SITE) or an OpenCL GPU with double precision missing")
class TestZMapGpu(unittest.TestCase):
    def test_sweep_same_map_every_cutter(self):
        import numpy as np

        P0, P1 = _segments()
        for prof in _profiles():
            cpu = _sweep(prof, False, P0, P1)
            gpu, active, why, used = _sweep(prof, True, P0, P1)
            self.assertTrue(active, why)
            self.assertGreater(used, 0, prof.kind)
            np.testing.assert_array_equal(np.isfinite(cpu.top), np.isfinite(gpu.top))
            diff = float(np.abs(cpu.top - gpu.top).max())
            self.assertLessEqual(diff, TOL, (prof.kind, prof.tip_radius, diff))
            if _naive_hypot():  # numpy.hypot = sqrt(x² + y²) (Windows) : la carte est identique au bit près
                self.assertEqual(int((cpu.top != gpu.top).sum()), 0, (prof.kind, prof.tip_radius, diff))
            self.assertLess(float(cpu.top.min()), -0.4, prof.kind)  # la carte a bien été creusée

    def test_sweep_fine_grid_long_batch(self):
        """Grille fine (0,1 mm) et lot plus long que les paquets du CPU (``PAIR_SEGMENTS``) : même carte."""
        import numpy as np

        from cam2027.project import sim

        P0, P1 = _segments(seed=3, n=1500)
        old = sim.PAIR_SEGMENTS, sim.BALL_LEVEL_SEGMENTS
        sim.PAIR_SEGMENTS, sim.BALL_LEVEL_SEGMENTS = 700, 500
        try:
            for prof in (_profiles()[1], _profiles()[3]):
                cpu = _sweep(prof, False, P0, P1, res=0.1)
                gpu, active, why, _used = _sweep(prof, True, P0, P1, res=0.1)
                self.assertTrue(active, why)
                self.assertLessEqual(float(np.abs(cpu.top - gpu.top).max()), TOL, prof.kind)
        finally:
            sim.PAIR_SEGMENTS, sim.BALL_LEVEL_SEGMENTS = old

    def test_reachable_heights_identical(self):
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import sim

        z = sim.ZMap(0, 0, 36, 28, 10.0, 0.2)
        h = _heights()
        profs = [sim.ToolProfile("ball", 3.0), sim.ToolProfile("flat", 2.0), sim.ToolProfile("cone", 4.0, included_angle_deg=90.0)]
        with _Env(CAM2027_GPU="0"):
            cpu = sim.reachable_heights(z, h, profs)
        with _GpuOn():
            gpu = sim.reachable_heights(z, h, profs)
            self.assertTrue(runner.status()[0], runner.status()[1])
            self.assertGreater(runner._STATE.get("zmap_tasks", 0), 0)
        np.testing.assert_array_equal(cpu, gpu)
        self.assertTrue((cpu > h + 0.01).any())  # des coins hors de portée existent

    def test_model_heights_identical(self):
        """Hauteurs de la pièce (triangles rastérisés, décalages latéraux des parois) : identiques au bit près."""
        import FreeCAD
        import numpy as np
        import Part

        from cam2027.project import sim

        plate = Part.makeBox(60, 40, 5)
        dome = Part.makeSphere(25.0, FreeCAD.Vector(30, 20, -15)).common(Part.makeBox(60, 40, 30, FreeCAD.Vector(0, 0, 5)))
        pocket = Part.makeCylinder(4.0, 10.0, FreeCAD.Vector(8, 8, 1))
        shape = plate.fuse(dome).cut(pocket)
        for res in (0.25, 0.37):
            z = sim.ZMap(-2, -2, 62, 42, 31.0, res)
            with _Env(CAM2027_GPU="0"):
                cpu = sim.model_heights(z, [shape], lateral=sim.WALL_TOLERANCE)
            with _GpuOn():
                gpu = sim.model_heights(z, [shape], lateral=sim.WALL_TOLERANCE)
                from cam2027.gpu import runner

                self.assertTrue(runner.status()[0], runner.status()[1])
                self.assertGreater(runner._STATE.get("zmap_tasks", 0), 0)
            for a, b in zip(cpu, gpu):
                np.testing.assert_array_equal(a, b)
            self.assertTrue(np.isfinite(cpu[0]).any() and np.isinf(cpu[1]).any())

    def test_material_check_same_report(self):
        """Dôme : ébauche plate + finition boule ; même rapport et même carte finale avec et sans GPU."""
        import numpy as np

        with _Env(CAM2027_GPU="0"):
            rep_c, top_c = dome_check()
        with _GpuOn():
            rep_g, top_g = dome_check()
            from cam2027.gpu import runner

            self.assertTrue(runner.status()[0], runner.status()[1])
            self.assertGreater(runner._STATE.get("zmap_tasks", 0), 0)
        self.assertLessEqual(float(np.abs(top_c - top_g).max()), TOL)
        for k in ("gouge_max", "gouge_cells", "leftover_max", "leftover_mean", "removed_volume", "rapid_hits",
                  "simulated"):
            a, b = rep_c.get(k), rep_g.get(k)
            if isinstance(a, float):
                self.assertAlmostEqual(a, b, delta=1e-6, msg=k)
            else:
                self.assertEqual(a, b, k)
        self.assertEqual(rep_c.get("unreachable_left"), rep_g.get("unreachable_left"))


class TestZMapGpuFallback(unittest.TestCase):
    """Sans GPU utilisable : la carte du CPU, le GPU coupé pour la session avec une raison."""

    def _falls_back(self, **env):
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import sim

        P0, P1 = _segments(n=200)
        prof = sim.ToolProfile("ball", 6.0)
        cpu = _sweep(prof, False, P0, P1)
        with _Env(CAM2027_GPU="1", CAM2027_GPU_ZMAP_MIN="0", **env):
            z = sim.ZMap(0, 0, 60, 50, 0.0, 0.25)
            z.sweep_arrays(P0.copy(), P1.copy(), prof)
            active, why = runner.status()
            self.assertFalse(active)
            self.assertTrue(why)
            self.assertIsNone(runner._STATE["proc"])
            np.testing.assert_array_equal(cpu.top, z.top)
            h = _heights(60, 50)
            zz = sim.ZMap(0, 0, 12, 10, 10.0, 0.2)
            with _Env(CAM2027_GPU="0"):
                ref = sim.reachable_heights(zz, h, [prof])
            np.testing.assert_array_equal(ref, sim.reachable_heights(zz, h, [prof]))

    def test_missing_pyopencl(self):
        self._falls_back(CAM2027_GPU_SITE=os.path.join(os.path.dirname(__file__), "no-such-dir"))

    def test_process_crash_at_start(self):
        self._falls_back(CAM2027_GPU_TEST_CRASH="start")

    def test_process_crash_during_task(self):
        self._falls_back(CAM2027_GPU_TEST_CRASH="task")

    def test_off_never_asks_the_gpu(self):
        """``CAM2027_GPU=0`` : aucun processus GPU, aucune requête, carte du CPU."""
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import sim

        calls = []
        real = runner._ensure

        def spy(*a, **k):
            calls.append(1)
            return real(*a, **k)

        runner._ensure = spy
        try:
            with _Env(CAM2027_GPU="0", CAM2027_GPU_ZMAP_MIN="0"):
                P0, P1 = _segments(n=100)
                z = sim.ZMap(0, 0, 60, 50, 0.0, 0.25)
                z.sweep_arrays(P0, P1, sim.ToolProfile("cone", 6.0, included_angle_deg=90.0))
                sim.reachable_heights(sim.ZMap(0, 0, 12, 10, 10.0, 0.2), _heights(60, 50), [sim.ToolProfile("ball", 2.0)])
                self.assertFalse(np.isnan(z.top).any())
        finally:
            runner._ensure = real
        self.assertEqual(calls, [])

    def test_small_work_stays_on_cpu(self):
        """Sous le seuil (``CAM2027_GPU_ZMAP_MIN``) : CPU, sans démarrer le processus GPU."""
        from cam2027.gpu import runner
        from cam2027.project import sim

        calls = []
        real = runner._ensure
        runner._ensure = lambda *a, **k: calls.append(1)
        try:
            with _Env(CAM2027_GPU="1", CAM2027_GPU_ZMAP_MIN="1000000000"):
                P0, P1 = _segments(n=50)
                sim.ZMap(0, 0, 60, 50, 0.0, 0.25).sweep_arrays(P0, P1, sim.ToolProfile("ball", 6.0))
        finally:
            runner._ensure = real
        self.assertEqual(calls, [])

    def test_small_work_on_gpu_once_the_process_runs(self):
        """Processus GPU déjà démarré (finition rotative, démarrage anticipé, calcul d'avant) : même un petit calcul
        de carte de hauteur passe sur la carte (mesuré : 1 mm 0,76 -> 0,62 s, 0,5 mm 1,27 -> 0,76 s) ; processus
        arrêté : le seuil reste (démarrage 1 à 2 s)."""
        from cam2027.gpu import runner

        class Running(object):
            def poll(self):
                return None

        old = runner._STATE["proc"]
        try:
            with _Env(CAM2027_GPU="1", CAM2027_GPU_ZMAP_MIN=None):
                runner._STATE["proc"] = None
                self.assertFalse(runner.heightmap_wanted(10))
                runner._STATE["proc"] = Running()
                try:
                    self.assertTrue(runner.heightmap_wanted(10))
                finally:
                    runner._STATE["proc"] = None  # faux processus : rien à arrêter à la sortie
            with _Env(CAM2027_GPU="0"):
                self.assertFalse(runner.heightmap_wanted(10))
        finally:
            runner._STATE["proc"] = old


if __name__ == "__main__":
    unittest.main()
