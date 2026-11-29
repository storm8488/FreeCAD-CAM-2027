# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux F3 (nuit 5 : pause au changement de face A/B) : statistiques de parcours lues par tranches. La mesure
pilotée comme un utilisateur est ``rv-bittray`` (``gui_scenarios_rv.py``)."""

import unittest

import FreeCAD

from cam2027.project import operations as opsmod


def _reference_stats(path):
    """Lecture d'avant F3 (une seule passe, commande par commande) : les nouvelles doivent donner la même chose."""
    cmds = path.Commands
    feeds, axes, bbox, cutting = set(), set(), {}, 0
    for c in cmds:
        if c.Name in opsmod._CUTTING_CODES:
            cutting += 1
        params = c.Parameters
        if "F" in params:
            feeds.add(round(float(params["F"]) * 60.0, 3))
        for k, v in params.items():
            if k in ("X", "Y", "Z", "A", "B", "C"):
                axes.add(k)
                lo, hi = bbox.get(k, (v, v))
                bbox[k] = (min(lo, v), max(hi, v))
    return {"commands": len(cmds), "cutting": cutting, "feeds": sorted(feeds), "axes": sorted(axes),
            "gcodes": sorted(set(c.Name for c in cmds)), "bbox": bbox, "length_mm": float(path.Length)}


def _path(n=2500):
    import Path

    cmds = [Path.Command("(op)"), Path.Command("G0", {"Z": 5.0})]
    for k in range(n):
        cmds.append(Path.Command("G1", {"X": (k % 97) * 0.37 - 10.0, "Y": (k % 31) * 1.1, "Z": -0.01 * (k % 300),
                                        "F": 10.0 + (k % 3)}))
        if k % 50 == 0:
            cmds.append(Path.Command("G2", {"X": 1.0, "Y": 2.0, "I": 0.5, "J": 0.0, "A": float(k % 360)}))
    cmds.append(Path.Command("G0", {"Z": 5.0}))
    return Path.Path(cmds)


class TestChunkedPathStats(unittest.TestCase):
    def test_same_stats_whatever_the_slices(self):
        path = _path()
        ref = _reference_stats(path)
        for chunk in (1, 7, 1000, 10 ** 6):
            key = ("f3-test", chunk)
            out = list(opsmod._read_stats(path, key, chunk))
            self.assertTrue(all(o is None for o in out[:-1]))
            self.assertEqual(len(out), -(-path.Size // chunk))  # une pause par tranche, sauf après la dernière
            self.assertEqual(out[-1], ref)
            opsmod._PATH_STATS.pop(key, None)
        opsmod._PATH_STATS.clear()
        self.assertEqual(opsmod.path_stats(path), ref)

    def test_empty_path(self):
        import Path

        self.assertEqual(opsmod.path_stats(Path.Path()), _reference_stats(Path.Path()))


class TestWarmOpPathStats(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("F3Warm")
        self.op = self.doc.addObject("Path::Feature", "Op")
        self.op.Path = _path()
        opsmod._PATH_STATS.clear()  # même parcours, même nom d'un test à l'autre : lu à neuf

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def test_warm_then_hit(self):
        opsmod._PATH_STATS.clear()
        self.assertFalse(opsmod.has_op_path_stats(self.op))
        steps = sum(1 for _ in opsmod.warm_op_path_stats(self.op, chunk=500))
        self.assertGreater(steps, 1)  # rendu la main entre les tranches
        cached = opsmod.path_cache(self.op)["stats"][1]
        self.assertEqual(cached, _reference_stats(self.op.Path))
        self.assertIs(opsmod.op_path_stats(self.op), cached)
        self.assertTrue(opsmod.has_op_path_stats(self.op))
        self.assertEqual(list(opsmod.warm_op_path_stats(self.op)), [])  # déjà lu : rien à faire

    def test_path_changed_between_slices_is_not_kept(self):
        import Path

        warm = opsmod.warm_op_path_stats(self.op, chunk=500)
        next(warm)
        self.op.Path = Path.Path([Path.Command("G1", {"X": 1.0})])
        for _ in warm:
            pass
        self.assertNotIn("stats", opsmod.path_cache(self.op))
        self.assertEqual(opsmod.op_path_stats(self.op)["commands"], 1)


if __name__ == "__main__":
    unittest.main()
