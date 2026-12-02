# SPDX-License-Identifier: LGPL-2.1-or-later
"""[N6 R1] Constats Astra du tour W3 (souris), projet rotatif :

- C127 : figurine importée, « Brut et montage » rouvert gardait bien « Rotatif (axe A) », mais le cadre de focus
  était sur « Simple face » (premier bouton) et se lisait comme le choix. Le focus va au bouton coché.
- C125 : page d'import, la pièce dépasse du brut rond (R +4,71 mm) : « Agrandir le brut à Ø… » est proposé sur la
  page, comme dans la fenêtre de refus du contrôle 4 axes (K3)."""

import os
import tempfile
import unittest

import FreeCAD
import Part

from cam2027.project import jobsetup, modelplace
from cam2027.project.project import Project
from cam2027.tools.library import starter_library
from test_aspire_a import machine
from test_n6_r1_stock import _place_spec
from test_nuit4_n3 import _app

V = FreeCAD.Vector


def _stl(tmp, shape, name):
    import Mesh
    import MeshPart

    mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.05)
    path = os.path.join(tmp, name)
    Mesh.Mesh(mesh).write(path)
    return path


class _RotaryCase(unittest.TestCase):
    """Projet rotatif créé d'abord (barre Ø50 x 200 sur l'axe A), comme le tour W3."""

    @classmethod
    def setUpClass(cls):
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
        cls.tmp = tempfile.mkdtemp(prefix="cam2027-r1-")

    def setUp(self):
        self.proj = Project.create("R1 %s" % self.id().split(".")[-1], starter_library(), machine())
        self.addCleanup(self.proj.close)
        self.setup = dict(jobsetup.defaults(), project_type="rotary", kind="cylinder_x", radius=25.0, length=200.0)
        jobsetup.create_job(self.proj, self.setup, axis_center=(0.0, 0.0))
        self.proj.doc.UndoMode = 1


class TestRotaryTypeKept(_RotaryCase):
    def _import(self):
        path = _stl(self.tmp, Part.makeCylinder(15, 80, V(0, 0, 0), V(1, 0, 0)), "r1-bar.stl")
        box, _mesh = modelplace.read_source(path)
        cyl = modelplace.round_stock(self.proj.job.Stock)
        spec = dict(_place_spec(self.proj, box), stock_bounds=modelplace.round_stock_bounds(cyl),
                    axis_z=modelplace.axis_z(cyl))
        _res, clones, _info = self.proj.place_model(path, spec)
        self.assertTrue(clones)

    def test_type_stays_rotary_after_the_import(self):
        self._import()
        self.assertEqual(jobsetup.read(self.proj)["project_type"], "rotary")
        self.assertTrue(jobsetup.is_rotary(self.proj))

    @unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
    def test_stock_page_shows_rotary_with_the_focus_on_it(self):
        """C127 : la page rouverte coche « Rotatif (axe A) » et lui donne le focus (le cadre de focus sur « Simple
        face » se lisait comme le choix)."""
        from cam2027.gui import preparepages

        self._import()
        page = preparepages.StockPage(self.proj)
        self.addCleanup(page.deleteLater)
        page.show()
        _app().processEvents()  # focus donné au premier champ par une horloge à 0 ms
        self.assertTrue(page.ptype_buttons["rotary"].isChecked())
        self.assertFalse(page.ptype_buttons["single"].isChecked())
        self.assertIs(page.focusWidget(), page.ptype_buttons["rotary"])
        self.assertEqual(page.setup()["project_type"], "rotary")


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestEnlargeOnTheImportPage(_RotaryCase):
    """C125 : sur la page d'import, une pièce qui dépasse du brut rond propose « Agrandir le brut à Ø… »."""

    def _page(self, radius):
        import Mesh
        import MeshPart

        from cam2027.gui import importpage

        shape = Part.makeCylinder(radius, 80, V(0, 0, 0), V(1, 0, 0))
        mesh = Mesh.Mesh(MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.05))
        page = importpage.ImportPage(self.proj, "r1-big.stl", mesh.BoundBox, mesh)
        self.addCleanup(page.deleteLater)
        self.addCleanup(page._remove_preview)
        return page

    def test_button_shown_only_on_overflow(self):
        page = self._page(20.0)  # tient dans Ø50
        self.assertTrue(page.enlarge_button.isHidden())
        self.assertTrue(page.enlarge_button2.isHidden())

    def test_enlarge_then_undo(self):
        page = self._page(29.7)  # R +4,7 mm, comme la figurine du tour W3
        self.assertFalse(page.enlarge_button2.isHidden())
        import numpy

        pts = page._placed_points(page.placement()[0])  # pièce placée (facettes : centre de boîte à peine décalé)
        r = float(numpy.hypot(pts[:, 1], pts[:, 2]).max())
        d = modelplace.fitting_diameter(r)
        self.assertTrue(59.4 - 1e-9 <= d <= 59.6, d)
        self.assertIn("%.1f" % d, page.enlarge_button2.text().replace(",", "."))
        page.enlarge_button2.click()
        self.assertAlmostEqual(float(self.proj.job.Stock.Radius), d / 2.0, 6)
        self.assertAlmostEqual(jobsetup.read(self.proj)["radius"], d / 2.0, 6)  # réglage suivi (K3)
        self.assertAlmostEqual(page.round["radius"], d / 2.0, 6)  # la page relit le brut
        self.assertTrue(page.enlarge_button2.isHidden())
        self.assertNotIn("R ", page.overflow_label.text())
        self.proj.doc.undo()  # une étape d'annulation
        self.assertAlmostEqual(float(self.proj.job.Stock.Radius), 25.0, 6)


if __name__ == "__main__":
    unittest.main()
