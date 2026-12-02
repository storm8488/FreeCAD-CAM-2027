# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, G3 : « Enregistrer sous » du projet 4 axes de la carpe (Astra C057, scénario S5) : ~4 s figées sans
indicateur.

Mesuré sur une copie du projet d'Astra (``astra-s5.FCStd`` : carpe 1,15 M triangles, une ébauche 4 axes, outil
changé puis opération supprimée et rétablie) : aucun objet orphelin (un seul contrôleur d'outil, un seul outil, un
seul aperçu) ; 3,8 à 4,4 s dans l'interface, dont ~2,2 s pour l'aperçu du parcours (110 578 segments) écrit en BREP
texte (37,5 Mo). En BREP binaire (18 Mo), comme la copie de secours de F1 : 3,2 s ; la miniature ne compte pas.

Correctif : pendant l'enregistrement d'un projet Fraiz, formes en BREP binaire si l'utilisateur n'a rien choisi
(préférence rétablie absente ensuite) ; dans l'interface, curseur d'attente et message « Enregistrement du projet »
dans la barre d'état pendant l'écriture."""

import json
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
    return a if a == b else None  # None : jamais réglé


class _Seen(object):
    def __init__(self):
        self.values = []

    def slotStartSaveDocument(self, doc, filename):
        self.values.append(_binary())


class TestBinaryProjectSave(unittest.TestCase):
    def setUp(self):
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        self.grp = FreeCAD.ParamGet(PARAMS)
        self.saved = _binary()
        self.grp.RemBool("SaveBinaryBrep")
        self.tmp = tempfile.mkdtemp(prefix="g3-")
        self.proj = Project.create("G3Save", starter_library())

    def tearDown(self):
        if self.proj is not None:
            self.proj.close()
        if self.saved is None:
            self.grp.RemBool("SaveBinaryBrep")
        else:
            self.grp.SetBool("SaveBinaryBrep", self.saved)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _preview(self, doc):
        """Aperçu de parcours comme ``Project._wrap_preview`` : composé de polylignes."""
        import Part

        obj = doc.addObject("Part::Feature", "Op_Preview")
        obj.Shape = Part.Compound([Part.makePolygon([FreeCAD.Vector(i, j, 0), FreeCAD.Vector(i, j, 1),
                                                     FreeCAD.Vector(i + 1, j, 1)]) for i in range(20)
                                   for j in range(10)])
        return obj

    def _save_seen(self, doc, name):
        from cam2027.project import recovery

        recovery.install_fast_save()  # avant l'observateur du test : il voit le réglage du moment
        seen = _Seen()
        FreeCAD.addDocumentObserver(seen)
        try:
            path = os.path.join(self.tmp, name)
            doc.saveAs(path)
        finally:
            FreeCAD.removeDocumentObserver(seen)
        return seen.values, zipfile.ZipFile(path).namelist(), path

    def test_fraiz_project_shapes_saved_in_binary(self):
        """Projet Fraiz, rien choisi : BREP binaire pendant l'enregistrement, préférence absente après, aperçu
        relu à l'identique."""
        edges = len(self._preview(self.proj.doc).Shape.Edges)
        values, names, path = self._save_seen(self.proj.doc, "a.FCStd")
        self.assertEqual(values, [True])
        self.assertIsNone(_binary())
        self.assertIn("Op_Preview.Shape.bin", names)
        self.assertNotIn("Op_Preview.Shape.brp", names)
        self.proj.close()
        self.proj = None
        doc = FreeCAD.openDocument(path)
        try:
            self.assertEqual(len(doc.getObject("Op_Preview").Shape.Edges), edges)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_round_trip_project_restored(self):
        """Aller-retour en BREP binaire : projet Fraiz (surface importée d'un petit maillage, job, brut, aperçu)
        enregistré, fermé, rouvert par ``Project.open`` : mêmes objets, mêmes formes (faces, arêtes, sommets,
        aire, boîte englobante)."""
        from cam2027.project.project import Project
        from tests.test_n6_f8 import _open_stl

        stl = os.path.join(self.tmp, "bumps.stl")
        _open_stl(stl, 8)
        res = self.proj.import_model(stl, label="Bumps")
        surface = res.objects[0]
        self.proj.create_job([surface], stock={"kind": "box", "length": 40.0, "width": 40.0, "height": 6.0,
                                               "origin": [-5.0, -5.0, -1.0]})
        self._preview(self.proj.doc)
        self.proj.doc.recompute()

        def shapes(doc):
            out = {}
            for o in doc.Objects:
                shape = getattr(o, "Shape", None)
                if shape is None or shape.isNull():
                    continue
                bb = shape.BoundBox
                out[o.Name] = (len(shape.Faces), len(shape.Edges), len(shape.Vertexes), round(shape.Area, 6),
                               tuple(round(v, 6) for v in (bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax)))
            return out

        before, names = shapes(self.proj.doc), sorted(o.Name for o in self.proj.doc.Objects)
        path = os.path.join(self.tmp, "round.FCStd")
        self.proj.save(path)
        stored = zipfile.ZipFile(path).namelist()
        self.assertTrue([n for n in stored if n.endswith(".Shape.bin")], stored)
        self.assertFalse([n for n in stored if n.endswith(".Shape.brp")], stored)
        self.proj.close()
        self.proj = None
        again = Project.open(path)
        try:
            self.assertEqual(sorted(o.Name for o in again.doc.Objects), names)
            self.assertEqual(shapes(again.doc), before)
            self.assertIn("Op_Preview", before)
        finally:
            again.close()

    def test_user_choice_kept(self):
        """BREP texte choisi par l'utilisateur : gardé pendant et après l'enregistrement."""
        self.grp.SetBool("SaveBinaryBrep", False)
        self._preview(self.proj.doc)
        values, names, _path = self._save_seen(self.proj.doc, "b.FCStd")
        self.assertEqual(values, [False])
        self.assertIs(_binary(), False)
        self.assertIn("Op_Preview.Shape.brp", names)

    def test_other_documents_untouched(self):
        """Document qui n'est pas un projet Fraiz : réglage de FreeCAD inchangé."""
        doc = FreeCAD.newDocument("G3Other")
        try:
            values, _names, _path = self._save_seen(doc, "c.FCStd")
            self.assertEqual(values, [None])
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_saving_message_translated(self):
        """Message de la barre d'état pendant l'enregistrement : traduit."""
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "cam2027", "i18n", "fr.json"), encoding="utf-8") as fp:
            fr = json.load(fp)
        self.assertTrue("Saving the project..." in fr)


if __name__ == "__main__":
    unittest.main()
