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


if __name__ == "__main__":
    unittest.main()
