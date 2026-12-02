# SPDX-License-Identifier: LGPL-2.1-or-later
"""[K1] Nuit 6, constats Astra du matin : « Postprocessing... » (App/Application.cpp, ouverture d'un projet) reste en
anglais dans la barre d'état française (C109, même mécanisme que C059)."""

import unittest

from cam2027 import i18n
from test_nuit4_n3 import _app


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestOpeningStatus(unittest.TestCase):
    def setUp(self):
        previous = i18n.language()
        i18n.set_language("fr")
        self.addCleanup(i18n.set_language, previous)

    def test_postprocessing_shown_in_french(self):
        from cam2027.gui.qt import QtWidgets

        bar = QtWidgets.QStatusBar()
        self.addCleanup(bar.deleteLater)
        self.addCleanup(setattr, i18n, "_status_hooked", None)
        label = QtWidgets.QLabel(bar)
        bar.addWidget(label, 1)
        self.assertTrue(i18n.install_status_translator(bar))
        bar.show()
        label.setText("Postprocessing...")
        label.grab()
        self.assertEqual(label.text(), "Finalisation de l'ouverture...")


if __name__ == "__main__":
    unittest.main()
