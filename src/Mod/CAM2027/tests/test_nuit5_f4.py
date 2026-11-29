# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux F4 (nuit 5) : lecture d'un relevé GRBL ``$$`` pour le profil machine (parseur et changements)."""

import unittest

from cam2027.project.machine import MachineProfile, grbl_changes, parse_grbl_settings

#: relevé GRBL 1.1 tel que la console CNCjs l'affiche (extrait), avec des lignes sans rapport
GRBL11 = """$$
$0=10
$1=25
$13=0
$30=24000
$31=0
$32=0
$100=800.000
$101=800.000
$102=800.000
$110=3000.000
$111=2500.000
$112=800.000
$120=200.000
$121=150.000
$122=50.000
$130=400.000
$131=390.000
$132=80.000
ok
[MSG:'$H'|'$X' to unlock]
"""


class GrblParseTest(unittest.TestCase):
    def test_grbl11_readout(self):
        v = parse_grbl_settings(GRBL11)
        self.assertEqual(v, {"travel_x_mm": 400.0, "travel_y_mm": 390.0, "travel_z_mm": 80.0,
                             "max_feed_xy_mm_min": 2500.0, "max_feed_z_mm_min": 800.0,
                             "acceleration_mm_s2": 150.0, "spindle_max_rpm": 24000.0, "spindle_min_rpm": 0.0})

    def test_lowest_xy_kept(self):
        v = parse_grbl_settings("$110=1000\n$111=4000\n$120=90\n$121=300")
        self.assertEqual((v["max_feed_xy_mm_min"], v["acceleration_mm_s2"]), (1000.0, 90.0))
        # Y seul : l'avance d'un X plus lent n'est pas connue, l'avance XY n'est pas remplie
        self.assertEqual(parse_grbl_settings("$111=4000\n$121=300"), {})

    def test_grbl09_comments_and_spaces(self):
        text = ("$130=300.000 (x max travel, mm)\r\n  $131=200.5 (y max travel, mm)\r\n"
                "$132 = 60 \r\n$N0=G54\r\n$122=40.000 (z accel, mm/sec^2)")
        v = parse_grbl_settings(text)
        self.assertEqual(v, {"travel_x_mm": 300.0, "travel_y_mm": 200.5, "travel_z_mm": 60.0})

    def test_sent_commands_and_malformed_ignored(self):
        # console CNCjs : « > $130=600 » est une commande envoyée (refusée par error:8), pas un réglage lu
        v = parse_grbl_settings("$130=400\n> $130=600\nerror:8\n$131=1.2.3\n$132=80mm")
        self.assertEqual(v, {"travel_x_mm": 400.0})

    def test_unknown_and_invalid_ignored(self):
        self.assertEqual(parse_grbl_settings(""), {})
        self.assertEqual(parse_grbl_settings(None), {})
        self.assertEqual(parse_grbl_settings("ok\nGrbl 1.1h ['$' for help]\n$10=1\n$999=5\n$130=abc"), {})
        # course nulle ou négative, broche max nulle : réglage absent, ignoré ; broche min 0 gardée
        v = parse_grbl_settings("$130=0\n$131=-5\n$30=0\n$31=0\n$110=0\n$111=1200")
        self.assertEqual(v, {"spindle_min_rpm": 0.0})  # $110=0 : avance X inconnue, XY non remplie

    def test_last_duplicate_wins(self):
        self.assertEqual(parse_grbl_settings("$130=100\n$130=420")["travel_x_mm"], 420.0)


class GrblChangesTest(unittest.TestCase):
    def test_changes_against_page_text(self):
        current = {"travel_x_mm": "400", "travel_y_mm": "", "max_feed_z_mm_min": "800,0", "spindle_max_rpm": "abc"}
        values = {"travel_x_mm": 400.0, "travel_y_mm": 390.0, "max_feed_z_mm_min": 800.0, "spindle_max_rpm": 24000.0,
                  "spindle_min_rpm": 0.0}
        self.assertEqual(grbl_changes(current, values), [("travel_y_mm", "", 390.0), ("spindle_max_rpm", "abc", 24000.0),
                                                         ("spindle_min_rpm", None, 0.0)])

    def test_changes_against_profile(self):
        m = MachineProfile("M", controller="grbl", travel_x_mm=400.0, spindle_min_rpm=0)
        cur = {f: getattr(m, f) for f in MachineProfile.FIELDS}
        ch = grbl_changes(cur, parse_grbl_settings(GRBL11))
        self.assertEqual([c[0] for c in ch], ["travel_y_mm", "travel_z_mm", "max_feed_xy_mm_min", "max_feed_z_mm_min",
                                              "acceleration_mm_s2", "spindle_max_rpm"])
        # le profil rempli avec ces valeurs reste valide
        d = m.to_dict()
        d.update({f: new for f, _o, new in ch})
        self.assertEqual(MachineProfile.from_dict(d).acceleration_mm_s2, 150.0)


if __name__ == "__main__":
    unittest.main()
