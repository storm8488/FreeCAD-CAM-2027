"""Nuit 5, F2 : surface 3D d'un gros maillage ajoutée au job sans double copie de ses faces."""
import unittest

import FreeCAD
import Part


class TestSurfaceCloneWithoutCopy(unittest.TestCase):
    def setUp(self):
        import Mesh
        from cam2027.project import importers

        self.importers = importers
        self.doc = FreeCAD.newDocument("F2SurfaceClone")
        points, facets = Mesh.createSphere(10.0, 40).Topology
        old = importers.MESH_SURFACE_CHUNK
        importers.MESH_SURFACE_CHUNK = 300
        try:
            self.shape = importers._surface_from_topology(points, facets, 0.05)
        finally:
            importers.MESH_SURFACE_CHUNK = old
        self.src = self.doc.addObject("Part::Feature", "fig_surface")
        self.src.Shape = self.shape
        self.src.addProperty("App::PropertyBool", importers.MESH_SURFACE_PROPERTY, "CAM2027", "")
        setattr(self.src, importers.MESH_SURFACE_PROPERTY, True)
        self.doc.recompute()

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def test_chunked_surface_has_no_element_map(self):
        # la carte des éléments était recopiée à chaque affectation de la forme (pause de l'import)
        self.assertGreater(len(self.shape.Faces), 300)
        self.assertEqual(self.shape.ElementMapSize, 0)
        self.assertEqual(self.src.Shape.ElementMapSize, 0)

    def test_clone_has_the_same_faces_and_needs_no_recompute(self):
        clone = self.importers.surface_clone(self.src)
        self.assertEqual(clone.Objects, [self.src])
        self.assertEqual(clone.PathResource, "Model")
        self.assertEqual(clone.Label, "Model-fig_surface")
        self.assertNotIn("Touched", clone.State)
        self.assertEqual(len(clone.Shape.Faces), len(self.src.Shape.Faces))
        self.assertAlmostEqual(clone.Shape.Area, self.src.Shape.Area, places=6)
        self.assertTrue(clone.Placement.isSame(self.src.Placement, 1e-9))
        self.doc.recompute()
        self.assertEqual(clone.Shape.ElementMapSize, 0)  # pas recalculé : pas de carte reconstruite

    def _upstream_clone(self):
        import Draft

        clone = Draft.clone(self.src)
        self.doc.recompute()
        return clone

    def _assert_same(self, ours, upstream):
        self.assertEqual(len(ours.Shape.Faces), len(upstream.Shape.Faces))
        self.assertAlmostEqual(ours.Shape.Area, upstream.Shape.Area, places=6)
        self.assertEqual(str(ours.Shape.BoundBox), str(upstream.Shape.BoundBox))
        self.assertTrue(ours.Placement.isSame(upstream.Placement, 1e-9), (ours.Placement, upstream.Placement))
        self.assertTrue(ours.Shape.Placement.isSame(upstream.Shape.Placement, 1e-9))

    def test_same_shape_as_the_recomputed_draft_clone(self):
        self.src.Placement = FreeCAD.Placement(FreeCAD.Vector(3, -2, 1), FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), 30))
        self.doc.recompute()
        ours, upstream = self.importers.surface_clone(self.src), self._upstream_clone()
        self._assert_same(ours, upstream)
        # la surface change ensuite (pièce déplacée dans le brut) : le clone suit comme celui de Draft
        self.src.Shape = self.shape.transformGeometry(FreeCAD.Matrix(1, 0, 0, 5, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))
        self.doc.recompute()
        self._assert_same(ours, upstream)


if __name__ == "__main__":
    unittest.main()
