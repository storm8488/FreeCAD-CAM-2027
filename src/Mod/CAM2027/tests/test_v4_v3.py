# SPDX-License-Identifier: LGPL-2.1-or-later
"""Usiner -> Usinage rotatif : « Ébauche 4 axes » et « Finition 4 axes » dans le dialogue (outils, réglages,
ébauche de départ), création puis modification, enregistrement et réouverture, état « à recalculer », export et
contrôle matière du programme ébauche + finition."""

import os
import tempfile
import unittest

import FreeCAD

from tests.test_nuit5_c4 import _app
from tests.test_v4_v1 import _project


def _dialog(proj, op=None):
    from cam2027.gui.rotarydlg import RotaryDialog

    return RotaryDialog(proj, None, op=op)


def _pick(dlg, lib, name):
    """Outil ``name`` de la bibliothèque dans le champ outil (comme « Choisir » de la bibliothèque)."""
    tool = lib.search(name)[0]
    dlg.asm.user_chose = True
    dlg.asm.set_assembly(dlg.proj.library.assemblies_for_tool(tool.id)[0].id)
    return tool


def _shown(dlg, key):
    return not dlg.rows[key][1].isHidden()


class TestRotary4Dialog(unittest.TestCase):
    def setUp(self):
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")

    def test_two_operations_offered_with_their_tools_and_settings(self):
        """Les deux opérations sont dans la liste (l'ancienne finition 3D rotative aussi) ; ébauche : fraise plate,
        boule ou torique, réglages passe / pas / échantillon / surépaisseur ; finition : boule ou V (plate refusée
        avec la raison), ébauche de départ, reprise inclinée ; ni dessin déroulé ni note du contour enroulé."""
        from cam2027.i18n import tr

        proj, lib = _project("V3 dialog")
        self.addCleanup(proj.close)
        dlg = _dialog(proj)
        self.addCleanup(dlg.deleteLater)
        kinds = [dlg.kind.itemData(i) for i in range(dlg.kind.count())]
        for k in ("rotary3d", "rotary4_rough", "rotary4_finish"):
            self.assertIn(k, kinds)
        flat, ball, vbit = (lib.search(n)[0] for n in ("6 mm flat end mill", "6 mm ball end mill", "60° V-bit"))
        dlg.kind.setCurrentIndex(dlg.kind.findData("rotary4_rough"))
        self.assertEqual(dlg.name.text(), tr("4-axis roughing"))
        self.assertTrue(dlg.asm.fits(flat) and dlg.asm.fits(ball))
        self.assertFalse(dlg.asm.fits(vbit))
        self.assertEqual(dlg.asm.reject_reason(vbit), tr("4-axis roughing needs a flat, ball or bull nose end mill"))
        self.assertIn(dlg.asm.tool().tool_type, ("endmill", "ballend", "bullnose"))
        for key in ("step_down", "stepover", "sample", "leave", "safe"):
            self.assertTrue(_shown(dlg, key), key)
        for key in ("from_rough", "tilt", "tilt_deg", "rest", "depth", "side", "spiral", "radial"):
            self.assertFalse(_shown(dlg, key), key)
        self.assertTrue(dlg.drawing.isHidden() and dlg.tool_note.isHidden())
        self.assertAlmostEqual(dlg.step_down.value(), 2.0)  # réglages de l'ébauche 4 axes
        self.assertAlmostEqual(dlg.leave.value(), 0.5)
        dlg.kind.setCurrentIndex(dlg.kind.findData("rotary4_finish"))
        self.assertEqual(dlg.name.text(), tr("4-axis finishing"))
        self.assertTrue(dlg.asm.fits(ball) and dlg.asm.fits(vbit))
        self.assertFalse(dlg.asm.fits(flat))
        self.assertEqual(dlg.asm.reject_reason(flat), tr("4-axis finishing needs a ball, V or tapered ball end mill"))
        self.assertIn(dlg.asm.tool().tool_type, ("ballend", "vbit", "engrave", "taperedball"))
        for key in ("from_rough", "stepover", "sample", "tilt", "tilt_deg", "rest", "safe"):
            self.assertTrue(_shown(dlg, key), key)
        for key in ("step_down", "leave", "depth"):
            self.assertFalse(_shown(dlg, key), key)
        self.assertEqual(dlg.from_rough.count(), 1)  # aucune ébauche dans le programme : brut rond entier
        dlg.tilt.setChecked(False)
        self.assertFalse(dlg.tilt_deg.isEnabled())
        p = dlg.params()
        self.assertEqual(p["from_rough"], "")
        self.assertFalse(p["tilt"])
        self.assertNotIn("step_down", p)
        # retour à la poche enroulée : dessin et fraise de nouveau
        dlg.kind.setCurrentIndex(dlg.kind.findData("wrap_pocket"))
        self.assertFalse(dlg.drawing.isHidden())
        self.assertIn(dlg.asm.tool().tool_type, ("endmill", "ballend", "bullnose"))

    def test_rough_then_finish_created_edited_saved_reopened(self):
        """Ébauche puis finition créées par le dialogue ; la finition part de l'ébauche (proposée d'office) ;
        rouverte, la finition montre ses réglages et l'ébauche ; « aucune » ébauche enregistrée puis remise ;
        export sans erreur ; enregistré, fermé, rouvert : mêmes opérations, recalculées, export sans erreur."""
        from cam2027.project import rotary
        from cam2027.project.project import Project

        proj, lib = _project("V3 create")
        dlg = _dialog(proj)
        dlg.kind.setCurrentIndex(dlg.kind.findData("rotary4_rough"))
        _pick(dlg, lib, "6 mm flat end mill")
        dlg._fill_presets()
        dlg.stepover.setValue(2.0)
        dlg.step_down.setValue(3.0)
        rough = dlg.apply()
        dlg.deleteLater()
        self.assertEqual(proj.registry[rough.Name]["kind"], "rotary4_rough")
        self.assertEqual(proj.registry[rough.Name]["params"]["step_down"], 3.0)

        dlg = _dialog(proj)
        dlg.kind.setCurrentIndex(dlg.kind.findData("rotary4_finish"))
        self.assertEqual(dlg.from_rough.currentData(), rough.Name)  # la dernière ébauche du programme
        _pick(dlg, lib, "6 mm ball end mill")
        dlg._fill_presets()
        dlg.stepover.setValue(1.0)
        dlg.sample.setValue(0.5)
        dlg.tilt_deg.setValue(25.0)
        finish = dlg.apply()
        dlg.deleteLater()
        frec = proj.registry[finish.Name]
        self.assertEqual(frec["params"]["from_rough"], rough.Name)
        self.assertEqual(frec["params"]["tilt_deg"], 25.0)
        from_rough = frec["info"]["engagement"]

        dlg = _dialog(proj, finish)
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.current_kind(), "rotary4_finish")
        self.assertFalse(dlg.kind.isEnabled())
        self.assertEqual(dlg.from_rough.currentData(), rough.Name)
        self.assertAlmostEqual(dlg.tilt_deg.value(), 25.0)
        dlg.from_rough.setCurrentIndex(dlg.from_rough.findData(""))
        dlg.apply()
        frec = proj.registry[finish.Name]
        self.assertEqual(frec["params"]["from_rough"], "")
        self.assertGreater(frec["info"]["engagement"], from_rough)  # depuis le brut rond entier
        dlg.from_rough.setCurrentIndex(dlg.from_rough.findData(rough.Name))
        dlg.apply()
        self.assertEqual(proj.registry[finish.Name]["params"]["from_rough"], rough.Name)
        # l'ébauche ne propose pas d'ébauche de départ ; la finition ne propose que celles d'avant elle
        rdlg = _dialog(proj, rough)
        self.addCleanup(rdlg.deleteLater)
        self.assertEqual(rdlg.from_rough.count(), 1)
        proj.compute()
        _t, _a, issues = proj.preview_gcode()
        self.assertNotIn("error", [lvl for lvl, _m in issues], [str(m) for _l, m in issues])

        path = os.path.join(tempfile.mkdtemp(prefix="cam2027-v4v3-"), "v3.FCStd")
        proj.save(path)
        names = (rough.Name, finish.Name)
        proj.close()
        again = Project.open(path)
        self.addCleanup(again.close)
        reg = again.registry
        self.assertEqual([reg[n]["kind"] for n in names], ["rotary4_rough", "rotary4_finish"])
        self.assertEqual(reg[names[1]]["params"]["from_rough"], names[0])
        finish2 = again.doc.getObject(names[1])
        self.assertIn(again.operation_state(finish2), ("computed", "warning"))  # rien de changé : pas à recalculer
        dlg2 = _dialog(again, finish2)
        self.addCleanup(dlg2.deleteLater)
        self.assertEqual(dlg2.from_rough.currentData(), names[0])
        again.compute()
        _t, _a, issues = again.preview_gcode()
        self.assertNotIn("error", [lvl for lvl, _m in issues], [str(m) for _l, m in issues])
        self.assertTrue(rotary.has_y_offset(rotary.generate(again, finish2)[1]))


class TestRotary4Stale(unittest.TestCase):
    def test_finish_stale_when_its_roughing_changes(self):
        """Ébauche modifiée sans recalcul : la finition qui en part est « à recalculer » (liste des opérations) ;
        recalculée, elle ne l'est plus."""
        from tests.test_v4_v1 import TestRotary4Operations

        proj, lib = _project("V3 stale")
        self.addCleanup(proj.close)
        rough, _rrec, finish, _frec = TestRotary4Operations._ops(None, proj, lib)
        self.assertIn(proj.operation_state(finish), ("computed", "warning"))
        reg = proj.registry
        reg[rough.Name]["params"]["leave"] = 1.0
        proj._save_registry(reg)
        self.assertEqual(proj.operation_state(finish), "stale")
        proj.compute()
        self.assertIn(proj.operation_state(finish), ("computed", "warning"))


class TestRotary4MaterialCheck(unittest.TestCase):
    def test_rough_then_finish_no_gouge(self):
        """Contrôle matière 4 axes (Y compris) du programme ébauche + finition : les deux simulées, aucune entaille
        au-delà de la tolérance, aucun rapide dans la matière."""
        from tests.test_v4_v1 import TestRotary4Operations

        proj, lib = _project("V3 check")
        self.addCleanup(proj.close)
        rough, _rrec, finish, _frec = TestRotary4Operations._ops(None, proj, lib)
        rep = proj.material_check()
        self.assertTrue(rep["rotary"])
        self.assertEqual(rep["simulated"], [rough.Label, finish.Label])
        self.assertEqual(rep["rapid_hits"], 0)
        self.assertEqual(rep["gouge_cells"], 0, (rep["gouge_max"], rep["gouge_at"]))


if __name__ == "__main__":
    unittest.main()
