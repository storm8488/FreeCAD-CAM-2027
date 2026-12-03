# SPDX-License-Identifier: LGPL-2.1-or-later
"""C187 : les refus d'opération doivent aussi être traduits dans la console FreeCAD."""

import unittest
from unittest.mock import patch

import FreeCAD

from cam2027 import i18n
from cam2027.project import rotary
from cam2027.project.project import Project
from cam2027.tools.library import starter_library


class TestFrenchFailureNotification(unittest.TestCase):
    def setUp(self):
        previous = i18n.language()
        i18n.set_language("fr")
        self.addCleanup(i18n.set_language, previous)
        self.proj = Project.create("N7 notification", starter_library())
        self.addCleanup(self.proj.close)
        self.op = self.proj.doc.addObject("App::FeaturePython", "Roughing")
        self.op.Label = "Ébauche 4 axes"
        self.op.addProperty("App::PropertyStringList", "Gcode")
        self.op.Gcode = ["G1 X20"]
        self.proj._save_registry({self.op.Name: {}})

    def _check_refusal(self, stickout, french_body):
        moves = [("rapid", 10.0, 0.0, 5.0), ("plunge", 10.0, 0.0, -17.0), ("cut", 20.0, 0.0, -17.0)]
        with self.assertRaises(i18n.UserError) as cm:
            rotary.check_bodies_clear(moves, [(14.0, 10.0)], 25.0, stickout=stickout)
        exc = cm.exception
        with patch.object(FreeCAD.Console, "PrintWarning") as warning:
            self.proj._wrap_failed(self.op, exc)
        text = warning.call_args.args[0]
        self.assertIn("Usinage 4 axes : " + french_body, text)
        self.assertIn("rayon 14.0 mm", text)
        self.assertIn("8 mm", text)
        self.assertNotIn("4-axis machining", text)
        self.assertNotIn("{", text)
        warning.assert_called_once_with("CAM2027: Ébauche 4 axes: %s\n" % i18n.tr_msg(exc))
        self.assertEqual(self.proj.registry[self.op.Name]["failure_warning"], i18n.tr_msg(exc))
        self.assertEqual(self.op.Gcode, [])

    def test_holder_refusal_logged_in_french(self):
        self._check_refusal(10.0, "le porte-outil")

    def test_shank_refusal_logged_in_french(self):
        self._check_refusal(35.0, "la queue de la fraise")


if __name__ == "__main__":
    unittest.main()
