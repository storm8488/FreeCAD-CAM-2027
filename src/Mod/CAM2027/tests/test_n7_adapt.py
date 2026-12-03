# SPDX-License-Identifier: LGPL-2.1-or-later
"""N7-ADAPT (C162) : l'opération Adaptatif sortait des centaines de G1 de longueur nulle (même position que la
ligne d'avant) ; l'export les retire, sans toucher aux mouvements qui portent un nouveau F ou un autre état."""

import os
import re
import tempfile
import unittest

import FreeCAD
import Part

from cam2027.tools.library import starter_library
from cam2027.project.project import Project
from cam2027.project.machine import MachineProfile
from cam2027.project import export as exportmod


def zero_length_g1(text):
    """Nombre de G1 consécutifs aux coordonnées identiques (même lecture que le contrôle du G-code)."""
    pos, motion, n = {}, None, 0
    for line in text.splitlines():
        line = re.sub(r"\(.*?\)", "", line)
        words = dict((w[0].upper(), float(w[1:])) for w in re.findall(r"[A-Za-z][-+]?\d*\.?\d+", line))
        if "G" in words and words["G"] in (0, 1, 2, 3):
            motion = int(words["G"])
        axes = {k: v for k, v in words.items() if k in "XYZA"}
        if not axes or motion is None:
            continue
        new = dict(pos)
        new.update(axes)
        if motion == 1 and new == pos and len(pos) >= 3:
            n += 1
        pos = new
    return n


class TestDropZeroMoves(unittest.TestCase):
    def test_drops_repeated_g1(self):
        g = "G21\nG90\nG0 X0.000 Y0.000 Z5.000\nG1 X10.000 Y0.000 F600.000\nG1 X10.000 Y0.000\nG1 Y0.000\nG1 X20.000\n"
        out = exportmod.drop_zero_moves(g)
        self.assertEqual(out, "G21\nG90\nG0 X0.000 Y0.000 Z5.000\nG1 X10.000 Y0.000 F600.000\nG1 X20.000\n")

    def test_keeps_new_feed_and_other_words(self):
        g = ("G0 X0 Y0 Z5\nG1 X10 F600\nG1 X10 F300\nG1 X10 F300\nG1 X10 M3 S1000\n(c)\nG1 X10 (note)\n"
             "G2 X10 Y0 I1 J0\nG91\nG1 X0\nG90\nG1 X10\n")
        out = exportmod.drop_zero_moves(g).splitlines()
        self.assertIn("G1 X10 F300", out)  # nouveau F conservé
        self.assertEqual(out.count("G1 X10 F300"), 1)  # même F répété : retiré
        self.assertIn("G1 X10 M3 S1000", out)
        self.assertIn("G1 X10 (note)", out)
        self.assertIn("G2 X10 Y0 I1 J0", out)  # un arc de même extrémité peut être un cercle
        self.assertIn("G1 X0", out)  # relatif : jamais touché
        self.assertEqual(out.count("G1 X10"), 1 + 0)  # le dernier G1 X10 (après G90) reste, position inconnue après G91

    def test_modal_moves_and_unknown_start(self):
        g = "G1 X5 Y5 F100\nX5 Y5\nX6\nG0 Z1\nZ1\n"
        self.assertEqual(exportmod.drop_zero_moves(g), "G1 X5 Y5 F100\nX6\nG0 Z1\nZ1\n")  # G0 non filtré


class TestAdaptiveNoZeroMoves(unittest.TestCase):
    def test_adaptive_export(self):
        tmp = tempfile.mkdtemp(prefix="cam2027-")
        step = os.path.join(tmp, "plate.step")
        plate = Part.makeBox(80, 60, 10).cut(Part.makeBox(50, 30, 6, FreeCAD.Vector(15, 15, 4)))
        plate.exportStep(step)
        lib = starter_library()
        m = MachineProfile("t", controller="grbl", post_processor="grbl", post_processor_args="--no-show-editor --precision=3")
        proj = Project.create("N7 adapt", lib, m)
        part = proj.import_model(step, label="Plate").objects[0]
        job = proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        clone = job.Model.Group[0]
        bottom = None
        for i, f in enumerate(clone.Shape.Faces, 1):
            if f.Surface.__class__.__name__ == "Plane" and abs(f.BoundBox.ZMax - 4.0) < 1e-6 and abs(f.BoundBox.ZMin - 4.0) < 1e-6:
                bottom = "Face%d" % i
        endmill = lib.search("6 mm flat end mill")[0]
        asm = lib.assemblies_for_tool(endmill.id)[0]
        proj.add_operation("adaptive", "Adaptive", asm.id, endmill.presets[0].id, base=[(clone, [bottom])],
                           params={"StepDown": 2.0, "StepOver": 30, "FinalDepth": 4.0})
        proj.compute()
        raw = "\n".join(g for _n, g in exportmod_raw(job))
        self.assertGreater(zero_length_g1(raw), 0, "le cas ne reproduit plus le défaut brut")
        result = proj.export_gcode(os.path.join(tmp, "a.nc"))
        self.assertEqual(zero_length_g1(result["gcode"]), 0)
        proj.close()


def exportmod_raw(job):
    """Sortie brute du postprocesseur (avant le filtre de l'export)."""
    orig = exportmod.drop_zero_moves
    exportmod.drop_zero_moves = lambda g: g
    try:
        return exportmod.postprocess(job)
    finally:
        exportmod.drop_zero_moves = orig


if __name__ == "__main__":
    unittest.main()
