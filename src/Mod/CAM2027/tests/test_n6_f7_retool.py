# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, F7 : changer la fraise d'une opération 4 axes / enroulée déjà calculée, sans la recréer.

Le dialogue de modification garde l'outil et le préréglage modifiables ; « OK » recalcule le parcours avec le
nouvel outil (contrôles, pas recalculé depuis la hauteur de crête, contrôle matière invalidé) ; un outil refusé
remet l'opération telle qu'elle était."""

import unittest

import FreeCAD

from tests.test_nuit5_c4 import _app
from tests.test_rotary_dialog import _round_project


def _asm(lib, name):
    tool = lib.search(name)[0]
    return lib.assemblies_for_tool(tool.id)[0].id, tool.presets[0].id, tool


def _drawing(proj):
    import Part

    V = FreeCAD.Vector
    obj = proj.doc.addObject("Part::Feature", "Unrolled")
    obj.Shape = Part.makePolygon([V(10, 20, 0), V(40, 20, 0), V(40, 50, 0), V(10, 50, 0), V(10, 20, 0)])
    proj.doc.recompute()
    return obj


def _fake_check(proj):
    """Contrôle matière enregistré pour les parcours actuels (comme après « Contrôle matière »)."""
    proj.info.addProperty("App::PropertyString", "MaterialCheck", "CAM2027", "") \
        if "MaterialCheck" not in proj.info.PropertiesList else None
    import json
    proj.info.MaterialCheck = json.dumps({"fingerprint": proj._paths_fingerprint()})


class TestRetoolRotaryOperation(unittest.TestCase):
    def setUp(self):
        self.proj, self.lib = _round_project("F7 retool")
        self.addCleanup(self.proj.close)

    def _rough(self):
        from cam2027.project import rotary

        asm, preset, _t = _asm(self.lib, "6 mm flat end mill")
        op, _rec = rotary.add_operation(self.proj, "rotary4_rough", "Rough", asm, preset,
                                        params={"stepover": 3.0, "sample": 1.0, "step_down": 3.0})
        return op

    def test_new_tool_recomputes_the_path(self):
        """Ébauche 4 axes faite à la 6 mm plate, passée à la 3 mm plate : registre, contrôleur d'outil, G-code et
        empreinte 4 axes suivent la nouvelle fraise ; le contrôle matière d'avant ne vaut plus."""
        from cam2027.project import rotary

        op = self._rough()
        before = op.Path.toGCode()
        old_tc = op.ToolController.Name
        _fake_check(self.proj)
        self.assertTrue(self.proj.last_check())
        asm, preset, tool = _asm(self.lib, "3 mm flat end mill")
        rotary.update_operation(self.proj, op, assembly_id=asm, preset_id=preset)
        rec = self.proj.registry[op.Name]
        self.assertEqual((rec["tool_id"], rec["assembly_id"], rec["preset_id"]), (tool.id, asm, preset))
        self.assertNotEqual(op.ToolController.Name, old_tc)
        self.assertIsNone(self.proj.doc.getObject(old_tc))
        self.assertAlmostEqual(float(op.ToolController.Tool.Diameter), 3.0)
        self.assertNotEqual(op.Path.toGCode(), before)
        self.assertFalse(rotary.is_stale4(self.proj, rec))
        self.assertIsNone(self.proj.last_check())  # contrôle matière à relancer

    def test_refused_tool_leaves_the_operation_unchanged(self):
        """Foret pour une ébauche 4 axes : refusé, outil, contrôleur et parcours d'avant gardés."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        op = self._rough()
        rec0 = self.proj.registry[op.Name]
        before, tc0 = op.Path.toGCode(), op.ToolController.Name
        asm, preset, _t = _asm(self.lib, "3 mm drill")
        with self.assertRaises(UserError):
            rotary.update_operation(self.proj, op, assembly_id=asm, preset_id=preset, stepover=2.0)
        rec = self.proj.registry[op.Name]
        self.assertEqual((rec["tool_id"], rec["params"]["stepover"]), (rec0["tool_id"], 3.0))
        self.assertEqual(op.ToolController.Name, tc0)
        self.assertEqual(op.Path.toGCode(), before)

    def test_failed_computation_puts_the_old_tool_back(self):
        """Nouveau calcul en échec (réglage impossible) : l'ancienne fraise revient dans le registre et le
        contrôleur d'outil, avec ses surcharges d'avance."""
        from cam2027.project import rotary

        op = self._rough()
        self.proj.set_operation_feeds(op, {"feed_mm_min": 1234.0})
        rec0 = self.proj.registry[op.Name]
        asm, preset, _t = _asm(self.lib, "3 mm flat end mill")
        with self.assertRaises(Exception):
            rotary.update_operation(self.proj, op, assembly_id=asm, preset_id=preset, stepover=float("nan"))
        rec = self.proj.registry[op.Name]
        self.assertEqual((rec["tool_id"], rec["assembly_id"]), (rec0["tool_id"], rec0["assembly_id"]))
        self.assertEqual(rec["params"], rec0["params"])
        self.assertEqual(rec.get("overrides"), {"feed_mm_min": 1234.0})
        self.assertAlmostEqual(float(op.ToolController.Tool.Diameter), 6.0)
        self.assertAlmostEqual(float(op.ToolController.HorizFeed.getValueAs("mm/min")), 1234.0)

    def test_scallop_stepover_follows_the_new_tool(self):
        """Finition 3D rotative en mode hauteur de crête : le pas calculé change avec la fraise."""
        from cam2027.project import rotary

        asm, preset, _t = _asm(self.lib, "6 mm ball end mill")
        op, _rec = rotary.add_operation(self.proj, "rotary3d", "Finish", asm, preset,
                                        params={"stepover_mode": "scallop", "scallop_height": 0.05, "sample": 1.0})
        step6 = self.proj.registry[op.Name]["info"]["computed_stepover"]
        asm, preset, _t = _asm(self.lib, "60° V-bit")
        rotary.update_operation(self.proj, op, assembly_id=asm, preset_id=preset)
        step_v = self.proj.registry[op.Name]["info"]["computed_stepover"]
        self.assertLess(step_v, step6)
        self.assertEqual(self.proj.registry[op.Name]["params"]["stepover_mode"], "scallop")

    def test_wrapped_pocket_drawing_and_tool_can_change(self):
        """Poche enroulée : autre dessin déroulé et autre fraise sans recréer l'opération."""
        from cam2027.project import rotary

        first = _drawing(self.proj)
        second = _drawing(self.proj)
        asm, preset, _t = _asm(self.lib, "6 mm flat end mill")
        op, _rec = rotary.add_operation(self.proj, "wrap_pocket", "Pocket", asm, preset, base=[(first, [])],
                                        params={"depth": -1.0, "step_down": 1.0})
        asm, preset, tool = _asm(self.lib, "3 mm flat end mill")
        rotary.update_operation(self.proj, op, assembly_id=asm, preset_id=preset, base=[(second, [])])
        rec = self.proj.registry[op.Name]
        self.assertEqual(rec["tool_id"], tool.id)
        self.assertEqual(rec["wrap_base"], [[second.Name, []]])

    def test_wrapped_engraving_tool_can_change(self):
        """Gravure enroulée : autre fraise V, parcours recalculé."""
        asm, preset, _t = _asm(self.lib, "60° V-bit")
        drawing = _drawing(self.proj)
        op, _rec = self.proj.add_wrapped_engraving("Engrave", asm, preset, [(drawing, [])], -0.5, 0.25)
        tc0 = op.ToolController.Name
        asm, preset, tool = _asm(self.lib, "90° V-bit")
        self.proj.update_wrapped_engraving(op, assembly_id=asm, preset_id=preset)
        self.assertEqual(self.proj.registry[op.Name]["tool_id"], tool.id)
        self.assertNotEqual(op.ToolController.Name, tc0)


class TestRetoolDialogs(unittest.TestCase):
    def setUp(self):
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        self.proj, self.lib = _round_project("F7 dialogs")
        self.addCleanup(self.proj.close)

    def test_rotary_dialog_changes_the_tool_of_a_computed_operation(self):
        """Modification d'une ébauche 4 axes calculée : outil et préréglage modifiables, stratégie verrouillée avec
        son explication ; « OK » recalcule avec la nouvelle fraise."""
        from cam2027.gui.rotarydlg import RotaryDialog
        from cam2027.project import rotary

        asm, preset, _t = _asm(self.lib, "6 mm flat end mill")
        op, _rec = rotary.add_operation(self.proj, "rotary4_rough", "Rough", asm, preset,
                                        params={"stepover": 3.0, "sample": 1.0, "step_down": 3.0})
        before = op.Path.toGCode()
        dlg = RotaryDialog(self.proj, None, op=op)
        self.addCleanup(dlg.deleteLater)
        self.assertTrue(dlg.asm.isEnabled() and dlg.preset.isEnabled())
        self.assertFalse(dlg.kind.isEnabled())
        self.assertTrue(dlg.kind.toolTip())
        asm, preset, tool = _asm(self.lib, "3 mm flat end mill")
        dlg.asm.user_chose = True
        dlg.asm.set_assembly(asm)
        self.assertEqual(dlg.preset.currentData(), preset)
        dlg.apply()
        self.assertEqual(self.proj.registry[op.Name]["tool_id"], tool.id)
        self.assertAlmostEqual(float(op.ToolController.Tool.Diameter), 3.0)
        self.assertNotEqual(op.Path.toGCode(), before)

    def test_rotary_dialog_wrapped_pocket_new_then_other_drawing(self):
        """Poche enroulée créée par le dialogue, puis rouverte : autre dessin et autre fraise ; un dessin non
        touché garde ses sous-éléments."""
        from cam2027.gui.rotarydlg import RotaryDialog

        first, second = _drawing(self.proj), _drawing(self.proj)
        dlg = RotaryDialog(self.proj, None, kind="wrap_pocket")
        self.addCleanup(dlg.deleteLater)
        dlg.drawing.setCurrentIndex(dlg.drawing.findData(first.Name))
        asm, _p, _t = _asm(self.lib, "6 mm flat end mill")
        dlg.asm.user_chose = True
        dlg.asm.set_assembly(asm)
        dlg.depth.setValue(1.0)
        op = dlg.apply()
        self.assertEqual(self.proj.registry[op.Name]["wrap_base"], [[first.Name, []]])
        dlg2 = RotaryDialog(self.proj, None, op=op)
        self.addCleanup(dlg2.deleteLater)
        self.assertTrue(dlg2.drawing.isEnabled())
        dlg2.drawing.setCurrentIndex(dlg2.drawing.findData(second.Name))
        asm, _p, tool = _asm(self.lib, "3 mm flat end mill")
        dlg2.asm.user_chose = True
        dlg2.asm.set_assembly(asm)
        dlg2.apply()
        rec = self.proj.registry[op.Name]
        self.assertEqual((rec["wrap_base"], rec["tool_id"]), ([[second.Name, []]], tool.id))

    def test_wrap_dialog_changes_the_tool(self):
        from cam2027.gui.wrapdlg import WrapDialog

        asm, preset, _t = _asm(self.lib, "60° V-bit")
        drawing = _drawing(self.proj)
        op, _rec = self.proj.add_wrapped_engraving("Engrave", asm, preset, [(drawing, [])], -0.5, 0.25)
        dlg = WrapDialog(self.proj, None, op=op)
        self.addCleanup(dlg.deleteLater)
        self.assertTrue(dlg.asm.isEnabled() and dlg.preset.isEnabled() and dlg.drawing.isEnabled())
        asm, preset, tool = _asm(self.lib, "90° V-bit")
        dlg.asm.user_chose = True
        dlg.asm.set_assembly(asm)
        dlg.apply()
        self.assertEqual(self.proj.registry[op.Name]["tool_id"], tool.id)


if __name__ == "__main__":
    unittest.main()
