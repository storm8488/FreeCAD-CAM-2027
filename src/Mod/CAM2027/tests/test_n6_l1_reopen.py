# SPDX-License-Identifier: LGPL-2.1-or-later
"""L1 (Astra C108) : réouverture du projet rotatif de la carpe sans gel de l'interface.

L'empreinte 4 axes de la pièce maillée (``rotary._model_fingerprint``) relisait et hachait les triangles du maillage
juste après l'ouverture (``sim._mesh_source`` : nombre de faces, lecture binaire, contrôle des faces ; 5,8 s figées
sur la carpe, mesure J1). Enregistrée avec le projet (``rotary.store_model_digests``), elle est reprise telle quelle
tant que la surface rouverte n'a pas changé ; un relief modifié après l'ouverture se voit toujours.
"""

import os
import tempfile
import unittest

import FreeCAD

from tests.test_n6_f9 import _grid_mesh


class TestReopenedMeshModelFingerprint(unittest.TestCase):
    N = 103  # 20 808 facettes : surface allégée (``LIGHT_SURFACE_MIN_FACETS``), reconstruite en série (rapide)

    def setUp(self):
        from cam2027.project import importers, rotary, sim
        from tests.test_n6_post4 import project

        self.rotary, self.sim, self.importers = rotary, sim, importers
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "carp.FCStd")
        self.proj, _cyl = project("L1 reopen")
        doc = self.proj.doc
        mesh = doc.addObject("Mesh::Feature", "Relief")
        mesh.Mesh = _grid_mesh(self.N)
        surface = importers.mesh_to_surface(doc, mesh)
        self.assertTrue(importers.is_light_surface(surface))
        self.proj.job.Model.removeObject(self.proj.job.Model.Group[0])
        self.proj.add_models_to_job([surface])
        doc.recompute()
        self.calls = []
        self._orig = sim._mesh_source

        def counting(shape):
            self.calls.append(1)
            return self._orig(shape)

        sim._mesh_source = counting

    def tearDown(self):
        self.sim._mesh_source = self._orig
        for doc in list(FreeCAD.listDocuments().values()):
            if doc.FileName and os.path.normcase(doc.FileName) == os.path.normcase(self.path):
                FreeCAD.closeDocument(doc.Name)
        try:
            self.proj.close()
        except Exception:
            pass
        self.tmp.cleanup()

    def _reopen(self):
        from cam2027.project.project import Project

        self.proj.save(self.path)
        self.proj.close()
        self.sim._MESH_SOURCES[:] = []
        self.rotary._MODEL_FP_MEMO.clear()
        self.proj = Project.open(self.path)
        del self.calls[:]
        return self.proj

    def test_reopened_fingerprint_does_not_read_the_mesh(self):
        before = self.rotary._model_fingerprint(self.proj)
        self.assertTrue(self.calls)
        proj = self._reopen()
        self.assertEqual(self.rotary._model_fingerprint(proj), before)
        self.assertEqual(self.calls, [], "mesh triangles re-read after reopening")

    def test_reopened_relief_change_is_still_detected(self):
        before = self.rotary._model_fingerprint(self.proj)
        proj = self._reopen()
        surface = proj.doc.getObject("Relief_surface")
        mesh = proj.doc.getObject("Relief")
        mesh.Mesh = _grid_mesh(self.N, bump=1.5)  # même nombre de facettes, même boîte
        points, facets = mesh.Mesh.Topology
        surface.Shape = self.importers._surface_from_topology(points, facets, 0.05)
        proj.doc.recompute()
        after = self.rotary._model_fingerprint(proj)
        self.assertNotEqual(after, before)
        self.assertTrue(self.calls)

    def test_saved_without_fingerprint_still_computes_after_reopen(self):
        proj = self._reopen()  # rien calculé avant l'enregistrement : rien à reprendre
        self.rotary._model_fingerprint(proj)
        self.assertTrue(self.calls)

    def test_moved_part_after_reopen_is_recomputed(self):
        before = self.rotary._model_fingerprint(self.proj)
        proj = self._reopen()
        part = self.rotary.part_objects(proj)[0]
        pl = part.Placement
        pl.Base = pl.Base + FreeCAD.Vector(0, 0, 1)
        part.Placement = pl
        proj.doc.recompute()
        self.assertNotEqual(self.rotary._model_fingerprint(proj), before)
        self.assertTrue(self.calls)

    def _bump(self, proj):
        surface = proj.doc.getObject("Relief_surface")
        mesh = proj.doc.getObject("Relief")
        mesh.Mesh = _grid_mesh(self.N, bump=1.5)
        points, facets = mesh.Mesh.Topology
        surface.Shape = self.importers._surface_from_topology(points, facets, 0.05)
        proj.doc.recompute()

    def test_resaved_unchanged_keeps_the_saved_digest(self):
        before = self.rotary._model_fingerprint(self.proj)
        self._reopen()  # rien calculé dans cette session-là
        proj = self._reopen()
        self.assertEqual(self.rotary._model_fingerprint(proj), before)
        self.assertEqual(self.calls, [])

    def test_relief_changed_then_saved_without_fingerprint_is_not_trusted(self):
        before = self.rotary._model_fingerprint(self.proj)
        self._bump(self._reopen())  # relief changé, empreinte jamais recalculée avant l'enregistrement
        proj = self._reopen()
        self.assertTrue(self.rotary._model_fingerprint(proj))
        self.assertTrue(self.calls, "old relief fingerprint reused after a relief change")
        self.assertNotEqual(self.rotary._model_fingerprint(proj), before)

    def test_saved_digest_does_not_mark_the_project_modified(self):
        self.rotary._model_fingerprint(self.proj)
        proj = self._reopen()
        touched = [o.Name for o in proj.doc.Objects if "Touched" in o.State]
        self.assertEqual(touched, [])


if __name__ == "__main__":
    unittest.main()
