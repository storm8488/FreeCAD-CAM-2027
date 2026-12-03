# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 7, C159 : contrôle matière d'un job « dessin 2D dans un panneau ».

Le panneau est le brut, pas la pièce : contour, gravure et chanfrein du dessin ne sont pas des entailles. Une coupe
hors de la région de son dessin (ici un contour décalé de 20 mm) en reste une, signalée comme telle."""

import os
import shutil
import tempfile
import unittest

import FreeCAD

from cam2027.tools.library import starter_library
from cam2027.project.project import Project
from cam2027.project.machine import MachineProfile
from cam2027.project import sheet as sheetmod

SVG = ('<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" width="120mm" height="80mm" '
       'viewBox="0 0 120 80"><rect x="10" y="10" width="60" height="30" fill="none" stroke="black"/>'
       '<circle cx="95" cy="25" r="14" fill="none" stroke="black"/>'
       '<path d="M 10 60 L 70 60 L 40 72 Z" fill="none" stroke="black"/></svg>')


def machine():
    return MachineProfile("test", controller="grbl", post_processor="grbl",
                          post_processor_args="--no-show-editor --precision=3")


def tool(lib, name, check=lambda t: True):
    t = [t for t in lib.search(name) if check(t)][0]
    return t, lib.assemblies_for_tool(t.id)[0]


class TestDrawingMaterialCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cam2027-mc2d-")

    def tearDown(self):
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _sign(self):
        svg = os.path.join(self.tmp, "sign.svg")
        with open(svg, "w", encoding="utf-8") as fp:
            fp.write(SVG)
        lib = starter_library()
        proj = Project.create("Sign", lib, machine())
        proj.import_model(svg)
        proj.create_sheet_job(thickness=12.0, margin=10.0)
        vectors = sheetmod.vector_objects(proj.doc)
        rect = [v for v in vectors if len(v.Shape.Edges) == 4][0]
        circle = [v for v in vectors if len(v.Shape.Edges) == 1][0]
        return proj, lib, rect, circle

    def test_intended_cuts_are_not_gouges(self):
        """Contour traversant, poche et gravure d'un dessin : aucune entaille."""
        proj, lib, rect, circle = self._sign()
        mill, asm = tool(lib, "6 mm flat end mill")
        vbit, vasm = tool(lib, "V-bit", lambda t: t.geometry.tip_included_angle_deg == 60.0)
        proj.add_operation("profile", "Cut out", asm.id, mill.presets[0].id,
                           base=[(proj.drawing_clone(rect), ["Edge%d" % i for i in range(1, 5)])],
                           params={"Side": "Outside", "StartDepth": 0.0, "FinalDepth": -12.0, "StepDown": 4.0})
        proj.add_operation("pocket2d", "Pocket", asm.id, mill.presets[0].id,
                           base=[(proj.drawing_clone(circle, face=True), ["Face1"])],
                           params={"StartDepth": 0.0, "FinalDepth": -3.0, "StepDown": 1.5})
        proj.add_operation("engrave", "Engrave", vasm.id, vbit.presets[0].id,
                           base=[(proj.drawing_clone(circle), ["Edge1"])],
                           params={"StartDepth": 0.0, "FinalDepth": -1.0, "StepDown": 1.0})
        rep = proj.material_check()
        self.assertEqual(sorted(rep["simulated"]), ["Cut out", "Engrave", "Pocket"])
        self.assertGreater(rep["removed_volume"], 1000.0)
        self.assertLessEqual(rep["gouge_max"], rep["tolerance"], rep["gouge_at"])
        self.assertTrue(rep.get("drawing"))
        self.assertEqual(rep["part_cells"], 0)  # pas de surface de pièce : pas de « reste sur la pièce »
        self.assertFalse([i for i in proj.collision_issues() if i[0] == "error"])
        from cam2027.gui.verification import verification_rows
        from cam2027.gui.commands import material_report_text

        rows = {r[0]: r for r in verification_rows(rep)}
        self.assertEqual(rows["Cuts outside the drawing"][1], "ok")
        self.assertNotIn("Gouges on the part", rows)
        self.assertNotIn("Stock left on the part", rows)
        self.assertIn("No cut outside the drawing", material_report_text(rep))

    def test_cut_outside_the_drawing_is_reported(self):
        """Contour décalé de 20 mm hors du rectangle (surépaisseur négative) : coupe hors du dessin signalée."""
        proj, lib, rect, _circle = self._sign()
        mill, asm = tool(lib, "6 mm flat end mill")
        proj.add_operation("profile", "Shifted", asm.id, mill.presets[0].id,
                           base=[(proj.drawing_clone(rect), ["Edge%d" % i for i in range(1, 5)])],
                           params={"Side": "Outside", "StartDepth": 0.0, "FinalDepth": -2.0, "StepDown": 2.0,
                                   "OffsetExtra": 20.0})
        rep = proj.material_check()
        self.assertAlmostEqual(rep["gouge_max"], 2.0, delta=0.05)
        x, y, _z = rep["gouge_at"]
        bb = rect.Shape.BoundBox
        self.assertTrue(x < bb.XMin - 10.0 or x > bb.XMax + 10.0 or y < bb.YMin - 10.0 or y > bb.YMax + 10.0,
                        rep["gouge_at"])
        errors = [str(m) for lvl, m in proj.collision_issues() if lvl == "error"]
        self.assertTrue(any("outside its drawing" in m for m in errors), errors)
        from cam2027.gui.verification import verification_rows

        rows = {r[0]: r for r in verification_rows(rep)}
        self.assertEqual(rows["Cuts outside the drawing"][1], "danger")


if __name__ == "__main__":
    unittest.main()
