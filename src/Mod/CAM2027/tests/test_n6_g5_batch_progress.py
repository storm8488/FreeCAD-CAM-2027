# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, lot G5, constat Astra C047 : pendant le contrôle matière (qui recalcule les opérations 4 axes par
``Project.compute``), le temps restant sautait de 2 à 12 min : chaque opération ouvrait son propre avancement,
avec sa seule durée estimée. Un seul avancement pour tout le lot : le temps restant ne remonte plus d'une
opération à l'autre et le texte nomme l'opération en cours (rang sur le total)."""

import unittest

from tests.test_rotary_dialog import _round_project


class _Op(object):
    def __init__(self, name, label):
        self.Name, self.Label = name, label


#: opération -> (secondes estimées, unités prévues) ; « Rough » courte, « Finish » longue (cas de la figurine)
PLANS = {"OpRough": (120.0, 50), "OpFinish": (720.0, 300)}


class TestBatchProgress(unittest.TestCase):
    def setUp(self):
        from cam2027.project import progress, rotary

        self.proj, self.lib = _round_project("G5 batch progress")
        self.addCleanup(self.proj.close)
        tool = self.lib.search("6 mm flat end mill")[0]
        asm = self.lib.assemblies_for_tool(tool.id)[0].id
        reg = self.proj.registry
        for name in PLANS:
            reg[name] = {"kind": "rotary4_rough", "tool_id": tool.id, "assembly_id": asm,
                         "params": {"stepover": 3.0, "_plan": name}}
        self.proj._save_registry(reg)
        self.ops = [_Op("OpRough", "Ebauche"), _Op("OpFinish", "Finition")]
        self.now = [1000.0]
        self.seen = []  # (opération, temps restant, texte) à chaque unité faite
        saved = (progress._clock, rotary.estimate_plan, rotary._generate, type(self.proj).wrapped_operations)
        progress._clock = lambda: self.now[0]
        rotary.estimate_plan = lambda project, kind, params, tool: PLANS[params["_plan"]]
        rotary._generate = self._fake_generate
        type(self.proj).wrapped_operations = lambda proj: list(self.ops)

        def restore():
            progress._clock, rotary.estimate_plan, rotary._generate, type(self.proj).wrapped_operations = saved
            progress.end()
        self.addCleanup(restore)

    def _fake_generate(self, project, op):
        """Calcul simulé : les unités prévues, 2,4 s chacune (comme les angles d'un vrai calcul)."""
        from cam2027.project import progress

        for _ in range(PLANS[op.Name][1]):
            self.now[0] += 2.4
            progress.step()
            st = progress.current()
            self.seen.append((op.Name, st["remaining"], progress.text(st)))
        return None, None

    def test_remaining_time_does_not_jump_between_operations(self):
        self.proj.compute()
        self.assertEqual([s[0] for s in self.seen], ["OpRough"] * 50 + ["OpFinish"] * 300)
        remaining = [s[1] for s in self.seen]
        for a, b in zip(remaining, remaining[1:]):
            self.assertLessEqual(b, a + 1e-6)  # avant : 2 min, puis 12 min à l'opération suivante
        self.assertGreater(remaining[0], 600.0)  # dès le début : la durée de tout le lot

    def test_text_names_the_operation_and_its_rank(self):
        self.proj.compute()
        self.assertIn("Ebauche (1/2)", self.seen[0][2])
        self.assertIn("Finition (2/2)", self.seen[-1][2])

    def test_single_operation_keeps_its_own_progress(self):
        """Une seule opération à avancement : celui de ``rotary.generate`` (son nom, sa durée), comme avant."""
        self.ops = self.ops[1:]
        self.proj.compute()
        self.assertIn("Finition", self.seen[0][2])
        self.assertNotIn("(1/1)", self.seen[0][2])
        self.assertAlmostEqual(self.seen[0][1], 720.0 * (1 - 1 / 300.0), delta=1.0)


if __name__ == "__main__":
    unittest.main()
