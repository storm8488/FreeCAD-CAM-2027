# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, R2 : constats Astra C129 / C130 (réouverture : rien rafraîchi pendant la lecture du projet).

C128 (brut redimensionné : la pièce reste dedans) est le même constat que C126, corrigé et testé par R1
(jobsetup.apply_stock, test_n6_r1_stock.py) ; le correctif R2 de C128 n'a pas été gardé (fusion finale)."""

import unittest

import FreeCAD


class _Doc(object):
    def __init__(self, name, restoring=True):
        self.Name = name
        self.Restoring = restoring


class _GuiDoc(object):
    Modified = False


class _Timer(object):
    queue = []

    @classmethod
    def singleShot(cls, _ms, fn):
        cls.queue.append(fn)

    @classmethod
    def run(cls):
        queue, cls.queue[:] = list(cls.queue), []
        for fn in queue:
            fn()


class _QtCore(object):
    QTimer = _Timer


class TestNothingRefreshedWhileReading(unittest.TestCase):
    """C129 / C130 : réouverture de la carpe calculée, relevé avec interface (``gui_n6_r2.py``) : l'activation du
    document (``slotActivateDocument`` -> ``_document_activated`` différé de 0 ms) s'exécutait pendant la lecture
    des fichiers du projet (la barre de progression « Importation des fichiers du projet... » traite les
    événements). Le navigateur relisait alors une opération encore « Touched », sans parcours : « À calculer »,
    « 1 en attente », « Ébauche 4 axes : à recalculer ». Et FreeCAD marquait le document modifié en relisant les
    propriétés de vue (``DisplayMode`` du groupe Operations, aucun code Python dans la pile) : « * » pendant la
    lecture. L'activation et le rafraîchissement attendent la fin de la lecture ; un changement de vue pendant la
    lecture laisse le document « enregistré »."""

    def setUp(self):
        from cam2027.gui import panels, shell

        self.panels, self.shell = panels, shell
        self.doc = _Doc("R2read")
        self.calls = []
        saved = (panels.QtCore, FreeCAD.listDocuments, shell.refresh, shell.document_activated)
        panels.QtCore = _QtCore
        FreeCAD.listDocuments = lambda: {self.doc.Name: self.doc}
        shell.refresh = lambda: self.calls.append("refresh")
        shell.document_activated = lambda doc: self.calls.append("activated")

        def restore():
            panels.QtCore, FreeCAD.listDocuments, shell.refresh, shell.document_activated = saved
            _Timer.queue[:] = []
            panels._after_reading[:] = []

        self.addCleanup(restore)

    def test_refresh_waits_for_the_end_of_reading(self):
        self.panels.refresh_project_panel()
        self.panels.refresh_project_panel()
        self.assertEqual(self.calls, [])
        _Timer.run()  # toujours en lecture : rien, nouvel essai programmé
        self.assertEqual(self.calls, [])
        self.assertEqual(len(_Timer.queue), 1)
        self.doc.Restoring = False
        _Timer.run()
        self.assertEqual(self.calls, ["refresh"])  # une seule fois

    def test_document_activation_waits_for_the_end_of_reading(self):
        from cam2027.gui import state

        saved = state.active_project
        state.active_project = lambda: None
        self.addCleanup(setattr, state, "active_project", saved)
        self.panels._document_activated()
        self.assertEqual(self.calls, [])
        self.doc.Restoring = False
        _Timer.run()
        self.assertEqual(self.calls, ["activated", "refresh"])

    def test_refresh_immediate_when_nothing_is_read(self):
        self.doc.Restoring = False
        self.panels.refresh_project_panel()
        self.assertEqual(self.calls, ["refresh"])


class _Obj(object):
    def __init__(self, doc, name):
        self.Document = doc
        self.Name = name


class _View(object):
    def __init__(self, obj):
        self.Object = obj
        self.Visibility = False


class TestViewPropertiesReadKeepSavedState(unittest.TestCase):
    """C130"""

    def guard(self, doc, gdoc):
        from cam2027.gui import rawpath

        saved = rawpath._gui_document
        rawpath._gui_document = lambda d: gdoc if d is doc else None
        self.addCleanup(setattr, rawpath, "_gui_document", saved)
        return rawpath.ReadingGuard()

    def test_view_property_read_during_reading_keeps_saved(self):
        doc, gdoc = _Doc("R2view"), _GuiDoc()
        gdoc.Modified = True  # FreeCAD : propriété de vue relue -> modifié
        self.guard(doc, gdoc).slotChangedObject(_View(_Obj(doc, "Operations")), "DisplayMode")
        self.assertFalse(gdoc.Modified)

    def test_view_change_after_reading_stays_modified(self):
        doc, gdoc = _Doc("R2view2", restoring=False), _GuiDoc()
        gdoc.Modified = True
        self.guard(doc, gdoc).slotChangedObject(_View(_Obj(doc, "Operations")), "DisplayMode")
        self.assertTrue(gdoc.Modified)


if __name__ == "__main__":
    unittest.main()
