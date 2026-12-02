# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, FZ4 : « Enregistrer sous » d'un projet 4 axes sur la carpe koï figeait Fraiz 6,4 s (Astra C023).

Mesuré en console (``tests/bench_n6_fz4_save.py`` : brut rond Ø50 × 200, carpe, ébauche 4 axes à la boule de 6 mm,
contrôle matière) : 5,6 s d'enregistrement, dont ~3,6 s de compression. FreeCAD 1.1.4 compresse le projet au niveau
7 par défaut (``CompressionLevel``) ; ses 100 Mo (triangles du maillage, aperçu du parcours, G-code) se compressent
presque aussi bien au niveau 1 (31,5 Mo au lieu de 33,7) en 1,9 s au lieu de 5,6.

Correctif : pendant l'enregistrement d'un projet Fraiz, compression au niveau 1 si l'utilisateur n'a pas choisi de
niveau ; sa préférence est rétablie (absente) ensuite. Un niveau choisi par l'utilisateur est gardé."""

import os
import shutil
import tempfile
import unittest
import zipfile

import FreeCAD

PARAMS = "User parameter:BaseApp/Preferences/Document"


def _level():
    g = FreeCAD.ParamGet(PARAMS)
    a, b = g.GetInt("CompressionLevel", -1), g.GetInt("CompressionLevel", -2)
    return a if a == b else None  # None : jamais réglé


class _Seen(object):
    def __init__(self):
        self.levels = []

    def slotStartSaveDocument(self, doc, filename):
        self.levels.append(_level())


class TestFastProjectSave(unittest.TestCase):
    def setUp(self):
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        self.grp = FreeCAD.ParamGet(PARAMS)
        self.saved = _level()
        self.grp.RemInt("CompressionLevel")
        self.tmp = tempfile.mkdtemp(prefix="fz4-")
        self.proj = Project.create("FZ4Save", starter_library())

    def tearDown(self):
        self.proj.close()
        if self.saved is None:
            self.grp.RemInt("CompressionLevel")
        else:
            self.grp.SetInt("CompressionLevel", self.saved)
        shutil.rmtree(self.tmp, ignore_errors=True)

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
        self.assertTrue(zipfile.is_zipfile(path))
        return seen.levels

    def test_fraiz_project_saved_with_fast_compression(self):
        """Projet Fraiz, aucun niveau choisi : compression 1 pendant l'enregistrement, préférence absente après."""
        self.assertEqual(self._save_seen(self.proj.doc, "a.FCStd"), [1])
        self.assertIsNone(_level())

    def test_project_save_installs_it(self):
        """``Project.save`` (console) passe aussi par l'enregistrement rapide."""
        seen = _Seen()
        self.proj.save(os.path.join(self.tmp, "first.FCStd"))  # installe l'observateur de Fraiz s'il manque
        FreeCAD.addDocumentObserver(seen)
        try:
            self.proj.save(os.path.join(self.tmp, "b.FCStd"))
        finally:
            FreeCAD.removeDocumentObserver(seen)
        self.assertEqual(seen.levels, [1])
        self.assertIsNone(_level())

    def test_user_level_kept(self):
        """Niveau choisi par l'utilisateur : gardé pendant et après l'enregistrement."""
        self.grp.SetInt("CompressionLevel", 7)
        self.assertEqual(self._save_seen(self.proj.doc, "c.FCStd"), [7])
        self.assertEqual(_level(), 7)

    def test_other_documents_untouched(self):
        """Document qui n'est pas un projet Fraiz : réglage de FreeCAD inchangé."""
        doc = FreeCAD.newDocument("FZ4Other")
        try:
            self.assertEqual(self._save_seen(doc, "d.FCStd"), [None])
        finally:
            FreeCAD.closeDocument(doc.Name)


if __name__ == "__main__":
    unittest.main()
