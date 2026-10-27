# SPDX-License-Identifier: LGPL-2.1-or-later
"""Jour 5, flux D3 : ébauche sur brut (``stockrough``) avec fraises torique et boule, reprise des marches.

Pièces synthétiques : pente à 30° entre deux plats, hémisphère sur une base. Fait = aucune entaille, surépaisseur
tenue partout (le profil réel de la fraise borne la descente), marche résiduelle au-dessus de la surface
atteignable <= consigne avec la reprise des marches ; fraise plate : plancher identique au disque d'avant."""

import math
import unittest

import FreeCAD
import Part

from cam2027.project.project import Project
from cam2027.project import operations as opsmod, sim, stockrough
from cam2027.tools.library import starter_library
from cam2027.tools.model import ToolDefinition, ToolAssembly, CuttingPreset
from cam2027.gui.commands import default_params

V = FreeCAD.Vector
SLOPE = 30.0
LEAVE = 0.3
MAX_STEP = 0.5


def slope_part():
    """Plat bas (z = 2) sur x 0..10, pente à 30° sur x 10..45, plat haut sur x 45..60 ; 40 mm en Y."""
    rise = 35.0 * math.tan(math.radians(SLOPE))
    pts = [V(0, 0, 0), V(60, 0, 0), V(60, 0, 2 + rise), V(45, 0, 2 + rise), V(10, 0, 2), V(0, 0, 2), V(0, 0, 0)]
    return Part.Face(Part.makePolygon(pts)).extrude(V(0, 40, 0))


def hemisphere_part():
    """Base 60 x 60 x 5 et demi-sphère de rayon 20 posée au centre."""
    base = Part.makeBox(60, 60, 5)
    dome = Part.makeSphere(20, V(30, 30, 5)).common(Part.makeBox(60, 60, 25, V(0, 0, 5)))
    return base.fuse(dome).removeSplitter()


def add_bullnose(lib):
    tool = lib.add_tool(ToolDefinition("6 mm bull nose R1.5 2F", "bullnose",
                                       dict(diameter=6, shank_diameter=6, overall_length=50, flute_length=15,
                                            corner_radius=1.5), flute_count=2))
    tool.add_preset(CuttingPreset("Wood roughing", usage="roughing", material="wood", spindle_rpm=18000,
                                  feed_mm_min=1800, plunge_feed_mm_min=600, axial_engagement_mm=3.0,
                                  radial_engagement_mm=2.4))
    holder = lib.assemblies_for_tool(lib.search("6 mm flat end mill")[0].id)[0].holder_id
    lib.add_assembly(ToolAssembly("T99 bull nose", tool.id, holder, stickout=35.0,
                                  output={"tool_number": 99, "manual_tool_change": True}))
    return tool


class _Base(unittest.TestCase):
    shape = None

    def setUp(self):
        self.lib = starter_library()
        add_bullnose(self.lib)
        self.proj = Project.create("D3", self.lib)
        obj = self.proj.doc.addObject("Part::Feature", "Part")
        obj.Shape = self.shape()
        self.proj.doc.recompute()
        self.part = obj.Shape
        self.proj.create_job([obj], stock={"kind": "box_margins", "xy": 3.0, "z_top": 1.0, "z_bottom": 0.0})

    def tearDown(self):
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)

    def _rough(self, tool_text, ttype, leave=LEAVE, **extra):
        tool = [t for t in self.lib.search(tool_text) if t.tool_type == ttype][0]
        self.assertTrue(opsmod.tool_fits("stockrough", tool), ttype)
        asm = self.lib.assemblies_for_tool(tool.id)[0]
        preset = tool.presets[0]
        params = default_params("stockrough", tool, preset.resolve(tool))
        params["StockToLeave"] = leave
        params["StepDown"] = 3.0
        params.update(extra)
        op, _rec = self.proj.add_operation("stockrough", "Rough", asm.id, preset.id, params=params)
        results = {r["name"]: r for r in self.proj.compute()}
        self.assertTrue(results["Rough"]["valid"] and results["Rough"]["commands"] > 50, results["Rough"])
        if ttype != "endmill":  # profil réel de la fraise dans le plancher
            self.assertIn("%s profile" % profile_of(tool).kind, op.Report)
        report = self.proj.material_check()
        self.assertEqual(report["gouge_cells"], 0, report["gouge_at"])
        return op, profile_of(tool)

    def _left(self):
        """(dessus du brut, dessus de la pièce) sur la grille du dernier contrôle matière."""
        zmap = self.proj.last_zmap
        return zmap, zmap.top, sim.model_heights(zmap, [self.part])

    def _residual(self, profile, leave, box):
        """Marche la plus haute au-dessus de la surface atteignable, dans ``box`` (x0, x1, y0, y1)."""
        np = sim._np()
        zmap, top, part = self._left()
        target = np.where(np.isfinite(part), part + leave, -1e9)
        floor = stockrough.tip_floor(target, profile, zmap.res, 0.75)
        reach = stockrough.reach_surface(floor, profile, zmap.res)
        X, Y = np.meshgrid(zmap.xs, zmap.ys, indexing="ij")
        inside = (X > box[0]) & (X < box[1]) & (Y > box[2]) & (Y < box[3])
        return float((top - reach)[inside].max())

    def _min_left(self):
        np = sim._np()
        _zmap, top, part = self._left()
        ok = np.isfinite(part)
        return float((top - part)[ok].min())


def profile_of(tool):
    return sim.ToolProfile.from_library_tool(tool)[0]


class TestFloorProfile(unittest.TestCase):
    """Plancher de la pointe : fraise plate identique au disque d'avant, torique et boule plus bas sur une pente."""

    def test_flat_is_disc(self):
        np = sim._np()
        rng = np.random.default_rng(3)
        target = rng.uniform(0, 10, (60, 50))
        flat = sim.ToolProfile("flat", 6.0)
        self.assertTrue(np.array_equal(stockrough.tip_floor(target, flat, 0.5, 0.75), sim.disc_max(target, 6.75)))
        bull0 = sim.ToolProfile("bull", 6.0, corner_radius=0.0)
        self.assertTrue(np.array_equal(stockrough.tip_floor(target, bull0, 0.5, 0.75), sim.disc_max(target, 6.75)))

    def test_profiles_reach_lower_on_slope(self):
        np = sim._np()
        res = 0.5
        xs = np.arange(80) * res
        target = np.repeat((xs * math.tan(math.radians(SLOPE)))[:, None], 20, axis=1)
        floors = {k: stockrough.tip_floor(target, p, res, 0.75)[40, 10] for k, p in (
            ("flat", sim.ToolProfile("flat", 6.0)), ("bull", sim.ToolProfile("bull", 6.0, corner_radius=1.5)),
            ("ball", sim.ToolProfile("ball", 6.0)))}
        self.assertGreater(floors["flat"], floors["bull"])
        self.assertGreater(floors["bull"], floors["ball"])
        self.assertGreaterEqual(floors["ball"], target[40, 10])  # jamais sous la pente au droit de la pointe


class TestSlope(_Base):
    shape = staticmethod(slope_part)

    def test_ball_no_gouge(self):
        self._rough("6 mm ball end mill", "ballend")
        self.assertGreaterEqual(self._min_left(), LEAVE - 0.05)

    def test_bull_no_gouge(self):
        self._rough("6 mm bull nose", "bullnose")
        self.assertGreaterEqual(self._min_left(), LEAVE - 0.05)

    def test_step_rest_on_slope(self):
        box = (12, 43, 6, 34)  # pente, loin des bords
        _op, profile = self._rough("6 mm bull nose", "bullnose")
        without = self._residual(profile, LEAVE, box)
        self.assertGreater(without, MAX_STEP + 0.3)  # les marches du pas axial de 3 mm
        self.setUp()
        op, profile = self._rough("6 mm bull nose", "bullnose", StepRest=True, MaxStepHeight=MAX_STEP)
        self.assertIn("step level(s)", op.Report)
        self.assertLessEqual(self._residual(profile, LEAVE, box), MAX_STEP + 0.02, op.Report)
        self.assertGreaterEqual(self._min_left(), LEAVE - 0.05)


class TestHemisphere(_Base):
    shape = staticmethod(hemisphere_part)

    def test_ball_step_rest_on_dome(self):
        box = (12, 48, 12, 48)
        op, profile = self._rough("6 mm ball end mill", "ballend", StepRest=True, MaxStepHeight=MAX_STEP)
        self.assertIn("step level(s)", op.Report)
        self.assertLessEqual(self._residual(profile, LEAVE, box), MAX_STEP + 0.02, op.Report)
        self.assertGreaterEqual(self._min_left(), LEAVE - 0.05)

    def test_flat_unchanged_without_step_rest(self):
        """Fraise plate, sans reprise : rien de nouveau dans le rapport, aucune entaille."""
        op, _profile = self._rough("6 mm flat end mill", "endmill")
        self.assertNotIn("step level", op.Report)
        self.assertGreaterEqual(self._min_left(), LEAVE - 0.05)


if __name__ == "__main__":
    unittest.main()
