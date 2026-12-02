# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, F6 : maillage importé allégé pour le calcul des parcours 4 axes et rotatifs, à écart garanti de la
surface d'origine (0,02 mm par défaut, réglable dans l'opération) ; estimation du temps de calcul."""

import math
import unittest

import FreeCAD

from tests.test_rotary_speed import _mesh_project


def _fine_sphere(radius=10.0, deflection=0.004):
    """Sphère finement triangulée ``(sommets, triangles)``."""
    import numpy as np
    import Part

    pts, facets = Part.makeSphere(radius).tessellate(deflection)
    return (np.array([(p.x, p.y, p.z) for p in pts], dtype=float),
            np.asarray(facets, dtype=np.int64).reshape(-1, 3))


def _samples(v, f, n, seed=1):
    """``n`` points tirés au hasard sur chaque triangle."""
    import numpy as np

    rng = np.random.default_rng(seed)
    w = rng.dirichlet((1.0, 1.0, 1.0), size=(len(f), n))
    return np.einsum("tsj,tjk->tsk", w, v[f]).reshape(-1, 3)


class TestMeshReduction(unittest.TestCase):
    def test_reduced_mesh_stays_within_tolerance(self):
        """Moins de la moitié des triangles ; tout point de la surface d'origine (sommets, centres et points tirés
        au hasard) est à moins de la tolérance de la surface allégée, et inversement."""
        from cam2027.project import meshlod

        v, f = _fine_sphere()
        tol = 0.02
        vo, fo, info = meshlod.reduce(v, f, tol)
        self.assertGreater(len(f), 20000)
        self.assertLess(len(fo), len(f) / 2)
        self.assertEqual(info["after"], len(fo))
        self.assertLessEqual(info["gouge"], tol)
        self.assertLessEqual(info["excess"], tol)
        # mesure indépendante, plus de candidats : jamais sous la vraie distance
        g = meshlod.distance_to(_samples(v, f, 3), vo, fo, k=32)
        self.assertLessEqual(float(g.max()), tol + 1e-3)
        e = meshlod.distance_to(_samples(vo, fo, 6, seed=2), v, f, k=32)
        self.assertLessEqual(float(e.max()), tol + 1e-3)

    def test_point_triangle_distance(self):
        """Distance exacte point-triangle dans les 7 régions (sommets, côtés, intérieur)."""
        import numpy as np
        from cam2027.project import meshlod

        a, b, c = np.array([0.0, 0, 0]), np.array([4.0, 0, 0]), np.array([0.0, 3, 0])
        cases = [((1, 1, 2), 2.0), ((-1, -1, 0), math.sqrt(2)), ((5, 0, 0), 1.0), ((0, 4, 1), math.sqrt(2)),
                 ((2, -1, 0), 1.0), ((-2, 1, 0), 2.0), ((4, 3, 0), 12.0 / 5.0)]
        p = np.array([q for q, _d in cases], dtype=float)
        n = len(p)
        d = meshlod.point_triangle_distance(p, np.tile(a, (n, 1)), np.tile(b, (n, 1)), np.tile(c, (n, 1)))
        for got, (_q, want) in zip(d, cases):
            self.assertAlmostEqual(float(got), want, places=9)

    def test_small_mesh_and_zero_tolerance_untouched(self):
        """Petit maillage, ou tolérance nulle : triangles rendus tels quels, sans calcul."""
        from cam2027.project import meshlod

        v, f = _fine_sphere(deflection=0.05)
        self.assertLess(len(f), meshlod.MIN_TRIANGLES)
        vo, fo, info = meshlod.for_toolpath(v, f, 0.02)
        self.assertIsNone(info)
        self.assertEqual(len(fo), len(f))
        big_v, big_f = _fine_sphere()
        vo, fo, info = meshlod.for_toolpath(big_v, big_f, 0.0)
        self.assertIsNone(info)
        self.assertEqual(len(fo), len(big_f))

    def test_same_mesh_reduced_once(self):
        """Même maillage, même tolérance : allégé une fois (mémoire), pas à chaque calcul."""
        from cam2027.project import meshlod

        v, f = _fine_sphere()
        calls = []
        real = meshlod.reduce
        meshlod.reduce = lambda *a, **k: calls.append(1) or real(*a, **k)
        meshlod._CACHE.clear()
        try:
            first = meshlod.for_toolpath(v, f, 0.02)
            second = meshlod.for_toolpath(v.copy(), f.copy(), 0.02)
        finally:
            meshlod.reduce = real
        self.assertEqual(len(calls), 1)
        self.assertIs(first, second)


class TestRotaryUsesReducedMesh(unittest.TestCase):
    def test_operation_defaults_and_model(self):
        """Ébauche, finition, reprise 4 axes et finition 3D rotative : tolérance 0,02 mm par défaut ; le modèle
        rotatif d'un maillage importé est allégé, ses hauteurs restent à la tolérance de celles du maillage entier
        (plus l'effet de la pente : écart mesuré le long du rayon)."""
        import numpy as np
        from cam2027.project import meshlod, rotary

        for kind in ("rotary3d", "rotary4_rough", "rotary4_finish", "rotary4_rest"):
            self.assertEqual(rotary.defaults(kind)["mesh_tol"], 0.02)
        proj, surf, mesh, kind = _mesh_project("F6 mesh")
        self.addCleanup(proj.close)
        if kind != "surface":
            self.skipTest("FreeCAD sans surface de maillage")
        shapes = [o.Shape for o in proj.job.Model.Group]
        old = meshlod.MIN_TRIANGLES
        meshlod.MIN_TRIANGLES = 1000
        meshlod._CACHE.clear()
        try:
            full = rotary.RotaryModel(shapes, (0.0, 0.0))
            light = rotary.RotaryModel(shapes, (0.0, 0.0), mesh_tol=0.02)
        finally:
            meshlod.MIN_TRIANGLES = old
        self.assertIsNone(full.mesh_info)
        self.assertEqual(len(full.f), mesh.Mesh.CountFacets)
        self.assertLess(len(light.f), len(full.f))
        self.assertEqual(light.mesh_info["before"], len(full.f))
        self.assertAlmostEqual(light.r_max, full.r_max, delta=0.02)
        flat = proj.library.search("6 mm flat end mill")[0]
        spec, tool_r = rotary.cutter_spec(flat)
        cutter = rotary.cutter_from_spec(spec)
        xs = np.linspace(full.x_min, full.x_max, 161)
        for k in range(8):
            za = full.heights(2 * math.pi * k / 8, xs, cutter, tool_r + 0.5)
            zb = light.heights(2 * math.pi * k / 8, xs, cutter, tool_r + 0.5)
            ok = np.isfinite(za) & np.isfinite(zb)
            self.assertTrue(np.array_equal(np.isfinite(za), np.isfinite(zb)))
            self.assertLess(float(np.abs(za[ok] - zb[ok]).max()), 0.03)

    def test_compute_passes_the_operation_tolerance(self):
        """Le calcul 4 axes donne au modèle la tolérance de l'opération (0 : maillage entier)."""
        from cam2027.project import rotary

        seen = []
        real = rotary.RotaryModel

        class Spy(real):
            def __init__(self, *a, **k):
                seen.append(k.get("mesh_tol"))
                real.__init__(self, *a, **k)

        from tests.test_v4_v1 import _project

        proj, lib = _project("F6 tol")
        self.addCleanup(proj.close)
        flat = lib.search("6 mm flat end mill")[0]
        rotary.RotaryModel = Spy
        rotary._MEMO.clear()
        try:
            params = dict(rotary.defaults("rotary4_rough"), stepover=4.0, sample=2.0, step_down=8.0, mesh_tol=0.05)
            rotary.add_operation(proj, "rotary4_rough", "Rough", lib.assemblies_for_tool(flat.id)[0].id,
                                 flat.presets[0].id, params=params)
        finally:
            rotary.RotaryModel = real
        self.assertIn(0.05, seen)


class TestThreeAxisUsesReducedMesh(unittest.TestCase):
    def test_scallop_and_ocl_surfaces(self):
        """Finitions 3 axes (OpenCamLib) : la surface d'un gros maillage importé est allégée aussi, les autres
        formes triangulées comme avant."""
        import Part
        from cam2027.project import meshlod, scallop

        proj, surf, mesh, kind = _mesh_project("F6 3 axes")
        self.addCleanup(proj.close)
        if kind != "surface":
            self.skipTest("FreeCAD sans surface de maillage")
        whole = scallop.triangles([surf.Shape], 0.005)
        self.assertEqual(len(whole), mesh.Mesh.CountFacets)
        old = meshlod.MIN_TRIANGLES
        meshlod.MIN_TRIANGLES = 1000
        meshlod._CACHE.clear()
        try:
            light = scallop.triangles([surf.Shape], 0.005)
            box = Part.makeBox(5, 5, 5)
            self.assertIsNone(meshlod.toolpath_mesh(box))
            self.assertEqual(len(scallop.triangles([box], 0.005)), 12)
        finally:
            meshlod.MIN_TRIANGLES = old
        self.assertLess(len(light), len(whole))


class TestComputationEstimate(unittest.TestCase):
    def test_estimate_before_launch(self):
        """Durée estimée avant le calcul : positive, plus courte avec le maillage allégé, plus longue avec un pas
        plus fin ; rien pour les opérations enroulées (dessin)."""
        from cam2027.project import meshlod, rotary

        proj, surf, mesh, kind = _mesh_project("F6 estimate")
        self.addCleanup(proj.close)
        if kind != "surface":
            self.skipTest("FreeCAD sans surface de maillage")
        flat = proj.library.search("6 mm flat end mill")[0]
        total, meshed, length = rotary._model_triangles(proj)
        self.assertEqual(meshed, mesh.Mesh.CountFacets)
        self.assertAlmostEqual(length, surf.Shape.BoundBox.XLength, places=6)
        old = meshlod.MIN_TRIANGLES
        meshlod.MIN_TRIANGLES = 1000
        try:
            light = rotary.estimate_seconds(proj, "rotary4_rough", {"mesh_tol": 0.02}, flat)
            whole = rotary.estimate_seconds(proj, "rotary4_rough", {"mesh_tol": 0.0}, flat)
            fine = rotary.estimate_seconds(proj, "rotary4_rough", {"mesh_tol": 0.0, "stepover": 0.5}, flat)
        finally:
            meshlod.MIN_TRIANGLES = old
        self.assertGreater(light, 0.0)
        self.assertLess(light - meshed * rotary.EST_REDUCE_PER_TRI, whole)
        self.assertGreater(fine, whole * 2.5)
        self.assertIsNone(rotary.estimate_seconds(proj, "wrap_pocket", {}, flat))


if __name__ == "__main__":
    unittest.main()
