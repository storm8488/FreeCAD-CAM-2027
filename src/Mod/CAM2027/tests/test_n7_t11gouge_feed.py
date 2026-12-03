# SPDX-License-Identifier: LGPL-2.1-or-later
"""N7 T11 round 2: refined rotary3d stairs must respect the axial feed."""

import json
import math
import unittest
from unittest.mock import patch

import numpy as np

from cam2027.project import rotary
from tests.test_n6_post4 import project, segments


class TestRefinedRotaryFeed(unittest.TestCase):
    def test_refined_stairs_use_plunge_feed_in_exported_g93(self):
        proj, _source = project("N7 refined feed")
        self.addCleanup(proj.close)
        tool = proj.library.search("6 mm ball end mill")[0]

        def heights(model, jobs, cutter, reach, spec, bodies=None):
            # A narrow crest between original X samples. Refinement inserts its
            # apex, then _stairs creates vertical moves on BOTH sides of it.
            return [8.0 + 1.5 * np.maximum(0.0, 1.0 - np.abs(xs - 6.125) / 0.125)
                    for _theta, xs, *_rest in jobs]

        with patch.object(rotary, "_heights", side_effect=heights):
            op, rec = rotary.add_operation(proj, "rotary3d", "Refined finishing",
                                           proj.library.assemblies_for_tool(tool.id)[0].id,
                                           tool.presets[0].id, params={"stepover": 8.0, "sample": 0.25})
            lines, moves = rotary.generate(proj, op)
        self.assertTrue(any(abs(m[1] - 6.125) < 1e-9 for m in moves))
        feed, plunge = rec["values"]["feed_mm_min"], rec["values"]["plunge_feed_mm_min"]
        self.assertGreater(feed, plunge)
        counts = dict(up=0, down=0, cut=0)
        for rapid, a, b, minutes in segments("\n".join(lines)):
            if rapid:
                continue
            dx, dz, da = b["X"] - a["X"], b["Z"] - a["Z"], b["A"] - a["A"]
            length = math.sqrt(dx * dx + dz * dz + (math.radians(da) * (a["Z"] + b["Z"]) / 2.0) ** 2)
            if length < 0.05:
                continue
            axial = abs(dx) < 1e-9 and abs(da) < 1e-9
            counts[("up" if dz > 0 else "down") if axial else "cut"] += 1
            target = plunge if axial else feed
            self.assertAlmostEqual(length / minutes, target, delta=0.02 * target, msg=(a, b))
        self.assertTrue(all(counts.values()), counts)

    def test_saved_generation_three_feed_requires_recompute(self):
        from tests.test_n6_post4 import operation

        proj, _source = project("N7 old refined feed")
        self.addCleanup(proj.close)
        op = operation(proj, "rotary3d")
        reg = proj.registry
        rec = reg[op.Name]
        self.assertFalse(rotary.is_stale4(proj, rec))
        old = json.loads(rec["fp4"])
        old[0] = 3
        rec["fp4"] = json.dumps(old, sort_keys=True)
        proj._save_registry(reg)
        self.assertTrue(rotary.is_stale4(proj, rec))


if __name__ == "__main__":
    unittest.main()
