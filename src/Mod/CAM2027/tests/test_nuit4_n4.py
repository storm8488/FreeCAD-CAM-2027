# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux N4 (nuit 4 : mémoire, longue session, fluidité) : ce qui se vérifie sans interface. Les mesures pilotées
comme un utilisateur sont dans ``gui_scenarios_n4.py`` (``n4-memory-bisect``) et ``gui_scenarios_d5.py``."""

import os
import tempfile
import unittest

import FreeCAD

from cam2027.project.machine import MachineProfile
from cam2027.project.project import Project
from cam2027.tools import bridge
from cam2027.tools.library import starter_library
from tests.test_pipeline import make_part


def _weakrefs():
    import gc
    import weakref

    gc.collect()
    return sum(1 for o in gc.get_objects() if type(o) is weakref.ref)


class TestNoLeakPerRead(unittest.TestCase):
    """FreeCAD 1.1.4 : ``obj.Propriété`` d'une propriété qui rend un objet laisse une référence faible à chaque
    lecture, jamais libérée. Le navigateur relit chaque opération à chaque rafraîchissement (dizaines de fois par
    opération ajoutée) : les lectures répétées passent par ``docobjects.prop``."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cam2027-n4-")
        cls.step = os.path.join(cls.tmp, "plate.step")
        make_part(cls.step)
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
        cls.proj = Project.create("N4Leak", starter_library(), MachineProfile(
            "test", controller="grbl", post_processor="grbl", post_processor_args="--no-show-editor --precision=3"))
        part = cls.proj.import_model(cls.step).objects[0]
        cls.proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        lib = cls.proj.library
        tool = lib.search("6 mm flat end mill")[0]
        asm = lib.assemblies_for_tool(tool.id)[0]
        cls.op, _rec = cls.proj.add_operation("profile", "Contour", asm.id, tool.presets[0].id,
                                              base=[(cls.proj.job.Model.Group[0], [])])
        cls.proj.compute()

    @classmethod
    def tearDownClass(cls):
        FreeCAD.closeDocument(cls.proj.doc.Name)

    def _leaked(self, fn, n=300):
        fn()
        before = _weakrefs()
        for _i in range(n):
            fn()
        return _weakrefs() - before

    def test_freecad_still_leaks_on_attribute_read(self):
        """Le défaut est bien celui de FreeCAD (si ce test échoue, FreeCAD est corrigé : ``prop`` reste juste)."""
        self.assertGreaterEqual(self._leaked(lambda: self.op.ToolController.HorizFeed), 300)

    def test_prop_does_not_leak(self):
        from cam2027.project.docobjects import prop

        self.assertEqual(self._leaked(lambda: prop(prop(self.op, "ToolController"), "HorizFeed")), 0)
        self.assertEqual(prop(prop(self.op, "ToolController"), "HorizFeed"), self.op.ToolController.HorizFeed)
        self.assertIsNone(prop(self.op, "NoSuchProperty"))
        self.assertEqual(prop(object(), "x", 7), 7)

    def test_navigator_reads_do_not_leak(self):
        from cam2027.project import operations as opsmod
        from cam2027.project.docobjects import prop

        tc = self.op.ToolController
        self.assertEqual(self._leaked(lambda: bridge.tool_controller_values(tc)), 0)
        self.assertEqual(self._leaked(lambda: opsmod._feed_key(self.op)), 0)
        path = prop(self.op, "Path")
        opsmod.path_stats(path, self.op)
        # la clé du cache lit la boîte englobante du parcours (une référence par lecture, pas d'autre accès)
        self.assertLessEqual(self._leaked(lambda: opsmod.path_stats(path, self.op)), 300 * 2)
        self.assertEqual(bridge.tool_controller_values(tc)["diameter_mm"], 6.0)


@unittest.skipUnless(bridge.tool_api() == "assets", "FreeCAD 1.1 tool API only")
class TestSharedToolBit(unittest.TestCase):
    """Les opérations d'un même outil partagent son ToolBit (et le corps de sa forme) : une douzaine d'objets de
    moins par opération, et 0,4 Mo de moins par opération ajoutée puis supprimée. Le ToolBit part avec la dernière
    opération qui l'utilise ; un autre outil a le sien ; après réouverture, le ToolBit enregistré est repris."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cam2027-n4-")
        cls.step = os.path.join(cls.tmp, "plate.step")
        make_part(cls.step)
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")

    def setUp(self):
        self.proj = Project.create("N4Share", starter_library(), MachineProfile(
            "test", controller="grbl", post_processor="grbl", post_processor_args="--no-show-editor --precision=3"))
        self.doc = self.proj.doc
        part = self.proj.import_model(self.step).objects[0]
        self.proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        self.lib = self.proj.library
        self.base = [(self.proj.job.Model.Group[0], [])]

    def tearDown(self):
        if self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def _add(self, name, kind="profile", label="Op"):
        tool = self.lib.search(name)[0]
        asm = self.lib.assemblies_for_tool(tool.id)[0]
        return self.proj.add_operation(kind, label, asm.id, tool.presets[0].id, base=self.base)

    def _bits(self):
        return sorted(o.Name for o in self.doc.Objects if getattr(o, "BitBody", None) is not None
                      or (o.TypeId == "Part::FeaturePython" and "ToolBitID" in o.PropertiesList))

    def test_same_tool_shares_the_toolbit(self):
        before = sorted(o.Name for o in self.doc.Objects)
        op1, rec1 = self._add("6 mm flat end mill", label="A")
        n1 = len(self.doc.Objects)
        op2, rec2 = self._add("6 mm flat end mill", label="B")
        self.assertEqual(rec1["toolbit"], rec2["toolbit"])
        self.assertNotEqual(rec1["tool_controller"], rec2["tool_controller"])
        self.assertLessEqual(len(self.doc.Objects) - n1, 3, "second operation: op + controller only")
        self.assertIs(op2.ToolController.Tool, op1.ToolController.Tool)
        self.proj.compute()
        self.assertGreater(len(op1.Path.Commands), 10)
        # même outil, mêmes réglages : même parcours par le ToolBit partagé
        self.assertEqual([c.toGCode() for c in op2.Path.Commands][1:], [c.toGCode() for c in op1.Path.Commands][1:])
        self.proj.remove_operation(op1)
        self.assertIsNotNone(self.doc.getObject(rec2["toolbit"]), "still used by the second operation")
        self.assertIsNotNone(op2.ToolController.Tool.BitBody)
        self.proj.remove_operation(op2)
        self.assertEqual(sorted(set(o.Name for o in self.doc.Objects) - set(before)), [])

    def test_other_tool_has_its_own(self):
        _op1, rec1 = self._add("6 mm flat end mill", label="A")
        _op2, rec2 = self._add("3 mm flat end mill", label="B")
        self.assertNotEqual(rec1["toolbit"], rec2["toolbit"])
        d1 = self.doc.getObject(rec1["toolbit"]).Diameter.Value
        d2 = self.doc.getObject(rec2["toolbit"]).Diameter.Value
        self.assertEqual((d1, d2), (6.0, 3.0))

    def test_reopened_project_reuses_the_saved_toolbit(self):
        _op1, rec1 = self._add("6 mm flat end mill", label="A")
        path = os.path.join(self.tmp, "share.FCStd")
        self.doc.saveAs(path)
        FreeCAD.closeDocument(self.doc.Name)
        self.proj = Project.open(path)
        self.doc = self.proj.doc
        self.lib = self.proj.library
        self.base = [(self.proj.job.Model.Group[0], [])]
        _op2, rec2 = self._add("6 mm flat end mill", label="B")
        self.assertEqual(rec2["toolbit"], rec1["toolbit"])
        self.proj.compute()

    def test_undo_of_a_sharing_add_keeps_the_toolbit(self):
        from cam2027.project import undo

        _op1, rec1 = self._add("6 mm flat end mill", label="A")
        self.doc.UndoMode = 1
        with undo.transaction(self.doc, "Add"):
            self._add("6 mm flat end mill", label="B")
        self.doc.undo()
        self.assertIsNotNone(self.doc.getObject(rec1["toolbit"]))
        self.assertIsNotNone(self.doc.getObject(rec1["toolbit"]).BitBody)


class TestTessellationOnce(unittest.TestCase):
    """Contrôle matière : la pièce n'est triangulée qu'une fois (``model_heights`` puis ``refine_gouges`` : deux
    appels C++ d'un tenant de 0,6-0,8 s sur le dragon), même résultat que deux triangulations séparées."""

    def test_same_arrays_and_same_report(self):
        import Part
        from cam2027.project import sim

        box = Part.makeBox(20, 10, 5)
        cyl = Part.makeCylinder(3, 5, FreeCAD.Vector(10, 5, 0))
        part = box.cut(cyl)
        del sim._TESSELLATIONS[:]
        p1, t1 = sim._tessellation(part, sim.MODEL_DEFLECTION)
        p2, t2 = sim._tessellation(part.copy(), sim.MODEL_DEFLECTION)  # autre forme (copie) : triangulée à part
        p3, t3 = sim._tessellation(part, sim.MODEL_DEFLECTION)
        self.assertIs(p3, p1)
        self.assertIsNot(p2, p1)
        self.assertEqual(p1.tolist(), p2.tolist())
        self.assertEqual(t1.tolist(), t2.tolist())
        points, triangles = part.copy(True, False).tessellate(sim.MODEL_DEFLECTION)
        self.assertEqual(p1.tolist(), [[v.x, v.y, v.z] for v in points])
        self.assertEqual(t1.tolist(), [list(t) for t in triangles])
        self.assertLessEqual(len(sim._TESSELLATIONS), sim._TESSELLATIONS_MAX)
        # une pièce de plusieurs corps (dessin du dragon : 26 faces) : chaque corps retrouvé au second passage
        parts = [Part.makeBox(1 + k, 2, 3) for k in range(6)]
        first = [sim._tessellation(s, sim.MODEL_DEFLECTION)[0] for s in parts]
        again = [sim._tessellation(s, sim.MODEL_DEFLECTION)[0] for s in parts]
        self.assertTrue(all(a is b for a, b in zip(first, again)))

    def test_material_check_unchanged(self):
        from cam2027.project import sim

        tmp = tempfile.mkdtemp(prefix="cam2027-n4-")
        step = os.path.join(tmp, "plate.step")
        make_part(step)
        proj = Project.create("N4Tess", starter_library(), MachineProfile(
            "test", controller="grbl", post_processor="grbl", post_processor_args="--no-show-editor --precision=3"))
        try:
            part = proj.import_model(step).objects[0]
            proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
            lib = proj.library
            tool = lib.search("6 mm flat end mill")[0]
            asm = lib.assemblies_for_tool(tool.id)[0]
            proj.add_operation("millface", "Facing", asm.id, tool.presets[0].id, base=[])
            proj.compute()
            del sim._TESSELLATIONS[:]
            with_memo = proj.material_check()
            top_memo = proj.last_zmap.top.copy()
            real = sim._tessellation

            def fresh_each_time(shape, deflection):
                del sim._TESSELLATIONS[:]
                return real(shape, deflection)

            sim._tessellation = fresh_each_time
            try:
                separate = proj.material_check()
            finally:
                sim._tessellation = real
            self.assertEqual(top_memo.tolist(), proj.last_zmap.top.tolist())
            for key in ("gouge_max", "gouge_cells", "removed_mm3"):
                if key in separate:
                    self.assertEqual(with_memo.get(key), separate.get(key), key)
        finally:
            FreeCAD.closeDocument(proj.doc.Name)


class TestVectorObjectsCheap(unittest.TestCase):
    """``sheet.vector_objects`` (ouverture des pages du flux 2D) : mêmes objets qu'avant, sans créer la liste des
    arêtes d'une pièce volumique (0,6-0,7 s d'interface figée sur un modèle importé)."""

    @staticmethod
    def _reference(doc):  # version d'avant N4, recopiée
        from cam2027.project import sheet

        out = []
        for o in doc.Objects:
            shape = getattr(o, "Shape", None)
            if shape is None or shape.isNull() or not shape.Edges or shape.Solids:
                continue
            if o.Name.endswith(sheet.FACE_SUFFIX) or o.Name.startswith("Clone") or o.TypeId not in sheet.VECTOR_TYPES:
                continue
            if o.Name.endswith(("_Preview", "_FlatArea")):
                continue
            out.append(o)
        return out

    def test_same_objects(self):
        import Part
        from cam2027.project import sheet

        doc = FreeCAD.newDocument("N4Vectors")
        try:
            V = FreeCAD.Vector
            solid = Part.makeBox(10, 10, 10)
            for k in range(30):
                solid = solid.cut(Part.makeCylinder(0.3, 20, V(0.5 + (k % 6) * 1.6, 0.5 + (k // 6) * 1.6, -5)))
            items = {
                "Solid": solid, "Square": Part.makePolygon([V(0, 0, 0), V(5, 0, 0), V(5, 5, 0), V(0, 0, 0)]),
                "Circle": Part.Wire(Part.makeCircle(3)), "Lines": Part.makeCompound([Part.makeLine(V(0, 0, 0), V(1, 0, 0))]),
                "Mixed": Part.makeCompound([Part.makeBox(1, 1, 1), Part.makeLine(V(0, 0, 0), V(1, 1, 0))]),
                "Plate": Part.makePlane(4, 4), "Point": Part.Vertex(V(1, 2, 3)), "Square_Face": Part.makePlane(2, 2),
                "Clone001": Part.Wire(Part.makeCircle(1)), "Wrap_Preview": Part.Wire(Part.makeCircle(2)),
            }
            for name, shape in items.items():
                o = doc.addObject("Part::Feature", name)
                o.Shape = shape
            doc.addObject("Part::Feature", "Empty")
            doc.addObject("App::FeaturePython", "Info")
            doc.recompute()
            self.assertEqual([o.Name for o in sheet.vector_objects(doc)], [o.Name for o in self._reference(doc)])
            self.assertEqual(sorted(o.Name for o in sheet.vector_objects(doc)), ["Circle", "Lines", "Plate", "Square"])
        finally:
            FreeCAD.closeDocument(doc.Name)


class TestRestCacheClosedDocuments(unittest.TestCase):
    def test_closed_documents_forgotten(self):
        from cam2027.project import rest

        doc = FreeCAD.newDocument("N4Rest")
        try:
            rest._CACHE[("N4NoSuchDocument", "Rest")] = ("fp", ("zmap", "reach"))
            rest._CACHE[(doc.Name, "Rest")] = ("fp", ("zmap", "reach"))
            rest.forget_closed_documents()
            self.assertNotIn(("N4NoSuchDocument", "Rest"), rest._CACHE)
            self.assertIn((doc.Name, "Rest"), rest._CACHE)
        finally:
            rest._CACHE.pop((doc.Name, "Rest"), None)
            FreeCAD.closeDocument(doc.Name)


if __name__ == "__main__":
    unittest.main()
