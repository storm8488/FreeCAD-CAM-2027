# SPDX-License-Identifier: LGPL-2.1-or-later
"""C220: keep the project's output path when the export page closes without exporting."""

import os
import unittest
from unittest import mock

import Part

from tests.test_nuit5_c4 import _app, machine


class TestExportPathRemembered(unittest.TestCase):
    def setUp(self):
        self.app = _app()
        if self.app is None:
            self.skipTest("Qt offscreen unavailable")
        from cam2027.gui.exportpage import ExportPage
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        self.proj = Project.create("N7 export path", starter_library(), machine())
        self.addCleanup(self.proj.close)
        obj = self.proj.doc.addObject("Part::Feature", "Plate")
        obj.Shape = Part.makeBox(20, 20, 5)
        self.proj.doc.recompute()
        self.proj.create_job([obj])
        self.proj.job.PostProcessorOutputFile = ""
        # Exercise the real widgets and signals, without post-processing or writing G-code.
        preview = mock.patch.object(ExportPage, "do_preview")
        preview.start()
        self.addCleanup(preview.stop)
        export = mock.patch.object(self.proj, "export_gcode")
        self.export = export.start()
        self.addCleanup(export.stop)
        self.path = os.path.abspath(os.path.join("output folder", "custom.nc"))

    def page(self):
        from cam2027.gui.exportpage import ExportPage

        page = ExportPage(self.proj)
        self.addCleanup(page.deleteLater)
        return page

    def test_typed_path_survives_close_without_export(self):
        page = self.page()
        page.out.selectAll()
        page.out.insert(self.path)  # user edit: textEdited and textChanged, without losing focus
        page.cancel_button.click()
        self.assertTrue(page.is_done())
        self.assertEqual(self.page().out.text(), self.path)
        self.assertEqual(self.proj.job.PostProcessorOutputFile, self.path)
        self.export.assert_not_called()

    def test_browsed_path_survives_close_without_export(self):
        from cam2027.gui.qt import QtWidgets

        page = self.page()
        with mock.patch.object(QtWidgets.QFileDialog, "getSaveFileName", return_value=(self.path, "")):
            page._pick()
        page.cancel_button.click()
        self.assertEqual(self.page().out.text(), self.path)
        self.assertEqual(self.proj.job.PostProcessorOutputFile, self.path)
        self.export.assert_not_called()

    def test_opening_keeps_existing_path_and_leaves_default_unstored(self):
        page = self.page()
        # default name: a G-code file named as such (".gcode", like Aspire and the senders; was ".nc")
        self.assertTrue(page.out.text().endswith(".gcode"), page.out.text())
        page.cancel_button.click()
        self.assertEqual(self.proj.job.PostProcessorOutputFile, "")
        self.proj.job.PostProcessorOutputFile = self.path
        page = self.page()
        self.assertEqual(page.out.text(), self.path)
        page.cancel_button.click()
        self.assertEqual(self.proj.job.PostProcessorOutputFile, self.path)
        self.export.assert_not_called()

    def test_default_extension_is_gcode_and_others_stay_offered(self):
        """« Pourquoi Fraiz, ce n'est pas des G-code ? » : le nom proposé finit par .gcode ; .nc et .ngc restent
        acceptés (filtre du dialogue, chemin déjà choisi gardé tel quel)."""
        from cam2027.gui.qt import QtWidgets
        from cam2027.project import export, twosided

        self.assertEqual(export.DEFAULT_EXTENSION, ".gcode")
        page = self.page()
        with mock.patch.object(QtWidgets.QFileDialog, "getSaveFileName", return_value=("", "")) as dialog:
            page._pick()
        name_filter = dialog.call_args[0][3]
        self.assertTrue(name_filter.startswith("G-code (*.gcode"), name_filter)
        for ext in ("*.nc", "*.ngc"):
            self.assertIn(ext, name_filter)
        # recto-verso : nom sans extension -> même extension par défaut
        self.assertEqual(twosided.side_path("program", "A"), "program-A.gcode")
        self.assertEqual(twosided.side_path("part.nc", "B"), "part-B.nc")


if __name__ == "__main__":
    unittest.main()
