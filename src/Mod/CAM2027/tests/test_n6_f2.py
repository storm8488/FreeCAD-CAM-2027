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


if __name__ == "__main__":
    unittest.main()
