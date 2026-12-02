# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, FZ3 : pauses du fil de l'interface autour de l'« Ébauche 4 axes » de la carpe koï (Astra C007).

Mesuré (``tests/gui_n6_fz3_freeze.py``, minuterie de 10 ms et piles ``faulthandler``) : la boîte englobante de la
surface importée (1,15 M faces) recalculée par OpenCascade à chaque ``Shape.BoundBox`` (1,4 s), dans l'estimation
du dialogue (à chaque réglage), au lancement du calcul et dans les profondeurs de FreeCAD (``modelBoundBox``) ;
``mesh.Topology`` lu en listes Python (~1 s) pour la pièce du calcul et son empreinte.

Correctifs : boîte gardée pour la même forme (``wrap.shape_bound_box``, aussi pour ``ObjectJob.modelBoundBox``) ;
sommets et triangles par le PLY binaire (``modelplace.mesh_arrays``) dans ``sim._mesh_source``."""

import unittest

import FreeCAD

from tests.test_rotary_speed import _mesh_project


def _same_box(test, a, b):
    for k in ("XMin", "YMin", "ZMin", "XMax", "YMax", "ZMax"):
        test.assertAlmostEqual(getattr(a, k), getattr(b, k), places=9)


class TestShapeBoundBox(unittest.TestCase):
    def test_box_kept_for_the_same_shape(self):
        """Même boîte que ``Shape.BoundBox`` ; gardée pour la même forme ; une copie (la modifier ne change pas la
        mémoire) ; recalculée quand la forme bouge (placement) ou change."""
        import Part

        from cam2027.project import wrap

        doc = FreeCAD.newDocument("FZ3BoundBox")
        self.addCleanup(FreeCAD.closeDocument, doc.Name)
        box = doc.addObject("Part::Feature", "Box")
        box.Shape = Part.makeBox(10, 20, 30)
        bb = wrap.shape_bound_box(box)
        _same_box(self, bb, box.Shape.BoundBox)
        held = wrap._BB_MEMO[(doc.Uid, box.Name)]
        bb.add(FreeCAD.Vector(500, 500, 500))  # copie : la mémoire ne change pas
        again = wrap.shape_bound_box(box)
        self.assertIs(wrap._BB_MEMO[(doc.Uid, box.Name)], held)  # rien de recalculé
        self.assertAlmostEqual(again.XMax, 10.0)
        box.Placement = FreeCAD.Placement(FreeCAD.Vector(100, 0, 0), FreeCAD.Rotation())
        moved = wrap.shape_bound_box(box)
        self.assertAlmostEqual(moved.XMin, 100.0, places=6)
        box.Shape = Part.makeBox(1, 2, 3)  # autre forme
        _same_box(self, wrap.shape_bound_box(box), box.Shape.BoundBox)

    def test_job_model_box_from_the_memo(self):
        """``ObjectJob.modelBoundBox`` (profondeurs des opérations de FreeCAD) : même boîte que FreeCAD
        (``PathStock.shapeBoundBox``), lue par ``shape_bound_box`` (surface importée : 1,4 s chaque fois avant)."""
        import Path.Main.Stock as PathStock

        from cam2027.project import wrap

        proj, surf, _mesh, kind = _mesh_project("FZ3 job box")
        self.addCleanup(proj.close)
        wrap.allow_job_without_model()
        job = proj.job
        ref = PathStock.shapeBoundBox(job.Model.Group)
        real, seen = wrap.shape_bound_box, []
        wrap.shape_bound_box = lambda obj: seen.append(obj.Name) or real(obj)
        try:
            got = job.Proxy.modelBoundBox(job)
        finally:
            wrap.shape_bound_box = real
        _same_box(self, got, ref)
        self.assertEqual(seen, [o.Name for o in job.Model.Group])

    def test_estimate_never_computes_the_surface_box(self):
        """L'estimation du dialogue (appelée à chaque réglage) ne calcule jamais la boîte de la surface d'une pièce
        maillage (boîte du maillage, patch F9) : ni ``wrap.shape_bound_box`` ni sa mémoire ; même résultat à chaque
        appel. (Remplace « l'estimation garde la boîte », contraire à F9 ; décision de l'orchestrateur, nuit 6.)"""
        from cam2027.project import rotary, wrap

        proj, surf, _mesh, kind = _mesh_project("FZ3 estimate")
        self.addCleanup(proj.close)
        ball = proj.library.search("6 mm ball end mill")[0]
        model = proj.job.Model.Group[0]
        wrap._BB_MEMO.pop((proj.doc.Uid, model.Name), None)
        real, seen = wrap.shape_bound_box, []
        wrap.shape_bound_box = lambda obj: seen.append(obj.Name) or real(obj)
        try:
            first = rotary.estimate_seconds(proj, "rotary4_rough", {}, ball)
            second = rotary.estimate_seconds(proj, "rotary4_rough", {}, ball)
        finally:
            wrap.shape_bound_box = real
        self.assertEqual(second, first)
        self.assertEqual(seen, [])
        self.assertIsNone(wrap._BB_MEMO.get((proj.doc.Uid, model.Name)))


class TestMeshSourceArrays(unittest.TestCase):
    def test_mesh_source_reads_arrays(self):
        """``sim._mesh_source`` lit sommets et triangles par ``modelplace.mesh_arrays`` (pas ``Topology`` en listes
        Python) ; mêmes sommets et triangles qu'avant."""
        import numpy as np

        from cam2027.project import modelplace, sim

        proj, surf, mesh, kind = _mesh_project("FZ3 mesh source")
        self.addCleanup(proj.close)
        if kind != "surface":
            self.skipTest("FreeCAD sans surface de maillage")
        points, facets = mesh.Mesh.Topology
        ref_pts = np.array([[v.x, v.y, v.z] for v in points], dtype=float)
        ref_tri = np.asarray(facets, dtype=np.int64).reshape(-1, 3)
        real, calls = modelplace.mesh_arrays, []
        modelplace.mesh_arrays = lambda m: calls.append(1) or real(m)
        try:
            got = sim._mesh_source(surf.Shape)
        finally:
            modelplace.mesh_arrays = real
        self.assertEqual(len(calls), 1)
        self.assertIsNotNone(got)
        pts, tri = got
        self.assertTrue(np.array_equal(tri, ref_tri))
        self.assertLess(np.abs(pts - ref_pts).max(), 1e-12)
        # nombre de faces gardé pour la même forme (0,3-0,5 s par appel pour la carpe)
        held = sim._FACE_COUNT_MEMO[(proj.doc.Uid, surf.Name)]
        self.assertEqual(held[1], surf.Shape.countElement("Face"))
        self.assertIsNotNone(sim._mesh_source(surf.Shape))
        self.assertIs(sim._FACE_COUNT_MEMO[(proj.doc.Uid, surf.Name)], held)


if __name__ == "__main__":
    unittest.main()
