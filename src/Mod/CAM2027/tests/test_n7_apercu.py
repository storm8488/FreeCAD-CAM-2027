# SPDX-License-Identifier: LGPL-2.1-or-later
"""C234: the tool preview must show round noses, not flat cylinders/cones."""

import math
import unittest

from cam2027.tools.model import ToolDefinition, tapered_ball_cutter


def _tool(kind, **extra):
    geometry = dict(diameter=6., flute_length=18., overall_length=50., shank_diameter=6.)
    geometry.update(extra)
    return ToolDefinition("Preview regression", kind, geometry)


def _outline(tool):
    """Right-hand outline used by ToolPreview, in mm from the tip upwards."""
    segments = tool.silhouette(round_tips=True)
    points = [(segments[0].lower_diameter / 2., 0.)]
    z = 0.
    for segment in segments:
        z += segment.length
        points.append((segment.upper_diameter / 2., z))
    return points


class TestRoundToolPreview(unittest.TestCase):
    def assert_arc(self, points, radius, flat=0., end_angle=math.pi / 2.):
        end_z = radius * (1. - math.cos(end_angle))
        arc = [(x, z) for x, z in points if z <= end_z + 1e-9]
        self.assertAlmostEqual(arc[0][0], flat)
        self.assertGreater(len(arc), 8)  # a curve, not a chamfer or rectangular tip
        for x, z in arc:
            self.assertAlmostEqual((x - flat) ** 2 + (z - radius) ** 2, radius ** 2)
        self.assertAlmostEqual(arc[-1][0], flat + radius * math.sin(end_angle))
        self.assertAlmostEqual(arc[-1][1], end_z)

    def test_six_mm_ball_reaches_centre_line_with_hemisphere(self):
        tool = _tool("ballend")  # library T3: 6 mm, two flutes
        points = _outline(tool)
        self.assert_arc(points, 3.)
        self.assertIn((3., 18.), points)
        self.assertAlmostEqual(points[-1][1], 50.)

    def test_bullnose_keeps_flat_centre_and_rounds_corners(self):
        points = _outline(_tool("bullnose", corner_radius=1.))
        self.assert_arc(points, 1., flat=2.)
        self.assertIn((3., 18.), points)

    def test_bullnose_with_full_radius_is_a_ball(self):
        self.assert_arc(_outline(_tool("bullnose", corner_radius=3.)), 3.)

    def test_tapered_ball_joins_cone_tangentially(self):
        tool = _tool("taperedball", diameter=1., corner_radius=0.5,
                     taper_half_angle_deg=5.4)
        points = _outline(tool)
        angle = math.radians(5.4)
        self.assert_arc(points, 0.5, end_angle=math.pi / 2. - angle)
        join_z = 0.5 * (1. - math.sin(angle))
        join_x = 0.5 * math.cos(angle)
        top_x = next(x for x, z in points if abs(z - 18.) < 1e-9)
        self.assertAlmostEqual((top_x - join_x) / (18. - join_z), math.tan(angle))
        self.assertAlmostEqual(2. * top_x, tapered_ball_cutter(tool.geometry)[1])

    def test_tapered_ball_stops_widening_at_shank(self):
        tool = _tool("taperedball", diameter=1., corner_radius=0.5,
                     taper_half_angle_deg=15., shank_diameter=3.)
        points = _outline(tool)
        self.assert_arc(points, 0.5, end_angle=math.radians(75.))
        self.assertLessEqual(max(x for x, _z in points), 1.5 + 1e-9)
        self.assertAlmostEqual(points[-1][1], 50.)

    def test_flat_tools_remain_flat(self):
        for kind in ("endmill", "bullnose"):
            with self.subTest(kind=kind):
                self.assertEqual(_outline(_tool(kind)), [(3., 0.), (3., 18.), (3., 50.)])

    def test_shoulder_and_shank_dimensions_are_preserved(self):
        tool = _tool("ballend", shoulder_length=22., shank_diameter=8.)
        self.assert_arc(_outline(tool), 3.)
        segments = tool.silhouette(round_tips=True)
        self.assertEqual((segments[-2].lower_diameter, segments[-2].length), (6., 4.))
        self.assertEqual((segments[-1].lower_diameter, segments[-1].length), (8., 28.))
        self.assertAlmostEqual(sum(s.length for s in segments), 50.)


if __name__ == "__main__":
    unittest.main()
