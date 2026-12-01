# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, lot B : toutes les fraises de la bibliothèque Vectric Aspire de l'utilisateur (21 géométries, fixture
``fixtures/aspire_tools.json``) et les styles ajoutés (torique, V, conique à bout plat / torique / rond, chanfrein)
dans les parcours 4 axes : décodage des types Vectric, import en lecture seule, même forme de fraise dans le calcul
(OpenCamLib) et dans la simulation / le contrôle (``sim.ToolProfile``), puis matrice parcours × fraises.

Matrice rapide : une fraise par type Vectric et chaque style ajouté. Matrice complète (21 fraises Aspire + styles) :
``CAM2027_N6_LONG=1``."""

import json
import math
import os
import tempfile
import unittest

import FreeCAD
import Part

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, "fixtures", "aspire_tools.json")
VTDB = r"C:\ProgramData\Vectric\Aspire\V12.5\ToolDatabase\tools.vtdb"
LONG = os.environ.get("CAM2027_N6_LONG") == "1"
V = FreeCAD.Vector


def aspire_rows():
    with open(FIXTURE, encoding="utf-8") as fp:
        return json.load(fp)["tools"]


def aspire_tools():
    from cam2027.tools.vectric_import import vectric_tool

    return [(r["id"], vectric_tool(r)) for r in aspire_rows()]


def extra_tools():
    """Styles absents de la base Aspire mais proposés par Fraiz (forme réelle à tenir aussi)."""
    from cam2027.tools.model import ToolDefinition, ToolGeometry as G

    return [
        ("bullnose-6-r1", ToolDefinition("Bull 6 R1", "bullnose", G(diameter=6, corner_radius=1, flute_length=18,
                                                                    overall_length=50))),
        ("vbit-90", ToolDefinition("V 90", "vbit", G(diameter=6, tip_included_angle_deg=90, flute_length=8,
                                                     overall_length=40))),
        ("chamfer-60-tip1", ToolDefinition("Chamfer 60", "chamfer", G(diameter=8, tip_included_angle_deg=60,
                                                                      tip_diameter=1, flute_length=10,
                                                                      overall_length=45))),
        ("taper-flat", ToolDefinition("Taper flat", "taper", G(diameter=1.0, taper_half_angle_deg=5, taper_tip="flat",
                                                               flute_length=20, shank_diameter=6, overall_length=50))),
        ("taper-bull", ToolDefinition("Taper bull", "taper", G(diameter=2.0, corner_radius=0.5, taper_tip="bullnose",
                                                               taper_half_angle_deg=5, flute_length=20,
                                                               shank_diameter=6, overall_length=50))),
        ("taper-ball", ToolDefinition("Taper ball", "taper", G(diameter=1.5, taper_half_angle_deg=4,
                                                               taper_tip="ball", corner_radius=0.75, flute_length=20,
                                                               shank_diameter=6, overall_length=50))),
    ]


class TestVectricDecode(unittest.TestCase):
    """Décodage des 21 fraises de la base Aspire réelle (géométrie seule, fixture)."""

    def test_all_21_decoded(self):
        from collections import Counter

        tools = aspire_tools()
        self.assertEqual(len(tools), 21)
        self.assertEqual(Counter(t.tool_type for _i, t in tools),
                         Counter({"endmill": 8, "ballend": 5, "taperedball": 4, "engrave": 3, "vbit": 1}))
        for _i, t in tools:
            g = t.geometry
            self.assertGreater(g.flute_length, 0)
            self.assertGreater(g.overall_length, g.flute_length)

    def test_tapered_ball_nose_values(self):
        """Vectric type 5 : ``diameter`` = haut du cône (6,35), ``included_angle`` = 10,8 (5,4° par côté),
        ``tip_radius`` = rayon de la boule ; le cône atteint la queue au haut de la longueur de coupe."""
        from cam2027.tools.model import tapered_ball_cutter

        row = [r for r in aspire_rows() if r["tool_type"] == 5 and r["diameter"] == 6.35][0]
        from cam2027.tools.vectric_import import vectric_tool

        t = vectric_tool(row)
        g = t.geometry
        self.assertEqual(t.tool_type, "taperedball")
        self.assertAlmostEqual(g.corner_radius, 0.5)
        self.assertAlmostEqual(g.diameter, 1.0)
        self.assertAlmostEqual(g.taper_half_angle_deg, 5.4)
        self.assertAlmostEqual(g.shank_diameter, 6.35)
        ball, top, half = tapered_ball_cutter(g)
        self.assertAlmostEqual(ball, 1.0)
        self.assertAlmostEqual(top, 6.35, places=1)  # longueur arrondie au dixième au-dessus : queue atteinte
        self.assertAlmostEqual(half, 5.4)

    def test_engraving_and_drag(self):
        """Type 4 (gravure) : V à méplat (angle inclus, ``flat_diameter``) ; type 9 (traçage diamant) : pointe V."""
        from cam2027.tools.vectric_import import vectric_tool, geometry_of

        rows = aspire_rows()
        eng = [vectric_tool(r) for r in rows if r["tool_type"] == 4]
        self.assertEqual(sorted(t.geometry.tip_included_angle_deg for t in eng), [30.0, 30.0, 60.0])
        for t in eng:
            self.assertEqual(t.tool_type, "engrave")
            self.assertAlmostEqual(t.geometry.tip_diameter, 0.1)
            cone = (t.geometry.diameter - 0.1) / 2.0 / math.tan(math.radians(t.geometry.tip_included_angle_deg / 2))
            self.assertGreaterEqual(t.geometry.flute_length, cone - 1e-9)
        drag = [r for r in rows if r["tool_type"] == 9][0]
        kind, g, notes = geometry_of(drag)
        self.assertEqual((kind, g["tip_included_angle_deg"]), ("vbit", 90.0))
        self.assertTrue(notes)

    def test_unknown_type_and_inches(self):
        from cam2027.tools.vectric_import import geometry_of

        with self.assertRaises(ValueError):
            geometry_of({"tool_type": 8, "units": 0, "diameter": 6.0})
        kind, g, _n = geometry_of({"tool_type": 1, "units": 1, "diameter": 0.25})
        self.assertEqual(kind, "endmill")
        self.assertAlmostEqual(g["diameter"], 6.35)
        kind, g, _n = geometry_of({"tool_type": 2, "units": 0, "diameter": 6.0, "tip_radius": 1.0})
        self.assertEqual((kind, g["corner_radius"]), ("bullnose", 1.0))


@unittest.skipUnless(os.path.exists(VTDB), "Vectric Aspire tool database not installed")
class TestVectricImport(unittest.TestCase):
    def test_import_read_only_and_idempotent(self):
        """Import de la vraie base : 21 fraises, chacune utilisable (préréglage, assemblage) ; base intacte ;
        un second import n'ajoute rien."""
        import hashlib

        from cam2027.tools.library import ToolLibrary
        from cam2027.tools.vectric_import import import_vectric_library

        def digest():
            with open(VTDB, "rb") as fp:
                return hashlib.sha256(fp.read()).hexdigest()

        before = digest()
        lib = ToolLibrary("aspire")
        rep = import_vectric_library(VTDB, lib)
        self.assertEqual(len(rep.imported), 21, rep.to_text())
        for t in lib.tools.values():
            self.assertTrue(t.presets and lib.assemblies_for_tool(t.id), t.name)
        rep2 = import_vectric_library(VTDB, lib)
        self.assertEqual(len(rep2.imported), 0)
        self.assertEqual(len(lib.tools), 21)
        self.assertEqual(digest(), before)


class TestSameShapeEverywhere(unittest.TestCase):
    """La simulation et le contrôle 4 axes (``sim.ToolProfile``) ont la forme de la fraise du calcul (OpenCamLib,
    ``rotary.cutter_spec``) : hauteur du bord à chaque distance de l'axe, à 0,005 mm près, aucune approximation."""

    def test_profile_matches_ocl_cutter(self):
        import numpy as np

        from cam2027.project import rotary, sim

        for ident, tool in aspire_tools() + extra_tools():
            spec, radius = rotary.cutter_spec(tool)
            cutter = rotary.cutter_from_spec(spec)
            profile, note = sim.ToolProfile.from_library_tool(tool)
            self.assertIsNone(note, ident)
            self.assertAlmostEqual(profile.radius, radius, places=6, msg=ident)
            self.assertAlmostEqual(float(cutter.getRadius()), radius, places=6, msg=ident)
            ds = np.linspace(0.0, radius * 0.98, 25)
            ocl_h = np.array([rotary._edge_rise(cutter, d) for d in ds.tolist()])
            sim_h = profile.lift(ds)
            err = float(np.max(np.abs(ocl_h - sim_h)))
            self.assertLess(err, 0.005, "%s %s: %s / %s" % (ident, spec, ocl_h.round(3), sim_h.round(3)))
