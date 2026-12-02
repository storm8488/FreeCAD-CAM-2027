# SPDX-License-Identifier: LGPL-2.1-or-later
"""[N6 R1] Constat Astra C126 (tour W2, souris) : projet simple face, brut 200 x 300 x 60 d'abord, plateau importé
(centré dans le brut), puis « Brut et montage » rouvert à 90 x 60 x 12 : le brut se posait autour de l'origine, la
pièce restait au centre de l'ancien brut, à côté, sans recouvrement. La pièce suit maintenant le brut (même place
relative)."""

import tempfile
import unittest
import unittest.mock

import FreeCAD

from cam2027.project import jobsetup, modelplace, undo
from cam2027.project.project import Project
from cam2027.tools.library import starter_library
from test_aspire_a import machine, tray_step
from test_nuit4_n3 import _app


def _inside(bb, sb, tol=1e-4):
    return (bb.XMin >= sb["xmin"] - tol and bb.XMax <= sb["xmax"] + tol and bb.YMin >= sb["ymin"] - tol
            and bb.YMax <= sb["ymax"] + tol and bb.ZMin >= sb["zmin"] - tol and bb.ZMax <= sb["zmax"] + tol)


def _place_spec(proj, box):
    return {"orientation": "top", "rotate_z": 0, "scale": (1, 1, 1), "center": True, "depth": None,
            "source_box": box, "stock_bounds": proj.stock_bounds(), "axis_z": None}


class _TrayCase(unittest.TestCase):
    """Brut 200 x 300 x 60 (origine avant gauche, zéro dessus) créé d'abord, plateau 90 x 60 x 12 importé par la page
    d'import (centré dans le brut, dessus au ras)."""

    @classmethod
    def setUpClass(cls):
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
        cls.tmp = tempfile.mkdtemp(prefix="cam2027-r1-")
        cls.step = tray_step(cls.tmp)

    def setUp(self):
        self.proj = Project.create("R1 %s" % self.id().split(".")[-1], starter_library(), machine())
        self.addCleanup(self.proj.close)
        jobsetup.create_job(self.proj, dict(jobsetup.defaults(), length=200.0, width=300.0, height=60.0))
        box, _mesh = modelplace.read_source(self.step)
        _res, self.clones, _info = self.proj.place_model(self.step, _place_spec(self.proj, box))
        self.assertEqual(len(self.clones), 1)
        self.proj.doc.UndoMode = 1

    def _part_box(self):
        return self.clones[0].Shape.BoundBox


class TestStockFollowsThePart(_TrayCase):
    def test_resized_stock_keeps_the_part_inside(self):
        """C126 : 90 x 60 x 12 appliqué : la pièce est dans le brut (avant : brut 0..90 x 0..60, pièce 55..145 x
        120..180)."""
        setup = dict(jobsetup.read(self.proj), length=90.0, width=60.0, height=12.0)
        jobsetup.apply_stock(self.proj, jobsetup.stock_spec(setup))
        sb = self.proj.stock_bounds()
        self.assertEqual([round(sb[k], 6) for k in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")],
                         [0, 90, 0, 60, -12, 0])  # le brut reste posé autour de l'origine choisie
        bb = self._part_box()
        self.assertTrue(_inside(bb, sb), (bb, sb))
        self.assertAlmostEqual(bb.XMin, 0.0, 4)
        self.assertAlmostEqual(bb.YMin, 0.0, 4)
        src = self.clones[0].Objects[0]  # la pièce d'origine (affichée) suit son clone
        self.assertTrue(src.Shape.BoundBox.isInside(bb.Center))
        self.assertAlmostEqual(src.Shape.BoundBox.XMin, bb.XMin, 4)

    def test_part_keeps_its_place_relative_to_the_stock(self):
        """Origine XY changée (même taille) : brut et pièce bougent ensemble ; pièce décalée dans le brut : le
        décalage par rapport au centre du brut est gardé."""
        before = self._part_box()
        sb0 = self.proj.stock_bounds()
        off = (before.Center.x - (sb0["xmin"] + sb0["xmax"]) / 2, before.Center.y - (sb0["ymin"] + sb0["ymax"]) / 2)
        setup = dict(jobsetup.read(self.proj), datum="center")
        jobsetup.apply_stock(self.proj, jobsetup.stock_spec(setup))
        sb = self.proj.stock_bounds()
        bb = self._part_box()
        self.assertAlmostEqual(bb.Center.x - (sb["xmin"] + sb["xmax"]) / 2, off[0], 4)
        self.assertAlmostEqual(bb.Center.y - (sb["ymin"] + sb["ymax"]) / 2, off[1], 4)
        self.assertAlmostEqual(bb.ZMax, sb["zmax"], 4)

    def test_one_undo_step_restores_stock_and_part(self):
        before = FreeCAD.Placement(self.clones[0].Placement)
        setup = dict(jobsetup.read(self.proj), length=90.0, width=60.0, height=12.0)
        with undo.transaction(self.proj.doc, "Stock and fixture"):
            jobsetup.apply_stock(self.proj, jobsetup.stock_spec(setup))
        self.assertFalse(self.clones[0].Placement.isSame(before, 1e-9))
        self.proj.doc.undo()
        self.assertTrue(self.proj.job.Model.Group[0].Placement.isSame(before, 1e-9))
        self.assertAlmostEqual(self.proj.stock_bounds()["length"], 200.0, 6)

    def test_margins_stock_does_not_move_the_part(self):
        """« Boîte autour du modèle » : le brut suit la pièce, rien ne bouge."""
        before = FreeCAD.Placement(self.clones[0].Placement)
        jobsetup.apply_stock(self.proj, {"kind": "box_margins", "xy": 2.0, "z_top": 0.0, "z_bottom": 0.0})
        self.assertTrue(self.clones[0].Placement.isSame(before, 1e-9))
        self.assertTrue(_inside(self._part_box(), self.proj.stock_bounds()))

    @unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
    def test_stock_page_apply(self):
        """Le chemin de la page « Brut et montage » (Appliquer) : 90 x 60 x 12 autour du plateau."""
        from cam2027.gui import commands, preparepages

        page = preparepages.StockPage(self.proj)
        self.addCleanup(page.deleteLater)
        page.length.setValue(90.0)
        page.width.setValue(60.0)
        page.height.setValue(12.0)
        with unittest.mock.patch.object(preparepages.FreeCADGui, "SendMsgToActiveView", create=True), \
                unittest.mock.patch.object(commands, "_after_change"), \
                unittest.mock.patch.object(commands, "_warn") as warn:
            self.assertTrue(page.apply(), warn.call_args)
        sb = self.proj.stock_bounds()
        self.assertAlmostEqual(sb["length"], 90.0, 6)
        self.assertTrue(_inside(self._part_box(), sb), (self._part_box(), sb))


if __name__ == "__main__":
    unittest.main()
