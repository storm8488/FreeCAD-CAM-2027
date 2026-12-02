# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6 F2 : le panneau « Ajouter une opération » propose les opérations 4 axes (en premier) quand le job a un axe A."""

import unittest

from test_nuit4_n3 import _ProjectCase, _app

EXPECTED = ["rotary4_rough", "rotary4_finish", "rotary4_rest", "rotary", "wrap_engrave", "wrap_contour", "wrap_pocket"]


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestFourAxisGroup(_ProjectCase):
    def _page(self, rotary, project_type=None):
        from cam2027.gui.addop import AddOperationPage
        from cam2027.project import jobsetup

        self.proj.machine.rotary.present = rotary
        if project_type:  # type de projet choisi dans PRÉPARER (1 face, 2 faces, rotatif)
            setup = jobsetup.read(self.proj)
            setup["project_type"] = project_type
            jobsetup.write(self.proj, setup)
        page = AddOperationPage(self.proj, [])
        self.addCleanup(page.deleteLater)
        return page

    def test_absent_without_a_axis(self):
        page = self._page(False)
        self.assertEqual(page.four_axis_buttons, {})
        self.assertEqual(list(page.family_buttons)[0], "facing")

    def test_group_first_with_a_axis(self):
        # règle du 2 décembre 09:10 (C025) : en premier seulement dans un projet rotatif (axe A choisi dans PRÉPARER)
        page = self._page(True, "rotary")
        self.assertEqual(list(page.four_axis_buttons), EXPECTED)
        body = page.blocks["result"].body_layout
        self.assertIs(body.itemAt(0).widget(), page.four_axis_group)  # avant la grille des familles
        self.assertEqual(page.four_axis_group.title(), "4 axes")

    def test_group_not_first_in_single_sided_project_with_a_axis(self):
        for ptype in ("single", "double"):
            page = self._page(True, ptype)
            self.assertEqual(list(page.four_axis_buttons), EXPECTED, ptype)  # toujours disponible
            body = page.blocks["result"].body_layout
            self.assertIsNot(body.itemAt(0).widget(), page.four_axis_group, ptype)
            self.assertIs(body.itemAt(body.count() - 1).widget(), page.four_axis_group, ptype)  # après les familles

    def test_buttons_open_the_right_dialog(self):
        from cam2027.gui import commands

        calls = []
        saved = commands.open_wrap_dialog
        commands.open_wrap_dialog = lambda proj, op=None, rotary=False, kind=None: calls.append((rotary, kind))
        self.addCleanup(lambda: setattr(commands, "open_wrap_dialog", saved))
        page = self._page(True, "rotary")  # [P3] grisés hors projet rotatif : le clic ne compte que dans un projet rotatif
        for key in EXPECTED:
            page.four_axis_buttons[key].click()
        self.assertEqual(calls, [(True, "rotary4_rough"), (True, "rotary4_finish"), (True, "rotary4_rest"),
                                 (True, None), (False, None), (True, "wrap_contour"), (True, "wrap_pocket")])

    def test_buttons_greyed_outside_rotary_projects(self):
        """[P3] C118 : mêmes règles que le menu (H7) et « Simulation 4 axes » (M3) : grisés en simple/double face
        avec un brut, avec la raison ; actifs en projet rotatif ; l'infobulle reste le libellé complet."""
        reason = "Réservé aux projets rotatifs (axe A) : Préparer > Brut et repère > Régler…, type de projet Rotatif (axe A)."
        from cam2027 import i18n

        previous = i18n.language()
        i18n.set_language("fr")
        self.addCleanup(i18n.set_language, previous)
        for ptype in ("single", "double"):
            page = self._page(True, ptype)
            for key, b in page.four_axis_buttons.items():
                self.assertFalse(b.isEnabled(), (ptype, key))
                self.assertEqual(b.toolTip(), b._full, (ptype, key))
                self.assertIn(reason, b.statusTip(), (ptype, key))
                self.assertIn(reason, b.whatsThis(), (ptype, key))
        page = self._page(True, "rotary")
        for key, b in page.four_axis_buttons.items():
            self.assertTrue(b.isEnabled(), key)
            self.assertNotIn("Réservé", b.statusTip(), key)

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
