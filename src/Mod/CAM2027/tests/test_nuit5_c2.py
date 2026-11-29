# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux C2 (nuit 5) : corrections de l'audit des opérations 2D (poche décalée, attaches de contour, incrustation
trouée, imbrication, profondeur finale au-dessus du départ)."""

import math
import os
import tempfile
import tracemalloc
import unittest

import FreeCAD
import Part

from cam2027.i18n import UserError
from cam2027.project import contour, inlay, nesting, offsetpocket
from cam2027.project.project import Project
from cam2027.tools.library import starter_library
from cam2027.gui.commands import default_params

V = FreeCAD.Vector


def polygon(pts, z=0.0):
    return Part.Face(Part.makePolygon([V(x, y, z) for x, y in pts + [pts[0]]]))


def lowest_near(out, x, y, d):
    """Z le plus bas du parcours (segments échantillonnés, arcs par leur corde) à moins de ``d`` de (x, y)."""
    low, prev = None, None
    for m in out:
        if m[1] is None:
            continue
        if prev is not None and m[0] in ("G1", "G2", "G3"):
            for k in range(41):
                t = k / 40.0
                px, py, pz = (prev[i] + (m[i + 1] - prev[i]) * t for i in range(3))
                if math.hypot(px - x, py - y) < d:
                    low = pz if low is None else min(low, pz)
        prev = (m[1], m[2], m[3])
    return low


class TestPocketPieces(unittest.TestCase):
    """[C2-5] une zone qui se coupe en morceaux : chaque morceau a son hélice, usiné l'un après l'autre."""

    LOBES = [(0, 0), (40, 0), (40, 18), (60, 18), (60, 0), (100, 0), (100, 40), (60, 40), (60, 22), (40, 22),
             (40, 40), (0, 40)]

    def test_each_piece_gets_its_helix(self):
        mv, st = offsetpocket.pocket_moves(polygon(self.LOBES), None, 0.0, -3.0, 3.0, 3.0, 2.4, 0.0, 3.0, 0.0)
        self.assertEqual(st, {"helix": 2, "plunges": 0, "narrow": 0})
        links = [m for m in mv if m[0] == "link"]
        self.assertEqual(len(links), 2, links)  # une hélice par morceau, pas d'allers-retours d'un morceau à l'autre
        right = next(k for k, m in enumerate(mv) if m[1] > 60)
        self.assertEqual(mv[right][0], "link")
        self.assertEqual(mv[right + 2][0], "arc")  # premier mouvement à droite : l'hélice

    def test_straight_plunge_counted(self):
        # morceau de droite 7 × 7 : la fraise y tient (R 3) mais pas l'hélice -> plongée droite, comptée
        pts = [(0, 0), (40, 0), (40, 18), (60, 18), (60, 16.5), (67, 16.5), (67, 23.5), (60, 23.5), (60, 22),
               (40, 22), (40, 40), (0, 40)]
        mv, st = offsetpocket.pocket_moves(polygon(pts), None, 0.0, -3.0, 3.0, 3.0, 2.4, 0.0, 3.0, 0.0)
        self.assertTrue(any(m[1] > 61 for m in mv if m[0] == "cut"))  # le petit morceau est usiné
        self.assertEqual((st["helix"], st["plunges"]), (1, 1))

    def test_plunge_beside_slot_counted(self):
        # [Astra] îlot (15,4)-(20,23) : trois plongées dont le centre est dans une saignée mais à plus d'un pas
        # latéral de son axe (2,2 à 2,6 mm pour un pas de 1,5) prennent de la matière vierge : comptées
        outer = Part.makePolygon([V(0, 0, 0), V(50, 0, 0), V(50, 30, 0), V(0, 30, 0), V(0, 0, 0)])
        isl = Part.makePolygon([V(15, 4, 0), V(20, 4, 0), V(20, 23, 0), V(15, 23, 0), V(15, 4, 0)])
        face = Part.Face(outer).cut(Part.Face(isl)).Faces[0]
        mv, st = offsetpocket.pocket_moves(face, None, 0.0, -3.0, 3.0, 3.0, 1.5, 0.0, 3.0, 0.0)
        self.assertEqual((st["helix"], st["plunges"]), (1, 4))


class TestContourTabs(unittest.TestCase):
    """[C2-6] attaches gardées quand la rampe approche le périmètre, signalées quand il en manque."""

    def _plan(self, face, step, helix=False, count=4):
        captured = []
        orig = contour.place_tabs

        def spy(*a, **k):
            res = orig(*a, **k)
            captured.append((a[0], res))
            return res

        contour.place_tabs = spy
        try:
            mv, st = contour.plan([face], 3.0, 0.0, -6.0, step, side="Outside", tab_count=count, helix=helix)
        finally:
            contour.place_tabs = orig
        return mv, st, captured

    def test_square_single_pass(self):
        sq = polygon([(0, 0), (30, 0), (30, 30), (0, 30)])
        for step, helix in ((6.0, False), (6.0, True), (1.0, False), (1.0, True)):
            mv, st, captured = self._plan(sq, step, helix)
            self.assertEqual(st["tabs"], 4, (step, helix, st))
            self.assertEqual(st["tabs_missing"], 0)
            top = -6.0 + 1.5
            for loop, centres in captured:
                for c in centres:
                    x, y = loop.point(c)
                    low = lowest_near(mv.out, x, y, 5.0)  # plateau : 2,5 + rayon 3 de chaque côté du centre
                    self.assertIsNotNone(low)
                    self.assertGreaterEqual(low, top - 1e-6, (step, helix, x, y))  # attache intacte

    def test_return_through_slot_spares_tab(self):
        # Astra : rampe à 0,5° (456 mm, plusieurs tours d'un contour d'ébauche plus long que la finition),
        # niveau -8 sous le dessus de l'attache (-7,5) : le retour par la saignée ne doit pas la couper
        sq = polygon([(0, 0), (25, 0), (25, 20), (0, 20)])
        captured = []
        orig = contour.place_tabs

        def spy(*a, **k):
            res = orig(*a, **k)
            captured.append((a[0], res))
            return res

        contour.place_tabs = spy
        try:
            mv, st = contour.plan([sq], 3.0, 0.0, -12.0, 4.0, side="Outside", leave=2.0, ramp_angle=0.5,
                                  tab_count=1, tab_width=5.0, tab_height=4.5)
        finally:
            contour.place_tabs = orig
        self.assertEqual(st["tabs"] + st["tabs_missing"], 1)
        for loop, centres in captured:
            for c in centres:
                x, y = loop.point(c)
                low = lowest_near(mv.out, x, y, 4.0)  # ébauche à 2 mm du contour : 3,5 mm le long du plateau
                self.assertIsNotNone(low)
                self.assertGreaterEqual(low, -7.5 - 1e-6, (x, y))

    def test_missing_tabs_reported(self):
        small = Part.Face(Part.Wire(Part.makeCircle(5.0)))
        _mv, st, _c = self._plan(small, 1.0, count=4)
        self.assertEqual(st["tabs"] + st["tabs_missing"], 4)
        self.assertGreater(st["tabs_missing"], 0)


class TestInlayHoles(unittest.TestCase):
    """[C2-7] mâle d'un dessin troué : contour par contour, refus lisible, rien de créé avant le refus."""

    def _lengths(self, face):
        lib = starter_library()
        vbit = [t for t in lib.search("V-bit") if t.geometry.tip_included_angle_deg == 60.0][0]
        outline, _cx = inlay.male_outline(face, vbit, 2.0, 5.0)
        return sorted(round(w.Length, 1) for w in outline.Wires)

    def test_ring_and_dxf_hole(self):
        g = 2.0 * math.tan(math.radians(30.0))
        outer, inner = Part.Wire(Part.makeCircle(40.0)), Part.Wire(Part.makeCircle(15.0))
        ring = Part.Face(outer).cut(Part.Face(inner)).Faces[0]
        rect = 4 * (80 + 10)
        expected = sorted([round(2 * math.pi * (15 + g), 1), round(2 * math.pi * (40 - g), 1), float(rect)])
        for got in (self._lengths(ring), self._lengths(Part.Face([outer, inner]))):
            self.assertEqual(len(got), 3, got)
            for a, b in zip(got, expected):
                self.assertAlmostEqual(a, b, delta=0.3)

    def test_vanishing_shape_refused_before_any_operation(self):
        from tests.test_inlay import _SheetCase

        case = _SheetCase()
        _SheetCase.setUpClass()
        proj, lib, rect = case._sheet_project("InlayVanish")
        vbit = [t for t in lib.search("V-bit") if t.geometry.tip_included_angle_deg == 60.0][0]
        vasm = lib.assemblies_for_tool(vbit.id)[0]
        flat = [t for t in lib.search("3 mm flat end mill") if t.tool_type == "endmill"][0]
        fasm = lib.assemblies_for_tool(flat.id)[0]
        docs = set(FreeCAD.listDocuments())
        with self.assertRaises(UserError):  # rectangle 40 × 20 réduit de 20 · tan 30° = 11,5 mm de chaque côté
            proj.create_inlay(rect, vasm.id, vbit.presets[0].id, fasm.id, flat.presets[0].id, 40.0, 20.0, 30.0)
        self.assertEqual(proj.operations(), [])
        self.assertEqual(set(FreeCAD.listDocuments()), docs)
        proj.close()

    def test_ring_drawing_inlay(self):
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="200mm" height="200mm" viewBox="0 0 200 200">'
               '<path d="M 100 60 A 40 40 0 1 0 100 140 A 40 40 0 1 0 100 60 Z M 100 85 A 15 15 0 1 1 100 115 '
               'A 15 15 0 1 1 100 85 Z" fill="black" stroke="none"/></svg>')
        path = os.path.join(tempfile.mkdtemp(prefix="cam2027-c2-"), "ring.svg")
        with open(path, "w", encoding="utf-8") as fp:
            fp.write(svg)
        from cam2027.project import sheet as sheetmod
        from cam2027.project.machine import MachineProfile

        lib = starter_library()
        proj = Project.create("InlayRing", lib, MachineProfile("test", controller="grbl", post_processor="grbl",
                                                                post_processor_args="--no-show-editor --precision=3"))
        proj.import_model(path)
        ring = max(sheetmod.vector_objects(proj.doc), key=lambda v: v.Shape.BoundBox.XLength)
        proj.create_sheet_job(thickness=12.0, margin=10.0)
        vbit = [t for t in lib.search("V-bit") if t.geometry.tip_included_angle_deg == 60.0][0]
        flat = [t for t in lib.search("3 mm flat end mill") if t.tool_type == "endmill"][0]
        res = proj.create_inlay(ring, lib.assemblies_for_tool(vbit.id)[0].id, vbit.presets[0].id,
                                lib.assemblies_for_tool(flat.id)[0].id, flat.presets[0].id, 4.0, 2.0, 4.0)
        male = res["male_project"]
        g = 2.0 * math.tan(math.radians(30.0))
        lengths = sorted(w.Length for w in male.doc.getObject("InlayMale").Shape.Wires)
        self.assertEqual(len(lengths), 3, lengths)
        self.assertAlmostEqual(lengths[0], 2 * math.pi * (15 + g), delta=0.3)
        self.assertAlmostEqual(lengths[1], 2 * math.pi * (40 - g), delta=0.3)
        # le disque du trou est taillé aussi (Astra) : la V-carving mâle porte sur toutes les faces du dessin miroir
        vc = res["male_ops"][-1]
        clone, subs = vc.Base[0]
        self.assertEqual(len(clone.Shape.Faces), 2)
        self.assertEqual(sorted(subs), ["Face1", "Face2"])
        for r in male.compute():
            self.assertTrue(r["valid"] and r["commands"] > 5, r)
        disk = min(clone.Shape.Faces, key=lambda f: f.Area).CenterOfMass  # SVG : Y retourné
        pts = [(c.Parameters.get("X"), c.Parameters.get("Y"), c.Parameters.get("Z")) for op in res["male_ops"]
               for c in op.Path.Commands if c.Name in ("G1", "G2", "G3") and "X" in c.Parameters]
        self.assertTrue(any(math.hypot(x - disk.x, y - disk.y) < 15 + g - 1.0 and z < -1.0 for x, y, z in pts))
        male.close()
        proj.close()


class TestShapePackCost(unittest.TestCase):
    """[C2-8, C2-9] masques identiques essayés une fois ; transformées gardées pour la seule géométrie en cours."""

    def test_identical_masks_tried_once(self):
        calls = {"n": 0}
        orig = nesting._Sheet.free_positions

        def counted(self, *a):
            calls["n"] += 1
            return orig(self, *a)

        nesting._Sheet.free_positions = counted
        try:
            items = [("c%d" % k, Part.Face(Part.Wire(Part.makeCircle(60 + 5 * k)))) for k in range(3)]
            placed, unplaced, _res = nesting.shape_pack(items, 2440, 1220, spacing=6.0, angle_step=15.0)
        finally:
            nesting._Sheet.free_positions = orig
        self.assertEqual((len(placed), unplaced), (3, []))
        self.assertEqual(calls["n"], 3)  # un disque : 1 masque distinct sur 24 angles

    def test_memory_bounded(self):
        items = [("r%d" % k, polygon([(0, 0), (300 + 20 * k, 0), (300 + 20 * k, 40 + 3 * k), (0, 40 + 3 * k)]))
                 for k in range(4)]
        tracemalloc.start()
        try:
            placed, unplaced, _res = nesting.shape_pack(items, 2440, 1220, spacing=6.0, angle_step=15.0)
            _cur, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(len(placed), 4)
        self.assertLess(peak / 1e6, 300.0)  # 4 géométries × 20 masques × 7,9 Mo gardés = 630 Mo avant


class TestFinalAboveStart(unittest.TestCase):
    """[C2-34, C2-36] profondeur finale au niveau du départ ou au-dessus : refusée, pour toutes les stratégies."""

    def test_refused(self):
        lib = starter_library()
        proj = Project.create("FinalAboveStart", lib)
        plate = proj.doc.addObject("Part::Feature", "Plate")
        plate.Shape = Part.makeBox(60, 40, 17, V(0, 0, 0))
        proj.doc.recompute()
        proj.create_job([plate], stock={"kind": "box_margins", "xy": 5.0, "z_top": 4.0, "z_bottom": 0.0})
        tool = [t for t in lib.search("3 mm flat end mill") if t.tool_type == "endmill"][0]
        asm = lib.assemblies_for_tool(tool.id)[0]
        for kind in ("contour2027", "stockrough", "profile", "pocket2d", "pocket"):
            params = default_params(kind, tool, tool.presets[0].resolve(tool))
            base = None if kind == "stockrough" else [(plate, [])] if kind in ("contour2027", "profile") else [(plate, ["Face6"])]
            op, _rec = proj.add_operation(kind, kind, asm.id, tool.presets[0].id, base=base, params=params)
            proj.compute()
            before = (op.StartDepth.Value, op.FinalDepth.Value)
            for bad in ({"FinalDepth": 30.0}, {"FinalDepth": "30 mm"}, {"StartDepth": before[1] - 1.0}):
                with self.assertRaises(UserError, msg="%s %s" % (kind, bad)):
                    proj.update_operation(op, bad)
                self.assertEqual((op.StartDepth.Value, op.FinalDepth.Value), before, kind)
            self.assertNotEqual(proj.registry[op.Name].get("params", {}).get("FinalDepth"), 30.0, kind)
        proj.close()

    def test_user_values_not_replaced(self):
        # opUpdateDepths ne remplace que les valeurs de repli de FreeCAD (départ 1), jamais une saisie
        lib = starter_library()
        proj = Project.create("NoSilentReset", lib)
        plate = proj.doc.addObject("Part::Feature", "Plate")
        plate.Shape = Part.makeBox(60, 40, 17, V(0, 0, 0))
        proj.doc.recompute()
        proj.create_job([plate], stock={"kind": "box_margins", "xy": 5.0, "z_top": 4.0, "z_bottom": 0.0})
        tool = [t for t in lib.search("3 mm flat end mill") if t.tool_type == "endmill"][0]
        asm = lib.assemblies_for_tool(tool.id)[0]
        for kind in ("contour2027", "stockrough"):
            params = default_params(kind, tool, tool.presets[0].resolve(tool))
            op, _rec = proj.add_operation(kind, kind, asm.id, tool.presets[0].id,
                                          base=[(plate, [])] if kind == "contour2027" else None, params=params)
            proj.compute()
            self.assertEqual((op.StartDepth.Value, op.FinalDepth.Value), (21.0, 0.0), kind)  # repli remplacé
            from cam2027.project import operations as opsmod

            opsmod.set_params(op, {"FinalDepth": 30.0})  # saisie hors du contrôle de Project (propriétés FreeCAD)
            res = {r["name"]: r for r in proj.compute()}[kind]
            self.assertEqual(op.FinalDepth.Value, 30.0, kind)
            self.assertFalse(res["valid"] and res["commands"] > 5, (kind, res))
            opsmod.set_params(op, {"StartDepth": 1.0, "FinalDepth": 1.0})  # Astra : 1 mm saisi n'est pas le repli
            res = {r["name"]: r for r in proj.compute()}[kind]
            self.assertEqual((op.StartDepth.Value, op.FinalDepth.Value), (1.0, 1.0), kind)
            self.assertFalse(res["valid"] and res["commands"] > 5, (kind, res))
            opsmod.set_params(op, {"StartDepth": 21.0, "FinalDepth": 5.0})
            proj.update_operation(op, {"StartDepth": 1.0, "FinalDepth": 0.0})  # départ sous l'ancienne finale
            self.assertEqual((op.StartDepth.Value, op.FinalDepth.Value), (1.0, 0.0), kind)
        proj.close()


if __name__ == "__main__":
    unittest.main()
