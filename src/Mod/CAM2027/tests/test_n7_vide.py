# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 7, N7-VIDE : parcours vides sans explication (audit G-code N7-GCODE, plateau de gui_scenarios).

C160 : chanfrein et gravure sur la pièce 3D entière (aucune arête choisie) : opération créée, calcul « en échec »
sans aucune raison. FreeCAD ne sait pas quelles arêtes suivre sur un solide entier : refus clair à la création.
C161 : finition des plats avec la fraise à surfacer Ø24 : aucune zone plane du plateau ne la contient (alvéoles de
22 mm, rebords de 4 à 6 mm), opération « en échec » sans raison : refus clair qui donne la plus grande fraise qui passe.
"""

import unittest

import FreeCAD
import Part

from cam2027.i18n import UserError
from cam2027.project.machine import MachineProfile
from cam2027.project.project import Project
from cam2027.tools.library import starter_library

V = FreeCAD.Vector


def tray_shape():
    """Plateau de gui_scenarios : 90 x 60 x 12, six alvéoles 24 x 22 de 8 mm."""
    tray = Part.makeBox(90, 60, 12)
    for i in range(3):
        for j in range(2):
            tray = tray.cut(Part.makeBox(24, 22, 8, V(6 + i * 28, 6 + j * 26, 4)))
    return tray


def add_tool(lib, name, tool_type, diameter, feed=600.0):
    from cam2027.tools.model import ToolDefinition, CuttingPreset, ToolAssembly

    holder = next(iter(lib.holders.values()))
    tool = lib.add_tool(ToolDefinition(name, tool_type, dict(diameter=diameter, shank_diameter=6.0, overall_length=42.0,
                                                             flute_length=18.0, corner_radius=0.0,
                                                             taper_half_angle_deg=0.0), flute_count=2))
    tool.add_preset(CuttingPreset("Test", usage="finishing", material="wood", spindle_rpm=12000, feed_mm_min=feed,
                                  plunge_feed_mm_min=feed / 3.0, axial_engagement_mm=2.0,
                                  radial_engagement_mm=diameter * 0.4))
    number = 1 + max(a.output.tool_number for a in lib.assemblies.values())
    asm = lib.add_assembly(ToolAssembly("T%d %s" % (number, name), tool.id, holder.id, stickout=24.0,
                                        output={"tool_number": number, "manual_tool_change": True}))
    return tool, asm.id


class _Tray(unittest.TestCase):
    def setUp(self):
        self.lib = starter_library()
        self.face_mill = add_tool(self.lib, "fraise a surfacer", "facemill", 24.0)  # T9 de l'utilisateur
        self.proj = Project.create("N7 vide %s" % self._testMethodName, self.lib,
                                   MachineProfile("test", controller="grbl", post_processor="grbl",
                                                  post_processor_args="--no-show-editor --precision=3"))
        obj = self.proj.doc.addObject("Part::Feature", "Tray")
        obj.Shape = tray_shape()
        self.proj.doc.recompute()
        self.proj.create_job([obj])
        self.model = self.proj.job.Model.Group[0]

    def tearDown(self):
        self.proj.close()

    def add(self, kind, tool, asm_id, base):
        from cam2027.gui.commands import default_params

        preset = tool.presets[0]
        return self.proj.add_operation(kind, kind, asm_id, preset.id, base=base,
                                       params=default_params(kind, tool, preset.resolve(tool)))


class TestC160EdgesNeeded(_Tray):
    def _vbit(self):
        tool = [t for t in self.lib.tools.values() if t.tool_type == "vbit"][0]
        return tool, self.lib.assemblies_for_tool(tool.id)[0].id

    def test_whole_part_refused_with_reason(self):
        """Pièce entière sans arête : refus clair avant toute création (avant : opération « en échec » muette)."""
        tool, asm = self._vbit()
        for kind in ("chamfer", "engrave"):
            n = len(self.proj.operations())
            with self.assertRaises(UserError, msg=kind) as cm:
                self.add(kind, tool, asm, [(self.model, [])])
            self.assertIn("select the edges", str(cm.exception))
            self.assertEqual(len(self.proj.operations()), n, kind)  # rien laissé dans le job

    def test_top_edges_still_machined(self):
        """Arêtes du dessus choisies : parcours calculé (comportement inchangé)."""
        tool, asm = self._vbit()
        top = self.model.Shape.BoundBox.ZMax
        edges = ["Edge%d" % i for i, e in enumerate(self.model.Shape.Edges, 1)
                 if abs(e.BoundBox.ZMin - top) < 1e-6 and abs(e.BoundBox.ZMax - top) < 1e-6]
        for kind in ("chamfer", "engrave"):
            op, _rec = self.add(kind, tool, asm, [(self.model, edges)])
            self.proj.compute()
            self.assertEqual(self.proj.operation_state(op), "computed", kind)


class TestC161FlatsTooNarrow(_Tray):
    def test_face_mill_24_refused_with_largest_fit(self):
        """Fraise à surfacer Ø24 : aucune zone plane ne la contient : refus qui donne la plus grande fraise qui passe
        (alvéoles 24 x 22 : 22 mm)."""
        tool, asm = self.face_mill
        with self.assertRaises(UserError) as cm:
            self.add("flat3d", tool, asm, [(self.model, [])])
        text = str(cm.exception)
        self.assertIn("24 mm", text)
        self.assertIn("largest tool that fits: 22", text)
        self.assertEqual(self.proj.operations(), [])

    def test_6mm_still_finishes_the_flats(self):
        tool = self.lib.search("6 mm compression")[0]
        op, _rec = self.add("flat3d", tool, self.lib.assemblies_for_tool(tool.id)[0].id, [(self.model, [])])
        self.proj.compute()
        self.assertEqual(self.proj.operation_state(op), "computed")


if __name__ == "__main__":
    unittest.main()
