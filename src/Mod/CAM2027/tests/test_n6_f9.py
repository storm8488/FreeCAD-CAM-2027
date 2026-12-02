# SPDX-License-Identifier: LGPL-2.1-or-later
"""F9 : pauses de l'interface sur un gros maillage (carpe de 1,15 M facettes).

- Les triangles d'une surface issue d'un maillage (``sim._mesh_source``) sont lus une fois par surface : l'empreinte
  4 axes (``rotary._model_fingerprint``, recalcul automatique E7, état « à recalculer » de la liste) et chaque calcul
  les relisaient (1 à 3 s sur la carpe). Mêmes valeurs qu'une lecture neuve ; une vraie modification du relief se
  voit toujours.
"""

import time
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector


def _grid_mesh(n, bump=0.0):
    """Maillage en grille ``n`` x ``n`` (2 (n-1)^2 facettes), relief ondulé ; ``bump`` relève un sommet."""
    import Mesh
    import numpy as np

    xs, ys = np.meshgrid(np.linspace(-15, 15, n), np.linspace(-5, 5, n))
    zs = np.sin(xs / 3.0) * np.cos(ys / 2.0) * 1.5 + 4.0
    zs[n // 2, n // 2] += bump
    p = np.stack([xs, ys, zs], -1).reshape(-1, 3)
    i = np.arange(n * n).reshape(n, n)
    a, b, c, d = i[:-1, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel()
    t = np.concatenate([np.stack([a, b, d], 1), np.stack([a, d, c], 1)])
    return Mesh.Mesh(p[t].reshape(-1, 3).tolist())


def _cpu(fn):
    t = time.process_time()
    r = fn()
    return r, time.process_time() - t


class TestMeshSourceMemo(unittest.TestCase):
    N = 161  # 51 200 facettes : assez pour que la relecture domine, rapide à convertir en surface

    @classmethod
    def setUpClass(cls):
        from cam2027.project import importers

        cls.doc = FreeCAD.newDocument("F9Mesh")
        cls.mesh = cls.doc.addObject("Mesh::Feature", "Relief")
        cls.mesh.Mesh = _grid_mesh(cls.N)
        cls.surface = importers.mesh_to_surface(cls.doc, cls.mesh)
        cls.clone = importers.surface_clone(cls.surface)
        cls.clone.Placement = FreeCAD.Placement(V(1, 2, 3), FreeCAD.Rotation(V(1, 0, 0), 37))
        cls.doc.recompute()

    @classmethod
    def tearDownClass(cls):
        FreeCAD.closeDocument(cls.doc.Name)

    def setUp(self):
        from cam2027.project import rotary, sim

        self.sim, self.rotary = sim, rotary
        sim._MESH_SOURCES[:] = []

    def test_second_read_is_cached_and_identical(self):
        import numpy as np

        shape = self.surface.Shape
        (p1, t1), cold = _cpu(lambda: self.sim._mesh_source(shape))
        (p2, t2), warm = _cpu(lambda: self.sim._mesh_source(self.surface.Shape))
        np.testing.assert_array_equal(p1, p2)
        np.testing.assert_array_equal(t1, t2)
        self.assertEqual(len(t1), 2 * (self.N - 1) ** 2)
        self.assertLess(warm, max(0.3 * cold, 0.002), "cold %.3f s, warm %.3f s" % (cold, warm))

    def test_moved_partner_uses_cache_with_its_own_placement(self):
        import numpy as np

        self.sim._mesh_source(self.surface.Shape)  # mémorisé
        # mêmes faces (partenaire), autre placement : clone de la pièce dans le job, tourné
        moved = self.clone.Shape
        self.assertTrue(moved.isPartner(self.surface.Shape))
        cached = self.sim._mesh_source(moved)
        self.sim._MESH_SOURCES[:] = []
        fresh = self.sim._mesh_source(moved)
        np.testing.assert_array_equal(cached[0], fresh[0])
        np.testing.assert_array_equal(cached[1], fresh[1])

    def test_cached_arrays_are_read_only(self):
        pts, tri = self.sim._mesh_source(self.surface.Shape)
        pts2, tri2 = self.sim._mesh_source(self.surface.Shape)
        with self.assertRaises(ValueError):
            tri2[0, 0] = 5
        pts2[0, 0] += 1.0  # points : tableau neuf à chaque appel (placement appliqué)
        pts3, _t = self.sim._mesh_source(self.surface.Shape)
        self.assertEqual(pts3[0, 0], pts[0, 0])


class TestModelFingerprintOnBigMesh(unittest.TestCase):
    """Empreinte 4 axes d'une pièce issue d'un maillage : bon marché une fois les triangles lus, même après la perte
    de sa mémoire par objet (clone recalculé, autre document) ; un relief modifié change toujours l'empreinte."""

    N = 401  # 320 000 facettes : la relecture à froid reste mesurable (lecture binaire FZ3 : 16 ms à N = 161)

    def setUp(self):
        from cam2027.project import importers, rotary, sim
        from tests.test_n6_post4 import project

        self.rotary, self.sim, self.importers = rotary, sim, importers
        self.proj, cyl = project("F9 fingerprint")
        doc = self.proj.doc
        self.mesh = doc.addObject("Mesh::Feature", "Relief")
        self.mesh.Mesh = _grid_mesh(self.N)
        self.surface = importers.mesh_to_surface(doc, self.mesh)
        self.proj.job.Model.removeObject(self.proj.job.Model.Group[0])
        self.proj.add_models_to_job([self.surface])
        doc.recompute()
        sim._MESH_SOURCES[:] = []
        rotary._MODEL_FP_MEMO.clear()

    def tearDown(self):
        self.proj.close()

    def test_lost_object_memo_does_not_reread_the_mesh(self):
        fp1, cold = _cpu(lambda: self.rotary._model_fingerprint(self.proj))
        self.rotary._MODEL_FP_MEMO.clear()  # clone recalculé, autre objet... : la mémoire par objet ne sert plus
        fp2, again = _cpu(lambda: self.rotary._model_fingerprint(self.proj))
        self.assertEqual(fp1, fp2)
        self.assertEqual(len(self.sim._MESH_SOURCES), 1)
        self.assertLess(again, 0.6 * cold, "cold %.3f s, again %.3f s" % (cold, again))

    def test_real_relief_change_is_still_detected(self):
        before = self.rotary._model_fingerprint(self.proj)
        # nouveau relief : maillage modifié, surface refaite (comme un nouvel import), même objet
        self.mesh.Mesh = _grid_mesh(self.N, bump=1.5)
        points, facets = self.mesh.Mesh.Topology
        self.surface.Shape = self.importers._surface_from_topology(points, facets, 0.05)
        self.proj.doc.recompute()
        after = self.rotary._model_fingerprint(self.proj)
        self.assertNotEqual(before, after)
        # et de nouveau stable
        self.assertEqual(after, self.rotary._model_fingerprint(self.proj))

    def test_stale_flag_follows_a_relief_change(self):
        from tests.test_n6_post4 import operation

        op = operation(self.proj, "rotary4_rough")
        rec = self.proj.registry[op.Name]
        self.assertFalse(self.rotary.is_stale4(self.proj, rec))
        self.rotary._MODEL_FP_MEMO.clear()
        self.assertFalse(self.rotary.is_stale4(self.proj, rec))
        self.mesh.Mesh = _grid_mesh(self.N, bump=1.5)
        points, facets = self.mesh.Mesh.Topology
        self.surface.Shape = self.importers._surface_from_topology(points, facets, 0.05)
        self.proj.doc.recompute()
        self.assertTrue(self.rotary.is_stale4(self.proj, self.proj.registry[op.Name]))


if __name__ == "__main__":
    unittest.main()
