# SPDX-License-Identifier: LGPL-2.1-or-later
"""F5: reuse the exact STL shown in the placement page, without redundant scans."""
import os
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

import FreeCAD
import Mesh

from cam2027.project import importers, modelplace


class TestFastMeshImport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = FreeCAD.newDocument("FastMeshImport")
        self.mesh = Mesh.createBox(10, 20, 30)
        # Mesh.createBox is centred, unlike Part.makeBox.
        box = self.mesh.BoundBox
        self.mesh.translate(-box.XMin, -box.YMin, -box.ZMin)
        self.path = os.path.join(self.tmp.name, "placed.stl")
        self.mesh.write(self.path)

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def test_preview_stl_is_not_read_again(self):
        before = self.mesh.Topology
        matrix = FreeCAD.Matrix()
        matrix.move(FreeCAD.Vector(2, 3, 4))
        with patch.object(Mesh, "insert", side_effect=AssertionError("STL read twice")):
            result = importers.import_file(self.doc, self.path, matrix=matrix, source_mesh=self.mesh)
        self.assertEqual(result.kind, "solid")
        self.assertAlmostEqual(result.objects[0].Shape.Volume, 6000., places=6)
        self.assertAlmostEqual(result.objects[0].Shape.BoundBox.XMin, 2., places=6)
        self.assertEqual(self.mesh.Topology, before)
        self.assertEqual(result.objects[0].Label, "placed")

    def test_preview_mesh_clipping_matches_disk_import(self):
        matrix = FreeCAD.Matrix()
        matrix.scale(1.5, 0.75, 2.)
        matrix.move(FreeCAD.Vector(3, -2, -10))
        before = self.mesh.Topology
        # Force the surface path on a small fixture; keep production limits untouched.
        with patch.object(importers, "MESH_SOLID_MAX_FACETS", 1):
            expected = importers.import_file(self.doc, self.path, matrix=matrix, keep_above_z=0.)
            actual = importers.import_file(self.doc, self.path, matrix=matrix, keep_above_z=0.,
                                           source_mesh=self.mesh)
        a, b = actual.objects[0].Shape, expected.objects[0].Shape
        self.assertEqual(actual.kind, "surface")
        self.assertEqual(a.countElement("Face"), b.countElement("Face"))
        self.assertAlmostEqual(a.Area, b.Area, places=6)
        self.assertEqual(str(a.BoundBox), str(b.BoundBox))
        self.assertEqual(self.mesh.Topology, before)

    def test_other_mesh_formats_keep_their_reader(self):
        path = os.path.join(self.tmp.name, "parts.obj")
        self.mesh.write(path)
        with patch.object(Mesh, "insert", wraps=Mesh.insert) as insert:
            result = importers.import_file(self.doc, path, source_mesh=self.mesh)
        insert.assert_called_once_with(path, self.doc.Name)
        self.assertEqual(result.kind, "solid")

    def test_coloured_stl_keeps_its_reader(self):
        # Binary STL can carry colours which Mesh.insert attaches as FaceColors.
        with open(self.path, "r+b") as stream:
            stream.seek(84 + 48)
            stream.write(b"\xff\xff")
        with patch.object(Mesh, "insert", wraps=Mesh.insert) as insert:
            importers.import_file(self.doc, self.path, source_mesh=self.mesh)
        insert.assert_called_once_with(self.path, self.doc.Name)

    def test_ascii_stl_keeps_its_reader(self):
        # ASCII files can contain named solids; preserve the upstream segmentation.
        path = os.path.join(self.tmp.name, "ascii.ast")
        self.mesh.write(path)
        with open(path, "rb") as source, open(self.path, "wb") as target:
            target.write(source.read())
        with patch.object(Mesh, "insert", wraps=Mesh.insert) as insert:
            importers.import_file(self.doc, self.path, source_mesh=self.mesh)
        insert.assert_called_once_with(self.path, self.doc.Name)

    def test_project_placement_reuses_source_and_preserves_stock(self):
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        proj = Project.create("CachedPlacement", starter_library())
        try:
            proj.create_job([], stock={"kind": "box", "length": 40., "width": 50., "height": 60.,
                                       "origin": [0., 0., 0.]})
            stock = str(proj.job.Stock.Shape.BoundBox)
            with patch.object(Mesh, "insert", side_effect=AssertionError("STL read twice")):
                result, clones, info = proj.place_model(self.path, {"source_box": self.mesh.BoundBox},
                                                       source_mesh=self.mesh)
            self.assertEqual(len(clones), 1)
            self.assertAlmostEqual(clones[0].Shape.Volume, 6000., places=6)
            self.assertEqual(str(proj.job.Stock.Shape.BoundBox), stock)
            self.assertAlmostEqual(info["box"].ZMax, 60., places=6)
        finally:
            proj.close()

    def test_large_mesh_placement_does_not_check_closedness(self):
        mesh = types.SimpleNamespace(CountFacets=importers.MESH_SOLID_MAX_FACETS + 1,
                                     isSolid=Mock(return_value=True))
        obj = types.SimpleNamespace(Mesh=mesh)
        with patch.object(modelplace, "bake_mesh") as bake:
            importers._place(self.doc, [obj], FreeCAD.Matrix(), 0., "mesh")
        mesh.isSolid.assert_not_called()
        self.assertEqual(bake.call_args.args[2], 0.)

    def test_surface_classification_scans_closedness_once(self):
        for closed in (False, True):
            mesh = types.SimpleNamespace(CountFacets=importers.MESH_SOLID_MAX_FACETS + 1,
                                         isSolid=Mock(return_value=closed))
            obj = types.SimpleNamespace(Mesh=mesh, Label="Large STL")
            with patch.object(importers, "mesh_to_surface", return_value="surface"):
                result, warnings = importers.meshes_to_solids(self.doc, [obj])
            self.assertEqual(result, ["surface"])
            self.assertEqual(len(warnings), 1)
            mesh.isSolid.assert_called_once_with()

