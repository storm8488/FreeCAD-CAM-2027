# SPDX-License-Identifier: LGPL-2.1-or-later
"""Dialogue « Usinage rotatif (axe A) » : fraise conique pour la finition 3D rotative, raison affichée pour le
contour et la poche enroulés ; ouverture du dialogue sans parcourir les arêtes d'une pièce maillée."""

import os
import tempfile
import unittest

import FreeCAD

from tests.test_nuit5_c4 import _app, rotary_machine


def _round_project(name, part_radius=15.0, stock_radius=20.0):
    import Part
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    step = os.path.join(tempfile.mkdtemp(prefix="cam2027-rd-"), "r.step")
    Part.makeCylinder(part_radius, 60, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0)).exportStep(step)
    lib = starter_library()
    proj = Project.create(name, lib, rotary_machine())
    part = proj.import_model(step, label="R").objects[0]
    proj.create_job([part], stock={"kind": "cylinder_x", "radius": stock_radius, "length": 64.0, "x_start": -2.0,
                                   "center": (0.0, 0.0)})
    return proj, lib


class TestMeshPartNotADrawing(unittest.TestCase):
    def test_mesh_surface_not_offered_as_unrolled_drawing(self):
        """Pièce maillée (surface d'un STL ouvert) dans le job, sélectionnée ou non : ni elle ni son clone ne sont
        proposés comme dessin déroulé (leurs arêtes ne sont plus listées : 23 à 35 s figées sur la figurine) ; le
        vrai dessin l'est."""
        import Mesh
        import Part
        from cam2027.gui.wrapdlg import drawing_candidates
        from cam2027.project import importers, sheet
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        tmp = tempfile.mkdtemp(prefix="cam2027-rdm-")
        cyl = Part.makeCylinder(12.0, 40.0, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0))
        pts, facets = cyl.tessellate(0.1)
        tris = [tuple(pts[i] for i in f) for f in facets]
        path = os.path.join(tmp, "open.stl")
        Mesh.Mesh(tris[:-2]).write(path)  # maillage ouvert : surface 3D, pas un solide
        proj = Project.create("Mesh rotary", starter_library(), rotary_machine())
        self.addCleanup(proj.close)
        res = proj.import_model(path, label="Fig")
        if res.kind != "surface":
            self.skipTest("FreeCAD sans surface de maillage")
        surf = res.objects[0]
        self.assertTrue(importers.is_mesh_surface(surf))
        proj.create_job([surf], stock={"kind": "cylinder_x", "radius": 20.0, "length": 44.0, "x_start": -2.0,
                                       "center": (0.0, 0.0)})
        clone = proj.job.Model.Group[0]
        drawing = proj.doc.addObject("Part::Feature", "Unrolled")
        V = FreeCAD.Vector
        drawing.Shape = Part.makePolygon([V(5, 5, 0), V(30, 5, 0), V(30, 40, 0), V(5, 40, 0), V(5, 5, 0)])
        proj.doc.recompute()
        self.assertNotIn(surf, sheet.vector_objects(proj.doc))
        self.assertEqual([o.Name for o in drawing_candidates(proj)], ["Unrolled"])
        self.assertEqual([o.Name for o in drawing_candidates(proj, [clone, surf])], ["Unrolled"])


class TestRotaryVBit(unittest.TestCase):
    def test_rotary_finishing_with_a_v_bit(self):
        """Finition 3D rotative avec la fraise V 60° (pointe 0,1 mm) : opération créée, pointe sur le cylindre de la
        pièce (R 15 dans un brut R 20 : Z déroulé -5) au milieu, jamais dessous."""
        import numpy as np
        from cam2027.project import rotary

        proj, lib = _round_project("Rotary V")
        self.addCleanup(proj.close)
        vbit = lib.search("60° V-bit")[0]
        self.assertEqual(vbit.tool_type, "vbit")
        cutter, r = rotary.make_cutter(vbit)
        self.assertAlmostEqual(r, vbit.geometry.diameter / 2.0)
        asm = lib.assemblies_for_tool(vbit.id)[0]
        op, rec = rotary.add_operation(proj, "rotary3d", "V finishing", asm.id, vbit.presets[0].id,
                                       params={"stepover": 2.0, "sample": 1.0})
        _l, moves = rotary.generate(proj, op)
        cuts = np.array([(m[1], m[3]) for m in moves if m[0] == "cut"])
        self.assertGreater(len(cuts), 100)
        self.assertGreater(cuts[:, 1].min(), -5.0 - 1e-3)  # jamais sous la surface de la pièce
        mid = cuts[(cuts[:, 0] > 10.0) & (cuts[:, 0] < 50.0)]
        self.assertTrue(np.allclose(mid[:, 1], -5.0, atol=0.02), (mid[:, 1].min(), mid[:, 1].max()))


class TestRotaryDialogTools(unittest.TestCase):
    def test_v_bit_offered_for_rotary_finishing_reason_otherwise(self):
        """Le dialogue accepte la fraise V pour la finition 3D et (nuit 6) pour le contour et la poche enroulés, avec
        la note qui dit comment elle y est décalée ; un foret reste refusé avec la raison ; repasser à la poche après
        avoir choisi la fraise V la garde ; le contour enroulé avec cette V n'entaille pas le dessin : son axe passe
        à la demi-largeur réelle de la V à la profondeur (bord OpenCamLib), pas au rayon de la queue."""
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        import Part

        from cam2027.gui import rotarydlg
        from cam2027.gui.rotarydlg import RotaryDialog
        from cam2027.i18n import tr
        from cam2027.project import rotary, wrap
        from tests.test_n6_tools4 import wrap_clearance

        proj, lib = _round_project("Rotary dialog tools")
        self.addCleanup(proj.close)
        vbit = lib.search("60° V-bit")[0]
        drill = lib.search("3 mm drill")[0]
        dlg = RotaryDialog(proj, None)
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.current_kind(), "wrap_pocket")
        self.assertTrue(dlg.asm.fits(vbit))
        self.assertFalse(dlg.asm.fits(drill))
        self.assertEqual(dlg.asm.reject_reason(drill), tr(rotarydlg.WRAP_TOOL_REASON))
        self.assertFalse(dlg.tool_note.isHidden())
        self.assertEqual(dlg.tool_note.text(), tr(rotarydlg.WRAP_TOOL_NOTE))
        dlg.kind.setCurrentIndex(dlg.kind.findData("rotary3d"))
        self.assertTrue(dlg.asm.fits(vbit))
        self.assertTrue(dlg.tool_note.isHidden())
        dlg.asm.user_chose = True  # comme « Choisir » de la bibliothèque (sans toucher à celle de l'utilisateur)
        dlg.asm.set_assembly(proj.library.assemblies_for_tool(vbit.id)[0].id)
        self.assertEqual(dlg.asm.tool().tool_type, "vbit")
        dlg.kind.setCurrentIndex(dlg.kind.findData("wrap_pocket"))
        self.assertEqual(dlg.asm.tool().tool_type, "vbit")
        # parcours réel : contour extérieur enroulé de 1 mm avec la V (brut R20)
        depth = -1.0
        drw = proj.doc.addObject("Part::Feature", "Drw")
        drw.Shape = Part.makePolygon([FreeCAD.Vector(10, 10, 0), FreeCAD.Vector(30, 10, 0),
                                      FreeCAD.Vector(30, 30, 0), FreeCAD.Vector(10, 30, 0),
                                      FreeCAD.Vector(10, 10, 0)])
        proj.doc.recompute()
        op, _rec = rotary.add_operation(proj, "wrap_contour", "V contour", proj.library.assemblies_for_tool(vbit.id)[0].id,
                                        vbit.presets[0].id, base=[(drw, [])], params={"depth": depth})
        reach = wrap.engrave_reach(vbit, depth)
        self.assertLess(reach, vbit.geometry.diameter / 2.0 - 1.0)  # bien plus étroite que la queue
        cutter = rotary.make_cutter(vbit)[0]
        self.assertAlmostEqual(rotary._edge_rise(cutter, reach * 0.999), -depth, delta=0.01)
        _l, moves = rotary.generate(proj, op)
        inside, dist = wrap_clearance(moves, (10.0, 10.0, 30.0, 30.0), 20.0, depth)
        self.assertTrue(len(dist) and not inside.any())
        self.assertGreaterEqual(float(dist.min()), reach - 0.02)
        self.assertAlmostEqual(float(dist.min()), reach, delta=0.05)


if __name__ == "__main__":
    unittest.main()
