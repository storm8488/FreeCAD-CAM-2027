# SPDX-License-Identifier: LGPL-2.1-or-later
"""Gravure, contour et poche enroulés (lot rotatif K2) : barre sans pièce, vitesse de A bornée, dessin modifié après
le calcul, modification refusée, contour sur le trait ou ouvert, zones vidées une à une, dessin aux Y négatifs,
avertissements traduits, portée réelle d'une V en gravure."""

import math
import os
import tempfile
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector
A_MAX = 3600.0


def machine(afeed=A_MAX):
    from cam2027.project.machine import MachineProfile, RotaryAxis

    m = MachineProfile("K2", controller="grbl", post_processor="grbl",
                       post_processor_args="--no-show-editor --precision=3",
                       travel_x_mm=400, travel_y_mm=400, travel_z_mm=100, max_feed_xy_mm_min=3000,
                       max_feed_z_mm_min=1000, acceleration_mm_s2=300, spindle_min_rpm=1000, spindle_max_rpm=24000)
    m.rotary = RotaryAxis(present=True, about="X", center_offset_mm=(0.0, 0.0), positive_direction="right_hand",
                          min_deg=-720.0, max_deg=720.0, max_feed_deg_min=afeed)
    return m


def project(name, radius=25.0, with_part=True, afeed=A_MAX):
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    proj = Project.create(name, starter_library(), machine(afeed))
    models = []
    if with_part:
        step = os.path.join(tempfile.mkdtemp(), "bar.step")
        Part.makeCylinder(radius, 100.0, V(-50, 0, 0), V(1, 0, 0)).exportStep(step)
        models = [proj.import_model(step, label="Bar").objects[0]]
    proj.create_job(models, stock={"kind": "cylinder_x", "radius": radius, "length": 100.0, "x_start": -50.0,
                                   "center": (0.0, 0.0)})
    return proj


def tool(proj, name):
    lib = proj.library
    t = [t for t in lib.search(name) if t.name.startswith(name)][0]
    return lib.assemblies_for_tool(t.id)[0].id, t.presets[0].id


def shape_obj(proj, name, shape):
    obj = proj.doc.addObject("Part::Feature", name)
    obj.Shape = shape
    proj.doc.recompute()
    return obj


def rect(x0, y0, x1, y1):
    return Part.makePolygon([V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0), V(x0, y0, 0)])


def circle(x, y, r):
    return Part.Wire(Part.makeCircle(r, V(x, y, 0)))


def g_lines(gcode):
    """(A, F, G93) des lignes G1 d'un texte G-code (valeurs modales)."""
    out, a, g93 = [], None, False
    for line in gcode.splitlines():
        words = line.split("(")[0].split()  # sans les commentaires
        if "G93" in words:
            g93 = True
        if "G94" in words:
            g93 = False
        vals = {w[0]: float(w[1:]) for w in words if w[0] in "XYZAF" and len(w) > 1}
        prev = a
        if "A" in vals:
            a = vals["A"]
        if words and words[0] in ("G1", "G01"):
            out.append((prev, a, vals.get("F"), g93))
    return out


def max_a_rate(gcode):
    return max([abs(a - p) * f for p, a, f, g93 in g_lines(gcode) if g93 and p is not None and a is not None and f]
               or [0.0])


def a_range(gcode):
    vals = [a for _p, a, _f, _g in g_lines(gcode) if a is not None]
    return min(vals), max(vals)


def export(proj, tag):
    path = os.path.join(tempfile.mkdtemp(), tag + ".nc")
    return proj.export_gcode(path, write_sheet=False)


class _Case(unittest.TestCase):
    def make(self, *args, **kw):
        proj = project(*args, **kw)
        self.addCleanup(proj.close)
        return proj


class TestNoModel(_Case):
    """[7] barre sans pièce (brut par ses dimensions) : le parcours enroulé arrive dans le programme."""

    def test_engraving_without_part_is_exported(self):
        proj = self.make("K2 nomodel", with_part=False)
        dr = shape_obj(proj, "Circle", circle(0, 40, 10))
        asm, pre = tool(proj, "3 mm flat end mill")
        op, _rec = proj.add_wrapped_engraving("E", asm, pre, [(dr, [])], -0.5, 0.25)
        cuts = [c for c in op.Path.Commands if c.Name in ("G1", "G01")]
        self.assertGreater(len(cuts), 50)
        self.assertNotEqual(proj.operation_state(op), "failed")
        res = export(proj, "nomodel")
        self.assertGreater(len([g for g in g_lines(res["gcode"]) if g[1] is not None]), 50)

    def test_pocket_without_part_is_exported(self):
        from cam2027.project import rotary

        proj = self.make("K2 nomodel pocket", with_part=False)
        dr = shape_obj(proj, "Rect", rect(-20, 30, 0, 50))
        asm, pre = tool(proj, "3 mm flat end mill")
        op, _rec = rotary.add_operation(proj, "wrap_pocket", "P", asm, pre, base=[(dr, [])], params={"depth": -1.0})
        self.assertGreater(len(op.Path.Commands), 50)
        res = export(proj, "nomodelp")
        self.assertIn("A", res["gcode"])

    def test_empty_wrapped_toolpath_blocks_export(self):
        """Opération enroulée active sans parcours (son dessin a disparu) : export refusé, l'opération nommée."""
        from cam2027.project.project import ExportBlocked

        proj = self.make("K2 empty")
        dr = shape_obj(proj, "Circle", circle(0, 40, 10))
        asm, pre = tool(proj, "3 mm flat end mill")
        op, _rec = proj.add_wrapped_engraving("Engr", asm, pre, [(dr, [])], -0.5, 0.25)
        proj.doc.removeObject(dr.Name)
        proj.doc.recompute()
        with self.assertRaises(ExportBlocked) as ctx:
            export(proj, "empty")
        self.assertTrue(any(lvl == "error" and "Engr" in str(m) for lvl, m in ctx.exception.issues),
                        ctx.exception.issues)
        self.assertEqual(proj.operation_state(op), "failed")

    def test_failure_reason_cleared_after_repair(self):
        """Calcul en échec puis réparé : la raison de l'échec n'est plus dans les avertissements."""
        from cam2027.project import rotary

        proj = self.make("K2 repaired")
        dr = shape_obj(proj, "Rect", rect(-30, 30, -10, 60))
        asm, pre = tool(proj, "3 mm flat end mill")
        op, _rec = rotary.add_operation(proj, "wrap_pocket", "P", asm, pre, base=[(dr, [])], params={"depth": -1.0})
        reg = proj.registry
        reg[op.Name]["params"]["depth"] = -30.0
        proj._save_registry(reg)
        proj.compute()
        self.assertEqual(proj.operation_state(op), "failed")
        reg = proj.registry
        reg[op.Name]["params"]["depth"] = -1.0
        proj._save_registry(reg)
        proj.compute()
        self.assertEqual(proj.operation_state(op), "computed", proj.registry[op.Name]["warnings"])


class TestASpeed(_Case):
    """[8] [24] vitesse de A bornée par le profil machine (contour, poche à parois radiales)."""

    def test_wrap_moves_capped(self):
        from cam2027.project import wrap

        moves = [("rapid", 0.0, 0.0, 5.0), ("plunge", 0.0, 0.0, -1.0), ("cut", 0.0, 50.0, -1.0),
                 ("cut", 5.0, 50.0, -1.0), ("rapid", 5.0, 50.0, 5.0)]
        free = wrap.wrap_moves(moves, 25.0, (0.0, 0.0), 1, 1800.0, 300.0)
        self.assertGreater(max_a_rate("\n".join(free)), A_MAX)  # 1800 mm/min au rayon 24 : 4297 deg/min
        capped = wrap.wrap_moves(moves, 25.0, (0.0, 0.0), 1, 1800.0, 300.0, max_a_deg_min=A_MAX)
        self.assertLessEqual(max_a_rate("\n".join(capped)), A_MAX)
        # le X seul garde son avance
        self.assertEqual(free[-2], capped[-2])

    def test_radial_wall_pocket_and_contour_exported(self):
        from cam2027.project import rotary

        proj = self.make("K2 speed")
        dr = shape_obj(proj, "Drw", Part.Compound([rect(-40, 30, -10, 60), circle(20, 100, 12)]))
        asm, pre = tool(proj, "6 mm flat end mill")
        for kind in ("wrap_pocket", "wrap_contour"):
            op, _rec = rotary.add_operation(proj, kind, kind, asm, pre, base=[(dr, [])],
                                            params={"depth": -1.0, "radial_walls": True})
            for other in proj.wrapped_operations():
                other.Active = other.Name == op.Name
            proj.doc.recompute()
            res = export(proj, kind)
            self.assertLessEqual(res["analysis"]["max_a_rate"], A_MAX + 1e-6, kind)


class TestDrawingChanged(_Case):
    """[9] dessin modifié après le calcul : opération « à recalculer », export du nouveau parcours."""

    def test_moved_circle(self):
        proj = self.make("K2 moved")
        dr = shape_obj(proj, "Circle", circle(0, 40, 10))
        asm, pre = tool(proj, "3 mm flat end mill")
        op, _rec = proj.add_wrapped_engraving("E", asm, pre, [(dr, [])], -0.5, 0.25)
        self.assertEqual(proj.operation_state(op), "computed")
        dr.Shape = circle(0, 120, 10)
        proj.doc.recompute()
        self.assertEqual(proj.operation_state(op), "stale")
        lo, hi = a_range(export(proj, "moved")["gcode"])
        self.assertGreater(lo, 250.0)
        self.assertLess(hi, 300.0)
        self.assertEqual(proj.operation_state(op), "computed")

    def test_flipped_arc_and_parametric_drawing(self):
        """Arc retourné (mêmes bouts, même longueur, même boîte) et cercle paramétrique agrandi sans recalcul du
        document : l'opération est à recalculer, l'export prend le nouveau dessin."""
        proj = self.make("K2 arc")

        def frame(sign):
            arc = Part.Arc(V(-10, 40, 0), V(0, 40 + sign * 1.0, 0), V(10, 40, 0)).toShape()
            back = Part.makePolygon([V(10, 40, 0), V(10, 60, 0), V(-10, 60, 0), V(-10, 40, 0)])
            dn = Part.Arc(V(-10, 60, 0), V(0, 60 - sign * 1.0, 0), V(10, 60, 0)).toShape()
            return Part.Compound([arc, back, dn])

        dr = shape_obj(proj, "Frame", frame(1))
        asm, pre = tool(proj, "3 mm flat end mill")
        op, _rec = proj.add_wrapped_engraving("E", asm, pre, [(dr, [])], -0.5, 0.25)
        dr.Shape = frame(-1)
        proj.doc.recompute()
        self.assertEqual(proj.operation_state(op), "stale")
        export(proj, "arc")
        cyl = proj.doc.addObject("Part::Circle", "Param")
        cyl.Radius = 5.0
        cyl.Placement.Base = V(0, 100, 0)
        proj.doc.recompute()
        op2, _rec = proj.add_wrapped_engraving("E2", asm, pre, [(cyl, [])], -0.5, 0.25)
        for other in proj.wrapped_operations():
            other.Active = other.Name == op2.Name
        cyl.Radius = 15.0  # sans recalcul : la forme reste l'ancienne jusqu'au recalcul de l'export
        lo, hi = a_range(export(proj, "param")["gcode"])
        self.assertLess(lo, math.degrees(86.0 / 25.0))
        self.assertGreater(hi, math.degrees(114.0 / 25.0))

    def test_a_direction_changed(self):
        """Sens de A inversé dans le profil après le calcul : à recalculer (sinon le motif sort en miroir)."""
        proj = self.make("K2 sign")
        dr = shape_obj(proj, "Circle", circle(0, 40, 10))
        asm, pre = tool(proj, "3 mm flat end mill")
        op, _rec = proj.add_wrapped_engraving("E", asm, pre, [(dr, [])], -0.5, 0.25)
        m = machine()
        m.rotary.positive_direction = "left_hand"
        proj.set_machine(m)
        self.assertEqual(proj.operation_state(op), "stale")
        lo, hi = a_range(export(proj, "sign")["gcode"])
        self.assertLess(hi, 0.0)


class TestFailedUpdate(_Case):
    """[10] modification refusée : anciens réglages et ancien parcours gardés, raison claire ; « Calculer » marque
    l'opération en échec au lieu de garder un parcours d'autres réglages."""

    def test_depth_beyond_radius(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        proj = self.make("K2 deep")
        dr = shape_obj(proj, "Rect", rect(-30, 30, -10, 60))
        asm, pre = tool(proj, "3 mm flat end mill")
        for kind in ("wrap_contour", "wrap_pocket"):
            op, _rec = rotary.add_operation(proj, kind, kind, asm, pre, base=[(dr, [])], params={"depth": -1.0})
            before = list(op.Gcode)
            with self.assertRaises(UserError) as ctx:
                rotary.update_operation(proj, op, depth=-30.0)
            self.assertIn("radius", str(ctx.exception))
            self.assertEqual(proj.registry[op.Name]["params"]["depth"], -1.0)
            self.assertEqual(list(op.Gcode), before)
            # projet où le réglage est déjà enregistré : « Calculer » met l'opération en échec, avec la raison
            reg = proj.registry
            reg[op.Name]["params"]["depth"] = -30.0
            proj._save_registry(reg)
            proj.compute()
            self.assertEqual(proj.operation_state(op), "failed", kind)
            self.assertTrue(any("radius" in w for w in proj.registry[op.Name]["warnings"]))
            proj.remove_operation(op)

    def test_engraving_depth_beyond_radius(self):
        from cam2027.i18n import UserError

        proj = self.make("K2 deep engr")
        dr = shape_obj(proj, "Circle", circle(0, 40, 10))
        asm, pre = tool(proj, "3 mm flat end mill")
        op, _rec = proj.add_wrapped_engraving("E", asm, pre, [(dr, [])], -0.5, 0.25)
        before = list(op.Gcode)
        with self.assertRaises(UserError):
            proj.update_wrapped_engraving(op, depth=-26.0)
        self.assertEqual(proj.registry[op.Name]["params"]["depth"], -0.5)
        self.assertEqual(list(op.Gcode), before)


class TestContourOnOpen(_Case):
    """[11] contour enroulé sur le trait, ou d'un fil ouvert (sur le trait seulement : il n'a pas de côté)."""

    def test_on_and_open(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        proj = self.make("K2 on")
        closed = shape_obj(proj, "Rect", rect(-30, 30, -10, 60))
        open_ = shape_obj(proj, "Open", Part.makePolygon([V(-20, 70, 0), V(0, 75, 0), V(10, 90, 0)]))
        asm, pre = tool(proj, "3 mm flat end mill")
        for dr, params in ((closed, {"side": "on"}), (open_, {"side": "on"})):
            params["depth"] = -1.0
            op, _rec = rotary.add_operation(proj, "wrap_contour", "C", asm, pre, base=[(dr, [])], params=params)
            self.assertGreater(len(op.Gcode), 20)
        for side in ("outside", "inside"):  # le centre sur le trait couperait du côté à garder : refusé, clair
            with self.assertRaises(UserError) as ctx:
                rotary.add_operation(proj, "wrap_contour", "C", asm, pre, base=[(open_, [])],
                                     params={"side": side, "depth": -1.0, "radial_walls": True})
            self.assertIn("open contour", str(ctx.exception))

    def test_on_follows_line(self):
        from cam2027.project import rotary

        moves = rotary.contour_moves([rect(-30, 30, -10, 60)], 25.0, 1.5, "on", -1.0, 0.5, 5.0)
        cuts = [m for m in moves if m[0] == "cut"]
        self.assertTrue(cuts)
        for _k, x, y, _z in cuts:  # le centre de l'outil sur le trait (repère déroulé)
            self.assertTrue(min(abs(x + 30), abs(x + 10), abs(y - 30), abs(y - 60)) < 1e-3, (x, y))


def zone_switches(moves, split):
    """Changements de zone (y < split / y >= split) entre deux coupes successives."""
    zones = [m[2] >= split for m in moves if m[0] in ("cut", "plunge")]
    return sum(1 for a, b in zip(zones, zones[1:]) if a != b)


class TestZones(unittest.TestCase):
    """[12] plusieurs zones : chacune vidée (tous niveaux) avant la suivante, dans l'ordre de A."""

    def wires(self):
        return [rect(-40, 30, -10, 60), circle(20, 140, 12)]

    def test_pocket(self):
        from cam2027.project import rotary

        for radial in (False, True):
            moves = rotary.pocket_moves(self.wires(), 25.0, 3.0, 2.4, -1.0, 0.5, 5.0, radial_walls=radial)
            self.assertEqual(zone_switches(moves, 100.0), 1, radial)
            first = [m for m in moves if m[0] == "cut"][0]
            self.assertLess(first[2], 100.0)  # A croissant : le rectangle (A 69..137) d'abord

    def test_links_stay_inside(self):
        """Liaisons à la profondeur entre deux anneaux : le centre de l'outil ne sort jamais de la zone qu'il peut
        atteindre (sinon la fraise entaille la paroi), angle rentrant compris."""
        from cam2027.project import rotary

        R, rt = 25.0, 3.0
        shapes = [Part.makePolygon([V(0, 0, 0), V(40, 0, 0), V(40, 12, 0), V(14, 12, 0), V(14, 40, 0), V(0, 40, 0),
                                    V(0, 0, 0)]),
                  Part.makePolygon([V(60, 10, 0), V(90, 10, 0), V(90, 40, 0), V(80, 40, 0), V(80, 20, 0),
                                    V(70, 20, 0), V(70, 40, 0), V(60, 40, 0), V(60, 10, 0)])]
        moves = rotary.pocket_moves(shapes, R, rt, 2.4, -1.0, 1.0, 5.0)
        k = (R - 1.0) / R
        faces = [rotary._scaled(Part.Face(w), k) for w in shapes]
        reach = [f.makeOffset2D(-rt + 0.02, 0, False, False, False) for f in faces]
        reach = [Part.Face(r.Wires[0]) if not r.Faces else r for r in reach]
        bad = 0
        for a, b in zip(moves, moves[1:]):
            if b[0] != "cut" or a[0] == "rapid":
                continue
            for i in range(1, 20):
                t = i / 20.0
                p = V(a[1] + (b[1] - a[1]) * t, (a[2] + (b[2] - a[2]) * t) * k, 0)
                if not any(r.isInside(p, 1e-6, True) for r in reach):
                    bad += 1
        self.assertEqual(bad, 0)

    def test_contour(self):
        from cam2027.project import rotary

        wires = list(reversed(self.wires()))  # le cercle d'abord dans le dessin
        for radial in (False, True):
            moves = rotary.contour_moves(wires, 25.0, 3.0, "outside", -2.0, 0.5, 5.0, radial_walls=radial)
            self.assertEqual(zone_switches(moves, 100.0), 1, radial)
            self.assertLess([m for m in moves if m[0] == "cut"][0][2], 100.0)


class TestLayout(unittest.TestCase):
    """[13] Y négatifs sans recouvrement : pas d'avertissement ; recouvrement réel : averti."""

    def test_negative_y(self):
        from cam2027.project import wrap

        circ = 2 * math.pi * 25.0
        self.assertEqual([w for w in wrap.check_layout([rect(-30, -25, -10, -5)], 25.0) if w.startswith("drawing Y")],
                         [])
        self.assertEqual([w for w in wrap.check_layout([rect(-30, -10, -10, 10)], 25.0) if w.startswith("drawing Y")],
                         [])
        self.assertTrue([w for w in wrap.check_layout([rect(-30, -10, -10, circ)], 25.0) if w.startswith("drawing Y")])
        self.assertTrue([w for w in wrap.check_layout([rect(-30, 0, -10, circ + 1)], 25.0)
                         if w.startswith("drawing Y")])


class TestWarningText(_Case):
    """[14] avertissements d'une opération enroulée affichés dans la langue de l'interface."""

    def test_french(self):
        from cam2027 import i18n
        from cam2027.project import wrap

        proj = self.make("K2 fr")
        dr = shape_obj(proj, "Rect", rect(-49, 30, 0, 60))
        asm, pre = tool(proj, "6 mm flat end mill")
        op, _rec = proj.add_wrapped_engraving("E", asm, pre, [(dr, [])], -0.5, 0.25)
        rec = proj.registry[op.Name]
        layout = [w for w in rec["warnings"] if w.startswith("drawing X")]
        self.assertEqual(len(layout), 1, rec["warnings"])
        old = i18n.language()
        i18n.set_language("fr")
        try:
            text = wrap.warning_text(rec, layout[0])
        finally:
            i18n.set_language(old)
        self.assertIn("au-delà des bouts du brut rond", text)
        self.assertIn("-52.00", text)
        # recalcul : l'avertissement n'est pas doublé
        proj.compute()
        self.assertEqual(len([w for w in proj.registry[op.Name]["warnings"] if w.startswith("drawing X")]), 1)


class TestVbitReach(_Case):
    """[15] gravure enroulée à la V : largeur réellement coupée à la profondeur, pas le diamètre du corps."""

    def test_vbit_near_end(self):
        proj = self.make("K2 vbit")
        dr = shape_obj(proj, "Rect", rect(-45, 30, 22, 60))
        asm, pre = tool(proj, "60")
        _op, rec = proj.add_wrapped_engraving("E", asm, pre, [(dr, [])], -0.5, 0.25)
        self.assertEqual([w for w in rec["warnings"] if w.startswith("drawing X")], [])
        # à 5 mm de profondeur, la V coupe 0,05 + 5 tan 30° = 2,94 mm autour du trait : -50,94, hors du brut
        dr2 = shape_obj(proj, "Rect2", rect(-48, 30, 22, 60))
        _op, rec = proj.add_wrapped_engraving("E2", asm, pre, [(dr2, [])], -5.0, 1.0)
        self.assertTrue([w for w in rec["warnings"] if w.startswith("drawing X")], rec["warnings"])


if __name__ == "__main__":
    unittest.main()
