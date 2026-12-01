# SPDX-License-Identifier: LGPL-2.1-or-later
"""Exercise the machine page's rotary readout fields with offscreen Qt."""

import os
import unittest
from unittest.mock import patch

from tests.test_n6_post4 import project


class TestRotaryMachinePage(unittest.TestCase):
    def test_readout_fill_apply_and_reopen(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from cam2027.gui.qt import QtWidgets
        from cam2027.gui.preparepages import MachinePage
        from cam2027.gui import commands
        from cam2027 import i18n

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        proj, _source = project("E3 machine page")
        self.addCleanup(proj.close)
        for language in ("en", "fr"):
            with self.subTest(language=language):
                i18n.set_language(language)
                self.addCleanup(i18n.set_language, "en")
                page = MachinePage(proj)
                self.addCleanup(page.deleteLater)
                page.a_fields["feed"].setText("")
                page.a_fields["accel"].setText("")

                def fill(dlg):
                    dlg.text.setPlainText("$113=720\n$123=12.5")
                    app.processEvents()
                    self.assertIn(i18n.tr("A axis acceleration (deg/s²)"), dlg.changes.text())
                    self.assertIn("12.5", dlg.changes.text())
                    return QtWidgets.QDialog.Accepted

                with patch.object(commands, "exec_dialog", side_effect=fill):
                    self.assertTrue(page._read_grbl())
                self.assertEqual(page.a_fields["feed"].text(), "720")
                self.assertEqual(page.a_fields["accel"].text(), "12.5")
                with patch.object(commands, "_after_change"), patch(
                        "cam2027.project.machine.save_default_machine"):
                    self.assertTrue(page.apply())
                self.assertEqual(proj.machine.rotary.max_feed_deg_min, 720.)
                self.assertEqual(proj.machine.rotary.acceleration_deg_s2, 12.5)
                reopened = MachinePage(proj)
                self.addCleanup(reopened.deleteLater)
                self.assertEqual(float(reopened.a_fields["accel"].text()), 12.5)
                # The actual page is renderable at a normal inspector width.
                reopened.resize(480, 900)
                self.assertFalse(reopened.grab().isNull())


if __name__ == "__main__":
    unittest.main()
