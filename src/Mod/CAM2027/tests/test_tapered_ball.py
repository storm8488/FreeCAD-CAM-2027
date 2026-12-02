# SPDX-License-Identifier: LGPL-2.1-or-later
"""Fraise conique à bout hémisphérique (« taperedball ») : boule tangente au cône dans OpenCamLib
(``BallConeCutter``) pour la finition 3D et la finition 3D rotative, profil de simulation, ToolBit FreeCAD
(angle inclus) ; la boule seule laissait le cône entailler les parois raides."""

import os
import tempfile
import types
import unittest

import FreeCAD

from tests.test_nuit5_c4 import _app, rotary_machine

#: R0,5 - 5,4° - queue 6,35 (base Vectric de l'utilisateur) : le cône atteint 6,35 à 28,775 mm de la pointe
GEOM = dict(diameter=1.0, corner_radius=0.5, taper_half_angle_deg=5.4, shank_diameter=6.35, overall_length=75.0,
            flute_length=28.8)


def _tool():
    from cam2027.tools.model import ToolDefinition

    return ToolDefinition("Tapered R0.5", "taperedball", dict(GEOM), flute_count=2)


def _round_project(name):
    import Part
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    step = os.path.join(tempfile.mkdtemp(prefix="cam2027-tb-"), "r.step")
    Part.makeCylinder(15.0, 60, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0)).exportStep(step)
    lib = starter_library()
    tool = lib.add_tool(_tool())
    lib.ensure_usable(tool.id)
    proj = Project.create(name, lib, rotary_machine())
    part = proj.import_model(step, label="R").objects[0]
    proj.create_job([part], stock={"kind": "cylinder_x", "radius": 20.0, "length": 64.0, "x_start": -2.0,
                                   "center": (0.0, 0.0)})
    return proj, proj.library.tool(tool.id)


class TestTaperedBallCutter(unittest.TestCase):
    def test_dimensions(self):
        """Boule de 1 mm, cône jusqu'au diamètre de queue (6,35 : la longueur de coupe le dépasse à peine)."""
        from cam2027.tools.model import tapered_ball_cutter

        ball, top, half = tapered_ball_cutter(_tool().geometry)
        self.assertAlmostEqual(ball, 1.0)
        self.assertAlmostEqual(top, 6.35)
        self.assertAlmostEqual(half, 5.4)

    def test_simulation_profile_is_the_opencamlib_cutter(self):
        """Profil de simulation : celui d'OpenCamLib (bord de la boule puis du cône), pas une fraise plate."""
        import numpy as np
        from cam2027.project import rotary, sim

        tool = _tool()
        profile, note = sim.ToolProfile.from_library_tool(tool)
        self.assertIsNone(note)
        self.assertAlmostEqual(profile.radius, 6.35 / 2.0)
        spec, radius = rotary.cutter_spec(tool)
        self.assertEqual(spec[0], "ballcone")
        self.assertAlmostEqual(radius, 6.35 / 2.0)
        cutter = rotary.cutter_from_spec(spec)
        for d in (0.0, 0.2, 0.45, 0.6, 1.0, 2.0, 3.0):
            self.assertAlmostEqual(float(profile.lift(np.array([d]))[0]), rotary._edge_rise(cutter, d), places=3,
                                   msg=d)

    def test_rotary_finishing_with_tapered_ball(self):
        """Finition 3D rotative : opération créée, pointe sur le cylindre de la pièce (R 15, brut R 20 : -5)."""
        import numpy as np
        from cam2027.project import rotary

        proj, tool = _round_project("Rotary tapered ball")
        self.addCleanup(proj.close)
        asm = proj.library.assemblies_for_tool(tool.id)[0]
        op, rec = rotary.add_operation(proj, "rotary3d", "Tapered finishing", asm.id, tool.presets[0].id,
                                       params={"stepover": 2.0, "sample": 1.0})
        _l, moves = rotary.generate(proj, op)
        cuts = np.array([(m[1], m[3]) for m in moves if m[0] == "cut"])
        self.assertGreater(len(cuts), 100)
        self.assertGreater(cuts[:, 1].min(), -5.0 - 1e-3)
        mid = cuts[(cuts[:, 0] > 10.0) & (cuts[:, 0] < 50.0)]
        self.assertTrue(np.allclose(mid[:, 1], -5.0, atol=0.02), (mid[:, 1].min(), mid[:, 1].max()))

    def test_rotary_heights_keep_edge_behind_lower_facet_contact(self):
        """Fraise composée (boule-cône) : OpenCamLib (``dropCutter``) ne regarde plus les sommets ni les arêtes d'une
        facette dès que son plan relève la fraise ; ici le bord du cône se pose sur la facette (-0,036) mais
        l'arête au bout ouvert de la pièce (x = 60) touche le cône bien plus haut (0,783) : la pointe restait à
        0,133 (sommet d'une voisine) et le cône entaillait l'arête de 0,65 mm (pièce bosselée, bout ouvert)."""
        import math

        import numpy as np
        from cam2027.project import rotary

        cutter = rotary.cutter_from_spec(("ballcone", 0.5, 3.175, math.radians(5.4)))
        pts = [(59.49579831932773, -0.3710533851715452, 14.634351281637903),
               (60.0, -0.4070047868907971, 14.168319110659876), (60.0, 0.5179299928626593, 14.337861015756205),
               (59.49579831932773, -1.2956578917661794, 14.430724126031395),
               (59.49579831932773, -0.3710533851715452, 14.634351281637903),
               (60.0, -0.4070047868907971, 14.168319110659876)]
        v = np.array(pts, dtype=float)
        m = rotary.RotaryModel.__new__(rotary.RotaryModel)
        m.v, m.f = v, np.arange(len(v), dtype=np.int64).reshape(-1, 3)
        m.y, m.z = v[:, 1], v[:, 2]
        m.r = np.hypot(m.y, m.z)
        # arête x = 60 sous le cône (distance 1,5, rayon de contact 1,5 entre le raccord et le haut du cône) :
        # contact donné par OpenCamLib lui-même dès que la fraise part au-dessus du contact de la facette
        z = m.heights(0.0, np.array([61.5]), cutter, 3.175 / 2.0 + 0.5)
        self.assertAlmostEqual(float(z[0]), 0.7831449985363896, delta=1e-6)

    def test_surface_scan_keeps_edge_behind_lower_facet_contact(self):
        """Même défaut en finition 3D (``Path.Op.Surface``, ``PathDropCutter`` d'OpenCamLib) : sur les mêmes
        facettes posées à plat, la passe en Y à x = 61,5 doit porter la pointe à la hauteur de l'arête x = 60 (celle
        de la finition 3D rotative à l'angle 0), pas 0,65 mm plus bas dans l'arête."""
        import math

        import numpy as np
        import Path.Op.Surface as surface
        from cam2027.project import operations, rotary
        from cam2027.project.scallop_drop import ocl_module

        operations.patch_surface_tapered_ball()
        ocl = ocl_module()
        cutter = rotary.cutter_from_spec(("ballcone", 0.5, 3.175, math.radians(5.4)))
        pts = [(59.49579831932773, -0.3710533851715452, 14.634351281637903),
               (60.0, -0.4070047868907971, 14.168319110659876), (60.0, 0.5179299928626593, 14.337861015756205),
               (59.49579831932773, -1.2956578917661794, 14.430724126031395)]
        stl = ocl.STLSurf()
        for a, b, c in ((0, 1, 2), (3, 0, 1)):
            stl.addTriangle(ocl.Triangle(ocl.Point(*pts[a]), ocl.Point(*pts[b]), ocl.Point(*pts[c])))
        # hauteur de référence : finition 3D rotative (déjà corrigée) à l'angle 0, même repère
        v = np.array([pts[i] for i in (0, 1, 2, 3, 0, 1)], dtype=float)
        m = rotary.RotaryModel.__new__(rotary.RotaryModel)
        m.v, m.f = v, np.arange(len(v), dtype=np.int64).reshape(-1, 3)
        m.y, m.z = v[:, 1], v[:, 2]
        m.r = np.hypot(m.y, m.z)
        ref = float(m._drop(0.0, np.array([61.5]), cutter, 3.175 / 2.0 + 0.5)[0])

        cls = surface.ObjectSurface
        op = cls.__new__(cls)
        obj = types.SimpleNamespace(CutPattern="Line")
        support = surface.PathSurfaceSupport
        lines = support.pathGeomToLinesPointSet
        support.pathGeomToLinesPointSet = lambda *a: [[((61.5, 0.0), (61.5, 0.5))]]
        try:
            pdc = op._planarGetPDC(stl, -50.0, 0.1, cutter)  # profondeur finale sous le contact de la facette
            scans = op._planarPerformOclScan(obj, pdc, None)
        finally:
            support.pathGeomToLinesPointSet = lines
        first = scans[0][0][0]  # départ de la passe : y = 0
        self.assertAlmostEqual(first.y, 0.0, delta=1e-9)
        self.assertAlmostEqual(first.z, ref, delta=1e-6, msg=(first.z, ref))

    def test_rotary_dialog_offers_it_for_finishing_only(self):
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        from cam2027.gui.rotarydlg import RotaryDialog

        proj, tool = _round_project("Rotary dialog tapered")
        self.addCleanup(proj.close)
        dlg = RotaryDialog(proj, None)
        self.addCleanup(dlg.deleteLater)
        # nuit 6 : acceptée aussi en contour / poche enroulés, décalée de sa demi-largeur réelle à la profondeur
        self.assertTrue(dlg.asm.fits(tool))
        dlg.kind.setCurrentIndex(dlg.kind.findData("rotary3d"))
        self.assertTrue(dlg.asm.fits(tool))
        import Part

        from cam2027.project import rotary, wrap
        from tests.test_n6_tools4 import wrap_clearance

        depth = -3.0  # sous la boule (0,5 mm) : le cône coupe, plus large que la boule
        drw = proj.doc.addObject("Part::Feature", "Drw")
        drw.Shape = Part.makePolygon([FreeCAD.Vector(10, 10, 0), FreeCAD.Vector(30, 10, 0),
                                      FreeCAD.Vector(30, 30, 0), FreeCAD.Vector(10, 30, 0),
                                      FreeCAD.Vector(10, 10, 0)])
        proj.doc.recompute()
        asm = proj.library.assemblies_for_tool(tool.id)[0].id
        reach = wrap.engrave_reach(tool, depth)
        self.assertGreater(reach, 0.5 + 0.1)  # plus que la boule seule
        self.assertAlmostEqual(rotary._edge_rise(rotary.make_cutter(tool)[0], reach * 0.999), -depth, delta=0.01)
        for kind, want_inside in (("wrap_contour", False), ("wrap_pocket", True)):
            op, _rec = rotary.add_operation(proj, kind, kind, asm, tool.presets[0].id, base=[(drw, [])],
                                            params={"depth": depth, "step_down": 1.0})
            _l, moves = rotary.generate(proj, op)
            inside, dist = wrap_clearance(moves, (10.0, 10.0, 30.0, 30.0), 20.0, depth)
            self.assertTrue(len(dist), kind)
            self.assertTrue((inside == want_inside).all(), kind)
            self.assertGreaterEqual(float(dist.min()), reach - 0.02, kind)

    def test_toolbit_and_3d_finishing_cutter(self):
        """ToolBit FreeCAD : angle inclus (2 x 5,4°) et diamètre en haut du cône ; la finition 3D (OCL_Tool de
        FreeCAD) en fait une boule tangente au cône dont le diamètre annoncé reste celui de la boule (pas en % de
        celui-ci) : à 0,6 mm d'une paroi de 10 mm, la boule seule restait en bas (entaille de 8,5 mm)."""
        from cam2027 import compat
        from cam2027.project import operations
        from cam2027.project.scallop import ocl_module
        from cam2027.tools import bridge

        if compat.tool_api() == "legacy":
            self.skipTest("FreeCAD 1.0: no tapered ball nose shape")
        doc = FreeCAD.newDocument("TaperedBit")
        self.addCleanup(FreeCAD.closeDocument, doc.Name)
        bit, _warnings = bridge.create_toolbit(doc, _tool())
        self.assertAlmostEqual(float(bit.TaperAngle.getValueAs("deg")), 10.8, places=3)
        self.assertAlmostEqual(float(bit.TaperDiameter.getValueAs("mm")), 6.35, places=3)
        self.assertAlmostEqual(float(bit.Diameter.getValueAs("mm")), 1.0, places=3)
        operations.strategy_module("surface3d")
        import Path.Op.SurfaceSupport as support

        ocl = ocl_module()
        obj = types.SimpleNamespace(ToolController=types.SimpleNamespace(Tool=bit))
        cutter = support.OCL_Tool(ocl, obj).getOclTool()
        self.assertIsInstance(cutter, ocl.BallConeCutter)
        self.assertAlmostEqual(cutter.getDiameter(), 1.0)
        self.assertAlmostEqual(cutter.getRadius(), 6.35 / 2.0)
        stl = ocl.STLSurf()
        for y0, y1, z in ((-20.0, 0.0, 0.0), (0.0, 20.0, 10.0)):
            stl.addTriangle(ocl.Triangle(ocl.Point(-20, y0, z), ocl.Point(20, y0, z), ocl.Point(20, y1, z)))
            stl.addTriangle(ocl.Triangle(ocl.Point(-20, y0, z), ocl.Point(20, y1, z), ocl.Point(-20, y1, z)))
        bdc = ocl.BatchDropCutter()
        bdc.setSTL(stl)
        bdc.setCutter(cutter)
        bdc.appendPoint(ocl.CLPoint(0.0, -0.6, -100.0))
        bdc.run()
        self.assertGreater(bdc.getCLPoints()[0].z, 8.0)  # le cône touche le haut de la paroi

    def test_3d_finishing_rides_the_wall_top(self):
        """Finition 3D (passes en X) sur une plaque avec un bloc de 10 mm (X 15 à 25) : la pointe quitte la plaque
        à 1,4 mm du bloc (le cône touche son arête) et passe à 14,5 mm de haut à 0,5 mm ; la boule seule restait
        sur la plaque jusqu'à 0,5 mm du bloc (entaille de 9,5 mm)."""
        import Part
        from cam2027 import compat
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        if compat.tool_api() == "legacy":
            self.skipTest("FreeCAD 1.0: no tapered ball nose shape")
        step = os.path.join(tempfile.mkdtemp(prefix="cam2027-tb3-"), "block.step")
        Part.makeBox(40, 30, 5).fuse(Part.makeBox(10, 30, 10, FreeCAD.Vector(15, 0, 5))).removeSplitter() \
            .exportStep(step)
        lib = starter_library()
        tool = lib.add_tool(_tool())
        lib.ensure_usable(tool.id)
        proj = Project.create("Tapered 3D", lib)
        self.addCleanup(proj.close)
        part = proj.import_model(step, label="Block").objects[0]
        proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0})
        tool = proj.library.tool(tool.id)
        op, _rec = proj.add_operation("surface3d", "Tapered finishing", proj.library.assemblies_for_tool(tool.id)[0].id,
                                      tool.presets[0].id, base=[(proj.job.Model.Group[0], [])],
                                      params={"CutPattern": "Line", "StepOver": 100, "SampleInterval": 0.1,
                                              "BoundBox": "BaseBoundBox", "FinalDepth": 5.0})
        proj.compute()
        cuts = [(c.Parameters["X"], c.Parameters["Z"]) for c in op.Path.Commands
                if c.Name == "G1" and "X" in c.Parameters and "Z" in c.Parameters
                and 2.0 < c.Parameters.get("Y", 0.0) < 28.0 and c.Parameters["X"] < 15.0]
        self.assertTrue(cuts, "no cut before the block")
        self.assertLess(max(x for x, z in cuts if z < 5.5), 13.7)  # plaque quittée à X 13,6 (1,4 mm du bloc)
        self.assertGreater(min(z for x, z in cuts if x > 14.45), 14.4)


if __name__ == "__main__":
    unittest.main()
