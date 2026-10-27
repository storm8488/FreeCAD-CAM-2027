# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux D6 du jour 5 : compatibilité préparée avec FreeCAD 26 (build hebdomadaire 2026.10.21), sans rien changer
sous 1.1.4. Les mêmes tests passent sur les deux versions ; ce qu'ils attendent dépend de la génération."""

import os
import tempfile
import unittest

import FreeCAD
import Part

from cam2027 import compat, compat26
from cam2027.project import operations
from cam2027.project.machine import MachineProfile
from cam2027.project.project import Project
from cam2027.tools.library import starter_library


class _FakeOp(object):
    def __init__(self, props):
        self.PropertiesList = list(props)


class TestGeneration(unittest.TestCase):
    def test_generation_follows_version(self):
        expected = "26" if compat.freecad_version() >= (1, 2, 0) else "1.1"
        self.assertEqual(compat26.generation(), expected)
        self.assertEqual(compat26.is_next_generation(), expected == "26")

    def test_1_1_name_wins(self):
        """Nom 1.1.4 présent : pris tel quel, sans conversion, même si le nom 26 existe aussi."""
        op = _FakeOp(["HelixDiameterLimit", "HelixMaxDiameterPercent", "ZigZagAngle", "Angle"])
        self.assertEqual(compat26.param_alias(op, "HelixDiameterLimit"), ("HelixDiameterLimit", None, None))
        self.assertEqual(compat26.param_alias(op, "ZigZagAngle"), ("ZigZagAngle", None, None))

    def test_renamed_and_unknown(self):
        op = _FakeOp(["Angle", "HelixMaxRampAngle", "StartAt"])
        self.assertEqual(compat26.param_alias(op, "ZigZagAngle")[0], "Angle")
        self.assertEqual(compat26.param_alias(op, "HelixAngle")[0], "HelixMaxRampAngle")
        self.assertEqual(compat26.param_alias(op, "StartSide")[0], "StartAt")
        self.assertIsNone(compat26.param_alias(op, "MinTravel"))
        self.assertIsNone(compat26.param_alias(op, "NoSuchProperty"))


class _EnumOp(_FakeOp):
    def __init__(self, props, choices):
        _FakeOp.__init__(self, props)
        self.choices = choices

    def getEnumerationsOfProperty(self, name):
        return self.choices.get(name, [])


class TestApiShims(unittest.TestCase):
    def test_enum_values(self):
        old = _EnumOp(["ClearingPattern", "ExtraOffset"], {"ClearingPattern": ["ZigZag", "ZigZagOffset"],
                                                           "ExtraOffset": ["None", "Drill Tip", "2x Drill Tip"]})
        self.assertEqual(compat26.enum_value(old, "ClearingPattern", "ZigZagOffset"), ("ZigZagOffset", {}))
        self.assertEqual(compat26.enum_value(old, "ExtraOffset", "Drill Tip"), ("Drill Tip", {}))
        new = _EnumOp(["ClearingPattern", "ExtraOffset", "FinishingPasses"],
                      {"ClearingPattern": ["ZigZag", "Offset"], "ExtraOffset": ["None", "Tool Tip", "2x Tool Tip"]})
        self.assertEqual(compat26.enum_value(new, "ClearingPattern", "ZigZagOffset"), ("ZigZag", {"FinishingPasses": 1}))
        self.assertEqual(compat26.enum_value(new, "ExtraOffset", "2x Drill Tip"), ("2x Tool Tip", {}))
        self.assertEqual(compat26.enum_value(new, "ExtraOffset", "Bogus"), ("Bogus", {}))  # FreeCAD refusera

    def test_dressup_constructor_and_tags(self):
        class Obj(object):
            Base = None

        class Old(object):
            def __init__(self, obj):
                self.args = (obj,)

            def generateTags(self, obj, count):
                self.count = count

        class New(object):
            def __init__(self, obj, base):
                obj.Base = base
                self.minCount, self.maxCount = 2, 4

            def generateTags(self, obj):
                self.count = (self.minCount, self.maxCount)

        for cls, expected in ((Old, 5), (New, (5, 5))):
            obj = Obj()
            proxy = compat26.make_dressup(type("M", (), {"ObjectDressup": cls}), obj, "base")
            self.assertEqual(obj.Base, "base")
            compat26.generate_tags(proxy, obj, 5)
            self.assertEqual(proxy.count, expected)

    def test_unbalanced_comment_from_the_new_post(self):
        """Post grbl de FreeCAD 26 : « (Registration holes dowels)) » (la « ( » intérieure retirée, pas la « ) ») ;
        GRBL lisait la « ) » en trop comme du G-code. Commentaires sains inchangés (1.1.4)."""
        from cam2027.project import export

        self.assertEqual(export.flat_comments("(Registration holes dowels))\nG0 X1\n"),
                         "(Registration holes dowels])\nG0 X1\n")
        sane = "(Begin operation: Pocket)\nG0 X1 Y2\n(M6 T1)\n"
        self.assertIs(export.flat_comments(sane), sane)
        self.assertEqual(export.analyze_gcode(export.flat_comments("(a b))\nG0 X1\n"))["bad_lines"], 0)

    def test_patches_installed_on_this_freecad(self):
        """Ébauche 3D par régions, V-carving et sa profondeur exacte : installés sur 1.1.4 et sur le build 26
        (empreintes de l'une ou l'autre version)."""
        mod = operations.strategy_module("vcarve")
        self.assertTrue(getattr(mod.ObjectVcarve.buildMedialWires, "cam2027_patched", False))
        self.assertTrue(getattr(mod._getPartEdges, "cam2027_patched", False))
        adaptive = operations.strategy_module("rough3d")
        self.assertTrue(getattr(adaptive._workingEdgeHelperRoughing, "cam2027_patched", False))
        # calcul parallèle de l'adaptative : seulement sur l'ancienne API de area.Adaptive2d
        area = getattr(adaptive.area, "_area", adaptive.area)
        self.assertEqual(getattr(adaptive.area, "cam2027_parallel", False), not compat26.adaptive2d_next_api(area))


def _project(name):
    path = os.path.join(tempfile.mkdtemp(prefix="cam2027-d6-"), "plate.step")
    Part.makeBox(60, 40, 10).cut(Part.makeBox(30, 20, 4, FreeCAD.Vector(15, 10, 6))).exportStep(path)
    lib = starter_library()
    proj = Project.create(name, lib, MachineProfile("test", controller="grbl", post_processor="grbl",
                                                    post_processor_args="--no-show-editor --precision=3"))
    part = proj.import_model(path, label="Plate").objects[0]
    proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 0.0, "z_bottom": 0.0})
    clone = proj.job.Model.Group[0]
    floor = next("Face%d" % (i + 1) for i, f in enumerate(clone.Shape.Faces)
                 if f.BoundBox.ZLength < 1e-6 and abs(f.BoundBox.ZMin - 6.0) < 1e-6)
    tool = lib.search("6 mm flat end mill")[0]
    return proj, lib, tool, [(clone, [floor])]


class TestRenamedProperties(unittest.TestCase):
    def tearDown(self):
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)

    def test_adaptive_helix(self):
        """Hélice de l'adaptative : 1.1.4 garde ``HelixDiameterLimit`` en mm ; en 26 la consigne arrive dans
        ``HelixMaxDiameterPercent`` (% de l'outil Ø6) au lieu d'être ignorée, et se relit en mm."""
        proj, lib, tool, base = _project("D6 adaptive")
        op, _r = proj.add_operation("adaptive", "Adaptive", lib.assemblies_for_tool(tool.id)[0].id, tool.presets[0].id,
                                    base=base, params={"HelixDiameterLimit": 5.7, "HelixAngle": 3.0})
        ignored = operations.set_params(op, {"HelixDiameterLimit": 5.7, "HelixAngle": 3.0})
        self.assertEqual(ignored, [])
        if "HelixDiameterLimit" in op.PropertiesList:  # FreeCAD 1.1.x : inchangé
            self.assertAlmostEqual(op.HelixDiameterLimit.Value, 5.7, places=6)
            self.assertAlmostEqual(op.HelixAngle.Value, 3.0, places=6)
        else:
            self.assertEqual(op.HelixMaxDiameterPercent, 95)
            self.assertAlmostEqual(op.HelixMaxRampAngle.Value, 3.0, places=6)
        values = operations.read_params(op, ["HelixDiameterLimit", "HelixAngle"])
        self.assertAlmostEqual(values["HelixDiameterLimit"], 5.7, places=3)
        self.assertAlmostEqual(values["HelixAngle"], 3.0, places=6)

    def test_pocket_zigzag_angle(self):
        proj, lib, tool, base = _project("D6 pocket")
        op, _r = proj.add_operation("pocket", "Pocket", lib.assemblies_for_tool(tool.id)[0].id, tool.presets[0].id,
                                    base=base, params={})
        self.assertEqual(operations.set_params(op, {"ZigZagAngle": 30.0}), [])
        real = "ZigZagAngle" if "ZigZagAngle" in op.PropertiesList else "Angle"
        self.assertAlmostEqual(float(getattr(op, real)), 30.0, places=6)
        self.assertAlmostEqual(operations.read_params(op, ["ZigZagAngle"])["ZigZagAngle"], 30.0, places=6)


if __name__ == "__main__":
    unittest.main()
