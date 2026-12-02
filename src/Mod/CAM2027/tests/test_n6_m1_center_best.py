# SPDX-License-Identifier: LGPL-2.1-or-later
"""[N6 M1] « Centrer au mieux » (projet rotatif, axe A) : la pièce est centrée sur le cercle minimal de ses sommets
autour de l'axe, au lieu du centre de sa boîte (figurine : 31,3 mm de rayon au centre de la boîte, 29,7 mm au
mieux). Seulement au clic ; une étape d'annulation ; la vérification et le diamètre proposé suivent."""

import math
import types
import unittest
import unittest.mock

import FreeCAD
import Part

from cam2027.project import modelplace
from test_nuit4_n3 import _ProjectCase, _app

V = FreeCAD.Vector


def _cyl_x(radius, length=200.0, y=0.0, z=0.0):
    return modelplace.round_stock(types.SimpleNamespace(
        Radius=radius, Height=length,
        Placement=FreeCAD.Placement(V(-length / 2, y, z), FreeCAD.Rotation(V(0, 1, 0), 90))))


def _spec(cyl, **kw):
    spec = {"orientation": "top", "rotate_z": 0, "scale": (1, 1, 1), "center": True, "depth": None,
            "stock_bounds": modelplace.round_stock_bounds(cyl), "axis_z": modelplace.axis_z(cyl)}
    spec.update(kw)
    return spec


def _placed(box, pts, spec):
    import numpy

    m, _info = modelplace.placement_matrix(box, spec, spec["stock_bounds"])
    a = m.A
    rot = numpy.array([[a[0], a[1], a[2]], [a[4], a[5], a[6]], [a[8], a[9], a[10]]])
    return pts.dot(rot.T) + numpy.array((a[3], a[7], a[11]))


def _radius(pts, cyl):
    import numpy

    return float(numpy.hypot(pts[:, 1] - cyl["base"].y, pts[:, 2] - cyl["base"].z).max())


def _bumped():
    """Cylindre d'axe X (rayon 20) avec une bosse en biais (+Y, +Z) : centrer la boîte n'est pas le mieux."""
    import numpy

    shape = Part.makeCylinder(20, 80, V(0, 0, 0), V(1, 0, 0)).fuse(Part.makeBox(20, 20, 20, V(30, 15, 15)))
    v, _f = shape.tessellate(0.01)
    return shape.BoundBox, numpy.array([(p.x, p.y, p.z) for p in v], dtype=float)


class TestMinCircle(unittest.TestCase):
    def check(self, pts, cx, cy, r, places=9):
        c = modelplace.min_circle(pts)
        self.assertAlmostEqual(c[0], cx, places=places)
        self.assertAlmostEqual(c[1], cy, places=places)
        self.assertAlmostEqual(c[2], r, places=places)

    def test_square(self):
        self.check([(0, 0), (2, 0), (2, 2), (0, 2), (1, 1)], 1, 1, math.sqrt(2))

    def test_obtuse_triangle_uses_the_long_side(self):
        self.check([(0, 0), (10, 0), (5, 1)], 5, 0, 5)

    def test_equilateral_triangle(self):
        h = math.sqrt(3) / 2
        self.check([(0, 0), (1, 0), (0.5, h)], 0.5, h / 3, 1 / math.sqrt(3))

    def test_single_point_and_collinear(self):
        self.check([(3, 4)], 3, 4, 0)
        self.check([(0, 0), (1, 1), (2, 2), (5, 5)], 2.5, 2.5, 2.5 * math.sqrt(2))

    def test_random_points_against_brute_force(self):
        import itertools
        import numpy

        rng = numpy.random.RandomState(7)
        for _trial in range(5):
            p = rng.normal(size=(25, 2)) * rng.uniform(1, 50)
            cands = [modelplace._circle2(a, b) for a, b in itertools.combinations(p, 2)]
            cands += [modelplace._circle3(a, b, c) for a, b, c in itertools.combinations(p, 3)]
            ok = [c for c in cands if (numpy.hypot(p[:, 0] - c[0], p[:, 1] - c[1]) <= c[2] * (1 + 1e-9) + 1e-9).all()]
            best = min(ok, key=lambda c: c[2])
            got = modelplace.min_circle(p)
            self.assertAlmostEqual(got[2], best[2], places=7)

    def test_many_points_on_a_known_circle(self):
        import numpy

        rng = numpy.random.RandomState(1)
        a = rng.uniform(0, 2 * math.pi, 300000)
        r = 30.0 * numpy.sqrt(rng.uniform(0, 1, 300000))
        p = numpy.stack((7 + r * numpy.cos(a), -3 + r * numpy.sin(a)), axis=1)
        p = numpy.vstack((p, [(37, -3), (-23, -3), (7, 27)]))  # trois points sur le cercle de rayon 30
        self.check(p, 7, -3, 30, places=6)


class TestPlacementShift(unittest.TestCase):
    def setUp(self):
        self.cyl = _cyl_x(25.0)
        self.box, self.pts = _bumped()

    def test_no_shift_without_the_click(self):
        """(a) sans le clic, rien ne change : spec sans décalage = placement d'avant ; best_fit / fit_size n'en
        ajoutent pas."""
        spec = _spec(self.cyl)
        m0, _i = modelplace.placement_matrix(self.box, spec, spec["stock_bounds"])
        m1, _i = modelplace.placement_matrix(self.box, dict(spec, axis_shift=None), spec["stock_bounds"])
        self.assertEqual(tuple(m0.A), tuple(m1.A))
        self.assertIsNone(modelplace.best_fit(self.box, self.pts, self.cyl, spec)["axis_shift"])
        self.assertIsNone(modelplace.fit_size(self.box, self.pts, spec, spec["stock_bounds"], self.cyl)["axis_shift"])

    def test_after_centring_max_radius_is_the_min_circle(self):
        """(b) après « Centrer au mieux », le plus loin des sommets est au rayon du cercle minimal, plus petit
        qu'avec le centrage de la boîte."""
        spec = _spec(self.cyl)
        before = _placed(self.box, self.pts, spec)
        shift, r = modelplace.axis_center_shift(before, self.cyl)
        self.assertAlmostEqual(shift.x, 0.0, places=12)
        after = _placed(self.box, self.pts, dict(spec, axis_shift=(shift.x, shift.y, shift.z)))
        self.assertAlmostEqual(_radius(after, self.cyl), r, places=6)
        self.assertLess(r, _radius(before, self.cyl) - 0.5)
        c = modelplace.min_circle(after[:, 1:])
        self.assertAlmostEqual(c[0], 0.0, places=6)
        self.assertAlmostEqual(c[1], 0.0, places=6)

    def test_fit_check_and_diameter_use_the_new_placement(self):
        spec = _spec(self.cyl)
        shift, r = modelplace.axis_center_shift(_placed(self.box, self.pts, spec), self.cyl)
        centred = dict(spec, axis_shift=(shift.x, shift.y, shift.z))
        cyl = _cyl_x(r + 0.01)  # tient centré au mieux, pas centré sur la boîte
        centred["stock_bounds"] = spec_b = modelplace.round_stock_bounds(cyl)
        fit = modelplace.best_fit(self.box, self.pts, cyl, centred)
        self.assertEqual(fit["overflow"], 0.0)
        self.assertEqual(fit["axis_shift"], centred["axis_shift"])
        plain = modelplace.best_fit(self.box, self.pts, cyl, dict(spec, stock_bounds=spec_b))
        self.assertGreater(plain["overflow"], 0.0)
        # trop petit : le diamètre proposé est celui de la pose centrée au mieux
        small = _cyl_x(15.0)
        fit = modelplace.best_fit(self.box, self.pts, small,
                                  dict(centred, stock_bounds=modelplace.round_stock_bounds(small)))
        self.assertAlmostEqual(fit["radius"], r, places=6)

    def test_fit_size_keeps_the_best_centre(self):
        spec = _spec(self.cyl)
        shift, r = modelplace.axis_center_shift(_placed(self.box, self.pts, spec), self.cyl)
        centred = dict(spec, axis_shift=(shift.x, shift.y, shift.z))
        fit = modelplace.fit_size(self.box, self.pts, centred, spec["stock_bounds"], self.cyl)
        after = _placed(self.box, self.pts, dict(centred, scale=fit["scale"], axis_shift=fit["axis_shift"]))
        self.assertAlmostEqual(_radius(after, self.cyl), 25.0, places=4)
        self.assertAlmostEqual(fit["factor"], 25.0 / r, places=4)


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestImportPage(unittest.TestCase):
    """La page d'import d'un projet rotatif : pas de décalage à l'ouverture ni après « Ajuster » ; le bouton centre ;
    une autre orientation l'oublie."""

    def setUp(self):
        import Mesh
        import MeshPart

        self.cyl = _cyl_x(40.0)
        shape = Part.makeCylinder(20, 80, V(0, 0, 0), V(1, 0, 0)).fuse(Part.makeBox(20, 20, 20, V(30, 15, 15)))
        self.mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.05)
        self.assertIsInstance(self.mesh, Mesh.Mesh)
        stock = types.SimpleNamespace(Radius=40.0, Height=200.0, Placement=FreeCAD.Placement(
            V(-100, 0, 0), FreeCAD.Rotation(V(0, 1, 0), 90)))
        self.proj = types.SimpleNamespace(
            has_job=True, job=types.SimpleNamespace(Stock=stock), doc=None,
            stock_bounds=lambda: modelplace.round_stock_bounds(self.cyl))

    def _page(self):
        from cam2027.gui import importpage

        return importpage.ImportPage(self.proj, "bumped.stl", self.mesh.BoundBox, self.mesh)

    def test_click_only(self):
        page = self._page()
        try:
            self.assertIsNone(page.axis_shift)  # ouverture (« fit_round » automatique) : centrage de la boîte
            page.fit_size()
            self.assertIsNone(page.axis_shift)
            before = _radius(page._placed_points(page.placement()[0]), self.cyl)
            page.center_best_button.click()
            self.assertIsNotNone(page.axis_shift)
            pts = page._placed_points(page.placement()[0])
            r = modelplace.min_circle(pts[:, 1:])[2]
            self.assertAlmostEqual(_radius(pts, self.cyl), r, places=6)
            self.assertLess(r, before - 0.1)
            page.orient_buttons["bottom"].setChecked(True)  # autre pose : centrage de la boîte, comme avant
            self.assertIsNone(page.axis_shift)
        finally:
            page._remove_preview()
            page.deleteLater()


class TestProjectCentring(_ProjectCase):
    """Après l'import (refus du contrôle 4 axes) : « Centrer au mieux » déplace la pièce, une étape d'annulation."""

    def setUp(self):
        super(TestProjectCentring, self).setUp()
        from cam2027.project import jobsetup

        self.proj.set_stock({"kind": "cylinder_x", "radius": 25.0, "length": 120.0, "x_start": -10.0,
                             "center": (5.0, 7.0)})
        jobsetup.write(self.proj, dict(jobsetup.defaults(), kind="cylinder_x", project_type="rotary", radius=25.0))
        self.proj.doc.UndoMode = 1
        self.cyl = modelplace.round_stock(self.proj.job.Stock)

    def _part_radius(self):
        import numpy

        pts = numpy.concatenate([modelplace.part_points(o.Shape) for o in self._parts()])
        return _radius(pts, self.cyl), pts

    def _parts(self):
        from cam2027.project.rotary import part_objects

        return part_objects(self.proj)

    def test_centre_then_undo(self):
        from cam2027.project import undo

        before = [FreeCAD.Placement(o.Placement) for o in self._parts()]
        r0, _p = self._part_radius()
        with undo.transaction(self.proj.doc, "Centre at best on the A axis"):
            r = modelplace.center_on_axis(self.proj)
        r1, pts = self._part_radius()
        self.assertAlmostEqual(r1, r, places=6)
        self.assertAlmostEqual(r, modelplace.min_circle(pts[:, 1:] - (5.0, 7.0))[2], places=6)
        self.assertLess(r, r0 - 1.0)  # boîte 60 x 40 x 10 au coin de l'origine, loin de l'axe (5, 7)
        self.proj.doc.undo()
        for o, p in zip(self._parts(), before):
            self.assertTrue(o.Placement.isSame(p, 1e-9))

    @unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
    def test_refusal_buttons(self):
        """La fenêtre de refus propose « Centrer au mieux » à côté de « Agrandir le brut » ; OK ne bouge rien."""
        from cam2027.gui import commands
        from cam2027.i18n import UserError
        from cam2027.project.rotary import PART_OUT_OF_STOCK

        exc = UserError(PART_OUT_OF_STOCK, op="4-axis roughing", r=40.0, s=25.0, sd=50.0, d=80.0)
        before = [FreeCAD.Placement(o.Placement) for o in self._parts()]

        def run(label):
            shown = {}

            def fake_exec(box):
                shown["buttons"] = [b.text() for b in box.buttons()]
                target = next(b for b in box.buttons() if any(k in b.text() for k in label)) if label else \
                    box.button(commands.QtWidgets.QMessageBox.Ok)
                target.click()
                return 0

            with unittest.mock.patch.object(commands, "exec_dialog", side_effect=fake_exec), \
                    unittest.mock.patch.object(commands, "_info") as info, \
                    unittest.mock.patch.object(commands.FreeCADGui, "getMainWindow", create=True, return_value=None):
                done = commands._warn_failed(self.proj, exc)
            return done, shown, info

        done, shown, _info = run(None)
        self.assertFalse(done)
        self.assertTrue(any("A axis" in t or "axe A" in t for t in shown["buttons"]), shown)
        for o, p in zip(self._parts(), before):
            self.assertTrue(o.Placement.isSame(p, 1e-9))  # (a) pas de clic : rien ne bouge
        done, _shown, info = run(("A axis", "axe A"))
        self.assertTrue(done)
        info.assert_called_once()
        r1, pts = self._part_radius()
        self.assertAlmostEqual(r1, modelplace.min_circle(pts[:, 1:] - (5.0, 7.0))[2], places=6)
        self.proj.doc.undo()  # une seule étape
        for o, p in zip(self._parts(), before):
            self.assertTrue(o.Placement.isSame(p, 1e-9))


if __name__ == "__main__":
    unittest.main()
