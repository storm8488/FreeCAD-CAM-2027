# SPDX-License-Identifier: LGPL-2.1-or-later
"""« Ajuster la taille au brut » à l'import : plus grande taille, proportions gardées, qui tient dans le brut
(boîte ou rond), sans rien dépasser ; agrandit un petit modèle comme il réduit un grand."""

import types
import unittest

import FreeCAD
import Part

from cam2027.project import modelplace

V = FreeCAD.Vector
STOCK = {"xmin": 0.0, "xmax": 100.0, "ymin": 0.0, "ymax": 50.0, "zmin": 0.0, "zmax": 20.0,
         "length": 100.0, "width": 50.0, "height": 20.0}


def _spec(**kw):
    spec = {"orientation": "top", "rotate_z": 0, "scale": (1.0, 1.0, 1.0), "center": True, "depth": None}
    spec.update(kw)
    return spec


def _placed(box, spec, stock):
    return modelplace.placement_matrix(box, spec, stock)[1]


class TestFitSize(unittest.TestCase):
    def test_big_model_shrinks_to_the_limiting_side(self):
        box = Part.makeBox(200, 40, 10).BoundBox  # X limite : 200 -> 100, facteur 0,5
        fit = modelplace.fit_size(box, None, _spec(), STOCK)
        self.assertAlmostEqual(fit["factor"], 0.5, places=4)
        info = _placed(box, _spec(scale=fit["scale"]), STOCK)
        self.assertEqual(sum(modelplace.overflow(info["box"], STOCK).values()), 0.0)

    def test_small_model_grows_and_keeps_proportions(self):
        box = Part.makeBox(10, 10, 1).BoundBox  # Y limite : 10 -> 50, facteur 5
        fit = modelplace.fit_size(box, None, _spec(), STOCK)
        self.assertAlmostEqual(fit["factor"], 5.0, places=4)
        sx, sy, sz = fit["scale"]
        self.assertAlmostEqual(sx, sy)
        self.assertAlmostEqual(sy, sz)

    def test_current_scale_ratio_is_kept(self):
        box = Part.makeBox(10, 10, 10).BoundBox
        fit = modelplace.fit_size(box, None, _spec(scale=(1.0, 2.0, 1.0)), STOCK)
        self.assertAlmostEqual(fit["scale"][1] / fit["scale"][0], 2.0, places=6)
        self.assertAlmostEqual(fit["factor"], 2.0, places=4)  # Z limite : 10 -> 20 ; Y 20 -> 40

    def test_typed_depth_is_ignored(self):
        box = Part.makeBox(10, 10, 10).BoundBox
        fit = modelplace.fit_size(box, None, _spec(depth=-30.0), STOCK)  # modèle au-dessus du brut : ignoré
        self.assertAlmostEqual(fit["factor"], 2.0, places=4)  # Z : 10 -> 20

    def test_discard_below_zero_counts_only_the_kept_part(self):
        box = FreeCAD.BoundBox(0, 0, -30, 10, 10, 10)  # 30 mm sous Z 0, rejetés
        whole = modelplace.fit_size(box, None, _spec(), STOCK)
        kept = modelplace.fit_size(box, None, _spec(), STOCK, discard=True)
        self.assertAlmostEqual(whole["factor"], 0.5, places=4)  # 40 mm de haut -> 20
        self.assertAlmostEqual(kept["factor"], 2.0, places=4)  # 10 mm gardés -> 20
    def test_discard_with_mesh_points_counts_the_cut_edge(self):
        import numpy

        part = Part.makeBox(10, 10, 40, V(0, 0, -30))  # 30 mm sous Z 0, rejetés
        verts, tris = part.tessellate(0.1)
        pts = numpy.array([(v.x, v.y, v.z) for v in verts], dtype=float)
        fit = modelplace.fit_size(part.BoundBox, pts, _spec(), STOCK, discard=True, facets=numpy.array(tris))
        self.assertAlmostEqual(fit["factor"], 2.0, places=4)  # 10 mm gardés -> 20

    def test_round_stock_fits_around_the_axis(self):
        import numpy

        cyl = modelplace.round_stock(types.SimpleNamespace(
            Radius=40.0, Height=140.0, Placement=FreeCAD.Placement(V(-70, 0, 0), FreeCAD.Rotation(V(0, 1, 0), 90))))
        stock = modelplace.round_stock_bounds(cyl)
        part = Part.makeBox(120, 30, 30)
        pts = numpy.array([(v.X, v.Y, v.Z) for v in part.Vertexes], dtype=float)
        spec = _spec(stock_bounds=stock, axis_z=modelplace.axis_z(cyl))
        fit = modelplace.fit_size(part.BoundBox, pts, spec, stock, cyl)
        # section 30 x 30 : diagonale 42,43 -> 80 (Ø), facteur 1,8856 ; longueur 120 x 1,8856 > 140 : limite 140/120
        self.assertAlmostEqual(fit["factor"], 140.0 / 120.0, places=4)
        m, info = modelplace.placement_matrix(part.BoundBox, dict(spec, scale=fit["scale"]), stock)
        a = m.A
        rot = numpy.array([[a[0], a[1], a[2]], [a[4], a[5], a[6]], [a[8], a[9], a[10]]])
        placed = pts.dot(rot.T) + numpy.array((a[3], a[7], a[11]))
        self.assertEqual(sum(modelplace.overflow_round(info["box"], placed, cyl).values()), 0.0)


if __name__ == "__main__":
    unittest.main()
