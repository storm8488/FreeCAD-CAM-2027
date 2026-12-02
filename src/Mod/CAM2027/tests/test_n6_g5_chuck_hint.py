# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, lot G5, constat Astra C054 : après l'ébauche 4 axes par défaut avec la fraise conique T11, « le
porte-outil ou la queue de la fraise passe à 2.0 mm du mors du mandrin vers X 16.0 ». Avertissement fondé (mors
du K12-100 aux cotes du catalogue, pièce au ras du mors) : le calcul pose l'outil et ses corps sur le mandrin
grossi de la marge de sécurité (2 mm), d'où exactement 2.0 mm. Le contrôle reste ; le message dit maintenant que
c'est la marge gardée par le calcul et quoi changer (plus de brut de ce côté de la pièce, outil plus sorti)."""

import unittest

from tests.test_rotary_dialog import _round_project

#: mors R50 de X -19.5 à X 0 (K12-100), brut R25
JAWS = [(-19.5, 0.0, 50.0, "chuck jaws")]


class TestNearMissHint(unittest.TestCase):
    def test_holder_at_the_kept_margin_says_what_to_change(self):
        from cam2027.project import rotary

        # cas S5 : axe de l'outil à X 16, écrou R17 (bord X -1, au-dessus des mors) à 30 mm au-dessus de la pointe,
        # pointe à 22 mm de l'axe : dessous de l'écrou à 52 mm, 2.0 mm au-dessus des mors R50
        moves = [("rapid", 16.0, 0.0, 10.0), ("plunge", 16.0, 0.0, -3.0), ("cut", 30.0, 0.0, -3.0)]
        msgs = rotary.keepout_near_misses(moves, JAWS, 25.0, 0.5, bodies=[(17.0, 30.0)],
                                          kept_margin=rotary.KEEPOUT_MARGIN)
        self.assertEqual(len(msgs), 1)
        m = msgs[0]
        self.assertAlmostEqual(m.params["d"], 2.0, places=6)
        self.assertEqual(m.params["m"], rotary.KEEPOUT_MARGIN)
        self.assertIn("holder", m.template)
        self.assertIn("safety margin kept by the computation", m.template)
        self.assertIn("more stock", m.template)
        self.assertIn("stickout", m.template)

    def test_cutter_hint(self):
        from cam2027.project import rotary

        moves = [("rapid", 4.0, 0.0, 10.0), ("plunge", 4.0, 0.0, -3.0), ("cut", 20.0, 0.0, -3.0)]
        msgs = rotary.keepout_near_misses(moves, JAWS, 25.0, 3.0, kept_margin=2.0)
        self.assertEqual(len(msgs), 1)
        self.assertNotIn("holder", msgs[0].template)
        self.assertIn("more stock on that side of the part", msgs[0].template)

    def test_translated_on_one_line(self):
        from cam2027.i18n import tr_msg
        from cam2027.project import rotary

        moves = [("rapid", 4.0, 0.0, 10.0), ("plunge", 4.0, 0.0, -3.0), ("cut", 20.0, 0.0, -3.0)]
        text = tr_msg(rotary.keepout_near_misses(moves, JAWS, 25.0, 3.0, kept_margin=2.0)[0])
        self.assertNotIn("{", text)
        self.assertIn("1.0", text)


class TestChuckCheckWiring(unittest.TestCase):
    def setUp(self):
        self.proj, self.lib = _round_project("G5 chuck hint")
        self.addCleanup(self.proj.close)

    def _check(self, refuse_cuts):
        from cam2027.project import rotary, wrap as wrapmod

        tool = self.lib.search("6 mm flat end mill")[0]
        rec = {"assembly_id": self.lib.assemblies_for_tool(tool.id)[0].id}
        x0 = wrapmod.stock_x_range(self.proj.job)[0]
        moves = [("rapid", x0 + 4.0, 0.0, 10.0), ("plunge", x0 + 4.0, 0.0, -3.0), ("cut", x0 + 20.0, 0.0, -3.0)]
        return rotary._chuck_check(self.proj, rec, tool, moves, 20.0, rotary.cutter_spec(tool)[0],
                                   refuse_cuts=refuse_cuts)

    def test_four_axis_check_explains_the_margin(self):
        msgs = self._check(refuse_cuts=False)  # ébauche / finition / reprise 4 axes
        self.assertTrue(msgs)
        self.assertIn("safety margin kept by the computation", msgs[0].template)

    def test_rotary_3d_check_unchanged(self):
        """Finition 3D rotative : son calcul ne contourne pas le mandrin, l'ancien message reste."""
        msgs = self._check(refuse_cuts=True)
        self.assertTrue(msgs)
        self.assertNotIn("safety margin", msgs[0].template)


if __name__ == "__main__":
    unittest.main()
