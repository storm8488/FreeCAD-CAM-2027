# SPDX-License-Identifier: LGPL-2.1-or-later
"""C262: drawing import confirmations must stay readable with many objects."""

import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cam2027 import i18n
from cam2027.gui import commands, labels


class TestImportMessage(unittest.TestCase):
    def setUp(self):
        previous = i18n.language()
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, previous)
        self.names = ["Drawing %02d" % i for i in range(1, 13)]

    def message(self, names):
        builder = getattr(labels, "import_message", None)
        self.assertTrue(callable(builder), "Import confirmation needs a pure message builder")
        return builder(names)

    def assert_summary(self, text):
        self.assertEqual(text, "Imported: " + ", ".join(self.names[:5]) + " … and 7 more")
        for name in self.names[5:]:
            self.assertNotIn(name, text)

    def test_twelve_names_show_five_and_remaining_count(self):
        self.assert_summary(self.message(self.names))

    def test_up_to_five_names_are_kept(self):
        for count in (1, 5):
            with self.subTest(count=count):
                self.assertEqual(self.message(self.names[:count]), "Imported: " + ", ".join(self.names[:count]))
        self.assertEqual(self.message([]), "Imported: -")

    def test_six_names_show_one_more(self):
        self.assertEqual(self.message(self.names[:6]), "Imported: " + ", ".join(self.names[:5]) + " … and 1 more")

    def test_french_summary(self):
        i18n.set_language("fr")
        self.assertEqual(self.message(self.names), "Importé : " + ", ".join(self.names[:5]) + " … et 7 autres")

    def test_drawing_import_uses_summary_and_keeps_warnings(self):
        result = SimpleNamespace(kind="vector", warnings=["Import warning"],
                                 objects=[SimpleNamespace(Label=n, TypeId="Part::Feature") for n in self.names])
        proj = Mock()
        proj.import_model.return_value = result
        with patch.object(commands, "QtWidgets") as widgets, \
                patch.object(commands, "FreeCADGui") as gui, \
                patch.object(commands.state, "active_project", return_value=proj), \
                patch.object(commands.undo, "transaction"), \
                patch.object(commands, "busy") as busy, \
                patch.object(commands.jobsetup, "adopt_import", return_value=[]), \
                patch.object(commands.jobsetup, "place_drawing", return_value=["Drawing placed"]), \
                patch.object(commands, "_round_stock", return_value=False), \
                patch.object(commands, "_after_change"), \
                patch.object(commands, "_info") as info:
            widgets.QFileDialog.getOpenFileName.return_value = ("drawing.svg", "")
            busy.return_value.__enter__.return_value.stopped = False
            commands.ImportModel().Activated()
        info.assert_called_once()
        lines = info.call_args.args[0].splitlines()
        self.assert_summary(lines[0])
        self.assertEqual(lines[1:], ["Drawing placed", "Import warning"])

    def test_information_label_wraps_without_launching_gui(self):
        with patch.object(commands, "QtWidgets") as widgets, \
                patch.object(commands, "FreeCADGui"), \
                patch.object(commands, "exec_dialog") as execute:
            commands._info("Import confirmation")
            box = widgets.QMessageBox.return_value
            box.findChild.return_value.setWordWrap.assert_called_once_with(True)
            execute.assert_called_once_with(box)

    def test_french_catalog_has_no_duplicate_keys(self):
        def unique(pairs):
            result = {}
            for key, value in pairs:
                self.assertNotIn(key, result, "Duplicate translation: " + key)
                result[key] = value
            return result

        path = os.path.join(os.path.dirname(i18n.__file__), "i18n", "fr.json")
        with open(path, encoding="utf-8") as stream:
            catalog = json.load(stream, object_pairs_hook=unique)
        self.assertEqual(catalog.get("… and {n} more"), "… et {n} autres")


if __name__ == "__main__":
    unittest.main()
