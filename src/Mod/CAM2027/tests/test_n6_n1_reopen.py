# SPDX-License-Identifier: LGPL-2.1-or-later
"""N1 (Astra C108) : réouverture de la carpe rotative, gel final de l'interface.

Mesure (interface, carpe 1,15 M triangles) : une fois les faces de la surface allégée reconstruites, l'interface restait
figée 5,4 à 5,7 s. Chaque mise à jour de la forme d'un ``Part::Feature`` coûte ~1,5 s dans l'interface (son fournisseur
de vue relit la forme, même masqué) ; la surface et son clone recevaient chacun la forme PUIS leur placement, qui
remettait la forme à jour une seconde fois : 4 mises à jour au lieu de 2. La forme est maintenant placée avant
d'être affectée : une seule mise à jour de forme par objet, placement inchangé.
"""

import os
import tempfile
import unittest

import FreeCAD

from tests.test_n6_f9 import _grid_mesh


class _ShapeChanges(object):
    def __init__(self, names):
        self.names = names
        self.changes = []

    def slotChangedObject(self, obj, prop):
        try:
            if obj.Name in self.names and prop in ("Shape", "Placement"):
                self.changes.append((obj.Name, prop))
        except Exception:  # noqa: BLE001 - objet en cours de restauration
            pass


class TestReopenedLightSurfaceShapeOnce(unittest.TestCase):
    N = 103  # 20 808 facettes : surface allégée (``LIGHT_SURFACE_MIN_FACETS``), reconstruite en série (rapide)

    def setUp(self):
        from cam2027.project import importers
        from tests.test_n6_post4 import project

        self.importers = importers
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "carp.FCStd")
        self.proj, _cyl = project("N1 reopen")
        doc = self.proj.doc
        mesh = doc.addObject("Mesh::Feature", "Relief")
        mesh.Mesh = _grid_mesh(self.N)
        surface = importers.mesh_to_surface(doc, mesh)
        self.assertTrue(importers.is_light_surface(surface))
        surface.Placement = FreeCAD.Placement(FreeCAD.Vector(3, -2, 1), FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 30))
        self.proj.job.Model.removeObject(self.proj.job.Model.Group[0])
        self.proj.add_models_to_job([surface])
        doc.recompute()
        self.surface_name = surface.Name
        self.clone_name = [o.Name for o in self.proj.job.Model.Group if getattr(o, "Objects", None) == [surface]][0]
        self.placements = (surface.Placement, doc.getObject(self.clone_name).Placement)
        self.observer = None

    def tearDown(self):
        if self.observer is not None:
            FreeCAD.removeDocumentObserver(self.observer)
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
        doc = FreeCAD.openDocument(self.path)
        surface, clone = doc.getObject(self.surface_name), doc.getObject(self.clone_name)
        self.assertTrue(surface.Shape.isNull())  # faces non enregistrées
        self.observer = _ShapeChanges((self.surface_name, self.clone_name))
        FreeCAD.addDocumentObserver(self.observer)
        self.proj = Project.from_document(doc)
        return surface, clone

    def test_surface_and_clone_get_their_shape_once(self):
        surface, clone = self._reopen()
        self.assertFalse(surface.Shape.isNull())
        self.assertFalse(clone.Shape.isNull())
        shape_updates = [c for c in self.observer.changes if c[1] == "Shape"]
        self.assertEqual(sorted(shape_updates), sorted([(self.surface_name, "Shape"), (self.clone_name, "Shape")]),
                         self.observer.changes)

    def test_placements_are_kept(self):
        surface, clone = self._reopen()
        self.assertTrue(surface.Placement.isSame(self.placements[0], 1e-9), surface.Placement)
        self.assertTrue(clone.Placement.isSame(self.placements[1], 1e-9), clone.Placement)
        self.assertTrue(surface.Shape.Placement.isSame(self.placements[0], 1e-9))
        self.assertTrue(clone.Shape.Placement.isSame(self.placements[1], 1e-9))

    def test_reopened_document_is_not_touched(self):
        surface, clone = self._reopen()
        self.assertNotIn("Touched", surface.State)
        self.assertNotIn("Touched", clone.State)


if __name__ == "__main__":
    unittest.main()
