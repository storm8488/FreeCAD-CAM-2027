# SPDX-License-Identifier: LGPL-2.1-or-later
"""[D1] Contour CAM2027 (``contour2027``) : carré, cercle, forme en L avec coin intérieur. Écart au contour,
attaches à la bonne hauteur, aucune plongée verticale dans la matière, arcs G2 / G3, sens avalant, contrôle
matière sans entaille."""

import math
import unittest

import FreeCAD
import Part

from cam2027.project import families
from cam2027.project.operations import STRATEGIES, TOOLS_FOR
from cam2027.project.paramspec import unknown_params
from cam2027.project.project import Project
from cam2027.tools.library import starter_library
from cam2027.gui.commands import default_params

V = FreeCAD.Vector
TOP = 10.0


def samples(op, step=0.1):
    """Points (x, y, z) le long des mouvements de coupe (G1 / G2 / G3), arcs suivis exactement ; avec le
    genre de mouvement et un drapeau « descente verticale »."""
    out, pos = [], {}
    for c in op.Path.Commands:
        p = c.Parameters
        if c.Name in ("G0", "G00"):
            pos.update({k: v for k, v in p.items() if k in "XYZ"})
            continue
        if c.Name not in ("G1", "G2", "G3") or len(pos) < 3:
            pos.update({k: v for k, v in p.items() if k in "XYZ"})
            continue
        a = (pos["X"], pos["Y"], pos["Z"])
        b = (p.get("X", a[0]), p.get("Y", a[1]), p.get("Z", a[2]))
        if c.Name == "G1":
            n = max(1, int(math.dist(a[:2], b[:2]) / step))
            vertical = math.dist(a[:2], b[:2]) < 1e-7 and b[2] < a[2] - 1e-7
            out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n, a[2] + (b[2] - a[2]) * k / n, c.Name, vertical)
                    for k in range(1, n + 1)]
        else:
            cx, cy = a[0] + p.get("I", 0.0), a[1] + p.get("J", 0.0)
            r = math.hypot(a[0] - cx, a[1] - cy)
            a0 = math.atan2(a[1] - cy, a[0] - cx)
            a1 = math.atan2(b[1] - cy, b[0] - cx)
            sweep = (a1 - a0) % (2 * math.pi) if c.Name == "G3" else -((a0 - a1) % (2 * math.pi))
            if abs(sweep) < 1e-9:
                sweep = 2 * math.pi if c.Name == "G3" else -2 * math.pi
            assert abs(math.hypot(b[0] - cx, b[1] - cy) - r) < 1e-4, (a, b, cx, cy)
            n = max(2, int(abs(sweep) * r / step))
            out += [(cx + r * math.cos(a0 + sweep * k / n), cy + r * math.sin(a0 + sweep * k / n),
                     a[2] + (b[2] - a[2]) * k / n, c.Name, False) for k in range(1, n + 1)]
        pos.update({"X": b[0], "Y": b[1], "Z": b[2]})
    return out


def square(x0, y0, s, z):
    return Part.Face(Part.makePolygon([V(x0, y0, z), V(x0 + s, y0, z), V(x0 + s, y0 + s, z), V(x0, y0 + s, z), V(x0, y0, z)]))


def l_shape(z):
    pts = [(10, 10), (60, 10), (60, 30), (30, 30), (30, 50), (10, 50)]
    return Part.Face(Part.makePolygon([V(x, y, z) for x, y in pts] + [V(10, 10, z)]))


class TestContour2027(unittest.TestCase):
    def setUp(self):
        self.lib = starter_library()
        self.proj = Project.create("Contour2027", self.lib)
        tool = [t for t in self.lib.search("3 mm flat end mill") if t.tool_type == "endmill"][0]
        self.tool = tool
        self.r = tool.geometry.diameter / 2.0
        self.asm = self.lib.assemblies_for_tool(tool.id)[0]
        self.preset = tool.presets[0]

    def tearDown(self):
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)

    def _plate(self, margin=0.0):
        plate = self.proj.doc.addObject("Part::Feature", "Plate")
        plate.Shape = Part.makeBox(100, 60, TOP)
        self.proj.doc.recompute()
        self.proj.create_job([plate], stock={"kind": "box_margins", "xy": margin, "z_top": 0.0, "z_bottom": 0.0})
        return plate

    def _drawing(self, name, shape):
        obj = self.proj.doc.addObject("Part::Feature", name)
        obj.Shape = shape
        self.proj.doc.recompute()
        return obj

    def _add(self, base, **extra):
        params = default_params("contour2027", self.tool, self.preset.resolve(self.tool))
        params.update({"StartDepth": TOP, "FinalDepth": 4.0, "StepDown": 2.5})
        params.update(extra)
        op, _rec = self.proj.add_operation("contour2027", "Contour", self.asm.id, self.preset.id, base=base, params=params)
        res = {r["name"]: r for r in self.proj.compute()}["Contour"]
        self.assertTrue(res["valid"], res)
        return op

    def _deviation(self, op, geometry, final, outside=True, skip_vertices=(), any_level=False):
        """Écart du passage final au contour : aucun point plus près que le rayon (entaille), et chaque point du
        contour (hors des sommets donnés) à au plus rayon + 0,01 du parcours."""
        edges = Part.Compound(geometry.Edges)
        pts = [p for p in samples(op) if abs(p[2] - final) < 1e-6]
        self.assertGreater(len(pts), 50)
        near = []
        if any_level:  # attaches : le contour sous chaque attache est atteint aux niveaux au-dessus
            pts = [p for p in samples(op) if p[2] <= TOP - 1e-6]
        for x, y, z, _n, _v in pts:
            d = edges.distToShape(Part.Vertex(V(x, y, geometry.BoundBox.ZMin)))[0]
            self.assertGreater(d, self.r - 0.01, (x, y))
            inside = geometry.isInside(V(x, y, geometry.BoundBox.ZMin), 1e-6, True)
            self.assertEqual(inside, not outside, (x, y))
            if abs(d - self.r) <= 0.01:
                near.append((x, y))
        self.assertGreater(len(near), 0.3 * len(pts))
        import numpy as np

        path = np.array(near)
        worst = 0.0
        for e in geometry.Edges:
            for q in e.discretize(Distance=1.0):
                if any(math.hypot(q.x - vx, q.y - vy) < 3.0 * self.r for vx, vy in skip_vertices):
                    continue
                d = float(np.min(np.hypot(path[:, 0] - q.x, path[:, 1] - q.y)))
                worst = max(worst, d)
        self.assertLessEqual(worst, self.r + 0.01 + 0.01)  # + écart d'échantillonnage (pas de 0,1 mm)
        return pts

    def _no_plunge(self, op, start=TOP):
        for x, y, z, _n, vertical in samples(op):
            if vertical:
                self.assertGreaterEqual(z, start - 1e-6, "vertical plunge to %.3f at (%.2f, %.2f)" % (z, x, y))

    def test_registered(self):
        self.assertIn("contour2027", STRATEGIES)
        self.assertEqual(families.family_of("contour2027"), "contour")
        self.assertEqual(families.FAMILIES[2][3][0], "contour2027")  # avant le contour FreeCAD
        self.assertEqual(families.info("contour2027")["alternatives"], ("profile",))
        self.assertIn("endmill", TOOLS_FOR["contour2027"])
        self.assertEqual(unknown_params({"c": STRATEGIES["contour2027"]}), [])

    def test_square_outside_climb(self):
        self._plate()
        sq = square(30, 10, 40, TOP)
        op = self._add([(self._drawing("Square", sq), ["Face1"])])
        self._deviation(op, sq, 4.0)
        self._no_plunge(op)
        depths = {round(p[2], 3) for p in samples(op)}
        self.assertTrue({7.5, 5.0, 4.0} <= depths, sorted(depths))
        self.assertGreaterEqual(min(depths), 4.0 - 1e-6)
        # avalant autour de la matière : sens horaire (aire signée négative du passage final)
        main = [(x, y) for x, y, z, _n, _v in samples(op) if abs(z - 4.0) < 1e-6 and 30 - 1.6 < x < 70 + 1.6 and 10 - 1.6 < y < 50 + 1.6]
        area = 0.5 * sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(main, main[1:] + main[:1]))
        self.assertLess(area, 0)
        self.assertTrue(any(c.Name in ("G2", "G3") for c in op.Path.Commands))  # coins extérieurs et arcs d'entrée
        self.assertIn("1 with lead arcs", op.Report)

    def test_circle_inside_arcs_only(self):
        self._plate()
        disc = Part.Face(Part.Wire(Part.makeCircle(12, V(50, 30, TOP))))
        op = self._add([(self._drawing("Hole", disc), ["Face1"])], Side="Inside")
        self._deviation(op, disc, 4.0, outside=False)
        self._no_plunge(op)
        cuts = [c for c in op.Path.Commands if c.Name in ("G1", "G2", "G3")]
        arcs = [c for c in cuts if c.Name in ("G2", "G3")]
        self.assertGreater(len(arcs), 0.6 * len(cuts))  # cercle en arcs, pas en polyligne
        self.assertLess(len(cuts), 120)

    def test_circle_helix_entry(self):
        self._plate()
        disc = Part.Face(Part.Wire(Part.makeCircle(12, V(50, 30, TOP))))
        op = self._add([(self._drawing("Hole", disc), ["Face1"])], Side="Inside", EntryStyle="Helix")
        self._no_plunge(op)
        self.assertIn("3 helix(es)", op.Report)
        self._deviation(op, disc, 4.0, outside=False)

    def test_round_part_gets_all_tabs(self):
        self._plate()
        disc = Part.Face(Part.Wire(Part.makeCircle(20, V(50, 30, TOP))))
        op = self._add([(self._drawing("Disc", disc), ["Face1"])], FinalDepth=0.0, StepDown=3.0, TabCount=4, TabHeight=2.0)
        self.assertIn("4 tab(s)", op.Report)  # aucun segment droit : attaches réparties sur les arcs
        self._no_plunge(op)

    def test_l_shape_dogbone_and_tabs(self):
        self._plate()
        ell = l_shape(TOP)
        obj = self._drawing("Ell", ell)
        op = self._add([(obj, ["Face1"])], FinalDepth=0.0, StepDown=3.0, TabCount=4, TabWidth=4.0, TabHeight=2.0)
        self._deviation(op, ell, 0.0, skip_vertices=[(30, 30)], any_level=True)
        self._no_plunge(op)
        # attaches : plateaux horizontaux à 2 mm, longs de largeur + diamètre, sur chaque niveau sous 2 mm (1 et 0)
        plateaus = []
        pos = {}
        for c in op.Path.Commands:
            p = c.Parameters
            if c.Name == "G1" and "Z" in pos and abs(pos["Z"] - 2.0) < 1e-6 and abs(p.get("Z", pos["Z"]) - 2.0) < 1e-6:
                plateaus.append(math.hypot(p["X"] - pos["X"], p["Y"] - pos["Y"]))
            pos.update({k: v for k, v in p.items() if k in "XYZ"})
        plateaus = [d for d in plateaus if abs(d - (4.0 + 2 * self.r)) < 0.05]
        self.assertEqual(len(plateaus), 4 * 2, plateaus)
        self.assertIn("4 tab(s)", op.Report)
        # sans dogbone, le coin intérieur (30, 30) reste à r·√2 ; avec, la fraise le touche
        pts = [p for p in samples(op) if abs(p[2]) < 1e-6]
        self.assertGreater(min(math.hypot(x - 30, y - 30) for x, y, *_ in pts), self.r * math.sqrt(2) - 0.01)
        op.Dogbones = True
        self.proj.compute()
        pts = [p for p in samples(op) if abs(p[2]) < 1e-6]
        self.assertAlmostEqual(min(math.hypot(x - 30, y - 30) for x, y, *_ in pts), self.r, delta=0.01)

    def test_stock_to_leave_finishing(self):
        self._plate()
        sq = square(30, 10, 40, TOP)
        op = self._add([(self._drawing("Square", sq), ["Face1"])], StockToLeave=0.3)
        self.assertIn("1 finishing pass(es)", op.Report)
        self._deviation(op, sq, 4.0)
        edges = Part.Compound(sq.Edges)
        # descentes verticales sous la profondeur de départ : seulement dans la saignée de l'ébauche (r + 0,3)
        for x, y, z, _n, vertical in samples(op):
            if vertical and z < TOP - 1e-6:
                d = edges.distToShape(Part.Vertex(V(x, y, TOP)))[0]
                self.assertAlmostEqual(d, self.r + 0.3, delta=0.02)
        op.FinishingPass = False
        self.proj.compute()
        pts = [p for p in samples(op) if abs(p[2] - 4.0) < 1e-6]
        self.assertGreater(min(edges.distToShape(Part.Vertex(V(x, y, TOP)))[0] for x, y, *_ in pts), self.r + 0.3 - 0.01)

    def test_part_outline_material_check(self):
        part = self.proj.doc.addObject("Part::Feature", "Ell")
        part.Shape = l_shape(0.0).extrude(V(0, 0, 8))
        self.proj.doc.recompute()
        self.proj.create_job([part], stock={"kind": "box_margins", "xy": 8.0, "z_top": 1.0, "z_bottom": 0.0})
        params = default_params("contour2027", self.tool, self.preset.resolve(self.tool))
        params.update({"StepDown": 3.0})
        op, _rec = self.proj.add_operation("contour2027", "Contour", self.asm.id, self.preset.id, base=None, params=params)
        self.assertAlmostEqual(op.StartDepth.Value, 9.0, places=3)
        self.assertAlmostEqual(op.FinalDepth.Value, 0.0, places=3)
        rep = self.proj.material_check()
        self.assertLessEqual(rep["gouge_max"] or 0.0, 0.02, rep)
        self._no_plunge(op, 9.0)
        self._deviation(op, l_shape(0.0), 0.0, skip_vertices=[(30, 30)])
        # dogbones : le dépassement voulu au coin intérieur est reconnu (comme l'habillage Dogbone)
        op.Dogbones = True
        rep = self.proj.material_check()
        self.assertGreater(rep["dogbone_overcut"]["bones"], 0, rep["dogbone_overcut"])
        self.assertLessEqual(rep["gouge_max"] or 0.0, 0.02, rep)


if __name__ == "__main__":
    unittest.main()
