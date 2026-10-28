# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux N5 (nuit 4) : finitions d'interface et import.

- import DXF : une seule étape d'annulation même quand le post-traitement de Draft ouvre sa propre
  transaction (T2-9) ; ce qui est fait après (traits réunis, calques) reste dans la même étape ;
- navigateur Usiner à 320 px : colonnes État / Outil / Temps lisibles, noms complets en info-bulle (T2-10) ;
- import dans le brut : dépassements exacts pour un brut rond, aperçu rapide d'un gros maillage.

Les parcours dans l'interface sont dans ``gui_scenarios_n5.py``.
"""

import os
import sys
import tempfile
import types
import unittest

import FreeCAD

from cam2027.project import importers, undo


def _fake_import_dxf(nested):
    """Module ``importDXF`` factice : comme celui de FreeCAD 1.1, ``insert`` lit le fichier puis lance
    ``DxfDraftPostProcessor(doc, objets, mode).run()`` qui ouvre et ferme sa propre transaction."""
    import Part

    mod = types.ModuleType("importDXF")

    class DxfDraftPostProcessor(object):
        def __init__(self, doc, new_objects, import_mode):
            self.doc, self.all_imported_objects, self.import_mode = doc, new_objects, import_mode

        def run(self):
            if nested:
                self.doc.openTransaction("DXF Post-processing")
            try:
                for o in list(self.all_imported_objects):
                    new = self.doc.addObject("Part::Feature", o.Name + "_draft")
                    new.Shape = o.Shape
                    self.doc.removeObject(o.Name)
            finally:
                if nested:
                    self.doc.commitTransaction()

    def insert(path, docname):
        doc = FreeCAD.getDocument(docname)
        before = set(doc.Objects)
        for i, (a, b) in enumerate((((0, 0, 0), (10, 0, 0)), ((10, 0, 0), (10, 5, 0)))):
            doc.addObject("Part::Feature", "Line%d" % i).Shape = Part.makeLine(a, b)
        mod.DxfDraftPostProcessor(doc, set(doc.Objects) - before, 2).run()

    mod.DxfDraftPostProcessor = DxfDraftPostProcessor
    mod.insert = insert
    return mod


class TestDxfOneUndoStep(unittest.TestCase):
    """T2-9 : « Importer » (une transaction CAM2027) puis Ctrl+Z : tout l'import disparaît en une étape, y
    compris ce qui est fait après le post-traitement de Draft (traits réunis)."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("N5DxfUndo")
        self.doc.UndoMode = 1  # en console, l'annulation est coupée par défaut
        self.grp = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Draft")
        self.saved = self.grp.GetBool("dxfShowDialog", True)
        self.real = sys.modules.get("importDXF")
        self.gui = FreeCAD.GuiUp
        FreeCAD.GuiUp = True
        fd, self.path = tempfile.mkstemp(suffix=".dxf")
        os.close(fd)

    def tearDown(self):
        FreeCAD.GuiUp = self.gui
        if self.real is not None:
            sys.modules["importDXF"] = self.real
        else:
            sys.modules.pop("importDXF", None)
        self.grp.SetBool("dxfShowDialog", self.saved)
        FreeCAD.closeDocument(self.doc.Name)
        os.remove(self.path)

    def _import(self, nested):
        sys.modules["importDXF"] = _fake_import_dxf(nested)
        doc = self.doc
        with undo.transaction(doc, "Import model / drawing"):
            res = importers.import_file(doc, self.path)
            doc.addObject("Part::Feature", "AfterImport")  # comme les calques notés après l'import
        return res

    def test_one_step_with_nested_draft_transaction(self):
        res = self._import(nested=True)
        self.assertEqual(res.kind, "vector")
        names = [o.Name for o in self.doc.Objects]
        self.assertIn("AfterImport", names)
        self.assertEqual(self.doc.UndoCount, 1, list(self.doc.UndoNames))
        self.doc.undo()
        self.assertEqual([o.Name for o in self.doc.Objects], [])
        self.doc.redo()
        self.assertEqual(sorted(o.Name for o in self.doc.Objects), sorted(names))

    def test_one_step_without_nested_transaction(self):
        self._import(nested=False)
        self.assertEqual(self.doc.UndoCount, 1, list(self.doc.UndoNames))
        self.doc.undo()
        self.assertEqual([o.Name for o in self.doc.Objects], [])


if __name__ == "__main__":
    unittest.main()
