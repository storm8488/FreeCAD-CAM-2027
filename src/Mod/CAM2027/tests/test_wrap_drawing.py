# SPDX-License-Identifier: LGPL-2.1-or-later
"""Opérations enroulées (poche, contour, gravure) : un modèle 3D (maillage, surface d'un maillage, son clone,
solide) ou un dessin démesuré est refusé avant tout calcul, à la création comme au calcul d'un projet existant
(la poche enroulée sur la figurine listait ses 870 000 arêtes : 15 Go et un calcul sans fin)."""

import os
import unittest

import FreeCAD

from tests.test_rotary_speed import _mesh_project


def _drawing(proj, name="Unrolled"):
    import Part

    V = FreeCAD.Vector
    obj = proj.doc.addObject("Part::Feature", name)
    obj.Shape = Part.makePolygon([V(5, 5, 0), V(30, 5, 0), V(30, 40, 0), V(5, 40, 0), V(5, 5, 0)])
    proj.doc.recompute()
    return obj


class TestWrapDrawingRefused(unittest.TestCase):
    def setUp(self):
        self.proj, self.surf, self.mesh, kind = _mesh_project("Wrap refused")
        self.addCleanup(self.proj.close)
        if kind != "surface":
            self.skipTest("FreeCAD sans surface de maillage")
        lib = self.proj.library
        flat = [t for t in lib.search("3 mm flat end mill") if t.tool_type == "endmill"][0]
        self.asm, self.preset = lib.assemblies_for_tool(flat.id)[0].id, flat.presets[0].id

    def test_3d_models_refused_at_creation(self):
        """Surface du maillage, son clone, le maillage, un solide : refusés tout de suite, rien n'est créé."""
        import Part
        from cam2027.i18n import tr_msg
        from cam2027.project import rotary, wrap

        proj = self.proj
        solid = proj.doc.addObject("Part::Feature", "Block")
        solid.Shape = Part.makeBox(10, 10, 10)
        clone = proj.job.Model.Group[0]
        before = len(proj.doc.Objects)
        for kind in ("wrap_pocket", "wrap_contour"):
            for obj in (self.surf, clone, self.mesh, solid):
                with self.assertRaises(wrap.DrawingRefused, msg=(kind, obj.Label)) as ctx:
                    rotary.add_operation(proj, kind, "W", self.asm, self.preset, base=[(obj, [])])
                self.assertIn("Rotary 3D finishing", str(ctx.exception))
                self.assertIn(obj.Label, tr_msg(ctx.exception))
        with self.assertRaises(wrap.DrawingRefused):
            proj.add_wrapped_engraving("E", self.asm, self.preset, [(self.surf, [])], -0.5, 0.5)
        self.assertEqual(len(proj.doc.Objects), before)  # ni contrôleur d'outil, ni opération laissés
        self.assertEqual(proj.wrapped_operations(), [])

    def test_too_many_edges_refused(self):
        from cam2027.project import rotary, wrap

        drawing = _drawing(self.proj)
        old = wrap.MAX_DRAWING_EDGES
        wrap.MAX_DRAWING_EDGES = 3
        try:
            with self.assertRaises(wrap.DrawingRefused) as ctx:
                rotary.add_operation(self.proj, "wrap_pocket", "W", self.asm, self.preset, base=[(drawing, [])])
        finally:
            wrap.MAX_DRAWING_EDGES = old
        self.assertIn("4 edges", str(ctx.exception))

    def test_existing_operation_fails_readably(self):
        """Projet existant dont la poche enroulée a la surface du maillage pour dessin : « Calculer » ne calcule
        pas sans fin, l'opération est en échec avec la raison ; une autre opération enroulée est calculée."""
        from cam2027.project import rotary

        proj = self.proj
        good, _r = rotary.add_operation(proj, "wrap_pocket", "Good", self.asm, self.preset,
                                        base=[(_drawing(proj), [])])
        bad, _r = rotary.add_operation(proj, "wrap_pocket", "Bad", self.asm, self.preset,
                                       base=[(_drawing(proj, "Other"), [])])
        reg = proj.registry
        reg[bad.Name]["wrap_base"] = [[self.surf.Name, []]]  # comme un projet fait avant le refus
        proj._save_registry(reg)
        proj.compute()
        self.assertEqual(list(bad.Gcode), [])
        self.assertEqual(proj.operation_state(bad), "failed")
        self.assertTrue(any("2D" in w for w in proj.registry[bad.Name]["warnings"]))
        self.assertIsNone(proj.doc.getObject(bad.Name + "_Preview"))
        self.assertGreater(len(good.Gcode), 10)
        self.assertNotEqual(proj.operation_state(good), "failed")


class TestWrapPocketBound(unittest.TestCase):
    def test_too_many_pocket_contours_refused(self):
        """Poche enroulée de plus de ``MAX_POCKET_CONTOURS`` contours fermés : refusée à la création (rien de créé),
        le contour enroulé du même dessin est accepté."""
        import Part
        from cam2027.project import rotary, wrap
        from tests.test_nuit5_c4 import rotary_machine
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        V = FreeCAD.Vector
        proj = Project.create("Pocket bound", starter_library(), rotary_machine())
        self.addCleanup(proj.close)
        step = os.path.join(__import__("tempfile").mkdtemp(), "c.step")
        Part.makeCylinder(20, 60, V(0, 0, 0), V(1, 0, 0)).exportStep(step)
        part = proj.import_model(step, label="R").objects[0]
        proj.create_job([part], stock={"kind": "cylinder_x", "radius": 20.0, "length": 64.0, "x_start": -2.0,
                                       "center": (0.0, 0.0)})
        dr = proj.doc.addObject("Part::Feature", "Squares")
        dr.Shape = Part.Compound([Part.makePolygon([V(x, 10, 0), V(x + 8, 10, 0), V(x + 8, 30, 0), V(x, 30, 0),
                                                    V(x, 10, 0)]) for x in (5, 20, 35)])
        proj.doc.recompute()
        flat = [t for t in proj.library.search("3 mm flat end mill") if t.tool_type == "endmill"][0]
        asm, preset = proj.library.assemblies_for_tool(flat.id)[0].id, flat.presets[0].id
        before = len(proj.doc.Objects)
        old = rotary.MAX_POCKET_CONTOURS
        rotary.MAX_POCKET_CONTOURS = 2
        try:
            with self.assertRaises(wrap.DrawingRefused) as ctx:
                rotary.add_operation(proj, "wrap_pocket", "P", asm, preset, base=[(dr, [])])
            self.assertEqual(len(proj.doc.Objects), before)
            op, _r = rotary.add_operation(proj, "wrap_contour", "C", asm, preset, base=[(dr, [])])
        finally:
            rotary.MAX_POCKET_CONTOURS = old
        self.assertIn("3 closed contours", str(ctx.exception))
        self.assertGreater(len(op.Gcode), 10)


class TestDrawingWires(unittest.TestCase):
    def test_loose_edges_same_as_before(self):
        """Arêtes hors des fils trouvées par ``hashCode`` : les mêmes qu'avec ``isSame`` (l'ancien calcul)."""
        import Part
        from cam2027.project import wrap

        V = FreeCAD.Vector
        doc = FreeCAD.newDocument("WrapWires")
        self.addCleanup(FreeCAD.closeDocument, doc.Name)
        square = Part.makePolygon([V(0, 0, 0), V(10, 0, 0), V(10, 10, 0), V(0, 10, 0), V(0, 0, 0)])
        loose = [Part.makeLine(V(20, 0, 0), V(30, 0, 0)), Part.makeLine(V(30, 0, 0), V(30, 5, 0)),
                 Part.makeCircle(2.0, V(50, 5, 0))]
        obj = doc.addObject("Part::Feature", "Mixed")
        obj.Shape = Part.Compound([square] + loose)
        shape = obj.Shape
        old = [e for e in shape.Edges if not any(e.isSame(we) for w in shape.Wires for we in w.Edges)]
        wires = wrap.drawing_wires([(obj, [])])
        self.assertEqual(len(old), 3)
        self.assertEqual(len(wires), 1 + len(Part.sortEdges(old)))
        self.assertAlmostEqual(sum(w.Length for w in wires), square.Length + sum(e.Length for e in loose), 6)


if __name__ == "__main__":
    unittest.main()
