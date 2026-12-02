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


if __name__ == "__main__":
    unittest.main()
