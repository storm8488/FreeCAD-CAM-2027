# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, lot Z3, constat Astra C158 : le contrôle matière 4 axes recalculait (30 min) puis balayait une finition
qui avait ÉCHOUÉ (aucun parcours valide), comme si elle était vérifiée. Il l'ignore maintenant, le dit, et son
avancement ne compte que les opérations réellement contrôlées."""

import unittest

from tests.test_n6_g5_batch_progress import _Op
from tests.test_rotary_dialog import _round_project

PLANS = {"OpRough": (120.0, 50), "OpFinish": (720.0, 300), "OpThird": (60.0, 20)}


class TestSkipFailed(unittest.TestCase):
    def setUp(self):
        from cam2027.project import progress, rotary

        self.proj, self.lib = _round_project("Z3 skip failed")
        self.addCleanup(self.proj.close)
        tool = self.lib.search("6 mm flat end mill")[0]
        asm = self.lib.assemblies_for_tool(tool.id)[0].id
        reg = self.proj.registry
        for name in PLANS:
            reg[name] = {"kind": "rotary4_rough", "tool_id": tool.id, "assembly_id": asm,
                         "params": {"stepover": 3.0, "_plan": name}}
        reg["OpFinish"]["failure_warning"] = "the tool holder touches the stock"  # calcul en échec (_wrap_failed)
        self.proj._save_registry(reg)
        self.ops = [_Op(n, n) for n in PLANS]
        self.generated, self.began = [], []
        saved = (rotary.estimate_plan, rotary.memo_hit, rotary._generate, progress.begin, progress.end,
                 type(self.proj).wrapped_operations)
        rotary.estimate_plan = lambda project, kind, params, tool: PLANS[params["_plan"]]
        rotary.memo_hit = lambda project, op: False
        rotary._generate = lambda project, op: self.generated.append(op.Name) or (None, None)
        progress.begin = lambda label, total, secs=None, *a, **k: self.began.append((total, secs))
        progress.end = lambda *a, **k: None
        type(self.proj).wrapped_operations = lambda proj: list(self.ops)

        def restore():
            (rotary.estimate_plan, rotary.memo_hit, rotary._generate, progress.begin, progress.end,
             type(self.proj).wrapped_operations) = saved
        self.addCleanup(restore)

    def test_check_does_not_recompute_a_failed_operation(self):
        self.proj.compute(skip_failed=True)
        self.assertEqual(self.generated, ["OpRough", "OpThird"])
        self.assertEqual(self.began[0], (70, 180.0))  # estimation et unités : seulement les opérations contrôlées

    def test_plain_compute_still_retries_it(self):
        self.proj.compute()
        self.assertEqual(self.generated, ["OpRough", "OpFinish", "OpThird"])

    def test_operation_states_reports_it_as_not_simulated(self):
        from cam2027.project import sim_rotary

        class _Path(object):
            Commands = []

        class _Obj(object):
            def __init__(self, name):
                self.Name, self.Label, self.Path = name, name, _Path()

        objs = [_Obj(n) for n in PLANS]
        saved = type(self.proj).operations
        type(self.proj).operations = lambda proj: list(objs)
        self.addCleanup(lambda: setattr(type(self.proj), "operations", saved))
        from cam2027.project import operations as opsmod

        saved_digest = opsmod.path_digest
        opsmod.path_digest = lambda obj, commands: None
        self.addCleanup(lambda: setattr(opsmod, "path_digest", saved_digest))
        skipped = []
        labels = [row[0] for row in sim_rotary.operation_states(self.proj, (0.0, 0.0), 1, skipped, [])]
        self.assertNotIn("OpFinish", labels)
        self.assertEqual([label for label, _r in skipped], ["OpFinish"])


if __name__ == "__main__":
    unittest.main()
