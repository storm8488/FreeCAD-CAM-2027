# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux N4 (nuit 4 : mémoire, longue session, fluidité) : ce qui se vérifie sans interface. Les mesures pilotées
comme un utilisateur sont dans ``gui_scenarios_n4.py`` (``n4-memory-bisect``) et ``gui_scenarios_d5.py``."""

import os
import tempfile
import unittest

import FreeCAD

from cam2027.project.machine import MachineProfile
from cam2027.project.project import Project
from cam2027.tools import bridge
from cam2027.tools.library import starter_library
from tests.test_pipeline import make_part


def _weakrefs():
    import gc
    import weakref

    gc.collect()
    return sum(1 for o in gc.get_objects() if type(o) is weakref.ref)


class TestNoLeakPerRead(unittest.TestCase):
    """FreeCAD 1.1.4 : ``obj.Propriété`` d'une propriété qui rend un objet laisse une référence faible à chaque
    lecture, jamais libérée. Le navigateur relit chaque opération à chaque rafraîchissement (dizaines de fois par
    opération ajoutée) : les lectures répétées passent par ``docobjects.prop``."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cam2027-n4-")
        cls.step = os.path.join(cls.tmp, "plate.step")
        make_part(cls.step)
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
        cls.proj = Project.create("N4Leak", starter_library(), MachineProfile(
            "test", controller="grbl", post_processor="grbl", post_processor_args="--no-show-editor --precision=3"))
        part = cls.proj.import_model(cls.step).objects[0]
        cls.proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        lib = cls.proj.library
        tool = lib.search("6 mm flat end mill")[0]
        asm = lib.assemblies_for_tool(tool.id)[0]
        cls.op, _rec = cls.proj.add_operation("profile", "Contour", asm.id, tool.presets[0].id,
                                              base=[(cls.proj.job.Model.Group[0], [])])
        cls.proj.compute()

    @classmethod
    def tearDownClass(cls):
        FreeCAD.closeDocument(cls.proj.doc.Name)

    def _leaked(self, fn, n=300):
        fn()
        before = _weakrefs()
        for _i in range(n):
            fn()
        return _weakrefs() - before

    def test_freecad_still_leaks_on_attribute_read(self):
        """Le défaut est bien celui de FreeCAD (si ce test échoue, FreeCAD est corrigé : ``prop`` reste juste)."""
        self.assertGreaterEqual(self._leaked(lambda: self.op.ToolController.HorizFeed), 300)

    def test_prop_does_not_leak(self):
        from cam2027.project.docobjects import prop

        self.assertEqual(self._leaked(lambda: prop(prop(self.op, "ToolController"), "HorizFeed")), 0)
        self.assertEqual(prop(prop(self.op, "ToolController"), "HorizFeed"), self.op.ToolController.HorizFeed)
        self.assertIsNone(prop(self.op, "NoSuchProperty"))
        self.assertEqual(prop(object(), "x", 7), 7)

    def test_navigator_reads_do_not_leak(self):
        from cam2027.project import operations as opsmod
        from cam2027.project.docobjects import prop

        tc = self.op.ToolController
        self.assertEqual(self._leaked(lambda: bridge.tool_controller_values(tc)), 0)
        self.assertEqual(self._leaked(lambda: opsmod._feed_key(self.op)), 0)
        path = prop(self.op, "Path")
        opsmod.path_stats(path, self.op)
        # la clé du cache lit la boîte englobante du parcours (une référence par lecture, pas d'autre accès)
        self.assertLessEqual(self._leaked(lambda: opsmod.path_stats(path, self.op)), 300 * 2)
        self.assertEqual(bridge.tool_controller_values(tc)["diameter_mm"], 6.0)


if __name__ == "__main__":
    unittest.main()
