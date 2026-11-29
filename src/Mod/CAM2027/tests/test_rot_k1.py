# SPDX-License-Identifier: LGPL-2.1-or-later
"""Finition 3D rotative (correctifs K1) : pointe jamais au-delà de l'axe A, ébauche bornée à la matière, avance
bornée par la vitesse maximale de A, liaisons entre lignes voisines, sens des niveaux d'ébauche, surépaisseur de la
finition, longueur de coupe."""

import math
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector
STOCK = 25.0
BALL = ("drop", 6.0, 3.0, 24.0)
#: plaque inclinée de 20° autour de l'axe (sous l'axe à A = 0, ses grandes facettes remontent au-dessus plus loin
#: en Y) et petit bloc juste sous l'axe : à A = 0 la fraise ne voit que la plaque, la pointe passait sous l'axe et
#: traversait le bloc (le défaut de la figurine, pièce sans matière au-dessus de l'axe à certains angles)
SLAB = ((0.0, -15.0, -6.0), (40.0, 15.0, -3.0), math.radians(20.0))
BLOCK = ((10.0, -2.0, -2.5), (30.0, 2.0, -1.0), 0.0)


def _box(spec):
    (x0, y0, z0), (x1, y1, z1), a = spec
    box = Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))
    box.rotate(V(0, 0, 0), V(1, 0, 0), math.degrees(a))
    return box


def _sdf(spec, P):
    """Distance signée des points ``P`` (n, 3) à une boîte tournée de ``a`` autour de X (négative dedans)."""
    import numpy as np

    (x0, y0, z0), (x1, y1, z1), a = spec
    c, s = math.cos(a), math.sin(a)
    q = np.c_[P[:, 0], P[:, 1] * c + P[:, 2] * s, -P[:, 1] * s + P[:, 2] * c]  # rotation inverse
    lo, hi = np.array([x0, y0, z0]), np.array([x1, y1, z1])
    ctr, half = (lo + hi) / 2.0, (hi - lo) / 2.0
    d = np.abs(q - ctr) - half
    return np.linalg.norm(np.maximum(d, 0.0), axis=1) + np.minimum(d.max(axis=1), 0.0)


def ball_gouge(moves, specs, radius, rt, step=0.2):
    """Entaille maximale de la boule (rayon ``rt``) dans les boîtes ``specs`` le long des coupes (X, A, Z
    interpolés linéairement, comme la machine)."""
    import numpy as np

    pts, prev = [], None
    for m in moves:
        kind, x, y, z = m[:4]
        if kind != "rapid" and prev is not None:
            n = max(1, int(math.ceil(max(abs(x - prev[0]), abs(y - prev[1]), abs(z - prev[2])) / step)))
            t = np.arange(1, n + 1) / float(n)
            pts.append(np.c_[prev[0] + (x - prev[0]) * t, prev[1] + (y - prev[1]) * t, prev[2] + (z - prev[2]) * t])
        prev = (x, y, z)
    P = np.vstack(pts)
    th, rc = P[:, 1] / radius, radius + P[:, 2] + rt
    C = np.c_[P[:, 0], rc * np.sin(th), rc * np.cos(th)]
    return float(max((rt - _sdf(s, C)).max() for s in specs))


def _model(specs):
    from cam2027.project import rotary

    return rotary.RotaryModel([_box(s) for s in specs], (0.0, 0.0))


class TestTipStaysOnItsSide(unittest.TestCase):
    """Constat 0 : à un angle sans matière au-dessus de l'axe, la fraise traversait l'axe et entaillait la pièce."""

    def _check(self, moves, info):
        cuts = [m for m in moves if m[0] != "rapid"]
        self.assertGreaterEqual(min(m[3] for m in cuts), -STOCK - 1e-9)  # pointe jamais sous l'axe
        # avant le correctif : 2,0 mm dans le bloc ; reste la flèche d'une corde de l'échantillon (0,5 mm) autour
        # d'une arête du bloc, 0,033 mm, la même partout ailleurs sur la pièce
        self.assertLess(ball_gouge(moves, (SLAB, BLOCK), STOCK, 3.0), 0.05)

    def test_finishing_lines(self):
        from cam2027.project import rotary

        model = _model((SLAB, BLOCK))
        moves, info = rotary.rotary_moves(model, STOCK, rotary.cutter_from_spec(BALL), 3.0, 1.0, 0.5, 5.0)
        self._check(moves, info)

    def test_roughing_bounded_to_the_material(self):
        """Ébauche radiale : niveaux de 2 mm de la surface du brut jusqu'à l'axe au plus (pas en dessous)."""
        from cam2027.project import rotary

        model = _model((SLAB, BLOCK))
        moves, info = rotary.rotary_moves(model, STOCK, rotary.cutter_from_spec(BALL), 3.0, 1.0, 0.5, 5.0,
                                          step_down=2.0)
        self._check(moves, info)
        self.assertLessEqual(info["levels"], int(math.ceil(STOCK / 2.0)) + 1)

    def test_spiral(self):
        from cam2027.project import rotary

        model = _model((SLAB, BLOCK))
        moves, info = rotary.rotary_moves(model, STOCK, rotary.cutter_from_spec(BALL), 3.0, 2.0, 0.5, 5.0,
                                          spiral=True)
        self._check(moves, info)

    def test_final_check_refuses_a_tip_below_the_axis(self):
        """Contrôle final : une hauteur sous l'axe (fraise qui ne trouve pas la pièce) est refusée, pas écrite."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        with self.assertRaises(UserError) as ctx:
            rotary.check_tip_above_axis([("rapid", 0.0, 0.0, 5.0), ("plunge", 0.0, 0.0, -26.0)], STOCK)
        self.assertIn("axis", str(ctx.exception))
        rotary.check_tip_above_axis([("rapid", 0.0, 0.0, 5.0), ("plunge", 0.0, 0.0, -25.0)], STOCK)


def box_project(name, max_feed_deg_min=3600.0, size=(60.0, 30.0, 30.0)):
    """Boîte centrée sur l'axe A dans un brut rond R25 x 100, profil grbl avec A (course ± 100 000°)."""
    import os
    import tempfile

    from cam2027.project.machine import MachineProfile, RotaryAxis
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    path = os.path.join(tempfile.mkdtemp(prefix="cam2027-rk1-"), "box.step")
    lx, ly, lz = size
    Part.makeBox(lx, ly, lz, V(-lx / 2.0, -ly / 2.0, -lz / 2.0)).exportStep(path)
    lib = starter_library()
    machine = MachineProfile("test", controller="grbl", post_processor="grbl",
                             post_processor_args="--no-show-editor --precision=4")
    machine.rotary = RotaryAxis(present=True, about="X", center_offset_mm=(0.0, 0.0), positive_direction="right_hand",
                                min_deg=-100000.0, max_deg=100000.0, max_feed_deg_min=max_feed_deg_min)
    proj = Project.create(name, lib, machine)
    part = proj.import_model(path, label="Box").objects[0]
    proj.create_job([part], stock={"kind": "cylinder_x", "radius": STOCK, "length": 100.0, "x_start": -50.0,
                                   "center": (0.0, 0.0)})
    ball = lib.search("6 mm ball end mill")[0]
    return proj, lib.assemblies_for_tool(ball.id)[0], ball


def a_rates(text):
    """Vitesses de A (deg/min) des coupes G93 du G-code posté."""
    import re

    rates, inverse, a, motion = [], False, None, None
    for raw in text.splitlines():
        line = raw.split("(")[0].strip()
        if "G93" in line:
            inverse = True
        if "G94" in line:
            inverse = False
        for g in re.findall(r"\bG0*([0-3])\b", line):
            motion = g
        words = dict((k, float(v)) for k, v in re.findall(r"([AF])(-?\d+\.?\d*)", line))
        if "A" in words:
            if inverse and motion == "1" and a is not None and "F" in words:
                rates.append(abs(words["A"] - a) * words["F"])
            a = words["A"]
    return rates


class TestAxisSpeed(unittest.TestCase):
    """Constats 1 et 25 : en spirale, le F en temps inverse dépassait la vitesse maximale de A ; l'opération était
    « calculée » sans avertissement, puis l'export bloqué (5730 deg/min sur la boîte, maximum 3600)."""

    def test_spiral_feed_bounded_by_the_a_axis(self):
        from cam2027.project import rotary

        proj, asm, ball = box_project("K1 spiral A speed")
        self.addCleanup(proj.close)
        op, rec = rotary.add_operation(proj, "rotary3d", "Spiral", asm.id, ball.presets[0].id,
                                       params={"stepover": 1.0, "sample": 0.25, "spiral": True})
        self.assertTrue(any(w.startswith("A axis max feed 3600 deg/min") for w in rec["warnings"]), rec["warnings"])
        text, analysis, issues = proj.preview_gcode()
        self.assertNotIn("error", [lvl for lvl, _m in issues], issues)
        rates = a_rates(text)
        self.assertGreater(len(rates), 1000)
        self.assertLessEqual(max(rates), 3600.0)
        self.assertGreater(max(rates), 3500.0)  # ralenti juste ce qu'il faut
        rotary.generate(proj, op)  # recalcul : l'avertissement n'est pas répété
        self.assertEqual(sum(1 for w in proj.registry[op.Name]["warnings"] if w.startswith("A axis max feed")), 1)

    def test_no_limit_no_change(self):
        """Profil sans vitesse maximale de A : F inchangé (avance / longueur), aucun avertissement."""
        from cam2027.project import wrap

        moves = [("rapid", 0.0, 0.0, 5.0), ("plunge", 0.0, 0.0, -1.0), ("cut", 0.0, 10.0, -1.0)]
        free = wrap.wrap_moves(moves, 20.0, (0.0, 0.0), 1, 1000.0, 300.0)
        stats = {}
        same = wrap.wrap_moves(moves, 20.0, (0.0, 0.0), 1, 1000.0, 300.0, 1.0e9, stats)
        self.assertEqual(free, same)
        self.assertNotIn("slowed", stats)
        slow = wrap.wrap_moves(moves, 20.0, (0.0, 0.0), 1, 1000.0, 300.0, 600.0, stats)
        self.assertEqual(stats["slowed"], len([ln for ln in slow if ln.startswith("G1") and "A0.0000" not in ln]))
        self.assertLessEqual(max(a_rates("\n".join(slow))), 600.0)


if __name__ == "__main__":
    unittest.main()
