# -*- coding: utf-8 -*-
"""[P1] Astra C123 : projet de la carpe enregistré, rouvert, enregistré de nouveau, rouvert : « Reading failed from
embedded file: Revolution.SuppressedShape.bin (0 bytes) » et « Sketch.InternalShape.bin (0 bytes) ».

FreeCAD 1.1.4 écrit une forme vide comme un fichier de 0 octet ; relu en BREP texte, rien n'est signalé, mais en
BREP binaire (G3) ``BinTools`` échoue sur le fichier vide et FreeCAD affiche une erreur à chaque réouverture. Aucune
forme n'est perdue (elles étaient vides), mais l'utilisateur croit son projet abîmé."""

import os
import shutil
import tempfile
import unittest
import zipfile

import FreeCAD

PARAMS = "User parameter:BaseApp/Preferences/Document"


def _binary():
    g = FreeCAD.ParamGet(PARAMS)
    a, b = g.GetBool("SaveBinaryBrep", False), g.GetBool("SaveBinaryBrep", True)
    return a if a == b else None


class TestEmptyShapesNotWritten(unittest.TestCase):
    def setUp(self):
        from cam2027.project import recovery
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        recovery.install_fast_save()
        self.grp = FreeCAD.ParamGet(PARAMS)
        self.saved = _binary()
        self.grp.RemBool("SaveBinaryBrep")
        self.tmp = tempfile.mkdtemp(prefix="p1-")
        self.proj = Project.create("P1Save", starter_library())

    def tearDown(self):
        if self.proj is not None:
            self.proj.close()
        if self.saved is None:
            self.grp.RemBool("SaveBinaryBrep")
        else:
            self.grp.SetBool("SaveBinaryBrep", self.saved)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _empty_entries(self, path):
        z = zipfile.ZipFile(path)
        return [i.filename for i in z.infolist() if i.filename.endswith((".bin", ".brp")) and i.file_size == 0]

    def test_save_reopen_save_reopen_no_empty_shape_file(self):
        """Esquisse (forme interne vide) et pièce : enregistré, rouvert, enregistré, rouvert : aucun fichier de
        forme vide dans le projet, mêmes formes, état des propriétés inchangé."""
        import Part
        from cam2027.project.project import Project

        doc = self.proj.doc
        sk = doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.addGeometry(Part.Circle(FreeCAD.Vector(), FreeCAD.Vector(0, 0, 1), 5))
        box = doc.addObject("Part::Feature", "Box")
        box.Shape = Part.makeBox(2, 3, 4)
        doc.recompute()
        self.assertTrue(sk.InternalShape.isNull())
        path = os.path.join(self.tmp, "p1.FCStd")
        self.proj.save(path)
        self.assertEqual(sk.getPropertyStatus("InternalShape"), [])  # état rétabli après l'enregistrement
        self.assertNotIn("Touched", sk.State)  # pas d'astérisque ni « À calculer »
        self.assertFalse(doc.isTouched())
        self.assertEqual(self._empty_entries(path), [])
        for _turn in range(2):
            self.proj.close()
            self.proj = Project.open(path)
            doc = self.proj.doc
            self.assertEqual(len(doc.getObject("Sketch").Shape.Edges), 1)
            self.assertAlmostEqual(doc.getObject("Box").Shape.Volume, 24.0, places=6)
            self.proj.save(path)
            self.assertEqual(self._empty_entries(path), [])

    def test_shape_filled_later_is_saved(self):
        """Forme vide à un enregistrement, remplie ensuite : elle est enregistrée et relue."""
        import Part
        from cam2027.project.project import Project

        box = self.proj.doc.addObject("Part::Feature", "Later")
        path = os.path.join(self.tmp, "later.FCStd")
        self.proj.save(path)
        box.Shape = Part.makeBox(1, 1, 1)
        self.proj.save(path)
        self.assertIn("Later.Shape.bin", zipfile.ZipFile(path).namelist())
        self.proj.close()
        self.proj = Project.open(path)
        self.assertAlmostEqual(self.proj.doc.getObject("Later").Shape.Volume, 1.0, places=6)

    def test_shape_filled_after_reopen_is_saved(self):
        """Forme vide enregistrée, projet rouvert, forme remplie, enregistré, rouvert : la forme est là."""
        import Part
        from cam2027.project.project import Project

        self.proj.doc.addObject("Part::Feature", "Later")
        path = os.path.join(self.tmp, "reopen.FCStd")
        self.proj.save(path)
        self.proj.close()
        self.proj = Project.open(path)
        self.proj.doc.getObject("Later").Shape = Part.makeBox(1, 2, 1)
        self.proj.save(path)
        self.proj.close()
        self.proj = Project.open(path)
        self.assertAlmostEqual(self.proj.doc.getObject("Later").Shape.Volume, 2.0, places=6)

    def test_fraiz_transient_shape_untouched(self):
        """Forme ``Transient`` voulue (surface légère F8, clone) : jamais écrite ni rétablie par ce nettoyage."""
        import Part

        obj = self.proj.doc.addObject("Part::Feature", "Light")
        obj.Shape = Part.makeBox(1, 1, 1)
        obj.setPropertyStatus("Shape", "Transient")
        path = os.path.join(self.tmp, "light.FCStd")
        self.proj.save(path)
        self.assertNotIn("Light.Shape.bin", zipfile.ZipFile(path).namelist())
        self.assertIn("Transient", obj.getPropertyStatus("Shape"))


if __name__ == "__main__":
    unittest.main()
