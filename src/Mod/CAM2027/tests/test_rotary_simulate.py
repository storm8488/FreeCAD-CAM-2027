# SPDX-License-Identifier: LGPL-2.1-or-later
"""« Simulation » d'un job qui utilise l'axe A : la simulation animée 4 axes de Fraiz, sans message, jamais le
simulateur de FreeCAD (qui ignore A et se figeait sur la finition 3D rotative de la figurine) ; aperçu 3D allégé."""

import unittest

import FreeCAD

from tests.test_rotary_speed import _mesh_project


class TestSimulateRotaryJob(unittest.TestCase):
    def test_simulate_opens_the_rotary_simulation(self):
        """« Simulation » d'un job à axe A : la vue animée de Fraiz directement, sans message ; ni simulateur de
        FreeCAD ni contrôle matière ; le lecteur est celui du brut rond (4 axes)."""
        from cam2027.gui import commands, rotarysim
        from cam2027.project import rotary, sim_play, sim_rotary_play

        proj, _surf, _mesh, _kind = _mesh_project("Simulate rotary")
        self.addCleanup(proj.close)
        ball = proj.library.search("6 mm ball end mill")[0]
        asm = proj.library.assemblies_for_tool(ball.id)[0]
        op, _r = rotary.add_operation(proj, "rotary3d", "Rotary", asm.id, ball.presets[0].id,
                                      params={"stepover": 2.0, "sample": 1.0})
        self.assertEqual(commands.a_axis_operations(proj), [op.Label])
        seen = []
        page = object()

        def open_simulation(p):
            seen.append(("simulation", p))
            return page

        saved = (commands._need_project, commands._info, commands._warn, commands.MaterialCheck.Activated,
                 rotarysim.open_simulation)
        commands._need_project = lambda: proj
        commands._info = lambda text: seen.append(("info", text))
        commands._warn = lambda text: seen.append(("warn", text))
        commands.MaterialCheck.Activated = lambda self: seen.append(("material check",))
        rotarysim.open_simulation = open_simulation
        try:
            result = commands.Simulate().Activated()
        finally:
            (commands._need_project, commands._info, commands._warn, commands.MaterialCheck.Activated,
             rotarysim.open_simulation) = saved
        self.assertEqual(seen, [("simulation", proj)])  # ni message, ni simulateur FreeCAD, ni contrôle
        self.assertIs(result, page)
        self.assertFalse(hasattr(commands, "start_simulator"))
        self.assertIsInstance(sim_play.player_for(proj), sim_rotary_play.RotaryPlayer)


class TestThinPreview(unittest.TestCase):
    def test_thin_preview(self):
        from cam2027.project import rotary

        V = FreeCAD.Vector
        lines = [[V(i, k, 0) for i in range(500)] for k in range(40)]  # 20 000 points
        self.assertIs(rotary.thin_preview(lines, 20000), lines)
        thin = rotary.thin_preview(lines, 5000)
        self.assertLessEqual(sum(len(p) for p in thin), 5000 + len(lines))
        for full, part in zip(lines, thin):
            self.assertEqual(part[0], full[0])
            self.assertEqual(part[-1], full[-1])  # les bouts de chaque trait gardés


if __name__ == "__main__":
    unittest.main()
