# SPDX-License-Identifier: LGPL-2.1-or-later
"""Import dans un brut rond : modèle long (figurine 58 x 49 x 120, debout dans le fichier) qu'on ne pouvait pas
faire tenir dans le brut du 4e axe. « Dessus » le mettait en travers du cylindre, et même couché il était posé au
ras du dessus, décalé de l'axe : il dépassait autour de l'axe."""

import types
import unittest

import FreeCAD
import Part

from cam2027.project import modelplace

V = FreeCAD.Vector


def _cyl(base, rotation, radius, height):
    return modelplace.round_stock(types.SimpleNamespace(Radius=radius, Height=height,
                                                        Placement=FreeCAD.Placement(base, rotation)))


def _points(shape):
    import numpy

    return numpy.array([(v.X, v.Y, v.Z) for v in shape.Vertexes], dtype=float)


class TestRoundFit(unittest.TestCase):
    def setUp(self):
        # figurine : boîte debout de 58 x 49 x 120 posée sur Z 0, comme le STL de l'utilisateur
        self.part = Part.makeBox(58, 49, 120)
        self.box = self.part.BoundBox
        self.pts = _points(self.part)
        # brut du 4e axe : cylindre R 40 x 140, axe X à (Y 0, Z 0)
        self.cyl_x = _cyl(V(-70, 0, 0), FreeCAD.Rotation(V(0, 1, 0), 90), 40.0, 140.0)

    def _spec(self, cyl, **kw):
        spec = {"orientation": "top", "rotate_z": 0, "scale": (1, 1, 1), "center": True, "depth": None,
                "stock_bounds": modelplace.round_stock_bounds(cyl), "axis_z": modelplace.axis_z(cyl)}
        spec.update(kw)
        return spec

    def _over(self, cyl, spec):
        import numpy

        m, info = modelplace.placement_matrix(self.box, spec, spec["stock_bounds"])
        a = m.A
        rot = numpy.array([[a[0], a[1], a[2]], [a[4], a[5], a[6]], [a[8], a[9], a[10]]])
        placed = self.pts.dot(rot.T) + numpy.array((a[3], a[7], a[11]))
        return modelplace.overflow_round(info["box"], placed, cyl), info

    def test_lying_model_centred_on_the_axis(self):
        """Couché le long de X : centré en Y et en Z sur l'axe, aucun dépassement (diagonale 76 mm < Ø 80)."""
        over, info = self._over(self.cyl_x, self._spec(self.cyl_x, orientation="left"))
        b = info["box"]
        self.assertAlmostEqual((b.ZMin + b.ZMax) / 2, 0.0, places=6)
        self.assertAlmostEqual((b.YMin + b.YMax) / 2, 0.0, places=6)
        self.assertEqual({k: v for k, v in over.items() if v}, {})

    def test_best_fit_lays_the_model_along_the_axis(self):
        fit = modelplace.best_fit(self.box, self.pts, self.cyl_x, self._spec(self.cyl_x))
        self.assertEqual(fit["overflow"], 0.0)
        self.assertIsNone(fit["depth"])
        b = modelplace.oriented_box(self.box, fit["orientation"], fit["rotate_z"])
        self.assertAlmostEqual(b.XLength, 120.0, places=6)  # le grand côté le long de l'axe du cylindre

    def test_best_fit_without_axis_in_spec(self):
        """Appel direct sans ``axis_z`` : l'axe est lu sur le cylindre (6,91 mm de dépassement annoncés à tort)."""
        fit = modelplace.best_fit(self.box, self.pts, self.cyl_x, {})
        self.assertEqual(fit["overflow"], 0.0)

    def test_discard_below_zero_keeps_the_part(self):
        """Rejet sous le plan zéro coché : une pose qui rejette toute la pièce n'est jamais choisie, la moins rognée
        l'emporte (vu : « Ajuster » choisissait une pose où le plan zéro passait sur le dessus, pièce vide)."""
        import numpy

        spec = self._spec(self.cyl_x)
        fit = modelplace.best_fit(self.box, self.pts, self.cyl_x, spec, discard=True)
        self.assertEqual(fit["overflow"], 0.0)
        m, info = modelplace.placement_matrix(self.box, dict(spec, **fit), spec["stock_bounds"])
        a = m.A
        rot = numpy.array([[a[0], a[1], a[2]], [a[4], a[5], a[6]], [a[8], a[9], a[10]]])
        placed = self.pts.dot(rot.T) + numpy.array((a[3], a[7], a[11]))
        self.assertEqual(int((placed[:, 2] >= info["zero_z"] - 1e-9).sum()), len(self.pts))  # rien de rejeté

    def test_scale_follows_the_file_axes(self):
        """Pièce réduite sur X seul (29 x 49 x 120) puis ajustée : couchée, elle reste 29 x 49 x 120 (vu : 60 x 58
        x 49, le facteur restait sur l'axe X du projet)."""
        fit = modelplace.best_fit(self.box, self.pts, self.cyl_x, self._spec(self.cyl_x, scale=(0.5, 1.0, 1.0)))
        spec = self._spec(self.cyl_x, **fit)
        _m, info = modelplace.placement_matrix(self.box, spec, spec["stock_bounds"])
        b = info["box"]
        self.assertEqual(sorted(round(v, 6) for v in (b.XLength, b.YLength, b.ZLength)), [29.0, 49.0, 120.0])
        self.assertAlmostEqual(b.XLength, 120.0, places=6)
        self.assertEqual(modelplace.carry_scale((0.5, 1, 1), ("top", 0), ("left", 0)), (1.0, 1.0, 0.5))

    def test_fitting_pose_and_typed_depth_kept(self):
        """Une pose qui tient déjà ne bouge pas, profondeur saisie comprise ; -180° reste -180°."""
        cyl_z = _cyl(V(0, 0, -130), FreeCAD.Rotation(), 40.0, 130.0)
        fit = modelplace.best_fit(self.box, self.pts, cyl_z, self._spec(cyl_z, rotate_z=-180, depth=125.0))
        self.assertEqual((fit["orientation"], fit["rotate_z"], fit["depth"], fit["overflow"]), ("top", -180, 125.0, 0.0))

    def test_best_fit_keeps_an_upright_model_in_a_vertical_cylinder(self):
        cyl_z = _cyl(V(0, 0, -130), FreeCAD.Rotation(), 40.0, 130.0)
        self.assertIsNone(modelplace.axis_z(cyl_z))
        fit = modelplace.best_fit(self.box, self.pts, cyl_z, self._spec(cyl_z))
        self.assertEqual((fit["orientation"], fit["rotate_z"], fit["overflow"]), ("top", 0, 0.0))  # gardée

    def test_best_fit_reports_what_still_sticks_out(self):
        small = _cyl(V(-70, 0, 0), FreeCAD.Rotation(V(0, 1, 0), 90), 30.0, 140.0)
        fit = modelplace.best_fit(self.box, self.pts, small, self._spec(small))
        self.assertAlmostEqual(fit["overflow"], (49 ** 2 + 58 ** 2) ** 0.5 / 2 - 30.0, places=3)

    def test_box_stock_unchanged(self):
        """Brut boîte : dessus du modèle au ras du dessus du brut, comme avant."""
        stock = {"xmin": -100, "xmax": 100, "ymin": -100, "ymax": 100, "zmin": -150, "zmax": 0}
        _m, info = modelplace.placement_matrix(self.box, {"axis_z": None}, stock)
        self.assertAlmostEqual(info["box"].ZMax, 0.0, places=9)


class TestMeshSurfaceInChunks(unittest.TestCase):
    """Gros maillage importé en surface 3D : converti par blocs (l'interface reprend la main entre deux blocs ;
    d'un bloc, 578 000 triangles figeaient Fraiz 35 s, fermé par Windows), mêmes faces que d'un seul bloc."""

    def test_same_faces_as_one_block(self):
        import Mesh
        from cam2027.project import importers

        mesh = Mesh.createSphere(10.0, 40)
        points, facets = mesh.Topology
        one = Part.Shape()
        one.makeShapeFromMesh((points, facets), 0.05, False)
        old = importers.MESH_SURFACE_CHUNK
        importers.MESH_SURFACE_CHUNK = 300
        try:
            chunked = importers._surface_from_topology(points, facets, 0.05)
        finally:
            importers.MESH_SURFACE_CHUNK = old
        self.assertGreater(len(facets), 3 * 300)
        self.assertEqual(len(chunked.Faces), len(one.Faces))
        self.assertAlmostEqual(chunked.Area, one.Area, places=6)
        self.assertTrue(chunked.BoundBox.isInside(one.BoundBox.Center))


class TestFreeAngle(unittest.TestCase):
    """[F1 nuit 5] Rotation à angle libre autour de Z et dépassement compté sur ce qui est gardé."""

    def setUp(self):
        self.part = Part.makeBox(58, 49, 120)
        self.box = self.part.BoundBox
        self.pts = _points(self.part)

    def test_free_angle_box_from_the_points(self):
        """Disque de rayon 20 tourné de 45° : 40 de large (les coins de sa boîte donnaient 56,6)."""
        import math

        import numpy

        a = numpy.linspace(0, 2 * math.pi, 361)
        pts = numpy.stack([20 * numpy.cos(a), 20 * numpy.sin(a), numpy.zeros_like(a)], axis=1)
        pts = numpy.concatenate([pts, pts + (0, 0, 10)])
        box = FreeCAD.BoundBox(-20, -20, 0, 20, 20, 10)
        stock = {"xmin": -100, "xmax": 100, "ymin": -100, "ymax": 100, "zmin": -50, "zmax": 0}
        _m, info = modelplace.placement_matrix(box, {"rotate_z": 45, "points": pts}, stock)
        self.assertAlmostEqual(info["box"].XLength, 40.0, places=3)
        self.assertAlmostEqual(info["box"].ZMax, 0.0, places=9)
        _m, info = modelplace.placement_matrix(box, {"rotate_z": 45}, stock)  # sans les points : les coins
        self.assertAlmostEqual(info["box"].XLength, 40 * 2 ** 0.5, places=6)
        _m, info = modelplace.placement_matrix(box, {"rotate_z": 90, "points": pts}, stock)  # quart : la boîte
        self.assertAlmostEqual(info["box"].XLength, 40.0, places=9)

    def test_fit_keeps_a_free_angle_that_fits(self):
        cyl_z = _cyl(V(0, 0, -130), FreeCAD.Rotation(), 40.0, 130.0)
        spec = {"orientation": "top", "rotate_z": 30.0, "points": self.pts,
                "stock_bounds": modelplace.round_stock_bounds(cyl_z), "axis_z": None}
        fit = modelplace.best_fit(self.box, self.pts, cyl_z, spec)
        self.assertEqual((fit["orientation"], fit["rotate_z"], fit["overflow"]), ("top", 30.0, 0.0))

    def test_fit_leaves_a_free_angle_that_does_not_fit(self):
        cyl_x = _cyl(V(-70, 0, 0), FreeCAD.Rotation(V(0, 1, 0), 90), 40.0, 140.0)
        spec = {"orientation": "top", "rotate_z": 30.0, "points": self.pts,
                "stock_bounds": modelplace.round_stock_bounds(cyl_x), "axis_z": modelplace.axis_z(cyl_x)}
        fit = modelplace.best_fit(self.box, self.pts, cyl_x, spec)
        self.assertEqual(fit["overflow"], 0.0)
        self.assertIn(fit["rotate_z"], modelplace.ROTATIONS_Z)

    def test_carry_scale_free_angle(self):
        self.assertEqual(modelplace.carry_scale((0.5, 1, 1), ("top", 30.0), ("left", 0)), (1.0, 1.0, 0.5))
        self.assertEqual(modelplace.carry_scale((0.5, 1, 1), ("top", 0), ("top", 30.0)), (0.5, 1.0, 1.0))

    def test_carry_scale_at_45_degrees(self):
        """Relecture : à -135°, X et Y finaux sont aussi près de X du fichier ; l'échelle (0,5 ; 1 ; 1) revenait
        (1 ; 1 ; 1)."""
        self.assertEqual(modelplace.carry_scale((0.5, 1, 1), ("top", -135.0), ("top", -135.0)), (0.5, 1.0, 1.0))
        self.assertEqual(sorted(modelplace.carry_scale((0.5, 1, 1), ("top", 45.0), ("top", 0))), [0.5, 1.0, 1.0])

    def test_best_fit_free_angle_without_points_in_spec(self):
        """Relecture : ``best_fit`` prend ses ``points`` pour un angle libre même absents de ``spec``."""
        bar = Part.makeBox(100, 10, 10, V(-50, -5, -5))
        bar.rotate(V(0, 0, 0), V(0, 0, 1), 45)  # barre dessinée à 45° dans le fichier, redressée à -45°
        pts = _points(bar)
        cyl_x = _cyl(V(-51, 0, 0), FreeCAD.Rotation(V(0, 1, 0), 90), 8.0, 102.0)
        spec = {"rotate_z": -45.0, "stock_bounds": modelplace.round_stock_bounds(cyl_x), "axis_z": 0.0}
        fit = modelplace.best_fit(bar.BoundBox, pts, cyl_x, spec)
        self.assertEqual((fit["rotate_z"], fit["overflow"]), (-45.0, 0.0))

    def test_kept_points_include_the_cut_edge(self):
        """Triangle pointe en haut (Z 10), base à Z -10 sur 100 de large, coupé à Z 0 : 50 de large gardés."""
        import numpy

        pts = numpy.array([(0, 0, 10), (-50, 0, -10), (50, 0, -10)], dtype=float)
        kept = modelplace.kept_points(pts, numpy.array([(0, 1, 2)]), 0.0)
        box = modelplace.kept_box(kept)
        self.assertAlmostEqual(box.XLength, 50.0, places=9)
        self.assertAlmostEqual(box.ZMin, 0.0, places=9)
        self.assertEqual(len(modelplace.kept_points(pts, None, 0.0)), 1)  # sans triangles : sommets seuls
        self.assertIsNone(modelplace.kept_box(modelplace.kept_points(pts, None, 20.0)))

    def test_overflow_counts_only_what_is_kept(self):
        """Bloc 40 x 40 au-dessus de Z 0 et plaque 300 x 300 dessous, brut 200 x 200 : la plaque rejetée ne
        dépasse plus (« Dépasse du brut » la comptait : X/Y ± 50)."""
        import numpy

        block, plate = Part.makeBox(40, 40, 50, V(-20, -20, 0)), Part.makeBox(300, 300, 4, V(-150, -150, -5))
        pts = numpy.concatenate([_points(block), _points(plate)])
        stock = {"xmin": -100, "xmax": 100, "ymin": -100, "ymax": 100, "zmin": -60, "zmax": 0}
        m, info = modelplace.placement_matrix(Part.makeCompound([block, plate]).BoundBox, {}, stock)
        a = m.A
        rot = numpy.array([[a[0], a[1], a[2]], [a[4], a[5], a[6]], [a[8], a[9], a[10]]])
        placed = pts.dot(rot.T) + numpy.array((a[3], a[7], a[11]))
        self.assertEqual(modelplace.overflow(info["box"], stock)["x+"], 50.0)
        kept = modelplace.kept_box(modelplace.kept_points(placed, None, info["zero_z"]))
        self.assertEqual({k: v for k, v in modelplace.overflow(kept, stock).items() if v}, {})

    def test_best_fit_discard_ignores_the_discarded_part_along_the_axis(self):
        """Brut du 4e axe : une plaque longue sous le plan zéro, rejetée, ne compte plus aux bouts de l'axe."""
        import numpy

        cyl_x = _cyl(V(-70, 0, 0), FreeCAD.Rotation(V(0, 1, 0), 90), 40.0, 140.0)
        block, plate = Part.makeBox(100, 20, 20, V(-50, -10, 0)), Part.makeBox(400, 20, 2, V(-200, -10, -3))
        pts = numpy.concatenate([_points(block), _points(plate)])
        box = Part.makeCompound([block, plate]).BoundBox
        spec = {"orientation": "top", "rotate_z": 0, "stock_bounds": modelplace.round_stock_bounds(cyl_x),
                "axis_z": modelplace.axis_z(cyl_x), "depth": 50.0}  # bloc centré sur l'axe
        fit = modelplace.best_fit(box, pts, cyl_x, spec, discard=True)
        self.assertEqual((fit["orientation"], fit["rotate_z"], fit["overflow"]), ("top", 0, 0.0))


if __name__ == "__main__":
    unittest.main()
