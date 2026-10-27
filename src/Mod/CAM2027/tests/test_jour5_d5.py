# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux D5 (jour 5, mémoire et réouverture) : ce qui se vérifie sans interface. Le scénario piloté comme un
utilisateur (cycles d'opérations ajoutées / supprimées, mémoire) est dans ``gui_scenarios_d5.py``."""

import os
import tempfile
import unittest

import FreeCAD

from cam2027.project.project import Project
from cam2027.project.machine import MachineProfile
from cam2027.tools.library import starter_library
from tests.test_pipeline import make_part


class TestRemoveOperationLeavesNothing(unittest.TestCase):
    """Supprimer une opération retire tout ce que son ajout a créé : le ToolBit FreeCAD copie dans le projet le
    corps de sa forme d'outil (``BitBody`` : corps, esquisses, fonctions, origine) que ``doc.removeObject`` du
    ToolBit laissait orphelin (seul ``onDelete`` de l'interface le retire) — une douzaine d'objets de plus par
    opération supprimée, gardés jusqu'à la fermeture et enregistrés dans le fichier."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cam2027-d5-")
        cls.step = os.path.join(cls.tmp, "plate.step")
        make_part(cls.step)
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")

    def setUp(self):
        self.proj = Project.create("D5Remove", starter_library(), MachineProfile(
            "test", controller="grbl", post_processor="grbl", post_processor_args="--no-show-editor --precision=3"))
        self.doc = self.proj.doc
        part = self.proj.import_model(self.step).objects[0]
        self.proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        lib = self.proj.library
        tool = lib.search("6 mm flat end mill")[0]
        self.asm = lib.assemblies_for_tool(tool.id)[0]
        self.preset = tool.presets[0].id
        self.base = [(self.proj.job.Model.Group[0], [])]

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def test_add_then_remove_restores_the_objects(self):
        before = sorted(o.Name for o in self.doc.Objects)
        for k in range(3):
            self.proj.add_operation(("profile", "pocket2d", "millface")[k], "Op %d" % k, self.asm.id, self.preset,
                                    base=self.base)
        self.assertGreater(len(self.doc.Objects), len(before) + 3)
        for op in list(self.proj.operations()):
            self.proj.remove_operation(op)
        left = sorted(set(o.Name for o in self.doc.Objects) - set(before))
        self.assertEqual(left, [], "objects left after removing the operations: %s" % left[:12])

    def test_job_default_tool_leaves_no_body(self):
        """Le « TC: Default Tool » que ``Job.Create`` ajoute est retiré par ``create_job`` : son corps d'outil aussi."""
        bodies = [o.Label for o in self.doc.Objects if o.TypeId == "PartDesign::Body"]
        self.assertEqual(bodies, [])

    def test_other_operations_keep_their_tool(self):
        a = self.proj.add_operation("profile", "A", self.asm.id, self.preset, base=self.base)[0]
        b = self.proj.add_operation("profile", "B", self.asm.id, self.preset, base=self.base)[0]
        bit_b = self.doc.getObject(self.proj.registry[b.Name]["toolbit"])
        body_b = bit_b.BitBody
        self.proj.remove_operation(a)
        self.assertIsNotNone(self.doc.getObject(bit_b.Name))
        self.assertIsNotNone(body_b and self.doc.getObject(body_b.Name))
        self.proj.compute()
        self.assertGreater(len(b.Path.Commands), 10)
