# SPDX-License-Identifier: LGPL-2.1-or-later
"""[G4] Nuit 6, constats Astra S5 (cosmétiques) : nom d'outil de démarrage en français dans la fiche (C050), filtre et
texte d'état du cœur de FreeCAD en français (C058, C059), titre de la fenêtre 4 axes (C049), barre de progression
déterminée (C053), liste d'outils en double (C056)."""

import sys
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
class TestToolNameField(_French, _ProjectCase):
    """C050 : la case « Nom » de la bibliothèque montrait « 6 mm flat end mill 2F » ; le nom enregistré ne change pas."""

    def _panel(self):
        from cam2027.gui.panels import ToolLibraryWindow

        win = ToolLibraryWindow(None)
        self.addCleanup(win.deleteLater)
        tool = next(t for t in self.user.tools.values() if t.name == "6 mm flat end mill 2F")
        self.assertTrue(win.focus_tool(tool.id))
        return win.panel, tool

    def test_name_field_is_french(self):
        panel, tool = self._panel()
        self.assertEqual(panel.f_name.text(), i18n.tr("6 mm flat end mill 2F"))
        self.assertNotIn("end mill", panel.f_name.text())

    def test_apply_keeps_stored_name_until_edited(self):
        panel, tool = self._panel()
        panel.apply_tool()
        self.assertEqual(self.user.tool(tool.id).name, "6 mm flat end mill 2F")
        panel.f_name.setText("Ma fraise")
        panel.apply_tool()
        self.assertEqual(self.user.tool(tool.id).name, "Ma fraise")


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestCoreStringsInFrench(unittest.TestCase):
    """C058 / C059 : « Supported formats » (fenêtre Ouvrir) et « Importing project files... » (barre d'état) viennent du
    cœur de FreeCAD, dont le catalogue français ne les a pas : un traducteur de Fraiz les donne en français."""

    def test_translator_translates_core_strings(self):
        from cam2027.gui.qt import QtCore

        tr = i18n.CoreStringsTranslator()
        self.assertFalse(tr.isEmpty())
        self.assertEqual(tr.translate("QObject", "Supported formats"), "Formats pris en charge")
        self.assertIn("Importation", tr.translate("Base::Sequencer", "Importing project files..."))
        self.assertIsNone(tr.translate("QObject", "Something else"))
        previous = i18n.language()
        i18n.set_language("fr")
        self.addCleanup(i18n.set_language, previous)
        self.addCleanup(i18n.remove_core_translator)
        self.assertTrue(i18n.install_core_translator())
        self.assertEqual(QtCore.QCoreApplication.translate("Gui::Dialog", "Supported formats"),
                         "Formats pris en charge")

    def test_no_translator_in_english(self):
        previous = i18n.language()
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, previous)
        self.assertFalse(i18n.install_core_translator())


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestRotaryTitle(_French, _ProjectCase):
    """C049 : le titre de la fenêtre suit l'opération choisie, pas « Usinage rotatif (4e axe continu) »."""

    def test_title_follows_strategy(self):
        from cam2027.gui.rotarydlg import RotaryDialog

        dlg = RotaryDialog(self.proj, None, kind="rotary4_rough")
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.windowTitle(), i18n.tr("4-axis roughing"))
        dlg.kind.setCurrentIndex(dlg.kind.findData("wrap_pocket"))
        self.assertEqual(dlg.windowTitle(), i18n.tr("Wrapped pocket (continuous A axis)"))

    def test_title_reaches_the_page(self):
        from cam2027.gui.dialogpage import DialogPage
        from cam2027.gui.rotarydlg import RotaryDialog

        dlg = RotaryDialog(self.proj, None, kind="rotary4_rough")
        page = DialogPage(dlg, lambda d: None)
        self.addCleanup(page.deleteLater)
        self.assertEqual(page.windowTitle(), i18n.tr("4-axis roughing"))
        dlg.kind.setCurrentIndex(dlg.kind.findData("rotary4_finish"))
        self.assertEqual(page.windowTitle(), i18n.tr("4-axis finishing"))


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestDeterminateBar(unittest.TestCase):
    """C053 : la barre montrait une animation d'attente alors que le texte donne un pourcentage."""

    def _show(self, state):
        from cam2027.gui import commands
        from cam2027.gui.qt import QtWidgets

        fake = types.ModuleType("cam2027.project.progress")
        fake.current = lambda: state
        fake.text = lambda s=None: "texte"
        b = commands.busy("Calcul...")
        b.dialog = QtWidgets.QProgressDialog("x", "Stop", 0, 0)
        self.addCleanup(b.dialog.deleteLater)
        import cam2027.project as pkg

        with unittest.mock.patch.dict(sys.modules, {"cam2027.project.progress": fake}):
            with unittest.mock.patch.object(pkg, "progress", fake, create=True):
                b.show_progress()
        return b.dialog.findChild(QtWidgets.QProgressBar)

    def test_known_percentage_fills_the_bar(self):
        bar = self._show({"label": "r", "done": 5, "total": 100, "fraction": 0.05, "shown": 0.05, "remaining": 180.0,
                          "estimate": None, "busy": False})
        self.assertEqual((bar.minimum(), bar.maximum(), bar.value()), (0, 100, 5))

    def test_busy_phase_stays_indeterminate(self):
        bar = self._show({"label": "r", "done": 0, "total": 100, "fraction": 0.0, "shown": 0.0, "remaining": None,
                          "estimate": None, "busy": True, "phase": "Maillage"})
        self.assertEqual((bar.minimum(), bar.maximum()), (0, 0))


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestToolListNotDuplicated(_ProjectCase):
    """C056 : la fenêtre 4 axes montrait, sous « Choisir / Modifier », une seconde liste d'outils déjà redondante."""

    def test_rotary_window_has_no_second_tool_list(self):
        from cam2027.gui.rotarydlg import RotaryDialog

        self.add("pocket")  # un autre outil déjà utilisé dans le document
        dlg = RotaryDialog(self.proj, None, kind="rotary4_rough")
        self.addCleanup(dlg.deleteLater)
        other = next(t for t in self.proj.library.assemblies.values() if t.id != dlg.asm.currentData())
        dlg.asm.set_assembly(other.id)
        dlg.show()
        self.assertFalse(dlg.asm.combo.isVisibleTo(dlg))

    def test_operation_editor_keeps_its_list(self):
        from cam2027.gui.toolpicker import ToolField

        self.add("pocket")
        field = ToolField(self.proj, "pocket")
        field.set_kind("pocket")
        lib = self.proj.library
        other = next(a for a in lib.assemblies.values() if a.id != field.currentData())
        field.set_assembly(other.id)
        self.assertEqual(field.combo.count(), 2)
