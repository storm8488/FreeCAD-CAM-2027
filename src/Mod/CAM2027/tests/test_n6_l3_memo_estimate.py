# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, lot L3, constat Astra C112 : le contrôle matière annonçait 18 minutes pour une ébauche 4 axes même quand
le calcul était déjà dans la mémoire des calculs (``_MEMO``, 2 entrées) et rendu en moins de 2 minutes. L'estimation
du lot ne compte plus que les opérations qui manqueront la mémoire."""

import unittest

from tests.test_fc_keepout import _round_project
from tests.test_n6_g5_batch_progress import _Op


class TestMemoEstimate(unittest.TestCase):
    def setUp(self):
        from cam2027.project import rotary

        self.proj, self.tool = _round_project("L3 memo estimate")
        self.addCleanup(self.proj.close)
        lib = self.proj.library
        self.flat = [t for t in lib.tools.values() if t.name.startswith("6 mm flat")][0]
        self.asm = lib.assemblies_for_tool(self.flat.id)[0].id
        self.rotary = rotary

    def test_memo_hit_follows_the_computation_memory(self):
        rotary = self.rotary
        op, _rec = rotary.add_operation(self.proj, "rotary4_rough", "Rough", self.asm, self.flat.presets[0].id, params={})
        self.assertTrue(rotary.memo_hit(self.proj, op))  # tout juste calculée : en mémoire
        rotary._MEMO.clear()
        self.assertFalse(rotary.memo_hit(self.proj, op))
        rotary.generate(self.proj, op)  # recalculée : de nouveau en mémoire
        self.assertTrue(rotary.memo_hit(self.proj, op))
        reg = self.proj.registry
        reg[op.Name]["params"]["stepover"] = 2.5  # autre réglage : autre clé
        self.proj._save_registry(reg)
        self.assertFalse(rotary.memo_hit(self.proj, op))

    def test_batch_estimate_counts_only_the_misses(self):
        from cam2027.project import progress

        rotary = self.rotary
        plans = {"OpA": (120.0, 50), "OpB": (720.0, 300)}
        reg = self.proj.registry
        for name in plans:
            reg[name] = {"kind": "rotary4_rough", "tool_id": self.flat.id, "assembly_id": self.asm,
                         "params": {"_plan": name}}
        self.proj._save_registry(reg)
        ops = [_Op("OpA", "A"), _Op("OpB", "B")]
        hits = set()
        began = []
        saved = (rotary.estimate_plan, rotary.memo_hit, progress.begin, progress.end)
        rotary.estimate_plan = lambda project, kind, params, tool: plans[params["_plan"]]
        rotary.memo_hit = lambda project, op: op.Name in hits
        progress.begin = lambda label, total, secs=None, *a, **k: began.append((total, secs))
        progress.end = lambda *a, **k: None

        def restore():
            rotary.estimate_plan, rotary.memo_hit, progress.begin, progress.end = saved
        self.addCleanup(restore)
        with rotary.batch_progress(self.proj, ops):  # aucune en mémoire : estimation complète
            pass
        self.assertEqual(began[-1], (350, 840.0))
        hits.add("OpB")  # la longue est en mémoire : seule la courte compte
        with rotary.batch_progress(self.proj, ops):
            pass
        self.assertEqual(began[-1], (50, 120.0))
        hits.add("OpA")  # tout en mémoire : pas d'avancement du lot
        n = len(began)
        with rotary.batch_progress(self.proj, ops) as batch:
            batch.start(ops[0])
            batch.done(ops[0])
        self.assertEqual(len(began), n)


class TestSmoothStockView(unittest.TestCase):
    """C113 : le brut simulé 4 axes montrait ses facettes ; le mode d'affichage lissé est choisi explicitement."""

    def test_shaded_mode_is_selected(self):
        from cam2027.gui.commands import smooth_mesh_view

        class VO(object):
            DisplayMode = "Flat Lines"

            def listDisplayModes(self):
                return ["Flat Lines", "Shaded", "Points"]

        vo = VO()
        smooth_mesh_view(vo)
        self.assertEqual(vo.DisplayMode, "Shaded")

    def test_missing_mode_is_harmless(self):
        from cam2027.gui.commands import smooth_mesh_view

        class VO(object):
            DisplayMode = "Flat Lines"

            def listDisplayModes(self):
                return ["Flat Lines"]

        vo = VO()
        smooth_mesh_view(vo)
        self.assertEqual(vo.DisplayMode, "Flat Lines")


if __name__ == "__main__":
    unittest.main()
