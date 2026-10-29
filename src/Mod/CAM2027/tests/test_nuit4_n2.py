# SPDX-License-Identifier: LGPL-2.1-or-later
"""[N2] Nuit 4 : ébauche adaptative 3D efficace. Ordre des passes (une alvéole vidée niveau après niveau au lieu
de tout le plateau à chaque niveau), descentes en rapide jusqu'au-dessus de la matière simulée, liaisons abaissées
dans un couloir déjà usiné ; même matière enlevée, aucune entaille, aucun rapide dans la matière."""

import math
import os
import unittest

import FreeCAD
import Part

from cam2027.gui.commands import default_params
from cam2027.project import operations as opsmod
from cam2027.project import rough_order
from cam2027.project.project import Project
from cam2027.tools.library import starter_library

V = FreeCAD.Vector


def grid_plate():
    """Plaque 100 x 80 x 10 à 12 alvéoles 12 x 12 x 8 (comme le plateau de l'utilisateur, en petit)."""
    shape = Part.makeBox(100, 80, 10)
    for i in range(4):
        for j in range(3):
            shape = shape.cut(Part.makeBox(12, 12, 8, V(8 + 24 * i, 10 + 24 * j, 2)))
    return shape.removeSplitter()


def rapid_stats(path):
    """Longueur des rapides, sauts XY de plus de 30 mm, longueur coupée en avance de plongée (F < 700 mm/min)."""
    pos = None
    rapid = slow = 0.0
    runs = []
    cur = None
    feed = None
    for c in path.Commands:
        if c.Name not in ("G0", "G1", "G2", "G3"):
            continue
        p = c.Parameters
        feed = p.get("F", feed)
        if pos is None:
            pos = (p.get("X", 0.0), p.get("Y", 0.0), p.get("Z", 0.0))
            continue
        end = (p.get("X", pos[0]), p.get("Y", pos[1]), p.get("Z", pos[2]))
        d = math.dist(pos, end)
        if c.Name == "G0":
            rapid += d
            cur = [pos, end] if cur is None else [cur[0], end]
        else:
            if cur is not None:
                runs.append(cur)
                cur = None
            if feed is not None and feed * 60.0 < 700.0:
                slow += d
        pos = end
    jumps = [math.dist(a[:2], b[:2]) for a, b in runs]
    return {"rapid": rapid, "jumps30": sum(j > 30 for j in jumps), "jump_xy": sum(jumps), "slow": slow}


class _Env(object):
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        self.saved = os.environ.get(rough_order.ENV_SWITCH)
        os.environ[rough_order.ENV_SWITCH] = self.value

    def __exit__(self, *exc):
        if self.saved is None:
            os.environ.pop(rough_order.ENV_SWITCH, None)
        else:
            os.environ[rough_order.ENV_SWITCH] = self.saved


class TestInstalled(unittest.TestCase):
    def test_generate_gcode_wrapped_on_expected_code(self):
        """``GenerateGCode`` de FreeCAD 1.1.4 enveloppé dès que l'ébauche 3D est chargée (empreinte vérifiée)."""
        mod = opsmod.strategy_module("rough3d")
        self.assertTrue(getattr(mod.GenerateGCode, "cam2027_ordered", False))


def _entry(cx, cy, path, top, bottom):
    return {"HelixCenterPoint": (cx, cy), "StartPoint": (cx + 1.0, cy), "AdaptivePaths": [(0, path)],
            "ReturnMotionType": 1, "TopDepth": top, "BottomDepth": bottom}


def _square(cx, cy, h):
    return [(cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h), (cx - h, cy + h), (cx - h, cy - h)]


class TestOrder(unittest.TestCase):
    def test_pockets_emptied_one_after_the_other(self):
        """Deux niveaux de 3 alvéoles éloignées : chaque alvéole vidée sur ses deux niveaux avant la suivante ;
        un même endroit garde l'ordre de ses niveaux."""
        res = []
        for top, bottom in ((1.0, -2.0), (-2.0, -5.0)):
            for cx in (0.0, 100.0, 200.0):
                res.append(_entry(cx, 0.0, _square(cx, 0.0, 4.0), top, bottom))
        order = rough_order.order_results(res, 3.0)
        self.assertEqual(order, [0, 3, 1, 4, 2, 5])

    def test_overlapping_passes_keep_their_order(self):
        """Une passe qui touche une passe précédente (même niveau ou non) n'est jamais placée avant elle."""
        res = [_entry(0.0, 0.0, _square(0.0, 0.0, 10.0), 1.0, -2.0),
               _entry(200.0, 0.0, _square(200.0, 0.0, 5.0), 1.0, -2.0),
               _entry(17.0, 0.0, _square(17.0, 0.0, 5.0), 1.0, -2.0),  # 2 mm de la première : disques en contact
               _entry(200.0, 0.0, _square(200.0, 0.0, 5.0), -2.0, -5.0)]
        preds = rough_order.precedence(res, 3.0)
        self.assertIn(0, preds[2])
        self.assertIn(1, preds[3])
        self.assertNotIn(0, preds[1])
        order = rough_order.order_results(res, 3.0, start=(200.0, 0.0))
        self.assertLess(order.index(0), order.index(2))
        self.assertLess(order.index(1), order.index(3))


    def test_wider_tool_parts_keep_the_order(self):
        """Deux alvéoles à 10 mm l'une de l'autre (disques de fraise disjoints), deux niveaux. Sans partie plus
        large, chaque alvéole est vidée en entier avant l'autre ; avec un porte-outil de rayon 10 à 2 mm au-dessus
        de la pointe (il descendrait dans le haut de la voisine encore plein), l'ordre par niveau est gardé ; à
        40 mm au-dessus de la pointe (toujours hors de la matière), l'ordre libre revient."""
        res = []
        levels = []
        for top, bottom in ((1.0, -2.0), (-2.0, -5.0)):
            for cx in (0.0, 14.0):
                res.append(_entry(cx, 0.0, _square(cx, 0.0, 1.0), top, bottom))
                levels.append((top, bottom))
        free = rough_order.order_results(res, 3.0, levels=levels)
        self.assertEqual(free, [0, 2, 1, 3])
        held = rough_order.order_results(res, 3.0, wide=[(2.0, 10.0)], levels=levels)
        self.assertEqual(held, [0, 1, 2, 3])
        high = rough_order.order_results(res, 3.0, wide=[(40.0, 10.0)], levels=levels)
        self.assertEqual(high, [0, 2, 1, 3])


class TestLowerMoves(unittest.TestCase):
    def _cmds(self, moves):
        import Path

        return [Path.Command(n, p) for n, p in moves]

    def test_descent_in_air_is_rapid_until_above_material(self):
        """Descente de Z 4 à Z -2 au-dessus d'un brut à Z 1 : rapide jusqu'à Z 2, puis avance ; une descente sur
        un endroit déjà vidé à Z -2 va en rapide jusqu'à Z -1."""
        from cam2027.project import sim

        prof = sim.ToolProfile("flat", 6.0)
        cmds = self._cmds([("G0", {"X": 10.0, "Y": 10.0, "Z": 6.0}), ("G0", {"Z": 4.0}),
                           ("G1", {"X": 10.0, "Y": 10.0, "Z": -2.0, "F": 10.0}),
                           ("G1", {"X": 30.0, "Y": 10.0, "F": 30.0}), ("G1", {"X": 30.0, "Y": 14.0, "F": 30.0}),
                           ("G1", {"X": 10.0, "Y": 14.0, "F": 30.0}),
                           ("G0", {"Z": 1.0}), ("G0", {"X": 20.0, "Y": 12.0}),
                           ("G1", {"Z": -2.0, "F": 10.0})])
        new, stats = rough_order.lower_moves(cmds, (0.0, 0.0, 50.0, 30.0, 1.0), prof)
        moves = [(c.Name, round(c.Parameters.get("Z", float("nan")), 6)) for c in new if "Z" in c.Parameters]
        self.assertIn(("G0", 2.0), moves)
        self.assertIn(("G0", -1.0), moves)
        self.assertEqual(stats["descents"], 2)
        # jamais de rapide sous la matière : rejoué dans le contrôle
        z = sim.ZMap(0.0, 0.0, 50.0, 30.0, 1.0, 0.25)
        segs, _p = sim.path_segments(new)
        for rapid, a, b in segs:
            z.sweep(a, b, prof, rapid=rapid)
        self.assertEqual(z.rapid_hits, 0)

    def _pocket_then_transit(self, target):
        """Poche 20 x 10 vidée à Z -2 (passes horizontales, fin au milieu), remontée à la hauteur de dégagement,
        transit vers ``target`` à la hauteur de sécurité, descente."""
        moves = [("G0", {"X": 10.0, "Y": 10.0, "Z": 6.0}), ("G0", {"Z": 4.0}),
                 ("G1", {"X": 10.0, "Y": 10.0, "Z": -2.0, "F": 10.0})]
        for y in (10.0, 12.0, 14.0, 16.0, 18.0, 20.0):
            moves += [("G1", {"X": 10.0, "Y": y, "F": 30.0}), ("G1", {"X": 30.0, "Y": y, "F": 30.0})]
        moves += [("G1", {"X": 22.0, "Y": 15.0, "F": 30.0}),  # fin à l'intérieur (pas tangente au brut)
                  ("G0", {"Z": 6.0}), ("G0", {"X": target[0], "Y": target[1], "Z": 6.0}),
                  ("G0", {"X": target[0], "Y": target[1], "Z": 4.0}),
                  ("G1", {"X": target[0], "Y": target[1], "Z": -5.0, "F": 10.0})]
        return self._cmds(moves)

    def test_transit_over_machined_area_is_lowered(self):
        """Transit d'un bout à l'autre de la poche déjà vidée : à 1 mm au-dessus du fond (Z -1) au lieu de Z 6,
        puis descente ; jamais de rapide dans la matière."""
        from cam2027.project import sim

        prof = sim.ToolProfile("flat", 6.0)
        new, stats = rough_order.lower_moves(self._pocket_then_transit((15.0, 15.0)), (0.0, 0.0, 50.0, 40.0, 1.0),
                                             prof)
        self.assertEqual(stats["links"], 1)
        self.assertLess(max(c.Parameters.get("Z", -9.0) for c in new[-4:]), 0.0)
        z = sim.ZMap(0.0, 0.0, 50.0, 40.0, 1.0, 0.25)
        for rapid, a, b in sim.path_segments(new)[0]:
            z.sweep(a, b, prof, rapid=rapid)
        self.assertEqual(z.rapid_hits, 0)

    def test_transit_over_unvisited_area_stays_at_clearance(self):
        """Transit vers un endroit jamais usiné (bride possible) : gardé à la hauteur de dégagement."""
        from cam2027.project import sim

        prof = sim.ToolProfile("flat", 6.0)
        new, stats = rough_order.lower_moves(self._pocket_then_transit((42.0, 30.0)), (0.0, 0.0, 50.0, 40.0, 1.0),
                                             prof)
        self.assertEqual(stats["links"], 0)
        self.assertIn(6.0, [c.Parameters.get("Z") for c in new if c.Name == "G0" and "X" in c.Parameters])

    def test_slopes_are_not_counted_as_removed(self):
        """Une hélice / pente n'est pas simulée : une descente au-dessus d'elle seule reste en avance depuis
        la marge au-dessus du brut (la carte surestime la matière)."""
        from cam2027.project import sim

        prof = sim.ToolProfile("flat", 6.0)
        cmds = self._cmds([("G0", {"X": 10.0, "Y": 10.0, "Z": 4.0}),
                           ("G1", {"X": 20.0, "Y": 10.0, "Z": -2.0, "F": 10.0}),
                           ("G0", {"Z": 4.0}), ("G0", {"X": 15.0, "Y": 10.0}),
                           ("G1", {"Z": -2.0, "F": 10.0})])
        new, stats = rough_order.lower_moves(cmds, (0.0, 0.0, 50.0, 30.0, 1.0), prof)
        self.assertEqual([c.Parameters.get("Z") for c in new if c.Name == "G0" and "X" not in c.Parameters][-1], 2.0)


class TestLevelsCache(unittest.TestCase):
    def test_second_compute_reuses_levels(self):
        """Mêmes pièce, brut et niveaux : régions reprises du cache de la session (aucun processus relancé),
        mêmes formes ; un brut différent les recalcule."""
        from cam2027.project import parallel_levels as pl

        model = grid_plate()
        stock = Part.makeBox(104, 84, 11, V(-2, -2, 0))
        zs = [8.5, 5.5, 2.5, 0.5]
        calls = []
        real = pl._compute

        def counted(*a, **k):
            calls.append(len(a[2]))
            return real(*a, **k)

        pl._compute = counted
        try:
            first = pl.compute(model, stock, zs)
            second = pl.compute(model, stock, zs)
            pl.compute(model, Part.makeBox(104, 84, 12, V(-2, -2, 0)), zs)
        finally:
            pl._compute = real
        self.assertIsNotNone(first)
        self.assertEqual(calls, [4, 4])
        for a, b in zip(first, second):
            for x, y in zip(a, b):
                if x is None or x.isNull():
                    self.assertTrue(y is None or y.isNull())
                else:
                    self.assertAlmostEqual(x.Area, y.Area, places=9)
                    self.assertEqual(len(x.Faces), len(y.Faces))


class TestGridPlate(unittest.TestCase):
    def tearDown(self):
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)

    def test_fewer_rapids_same_material(self):
        """Plaque à 12 alvéoles, ébauche 3D de la pièce entière : mêmes résultats adaptatifs, avec puis sans
        l'ordre ; rapides et sauts réduits, descentes en avance de plongée réduites, même carte de matière
        (volume à 0,5 %), aucune entaille, aucun rapide dans la matière."""
        import numpy as np

        lib = starter_library()
        proj = Project.create("N2", lib)
        obj = proj.doc.addObject("Part::Feature", "Part")
        obj.Shape = grid_plate()
        proj.doc.recompute()
        proj.create_job([obj], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        endmill = lib.search("6 mm flat end mill")[0]
        preset = endmill.presets[0]
        params = default_params("rough3d", endmill, preset.resolve(endmill))  # réglages de l'interface
        params["StockToLeave"] = 0.5
        op, _rec = proj.add_operation("rough3d", "Rough", lib.assemblies_for_tool(endmill.id)[0].id,
                                      preset.id, base=[(obj, [])], params=params)
        wide = rough_order._wide_parts(op, None, 3.0)
        self.assertTrue(wide and all(r > 3.0 for _lo, r in wide), wide)  # porte-outil de l'assemblage
        self.assertGreater(min(lo for lo, _r in wide), 6.0)
        with _Env("0"):
            op.touch()
            proj.compute()
            before = rapid_stats(op.Path)
            rep0 = proj.material_check()
            top0 = proj.last_zmap.top.copy()
        with _Env("1"):
            op.touch()
            proj.compute()  # entrées inchangées : FreeCAD reprend les mêmes résultats adaptatifs
            after = rapid_stats(op.Path)
            rep1 = proj.material_check()
            top1 = proj.last_zmap.top.copy()
        self.assertGreater(before["jumps30"], 10, before)
        self.assertLess(after["jumps30"], before["jumps30"] / 3.0, (before, after))
        self.assertLess(after["rapid"], 0.7 * before["rapid"], (before, after))
        self.assertLess(after["slow"], before["slow"], (before, after))
        for rep in (rep0, rep1):
            self.assertLessEqual(rep["gouge_max"] or 0.0, 0.02, rep["gouge_at"])
            self.assertEqual(rep["rapid_hits"], 0, rep["rapid_hit_at"])
        self.assertAlmostEqual(rep1["removed_volume"], rep0["removed_volume"], delta=0.005 * rep0["removed_volume"])
        self.assertLess(float(np.abs(top1 - top0).max()), 0.01)


if __name__ == "__main__":
    unittest.main()
