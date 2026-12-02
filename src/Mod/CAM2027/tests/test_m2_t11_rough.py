# SPDX-License-Identifier: LGPL-2.1-or-later
"""Lot M2 (décision utilisateur 15:00) : la fraise conique T11 (pointe Ø1, R0,5, 5,4°) n'avait qu'un préréglage de
finition (« Vectric »). Un préréglage d'ébauche PRUDENT, dérivé de celui-là et signalé « à vérifier sur la machine »,
est ajouté à la bibliothèque (identifiant stable, aussi aux bibliothèques existantes) et choisi AUTOMATIQUEMENT pour
une ébauche (3 axes et « Ébauche 4 axes ») ; la finition garde « Vectric » ; les autres outils ne changent pas."""

import unittest

from tests.test_nuit5_c4 import _app
from tests.test_rotary_dialog import _round_project


def _t11_tool(name="Conique R0,5 5,4"):
    from cam2027.tools.model import CuttingPreset, ToolDefinition

    tool = ToolDefinition(name, "taperedball", dict(diameter=1.0, corner_radius=0.5, taper_half_angle_deg=5.4,
                                                    shank_diameter=6.35, overall_length=76.2, flute_length=28.8),
                          flute_count=2)
    tool.add_preset(CuttingPreset("Vectric", usage="finishing", spindle_rpm=5000, feed_mm_min=1000,
                                  plunge_feed_mm_min=333.33, radial_engagement_mm=0.1))
    return tool


def _with_t11(proj):
    """T11 (comme l'import de l'utilisateur) ajouté à l'instantané du projet ; ``(assemblage, outil)``."""
    from cam2027.tools.model import ToolAssembly

    lib = proj.library
    tool = lib.add_tool(_t11_tool())
    holder = next(iter(lib.holders))
    lib.add_assembly(ToolAssembly("T11 " + tool.name, tool.id, holder, stickout=40.0,
                                  output={"tool_number": 11, "manual_tool_change": True}))
    proj.update_library_snapshot(lib)
    lib = proj.library
    tool = lib.tool(tool.id)
    return lib.assemblies_for_tool(tool.id)[0].id, tool


def _presets(tool):
    rough = [p for p in tool.presets if p.usage == "roughing"]
    fin = [p for p in tool.presets if p.name == "Vectric"]
    return (rough[0] if rough else None), fin[0]


class TestLibrary(unittest.TestCase):
    def test_existing_library_gets_the_cautious_roughing_preset(self):
        from cam2027.tools.library import ToolLibrary, starter_library

        lib = starter_library()
        t11 = lib.add_tool(_t11_tool())
        self.assertEqual(len(t11.presets), 1)  # comme la bibliothèque de l'utilisateur avant la mise à jour
        loaded = ToolLibrary.from_dict(lib.to_dict())  # une bibliothèque existante qu'on rouvre
        rough, fin = _presets(loaded.tool(t11.id))
        self.assertIsNotNone(rough)
        self.assertIn("machine", rough.name)
        self.assertIn("machine", rough.description)
        # dérivé du préréglage de finition : même broche, avances réduites, petite passe
        self.assertEqual(rough.spindle_rpm, fin.spindle_rpm)
        self.assertLess(rough.feed_mm_min, fin.feed_mm_min)
        self.assertLess(rough.plunge_feed_mm_min, fin.plunge_feed_mm_min)
        self.assertLessEqual(rough.axial_engagement_mm, 0.5)
        self.assertGreater(rough.axial_engagement_mm, 0.0)
        self.assertGreater(rough.radial_engagement_mm, fin.radial_engagement_mm)
        self.assertLessEqual(rough.radial_engagement_mm, 0.3)
        # le préréglage de finition est intact et reste le premier
        self.assertEqual(loaded.tool(t11.id).presets[0].id, fin.id)
        self.assertEqual(fin.feed_mm_min, 1000)

    def test_id_stable_and_no_duplicate(self):
        from cam2027.tools.library import ToolLibrary, starter_library

        lib = starter_library()
        t11 = lib.add_tool(_t11_tool())
        a = ToolLibrary.from_dict(lib.to_dict())
        b = ToolLibrary.from_dict(a.to_dict())  # relu une seconde fois : pas de doublon, même identifiant
        c = ToolLibrary.from_dict(lib.to_dict())  # autre lecture de l'ancien fichier : même identifiant
        self.assertEqual(len(b.tool(t11.id).presets), 2)
        self.assertEqual(_presets(a.tool(t11.id))[0].id, _presets(b.tool(t11.id))[0].id)
        self.assertEqual(_presets(a.tool(t11.id))[0].id, _presets(c.tool(t11.id))[0].id)
        a.ensure_usable(t11.id)
        self.assertEqual(len(a.tool(t11.id).presets), 2)

    def test_ensure_usable_adds_it_to_a_fresh_import(self):
        from cam2027.tools.library import starter_library

        lib = starter_library()
        t11 = lib.add_tool(_t11_tool())
        self.assertTrue(lib.ensure_usable(t11.id))
        self.assertIsNotNone(_presets(lib.tool(t11.id))[0])

    def test_other_tools_unchanged(self):
        from cam2027.tools.library import ToolLibrary, starter_library
        from cam2027.tools.model import CuttingPreset, ToolDefinition

        lib = starter_library()
        big = lib.add_tool(ToolDefinition("Conique 6 mm", "taperedball", dict(
            diameter=6.0, corner_radius=0.5, taper_half_angle_deg=30.0, shank_diameter=6.0, overall_length=50.0,
            flute_length=18.0), flute_count=2))
        big.add_preset(CuttingPreset("Vectric", usage="finishing", spindle_rpm=5000, feed_mm_min=1000))
        before = {t.id: [p.id for p in t.presets] for t in lib.tools.values()}
        loaded = ToolLibrary.from_dict(lib.to_dict())
        after = {t.id: [p.id for p in t.presets] for t in loaded.tools.values()}
        self.assertEqual(before, after)


class TestWording(unittest.TestCase):
    def test_french_catalog_says_to_check_on_the_machine(self):
        import json
        import os

        import cam2027

        path = os.path.join(os.path.dirname(cam2027.__file__), "i18n", "fr.json")
        with open(path, encoding="utf8") as f:
            fr = json.load(f)
        self.assertEqual(fr["to check on the machine"], "à vérifier sur la machine")
        from cam2027.tools.library import CAUTIOUS_ROUGHING_NAME

        self.assertIn(CAUTIOUS_ROUGHING_NAME, fr)
        self.assertIn("à vérifier sur la machine", fr[CAUTIOUS_ROUGHING_NAME])


class TestAutomaticChoice(unittest.TestCase):
    def setUp(self):
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        self.proj, _lib = _round_project("M2 t11")
        self.addCleanup(self.proj.close)
        self.asm, self.tool = _with_t11(self.proj)
        self.rough, self.fin = _presets(self.tool)

    def _rotary(self, kind):
        from cam2027.gui.rotarydlg import RotaryDialog

        dlg = RotaryDialog(self.proj, None, kind=kind)
        self.addCleanup(dlg.deleteLater)
        dlg.asm.user_chose = True
        dlg.asm.set_assembly(self.asm)
        return dlg

    def test_rotary_roughing_takes_it_and_says_to_check(self):
        from cam2027.i18n import tr

        dlg = self._rotary("rotary4_rough")
        self.assertEqual(dlg.preset.currentData(), self.rough.id)
        self.assertTrue(dlg.preset_note.isVisibleTo(dlg))
        self.assertIn(tr("to check on the machine"), dlg.preset_note.text())

    def test_rotary_finishing_keeps_the_finishing_preset(self):
        from cam2027.i18n import tr

        for kind in ("rotary4_finish", "rotary4_rest"):
            dlg = self._rotary(kind)
            self.assertEqual(dlg.preset.currentData(), self.fin.id, kind)
            self.assertNotIn(tr("to check on the machine"), dlg.preset_note.text(), kind)

    def test_add_operation_page_roughing_and_finishing(self):
        from cam2027.gui.addop import AddOperationPage
        from cam2027.i18n import tr

        page = AddOperationPage(self.proj, [])
        self.addCleanup(page.deleteLater)
        page.asm.user_chose = True
        for kind in ("stockrough", "adaptive", "rough3d"):
            page.kind = kind
            page.asm.set_assembly(self.asm)
            page._fill_presets()
            self.assertEqual(page.preset.currentData(), self.rough.id, kind)
            self.assertIn(tr("to check on the machine"), page.preset_note.text(), kind)
        for kind in ("surface3d", "waterline", "pocket"):
            page.kind = kind
            page._fill_presets()
            self.assertEqual(page.preset.currentData(), self.fin.id, kind)
            self.assertFalse(page.preset_note.text(), kind)

    def test_add_operation_page_other_tool_unchanged(self):
        from cam2027.gui.addop import AddOperationPage

        lib = self.proj.library
        flat = lib.search("6 mm flat end mill")[0]
        page = AddOperationPage(self.proj, [])
        self.addCleanup(page.deleteLater)
        page.asm.user_chose = True
        page.asm.set_assembly(lib.assemblies_for_tool(flat.id)[0].id)
        for kind in ("adaptive", "surface3d"):
            page.kind = kind
            page._fill_presets()
            self.assertEqual(page.preset.currentData(), flat.presets[0].id, kind)  # le premier, comme avant
            self.assertFalse(page.preset_note.text(), kind)


if __name__ == "__main__":
    unittest.main()
