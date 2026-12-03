# SPDX-License-Identifier: LGPL-2.1-or-later
"""C281: stock-first, single-face drawing projects use the C159 material check."""

import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

import FreeCAD
import Part
import Path

from cam2027.project import importers, jobsetup, sheet, sim
from cam2027.project.project import Project
from cam2027.tools.library import starter_library
from tests.test_nuit7_mc2d import SVG, machine, tool


class TestSingleFaceDrawingMaterialCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cam2027-mc2db-", dir=os.path.dirname(__file__))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        svg = os.path.join(self.tmp, "sign.svg")
        source = r"C:\Users\damou\Documents\fraiz-astra-work\n7\sign.svg"
        if os.path.isfile(source):
            shutil.copyfile(source, svg)
        else:  # Same drawing, for machines without the user's fixture.
            with open(svg, "w", encoding="utf-8") as fp:
                fp.write(SVG)
        self.lib = starter_library()
        self.proj = Project.create("Single face sign", self.lib, machine())
        self.addCleanup(self.proj.close)
        jobsetup.create_job(self.proj, dict(project_type="single", kind="box", length=200., width=150., height=12.))
        imported = self.proj.import_model(svg)
        jobsetup.adopt_import(self.proj, imported)
        self.rect = next(v for v in sheet.vector_objects(self.proj.doc) if len(v.Shape.Edges) == 4)

    def _operation(self, kind):
        mill, asm = tool(self.lib, "6 mm flat end mill") if kind == "profile" else tool(
            self.lib, "V-bit", lambda t: t.geometry.tip_included_angle_deg == 60.)
        params = dict(StartDepth=0., FinalDepth=-1., StepDown=1.)
        if kind == "chamfer":
            params = dict(Width=0.5, ExtraDepth=0.)
        return self.proj.add_operation(kind, kind, asm.id, mill.presets[0].id,
                                       base=[(self.rect, [])], params=params)[0]

    def test_intended_contour_engraving_and_chamfer_export(self):
        for kind in ("profile", "engrave", "chamfer"):
            self._operation(kind)
        rep = self.proj.material_check()
        self.assertEqual(sorted(rep["simulated"]), ["chamfer", "engrave", "profile"])
        self.assertGreater(rep["removed_volume"], 100.)
        self.assertEqual(rep["gouge_cells"], 0, (rep["gouge_max"], rep["gouge_at"]))
        self.assertTrue(rep.get("drawing"))
        self.assertEqual(rep["part_cells"], 0)
        self.assertFalse([m for level, m in self.proj.collision_issues() if level == "error"])
        result = self.proj.export_gcode(os.path.join(self.tmp, "sign.nc"), write_sheet=False)
        self.assertTrue(result["files"])
        self.assertTrue(all(os.path.isfile(p) for p in result["files"]))

    def test_each_drawing_operation_still_blocks_cuts_outside_its_drawing(self):
        for kind in ("profile", "engrave", "chamfer"):
            with self.subTest(kind=kind):
                op = self._operation(kind)
                self.proj.compute()
                # Deliberately wrong cut, away from the rectangle but inside the stock.
                op.Path = Path.Path("G0 X180 Y130 Z5\nG1 Z-1 F100\nG1 X190\nG0 Z5")
                with patch.object(self.proj, "compute"):
                    rep = self.proj.material_check()
                self.assertTrue(rep.get("drawing"))
                self.assertGreater(rep["gouge_cells"], 0)
                errors = [str(m) for level, m in self.proj.collision_issues() if level == "error"]
                self.assertTrue(any("outside its drawing" in m for m in errors), errors)
                # Deactivate this deliberately wrong path before the next operation.
                op.Active = False

    def test_solid_part_keeps_gouge_detection(self):
        part = self.proj.doc.addObject("Part::Feature", "Part")
        part.Shape = Part.makeBox(200., 150., 12., FreeCAD.Vector(0, 0, -12))
        self.proj.add_models_to_job([part])
        self._operation("profile")
        rep = self.proj.material_check()
        self.assertFalse(rep.get("drawing"))
        self.assertGreater(rep["gouge_cells"], 0)
        self.assertTrue(any(level == "error" for level, _m in self.proj.collision_issues()))

    def test_engraving_base_shapes_keeps_drawing_boundary(self):
        op = self._operation("engrave")
        op.Base = []
        op.BaseShapes = [self.rect]  # Whole drawing, rather than selected clone edges.
        rep = self.proj.material_check()
        self.assertEqual(rep["simulated"], ["engrave"])
        zmap = sim.ZMap(0., 0., 200., 150., 0.)
        zone = sheet.cut_zone(zmap, op, 10.)
        self.assertIsNotNone(zone)
        self.assertFalse(zone[-1, -1])
        op.Path = Path.Path("G0 X180 Y130 Z5\nG1 Z-1 F100\nG1 X190\nG0 Z5")
        with patch.object(self.proj, "compute"):
            rep = self.proj.material_check()
        self.assertGreater(rep["gouge_cells"], 0)
        self.assertTrue(any("outside its drawing" in str(m) for level, m in self.proj.collision_issues()
                            if level == "error"))

    def test_chamfer_on_generated_face_is_an_intended_cut(self):
        op = self._operation("chamfer")
        op.Base = [(self.proj.drawing_clone(self.rect, face=True), ["Face1"])]
        rep = self.proj.material_check()
        self.assertEqual(rep["simulated"], ["chamfer"])
        self.assertGreater(rep["removed_volume"], 0.)
        self.assertEqual(rep["gouge_cells"], 0)
        self.assertTrue(rep.get("drawing"))

    def test_mesh_surface_is_not_a_drawing_even_when_flat(self):
        surface = self.proj.doc.addObject("Part::Feature", "MeshSurface")
        surface.Shape = Part.makePlane(200., 150.)
        surface.addProperty("App::PropertyBool", importers.MESH_SURFACE_PROPERTY)
        setattr(surface, importers.MESH_SURFACE_PROPERTY, True)
        self.proj.add_models_to_job([surface])
        self.assertIsNone(sheet.job_panel(self.proj.job))


if __name__ == "__main__":
    unittest.main()
