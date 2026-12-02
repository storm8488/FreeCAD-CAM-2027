# SPDX-License-Identifier: LGPL-2.1-or-later
"""Matin nuit 6, lot H5 (Astra C095) : projet 4 axes marqué modifié (« * », « non enregistré ») juste après sa
réouverture, sans action de l'utilisateur.

Relevé avec interface (profil isolé, copie de ``astra-m1.FCStd``, observateurs App et Gui) : la lecture finie, le
document est bien « enregistré » ; il repasse à modifié quand [G2] ``rawpath.hide_pending`` remasque le parcours
brut de l'opération enroulée (``ViewObject.Visibility = False`` : FreeCAD marque le document modifié pour tout
changement d'une propriété de vue). En plus, la reconstruction [F8] de la surface allégée était lancée deux fois :
pendant la première (processus de calcul), ``keep_gui_alive`` rafraîchit le panneau, qui relit le projet
(``Project.from_document``) et relance ``restore_light_surface`` sur la même surface encore vide (~30 s de plus à
l'ouverture de la carpe) ; la reconstruction extérieure relisait alors l'indicateur « modifié » déjà faussé."""

import unittest

from tests import test_n6_f8


class _GuiDoc(object):
    Modified = False


class _Doc(object):
    def __init__(self, name):
        self.Name = name
        self.Restoring = True
        self.objects = {}

    def getObject(self, name):
        return self.objects.get(name)


class _Obj(object):
    def __init__(self, doc, name):
        self.Document = doc
        self.Name = name
        self.ToolController = None  # opération enroulée (l'aperçu n'en a pas)
        doc.objects[name] = self


class _View(object):
    """Fournisseur de vue : comme FreeCAD, tout changement de propriété de vue marque le document modifié."""

    def __init__(self, obj, gdoc):
        self.Object = obj
        self._gdoc = gdoc
        self._visible = True
        obj.ViewObject = self

    @property
    def Visibility(self):
        return self._visible

    @Visibility.setter
    def Visibility(self, value):
        self._visible = value
        self._gdoc.Modified = True


class TestRawPathHiddenKeepsSavedState(unittest.TestCase):
    def test_hiding_after_reading_does_not_mark_modified(self):
        from cam2027.gui import rawpath

        doc = _Doc("H5doc")
        gdoc = _GuiDoc()
        vo = _View(_Obj(doc, "CAM2027Wrap"), gdoc)
        saved = rawpath._gui_document
        rawpath._gui_document = lambda d: gdoc if d is doc else None
        self.addCleanup(setattr, rawpath, "_gui_document", saved)
        self.addCleanup(rawpath._pending.clear)
        rawpath.RawPathGuard().slotChangedObject(vo, "Visibility")
        doc.Restoring = False
        rawpath.hide_pending({doc.Name: doc}, retry=False)
        self.assertFalse(vo.Visibility)
        self.assertFalse(gdoc.Modified)

    def test_modified_project_stays_modified(self):
        from cam2027.gui import rawpath

        doc = _Doc("H5doc2")
        gdoc = _GuiDoc()
        gdoc.Modified = True
        vo = _View(_Obj(doc, "CAM2027Wrap"), gdoc)
        saved = rawpath._gui_document
        rawpath._gui_document = lambda d: gdoc if d is doc else None
        self.addCleanup(setattr, rawpath, "_gui_document", saved)
        self.addCleanup(rawpath._pending.clear)
        rawpath.RawPathGuard().slotChangedObject(vo, "Visibility")
        doc.Restoring = False
        rawpath.hide_pending({doc.Name: doc}, retry=False)
        self.assertFalse(vo.Visibility)
        self.assertTrue(gdoc.Modified)


class TestLightSurfaceRebuiltOnce(unittest.TestCase):
    """Reconstruction relancée pendant qu'elle tourne (rafraîchissement de l'interface) : un seul calcul."""

    setUp = test_n6_f8.TestRebuildWorkers.setUp
    tearDown = test_n6_f8.TestRebuildWorkers.tearDown
    _saved = test_n6_f8.TestRebuildWorkers._saved

    def test_nested_restore_does_not_rebuild_again(self):
        import FreeCAD

        path, sname, faces = self._saved("F8WorkH5")
        importers = self.importers
        nested = []

        def workers(mesh, tol):
            self.fake.calls.append(mesh.CountFacets)
            if len(self.fake.calls) == 1:  # keep_gui_alive -> rafraîchissement -> Project.from_document
                nested.append(importers.restore_light_surface(surf))
            points, facets = mesh.Topology
            return importers._surface_from_topology(points, facets, tol)

        self.fake.surface = workers
        doc = FreeCAD.openDocument(path)
        surf = doc.getObject(sname)
        self.assertTrue(importers.restore_light_surface(surf))
        self.assertEqual(self.fake.calls, [faces])
        self.assertEqual(nested, [False])
        self.assertEqual(surf.Shape.countElement("Face"), faces)
        self.assertFalse(importers.restore_light_surface(surf))  # remise : rien à refaire


class _Dock(object):
    def __init__(self, width):
        self.w = width
        self.visible = True

    def isVisible(self):
        return self.visible

    def width(self):
        return self.w

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False


class _Area(object):
    def __init__(self):
        self.windows = []

    def subWindowList(self):
        return self.windows


class _MainWindow(object):
    def __init__(self, area):
        self.area = area

    def findChild(self, _cls):
        return self.area


class _Timer(object):
    @staticmethod
    def singleShot(_ms, fn):
        fn()


class _QtCore(object):
    QTimer = _Timer


class TestNavigatorWidthKeptAcrossReopen(unittest.TestCase):
    """Astra C096 : projet fermé (accueil, panneaux masqués) puis rouvert : le Navigateur revenait à sa largeur
    de départ, colonnes coupées (« Opéra », « Éb... ») ; il reprend la largeur qu'il avait."""

    def test_width_restored(self):
        import FreeCAD

        from cam2027.gui import shell

        saved = shell.QtCore
        shell.QtCore = _QtCore
        self.addCleanup(setattr, shell, "QtCore", saved)
        area = _Area()
        me = type("FakeShell", (object,), {})()
        me.standalone = True
        me.mw = _MainWindow(area)
        me.nav_dock = _Dock(440)
        me.insp_dock = _Dock(360)
        me.insp_dock.visible = False
        me._nav_sized = True  # premier projet de la session déjà dimensionné
        sizes = []

        def resize(dock, width):
            dock.w = width
            sizes.append(width)

        me._resize_dock = resize
        me._sync_toggles = lambda: None
        shell.Shell.refresh_visibility(me)  # aucun document : accueil
        self.assertFalse(me.nav_dock.visible)
        me.nav_dock.w = 320  # Qt rend au panneau sa largeur de départ
        doc = FreeCAD.newDocument("H5nav")
        self.addCleanup(FreeCAD.closeDocument, doc.Name)
        area.windows = [object()]
        shell.Shell.refresh_visibility(me)
        self.assertTrue(me.nav_dock.visible)
        self.assertEqual(sizes, [440])
        self.assertEqual(me.nav_dock.width(), 440)
        shell.Shell.refresh_visibility(me)  # rafraîchissements suivants : largeur de l'utilisateur non touchée
        self.assertEqual(sizes, [440])


if __name__ == "__main__":
    unittest.main()
