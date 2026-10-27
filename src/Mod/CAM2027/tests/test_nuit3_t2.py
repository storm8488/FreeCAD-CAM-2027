# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux T2 (nuit 3) : l'interface comme un utilisateur.

- import DXF dans l'interface : la boîte « Importation des fichiers DXF » de FreeCAD n'est pas ouverte, la
  préférence de l'utilisateur est rendue ;
- liste des opérations au clavier : Entrée ouvre, Suppr supprime (et passe avant le raccourci Suppr de
  FreeCAD), Alt+Haut / Alt+Bas inchangés.

Les parcours complets (éditeur et Ctrl+Z, clavier réel, enregistrer / rouvrir, captures) sont dans
``gui_scenarios_t2.py``.
"""

import os
import sys
import tempfile
import types
import unittest

import FreeCAD

from cam2027.project import importers


def _app():
    """QApplication hors écran, ou None si FreeCADCmd ne peut pas en ouvrir une."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from cam2027.gui.qt import QtWidgets

        return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    except Exception:
        return None


class TestDxfDialog(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("T2Dxf")
        self.grp = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Draft")
        self.saved = self.grp.GetBool("dxfShowDialog", True)
        self.seen = []

        def insert(path, docname):
            import Part

            self.seen.append(self.grp.GetBool("dxfShowDialog", True))
            doc = FreeCAD.getDocument(docname)
            doc.addObject("Part::Feature", "Line").Shape = Part.makeLine((0, 0, 0), (10, 0, 0))

        self.fake = types.ModuleType("importDXF")
        self.fake.insert = insert
        self.real = sys.modules.get("importDXF")
        sys.modules["importDXF"] = self.fake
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

    def test_no_import_mode_dialog(self):
        """Profil neuf (préférence absente = boîte montrée) : pendant l'import, la boîte est coupée ; après,
        la préférence de l'utilisateur revient (vu en échec : la boîte modale bloquait l'import)."""
        for user_choice in (True, False):
            self.grp.SetBool("dxfShowDialog", user_choice)
            res = importers.import_file(self.doc, self.path)
            self.assertEqual(res.kind, "vector")
            self.assertEqual(self.seen[-1], False)
            self.assertEqual(self.grp.GetBool("dxfShowDialog", not user_choice), user_choice)


#: rectangle en 4 LINE (export courant d'un logiciel de CAO), un trait isolé, un cercle
DXF_LINES = "0\nSECTION\n2\nENTITIES\n" + "".join(
    "0\nLINE\n8\n0\n10\n%s\n20\n%s\n30\n0.0\n11\n%s\n21\n%s\n31\n0.0\n" % seg
    for seg in ((0, 0, 60, 0), (60, 0, 60, 40), (0, 40, 60, 40), (0, 40, 0, 0), (100, 0, 140, 0))) + \
    "0\nCIRCLE\n8\n0\n10\n90.0\n20\n20.0\n30\n0.0\n40\n12.0\n0\nENDSEC\n0\nEOF\n"


class TestDxfLines(unittest.TestCase):
    """Un rectangle DXF en 4 traits devient un contour fermé (vu en échec : 4 objets d'une arête, contour en
    échec sans message dans t2-imports) ; le trait isolé et le cercle restent tels quels."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("T2DxfLines")
        fd, self.path = tempfile.mkstemp(suffix=".dxf")
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write(DXF_LINES)

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)
        os.remove(self.path)

    def test_rectangle_of_lines_is_one_closed_contour(self):
        res = importers.import_file(self.doc, self.path)
        shapes = [o.Shape for o in res.objects if getattr(o, "Shape", None) is not None and o.Shape.Edges]
        closed = [s for s in shapes if len(s.Edges) == 4 and s.Wires and s.Wires[0].isClosed()]
        self.assertEqual(len(closed), 1, [(len(s.Edges), [w.isClosed() for w in s.Wires]) for s in shapes])
        self.assertAlmostEqual(closed[0].BoundBox.XLength, 60.0, places=6)
        singles = sorted(round(s.Edges[0].Length, 3) for s in shapes if len(s.Edges) == 1)
        self.assertEqual(singles, [40.0, round(2 * 3.141592653589793 * 12, 3)])
        self.assertEqual(sum(len(s.Edges) for s in shapes), 6)  # rien de perdu
        names = {o.Name for o in self.doc.Objects}
        self.assertTrue(all(o.Name in names for o in res.objects))

    def test_join_keeps_unconnected_lines(self):
        import Part

        a = self.doc.addObject("Part::Feature", "A")
        a.Shape = Part.makeLine((0, 0, 0), (10, 0, 0))
        b = self.doc.addObject("Part::Feature", "B")
        b.Shape = Part.makeLine((20, 0, 0), (30, 0, 0))
        out = importers.join_line_chains(self.doc, [a, b])
        self.assertEqual(sorted(o.Name for o in out), ["A", "B"])


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestOperationListKeys(unittest.TestCase):
    def setUp(self):
        from cam2027.gui.qt import QtCore, QtGui, QtWidgets
        from cam2027.gui.panels import _OperationTree

        self.QtCore, self.QtGui = QtCore, QtGui
        self.calls = []
        self.tree = _OperationTree(lambda name, rank: self.calls.append(("move", name, rank)))
        self.tree.on_activate = lambda: self.calls.append("open")
        self.tree.on_delete = lambda: self.calls.append("delete")
        for name in ("A", "B"):
            item = QtWidgets.QTreeWidgetItem([name])
            item.setData(0, QtCore.Qt.UserRole, name)
            item.setFlags(item.flags() | QtCore.Qt.ItemIsDragEnabled)
            self.tree.addTopLevelItem(item)
        self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def _key(self, key, mods=None):
        QtCore, QtGui = self.QtCore, self.QtGui
        mods = mods if mods is not None else QtCore.Qt.NoModifier
        self.tree.keyPressEvent(QtGui.QKeyEvent(QtCore.QEvent.KeyPress, key, mods))

    def test_enter_opens_delete_deletes(self):
        Qt = self.QtCore.Qt
        self._key(Qt.Key_Return)
        self._key(Qt.Key_Enter, Qt.KeypadModifier)
        self._key(Qt.Key_Delete)
        self.assertEqual(self.calls, ["open", "open", "delete"])
        self._key(Qt.Key_Down, Qt.AltModifier)
        self.assertEqual(self.calls[-1], ("move", "A", 1))
        self._key(Qt.Key_Delete, Qt.ShiftModifier)  # autre combinaison : comportement Qt habituel
        self.assertEqual(len(self.calls), 4)

    def test_delete_wins_over_freecad_shortcut(self):
        """Suppr est aussi Std_Delete dans FreeCAD (objet retiré sans passer par le projet) : la liste qui a une
        opération courante le garde pour elle (ShortcutOverride accepté)."""
        QtCore, QtGui = self.QtCore, self.QtGui
        ev = QtGui.QKeyEvent(QtCore.QEvent.ShortcutOverride, QtCore.Qt.Key_Delete, QtCore.Qt.NoModifier)
        ev.ignore()
        self.assertTrue(self.tree.event(ev))
        self.assertTrue(ev.isAccepted())
        self.tree.setCurrentItem(None)
        ev = QtGui.QKeyEvent(QtCore.QEvent.ShortcutOverride, QtCore.Qt.Key_Delete, QtCore.Qt.NoModifier)
        ev.ignore()
        self.tree.event(ev)
        self.assertFalse(ev.isAccepted())  # rien de choisi : le raccourci de FreeCAD reste libre


if __name__ == "__main__":
    unittest.main()
