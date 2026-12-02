# SPDX-License-Identifier: LGPL-2.1-or-later
"""F9 : ouvrir une opération 4 axes (bouton du groupe « 4 axes » d'Usiner, dialogue rotatif) figeait Fraiz 3 à 4 s
sur la carpe (1,15 M triangles). Cause : l'estimation du temps de calcul (``rotary._model_triangles``) prenait la
boîte englobante de la surface de 1,15 M faces (1,4 s) à chaque mise à jour, 2 à 3 fois à l'ouverture. La boîte du
maillage d'origine, placée comme la pièce, donne la même longueur sans parcourir les faces."""

import time
import unittest

import FreeCAD

from tests.test_n6_f9 import _grid_mesh

V = FreeCAD.Vector


def _cpu(fn, n=1):
    t = time.process_time()
    for _ in range(n):
        r = fn()
    return r, (time.process_time() - t) / n


class TestEstimateOnBigMesh(unittest.TestCase):
    N = 161  # 51 200 facettes

    def setUp(self):
        from cam2027.project import importers, rotary
        from tests.test_n6_post4 import project

        self.rotary = rotary
        self.proj, _cyl = project("F9 estimate")
        doc = self.proj.doc
        self.mesh = doc.addObject("Mesh::Feature", "Relief")
        self.mesh.Mesh = _grid_mesh(self.N)
        self.surface = importers.mesh_to_surface(doc, self.mesh)
        self.proj.job.Model.removeObject(self.proj.job.Model.Group[0])
        self.proj.add_models_to_job([self.surface])
        doc.recompute()
        self.clone = self.proj.job.Model.Group[0]

    def tearDown(self):
        self.proj.close()

    def test_length_and_counts_unchanged(self):
        total, meshed, length = self.rotary._model_triangles(self.proj)
        self.assertEqual(meshed, self.mesh.Mesh.CountFacets)
        self.assertEqual(total, meshed)
        self.assertAlmostEqual(length, self.clone.Shape.BoundBox.XLength, places=6)

    def test_moved_part_length_follows_its_placement(self):
        self.clone.Placement = FreeCAD.Placement(V(7, 0, 0), FreeCAD.Rotation())
        self.proj.doc.recompute()
        _t, _m, length = self.rotary._model_triangles(self.proj)
        self.assertAlmostEqual(length, self.clone.Shape.BoundBox.XLength, places=6)
        # tourné de 90° autour de Z : la longueur X devient la largeur Y du relief
        self.clone.Placement = FreeCAD.Placement(V(0, 0, 0), FreeCAD.Rotation(V(0, 0, 1), 90))
        self.proj.doc.recompute()
        _t, _m, length = self.rotary._model_triangles(self.proj)
        self.assertAlmostEqual(length, self.clone.Shape.BoundBox.XLength, places=6)

    def test_estimate_does_not_walk_the_faces(self):
        shape = self.clone.Shape
        _bb, walk = _cpu(lambda: shape.BoundBox, 3)
        _r, est = _cpu(lambda: self.rotary._model_triangles(self.proj), 3)
        self.assertLess(est, max(0.2 * walk, 0.002), "estimate %.4f s, faces bounding box %.4f s" % (est, walk))


if __name__ == "__main__":
    unittest.main()
