# SPDX-License-Identifier: LGPL-2.1-or-later
"""F5: faces of a big mesh surface built in worker processes, identical to the serial build."""
import os
import subprocess
import unittest
from unittest.mock import patch

import FreeCAD
import Mesh

from cam2027.project import importers, workers


def _small_limits():
    """Several chunks and workers on a small fixture; production limits untouched."""
    from cam2027.project import parallel_surface

    return [patch.object(importers, "MESH_SURFACE_CHUNK", 500),
            patch.object(parallel_surface, "MIN_FACETS", 1000),
            patch.object(parallel_surface, "MAX_WORKERS", 3)]


class TestParallelSurface(unittest.TestCase):
    def setUp(self):
        from cam2027.project import parallel_surface

        self.ps = parallel_surface
        self.mesh = Mesh.createSphere(10.0, 50)
        self.patches = _small_limits()
        for p in self.patches:
            p.start()
        self.doc = FreeCAD.newDocument("ParallelSurface")

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        FreeCAD.closeDocument(self.doc.Name)

    def _serial(self):
        points, facets = self.mesh.Topology
        return importers._surface_from_topology(points, facets, 0.05)

    def test_faces_match_the_serial_build(self):
        self.assertGreater(self.mesh.CountFacets, 4 * 500)
        serial = self._serial()
        par = self.ps.surface(self.mesh, 0.05)
        self.assertIsNotNone(par)
        self.assertEqual(len(par.childShapes()), len(serial.childShapes()))
        for a, b in zip(par.childShapes(), serial.childShapes()):
            self.assertEqual(a.countElement("Face"), b.countElement("Face"))
        fa, fb = par.Faces, serial.Faces
        self.assertEqual(len(fa), self.mesh.CountFacets)
        self.assertEqual(len(fa), len(fb))
        for a, b in zip(fa, fb):
            self.assertEqual([tuple(v.Point) for v in a.OuterWire.OrderedVertexes],
                             [tuple(v.Point) for v in b.OuterWire.OrderedVertexes])
            self.assertEqual(a.Orientation, b.Orientation)
            self.assertEqual(a.Tolerance, b.Tolerance)
            self.assertAlmostEqual(a.Area, b.Area, delta=1e-12 * max(b.Area, 1.0))
        self.assertEqual(str(par.BoundBox), str(serial.BoundBox))
        self.assertEqual(par.tessellate(0.01), serial.tessellate(0.01))

    def test_mesh_to_surface_uses_the_workers_and_stays_a_mesh_source(self):
        from cam2027.project import sim

        obj = self.doc.addObject("Mesh::Feature", "fig")
        obj.Mesh = self.mesh
        with patch.object(importers, "_surface_from_topology", side_effect=AssertionError("serial build")):
            surf = importers.mesh_to_surface(self.doc, obj)
        self.assertEqual(surf.Shape.countElement("Face"), self.mesh.CountFacets)
        source = sim._mesh_source(surf.Shape)
        self.assertIsNotNone(source)
        self.assertEqual(len(source[1]), self.mesh.CountFacets)

    def test_small_mesh_stays_in_series(self):
        small = Mesh.createBox(1, 2, 3)
        with patch.object(workers, "start", side_effect=AssertionError("process started")):
            self.assertIsNone(self.ps.surface(small, 0.05))

    def _dying_worker(self):
        exe = self.ps._python()
        self.assertIsNotNone(exe)
        return patch.object(self.ps, "_command", return_value=[exe, "-c", "import sys; sys.exit(3)"])

    def test_dead_worker_is_reported_not_retried_in_series(self):
        # Point 9 of the user feedback: never fall back to a heavy serial build in the GUI thread.
        with self._dying_worker():
            with self.assertRaises(self.ps.WorkerFailure) as ctx:
                self.ps.surface(self.mesh, 0.05)
        self.assertIn("3", str(ctx.exception))

    def test_dead_worker_gives_a_clear_message_and_imports_nothing(self):
        from cam2027.i18n import UserError, language, set_language, tr_msg

        obj = self.doc.addObject("Mesh::Feature", "fig")
        obj.Label = "carp"
        obj.Mesh = self.mesh
        with self._dying_worker(), \
                patch.object(importers, "_surface_from_topology", side_effect=AssertionError("serial build")):
            with self.assertRaises(UserError) as ctx:
                importers.mesh_to_surface(self.doc, obj)
        self.assertEqual([o.Name for o in self.doc.Objects], [])  # nothing half-imported
        self.assertIn("carp", str(ctx.exception))
        self.assertIn("Import", str(ctx.exception))  # what to do: retry the import
        before = language()
        set_language("fr")
        try:
            text = tr_msg(ctx.exception)
        finally:
            set_language(before)
        self.assertIn("Importer", text)
        self.assertNotIn("worker processes", text)

    def test_stop_kills_the_workers(self):
        started = []
        real = workers.start

        def start(*args, **kw):
            proc = real(*args, **kw)
            started.append(proc)
            return proc

        class Stopped(BaseException):
            pass

        with patch.object(workers, "start", side_effect=start), \
                patch.object(self.ps, "_keep_gui_alive", side_effect=Stopped()):
            with self.assertRaises(Stopped):
                self.ps.surface(self.mesh, 0.05)
        self.assertTrue(started)
        for proc in started:
            self.assertIsNotNone(proc.poll(), "worker still running after a stop")


if __name__ == "__main__":
    unittest.main()
