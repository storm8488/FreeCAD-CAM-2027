# SPDX-License-Identifier: LGPL-2.1-or-later
"""Dialogue « Usinage rotatif (axe A) » : ouverture du dialogue sans parcourir les arêtes d'une pièce maillée."""

import os
import tempfile
import unittest

import FreeCAD

from tests.test_nuit5_c4 import rotary_machine


class TestMeshPartNotADrawing(unittest.TestCase):
    def test_mesh_surface_not_offered_as_unrolled_drawing(self):
        """Pièce maillée (surface d'un STL ouvert) dans le job, sélectionnée ou non : ni elle ni son clone ne sont
        proposés comme dessin déroulé (leurs arêtes ne sont plus listées : 23 à 35 s figées sur la figurine) ; le
        vrai dessin l'est."""
        import Mesh
        import Part
        from cam2027.gui.wrapdlg import drawing_candidates
        from cam2027.project import importers, sheet
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        tmp = tempfile.mkdtemp(prefix="cam2027-rdm-")
        cyl = Part.makeCylinder(12.0, 40.0, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0))
        pts, facets = cyl.tessellate(0.1)
        tris = [tuple(pts[i] for i in f) for f in facets]
        path = os.path.join(tmp, "open.stl")
        Mesh.Mesh(tris[:-2]).write(path)  # maillage ouvert : surface 3D, pas un solide
        proj = Project.create("Mesh rotary", starter_library(), rotary_machine())
        self.addCleanup(proj.close)
        res = proj.import_model(path, label="Fig")
        if res.kind != "surface":
            self.skipTest("FreeCAD sans surface de maillage")
        surf = res.objects[0]
        self.assertTrue(importers.is_mesh_surface(surf))
        proj.create_job([surf], stock={"kind": "cylinder_x", "radius": 20.0, "length": 44.0, "x_start": -2.0,
                                       "center": (0.0, 0.0)})
        clone = proj.job.Model.Group[0]
        drawing = proj.doc.addObject("Part::Feature", "Unrolled")
        V = FreeCAD.Vector
        drawing.Shape = Part.makePolygon([V(5, 5, 0), V(30, 5, 0), V(30, 40, 0), V(5, 40, 0), V(5, 5, 0)])
        proj.doc.recompute()
        self.assertNotIn(surf, sheet.vector_objects(proj.doc))
        self.assertEqual([o.Name for o in drawing_candidates(proj)], ["Unrolled"])
        self.assertEqual([o.Name for o in drawing_candidates(proj, [clone, surf])], ["Unrolled"])


if __name__ == "__main__":
    unittest.main()
