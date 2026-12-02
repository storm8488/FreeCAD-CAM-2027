# SPDX-License-Identifier: LGPL-2.1-or-later
"""C135 : un outil modifié dans la fenêtre « Choisir l'outil » (Appliquer), puis choisi, doit passer à l'opération
avec ses NOUVELLES cotes. L'instantané du projet gardait l'ancienne copie (même identifiant) : l'opération 4 axes
restait sur « #1 - Ø6 mm » et son contrôleur d'outil aussi."""

import unittest

from tests.test_nuit5_c4 import _app
from tests.test_rotary_dialog import _round_project


def _tool(lib, name):
    tool = lib.search(name)[0]
    return tool, lib.assemblies_for_tool(tool.id)[0].id, tool.presets[0].id


class TestEditedToolReachesOperation(unittest.TestCase):
    def setUp(self):
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        from cam2027.gui import state

        self.proj, self.user = _round_project("C135")  # instantané fait depuis cette bibliothèque : mêmes identifiants
        self.addCleanup(self.proj.close)
        saved = state._library
        state.set_library(self.user)  # sans chemin : jamais enregistrée (la vraie bibliothèque n'est pas touchée)
        self.addCleanup(state.set_library, saved)

    def _rough(self, name, label="Rough"):
        from cam2027.project import rotary

        _t, asm, preset = _tool(self.proj.library, name)
        op, _rec = rotary.add_operation(self.proj, "rotary4_rough", label, asm, preset,
                                        params={"stepover": 3.0, "sample": 1.0, "step_down": 3.0})
        return op

    def _edit_and_choose(self, dlg, tool, diameter):
        """Comme l'utilisateur : « Choisir… », fiche de l'outil, diamètre, « Appliquer », puis « Choisir »."""
        from cam2027.gui.panels import ToolLibraryWindow

        win = ToolLibraryWindow(None)  # ce que « Choisir… » ouvre (sans fenêtre principale hors écran)
        self.addCleanup(win.deleteLater)
        win.bind(dlg.asm)
        win.show()
        self.assertTrue(win.focus_tool(tool.id))
        win.panel.geom_widgets["diameter"].setValue(diameter)
        win.panel.apply_tool()
        self.assertAlmostEqual(self.user.tools[tool.id].geometry.diameter, diameter)
        self.assertTrue(win.choose())
        self.assertFalse(win.isVisible())

    def _check(self, op, before, diameter):
        rec = self.proj.registry[op.Name]
        lib = self.proj.library
        self.assertAlmostEqual(lib.tool(rec["tool_id"]).geometry.diameter, diameter)
        self.assertAlmostEqual(lib.tool(lib.assembly(rec["assembly_id"]).tool_id).geometry.diameter, diameter)
        self.assertAlmostEqual(float(op.ToolController.Tool.Diameter), diameter)
        self.assertNotEqual(op.Path.toGCode(), before)  # parcours recalculé avec la nouvelle fraise

    def test_same_tool_edited_then_chosen(self):
        """L'opération avait déjà T1 (6 mm plate) : T1 passée à 0,5 mm puis choisie, l'opération suit."""
        from cam2027.gui.rotarydlg import RotaryDialog
        from cam2027.gui.toolpicker import tool_label

        op = self._rough("6 mm flat end mill")
        before = op.Path.toGCode()
        dlg = RotaryDialog(self.proj, None, op=op)
        self.addCleanup(dlg.deleteLater)
        tool, _a, _p = _tool(self.user, "6 mm flat end mill")
        self._edit_and_choose(dlg, tool, 0.5)
        self.assertAlmostEqual(dlg.asm.tool().geometry.diameter, 0.5)
        self.assertIn("Ø0.5 mm", tool_label(dlg.asm.tool()))
        dlg.stepover.setValue(0.4)
        dlg.apply()
        self._check(op, before, 0.5)

    def test_other_tool_edited_then_chosen(self):
        """L'opération avait T1 ; une autre fraise (3 mm plate) modifiée à 2 mm puis choisie."""
        from cam2027.gui.rotarydlg import RotaryDialog

        op = self._rough("6 mm flat end mill")
        before = op.Path.toGCode()
        dlg = RotaryDialog(self.proj, None, op=op)
        self.addCleanup(dlg.deleteLater)
        tool, _a, _p = _tool(self.user, "3 mm flat end mill")
        self._edit_and_choose(dlg, tool, 2.0)
        dlg.apply()
        self._check(op, before, 2.0)

    def test_other_operations_keep_their_tool(self):
        """Une autre opération faite avec l'ancienne T1 garde sa fraise de 6 mm (l'instantané ne la change pas
        en silence : son parcours a été calculé avec elle)."""
        from cam2027.gui.rotarydlg import RotaryDialog

        keep = self._rough("6 mm flat end mill", "Keep")
        op = self._rough("6 mm flat end mill")
        dlg = RotaryDialog(self.proj, None, op=op)
        self.addCleanup(dlg.deleteLater)
        tool, _a, _p = _tool(self.user, "6 mm flat end mill")
        self._edit_and_choose(dlg, tool, 3.0)
        dlg.apply()
        lib = self.proj.library
        self.assertAlmostEqual(lib.tool(self.proj.registry[keep.Name]["tool_id"]).geometry.diameter, 6.0)
        self.assertAlmostEqual(float(keep.ToolController.Tool.Diameter), 6.0)
        self.assertAlmostEqual(lib.tool(self.proj.registry[op.Name]["tool_id"]).geometry.diameter, 3.0)


if __name__ == "__main__":
    unittest.main()
