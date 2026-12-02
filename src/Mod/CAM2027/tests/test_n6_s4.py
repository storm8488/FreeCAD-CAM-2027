# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, lot S4 (retours de test du soir) :

- C136 a : « Problèmes à consulter » ne disait que « Finition 4 axes : calculée avec avertissements », sans le texte
  de l'avertissement : le premier avertissement est dans la ligne, tous dans l'infobulle.
"""

import unittest


class TestWarningProblemText(unittest.TestCase):
    def test_first_warning_in_the_line_all_in_the_tooltip(self):
        from cam2027.gui.navigator import warning_problem_text

        rec = {"warnings": ["the tool reaches only 18 mm below the stock left: zone not machined",
                            "A axis max feed 3600 deg/min: the feed is reduced"]}
        text, detail = warning_problem_text("Finish", rec)
        self.assertIn("Finish", text)
        self.assertIn("zone not machined", text)  # le détail se lit dans la liste, sans cliquer
        self.assertIn("+1", text)  # les autres sont signalés
        for w in rec["warnings"]:
            self.assertIn(w, detail)

    def test_long_warning_cut_in_the_line_whole_in_the_tooltip(self):
        from cam2027.gui.navigator import warning_problem_text

        long = "x" * 400
        text, detail = warning_problem_text("Finish", {"warnings": [long]})
        self.assertLess(len(text), 220)
        self.assertIn(long, detail)

    def test_ignored_parameters_named(self):
        from cam2027.gui.navigator import warning_problem_text

        text, detail = warning_problem_text("Pocket", {"warnings": [], "ignored_params": ["StepOver"]})
        self.assertIn("StepOver", text)

    def test_obsolete_warning_not_shown(self):
        from cam2027.gui.navigator import warning_problem_text
        from cam2027.tools.bridge import OBSOLETE_WARNINGS

        text, detail = warning_problem_text("Face", {"warnings": [OBSOLETE_WARNINGS[0], "real one"]})
        self.assertIn("real one", text)
        self.assertNotIn(OBSOLETE_WARNINGS[0], detail)


class TestMaterialCheckProgress(unittest.TestCase):
    """C136 b : pendant le contrôle matière 4 axes, la barre de la fenêtre de calcul était en attente (aucun
    avancement publié : ``progress.current()`` None, barre 0-0 animée en morceaux). Le balayage publie maintenant
    sa part faite (étape nommée, pourcentage qui ne recule pas), et rien ne reste après le contrôle."""

    def test_sweep_publishes_a_growing_percentage(self):
        from cam2027.project import progress
        from tests.test_n6_post4 import operation, project

        proj, _source = project("N6 S4 check")
        self.addCleanup(proj.close)
        operation(proj, "rotary4_rough")
        operation(proj, "rotary4_finish")
        seen = []

        def listener(state):
            seen.append(dict(state) if state else None)

        progress.add_listener(listener)
        self.addCleanup(progress.remove_listener, listener)
        proj.material_check()
        sweep = [s for s in seen if s and s.get("phase") == "Material removal" and not s["busy"]]
        self.assertTrue(sweep, "no determinate progress during the material check")
        shown = [s["shown"] for s in sweep]
        self.assertEqual(shown, sorted(shown))
        self.assertGreater(max(shown), 0.5)
        self.assertTrue(all(s["total"] > 0 for s in sweep))
        self.assertIsNone(progress.current())


def _ears():
    """Tête Ø16 (X 0..10) et deux « oreilles » : plaques radiales 2 mm (X 10..20, rayon 4..20) à ±50°, rien d'autre
    au-delà de X 10 (comme la figurine de l'utilisateur, C136)."""
    import FreeCAD
    import Part

    shape = Part.makeCylinder(8., 10., FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0))
    for sign in (1., -1.):
        ear = Part.makeBox(10., 2., 16., FreeCAD.Vector(10., -1., 4.))
        ear.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0), sign * 50.)
        shape = shape.fuse(ear)
    return shape.removeSplitter()


class TestFinishFromRoughingInFreeAir(unittest.TestCase):
    """C136 (retour de test, figurine en 4 axes) : de la matière restait entre les oreilles et derrière elles après
    l'ébauche (boule 6) puis la finition (fraise plate Ø0,5). Sur ces lignes, la fraise de finition ne trouve aucune
    facette de la pièce (hauteur NaN : rien au-dessus de l'axe sous elle) : le point était sauté, alors que l'ébauche
    y avait laissé de la matière (la boule s'appuie sur les parois des oreilles et sur le haut de la tête). Mesuré sur
    la figurine : jusqu'à 11 mm de matière (rayon 11,4) entre les oreilles, 18,7 derrière, aucune passe de finition."""

    R = 22.0

    def _run(self):
        from cam2027.project import rotary, sim, sim_rotary
        from cam2027.tools.library import starter_library
        from cam2027.tools.model import ToolDefinition

        lib = starter_library()
        ball = [t for t in lib.search("6 mm ball end mill") if t.tool_type == "ballend"][0]
        flat = lib.add_tool(ToolDefinition("flat 0.5", "endmill", dict(diameter=0.5, shank_diameter=0.5,
                                                                         overall_length=50., flute_length=18.),
                                           flute_count=2))
        shape = _ears()
        model = rotary.RotaryModel([shape], (0., 0.))
        bspec, br = rotary.cutter_spec(ball)
        fspec, fr = rotary.cutter_spec(flat)
        rm, _ri, stock = rotary.rough_moves(model, self.R, rotary.cutter_from_spec(bspec), br, 1.5, 0.5, 5., 2., 0.5,
                                            spec=bspec, stock_x=(-1., 21.), flute=15.)
        fm, finfo = rotary.finish_moves(model, self.R, rotary.cutter_from_spec(fspec), fr, 0.5, 0.25, 5.,
                                        start=stock, spec=fspec, tilt=False, stock_x=(-1., 21.), flute=18.)
        st = sim_rotary.RadialStock(-1., 21., self.R, 0.25)
        part, floor, inner = st.part_intervals([shape], (0., 0.))
        st.set_part(part, floor, inner)
        st.sweep_moves(rm, sim.ToolProfile.from_library_tool(ball)[0])
        rough = st.surface().copy()
        st.sweep_moves(fm, sim.ToolProfile.from_library_tool(flat)[0])
        return st, part, rough, st.surface(), finfo

    def test_stock_left_by_the_roughing_beside_the_ears_is_finished(self):
        import math

        import numpy as np

        st, part, rough, fin, finfo = self._run()
        deg = (np.degrees(st.ts) + 180.) % 360. - 180.
        # rayons sans pièce où la fraise radiale Ø0,5 descend jusqu'à l'axe (à plus de son rayon des faces des plaques,
        # décalées de 1 mm du plan radial : plus près, coin en contre-dépouille radiale, hors de portée)
        free = ~np.isfinite(part)
        between = free & ((st.xs > 12.) & (st.xs < 18.))[:, None] & (np.abs(deg) < 20.)[None, :]
        behind = free & ((st.xs > 12.) & (st.xs < 18.))[:, None] & (np.abs(deg) > 70.)[None, :] & \
            (np.abs(deg) < 120.)[None, :]
        for name, zone in (("between", between), ("behind", behind)):
            self.assertTrue(zone.any())
            # l'ébauche (boule 6) laisse de la matière contre les parois : c'est elle que la finition doit enlever
            self.assertGreater(float(rough[zone].max()), 3., name)
            self.assertLess(float(fin[zone].max()), 1.0, "%s the ears: %.2f mm left after finishing at %s" % (
                name, float(fin[zone].max()), np.unravel_index(int(np.argmax(np.where(zone, fin, -1))), fin.shape)))
        # jamais dans la pièce
        self.assertLess(float(np.nanmax(np.where(np.isfinite(part), part - fin, -1.))), 0.05)
        self.assertTrue(math.isfinite(finfo["engagement"]))


class TestFinishWithoutRoughingWarns(unittest.TestCase):
    """Décision de l'utilisateur (C136, finition sans ébauche) : les rayons sans pièce sous la fraise restent sautés
    (pas de plongée sur toute la hauteur dans le brut entier), mais un avertissement clair dit où le brut reste
    (plage X, plage A, nombre de points) et propose de lancer une ébauche avant la finition."""

    def test_zones_left_reported_by_the_finishing(self):
        import math

        from cam2027.project import rotary
        from cam2027.tools.library import starter_library
        from cam2027.tools.model import ToolDefinition

        lib = starter_library()
        flat = lib.add_tool(ToolDefinition("flat 0.5", "endmill", dict(diameter=0.5, shank_diameter=0.5,
                                                                         overall_length=50., flute_length=18.),
                                           flute_count=2))
        model = rotary.RotaryModel([_ears()], (0., 0.))
        spec, r = rotary.cutter_spec(flat)
        _m, info = rotary.finish_moves(model, 22., rotary.cutter_from_spec(spec), r, 0.5, 0.25, 5., spec=spec,
                                       tilt=False, stock_x=(-1., 21.), flute=18.)
        air = info.get("air_left")
        self.assertTrue(air, "finishing from the whole stock: no record of the zones left")
        self.assertGreater(air["points"], 100)
        z = air["zones"][0]
        self.assertGreater(z["x0"], 9.)  # oreilles seulement : la tête (X 0..10) est sous la fraise partout
        self.assertLess(z["x1"], 20.5)
        self.assertTrue(math.isfinite(z["a0"]) and math.isfinite(z["a1"]))

    def test_operation_warning_names_the_zones_and_the_roughing(self):
        import FreeCAD

        from cam2027.project import rotary
        from tests.test_n6_post4 import project

        proj, source = project("N6 S4 air")
        self.addCleanup(proj.close)
        m = FreeCAD.Matrix()
        m.scale(0.45, 0.45, 0.45)
        source.Shape = _ears().transformGeometry(m)  # rayon 9 dans le brut R10, X 0..9
        proj.doc.recompute()
        tool = proj.library.search("6 mm ball end mill")[0]
        op, rec = rotary.add_operation(proj, "rotary4_finish", "Finish", proj.library.assemblies_for_tool(tool.id)[0].id,
                                       tool.presets[0].id, params={"stepover": 1., "sample": 0.5, "tilt": False})
        text = [w for w in rec["generated_warnings"] if "roughing before the finishing" in w]
        self.assertTrue(text, rec["generated_warnings"])
        self.assertIn("X ", text[0])
        self.assertIn("A ", text[0])


if __name__ == "__main__":
    unittest.main()
