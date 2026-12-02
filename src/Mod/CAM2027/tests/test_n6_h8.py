# SPDX-License-Identifier: LGPL-2.1-or-later
"""[H8] Nuit 6, constats Astra (cosmétiques) : message d'état du cœur en français (C059), étiquettes françaises des
objets importés (C098) et du brut (C068), phrase d'avertissement en majuscule avec icône d'avertissement (C080, C086),
menu de forme du brut dans la fenêtre (C070), fenêtre de progression assez large (C071), projet jamais enregistré
« non enregistré » (C065), choix d'opération visible (C077), Modifier sans sélection (C076)."""

import os
import tempfile
import types
import unittest
import unittest.mock

import FreeCAD

from cam2027 import i18n
from test_nuit4_n3 import _ProjectCase, _app


class _French(unittest.TestCase):
    def setUp(self):
        super(_French, self).setUp()
        previous = i18n.language()
        i18n.set_language("fr")
        self.addCleanup(i18n.set_language, previous)


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestStatusMessage(_French):
    """C059 : « Importing project files... » est écrit par le cœur sans tr() : aucun traducteur ne l'atteint."""

    def test_core_message_shown_in_french(self):
        from cam2027.gui.qt import QtWidgets

        bar = QtWidgets.QStatusBar()
        self.addCleanup(bar.deleteLater)
        self.addCleanup(setattr, i18n, "_status_hooked", None)
        label = QtWidgets.QLabel(bar)  # comme l'étiquette d'action de FreeCAD 1.1 (MainWindow::showMessage)
        bar.addWidget(label, 1)
        self.assertTrue(i18n.install_status_translator(bar))
        bar.show()
        label.setText("Importing project files...")
        label.grab()  # peinture : le texte est réécrit juste avant
        self.assertEqual(label.text(), "Importation des fichiers du projet...")
        bar.showMessage("Importing project files...")
        self.assertEqual(bar.currentMessage(), "Importation des fichiers du projet...")
        bar.showMessage("Autre message")
        self.assertEqual(bar.currentMessage(), "Autre message")

    def test_nothing_in_english(self):
        from cam2027.gui.qt import QtWidgets

        i18n.set_language("en")
        bar = QtWidgets.QStatusBar()
        self.addCleanup(bar.deleteLater)
        self.assertFalse(i18n.install_status_translator(bar))
        bar.showMessage("Importing project files...")
        self.assertEqual(bar.currentMessage(), "Importing project files...")

    def test_translator_installed_before_the_standalone_block(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "InitGui.py"), encoding="utf-8").read()
        import ast

        ast.parse(src)  # InitGui.py n'est jamais importé par les tests : au moins qu'il se compile
        self.assertLess(src.index("install_core_translator()"), src.index("if standalone.is_standalone() and not"))


class TestImportedLabels(_French):
    def test_generated_names_become_french(self):
        from cam2027.project.importers import french_vector_label as f

        self.assertEqual(f("Circle"), "Cercle")
        self.assertEqual(f("Path_w"), "Tracé w")
        self.assertEqual(f("Rectangle001"), "Rectangle 001")
        self.assertIsNone(f("sign"))  # identifiant du fichier : conservé
        self.assertIsNone(f("Pathologie"))

    def test_svg_import_labels_french_but_names_unchanged(self):
        from cam2027.project import importers

        doc = FreeCAD.newDocument("H8Svg")
        self.addCleanup(FreeCAD.closeDocument, doc.Name)
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="50mm" height="30mm" viewBox="0 0 50 30">'
               '<circle cx="10" cy="10" r="5"/><rect x="20" y="5" width="20" height="10"/></svg>')
        path = os.path.join(tempfile.mkdtemp(), "dessin.svg")
        with open(path, "w", encoding="utf-8") as fp:
            fp.write(svg)
        res = importers.import_file(doc, path)
        labels = sorted(o.Label for o in res.objects)
        self.assertNotIn("Circle", labels, labels)
        self.assertTrue(any(l.startswith("Cercle") for l in labels), labels)
        self.assertTrue(all(not o.Name.startswith(("Cercle", "Tracé")) for o in res.objects))


class TestStockLabel(_French, _ProjectCase):
    def test_stock_label_is_french(self):
        from cam2027.project import stock

        stock.set_stock(self.job, {"kind": "box_margins", "xy": 3.0, "z_top": 0.0, "z_bottom": 0.0})
        self.assertEqual(self.job.Stock.Label, "Brut")


class TestWarnings(_French):
    def test_cut_length_messages_start_with_capital(self):
        catalog = i18n._load_catalog()
        keys = [k for k in catalog if k.startswith(("the part goes {n:.1f}", "operation {op}: the part goes"))]
        self.assertGreaterEqual(len(keys), 4)
        for key in keys:
            self.assertTrue(catalog[key][:1].isupper(), catalog[key][:30])

    @unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
    def test_box_uses_the_warning_icon(self):
        from cam2027.gui import commands
        from cam2027.gui.qt import QtWidgets

        owner = QtWidgets.QWidget()
        self.addCleanup(owner.deleteLater)
        box = commands.warnings_box(["Usinage 4 axes : la fraise passe à 2 mm du mors"], parent=owner)
        self.assertEqual(box.icon(), QtWidgets.QMessageBox.Warning)


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestWidgets(_French):
    def test_stock_shape_popup_stays_inside_the_window(self):
        from cam2027.gui.preparepages import WindowFitCombo
        from cam2027.gui.qt import QtWidgets

        win = QtWidgets.QWidget()
        win.setGeometry(100, 100, 900, 300)
        combo = WindowFitCombo(win)
        combo.addItem("Panneau sous le dessin 2D (dessus à Z 0)")
        combo.setGeometry(800, 20, 90, 24)
        win.show()
        self.addCleanup(win.deleteLater)
        _app().processEvents()
        combo.showPopup()
        _app().processEvents()
        popup = combo.view().window()
        self.assertGreater(popup.width(), combo.width())  # le cas du constat : menu plus large que la liste
        self.assertLessEqual(popup.frameGeometry().right(), win.frameGeometry().right())
        combo.hidePopup()

    def test_checked_family_button_is_highlighted(self):
        from cam2027.gui import theme

        self.assertIn("QToolButton[family]:checked", theme.stylesheet())

    def test_unsaved_project_is_marked_not_saved(self):
        from cam2027.gui import shell
        from cam2027.gui.qt import QtWidgets

        doc = FreeCAD.newDocument("H8Unsaved")
        self.addCleanup(FreeCAD.closeDocument, doc.Name)
        label = QtWidgets.QLabel()
        self.addCleanup(label.deleteLater)
        fake = types.SimpleNamespace(mw=types.SimpleNamespace(isWindowModified=lambda: False), project_label=label)
        with unittest.mock.patch.object(FreeCAD, "ActiveDocument", doc, create=True):
            shell.Shell.refresh_project_label(fake)
        self.assertIn("non enregistré", label.text())

    def test_edit_without_selection_gives_a_hint(self):
        from cam2027.gui.navigator import Navigator
        from cam2027.gui.qt import QtWidgets

        with unittest.mock.patch.object(Navigator, "refresh"):
            nav = Navigator()
        self.addCleanup(nav.deleteLater)
        proj = types.SimpleNamespace(doc=None)
        with unittest.mock.patch("cam2027.gui.navigator.state.active_project", return_value=proj), \
                unittest.mock.patch.object(Navigator, "_hint_no_selection") as hint:
            self.assertEqual(nav._selected(), (None, None))
            hint.assert_called_once()
            hint.reset_mock()
            self.assertEqual(nav._selected(quiet=True), (None, None))
            hint.assert_not_called()


if __name__ == "__main__":
    unittest.main()
