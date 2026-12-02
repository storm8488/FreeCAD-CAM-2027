# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6 H2 (C067) : la figurine (58 x 49 x 120 mm) refusée par l'import dans un brut rond Ø50. Mesure : couchée
le long de l'axe A, ses sommets vont à 31,31 mm de l'axe (centre de sa boîte, 29,7 mm au mieux) : elle ne tient
pas dans Ø50 à sa taille réelle, le refus est juste (le « rayon 25,0 » de S4 était celui de la figurine réduite
par « Ajuster la taille au brut », 95,6 x 46,4 x 39,2 mm). L'import et le contrôle 4 axes gardent la même règle
(sommets réels, 1e-6 mm) et proposent maintenant le diamètre de brut qui tient."""

import json
import os
import types
import unittest

import FreeCAD
import Part

from cam2027.project import modelplace

V = FreeCAD.Vector
FIGURINE = os.environ.get("FRAIZ_FIGURINE", r"C:\Users\damou\Documents\fraiz-astra-work\figurine.stl")


def _cyl_x(radius, length=200.0):
    return modelplace.round_stock(types.SimpleNamespace(
        Radius=radius, Height=length, Placement=FreeCAD.Placement(V(-length / 2, 0, 0), FreeCAD.Rotation(V(0, 1, 0), 90))))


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


class TestSuggestedDiameter(unittest.TestCase):
    def setUp(self):
        import numpy

        part = Part.makeBox(58, 49, 120)  # boîte de la figurine, debout dans le fichier
        self.box = part.BoundBox
        self.pts = numpy.array([(v.X, v.Y, v.Z) for v in part.Vertexes], dtype=float)

    def test_best_fit_gives_the_radius_needed(self):
        fit = modelplace.best_fit(self.box, self.pts, _cyl_x(25.0), _spec(_cyl_x(25.0)))
        half_diag = (58 ** 2 + 49 ** 2) ** 0.5 / 2  # 37,96 : couchée le long de X, centrée sur l'axe
        self.assertAlmostEqual(fit["overflow"], half_diag - 25.0, places=6)
        self.assertAlmostEqual(fit["radius"], half_diag, places=6)

    def test_suggested_diameter_fits_both_checks(self):
        from cam2027.project import rotary

        fit = modelplace.best_fit(self.box, self.pts, _cyl_x(25.0), _spec(_cyl_x(25.0)))
        d = modelplace.fitting_diameter(fit["radius"])
        self.assertAlmostEqual(d, 76.0, places=9)  # 75,92 arrondi au dixième supérieur
        big = _cyl_x(d / 2.0)
        again = modelplace.best_fit(self.box, self.pts, big, _spec(big, orientation=fit["orientation"],
                                                                    rotate_z=fit["rotate_z"]))
        self.assertEqual(again["overflow"], 0.0)
        rotary._check_part_in_stock(again["radius"], d / 2.0, "Ébauche 4 axes")  # ne lève pas

    def test_fitting_diameter_rounds_up(self):
        self.assertAlmostEqual(modelplace.fitting_diameter(25.0), 50.0, places=9)
        self.assertAlmostEqual(modelplace.fitting_diameter(31.3127), 62.7, places=9)
        self.assertGreaterEqual(modelplace.fitting_diameter(25.0001), 50.0002)

    def test_rotary_message_suggests_the_diameter(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        with self.assertRaises(UserError) as ctx:
            rotary._check_part_in_stock(31.3127, 25.0, "Ébauche 4 axes")
        text = str(ctx.exception)
        self.assertIn("62.7", text.replace(",", "."))
        self.assertIn("50", text)  # diamètre du brut actuel, pas seulement son rayon

    def test_french_catalog(self):
        from cam2027 import i18n
        from cam2027.gui import importpage  # noqa: F401  (le texte doit exister)
        from cam2027.project import rotary

        with open(os.path.join(os.path.dirname(i18n.__file__), "i18n", "fr.json"), encoding="utf-8") as fp:
            catalog = json.load(fp)
        self.assertIn(rotary.PART_OUT_OF_STOCK, catalog)
        self.assertIn(modelplace.ROUND_TOO_SMALL, catalog)
        self.assertIn("{d}", catalog[modelplace.ROUND_TOO_SMALL])


class TestImportPageMessage(unittest.TestCase):
    """« Ajuster dans le brut rond » de la page d'import : le refus propose le diamètre (page bouchonnée)."""

    def _page(self, radius):
        import numpy

        from cam2027.gui import importpage

        part = Part.makeBox(58, 49, 120)
        cyl = _cyl_x(radius)
        btn = types.SimpleNamespace(setChecked=lambda _on: None, blockSignals=lambda _on: None)
        page = types.SimpleNamespace(
            round=cyl, box=part.BoundBox, orientation="top", rotate_z=0, scale=(1, 1, 1), depth=None, flush=False,
            discard_check=types.SimpleNamespace(isChecked=lambda: False),
            orient_buttons={o: btn for o in modelplace.ORIENTATION_ORDER},
            _pending_size=lambda: False, _show_rotation=lambda _a: None, _refresh=lambda: None,
            _vertices=lambda: numpy.array([(v.X, v.Y, v.Z) for v in part.Vertexes], dtype=float),
            spec=lambda: _spec(cyl))
        return importpage.ImportPage.fit_round, page

    def _shown(self, radius):
        from unittest import mock

        fit_round, page = self._page(radius)
        shown = []
        with mock.patch("cam2027.gui.commands._info", shown.append):
            fit_round(page)
        return shown

    def test_too_small_suggests_the_diameter(self):
        shown = self._shown(25.0)
        self.assertEqual(len(shown), 1)
        self.assertIn("76", shown[0])  # Ø 75,93 arrondi au dixième supérieur

    def test_fitting_stock_says_nothing(self):
        self.assertEqual(self._shown(38.0), [])


@unittest.skipUnless(os.path.exists(FIGURINE), "figurine.stl absente")
class TestFigurine(unittest.TestCase):
    """La vraie figurine de l'utilisateur (289 123 sommets)."""

    @classmethod
    def setUpClass(cls):
        import Mesh
        import numpy

        mesh = Mesh.Mesh(FIGURINE)
        cls.pts = numpy.array(mesh.Topology[0], dtype=float)
        cls.box = mesh.BoundBox

    def test_full_size_refused_at_d50_with_suggestion(self):
        cyl = _cyl_x(25.0)
        fit = modelplace.best_fit(self.box, self.pts, cyl, _spec(cyl))
        self.assertAlmostEqual(fit["overflow"], 6.31, delta=0.01)  # le « 6,31 mm » de la capture M3-012
        self.assertGreater(fit["radius"], 29.0)  # réellement plus grande que Ø50, quel que soit le centrage
        d = modelplace.fitting_diameter(fit["radius"])
        self.assertAlmostEqual(d, 62.7, places=6)
        big = _cyl_x(d / 2.0)
        again = modelplace.best_fit(self.box, self.pts, big, _spec(big, orientation=fit["orientation"],
                                                                    rotate_z=fit["rotate_z"]))
        self.assertEqual(again["overflow"], 0.0)

    def test_fitted_size_accepted_by_import_and_4_axis_check(self):
        from cam2027.project import rotary

        cyl = _cyl_x(25.0)
        fit = modelplace.best_fit(self.box, self.pts, cyl, _spec(cyl))
        spec = _spec(cyl, orientation=fit["orientation"], rotate_z=fit["rotate_z"], scale=fit["scale"])
        size = modelplace.fit_size(self.box, self.pts, spec, spec["stock_bounds"], cyl)
        spec["scale"] = size["scale"]
        placed = _placed(self.box, self.pts, spec)
        b = modelplace.kept_box(placed)
        self.assertEqual(sum(modelplace.overflow_round(b, placed, cyl).values()), 0.0)
        r_part = float(modelplace._radial(placed, cyl)[0].max())
        self.assertLessEqual(r_part, 25.0)
        rotary._check_part_in_stock(r_part, 25.0, "Ébauche 4 axes")  # même règle : accepté
        self.assertAlmostEqual(b.XLength, 95.6, delta=0.1)  # la taille vue dans S4 et M3


if __name__ == "__main__":
    unittest.main()
