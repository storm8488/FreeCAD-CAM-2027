# SPDX-License-Identifier: LGPL-2.1-or-later
"""Automatic rotary relief refresh: document events, opt-out and export barrier."""

import os
import tempfile
import unittest
from unittest.mock import patch

import FreeCAD
import Part

from tests.test_n6_post4 import project, operation, segments
from tests.test_nuit5_c4 import _app
from cam2027.project import rotary
from cam2027.project.project import Project, ExportBlocked


class TestAutomaticRotaryRefresh(unittest.TestCase):
    def setUp(self):
        from cam2027.project import autorecompute

        self.auto = autorecompute
        self.app = _app()
        self.pref = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/CAM2027")
        self.previous = self.pref.GetBool("AutoRecomputeRotary", True)
        self.pref.RemBool("AutoRecomputeRotary")
        self.observer = self.auto.install()
        self.proj, self.source = project("E7 automatic relief")

    def tearDown(self):
        self.auto.uninstall()
        self.proj.close()
        self.pref.SetBool("AutoRecomputeRotary", self.previous)

    def edit(self):
        self.source.Shape = self.source.Shape.cut(
            Part.makeBox(8., 10., 4., FreeCAD.Vector(2., -5., 5.)))
        self.proj.doc.recompute()

    def settle(self):
        from PySide import QtCore

        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(800, loop.quit)
        loop.exec_()

    def test_default_on_recomputes_each_surface_kind_after_relief_edit(self):
        self.assertTrue(self.auto.enabled())
        for kind in ("rotary4_rough", "rotary4_finish", "rotary3d"):
            with self.subTest(kind=kind):
                op = operation(self.proj, kind)
                old = list(op.Gcode)
                self.edit()
                self.assertEqual(self.proj.operation_state(op), "stale")
                self.settle()
                self.assertIn(self.proj.operation_state(op), ("computed", "warning"))
                self.assertNotEqual(list(op.Gcode), old)
                self.assertFalse(rotary.export_issues(self.proj))
                self.proj.close()
                self.proj, self.source = project("E7 next kind")

    def test_disabled_keeps_stale_and_export_blocked(self):
        self.pref.SetBool("AutoRecomputeRotary", False)
        op = operation(self.proj, "rotary4_finish")
        old = list(op.Gcode)
        self.edit()
        self.settle()
        self.assertEqual(self.proj.operation_state(op), "stale")
        self.assertEqual(list(op.Gcode), old)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ExportBlocked):
                self.proj.export_gcode(os.path.join(tmp, "disabled.nc"))

    def test_export_flushes_pending_edit_and_uses_fresh_path(self):
        op = operation(self.proj, "rotary4_finish")
        old = list(op.Gcode)
        self.edit()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "fresh.nc")
            result = self.proj.export_gcode(path)
            self.assertTrue(os.path.isfile(path))
            self.assertNotEqual(list(op.Gcode), old)
            fresh = result["gcode"]
            # GRBL headers contain the current timestamp; compare actual moves and timing.
            self.assertEqual(list(segments(self.proj.preview_gcode()[0])), list(segments(fresh)))
        self.assertFalse(rotary.is_stale4(self.proj, self.proj.registry[op.Name]))

    def test_burst_is_coalesced_and_fresh_operations_are_not_rebuilt(self):
        op = operation(self.proj, "rotary4_finish")
        generate = Project._generate_wrap
        calls = []

        def record(proj, obj):
            calls.append(obj.Name)
            return generate(proj, obj)

        with patch.object(Project, "_generate_wrap", record):
            self.edit()
            self.proj.doc.recompute()
            self.proj.doc.recompute()
            self.settle()
            self.proj.doc.recompute()
            self.settle()
        self.assertEqual(calls, [op.Name])

    def test_failed_refresh_clears_old_path_without_retry_loop(self):
        op = operation(self.proj, "rotary4_finish")
        with patch.object(Project, "_generate_wrap", side_effect=ValueError("E7 failure")) as generate:
            self.edit()
            self.settle()
            self.assertFalse(op.Path.Commands, "failed refresh must clear the displayed FreeCAD path")
            self.proj.doc.recompute()
            self.settle()
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(ExportBlocked):
                    self.proj.export_gcode(os.path.join(tmp, "failed.nc"))
            self.assertEqual(generate.call_count, 1)
        self.assertFalse(list(op.Gcode))
        self.assertIn("E7 failure", self.proj.registry[op.Name]["failure_warning"])

    def test_closed_document_drops_pending_work(self):
        operation(self.proj, "rotary4_finish")
        self.edit()
        with patch.object(Project, "_generate_wrap") as generate:
            self.proj.close()
            self.settle()
            generate.assert_not_called()
        self.proj, self.source = project("E7 after close")

    def test_reenabling_schedules_the_pending_model_change(self):
        op = operation(self.proj, "rotary4_finish")
        self.auto.set_enabled(False)
        self.edit()
        self.settle()
        self.assertEqual(self.proj.operation_state(op), "stale")
        self.auto.set_enabled(True)
        self.settle()
        self.assertFalse(rotary.is_stale4(self.proj, self.proj.registry[op.Name]))

    def test_shape_assignment_without_recompute_is_observed(self):
        op = operation(self.proj, "rotary4_finish")
        self.source.Shape = Part.makeCylinder(7., 12., FreeCAD.Vector(), FreeCAD.Vector(1, 0, 0))
        self.settle()
        self.assertFalse(rotary.is_stale4(self.proj, self.proj.registry[op.Name]))

    def test_transaction_defers_calculation_until_the_edit_is_complete(self):
        from cam2027.project import undo

        op = operation(self.proj, "rotary4_finish")
        with undo.transaction(self.proj.doc, "Edit relief"):
            self.edit()
            self.settle()
            self.assertEqual(self.proj.operation_state(op), "stale")
        self.settle()
        self.assertFalse(rotary.is_stale4(self.proj, self.proj.registry[op.Name]))

    def test_stop_does_not_restart_the_rest_of_the_batch(self):
        from cam2027.project.operations import ComputationStopped

        operation(self.proj, "rotary4_rough")
        operation(self.proj, "rotary4_finish")
        self.edit()
        with patch.object(Project, "_generate_wrap", side_effect=ComputationStopped()) as generate:
            with self.assertRaises(ComputationStopped):
                self.auto.flush(self.proj)
            # The next notification/export must not restart the cancelled batch.
            self.auto.flush(self.proj)
            self.assertEqual(generate.call_count, 1)

    def test_refresh_uses_job_order_and_updates_inactive_operations(self):
        rough = operation(self.proj, "rotary4_rough")
        finish = operation(self.proj, "rotary4_finish")
        rough.Active = False
        calls = []
        generate = Project._generate_wrap

        def record(proj, obj):
            calls.append(obj.Name)
            return generate(proj, obj)

        self.edit()
        with patch.object(Project, "_generate_wrap", record):
            self.settle()
        self.assertEqual(calls, [rough.Name, finish.Name])
        self.assertFalse(rotary.is_stale4(self.proj, self.proj.registry[rough.Name]))
        self.assertFalse(rotary.is_stale4(self.proj, self.proj.registry[finish.Name]))

    def test_worker_processes_are_used_by_automatic_recompute(self):
        from cam2027.project import parallel_rotary

        op = operation(self.proj, "rotary4_finish")
        self.edit()
        heights = parallel_rotary.heights
        results = []

        def record(*args, **kwargs):
            result = heights(*args, **kwargs)
            results.append(result)
            return result

        with patch.dict(os.environ, {"CAM2027_PARALLEL_ROTARY": "1"}), \
                patch.object(parallel_rotary, "MAX_WORKERS", 2), \
                patch.object(parallel_rotary, "heights", side_effect=record) as workers:
            self.settle()
            self.assertGreater(workers.call_count, 0)
            self.assertTrue(all(result is not None for result in results), "workers fell back to serial")
        self.assertFalse(rotary.is_stale4(self.proj, self.proj.registry[op.Name]))

    def test_native_freecad_transaction_also_defers_recalculation(self):
        op = operation(self.proj, "rotary4_finish")
        self.proj.doc.UndoMode = 1  # FreeCADCmd disables native transactions by default.
        self.proj.doc.openTransaction("Native model edit")
        try:
            self.edit()
            self.assertTrue(self.proj.doc.HasPendingTransaction)
            self.settle()
            self.assertEqual(self.proj.operation_state(op), "stale")
        finally:
            self.proj.doc.commitTransaction()
        self.settle()
        self.assertFalse(rotary.is_stale4(self.proj, self.proj.registry[op.Name]))

    def test_navigator_setting_is_translated_and_persistent(self):
        from cam2027 import i18n
        from cam2027.gui.navigator import Navigator

        previous = i18n.language()
        i18n.set_language("fr")
        try:
            with patch.object(Navigator, "refresh"):
                nav = Navigator()
            try:
                self.assertEqual(nav.auto_rotary.text(), "Recalcul automatique des parcours rotatifs")
                self.assertTrue(nav.auto_rotary.isChecked())
                nav.auto_rotary.click()
                self.assertFalse(self.auto.enabled())
                nav.auto_rotary.click()
                self.assertTrue(self.auto.enabled())
            finally:
                nav.close()
                nav.deleteLater()
        finally:
            i18n.set_language(previous)

    def test_gui_undo_redo_refreshes_model_clones_and_paths(self):
        from cam2027.gui import panels

        op = operation(self.proj, "rotary4_finish")
        original = list(op.Gcode)
        volume = self.source.Shape.Volume
        observer = panels._UndoObserver()
        FreeCAD.addDocumentObserver(observer)
        try:
            with patch.object(panels, "refresh_project_panel"):
                self.proj.doc.UndoMode = 1
                self.proj.doc.openTransaction("Edit relief before deferred recompute")
                self.source.Shape = self.source.Shape.cut(
                    Part.makeBox(8., 10., 4., FreeCAD.Vector(2., -5., 5.)))
                self.proj.doc.commitTransaction()
                self.settle()
                changed = list(op.Gcode)
                self.assertNotEqual(changed, original)
                self.proj.doc.undo()
                self.settle()
                self.assertAlmostEqual(self.source.Shape.Volume, volume)
                self.assertAlmostEqual(self.proj.job.Model.Group[0].Shape.Volume, volume)
                self.assertEqual(list(op.Gcode), original)
                self.assertFalse(rotary.is_stale4(self.proj, self.proj.registry[op.Name]))
                self.proj.doc.redo()
                self.settle()
                self.assertLess(self.proj.job.Model.Group[0].Shape.Volume, volume)
                self.assertEqual(list(op.Gcode), changed)
                self.assertFalse(rotary.is_stale4(self.proj, self.proj.registry[op.Name]))
        finally:
            FreeCAD.removeDocumentObserver(observer)
