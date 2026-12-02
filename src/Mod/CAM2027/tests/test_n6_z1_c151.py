# SPDX-License-Identifier: LGPL-2.1-or-later
"""C151 : la fraise d'une opération déjà calculée est modifiée depuis la bibliothèque ouverte par la barre d'outils
(pas par « Choisir… » du bloc Outil) : Ø6 -> Ø5, « Appliquer », « Fermer ». L'opération restait « T1 Ø6 » avec son
ancien parcours (le correctif C135 ne passait que par « Choisir »). Maintenant la bibliothèque demande s'il faut
mettre à jour les opérations qui utilisent cette fraise ; « Oui » les passe à la nouvelle fraise et recalcule."""

import unittest
import unittest.mock

import FreeCAD

from tests.test_nuit5_c4 import _app
from tests.test_rotary_dialog import _round_project


def _tool(lib, name):
    tool = lib.search(name)[0]
    return tool, lib.assemblies_for_tool(tool.id)[0].id, tool.presets[0].id


class TestLibraryEditReachesOperations(unittest.TestCase):
    def setUp(self):
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        from cam2027.gui import panels, state

        self.proj, self.user = _round_project("C151")
        self.addCleanup(self.proj.close)
        FreeCAD.setActiveDocument(self.proj.doc.Name)
        saved = state._library
        state.set_library(self.user)  # sans chemin : jamais enregistrée
        self.addCleanup(state.set_library, saved)
        self.asked = []
        self.answer = True
        saved_ask = panels.ask_update_operations

        def ask(parent, tool, labels):
            self.asked.append((tool.name, list(labels)))
            return self.answer

        panels.ask_update_operations = ask
        self.addCleanup(setattr, panels, "ask_update_operations", saved_ask)
        main = unittest.mock.patch.object(panels.FreeCADGui, "getMainWindow", create=True, return_value=None)
        main.start()  # hors écran : pas de fenêtre principale (fenêtre de calcul sans parent)
        self.addCleanup(main.stop)

    def _rough(self, label="Rough"):
        from cam2027.project import rotary

        _t, asm, preset = _tool(self.proj.library, "6 mm flat end mill")
        op, _rec = rotary.add_operation(self.proj, "rotary4_rough", label, asm, preset,
                                        params={"stepover": 3.0, "sample": 1.0, "step_down": 3.0})
        return op

    def _edit_in_library(self, diameter, field=None):
        """Comme le testeur : icône Bibliothèque d'outils, fiche de T1, diamètre, « Appliquer »."""
        from cam2027.gui.panels import ToolLibraryWindow

        win = ToolLibraryWindow(None)
        self.addCleanup(win.deleteLater)
        win.bind(field)
        win.show()
        tool, _a, _p = _tool(self.user, "6 mm flat end mill")
        self.assertTrue(win.focus_tool(tool.id))
        win.panel.geom_widgets["diameter"].setValue(diameter)
        win.panel.apply_tool()
        self.assertAlmostEqual(self.user.tools[tool.id].geometry.diameter, diameter)
        return win

    def _diameter(self, op):
        self.proj._library = None  # la bibliothèque a travaillé sur son propre Project (state.active_project)
        lib = self.proj.library
        rec = self.proj.registry[op.Name]
        self.assertAlmostEqual(lib.tool(lib.assembly(rec["assembly_id"]).tool_id).geometry.diameter,
                               lib.tool(rec["tool_id"]).geometry.diameter)
        return lib.tool(rec["tool_id"]).geometry.diameter

    def _number(self, op):
        self.proj._library = None
        lib = self.proj.library
        return lib.assembly(self.proj.registry[op.Name]["assembly_id"]).output.tool_number

    def test_yes_updates_and_recomputes(self):
        op = self._rough()
        before = op.Path.toGCode()
        self._edit_in_library(5.0)
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.asked[0][1], ["Rough"])
        self.assertAlmostEqual(self._diameter(op), 5.0)
        self.assertAlmostEqual(float(op.ToolController.Tool.Diameter), 5.0)
        self.assertEqual(self._number(op), 1)  # seule fraise sous T1 : garde son numéro
        self.assertNotEqual(op.Path.toGCode(), before)  # parcours recalculé

    def test_no_keeps_operations(self):
        self.answer = False
        op = self._rough()
        before = op.Path.toGCode()
        self._edit_in_library(5.0)
        self.assertEqual(len(self.asked), 1)
        self.assertAlmostEqual(self._diameter(op), 6.0)
        self.assertEqual(op.Path.toGCode(), before)

    def test_all_operations_follow_with_the_same_number(self):
        keep = self._rough("Keep")
        op = self._rough()
        self._edit_in_library(5.0)
        self.assertEqual(sorted(self.asked[0][1]), ["Keep", "Rough"])
        for o in (keep, op):
            self.assertAlmostEqual(self._diameter(o), 5.0)
            self.assertEqual(self._number(o), 1)
            self.assertEqual(int(o.ToolController.ToolNumber), 1)

    def test_unused_tool_asks_nothing(self):
        from cam2027.gui.panels import ToolLibraryWindow

        self._rough()
        win = ToolLibraryWindow(None)
        self.addCleanup(win.deleteLater)
        win.show()
        tool, _a, _p = _tool(self.user, "3 mm flat end mill")
        self.assertTrue(win.focus_tool(tool.id))
        win.panel.geom_widgets["diameter"].setValue(2.0)
        win.panel.apply_tool()
        self.assertEqual(self.asked, [])

    def test_choose_path_unchanged(self):
        """Depuis « Choisir… » du bloc Outil (C135) : rien n'est demandé, « Choisir » passe la fraise à l'opération."""
        from cam2027.gui.rotarydlg import RotaryDialog

        op = self._rough()
        dlg = RotaryDialog(self.proj, None, op=op)
        self.addCleanup(dlg.deleteLater)
        win = self._edit_in_library(5.0, field=dlg.asm)
        self.assertEqual(self.asked, [])
        self.assertTrue(win.choose())
        dlg.apply()
        self.assertAlmostEqual(self._diameter(op), 5.0)


if __name__ == "__main__":
    unittest.main()
