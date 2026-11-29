# SPDX-License-Identifier: LGPL-2.1-or-later
"""« Simulation » d'un job qui utilise l'axe A : le contrôle matière 4 axes de Fraiz, jamais le simulateur de
FreeCAD (qui ignore A et se figeait sur la finition 3D rotative de la figurine) ; aperçu 3D allégé."""

import unittest

import FreeCAD

from tests.test_rotary_speed import _mesh_project


class TestSimulateRotaryJob(unittest.TestCase):
    def test_simulate_runs_the_material_check(self):
        from cam2027.gui import commands
        from cam2027.project import rotary

        proj, _surf, _mesh, _kind = _mesh_project("Simulate rotary")
        self.addCleanup(proj.close)
        ball = proj.library.search("6 mm ball end mill")[0]
        asm = proj.library.assemblies_for_tool(ball.id)[0]
        op, _r = rotary.add_operation(proj, "rotary3d", "Rotary", asm.id, ball.presets[0].id,
                                      params={"stepover": 2.0, "sample": 1.0})
        self.assertEqual(commands.a_axis_operations(proj), [op.Label])
        seen = []
        saved = (commands._need_project, commands._info, commands.start_simulator, commands.MaterialCheck.Activated)
        commands._need_project = lambda: proj
        commands._info = lambda text: seen.append(("info", text))
        commands.start_simulator = lambda *a, **k: seen.append(("freecad simulator",))
        commands.MaterialCheck.Activated = lambda self: seen.append(("material check",))
        try:
            commands.Simulate().Activated()
        finally:
            (commands._need_project, commands._info, commands.start_simulator,
             commands.MaterialCheck.Activated) = saved
        self.assertEqual([s[0] for s in seen], ["info", "material check"])
        self.assertIn(op.Label, seen[0][1])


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
