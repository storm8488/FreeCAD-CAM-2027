# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, H3 : constat C090 d'Astra (scénario M2, plateau 90 x 60 x 12 à 6 alvéoles 24 x 22 x 8, poche fraise Ø6).

Le contrôle matière annonçait « matière restante max 8,00 mm » dans une poche alors que les 6 alvéoles étaient
vidées jusqu'au fond : les 8 mm étaient les coins intérieurs à angle droit, que la fraise de rayon 3 ne peut pas
atteindre. Le reste se mesure désormais au-delà de ce que les fraises simulées peuvent atteindre ; les coins
inaccessibles sont signalés à part (information), sans cacher un vrai manque."""

import shutil
import tempfile
import unittest

import FreeCAD

from cam2027.gui.verification import verification_rows
from cam2027.i18n import tr
from test_n6_fz5 import _s3_project


def _pocket(proj, lib, tray):
    from cam2027.gui import addop
    from test_rot_k3 import _gui_stubs

    endmill = lib.search("6 mm flat end mill")[0]
    asm = lib.assemblies_for_tool(endmill.id)[0]
    with _gui_stubs([]):
        addop.create_operation(proj, "offsetpocket", "", asm.id, endmill.presets[0].id, [(tray, [])])
    return proj.doc.getObject(list(proj.registry)[0])


class TestC090PocketLeftover(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="h3-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_six_pockets_cleared_only_unreachable_corners_left(self):
        proj, lib, tray = _s3_project(self.tmp)
        op = _pocket(proj, lib, tray)
        rep = proj.material_check()
        self.assertEqual(rep["simulated"], [op.Label])
        # chaque alvéole vidée jusqu'au fond, sauf les coins (rayon 3 mm) : sur la carte simulée
        z = proj.last_zmap
        bb = proj.job.Model.Group[0].Shape.BoundBox
        for i in range(3):
            for j in range(2):
                x0, y0 = bb.XMin + 6 + i * 28, bb.YMin + 6 + j * 26
                for x, y in ((x0 + 12, y0 + 11), (x0 + 0.25, y0 + 11), (x0 + 23.75, y0 + 11), (x0 + 12, y0 + 0.25),
                             (x0 + 12, y0 + 21.75), (x0 + 2.0, y0 + 2.0)):
                    ci, cj = int((x - z.xs[0]) / z.res + 0.5), int((y - z.ys[0]) / z.res + 0.5)
                    self.assertAlmostEqual(float(z.top[ci, cj]), -8.0, places=2, msg=(i, j, x, y))
        # rien au-delà des coins inaccessibles
        self.assertLess(rep["leftover_max"], 0.1, rep)
        corner = rep["unreachable_left"]
        self.assertAlmostEqual(corner["max"], 8.0, places=2)
        self.assertGreater(corner["cells"], 0)
        self.assertLess(corner["cells"], 24 * 12)  # 24 coins de quelques cellules (0,5 mm)
        rows = {r[0]: r for r in verification_rows(rep)}
        self.assertIn(tr("Inside corners out of reach of the cutter"), rows)
        self.assertEqual(rows[tr("Inside corners out of reach of the cutter")][1], "info")
        proj.close()

    def test_shallow_pocket_still_reports_the_missing_depth(self):
        proj, lib, tray = _s3_project(self.tmp)
        op = _pocket(proj, lib, tray)
        proj.update_operation(op, {"FinalDepth": -5.0})
        rep = proj.material_check()
        self.assertAlmostEqual(rep["leftover_max"], 3.0, places=2)  # 3 mm manquent au fond : pas excusé
        proj.close()


if __name__ == "__main__":
    unittest.main()
