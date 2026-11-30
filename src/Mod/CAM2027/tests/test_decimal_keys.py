# SPDX-License-Identifier: LGPL-2.1-or-later
"""Point et virgule acceptés au clavier dans les cases de nombre, en français comme en anglais."""

import os
import unittest

from cam2027 import units


def _app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from cam2027.gui.qt import QtWidgets

        return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    except Exception:
        return None


class TestDecimalKeys(unittest.TestCase):
    def setUp(self):
        self.app = _app()
        if self.app is None:
            self.skipTest("no QApplication")
        from cam2027.gui import decimalkeys

        decimalkeys.install(self.app)
        from cam2027.gui.qt import QtCore

        self.QtCore = QtCore
        try:
            from PySide6 import QtTest
        except ImportError:  # pragma: no cover
            from PySide2 import QtTest
        self.QtTest = QtTest

    def _spin(self, locale):
        from cam2027.gui.qt import QtWidgets

        w = QtWidgets.QDoubleSpinBox()
        w.setLocale(locale)
        w.setRange(0.1, 5000.0)
        w.setDecimals(2)
        w.setSuffix(" mm")
        w.setValue(49.0)
        w.lineEdit().selectAll()
        return w

    def _typed(self, locale, text, keypad=False):
        w = self._spin(locale)
        mods = self.QtCore.Qt.KeypadModifier if keypad else self.QtCore.Qt.NoModifier
        self.QtTest.QTest.keyClicks(w, text, mods)
        w.interpretText()
        return w.value()

    def test_french_point_and_comma(self):
        fr = self.QtCore.QLocale(self.QtCore.QLocale.French, self.QtCore.QLocale.France)
        self.assertAlmostEqual(self._typed(fr, "24.5"), 24.5)
        self.assertAlmostEqual(self._typed(fr, "24,5"), 24.5)
        self.assertAlmostEqual(self._typed(fr, "24.5", keypad=True), 24.5)

    def test_english_point_and_comma(self):
        en = self.QtCore.QLocale(self.QtCore.QLocale.English, self.QtCore.QLocale.UnitedStates)
        self.assertAlmostEqual(self._typed(en, "24.5"), 24.5)
        self.assertAlmostEqual(self._typed(en, "24,5"), 24.5)

    def test_text_fields_keep_the_point(self):
        from cam2027.gui.qt import QtWidgets

        for edit in (QtWidgets.QLineEdit(), QtWidgets.QPlainTextEdit()):
            edit.setLocale(self.QtCore.QLocale(self.QtCore.QLocale.French, self.QtCore.QLocale.France))
            self.QtTest.QTest.keyClicks(edit, "a.b --precision=3,x")
            text = edit.text() if hasattr(edit, "text") else edit.toPlainText()
            self.assertEqual(text, "a.b --precision=3,x")

    def test_numeric_line_edits_read_both(self):
        self.assertEqual(units.to_float("24.5"), 24.5)
        self.assertEqual(units.to_float("24,5"), 24.5)


if __name__ == "__main__":
    unittest.main()
