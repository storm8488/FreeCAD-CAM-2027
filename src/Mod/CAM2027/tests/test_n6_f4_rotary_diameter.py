# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6 F4 (suite) : le dialogue rotatif et la gravure enroulée donnent le brut rond au diamètre (« Round stock
Ø50 mm »), comme le résumé, la page du brut et l'import, et plus au rayon (« R 25.00 mm »)."""

import json
import os
import unittest

from tests.test_nuit5_c4 import _app
from tests.test_v4_v1 import _project

TEXTS = ("Round stock Ø{d} mm. Lines along the A axis follow the part (OpenCamLib), the tool pointing at the axis; X, Z and A move together in inverse-time feed (G93).",  # noqa: E501
         "Round stock Ø{d} mm. Radial levels around the part, bounded by the material left (OpenCamLib); X, Z and A move together in inverse-time feed (G93). The tool shank and holder, the chuck and the tailstock are checked.",  # noqa: E501
         "Round stock Ø{d} mm. Radial pass, then the tilted rest pass where X, Y, Z and A move together (G93). Starting from the roughing, the tool only cuts the material it left.",  # noqa: E501
         "Round stock Ø{d} mm. Draw unrolled: X along the A axis, Y = arc length from 0 to {c} mm (A 0 to 360 deg). The tool radius is compensated at the radius of each depth.",  # noqa: E501
         "Round stock Ø{d} mm. Draw unrolled: X along the A axis, Y = arc length from 0 to {c} mm (A 0 to 360 deg). Cuts move X, Z and A together in inverse-time feed (G93).")  # noqa: E501


class TestRotaryDiameter(unittest.TestCase):
    def setUp(self):
        if _app() is None:
            self.skipTest("Qt offscreen unavailable")

    def test_rotary_dialog_gives_the_diameter(self):
        from cam2027.gui.rotarydlg import RotaryDialog

        proj, _lib = _project("F4 diameter")  # brut rond R 25
        self.addCleanup(proj.close)
        dlg = RotaryDialog(proj, None)
        self.addCleanup(dlg.deleteLater)
        for kind in ("rotary3d", "rotary4_rough", "rotary4_finish", "rotary4_rest", "wrap_contour"):
            dlg.kind.setCurrentIndex(dlg.kind.findData(kind))
            text = dlg.info.text()
            self.assertIn("Round stock Ø50 mm.", text, kind)
            self.assertNotIn("R 25", text, kind)

    def test_wrap_dialog_gives_the_diameter(self):
        from cam2027.gui.wrapdlg import WrapDialog

        proj, _lib = _project("F4 wrap diameter")
        self.addCleanup(proj.close)
        dlg = WrapDialog(proj, None)
        self.addCleanup(dlg.deleteLater)
        self.assertIn("Round stock Ø50 mm.", dlg.layout_info.text())

    def test_french_catalog(self):
        from cam2027 import i18n

        with open(os.path.join(os.path.dirname(i18n.__file__), "i18n", "fr.json"), encoding="utf-8") as fp:
            catalog = json.load(fp)
        for text in TEXTS:
            self.assertIn(text, catalog, text)
            self.assertIn("Brut rond Ø{d} mm.", catalog[text])


if __name__ == "__main__":
    unittest.main()
