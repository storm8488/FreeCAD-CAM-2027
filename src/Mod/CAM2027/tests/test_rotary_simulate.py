# SPDX-License-Identifier: LGPL-2.1-or-later
"""« Simulation » d'un job qui utilise l'axe A : la simulation animée 4 axes de Fraiz, jamais le simulateur de
FreeCAD (qui ignore A et se figeait sur la finition 3D rotative de la figurine) ; aperçu 3D allégé."""

import unittest

import FreeCAD

from tests.test_rotary_speed import _mesh_project


class TestSimulateRotaryJob(unittest.TestCase):
    def test_simulate_opens_the_rotary_simulation(self):
        from cam2027.gui import commands, rotarysim
        from cam2027.project import rotary

        proj, _surf, _mesh, _kind = _mesh_project("Simulate rotary")
        self.addCleanup(proj.close)
        ball = proj.library.search("6 mm ball end mill")[0]
        asm = proj.library.assemblies_for_tool(ball.id)[0]
        op, _r = rotary.add_operation(proj, "rotary3d", "Rotary", asm.id, ball.presets[0].id,
                                      params={"stepover": 2.0, "sample": 1.0})
        self.assertEqual(commands.a_axis_operations(proj), [op.Label])
        seen = []
        page = object()

        def open_rotary_simulation(p):
            seen.append(("rotary simulation", p))
            return page

        saved = (commands._need_project, commands._info, commands.start_simulator, commands.MaterialCheck.Activated,
                 rotarysim.open_rotary_simulation)
        commands._need_project = lambda: proj
        commands._info = lambda text: seen.append(("info", text))
        commands.start_simulator = lambda *a, **k: seen.append(("freecad simulator",))
        commands.MaterialCheck.Activated = lambda self: seen.append(("material check",))
        rotarysim.open_rotary_simulation = open_rotary_simulation
        try:
            result = commands.Simulate().Activated()
        finally:
            (commands._need_project, commands._info, commands.start_simulator, commands.MaterialCheck.Activated,
             rotarysim.open_rotary_simulation) = saved
        self.assertEqual([s[0] for s in seen], ["info", "rotary simulation"])  # ni simulateur FreeCAD, ni contrôle
        self.assertIn(op.Label, seen[0][1])
        self.assertIn("4-axis simulation", seen[0][1])
        self.assertIs(seen[1][1], proj)
        self.assertIs(result, page)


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
