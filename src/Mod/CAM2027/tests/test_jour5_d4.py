# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux D4 (jour 5) : dialogues secondaires en pages du panneau de tâche, clavier.

Règles de source (aucun dialogue converti n'est plus lancé en modal) et, si Qt peut ouvrir une application
hors écran dans FreeCADCmd, comportement de ``DialogPage`` : validation du dialogue conservée, état du OK
recopié, Échap / Entrée, modifications non appliquées, formulaire replié pour 360 px."""

import os
import re
import unittest

from cam2027 import i18n

GUI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cam2027", "gui")

#: dialogues convertis en pages : (module, classe)
CONVERTED = (("twosided", "TwoSidedDialog"), ("sheetdlgs", "NestDialog"), ("sheetdlgs", "InlayDialog"),
             ("rotarydlg", "RotaryDialog"), ("wrapdlg", "WrapDialog"), ("patterns", "PatternDialog"),
             ("reliefdlg", "ReliefDialog"), ("vectors", "TextDialog"), ("keepout", "KeepOutDialog"),
             ("holes", "HoleDialog"), ("probe", "ProbeDialog"), ("projectiondlg", "ProjectionDialog"))


def _source(name):
    with open(os.path.join(GUI, name + ".py"), "r", encoding="utf-8") as fp:
        return fp.read()


def _app():
    """QApplication hors écran, ou None si FreeCADCmd ne peut pas en ouvrir une."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from cam2027.gui.qt import QtWidgets

        return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    except Exception:
        return None


class TestNoModalLeft(unittest.TestCase):
    def test_converted_dialogs_not_exec(self):
        """Plus aucun ``exec_dialog`` dans les commandes qui ouvraient ces dialogues : ils passent par
        ``dialogpage.run``."""
        for name in ("aspirecmds", "patterns", "holes", "probe", "vectors"):
            self.assertNotIn("exec_dialog(dlg)", _source(name), name)
        # reste modal dans commands.py : la comparaison des opérations (tableau large, hors périmètre D4)
        self.assertEqual(_source("commands").count("exec_dialog(dlg)"), 1)
        self.assertIn("dialogpage.run(tsgui.TwoSidedDialog", _source("commands"))
        self.assertIn("dialogpage.run(kogui.KeepOutDialog", _source("commands"))
        for name, cls in CONVERTED:
            self.assertIn("class %s(" % cls, _source(name), cls)

    def test_keyboard_strings_translated(self):
        self.assertEqual(i18n.missing_translations("fr"), [])
        catalog = i18n._load("fr") if hasattr(i18n, "_load") else None
        if catalog is not None:
            self.assertIn("Enter: {action} · Esc: cancel", catalog)


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestDialogPage(unittest.TestCase):
    def _dialog(self, validate=None):
        from cam2027.gui.qt import QtWidgets

        dlg = QtWidgets.QDialog(None)
        dlg.setWindowTitle("Probe page")
        form = QtWidgets.QFormLayout(dlg)
        dlg.spin = QtWidgets.QDoubleSpinBox()
        dlg.spin.setRange(0, 100)
        form.addRow("A rather long label that would make the form wider than a narrow panel", dlg.spin)
        dlg.check = QtWidgets.QCheckBox("Option")
        form.addRow(dlg.check)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(validate(dlg) if validate else dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        dlg.bb = bb
        dlg.setMinimumWidth(640)
        return dlg

    def test_apply_runs_work_after_dialog_validation(self):
        from cam2027.gui import dialogpage

        done = []

        def validate(dlg):
            return lambda: dlg.accept() if dlg.spin.value() > 0 else None

        dlg = self._dialog(validate)
        page = dialogpage.DialogPage(dlg, lambda d: done.append(d.spin.value()) or "made")
        page.accept()  # validation refusée : rien n'est fait, la page reste ouverte
        self.assertEqual(done, [])
        self.assertFalse(page.is_done())
        dlg.spin.setValue(5.0)
        self.assertTrue(page.has_unsaved_changes())
        page.accept()
        self.assertEqual(done, [5.0])
        self.assertTrue(page.is_done())
        self.assertEqual(dialogpage.result(page), "made")
        self.assertFalse(page.has_unsaved_changes())

    def test_ok_state_mirrored_and_buttons_hidden(self):
        from cam2027.gui import dialogpage
        from cam2027.gui.qt import QtWidgets

        dlg = self._dialog()
        page = dialogpage.DialogPage(dlg, lambda d: None)
        ok = dlg.bb.button(QtWidgets.QDialogButtonBox.Ok)
        self.assertFalse(ok.isVisibleTo(page))
        self.assertFalse(dlg.bb.isVisibleTo(page))
        ok.setEnabled(False)
        self.assertFalse(page.primary_button.isEnabled())
        ok.setEnabled(True)
        self.assertTrue(page.primary_button.isEnabled())
        self.assertEqual(page.primary_button.text(), i18n.tr("Apply"))

    def test_keys(self):
        from cam2027.gui import dialogpage
        from cam2027.gui.qt import QtCore, QtGui, QtWidgets

        done = []
        page = dialogpage.DialogPage(self._dialog(), lambda d: done.append(1))
        page.show()

        def key(w, k):
            QtWidgets.QApplication.sendEvent(w, QtGui.QKeyEvent(QtCore.QEvent.KeyPress, k, QtCore.Qt.NoModifier))

        key(page.dialog.spin, QtCore.Qt.Key_Return)  # Entrée dans un champ : appliquer
        self.assertEqual(done, [1])
        self.assertTrue(page.is_done())
        page = dialogpage.DialogPage(self._dialog(), lambda d: done.append(2))
        page.show()
        key(page.dialog.spin, QtCore.Qt.Key_Escape)  # Échap : annuler, rien n'est fait
        self.assertTrue(page.is_done())
        self.assertEqual(page.result, 0)
        self.assertEqual(done, [1])

    def test_fits_narrow_panel(self):
        from cam2027.gui import dialogpage

        page = dialogpage.DialogPage(self._dialog(), lambda d: None)
        self.assertEqual(page.dialog.minimumWidth(), 0)
        self.assertLessEqual(page.dialog.minimumSizeHint().width(), 360)


if __name__ == "__main__":
    unittest.main()
