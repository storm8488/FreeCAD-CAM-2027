# SPDX-License-Identifier: LGPL-2.1-or-later
"""C219: an empty or partial material check must never get the green clean verdict."""

import ast
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from cam2027.i18n import tr
from cam2027.project import export
from cam2027.project.project import Project
from tests.test_ui_verification import report


def stored_check(simulated, skipped):
    rep = report(rotary=True, simulated=simulated, skipped=[(op, "no valid toolpath, skipped") for op in skipped])
    rep["collisions"].update(not_run=skipped, rapids="ok" if simulated else "not_checked")
    proj = SimpleNamespace(info=SimpleNamespace(PropertiesList=["MaterialCheck"]), _paths_fingerprint=lambda: "paths",
                           machine=SimpleNamespace(name="Test", controller="grbl"),
                           job=SimpleNamespace(PostProcessor="grbl", PostProcessorArgs=""), operations=lambda: [])
    Project._store_check(proj, rep)
    proj.last_check = lambda: Project.last_check(proj)
    return proj


def navigator_check(last):
    """Execute the actual navigator verdict block without constructing widgets or launching the GUI."""
    source = Path(export.__file__).parent.parent / "gui" / "navigator.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "Navigator")
    refresh = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "_refresh")
    block = next(node for node in refresh.body if isinstance(node, ast.If)
                 and ast.unparse(node.test) == "not proj.has_job or not ops")
    row = Mock()
    theme = Mock()
    scope = dict(last=last, fresh=True, proj=SimpleNamespace(has_job=True), ops=[object()], tr=tr,
                 self=SimpleNamespace(vrows={"check": row}), theme=theme)
    exec(compile(ast.Module(body=[block], type_ignores=[]), str(source), "exec"), scope)
    return row, theme


class TestIncompleteMaterialSummary(unittest.TestCase):
    def summary(self, proj):
        return next(row for row in export.export_summary(proj, {}, []) if row[0] == "Material and collision check")

    def test_zero_simulated_export_is_incomplete(self):
        row = self.summary(stored_check([], []))
        self.assertEqual(row[2], "warning", row)
        self.assertIn("No operation simulated", tr(row[1], **row[3]))
        self.assertNotIn("no gouge or collision found", row[1])

    def test_skipped_failed_operations_export_are_named(self):
        for simulated in ([], ["Roughing"]):
            with self.subTest(simulated=simulated):
                row = self.summary(stored_check(simulated, ["Failed finish", "Failed detail"]))
                self.assertEqual(row[2], "warning", row)
                text = tr(row[1], **row[3])
                self.assertIn("Failed finish", text)
                self.assertIn("Failed detail", text)
                self.assertNotIn("no gouge or collision found", text)

    def test_zero_simulated_navigator_is_incomplete(self):
        row, theme = navigator_check(stored_check([], []).last_check())
        done, text = row.set_state.call_args.args
        self.assertIs(done, False)
        self.assertIn("No operation simulated", text)
        theme.set_role.assert_called_with(row.detail, "warning")

    def test_skipped_failed_operations_navigator_are_named(self):
        for simulated in ([], ["Roughing"]):
            with self.subTest(simulated=simulated):
                row, theme = navigator_check(stored_check(simulated, ["Failed finish"]).last_check())
                done, text = row.set_state.call_args.args
                self.assertIs(done, False)
                self.assertIn("Failed finish", text)
                self.assertNotIn("no gouge or collision found", text)
                theme.set_role.assert_called_with(row.detail, "warning")

    def test_complete_check_keeps_clean_scope(self):
        proj = stored_check(["Finish"], [])
        self.assertEqual(self.summary(proj)[1:3], ("done: no gouge or collision found (radius map around the A axis)", "ok"))
        row, _theme = navigator_check(proj.last_check())
        self.assertIs(row.set_state.call_args.args[0], True)

    def test_detected_problem_keeps_priority_over_incomplete(self):
        proj = stored_check([], ["Failed finish"])
        last = dict(proj.last_check(), gouge_max=1.0)
        proj.last_check = lambda: last
        self.assertEqual(self.summary(proj)[2], "error")
        row, _theme = navigator_check(last)
        self.assertIn("problem(s) found", row.set_state.call_args.args[1])

    def test_french_catalog_has_no_duplicate_keys(self):
        path = Path(export.__file__).parent.parent / "i18n" / "fr.json"
        pairs = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=list)
        keys = [key for key, _value in pairs]
        self.assertEqual(len(keys), len(set(keys)))


if __name__ == "__main__":
    unittest.main()
