# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux C4 (nuit 5) : corrections de l'audit « recto-verso, 4e axe, palpage » (constats 18 à 27)."""

import math
import os
import re
import tempfile
import unittest

import FreeCAD

from cam2027.project.machine import MachineProfile


def machine(**kw):
    return MachineProfile("test", controller="grbl", post_processor="grbl",
                          post_processor_args="--no-show-editor --precision=3", **kw)


PROBE = {"present": True, "tip_diameter_mm": 2.0, "plate_thickness_mm": 0.0, "feed_mm_min": 100.0,
         "travel_mm": 25.0}


def _words(line):
    return dict((a, float(b)) for a, b in re.findall(r"([XYZ])([-+]?[\d.]+)", re.sub(r"\(.*?\)", "", line)))


def run_hole(lines, start, D, tip):
    """Programme de trou exécuté dans un trou rond exact centré en (0, 0) : origine (X, Y) trouvée."""
    R = D / 2.0 - tip / 2.0
    pos, off, rel = list(start), [0.0, 0.0], False
    for line in lines:
        w = _words(line)
        if line.startswith("G91"):
            rel = True
            continue
        if line.startswith("G90"):
            rel = False
            continue
        if line.startswith("G38.2"):
            ax = 0 if "X" in w else 1
            o = pos[1 - ax]
            pos[ax] = math.copysign(math.sqrt(R * R - o * o), w["XY"[ax]])
        elif line.startswith(("G10", "G92")):
            for i, a in enumerate("XY"):
                if a in w:
                    off[i] = pos[i] - w[a]
        elif line.startswith("G0"):
            for i, a in enumerate("XY"):
                if a in w:
                    pos[i] = pos[i] + w[a] if rel else off[i] + w[a]
    return off


def run_corner(lines, s, r=1.0):
    """Coin avant gauche (pièce x >= 0, y >= 0, z <= 0), départ à ``s`` mm des deux bords : « ok », « rapid »
    (rapide descendu sur la pièce), « alarm » (aucun contact, ou palpage lancé palpeur déjà en contact)."""
    p, rel, touching = [float(s), float(s), 10.0], False, False
    for line in lines:
        w = _words(line)
        if line.startswith("G91"):
            rel = True
            continue
        if line.startswith("G90"):
            rel = False
            continue
        over = lambda q: q[0] > -r and q[1] > -r  # bille au-dessus de la pièce
        if line.startswith(("G38.2", "G38.3")):
            if touching:
                return "alarm"  # GRBL : palpeur déjà déclenché au départ d'un palpage
            ax = "XYZ".index(next(iter(w)))
            d = w["XYZ"[ax]]
            if ax == 2:
                new = p[2] + d
                if over(p) and new < r:  # contact avec le dessus
                    p[2], touching = r, True
                    if line.startswith("G38.3"):
                        continue
                elif line.startswith("G38.3"):
                    p[2] = new
                    continue
                touching = False
            else:
                if p[ax] + d > -r:
                    p[ax], touching = -r, False
                else:
                    return "alarm"
        elif line.startswith("G0") and rel:
            new = [p[i] + w.get(a, 0.0) for i, a in enumerate("XYZ")]
            if new[2] < r and over(new):
                return "rapid"
            p, touching = new, False
        elif line.startswith("G0"):  # absolu : le repère fixé est celui de la pièce (bords en 0)
            p = [w.get(a, p[i]) for i, a in enumerate("XYZ")]
    return "ok"


class TestProbeHole(unittest.TestCase):
    """[20] centre de trou : la précision ne dépend plus du point de départ."""

    def test_off_centre_start(self):
        from cam2027.project import probe

        m = machine(probe=dict(PROBE))
        lines = probe.probe_gcode(m, "hole", hole_diameter=10.0)
        for start in ((0.0, 0.0), (0.0, 1.0), (0.0, 2.0), (1.0, 2.0), (0.0, 3.0), (2.0, -2.0)):
            ox, oy = run_hole(lines, start, 10.0, 2.0)
            self.assertLess(math.hypot(ox, oy), 0.05, (start, ox, oy))
        g92 = probe.probe_gcode(m, "hole", hole_diameter=10.0, offset_mode="G92")
        self.assertLess(math.hypot(*run_hole(g92, (0.0, 3.0), 10.0, 2.0)), 0.05)


class TestProbeCorner(unittest.TestCase):
    """[21] coin extérieur : plage de départ écrite, plus de rapide descendu sur la pièce."""

    def test_start_range(self):
        from cam2027.project import probe

        lines = probe.probe_gcode(machine(probe=dict(PROBE)), "corner", corner="front-left")
        self.assertIn("4 to 15 mm inside both edges", lines[0])
        for s in (4.5, 10, 14):
            self.assertEqual(run_corner(lines, s), "ok", s)
        for s in (16, 25, 40):  # trop loin du bord : arrêt sur la pièce, puis alarme (jamais un rapide)
            self.assertEqual(run_corner(lines, s), "alarm", s)
        self.assertEqual(run_corner(lines, 2), "alarm")
        self.assertFalse([l for l in lines if l.startswith("G0 Z-")], lines)


class TestProbeTravel(unittest.TestCase):
    """[27] course courte : le programme de Fraiz ne se signale plus lui-même."""

    def test_own_program_passes(self):
        from cam2027.project import probe

        m = machine(probe=dict(PROBE, travel_mm=6.0))
        for mode, kw in (("z", {}), ("corner", {}), ("inner_corner", {}), ("hole", {"hole_diameter": 30.0})):
            text = "\n".join(probe.probe_gcode(m, mode, **kw))
            self.assertEqual(probe.verify({"probe": probe.analyze(text)}, m), [], mode)
        long_z = "G21\nG54\nM5\nG91\nG38.2 Z-40 F100\nG10 L20 P1 Z0\nG90\n"  # recherche Z plus longue : signalée
        issues = probe.verify({"probe": probe.analyze(long_z)}, m)
        self.assertEqual([lvl for lvl, _m in issues], ["warning"], issues)
        issues = probe.verify({"probe": probe.analyze(long_z.replace("G38.2", "G38.20"))}, m)  # même code écrit autrement
        self.assertEqual([lvl for lvl, _m in issues], ["warning"], issues)


def rotary_machine():
    from cam2027.project.machine import RotaryAxis

    m = machine()
    m.rotary = RotaryAxis(present=True, about="X", center_offset_mm=(0.0, 0.0), positive_direction="right_hand",
                          min_deg=-720.0, max_deg=720.0)
    return m


class _Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def lib(self):
        from cam2027.tools.library import starter_library

        return starter_library()

    def tool(self, lib, name="3 mm flat end mill"):
        t = lib.search(name)[0]
        return lib.assemblies_for_tool(t.id)[0].id, t.presets[0].id


class TestWrapOutsideX(_Case):
    """[22] dessin enroulé qui dépasse un bout du brut rond en X : avertissement (gravure, poche, contour)."""

    def project(self, x0, x1):
        import Part
        from cam2027.project.project import Project

        step = os.path.join(self.tmp, "r.step")
        Part.makeCylinder(15, 60, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0)).exportStep(step)
        lib = self.lib()
        proj = Project.create("wx", lib, rotary_machine())
        self.addCleanup(proj.close)
        part = proj.import_model(step, label="R").objects[0]
        proj.create_job([part], stock={"kind": "cylinder_x", "radius": 20.0, "length": 64.0, "x_start": -2.0,
                                       "center": (0.0, 0.0)})
        V = FreeCAD.Vector
        dr = proj.doc.addObject("Part::Feature", "Unrolled")
        dr.Shape = Part.makePolygon([V(x0, 5, 0), V(x1, 5, 0), V(x1, 40, 0), V(x0, 40, 0), V(x0, 5, 0)])
        proj.doc.recompute()
        return proj, lib, dr

    def test_warned(self):
        from cam2027.project import rotary

        proj, lib, dr = self.project(-30.0, 10.0)
        asm, pre = self.tool(lib)
        _op, rec = proj.add_wrapped_engraving("W", asm, pre, [(dr, [])], -1.0, 0.5)
        self.assertTrue([w for w in rec["warnings"] if w.startswith("drawing X")], rec["warnings"])
        for kind in ("wrap_pocket", "wrap_contour"):
            _o, r2 = rotary.add_operation(proj, kind, kind, asm, pre, base=[(dr, [])], params={"depth": -1.0})
            self.assertTrue([w for w in r2["warnings"] if w.startswith("drawing X")], (kind, r2["warnings"]))

    def test_inside_not_warned(self):
        proj, lib, dr = self.project(5.0, 50.0)
        asm, pre = self.tool(lib)
        _op, rec = proj.add_wrapped_engraving("W", asm, pre, [(dr, [])], -1.0, 0.5)
        self.assertFalse([w for w in rec["warnings"] if w.startswith("drawing")], rec["warnings"])



class TestIndexCentre(_Case):
    """[19] copie tournée d'un index refaite quand le centre de l'axe A change (profil, puis réindexation)."""

    def mach(self, cz):
        m = rotary_machine()
        m.rotary.center_offset_mm = (0.0, cz)
        m.rotary.min_deg, m.rotary.max_deg = -360.0, 360.0
        return m

    def test_copy_follows_centre(self):
        import Part
        from cam2027.project import indexing
        from cam2027.project.project import Project

        step = os.path.join(self.tmp, "bar.step")
        Part.makeBox(80, 30, 30, FreeCAD.Vector(0, -15, -15)).cut(
            Part.makeBox(30, 5, 10, FreeCAD.Vector(25, 10, -5))).exportStep(step)
        lib = self.lib()
        proj = Project.create("idx", lib, self.mach(0.0))
        self.addCleanup(proj.close)
        part = proj.import_model(step, label="Bar").objects[0]
        proj.create_job([part], stock={"kind": "cylinder_x", "radius": 22.0, "length": 84.0, "x_start": -2.0,
                                       "center": (0.0, 0.0)})
        clone = proj.job.Model.Group[0]
        side = ["Face%d" % i for i, f in enumerate(clone.Shape.Faces, 1)
                if f.Surface.__class__.__name__ == "Plane" and abs(f.BoundBox.YMin - 10) < 1e-6
                and abs(f.BoundBox.YMax - 10) < 1e-6 and abs(f.Area - 300) < 1e-3][0]
        asm, pre = self.tool(lib)
        op, _rec = proj.add_operation("pocket2d", "Side", asm, pre, base=[(clone, [side])],
                                      params={"StepDown": 2.0, "StartDepth": 15.0, "FinalDepth": 10.0}, index_deg=90)

        def expected(cz):
            exp = part.Shape.copy()
            exp.transformShape(indexing.rotation_matrix(90, 0.0, cz))
            return exp.BoundBox

        def same(bb, ref):
            return max(abs(a - b) for a, b in zip((bb.YMin, bb.YMax, bb.ZMin, bb.ZMax),
                                                     (ref.YMin, ref.YMax, ref.ZMin, ref.ZMax))) < 1e-6

        copy = op.Base[0][0]
        self.assertTrue(same(copy.Shape.BoundBox, expected(0.0)))
        copy.Label = "Right side"  # renommée par l'utilisateur : toujours refaite
        proj.set_machine(self.mach(5.0))  # le vrai centre de l'axe A, mesuré
        self.assertTrue(same(proj.doc.getObject(copy.Name).Shape.BoundBox, expected(5.0)))
        proj.set_operation_index(op, 0)
        proj.set_operation_index(op, 90)
        self.assertTrue(same(op.Base[0][0].Shape.BoundBox, expected(5.0)))
        # la réindexation seule suffit aussi (profil enregistré sans passer par set_machine)
        proj._machine = self.mach(-3.0)
        proj.set_operation_index(op, 0)
        proj.set_operation_index(op, 90)
        self.assertTrue(same(op.Base[0][0].Shape.BoundBox, expected(-3.0)))
        # copie déjà à jour : pas réaffectée (les opérations qui la référencent ne sont pas à recalculer)
        self.assertEqual(indexing.refresh_rotated(proj.doc, self.mach(-3.0)), 0)



def _app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from cam2027.gui.qt import QtWidgets

        return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    except Exception:
        return None


def two_sided_project(case, xy=15.0):
    import Part
    from cam2027.project.project import Project

    step = os.path.join(case.tmp, "p.step")
    Part.makeBox(60, 40, 15).cut(Part.makeBox(20, 10, 5, FreeCAD.Vector(20, 15, 10))).exportStep(step)
    lib = case.lib()
    proj = Project.create("ts", lib, machine())
    case.addCleanup(proj.close)
    part = proj.import_model(step, label="P").objects[0]
    proj.create_job([part], stock={"kind": "box_margins", "xy": xy, "z_top": 1.0, "z_bottom": 0.0})
    return proj, lib, part


class TestRotaryDialogStepover(_Case):
    """[23] changer de stratégie dans le dialogue rotatif remet le pas (et la passe) de la nouvelle stratégie."""

    def test_values_follow_strategy(self):
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        import Part
        from cam2027.gui.rotarydlg import RotaryDialog
        from cam2027.project.project import Project

        step = os.path.join(self.tmp, "r.step")
        Part.makeCylinder(15, 60, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0)).exportStep(step)
        proj = Project.create("rd", self.lib(), rotary_machine())
        self.addCleanup(proj.close)
        part = proj.import_model(step, label="R").objects[0]
        proj.create_job([part], stock={"kind": "cylinder_x", "radius": 20.0, "length": 64.0, "x_start": -2.0,
                                       "center": (0.0, 0.0)})
        dlg = RotaryDialog(proj, None)
        self.assertEqual(dlg.current_kind(), "wrap_pocket")
        self.assertAlmostEqual(dlg.params()["stepover"], 0.4)
        dlg.kind.setCurrentIndex(dlg.kind.findData("rotary3d"))
        p = dlg.params()
        self.assertAlmostEqual(p["stepover"], 0.5)  # mm, la valeur par défaut de la finition 3D
        self.assertAlmostEqual(p["step_down"], 0.0)  # finition seule, pas d'ébauche non demandée
        dlg.kind.setCurrentIndex(dlg.kind.findData("wrap_pocket"))
        p = dlg.params()
        self.assertAlmostEqual(p["stepover"], 0.4)
        self.assertAlmostEqual(p["step_down"], 0.5)
        dlg2 = RotaryDialog(proj, None, kind="rotary3d")
        dlg2.kind.setCurrentIndex(dlg2.kind.findData("wrap_pocket"))
        self.assertAlmostEqual(dlg2.params()["stepover"], 0.4)
        dlg.deleteLater()
        dlg2.deleteLater()


class TestTwoSidedReopen(_Case):
    """[24] rouvrir le dialogue Recto-verso : repérage enregistré présélectionné, pas de trous en double."""

    def test_reopen(self):
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")
        from cam2027.gui.twosided import TwoSidedDialog
        from cam2027.project import twosided

        proj, _lib, _part = two_sided_project(self)
        ops = lambda: [o.Name for o in twosided.jobs(proj)["A"].Operations.Group]
        d = TwoSidedDialog(proj)
        self.assertEqual(d.registration.currentData(), "corner")
        d.apply()
        self.assertEqual(d.outcome, "created")
        d = TwoSidedDialog(proj)
        self.assertEqual(d.registration.currentData(), "corner")  # plus « goujons » d'office
        d.apply()
        self.assertEqual((d.outcome, twosided.config(proj)["registration"]["kind"], ops()), ("unchanged", "corner", []))
        d = TwoSidedDialog(proj)
        d.registration.setCurrentIndex(d.registration.findData("dowels"))
        d.apply()
        self.assertEqual((d.outcome, len(ops())), ("dowels", 1))
        d = TwoSidedDialog(proj)  # goujons enregistrés : présélectionnés, revalider ne perce rien de plus
        self.assertEqual(d.registration.currentData(), "dowels")
        d.apply()
        self.assertEqual((d.outcome, len(ops())), ("unchanged", 1))
        d = TwoSidedDialog(proj)
        d.depth.setValue(8.0)  # goujons changés : le nouveau jeu remplace l'ancien
        d.apply()
        self.assertEqual((d.outcome, len(ops())), ("dowels", 1))
        self.assertEqual(twosided.config(proj)["registration"]["depth_below"], 8.0)
        self.assertEqual(twosided.config(proj)["registration"]["operation"], ops()[0])
        self.assertEqual(len([k for k, r in proj.registry.items() if r["kind"] == twosided.REG_KIND]), 1)



class TestTwoSidedStockChange(_Case):
    """[18] brut de la face A changé après la mise en recto-verso : face B refaite, export bloqué si décalée."""

    def test_side_b_follows_stock(self):
        from cam2027.project import twosided
        from cam2027.i18n import UserError

        proj, lib, part = two_sided_project(self, xy=5.0)
        twosided.enable(proj, "X")
        proj.set_stock({"kind": "box_margins", "xy": 20.0, "z_top": 3.0, "z_bottom": 0.0})
        js = twosided.jobs(proj)
        a, b = js["A"].Stock.Shape.BoundBox, js["B"].Stock.Shape.BoundBox
        self.assertLess(max(abs(u - v) for u, v in zip((a.XMin, a.XMax, a.YMin, a.YMax, a.ZMin, a.ZMax),
                                                           (b.XMin, b.XMax, b.YMin, b.YMax, b.ZMin, b.ZMax))), 1e-6)
        self.assertEqual(twosided.config(proj)["center"], [(a.XMin + a.XMax) / 2, (a.YMin + a.YMax) / 2,
                                                           (a.ZMin + a.ZMax) / 2])
        fb = [o for o in proj.doc.Objects if o.Name.endswith(twosided.FLIP_SUFFIX)][0].Shape.BoundBox
        pb = part.Shape.BoundBox
        self.assertAlmostEqual(fb.ZMin, a.ZMin + a.ZMax - pb.ZMax, places=6)  # 3..18 avec le nouveau brut
        self.assertAlmostEqual(fb.ZMax, a.ZMin + a.ZMax - pb.ZMin, places=6)
        self.assertEqual(twosided.disable_check(proj), [])
        # face B courante : le brut se change sur la face A
        twosided.set_side(proj, "B")
        with self.assertRaises(UserError):
            proj.set_stock({"kind": "box_margins", "xy": 10.0})
        twosided.set_side(proj, "A")
        # brut décalé par un autre chemin (ancien projet) : export refusé, plus deux fichiers sans message
        asm, pre = self.tool(lib, "6 mm flat end mill")
        proj.add_operation("millface", "Face A", asm, pre)
        import cam2027.project.stock as stockmod

        stockmod.set_stock(js["A"], {"kind": "box_margins", "xy": 8.0, "z_top": 1.0, "z_bottom": 0.0})
        proj.doc.recompute()
        self.assertTrue([lvl for lvl, _m in twosided.disable_check(proj) if lvl == "error"])
        with self.assertRaises(UserError):
            twosided.export(proj, os.path.join(self.tmp, "x.nc"))

    def test_dowels_off_axis(self):
        from cam2027.project import twosided

        proj, lib, _part = two_sided_project(self, xy=15.0)
        twosided.enable(proj, "X")
        asm, pre = self.tool(lib, "6 mm flat end mill")
        twosided.add_dowel_holes(proj, asm, pre)
        self.assertEqual(twosided.disable_check(proj), [])
        proj.set_stock({"kind": "box_margins", "xy": 15.0, "z_top": 1.0, "z_bottom": 0.0})
        self.assertEqual(twosided.disable_check(proj), [])  # même brut : goujons toujours sur l'axe
        proj.set_stock({"kind": "box", "length": 90.0, "width": 80.0, "height": 16.0, "origin": [-15.0, -15.0, 0.0]})
        msgs = [m for lvl, m in twosided.disable_check(proj) if lvl == "error"]
        self.assertTrue(any("dowel" in m for m in msgs), msgs)


class TestFlipGrid(unittest.TestCase):
    """[26] carte de la face A retournée : chaque colonne tombe exactement sous sa place en face B."""

    def test_mirrored_grid(self):
        from cam2027.project import sim, twosided

        np = sim._np()
        for axis in ("X", "Y"):
            for W in (100.0, 100.3, 100.45):
                b = {"xmin": 0.0, "ymin": 0.0, "xmax": W if axis == "Y" else 50.0,
                     "ymax": W if axis == "X" else 50.0, "zmax": 20.0}
                center = ((b["xmin"] + b["xmax"]) / 2, (b["ymin"] + b["ymax"]) / 2, 10.0)
                za = sim.ZMap.from_bounds(b, 0.5)
                zb = twosided.mirror_grid(sim.ZMap.from_bounds(b, 0.5), axis, center, za)
                a = np.zeros((za.nx, za.ny))
                if axis == "X":
                    j = int(np.argmin(abs(za.ys - 5.0)))
                    a[:, j] = 1
                    jb = int(np.argmax(twosided.flip_grid(axis, a)[0]))
                    self.assertAlmostEqual(zb.ys[jb], 2 * center[1] - za.ys[j], places=9, msg=W)
                else:
                    i = int(np.argmin(abs(za.xs - 5.0)))
                    a[i, :] = 1
                    ib = int(np.argmax(twosided.flip_grid(axis, a)[:, 0]))
                    self.assertAlmostEqual(zb.xs[ib], 2 * center[0] - za.xs[i], places=9, msg=W)



class TestRotaryHeightsCull(unittest.TestCase):
    """[25] finition 3D rotative : facettes qui ne portent jamais la boule écartées avant OpenCamLib, mêmes
    hauteurs (mesure : 1,3 à 1,6 fois plus rapide sur la sphère maillée et la figurine de l'audit)."""

    def test_same_heights(self):
        import Mesh
        import Part
        from cam2027.project import rotary
        from cam2027.project.scallop import make_cutter

        np = __import__("numpy")
        shape = Part.makeCylinder(12, 60, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0)).fuse(
            Part.makeSphere(6, FreeCAD.Vector(20, 0, 11))).cut(Part.makeBox(8, 30, 6, FreeCAD.Vector(35, -15, 8)))
        model = rotary.RotaryModel([shape], (0.0, 0.0), deflection=0.05)
        sphere = rotary.RotaryModel.__new__(rotary.RotaryModel)
        m = Mesh.createSphere(15.0, 80)
        pts, facets = m.Topology
        sphere.v = np.array([(p.x, p.y, p.z) for p in pts])
        sphere.f = np.array(facets, dtype=np.int64)
        sphere.y, sphere.z = sphere.v[:, 1], sphere.v[:, 2]
        cutter = make_cutter(6.0, 3.0, 24.0)
        real = rotary._above_floor
        culled = []

        def spy(*args):
            out = real(*args)
            culled.append(int((~out[args[4]]).sum()))
            return out

        for mdl in (model, sphere):
            xs = np.linspace(mdl.v[:, 0].min(), mdl.v[:, 0].max(), 161)
            for theta in (0.0, 0.7, 2.1, 3.9, 5.5):
                try:
                    rotary._above_floor = spy
                    got = mdl.heights(theta, xs, cutter, 3.5)
                    rotary._above_floor = lambda X, yr, zr, f, keep, *a: np.ones(len(f), dtype=bool)
                    ref = mdl.heights(theta, xs, cutter, 3.5)
                finally:
                    rotary._above_floor = real
                self.assertTrue(np.array_equal(np.isnan(got), np.isnan(ref)))
                both = ~np.isnan(ref)
                self.assertLess(float(np.abs(got[both] - ref[both]).max()), 1e-9, theta)
        self.assertGreater(sum(culled), 0)
        xs = np.linspace(model.v[:, 0].min(), model.v[:, 0].max(), 41)
        down = model.heights(0.7, xs[::-1], cutter, 3.5)[::-1]  # points décroissants : même résultat
        up = model.heights(0.7, xs, cutter, 3.5)
        self.assertTrue(np.array_equal(np.isnan(up), np.isnan(down)))
        self.assertLess(float(np.nanmax(np.abs(up - down))), 1e-9)


if __name__ == "__main__":
    unittest.main()
