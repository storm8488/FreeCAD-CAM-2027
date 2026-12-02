# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, lot G2 (Astra C062 et C055).

C062 : à la réouverture d'un projet 4 axes, le parcours brut de l'opération enroulée (``CAM2027Wrap``, masqué à
sa création : la vue des parcours de FreeCAD ignore A, l'aperçu « (aperçu) » le remplace) réapparaissait : des
dizaines de silhouettes orange/rouges autour du brut. Relevé dans FreeCAD avec interface (profil isolé, copie de
``astra-s5.FCStd``), avec et sans FZ10 : enregistré masqué (fichier : Visibility false côté App et vue), le
fournisseur de vue repasse à visible pendant la lecture (``Document.Restoring``), sans code Python dans la pile
(FreeCAD, au moment où l'ouverture d'une forme de fraise réactive le document). Correctif : un observateur de vue
remasque le parcours brut d'une opération enroulée rendue visible pendant la lecture, une fois la lecture finie.

C055 : pendant et après l'ajout d'une ébauche 4 axes avec la fraise boule conique (T11), les cotes passaient en
pouces. La forme ``taperedballnose.fcstd`` de FreeCAD est enregistrée en « Imperial decimal » ; ouverte cachée
pendant une transaction Fraiz (fermeture différée, ``undo.transaction``), elle devenait le document actif et
FreeCAD appliquait son système d'unités à toute l'application, sans le rendre au retour sur le projet (relevé avec
interface : 10 mm affichés « 0,39 in » après la transaction). Correctif : la transaction rend le système d'unités
du projet dès l'ouverture et la fermeture d'un document de travail, et à sa fin.
"""

import os
import unittest

import FreeCAD


class _Doc(object):
    def __init__(self, name, restoring):
        self.Name = name
        self.Restoring = restoring

    def getObject(self, name):
        return self.objects.get(name)


class _Obj(object):
    def __init__(self, doc, name, op=True):
        self.Document = doc
        self.Name = name
        self.ViewObject = None
        if op:
            self.ToolController = None  # opération ; l'aperçu (Part::Feature) n'en a pas


class _View(object):
    def __init__(self, obj, visible):
        self.Object = obj
        self.Visibility = visible
        obj.ViewObject = self


class TestRawWrapPathHiddenAfterReopen(unittest.TestCase):
    def _setup(self, restoring, name="CAM2027Wrap001", op=True):
        from cam2027.gui import rawpath

        doc = _Doc("G2doc", restoring)
        obj = _Obj(doc, name, op)
        doc.objects = {name: obj}
        vo = _View(obj, True)
        self.addCleanup(rawpath._pending.clear)
        return rawpath, doc, vo

    def test_shown_while_reading_is_hidden_after(self):
        rawpath, doc, vo = self._setup(restoring=True)
        guard = rawpath.RawPathGuard()
        guard.slotChangedObject(vo, "Visibility")
        rawpath.hide_pending({doc.Name: doc}, retry=False)  # lecture pas finie : on attend
        self.assertTrue(vo.Visibility)
        doc.Restoring = False
        rawpath.hide_pending({doc.Name: doc}, retry=False)
        self.assertFalse(vo.Visibility)

    def test_user_toggle_is_kept(self):
        rawpath, doc, vo = self._setup(restoring=False)
        rawpath.RawPathGuard().slotChangedObject(vo, "Visibility")
        rawpath.hide_pending({doc.Name: doc}, retry=False)
        self.assertTrue(vo.Visibility)

    def test_preview_stays_shown(self):
        # relevé avec interface : « CAM2027Wrap_Preview » commence aussi par le préfixe, il restait masqué
        rawpath, doc, vo = self._setup(restoring=True, name="CAM2027Wrap_Preview", op=False)
        rawpath.RawPathGuard().slotChangedObject(vo, "Visibility")
        doc.Restoring = False
        rawpath.hide_pending({doc.Name: doc}, retry=False)
        self.assertTrue(vo.Visibility)

    def test_other_operations_untouched(self):
        rawpath, doc, vo = self._setup(restoring=True, name="Pocket001")
        rawpath.RawPathGuard().slotChangedObject(vo, "Visibility")
        doc.Restoring = False
        rawpath.hide_pending({doc.Name: doc}, retry=False)
        self.assertTrue(vo.Visibility)


def _schema_index(doc):
    return doc.getEnumerationsOfProperty("UnitSystem").index(doc.UnitSystem)


class TestUnitsKeptAroundToolShape(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("G2units")
        self.addCleanup(self._close)
        self.before = FreeCAD.Units.getSchema()
        self.addCleanup(FreeCAD.Units.setSchema, self.before)
        self.shape = os.path.join(FreeCAD.getHomePath(), "Mod", "CAM", "Tools", "Shape", "taperedballnose.fcstd")
        if not os.path.isfile(self.shape):
            self.skipTest("forme taperedballnose.fcstd absente")

    def _close(self):
        for name in list(FreeCAD.listDocuments()):
            if name == "G2units" or name.startswith("taperedballnose"):
                FreeCAD.closeDocument(name)

    def test_imperial_tool_shape_inside_transaction(self):
        from cam2027.project import undo

        project_schema = _schema_index(self.doc)
        seen = []
        with undo.transaction(self.doc, "G2"):
            tmp = FreeCAD.openDocument(self.shape, hidden=True)
            self.assertEqual(_schema_index(tmp), 3)  # « Imperial decimal » enregistré dans la forme de FreeCAD
            # FreeCAD avec interface applique ici le système du document de travail à l'application ET l'écrit dans
            # le projet (relevé : « Main.UnitSystem » passé à « Imperial ») ; sans interface, on le reproduit
            FreeCAD.Units.setSchema(_schema_index(tmp))
            self.doc.UnitSystem = tmp.UnitSystem
            FreeCAD.setActiveDocument(self.doc.Name)
            FreeCAD.closeDocument(tmp.Name)  # différée par la transaction
            seen.append((FreeCAD.Units.getSchema(), _schema_index(self.doc)))
        self.assertEqual(seen, [(project_schema, project_schema)])
        self.assertEqual(_schema_index(self.doc), project_schema)
        self.assertEqual(FreeCAD.Units.getSchema(), project_schema)
        self.assertEqual(FreeCAD.Units.Quantity("10 mm").getUserPreferred()[2], "mm")


if __name__ == "__main__":
    unittest.main()
