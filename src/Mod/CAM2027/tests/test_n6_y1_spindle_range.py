# SPDX-License-Identifier: LGPL-2.1-or-later
"""[Y1] C146 : plage de broche incohérente (mini 6000 > maxi 2400 tr/min) : page Machine, navigateur, export."""

import os
import unittest
from unittest.mock import patch

import FreeCAD

from cam2027 import i18n
from cam2027.project import export as exportmod
from cam2027.project.machine import MachineProfile
from cam2027.project.project import Project
from cam2027.tools.library import starter_library


def _app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from cam2027.gui.qt import QtWidgets

        return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    except Exception:
        return None


def _machine(lo=6000., hi=2400.):
    return MachineProfile("y1", controller="grbl", post_processor="grbl",
                          post_processor_args="--no-show-editor --precision=3",
                          spindle_min_rpm=lo, spindle_max_rpm=hi)


GCODE = "G21\nG90\nG54\nM3 S12000\nG0 X0 Y0\nG1 X10 F500\nM3 S8000\nG1 X20\nM5\nM2\n"


class TestProfileAndExport(unittest.TestCase):
    def test_range_error_detects_only_inverted_ranges(self):
        self.assertEqual(_machine().spindle_range_error(), (6000., 2400.))
        self.assertIsNone(_machine(6000., 24000.).spindle_range_error())
        self.assertIsNone(_machine(6000., 6000.).spindle_range_error())
        self.assertIsNone(_machine(None, 2400.).spindle_range_error())
        self.assertIsNone(MachineProfile("x").spindle_range_error())

    def test_export_gives_one_explicit_error(self):
        for language in ("en", "fr"):
            with self.subTest(language=language):
                i18n.set_language(language)
                self.addCleanup(i18n.set_language, "en")
                issues = exportmod.verify(exportmod.analyze_gcode(GCODE), _machine())
                errors = [i18n.tr_msg(m) for lvl, m in issues if lvl == "error"]
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("6000", errors[0])
                self.assertIn("2400", errors[0])
                self.assertNotIn("above maximum", errors[0])
                self.assertNotIn("au-dessus du maximum", errors[0])
                if language == "fr":
                    self.assertIn("incohérente", errors[0])

    def test_consistent_range_still_checks_each_speed(self):
        errors = [str(m) for lvl, m in exportmod.verify(exportmod.analyze_gcode(GCODE), _machine(6000., 10000.))
                  if lvl == "error"]
        self.assertEqual(errors, ["spindle S12000 above maximum 10000"])


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestGui(unittest.TestCase):
    def setUp(self):
        previous = i18n.language()
        i18n.set_language("fr")
        self.addCleanup(i18n.set_language, previous)

    def _project(self, machine):
        proj = Project.create("Y1", starter_library(), machine)
        self.addCleanup(FreeCAD.closeDocument, proj.doc.Name)
        return proj

    def test_apply_refuses_max_below_min(self):
        from cam2027.gui import commands
        from cam2027.gui.preparepages import MachinePage

        proj = self._project(_machine(6000., 24000.))
        page = MachinePage(proj)
        self.addCleanup(page.deleteLater)
        self.assertTrue(page.range_note.isHidden())
        page.widgets["spindle_max_rpm"].setText("2400")
        with patch.object(commands, "_warn") as warn, patch.object(commands, "_after_change"), \
                patch("cam2027.project.machine.save_default_machine") as save:
            self.assertFalse(page.apply())
        save.assert_not_called()
        self.assertEqual(proj.machine.spindle_max_rpm, 24000.)
        text = warn.call_args[0][0]
        self.assertIn("2400", text)
        self.assertIn("6000", text)
        self.assertNotEqual(page.widgets["spindle_max_rpm"].styleSheet(), "")
        # corrigé : accepté, surlignage retiré
        page.widgets["spindle_max_rpm"].setText("24000")
        with patch.object(commands, "_warn"), patch.object(commands, "_after_change"), \
                patch("cam2027.project.machine.save_default_machine"):
            self.assertTrue(page.apply())
        self.assertEqual(page.widgets["spindle_max_rpm"].styleSheet(), "")
        self.assertEqual(proj.machine.spindle_max_rpm, 24000.)

    def test_existing_bad_profile_shows_warning_and_is_not_changed(self):
        from cam2027.gui.preparepages import MachinePage

        proj = self._project(_machine())
        page = MachinePage(proj)
        self.addCleanup(page.deleteLater)
        self.assertFalse(page.range_note.isHidden() and page.range_note.text() == "")
        self.assertIn("6000", page.range_note.text())
        self.assertIn("2400", page.range_note.text())
        self.assertEqual(page.widgets["spindle_max_rpm"].text(), "2400.0")
        self.assertEqual(proj.machine.spindle_max_rpm, 2400.)

    def test_navigator_row_warns(self):
        from cam2027.gui.navigator import Navigator

        proj = self._project(_machine())
        FreeCAD.setActiveDocument(proj.doc.Name)
        nav = Navigator()
        try:
            nav.refresh()
            row = nav.rows["machine"]
            self.assertIn("Plage de broche incohérente", row.detail._text)
            self.assertIn("6000", row.detail._text)
            self.assertEqual(row.detail.property("role"), "warning")
            self.assertFalse(row.done)
            proj.set_machine(_machine(6000., 24000.))
            nav.refresh()
            self.assertNotIn("incohérente", row.detail._text)
            self.assertEqual(row.detail.property("role"), "muted")
        finally:
            nav.close()
            nav.deleteLater()


if __name__ == "__main__":
    unittest.main()
