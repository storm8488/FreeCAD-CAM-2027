# SPDX-License-Identifier: LGPL-2.1-or-later
"""Night 7 (G-code audit, figurine 124 mm high in 3 axes, T3 / T11): the flute length and holder collisions are
legitimate; the verification page now says what to do (longer cutting length, more stick-out), with the amount."""

import unittest


def report(events, flute="collision", holder="collision"):
    return {"resolution": 0.5, "tolerance": 0.02, "simulated": ["Op"], "gouge_max": 0.0, "gouge_cells": 0,
            "gouge_at": None, "part_cells": 100, "leftover_max": 1.0, "leftover_mean": 0.3,
            "leftover_at": (1.0, 2.0, 0.0), "removed_volume": 1234.0, "rapid_hits": 0, "skipped": [],
            "approximations": [], "dogbone_overcut": {},
            "collisions": {"events": events, "flute_length": flute, "holder": holder, "clamps": "ok", "rapids": "ok",
                           "no_holder": [], "clamps_defined": ["Clamp"], "not_run": []}}


class TestCollisionAdvice(unittest.TestCase):
    def rows(self, rep):
        from cam2027.gui.verification import verification_rows

        return {c: (s, r, p) for c, s, r, p in verification_rows(rep)}

    def test_flute_length_says_how_much_longer(self):
        rep = report([("flute_length", "Finition 3D", 12, (1.0, 2.0, 3.0), 98.7)], holder="ok")
        _st, text, _p = self.rows(rep)["Flute length"]
        self.assertIn("98.70", text)
        self.assertIn("cutting length at least 98.70 mm longer", text)

    def test_holder_says_how_much_stick_out(self):
        rep = report([("holder", "Finition 3D", 7, (1.0, 2.0, 3.0), 40.25),
                      ("holder", "Finition 3D", 9, (1.0, 2.0, 3.0), 12.0)], flute="ok")
        st, text, _p = self.rows(rep)["Tool holder"]
        self.assertEqual(st, "danger")
        self.assertIn("40.25", text)
        self.assertIn("stick-out", text)


if __name__ == "__main__":
    unittest.main()
