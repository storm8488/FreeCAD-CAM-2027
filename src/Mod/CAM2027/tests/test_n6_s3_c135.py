# SPDX-License-Identifier: LGPL-2.1-or-later
"""C135 : un outil modifié dans la fenêtre « Choisir l'outil » (Appliquer), puis choisi, doit passer à l'opération
avec ses NOUVELLES cotes. L'instantané du projet gardait l'ancienne copie (même identifiant) : l'opération 4 axes
restait sur « #1 - Ø6 mm » et son contrôleur d'outil aussi."""

import os
import tempfile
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

    def _number(self, op):
        lib = self.proj.library
        return lib.assembly(self.proj.registry[op.Name]["assembly_id"]).output.tool_number

    def test_edited_copy_keeps_its_number_when_alone(self):
        """Seule l'opération modifiée utilisait l'ancienne T1 : la nouvelle version garde le numéro 1."""
        from cam2027.gui.rotarydlg import RotaryDialog

        op = self._rough("6 mm flat end mill")
        dlg = RotaryDialog(self.proj, None, op=op)
        self.addCleanup(dlg.deleteLater)
        tool, _a, _p = _tool(self.user, "6 mm flat end mill")
        self._edit_and_choose(dlg, tool, 3.0)
        dlg.apply()
        self.assertEqual(self._number(op), 1)
        self.assertEqual(int(op.ToolController.ToolNumber), 1)

    def test_edited_copy_gets_a_free_number_when_the_old_one_is_still_used(self):
        """[sécurité machine] Une autre opération garde l'ancienne T1 (Ø6) : la nouvelle version (Ø3) prend le
        premier numéro libre, sinon le G-code demanderait T1 pour deux fraises différentes."""
        from cam2027.gui.rotarydlg import RotaryDialog
        from cam2027.project import export as exportmod

        keep = self._rough("6 mm flat end mill", "Keep")
        op = self._rough("6 mm flat end mill")
        dlg = RotaryDialog(self.proj, None, op=op)
        self.addCleanup(dlg.deleteLater)
        tool, _a, _p = _tool(self.user, "6 mm flat end mill")
        self._edit_and_choose(dlg, tool, 3.0)
        dlg.apply()
        free = max(a.output.tool_number for a in self.user.assemblies.values()) + 1
        self.assertEqual(self._number(keep), 1)
        self.assertEqual(self._number(op), free)
        self.assertEqual(int(op.ToolController.ToolNumber), free)
        self.assertEqual(exportmod.tool_number_issues(self.proj), [])


class _NoBusy(object):
    """Attente sans fenêtre principale (FreeCADCmd)."""
    stopped = False

    def __init__(self, *_a, **_k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


class TestToolNumberClash(unittest.TestCase):
    """[sécurité machine] Deux fraises différentes sous le même numéro T dans les opérations exportées : export
    refusé avec les opérations et les diamètres nommés ; « Renuméroter » donne à la plus récente le premier
    numéro libre."""

    def setUp(self):
        from cam2027.project import rotary
        from cam2027.tools.model import ToolAssembly, ToolDefinition

        self.proj, _lib = _round_project("C135 clash")
        self.addCleanup(self.proj.close)
        snap = self.proj.library
        big = snap.search("6 mm flat end mill")[0]
        # copie plus récente de la même fraise, retaillée à 3 mm, sous le même numéro (projet fait avant le correctif)
        data = big.to_dict()
        data.pop("id")
        data["geometry"]["diameter"] = 3.0
        small = snap.add_tool(ToolDefinition.from_dict(data))
        data = snap.assemblies_for_tool(big.id)[0].to_dict()
        data.pop("id")
        data["tool_id"] = small.id
        snap.add_assembly(ToolAssembly.from_dict(data))
        self.proj.update_library_snapshot(snap)
        snap = self.proj.library
        self.ops = []
        for tool, label in ((big, "Keep"), (small, "Rough")):
            asm = snap.assemblies_for_tool(tool.id)[0]
            op, _rec = rotary.add_operation(self.proj, "rotary4_rough", label, asm.id, tool.presets[0].id,
                                            params={"stepover": 2.0, "sample": 1.0, "step_down": 3.0})
            self.ops.append(op)
        self.number = snap.assemblies_for_tool(big.id)[0].output.tool_number

    def test_clash_blocks_export_naming_operations_and_diameters(self):
        from cam2027.project import export as exportmod

        issues = exportmod.tool_number_issues(self.proj)
        self.assertEqual([lvl for lvl, _m in issues], ["error"])
        text = str(issues[0][1])
        for part in ("T%d" % self.number, "Keep", "Rough", "Ø6 mm", "Ø3 mm"):
            self.assertIn(part, text)

    def test_renumber_gives_the_newer_tool_the_next_free_number(self):
        from cam2027.project import export as exportmod

        free = max(a.output.tool_number for a in self.proj.library.assemblies.values()) + 1
        changed = self.proj.renumber_tool_clashes()
        self.assertEqual(changed, [("Rough", self.number, free)])
        keep, rough = self.ops
        lib = self.proj.library
        num = {op.Label: lib.assembly(self.proj.registry[op.Name]["assembly_id"]).output.tool_number
               for op in self.ops}
        self.assertEqual(num, {"Keep": self.number, "Rough": free})
        self.assertEqual((int(keep.ToolController.ToolNumber), int(rough.ToolController.ToolNumber)),
                         (self.number, free))
        self.assertEqual(exportmod.tool_number_issues(self.proj), [])
        text, _analysis, issues = self.proj.preview_gcode()
        self.assertFalse([m for lvl, m in issues if lvl == "error" and "T%d" % self.number in str(m)])
        self.assertIn("T%d" % free, text)

    def test_export_page_offers_renumber(self):
        """Page Exporter : export refusé, la boîte propose « Renuméroter » ; acceptée, le conflit disparaît."""
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        from unittest import mock

        from cam2027.gui import commands
        from cam2027.gui.exportpage import ExportPage
        from cam2027.gui.qt import QtWidgets
        from cam2027.i18n import tr
        from cam2027.project import export as exportmod

        page = ExportPage(self.proj)
        self.addCleanup(page.deleteLater)
        seen = []

        def click_renumber(box):
            seen.append((box.text(), [b.text() for b in box.buttons()]))
            next(b for b in box.buttons() if b.text() == tr("Renumber")).click()

        with mock.patch.object(QtWidgets.QMessageBox, "exec", click_renumber), \
                mock.patch.object(commands, "_info", lambda text: seen.append(text)), \
                mock.patch.object(commands, "_warn", lambda text: seen.append(("warn", text))), \
                mock.patch.object(page, "do_preview", lambda: None), \
                mock.patch.object(commands, "busy", _NoBusy):
            page.out.setText(os.path.join(tempfile.mkdtemp(prefix="cam2027-c135-"), "clash.nc"))
            page.do_export()
        self.assertTrue(seen and "Keep" in seen[0][0] and "Ø3 mm" in seen[0][0], seen)
        self.assertEqual(exportmod.tool_number_issues(self.proj), [])
        self.assertIn("Rough T%d" % self.number, seen[-1])


if __name__ == "__main__":
    unittest.main()
