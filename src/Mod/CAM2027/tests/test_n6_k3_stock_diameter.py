# SPDX-License-Identifier: LGPL-2.1-or-later
"""[K3] Nuit 6, constat Astra C107 : dans « Brut et montage », remplacer le diamètre du brut rond (50 -> 65) en
effaçant au clavier depuis la fin du champ (Fin puis Retour arrière) ne faisait rien : le curseur restait derrière
le suffixe « mm », Retour arrière butait dessus et les chiffres tapés étaient refusés, le champ affichait 50,00 mm."""

import unittest

from test_nuit4_n3 import _ProjectCase, _app


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestDiameterRetyped(_ProjectCase):
    def _page(self):
        from cam2027.gui import preparepages

        page = preparepages.StockPage(self.proj)
        self.addCleanup(page.deleteLater)
        page.kind.setCurrentIndex(page.kind.findData("cylinder_x"))
        page.diameter.setValue(50.0)
        page.show()
        page.diameter.setFocus()
        return page

    @staticmethod
    def _keys():
        try:
            from PySide6.QtTest import QTest
        except ImportError:
            from PySide2.QtTest import QTest
        return QTest

    def test_end_backspace_then_type_replaces_the_diameter(self):
        from cam2027.gui.qt import QtCore

        QTest = self._keys()
        page = self._page()
        edit = page.diameter.lineEdit()
        QTest.keyClick(edit, QtCore.Qt.Key_End)
        for _ in range(40):
            QTest.keyClick(edit, QtCore.Qt.Key_Backspace)
        QTest.keyClicks(edit, "65")
        self.assertAlmostEqual(page.diameter.value(), 65.0)
        self.assertAlmostEqual(page.radius.value(), 32.5)  # rayon enregistré suivi

    def test_click_at_the_end_then_type_replaces_the_diameter(self):
        QTest = self._keys()
        from cam2027.gui.qt import QtCore

        page = self._page()
        edit = page.diameter.lineEdit()
        edit.setCursorPosition(len(edit.text()))  # clic derrière « mm »
        for _ in range(40):
            QTest.keyClick(edit, QtCore.Qt.Key_Backspace)
        QTest.keyClicks(edit, "62")
        self.assertAlmostEqual(page.diameter.value(), 62.0)


if __name__ == "__main__":
    unittest.main()
