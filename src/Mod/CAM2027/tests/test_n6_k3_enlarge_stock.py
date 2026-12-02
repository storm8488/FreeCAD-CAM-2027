# SPDX-License-Identifier: LGPL-2.1-or-later
"""[K3] Nuit 6, constat Astra C106 : l'ébauche 4 axes refusée (pièce plus grosse que le brut rond Ø50) conseille
« un brut rond d'au moins Ø62,7 mm » mais n'offrait que OK. La fenêtre propose maintenant « Agrandir le brut à
Ø62.7 mm », qui porte le brut rond à ce diamètre (même axe, même longueur) ; le recalcul reste à l'utilisateur."""

import unittest
import unittest.mock

from cam2027.i18n import UserError
from cam2027.project import jobsetup
from cam2027.project.rotary import PART_OUT_OF_STOCK
from test_nuit4_n3 import _ProjectCase, _app


def _refusal():
    return UserError(PART_OUT_OF_STOCK, op="4-axis roughing", r=31.31, s=25.0, sd=50.0, d=62.7)


class TestFixDiameter(unittest.TestCase):
    def test_diameter_from_the_refusal(self):
        self.assertAlmostEqual(jobsetup.stock_fix_diameter(_refusal()), 62.7)

    def test_other_errors_offer_nothing(self):
        self.assertIsNone(jobsetup.stock_fix_diameter(UserError("unknown stock type: {kind}", kind="x")))
        self.assertIsNone(jobsetup.stock_fix_diameter(RuntimeError("boom")))


class _RoundStock(_ProjectCase):
    def setUp(self):
        super(_RoundStock, self).setUp()
        self.proj.set_stock({"kind": "cylinder_x", "radius": 25.0, "length": 120.0, "x_start": -10.0,
                             "center": (5.0, 7.0)})
        jobsetup.write(self.proj, dict(jobsetup.defaults(), kind="cylinder_x", project_type="rotary", radius=25.0))


class TestSetRoundDiameter(_RoundStock):
    def test_radius_changes_axis_and_length_kept(self):
        before = self.proj.job.Stock.Placement
        jobsetup.set_round_diameter(self.proj, 62.7)
        stock = self.proj.job.Stock
        self.assertAlmostEqual(float(stock.Radius), 31.35)
        self.assertAlmostEqual(float(stock.Height), 120.0)
        self.assertTrue(stock.Placement.isSame(before, 1e-9))
        self.assertAlmostEqual(jobsetup.read(self.proj)["radius"], 31.35)  # la page « Brut et montage » suit


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestEnlargeButton(_RoundStock):
    def _run(self, press_enlarge):
        from cam2027.gui import commands
        from cam2027.gui.qt import QtWidgets

        shown = {}

        def fake_exec(box):
            shown["buttons"] = [b.text() for b in box.buttons()]
            target = next((b for b in box.buttons() if "62.7" in b.text()), None) if press_enlarge else \
                box.button(QtWidgets.QMessageBox.Ok)
            if target is not None:
                target.click()
            return 0

        with unittest.mock.patch.object(commands, "exec_dialog", side_effect=fake_exec),                 unittest.mock.patch.object(commands.FreeCADGui, "getMainWindow", create=True, return_value=None):
            done = commands._warn_failed(self.proj, _refusal())
        return done, shown

    def test_button_offered_and_enlarges_the_stock(self):
        done, shown = self._run(True)
        self.assertTrue(any("Ø62.7 mm" in t for t in shown["buttons"]), shown)
        self.assertTrue(done)
        self.assertAlmostEqual(float(self.proj.job.Stock.Radius), 31.35)

    def test_ok_keeps_the_stock(self):
        done, _shown = self._run(False)
        self.assertFalse(done)
        self.assertAlmostEqual(float(self.proj.job.Stock.Radius), 25.0)

    def test_other_error_plain_warning(self):
        from cam2027.gui import commands

        with unittest.mock.patch.object(commands, "_warn") as warn:
            self.assertFalse(commands._warn_failed(self.proj, RuntimeError("boom")))
        warn.assert_called_once()


if __name__ == "__main__":
    unittest.main()
