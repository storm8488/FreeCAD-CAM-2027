# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, lot G5, constat Astra C042 : après la finition 4 axes, les avertissements (frôlement du mors, longueur
de coupe et trois zones « X …, A …, … mm ») étaient entassés dans un petit paragraphe dense. Ils sont maintenant
en liste : un avertissement par puce, les zones en sous-liste une par ligne, dans une fenêtre plus large."""

import unittest

from tests.test_nuit5_c4 import _app

#: les deux avertissements de la capture S4-050 (textes traduits)
S4 = ["Usinage 4 axes : la fraise passe à 1.5 mm du mors du mandrin vers X 54.3 (mouvement de coupe) : vérifiez "
      "les cotes du mors du mandrin dans le profil machine et la position de la pièce",
      "la pièce descend à 20.5 mm de profondeur, plus que la longueur de coupe 15.0 mm : coupe limitée à la longueur "
      "de coupe, jusqu'à 5.5 mm de matière laissée (X 134.3..144.8, A 100..260°, 5.5 mm; X 135.1..145.3, "
      "A 294..66°, 2.6 mm; X 66.4..66.5, A 298..58°, 2.5 mm) ; aucune fraise plus longue de ce type dans la "
      "bibliothèque : ébauchez d'abord la pièce ou prenez une fraise plus longue"]


class TestWarningsList(unittest.TestCase):
    def test_one_item_per_warning_and_one_line_per_area(self):
        from cam2027.gui.labels import warnings_html

        text = warnings_html(S4)
        self.assertEqual(text.count("<li style"), 2)
        self.assertEqual(text.count("<li>"), 3)  # les trois zones, une par ligne
        self.assertIn("<li>X 134.3..144.8, A 100..260°, 5.5 mm</li>", text)
        self.assertIn("<li>X 66.4..66.5, A 298..58°, 2.5 mm</li>", text)
        self.assertNotIn("(X 134.3", text)  # plus dans le paragraphe
        self.assertIn("jusqu'à 5.5 mm de matière laissée ; aucune fraise", text)  # apostrophe gardée

    def test_text_without_areas_is_unchanged(self):
        from cam2027.gui.labels import warnings_html

        text = warnings_html(["a < b & c"])
        self.assertIn("a &lt; b &amp; c", text)
        self.assertNotIn("<li>", text)

    def test_box_is_rich_text_and_wide(self):
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        from cam2027.gui import commands
        from cam2027.gui.qt import QtCore, QtWidgets

        owner = QtWidgets.QWidget()  # sans interface FreeCAD (pas de fenêtre principale)
        self.addCleanup(owner.deleteLater)
        box = commands.warnings_box(S4, parent=owner)
        self.assertEqual(box.textFormat(), QtCore.Qt.RichText)
        self.assertIn("<ul>", box.text())
        self.assertIn("min-width", box.styleSheet())

    def test_replaced_info_gets_the_plain_text(self):
        """Pilote des scénarios (``_info`` remplacé) : même texte qu'avant, un avertissement par ligne."""
        from cam2027.gui import commands

        seen = []
        saved = commands._info
        commands._info = seen.append
        try:
            commands._info_warnings(S4)
        finally:
            commands._info = saved
        self.assertEqual(seen, ["\n".join(S4)])


if __name__ == "__main__":
    unittest.main()
