# SPDX-License-Identifier: LGPL-2.1-or-later
"""[B] Import d'un modèle 3D **dans** le brut existant : orientation initiale, rotation autour de Z, taille
(proportions gardées ou non), position (centrage, profondeur sous le dessus du brut, plan zéro), rejet de ce qui
est sous le plan zéro, dépassements du brut ; le modèle placé devient la pièce du job sans changer le brut.

Fait = boîtes et volumes exacts (à 1e-6 mm) sur une pièce asymétrique repérée, en STEP et en STL ; le plateau
réel de l'utilisateur (``bitTray3030+v7.stl``) placé au centre d'un brut, dessus affleurant."""

import os
import tempfile
import unittest

import FreeCAD
import Mesh
import Part

from cam2027.project import modelplace
from cam2027.project.project import Project
from cam2027.tools.library import starter_library

V = FreeCAD.Vector
TOL = 1e-6
USER_TRAY = r"C:\Users\damou\Downloads\bitTray3030+v7.stl"


def marked_part():
    """Boîte 10 × 20 × 30 (origine au coin) et un plot 2 × 2 × 1 au milieu de sa face avant (y = 0) : la face
    avant se reconnaît après la rotation (le plot est le point le plus haut quand elle regarde vers +Z)."""
    return Part.makeBox(10, 20, 30).fuse(Part.makeBox(2, 1, 2, V(4, -1, 14))).removeSplitter()


def bounds(box):
    return tuple(round(v, 6) for v in (box.XMin, box.XMax, box.YMin, box.YMax, box.ZMin, box.ZMax))


STOCK = {"xmin": 0.0, "xmax": 100.0, "ymin": 0.0, "ymax": 80.0, "zmin": 0.0, "zmax": 25.0}


class TestOrientation(unittest.TestCase):
    def test_each_face_up(self):
        """La face choisie regarde vers +Z ; boîte tournée = boîte de la forme tournée par OpenCascade."""
        normals = {"top": V(0, 0, 1), "bottom": V(0, 0, -1), "front": V(0, -1, 0), "back": V(0, 1, 0),
                   "left": V(-1, 0, 0), "right": V(1, 0, 0)}
        expected = {  # boîte de 0..10 × 0..20 × 0..30 tournée autour de l'origine
            "top": (0, 10, 0, 20, 0, 30), "bottom": (0, 10, -20, 0, -30, 0), "front": (0, 10, 0, 30, -20, 0),
            "back": (0, 10, -30, 0, 0, 20), "left": (0, 30, 0, 20, -10, 0), "right": (-30, 0, 0, 20, 0, 10)}
        box = Part.makeBox(10, 20, 30)
        for name in modelplace.ORIENTATION_ORDER:
            m = modelplace.rotation_matrix(name)
            up = m.multiply(normals[name]) - m.multiply(V(0, 0, 0))
            self.assertLess((up - V(0, 0, 1)).Length, TOL, name)
            self.assertEqual(bounds(modelplace.transform_box(box.BoundBox, m)), expected[name], name)
            self.assertEqual(bounds(box.transformed(m).BoundBox), expected[name], name)

    def test_marked_front_face_up(self):
        """Le plot de la face avant est en haut avec « face avant », en bas avec « dessus » retourné en Y."""
        part = marked_part()
        m = modelplace.rotation_matrix("front")
        top = part.transformed(m)
        bb = top.BoundBox
        self.assertAlmostEqual(bb.ZMax, 1.0, 6)  # plot : 1 mm au-dessus de la face avant posée à Z 0
        bump = [v.Point for v in top.Vertexes if abs(v.Point.z - 1.0) < TOL]
        self.assertEqual(len(bump), 4)
        self.assertAlmostEqual(sum(p.x for p in bump) / 4, 5.0, 6)
        self.assertAlmostEqual(sum(p.y for p in bump) / 4, 15.0, 6)  # z 14..16 -> y 14..16 (y' = z)

    def test_rotation_about_z(self):
        box = Part.makeBox(10, 20, 30).BoundBox
        self.assertEqual(bounds(modelplace.oriented_box(box, "top", 90)), (-20, 0, 0, 10, 0, 30))
        self.assertEqual(bounds(modelplace.oriented_box(box, "top", -90)), (0, 20, -10, 0, 0, 30))
        self.assertEqual(bounds(modelplace.oriented_box(box, "top", 180)), (-10, 0, -20, 0, 0, 30))
        self.assertEqual(bounds(modelplace.oriented_box(box, "top", -180)), (-10, 0, -20, 0, 0, 30))
        # orientation d'abord, puis Z : face avant en haut puis quart de tour
        self.assertEqual(bounds(modelplace.oriented_box(box, "front", 90)), (-30, 0, 0, 10, -20, 0))

    def test_unknown_orientation(self):
        with self.assertRaises(Exception):
            modelplace.rotation("sideways")


class TestScale(unittest.TestCase):
    def test_keep_proportions(self):
        box = Part.makeBox(10, 20, 30).BoundBox
        self.assertEqual(tuple(round(v, 9) for v in modelplace.proportional_size(box, 1, 50)), (25, 50, 75))
        size = modelplace.proportional_size(box, 0, 15)
        self.assertEqual(modelplace.scale_for_size(box, size), (1.5, 1.5, 1.5))

    def test_free_sizes_exact(self):
        """Tailles libres : boîte et volume exacts (transformation générale) ; dessin plat : échelle Z 1."""
        box = Part.makeBox(10, 20, 30)
        m, info = modelplace.placement_matrix(box.BoundBox, {"size": (30, 20, 15), "center": False, "depth": 0}, STOCK)
        self.assertEqual(info["scale"], (3.0, 1.0, 0.5))
        out = box.transformed(m, False, True)
        self.assertEqual(bounds(out.BoundBox), bounds(info["box"]))
        self.assertAlmostEqual(out.BoundBox.XLength, 30, 6)
        self.assertAlmostEqual(out.BoundBox.ZLength, 15, 6)
        self.assertAlmostEqual(out.Volume, 10 * 20 * 30 * 1.5, 4)
        flat = Part.makePlane(10, 20).BoundBox
        self.assertEqual(modelplace.scale_for_size(flat, (20, 40, 5)), (2.0, 2.0, 1.0))
        with self.assertRaises(Exception):
            modelplace.scale_for_size(box.BoundBox, (0, 20, 30))

    def test_size_after_orientation(self):
        """La taille s'entend dans les axes finaux : face gauche en haut, X = 30 devient 60."""
        box = Part.makeBox(10, 20, 30).BoundBox
        m, info = modelplace.placement_matrix(box, {"orientation": "left", "size": (60, 40, 20), "center": False,
                                                    "depth": 0}, STOCK)
        self.assertEqual(info["scale"], (2.0, 2.0, 2.0))
        self.assertAlmostEqual(info["box"].XLength, 60, 9)


class TestPosition(unittest.TestCase):
    def test_default_flush_and_centered(self):
        """Modèle au-dessus de son Z 0 : plan zéro = dessous ; profondeur par défaut = hauteur (dessus affleurant),
        centré sur le brut 100 × 80."""
        box = Part.makeBox(10, 20, 30).BoundBox
        m, info = modelplace.placement_matrix(box, {}, STOCK)
        self.assertEqual(info["depth"], 30)
        self.assertEqual(bounds(info["box"]), (45, 55, 30, 50, -5, 25))
        self.assertEqual(info["zero_z"], -5)
        self.assertEqual(modelplace.overflow(info["box"], STOCK), {"x-": 0, "x+": 0, "y-": 0, "y+": 0, "z-": 5, "z+": 0})

    def test_depth_and_zero_plane_inside(self):
        """Z 0 du fichier dans la hauteur du modèle (-10..20) : c'est le plan zéro, posé à 20 sous le dessus."""
        box = Part.makeBox(10, 20, 30, V(5, 5, -10)).BoundBox
        self.assertEqual(modelplace.zero_plane(box), 0)
        self.assertEqual(modelplace.default_depth(box), 20)
        m, info = modelplace.placement_matrix(box, {"depth": 12.5, "center": False}, STOCK)
        self.assertEqual(bounds(info["box"]), (5, 15, 5, 25, 2.5, 32.5))
        self.assertEqual(info["zero_z"], 12.5)
        self.assertEqual(modelplace.overflow(info["box"], STOCK)["z+"], 7.5)

    def test_model_below_its_zero(self):
        """Le plateau de l'utilisateur est sous son Z 0 (-30..0) : plan zéro = dessus, profondeur par défaut 0."""
        box = FreeCAD.BoundBox(-107, -113, -30, 107, 113, 0)
        self.assertEqual(modelplace.default_depth(box), 0)
        stock = {"xmin": 0, "xmax": 250, "ymin": 0, "ymax": 250, "zmin": 0, "zmax": 40}
        m, info = modelplace.placement_matrix(box, {}, stock)
        self.assertEqual(bounds(info["box"]), (18, 232, 12, 238, 10, 40))

    def test_overflow_mesh(self):
        """Dépassement montré : seulement les parties hors du brut, coupées sur ses faces."""
        mesh = Mesh.Mesh(Part.makeBox(20, 20, 30, V(90, 10, 0)).tessellate(0.01))  # x 90..110, z 0..30
        out = modelplace.overflow_mesh(mesh, STOCK)
        self.assertEqual(bounds(out.BoundBox), (90, 110, 10, 30, 0, 30))  # côté x+ (toute la hauteur) et dessus
        tall = dict(STOCK, zmax=40.0)
        self.assertEqual(bounds(modelplace.overflow_mesh(mesh, tall).BoundBox), (100, 110, 10, 30, 0, 30))
        inside = Mesh.Mesh(Part.makeBox(10, 10, 10, V(5, 5, 5)).tessellate(0.01))
        self.assertEqual(modelplace.overflow_mesh(inside, STOCK).CountFacets, 0)


class _ProjectBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cam2027-aspire-b-")
        self.proj = Project.create("AspireB", starter_library())
        holder = self.proj.doc.addObject("Part::Feature", "Holder")
        holder.Shape = Part.makeBox(5, 5, 5, V(1, 1, 0))
        self.proj.doc.recompute()
        self.proj.create_job([holder], stock={"kind": "box", "length": 100, "width": 80, "height": 25, "origin": [0, 0, 0]})
        self.stock_name = self.proj.job.Stock.Name

    def tearDown(self):
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)

    def write(self, shape, name):
        if name.endswith(".stl"):
            path = os.path.join(self.tmp, name)
            Mesh.Mesh(shape.tessellate(0.01)).write(path)
        else:
            path = os.path.join(self.tmp, name)
            shape.exportStep(path)
        return path

    def place(self, path, **spec):
        box, _mesh = modelplace.read_source(path)
        spec["source_box"] = box
        discard = spec.pop("discard_below", False)
        return self.proj.place_model(path, spec, discard_below=discard)


class TestPlaceInJob(_ProjectBase):
    def test_step_placed_in_job_stock_unchanged(self):
        path = self.write(marked_part(), "marked.step")
        res, clones, info = self.place(path, orientation="front", rotate_z=90, size=(60, 20, 42), depth=10)
        self.assertEqual(len(clones), 1)
        self.assertEqual(self.proj.job.Stock.Name, self.stock_name)  # brut explicite : jamais recréé
        self.assertEqual(bounds(self.proj.job.Stock.Shape.BoundBox), (0, 100, 0, 80, 0, 25))
        self.assertEqual(len(self.proj.job.Model.Group), 2)
        bb = clones[0].Shape.BoundBox
        # face avant en haut puis +90 : 30 × 10 × 21 (plot compris) -> 60 × 20 × 42, échelle 2
        self.assertAlmostEqual(bb.XLength, 60, 5)
        self.assertAlmostEqual(bb.YLength, 20, 5)
        self.assertAlmostEqual(bb.ZLength, 42, 5)
        self.assertAlmostEqual((bb.XMin + bb.XMax) / 2, 50, 5)
        self.assertAlmostEqual((bb.YMin + bb.YMax) / 2, 40, 5)
        # plan zéro = Z 0 du fichier (la face avant, sous le plot) à 10 sous le dessus
        self.assertAlmostEqual(info["zero_z"], 15, 9)
        self.assertAlmostEqual(bb.ZMax, 15 + 2.0, 5)  # plot de 1 mm, échelle Z 2
        self.assertEqual(bounds(bb), bounds(info["box"]))
        self.assertTrue(clones[0].Shape.isValid())

    def test_stl_closed_mesh_solid_and_discard(self):
        """STL fermé : solide placé ; rejet sous le plan zéro : le solide est coupé (volume exact)."""
        path = self.write(Part.makeBox(40, 20, 30, V(0, 0, -10)), "block.stl")
        res, clones, info = self.place(path, depth=5, discard_below=True)
        self.assertEqual(res.kind, "solid")
        shape = clones[0].Shape
        self.assertTrue(shape.Solids)
        self.assertEqual(bounds(shape.BoundBox), (30, 70, 30, 50, 20, 40))  # zéro à 20, dessus à 40
        self.assertAlmostEqual(shape.Volume, 40 * 20 * 20, 3)

    def test_box_around_model_frozen(self):
        """Brut « autour du modèle » : converti en boîte de mêmes dimensions avant l'ajout (sinon il suivrait)."""
        self.proj.set_stock({"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        before = bounds(self.proj.job.Stock.Shape.BoundBox)
        path = self.write(Part.makeBox(30, 30, 10), "far.step")
        res, clones, info = self.place(path, center=False, depth=10)
        self.proj.doc.recompute()
        self.assertEqual(bounds(self.proj.job.Stock.Shape.BoundBox), before)
        self.assertEqual(bounds(clones[0].Shape.BoundBox), (0, 30, 0, 30, -4, 6))

    def test_save_reopen(self):
        path = self.write(Part.makeBox(30, 20, 10), "part.step")
        _res, clones, _info = self.place(path, rotate_z=90)
        expected = bounds(clones[0].Shape.BoundBox)
        out = os.path.join(self.tmp, "b.FCStd")
        self.proj.save(out)
        FreeCAD.closeDocument(self.proj.doc.Name)
        proj = Project.open(out)
        self.assertEqual(len(proj.job.Model.Group), 2)
        self.assertEqual(bounds(proj.job.Model.Group[-1].Shape.BoundBox), expected)
        self.assertEqual(bounds(proj.job.Stock.Shape.BoundBox), (0, 100, 0, 80, 0, 25))

    def test_no_stock_refused(self):
        proj = Project.create("NoStock", starter_library())
        self.assertFalse(proj.has_stock())
        with self.assertRaises(Exception):
            proj.place_model(self.write(Part.makeBox(1, 1, 1), "x.step"), {"source_box": Part.makeBox(1, 1, 1).BoundBox})

    @unittest.skipUnless(os.path.isfile(USER_TRAY), "user tray STL not available")
    def test_user_tray(self):
        """Plateau réel (214 × 226 × 30, sous son Z 0) dans un brut 250 × 250 × 40 : centré, dessus affleurant."""
        self.proj.set_stock({"kind": "box", "length": 250, "width": 250, "height": 40, "origin": [0, 0, 0]})
        box, mesh = modelplace.read_source(USER_TRAY)
        self.assertEqual(bounds(box), (-107, 107, -113, 113, -30, 0))
        res, clones, info = self.proj.place_model(USER_TRAY, {"source_box": box})
        self.assertEqual(len(clones), 1)
        self.assertEqual(bounds(clones[0].Shape.BoundBox), (18, 232, 12, 238, 10, 40))
        self.assertTrue(clones[0].Shape.Solids)


class TestStockFirstThenPlace(unittest.TestCase):
    def test_job_from_stock_dimensions_then_two_bodies_placed_as_one_part(self):
        """[A+B] Job créé par « Dimensions du brut » (sans pièce), puis un STEP de deux corps empilés importé par
        Transformer / Position : une seule pièce fusionnée dans le job (comme l'import direct d'A), brut inchangé."""
        from cam2027.project import jobsetup

        tmp = tempfile.mkdtemp(prefix="cam2027-aspire-ab-")
        proj = Project.create("AspireAB", starter_library())
        try:
            setup = dict(jobsetup.defaults(), length=100, width=80, height=25, datum="front_left")
            jobsetup.create_job(proj, setup)
            self.assertEqual(len(proj.job.Model.Group), 0)
            self.assertTrue(proj.has_stock())
            stock_before = bounds(proj.job.Stock.Shape.BoundBox)
            path = os.path.join(tmp, "stacked.step")
            Part.makeCompound([Part.makeBox(40, 30, 10), Part.makeBox(20, 20, 5, FreeCAD.Vector(10, 5, 10))]).exportStep(path)
            box, _mesh = modelplace.read_source(path)
            res, clones, _info = proj.place_model(path, {"source_box": box})
            self.assertEqual(len(clones), 1, [c.Label for c in clones])
            self.assertEqual(len(proj.job.Model.Group), 1)
            self.assertEqual(len(clones[0].Shape.Solids), 1)
            self.assertEqual(bounds(proj.job.Stock.Shape.BoundBox), stock_before)
        finally:
            for name in list(FreeCAD.listDocuments()):
                FreeCAD.closeDocument(name)


if __name__ == "__main__":
    unittest.main()
