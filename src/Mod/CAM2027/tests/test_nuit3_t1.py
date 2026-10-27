# SPDX-License-Identifier: LGPL-2.1-or-later
"""[T1] Non-régression des nouvelles stratégies (``contour2027``, ``stockrough`` torique / boule) sur les
géométries synthétiques de la matrice ``run_matrix_t1.py`` : poche à îlots, rainure étroite, paroi verticale
mince, pièce plus petite que l'outil.

Chaque case : parcours calculé, aucune entaille au contrôle matière (> 0,05 mm), aucun rapide dans la
matière, matière enlevée.
"""

import unittest

import FreeCAD
import Part

from cam2027.gui.commands import default_params
from cam2027.project import operations as opsmod
from cam2027.project.project import Project
from cam2027.tools.library import starter_library
from cam2027.tools.model import CuttingPreset, ToolAssembly, ToolDefinition

V = FreeCAD.Vector


def islands():
    shape = Part.makeBox(80, 60, 12).cut(Part.makeBox(60, 40, 8, V(10, 10, 4)))
    return shape.fuse(Part.makeCylinder(5, 8, V(25, 30, 4))).fuse(Part.makeBox(10, 10, 5, V(45, 18, 4))) \
        .fuse(Part.makeCylinder(4, 3, V(62, 40, 4))).removeSplitter()


def slot():
    return Part.makeBox(80, 30, 10).cut(Part.makeBox(60, 4, 5, V(10, 13, 5))).removeSplitter()


def wall():
    return Part.makeBox(60, 40, 3).fuse(Part.makeBox(2, 30, 20, V(29, 5, 3))).removeSplitter()


def tiny():
    return Part.makeCylinder(1.0, 3.0)


def library():
    """Bibliothèque de démarrage + une torique 6 mm R1,5 (comme ``test_jour5_d3``)."""
    lib = starter_library()
    tool = lib.add_tool(ToolDefinition("6 mm bull nose R1.5 2F", "bullnose",
                                       dict(diameter=6, shank_diameter=6, overall_length=50, flute_length=15,
                                            corner_radius=1.5), flute_count=2))
    tool.add_preset(CuttingPreset("Wood roughing", usage="roughing", material="wood", spindle_rpm=18000,
                                  feed_mm_min=1800, plunge_feed_mm_min=600, axial_engagement_mm=3.0,
                                  radial_engagement_mm=2.4))
    holder = lib.assemblies_for_tool(lib.search("6 mm flat end mill")[0].id)[0].holder_id
    lib.add_assembly(ToolAssembly("T99 bull nose", tool.id, holder, stickout=35.0,
                                  output={"tool_number": 99, "manual_tool_change": True}))
    return lib


class TestNewStrategiesSynthetic(unittest.TestCase):
    def tearDown(self):
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)

    def _case(self, shape, kind, tool_type, may_be_empty=False):
        lib = library()
        proj = Project.create("T1", lib)
        obj = proj.doc.addObject("Part::Feature", "Part")
        obj.Shape = shape
        proj.doc.recompute()
        proj.create_job([obj], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        fitting = [a for a in lib.assemblies.values()
                   if lib.tool(a.tool_id).tool_type == tool_type and opsmod.tool_fits(kind, lib.tool(a.tool_id))]
        fitting.sort(key=lambda a: a.output.tool_number)
        asm = fitting[0]
        tool = lib.tool(asm.tool_id)
        preset = tool.presets[0]
        op, _rec = proj.add_operation(kind, kind, asm.id, preset.id, base=[(obj, [])],
                                      params=default_params(kind, tool, preset.resolve(tool)))
        results = {r["name"]: r for r in proj.compute()}
        if may_be_empty and results[kind]["commands"] <= 5:
            return op, None  # rien d'atteignable : l'interface le dit (« aucun parcours »), comme la 0.1.6
        self.assertTrue(results[kind]["valid"] and results[kind]["commands"] > 5, results[kind])
        report = proj.material_check()
        label = "%s %s" % (kind, tool_type)
        self.assertLessEqual(report["gouge_max"] or 0.0, 0.05, (label, report["gouge_at"]))
        self.assertEqual(report["rapid_hits"], 0, (label, report["rapid_hit_at"]))
        self.assertNotIn("rapid", [e[0] for e in report["collisions"]["events"]], label)
        self.assertGreater(report["removed_volume"], 0.0, label)
        return op, report

    def _all(self, shape, may_be_empty=False):
        for kind, tool_type in (("contour2027", "endmill"), ("stockrough", "endmill"),
                                ("stockrough", "bullnose"), ("stockrough", "ballend")):
            with self.subTest(kind=kind, tool=tool_type):
                self._case(shape(), kind, tool_type, may_be_empty)
                self.tearDown()

    def test_islands(self):
        self._all(islands)

    def test_narrow_slot(self):
        self._all(slot)

    def test_thin_wall(self):
        self._all(wall)

    def test_part_smaller_than_tool(self):
        # fraise de 6 mm autour d'un cylindre de 2 mm dans un brut de 6 x 6 : plate et torique n'atteignent rien
        self._all(tiny, may_be_empty=True)


if __name__ == "__main__":
    unittest.main()
