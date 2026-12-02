# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, lot G5, constat Astra C051 : dans « Ébauche 4 axes », choisir la fraise conique T11 posait en silence
son préréglage de finition (« Vectric (finition, -) », le premier de la liste). Le préréglage proposé après un
changement d'outil est celui de l'usage de la stratégie (ébauche pour une ébauche) ; celui choisi dans la
bibliothèque est gardé ; un outil sans préréglage d'ébauche garde son seul préréglage, mais c'est signalé."""

import unittest

from tests.test_nuit5_c4 import _app
from tests.test_rotary_dialog import _round_project


def _ball(proj, add_roughing):
    """Fraise boule 6 mm du projet (préréglage « Wood finishing » en premier) ; ``add_roughing`` : un préréglage
    d'ébauche ajouté après lui. ``(assemblage, outil, id finition, id ébauche ou None)``."""
    from cam2027.tools.model import CuttingPreset

    lib = proj.library
    tool = lib.search("6 mm ball end mill")[0]
    rough = None
    if add_roughing:
        rough = tool.add_preset(CuttingPreset("Wood roughing", usage="roughing", material="wood",
                                              spindle_rpm=18000, feed_mm_min=1800)).id
        proj.update_library_snapshot(lib)
        lib = proj.library
        tool = lib.tool(tool.id)
    finish = tool.presets[0].id
    return lib.assemblies_for_tool(tool.id)[0].id, tool, finish, rough


class TestRoughingPreset(unittest.TestCase):
    def setUp(self):
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        self.proj, self.lib = _round_project("G5 preset")
        self.addCleanup(self.proj.close)

    def _dialog(self, kind="rotary4_rough"):
        from cam2027.gui.rotarydlg import RotaryDialog

        dlg = RotaryDialog(self.proj, None, kind=kind)
        self.addCleanup(dlg.deleteLater)
        return dlg

    def test_roughing_takes_the_roughing_preset_of_the_new_tool(self):
        asm, _tool, finish, rough = _ball(self.proj, add_roughing=True)
        dlg = self._dialog()
        dlg.asm.user_chose = True
        dlg.asm.set_assembly(asm)
        self.assertEqual(dlg.preset.currentData(), rough)  # avant : le premier, de finition
        self.assertFalse(dlg.preset_note.isVisibleTo(dlg))
        # même outil en finition 4 axes : son préréglage de finition
        dlg.kind.setCurrentIndex(dlg.kind.findData("rotary4_finish"))
        self.assertEqual(dlg.preset.currentData(), finish)

    def test_only_a_finishing_preset_is_flagged(self):
        """Outil qui n'a qu'un préréglage de finition (T11 « Vectric ») : gardé, mais signalé sous la liste."""
        asm, _tool, finish, _r = _ball(self.proj, add_roughing=False)
        dlg = self._dialog()
        dlg.asm.user_chose = True
        dlg.asm.set_assembly(asm)
        self.assertEqual(dlg.preset.currentData(), finish)
        self.assertTrue(dlg.preset_note.isVisibleTo(dlg))
        from cam2027.i18n import tr

        self.assertIn(tr("finishing"), dlg.preset_note.text())

    def test_preset_chosen_in_the_library_is_kept(self):
        """« Choisir » de la bibliothèque avec le préréglage de finition voulu : le dialogue le garde (avant : le
        premier de la liste, quel que soit le choix), signalé ; il reste quand la stratégie change."""
        asm, tool, finish, rough = _ball(self.proj, add_roughing=True)
        dlg = self._dialog()
        ok, _text = dlg.asm.choose(tool.id, rough)
        self.assertTrue(ok)
        self.assertEqual(dlg.preset.currentData(), rough)
        ok, _text = dlg.asm.choose(tool.id, finish)
        self.assertEqual(dlg.preset.currentData(), finish)
        self.assertTrue(dlg.preset_note.isVisibleTo(dlg))
        dlg.kind.setCurrentIndex(dlg.kind.findData("rotary4_rest"))
        self.assertEqual(dlg.preset.currentData(), finish)

    def test_library_proposes_the_strategy_preset(self):
        """Fenêtre de la bibliothèque : pour un autre outil, le préréglage proposé est celui de l'usage de la
        stratégie du champ (``ToolField.preferred_preset_id``), pas le premier."""
        _asm, tool, finish, rough = _ball(self.proj, add_roughing=True)
        dlg = self._dialog()
        self.assertEqual(dlg.asm.preferred_preset_id(tool), rough)
        dlg.asm.preset_usages = ("finishing",)
        self.assertEqual(dlg.asm.preferred_preset_id(tool), finish)


if __name__ == "__main__":
    unittest.main()
