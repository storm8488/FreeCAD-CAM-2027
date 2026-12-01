# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6 F2 : le panneau « Ajouter une opération » propose les opérations 4 axes (en premier) quand le job a un axe A."""

import unittest

from test_nuit4_n3 import _ProjectCase, _app

EXPECTED = ["rotary4_rough", "rotary4_finish", "rotary4_rest", "rotary", "wrap_engrave", "wrap_contour", "wrap_pocket"]


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestFourAxisGroup(_ProjectCase):
    def _page(self, rotary):
        from cam2027.gui.addop import AddOperationPage

        self.proj.machine.rotary.present = rotary
        page = AddOperationPage(self.proj, [])
        self.addCleanup(page.deleteLater)
        return page

    def test_absent_without_a_axis(self):
        page = self._page(False)
        self.assertEqual(page.four_axis_buttons, {})
        self.assertEqual(list(page.family_buttons)[0], "facing")

    def test_group_first_with_a_axis(self):
        page = self._page(True)
        self.assertEqual(list(page.four_axis_buttons), EXPECTED)
        body = page.blocks["result"].body_layout
        self.assertIs(body.itemAt(0).widget(), page.four_axis_group)  # avant la grille des familles
        self.assertEqual(page.four_axis_group.title(), "4 axes")

    def test_buttons_open_the_right_dialog(self):
        from cam2027.gui import commands

        calls = []
        saved = commands.open_wrap_dialog
        commands.open_wrap_dialog = lambda proj, op=None, rotary=False, kind=None: calls.append((rotary, kind))
        self.addCleanup(lambda: setattr(commands, "open_wrap_dialog", saved))
        page = self._page(True)
        for key in EXPECTED:
            page.four_axis_buttons[key].click()
        self.assertEqual(calls, [(True, "rotary4_rough"), (True, "rotary4_finish"), (True, "rotary4_rest"),
                                 (True, None), (False, None), (True, "wrap_contour"), (True, "wrap_pocket")])

    def test_no_button_clipped_at_panel_width(self):
        from cam2027.gui.qt import QtCore, QtWidgets

        page = self._page(True)
        page.resize(500, 900)  # panneau de tâche (≈ 440 px réels ; la police hors écran est plus large)
        page.show()
        for _ in range(5):
            _app().processEvents()
        buttons = list(page.four_axis_buttons.values()) + list(page.family_buttons.values())
        for b in buttons:
            right = b.mapTo(page, QtCore.QPoint(b.width(), 0)).x()
            self.assertLessEqual(right, page.width(), b.text())
            self.assertTrue(b.text() == b._full or b.text().endswith("…"), b.text())
            self.assertEqual(b.toolTip(), b._full)
        self.assertLessEqual(page.scroll_area.widget().minimumSizeHint().width(), page.scroll_area.viewport().width())
        page.hide()


if __name__ == "__main__":
    unittest.main()
