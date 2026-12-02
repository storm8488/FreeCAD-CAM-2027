# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, L2 : « Ébauche 4 axes » « À recalculer » à la réouverture de la carpe (Astra C110).

La carpe (1,15 M triangles) est une surface allégée : ses faces ne sont pas enregistrées, elles sont reconstruites à
l'ouverture (~20 s, l'interface est rafraîchie pendant ce temps, ``keep_gui_alive``). Un rafraîchissement venu
pendant la reconstruction relit le projet ([H5] : sans relancer la reconstruction) et calculait l'empreinte 4 axes
sur une pièce encore vide : l'ébauche était « À recalculer », et le recalcul automatique l'aurait relancée sur une
pièce vide. Mesuré sur une copie d'``astra-v1.FCStd`` (projet sauvé par le scénario V1) : ``is_stale4`` vrai avant la
reconstruction, faux après."""

import os
import shutil
import tempfile
import unittest

import FreeCAD

from tests.test_n6_f7_retool import _asm


class TestReopenLightSurfaceRough(unittest.TestCase):
    def setUp(self):
        from cam2027.project import importers

        self.tmp = tempfile.mkdtemp(prefix="cam2027-l2-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(self._close)
        self.importers = importers
        saved = importers.LIGHT_SURFACE_MIN_FACETS
        importers.LIGHT_SURFACE_MIN_FACETS = 200  # « gros maillage » à l'échelle du test
        self.addCleanup(setattr, importers, "LIGHT_SURFACE_MIN_FACETS", saved)

    def _close(self):
        for name in list(FreeCAD.listDocuments()):
            if name.lower().startswith("l2"):
                FreeCAD.closeDocument(name)

    def _saved(self):
        import Mesh
        import Part
        from cam2027.project import rotary
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library
        from tests.test_rotary_dialog import rotary_machine

        cyl = Part.makeCylinder(12.0, 40.0, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0))
        pts, facets = cyl.tessellate(0.3)
        self.assertGreater(len(facets), 300)
        stl = os.path.join(self.tmp, "fig.stl")
        Mesh.Mesh([tuple(pts[i] for i in f) for f in facets][:-2]).write(stl)
        lib = starter_library()
        proj = Project.create("L2 light", lib, rotary_machine())
        res = proj.import_model(stl, label="Fig")
        self.assertTrue(self.importers.is_light_surface(res.objects[0]))
        proj.create_job([res.objects[0]], stock={"kind": "cylinder_x", "radius": 20.0, "length": 44.0,
                                                 "x_start": -2.0, "center": (0.0, 0.0)})
        asm, preset, _t = _asm(lib, "6 mm flat end mill")
        op, _rec = rotary.add_operation(proj, "rotary4_rough", "Ébauche 4 axes", asm, preset,
                                        params={"stepover": 3.0, "sample": 1.0, "step_down": 3.0})
        proj.doc.recompute()
        before = proj.operation_state(op)
        self.assertIn(before, ("computed", "warning"))
        fp = proj.registry[op.Name]["fp4"]
        path = os.path.join(self.tmp, "l2.FCStd")
        proj.doc.saveAs(path)
        name, surface = op.Name, res.objects[0].Name
        FreeCAD.closeDocument(proj.doc.Name)
        return path, name, surface, before, fp

    def test_refresh_during_surface_rebuild_keeps_rough_computed(self):
        """Ordre de l'interface : ouverture, rafraîchissement pendant la reconstruction de la surface (imbriqué :
        la surface est encore vide), puis la reconstruction finie."""
        from cam2027.project import rotary
        from cam2027.project.project import Project

        path, name, surface, before, fp = self._saved()
        doc = FreeCAD.openDocument(path)
        self.assertTrue(doc.getObject(surface).Shape.isNull())  # faces non enregistrées
        key = (doc.TransientDir, surface)
        self.importers._REBUILDING.add(key)  # reconstruction en cours (appel extérieur) : le rafraîchissement relit
        try:
            nested = Project.from_document(doc)
            self.assertTrue(doc.getObject(surface).Shape.isNull())
            op = doc.getObject(name)
            self.assertEqual(nested.operation_state(op), before)
            # le recalcul automatique (``autorecompute.refresh``) relance les opérations dont ``is_stale4`` est vrai
            self.assertFalse(rotary.is_stale4(nested, nested.registry[name]))
        finally:
            self.importers._REBUILDING.discard(key)
        proj = Project.from_document(doc)
        self.assertFalse(doc.getObject(surface).Shape.isNull())
        op = doc.getObject(name)
        self.assertEqual(proj.operation_state(op), before)
        self.assertEqual(rotary._fingerprint4(proj, proj.registry[name]), fp)
        self.assertNotIn("Touched", op.State)
        doc.recompute()
        self.assertEqual(proj.operation_state(op), before)
        self.assertNotIn("Touched", op.State)

    def test_model_edit_still_stale(self):
        """Le garde ne masque pas un vrai changement : pièce déplacée après la reconstruction, « à recalculer »."""
        from cam2027.project.project import Project

        path, name, surface, _before, _fp = self._saved()
        doc = FreeCAD.openDocument(path)
        proj = Project.from_document(doc)
        surf = doc.getObject(surface)
        surf.Placement = FreeCAD.Placement(FreeCAD.Vector(1.0, 0, 0), FreeCAD.Rotation())
        doc.recompute()
        self.assertEqual(proj.operation_state(doc.getObject(name)), "stale")


if __name__ == "__main__":
    unittest.main()
