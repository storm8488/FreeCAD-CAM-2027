# SPDX-License-Identifier: LGPL-2.1-or-later
"""Night 7 (G-code audit): feed moves of zero length (1884 in a waterline finishing of the figurine) are dropped at
export; every other line of the program stays identical (an F or another word on a dropped line is kept)."""

import unittest


class TestDropNullMoves(unittest.TestCase):
    def drop(self, text):
        from cam2027.project import export as exportmod

        sections, dropped = exportmod.drop_null_moves([("op", text)])
        return sections[0][1], dropped

    def test_repeated_points_dropped_rest_identical(self):
        text = ("G0 Z15\nG0 X1 Y1\nG1 Z5 F300\nG1 X1 Y1 Z5 F900\nG1 X5 Y1 Z5\nG1 X5 Y1 Z5\nG1 X5.0000 Y1 Z5\n"
                "G1 X9 Y1 Z5\nG0 Z15\n")
        out, dropped = self.drop(text)
        self.assertEqual(dropped, 3)
        # the F900 of the dropped line moves to the next feed move (the feed is not lost)
        self.assertEqual(out, "G0 Z15\nG0 X1 Y1\nG1 Z5 F300\nG1 X5 Y1 Z5 F900\nG1 X9 Y1 Z5\nG0 Z15\n")

    def test_arcs_rapids_and_unknown_positions_kept(self):
        text = "G1 X1 Y1 Z1 F100\nG0 X1 Y1 Z1\nG2 X1 Y1 I1 J0\nG91\nG1 X0\nG90\nG1 X1 Y1 Z1\n"
        out, dropped = self.drop(text)
        self.assertEqual(dropped, 0)  # G91 forgets the position: the last G1 is kept
        self.assertEqual(out, text)

    def test_rotary_move_with_only_a_kept(self):
        text = "G1 X1 Y0 Z20 A0 F100\nG93\nG1 X1 Y0 Z20 A10 F5\nG1 X1 Y0 Z20 A10 F5\nG94\n"
        out, dropped = self.drop(text)
        self.assertEqual(dropped, 1)
        self.assertEqual(out, "G1 X1 Y0 Z20 A0 F100\nG93\nG1 X1 Y0 Z20 A10 F5\nG94\n")


if __name__ == "__main__":
    unittest.main()
