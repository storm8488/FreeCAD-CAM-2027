# SPDX-License-Identifier: LGPL-2.1-or-later
"""Usiner -> Usinage rotatif : « Ébauche 4 axes » et « Finition 4 axes » dans le dialogue (outils, réglages,
ébauche de départ), création puis modification, enregistrement et réouverture, état « à recalculer », export et
contrôle matière du programme ébauche + finition."""

import math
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
        """Les deux opérations sont dans la liste (l'ancienne finition 3D rotative aussi) ; ébauche : toute fraise de
        fraisage (plate, boule, V...), réglages passe / pas / échantillon / surépaisseur ; finition : toute fraise de
        fraisage (boule, V, plate...), ébauche de départ, reprise inclinée ; ni dessin déroulé ni note du contour
        enroulé."""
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
        # nuit 6 (accord de l'utilisateur) : toute fraise de fraisage, V comprise, avec sa forme réelle
        # (parcours vérifié : TestRotary4AllCutters)
        self.assertTrue(dlg.asm.fits(vbit))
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
        self.assertTrue(dlg.asm.fits(flat))  # nuit 6 : plate et torique acceptées (TestRotary4AllCutters)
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


class TestRotary4AllCutters(unittest.TestCase):
    """Nuit 6 (accord de l'utilisateur) : V en ébauche 4 axes, plate en finition 4 axes, sur le champignon : parcours
    calculés avec la forme réelle de la fraise (cône OpenCamLib, rayon effectif à la profondeur = celui de la
    simulation), contrôle matière sans entaille ni rapide dans la matière, sans approximation de forme."""

    def test_vbit_rough_then_flat_finish(self):
        from cam2027.project import rotary, sim

        proj, lib = _project("V3 all cutters")
        self.addCleanup(proj.close)
        flat, vbit = (lib.search(n)[0] for n in ("6 mm flat end mill", "60° V-bit"))
        spec, _r = rotary.cutter_spec(vbit)
        self.assertIn(spec[0], ("cone", "cylcone"))  # V (pointe éventuellement plate), pas une boule ni un cylindre
        cutter = rotary.make_cutter(vbit)[0]
        profile = sim.ToolProfile.from_library_tool(vbit)[0]
        tip = (vbit.geometry.tip_diameter or 0.0) / 2.0
        for depth in (0.5, 1.0, 2.0):  # rayon effectif : pointe + tan(30°) x profondeur, OCL = simulation
            reach = profile.reach(depth)
            self.assertAlmostEqual(reach, min(tip + depth * math.tan(math.radians(30.0)), profile.radius), places=6)
            self.assertAlmostEqual(rotary._edge_rise(cutter, reach * 0.999), depth, delta=0.01)
        rough, _r = rotary.add_operation(proj, "rotary4_rough", "Rough V", lib.assemblies_for_tool(vbit.id)[0].id,
                                         vbit.presets[0].id, params={"stepover": 2.0, "sample": 1.0,
                                                                     "step_down": 3.0, "leave": 0.5})
        finish, _f = rotary.add_operation(proj, "rotary4_finish", "Finish flat", lib.assemblies_for_tool(flat.id)[0].id,
                                          flat.presets[0].id, params={"stepover": 2.0, "sample": 1.0,
                                                                      "from_rough": rough.Name})
        self.assertTrue(list(rough.Gcode) and list(finish.Gcode))
        rep = proj.material_check()
        self.assertEqual(rep["simulated"], [rough.Label, finish.Label])
        self.assertEqual(rep["approximations"], [])
        self.assertEqual(rep["rapid_hits"], 0)
        self.assertEqual(rep["gouge_cells"], 0, (rep["gouge_max"], rep["gouge_at"]))
        self.assertGreater(rep["removed_volume"], 0.0)


class TestAstraReview(unittest.TestCase):
    """Points de la relecture Astra du lot V3, chacun vérifié avant correction."""

    def test_longer_stock_not_taken_from_the_memo(self):
        """Brut allongé côté X+ (au-delà de la pièce) puis « Calculer » : parcours de l'ébauche = calcul à froid
        (les liaisons du bout X+ montent au-dessus du brut), pas l'ancien parcours de la mémoire des calculs."""
        from cam2027.project import rotary

        proj, lib = _project("V3 memo")
        self.addCleanup(proj.close)
        proj.job.Stock.Height = 50.0  # brut X -10..40 : il s'arrête au bout de la pièce
        proj.doc.recompute()
        flat = lib.search("6 mm flat end mill")[0]
        rough, _r = rotary.add_operation(proj, "rotary4_rough", "Rough", lib.assemblies_for_tool(flat.id)[0].id,
                                         flat.presets[0].id, params={"stepover": 2.0, "sample": 1.0,
                                                                     "step_down": 3.0})
        proj.job.Stock.Height = 70.0  # X -10..60
        proj.doc.recompute()
        _l, cached = rotary.generate(proj, rough)
        rotary._MEMO.clear()
        _l, cold = rotary.generate(proj, rough)
        self.assertEqual(cached, cold)

    def test_finish_stale_when_the_roughing_tool_changes(self):
        """Même outil d'ébauche (même identifiant) au diamètre changé dans le projet : finition à recalculer."""
        from tests.test_v4_v1 import TestRotary4Operations

        proj, lib = _project("V3 tool")
        self.addCleanup(proj.close)
        rough, rrec, finish, _f = TestRotary4Operations._ops(None, proj, lib)
        self.assertIn(proj.operation_state(finish), ("computed", "warning"))
        proj.library.tool(rrec["tool_id"]).geometry.diameter = 4.0
        self.assertEqual(proj.operation_state(finish), "stale")

    def test_fingerprint_independent_of_the_stock_display(self):
        """Brut rond triangulé (affiché dans l'interface : sa boîte englobante se resserre, R 24,5 -> 24,48) :
        l'empreinte des opérations 4 axes ne change pas (sinon « à recalculer » et export refusé après une
        réouverture ; vu sur la figurine)."""
        from cam2027.project import rotary

        proj, lib = _project("V3 fp")
        self.addCleanup(proj.close)
        flat = lib.search("6 mm flat end mill")[0]
        rough, rec = rotary.add_operation(proj, "rotary4_rough", "Rough", lib.assemblies_for_tool(flat.id)[0].id,
                                          flat.presets[0].id, params={"stepover": 3.0, "sample": 1.0,
                                                                      "step_down": 4.0})
        before = rotary._fingerprint4(proj, rec)
        proj.job.Stock.Shape.tessellate(1.0)
        self.assertEqual(rotary._fingerprint4(proj, rec), before)

    def test_links_above_the_crest_between_flat_cuts(self):
        """Fraise plate Ø32, 8 lignes : la liaison angulaire passe au-dessus de la crête laissée entre les deux
        plans de coupe du niveau précédent (rayon du plan / cos(π / 8)), pas seulement au-dessus du plan."""
        import Part

        from cam2027.project import rotary

        R, step = 20.0, 0.25
        model = rotary.RotaryModel([Part.makeCylinder(15.0, 40.0, FreeCAD.Vector(0, 0, 0),
                                                      FreeCAD.Vector(1, 0, 0))], (0.0, 0.0))
        spec = ("cyl", 32.0, 24.0)
        moves, info, _s = rotary.rough_moves(model, R, rotary.cutter_from_spec(spec), 16.0, 12.0, 2.0, 5.0, step,
                                             spec=spec, stock_x=(0.0, 40.0))
        n_a = info["lines"]
        last_cut, checked = None, 0
        for a, b in zip(moves, moves[1:]):
            if a[0] != "rapid":
                last_cut = a[3]
            elif b[0] == "rapid" and abs(a[3] - b[3]) < 1e-9 and abs(a[2] - b[2]) > 1e-6 and last_cut is not None:
                prev_floor = min(0.0, last_cut + step)  # niveau d'avant : son plan au rayon R + prev_floor
                crest = (R + prev_floor) / math.cos(math.pi / n_a)
                self.assertGreaterEqual(R + a[3], min(R, crest) - 1e-6, (a, last_cut))
                checked += 1
        self.assertGreater(checked, 0)


class TestAstraDialog(unittest.TestCase):
    def setUp(self):
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")

    def test_reopened_finish_keeps_its_values(self):
        """Finition rouverte : angle 0,5° et seuil 12 mm gardés ; ébauche déplacée après la finition : gardée (pas
        remplacée par « Aucune ») ; une ébauche désactivée n'est pas proposée d'office."""
        from tests.test_v4_v1 import TestRotary4Operations

        proj, lib = _project("V3 reopen")
        self.addCleanup(proj.close)
        rough, _r, finish, _f = TestRotary4Operations._ops(None, proj, lib, {"tilt_deg": 0.5,
                                                                              "rest_threshold": 12.0})
        dlg = _dialog(proj, finish)
        self.addCleanup(dlg.deleteLater)
        p = dlg.params()
        self.assertEqual((p["tilt_deg"], p["rest_threshold"], p["from_rough"]), (0.5, 12.0, rough.Name))
        group = list(proj.job.Operations.Group)
        group.remove(rough)
        group.append(rough)
        proj.job.Operations.Group = group
        dlg2 = _dialog(proj, finish)
        self.addCleanup(dlg2.deleteLater)
        self.assertEqual(dlg2.params()["from_rough"], rough.Name)
        rough.Active = False
        dlg3 = _dialog(proj)
        self.addCleanup(dlg3.deleteLater)
        dlg3.kind.setCurrentIndex(dlg3.kind.findData("rotary4_finish"))
        self.assertEqual(dlg3.from_rough.currentData(), "")


if __name__ == "__main__":
    unittest.main()
