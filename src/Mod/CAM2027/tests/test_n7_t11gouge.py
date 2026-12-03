# SPDX-License-Identifier: LGPL-2.1-or-later
"""C318: rotary3d must not join safe T11 contacts through a convex mesh ridge.

Figurine audit before the fix: gouge 0.206326 mm at (-20.398010, -0.828323,
2.021096). Independently reading the exported G-code and original binary STL
(578258 triangles), projecting onto triangle planes/edges gives, at that X on
A328.966, tip-to-mesh 0.195576 mm but ball-centre-to-mesh 0.426118 mm < R0.5.
The closest contact is on the spherical cap: a real cut, not a radial-grid
artefact. With refinement the same neighbourhood is within 0.011 mm, below
the 0.02 mm tolerance; the full material audit reports no gouge.
"""

import json
import math
import unittest

import FreeCAD
import Part

from cam2027.project import rotary
from tests.test_n6_post4 import operation, project


class TestT11RotaryGouge(unittest.TestCase):
    def test_saved_unrefined_path_requires_recompute(self):
        proj, _source = project("N7 old rotary path")
        self.addCleanup(proj.close)
        op = operation(proj, "rotary3d")
        reg = proj.registry
        rec = reg[op.Name]
        self.assertFalse(rotary.is_stale4(proj, rec))
        # A saved path from generation 2 predates the rotary3d refinement.
        old = json.loads(rec["fp4"])
        old[0] = 2
        rec["fp4"] = json.dumps(old, sort_keys=True)
        proj._save_registry(reg)
        self.assertTrue(rotary.is_stale4(proj, rec))
        self.assertTrue(any(level == "error" for level, _msg in rotary.export_issues(proj)))

    def test_rotary3d_segments_clear_a_ridge_between_samples(self):
        # Small planar equivalent of the figurine relief: the 1 mm sampling misses
        # a ridge halfway between safe drop-cutter contacts. T11 has a 0.5 mm ball.
        proj, source = project("N7 T11 gouge")
        self.addCleanup(proj.close)
        V = FreeCAD.Vector
        wire = Part.makePolygon([V(0, -1, 3), V(1, -1, 3), V(0.5, -1, 3.4), V(0, -1, 3)])
        source.Shape = Part.Face(wire).extrude(V(0, 2, 0))
        proj.doc.recompute()
        lib = proj.library
        tool = lib.search("6 mm ball end mill")[0]
        tool.tool_type = "taperedball"
        for key, value in dict(diameter=1.0, corner_radius=0.5, taper_half_angle_deg=5.4,
                               shank_diameter=6.35, overall_length=76.2, flute_length=28.8).items():
            setattr(tool.geometry, key, value)
        proj.update_library_snapshot(lib)
        asm = proj.library.assemblies_for_tool(tool.id)[0]
        op, _rec = rotary.add_operation(proj, "rotary3d", "Finish", asm.id, tool.presets[0].id,
                                        params={"stepover": 2.0, "sample": 1.0, "mesh_tol": 0.0})
        _lines, moves = rotary.generate(proj, op)
        # Independent analytic distance to the ridge in the A=0 section. Near
        # its crest the closest point is the apex, on the spherical cutting cap.
        checked, worst = 0, 0.0
        for a, b in zip(moves, moves[1:]):
            if b[0] != "cut" or abs(a[2]) > 1e-9 or abs(b[2]) > 1e-9:
                continue
            for i in range(101):
                f = i / 100.0
                x = a[1] + f * (b[1] - a[1])
                z = 10.0 + a[3] + f * (b[3] - a[3])
                if abs(x - 0.5) <= 0.1:
                    distance = math.hypot(x - 0.5, z + 0.5 - 3.4)
                    worst = max(worst, 0.5 - distance)
                    checked += 1
        self.assertGreater(checked, 0)
        self.assertLessEqual(worst, 0.02, "T11 ball penetrates the ridge by %.6f mm" % worst)


if __name__ == "__main__":
    unittest.main()
