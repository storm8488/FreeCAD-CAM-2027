# SPDX-License-Identifier: LGPL-2.1-or-later
"""Passe M1 (mémoire par opération) : ce qui se vérifie sans interface. La mesure pilotée comme un utilisateur est
``d5-memory-ops`` (``gui_scenarios_d5.py``)."""

import os
import tempfile
import unittest

import FreeCAD

from cam2027.project import operations as opsmod
from cam2027.project.machine import MachineProfile
from cam2027.project.project import Project
from cam2027.tools.library import starter_library
from tests.test_pipeline import make_part


class TestOperationsReleaseWorkingData(unittest.TestCase):
    """Après le calcul, le proxy d'une opération ne garde plus ses données de travail (liste des commandes,
    formes d'enlèvement, contours) ; le parcours est le même au recalcul."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cam2027-m1-")
        cls.step = os.path.join(cls.tmp, "plate.step")
        make_part(cls.step)
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
        cls.proj = Project.create("M1Release", starter_library(), MachineProfile(
            "test", controller="grbl", post_processor="grbl", post_processor_args="--no-show-editor --precision=3"))
        part = cls.proj.import_model(cls.step).objects[0]
        cls.proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        lib = cls.proj.library
        tool = lib.search("6 mm flat end mill")[0]
        asm = lib.assemblies_for_tool(tool.id)[0]
        models = list(cls.proj.job.Model.Group)
        cls.ops = []
        for kind in ("profile", "pocket", "adaptive"):
            auto = opsmod.auto_geometry(kind, models)
            base = [(m, []) for m in models] if auto is None else auto
            cls.ops.append(cls.proj.add_operation(kind, kind, asm.id, tool.presets[0].id, base=base)[0])
        cls.proj.compute()

    @classmethod
    def tearDownClass(cls):
        FreeCAD.closeDocument(cls.proj.doc.Name)

    def test_patch_installed(self):
        import Path.Op.Base as PathOp

        self.assertTrue(getattr(PathOp.ObjectOp.execute, "cam2027_release", False))
        self.assertTrue(getattr(PathOp.ObjectOp.execute, "cam2027_keepout", False))

    def test_working_data_released(self):
        for op in self.ops:
            self.assertGreater(len(op.Path.Commands), 5, op.Label)
            kept = [n for n in opsmod.TRANSIENT_ATTRIBUTES if op.Proxy.__dict__.get(n) is not None]
            self.assertEqual(kept, [], op.Label)

    def test_same_path_when_recomputed(self):
        before = [op.Path.toGCode() for op in self.ops]
        for op in self.ops:
            op.touch()
        self.proj.compute()
        self.assertEqual([op.Path.toGCode() for op in self.ops], before)

    def test_release_keeps_other_attributes(self):
        class P(object):
            pass

        p = P()
        p.commandlist = [1]
        p.removalshapes = [2]
        p.radius = 3.0
        opsmod.release_transients(p)
        self.assertEqual((p.commandlist, p.removalshapes, p.radius), (None, None, 3.0))
        opsmod.release_transients(object())  # sans __dict__ : rien


if __name__ == "__main__":
    unittest.main()
