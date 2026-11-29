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
    """Entaille maximale de la boule (rayon ``rt``) dans les boîtes ``specs`` le long des mouvements, rapides et
    liaisons compris (X, A, Z interpolés linéairement, comme la machine)."""
    import numpy as np

    pts, prev = [], None
    for m in moves:
        kind, x, y, z = m[:4]
        if prev is not None:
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
        self.assertEqual(len(rec["generated_warnings"]), 1, rec["warnings"])  # avertissement traduit, une fois
        self.assertIn("3600", rec["generated_warnings"][0])
        self.assertIn(rec["generated_warnings"][0], rec["warnings"])
        text, analysis, issues = proj.preview_gcode()
        self.assertNotIn("error", [lvl for lvl, _m in issues], issues)
        rates = a_rates(text)
        self.assertGreater(len(rates), 1000)
        self.assertLessEqual(max(rates), 3600.0)
        self.assertGreater(max(rates), 3500.0)  # ralenti juste ce qu'il faut
        rotary.generate(proj, op)  # recalcul : l'avertissement n'est pas répété
        again = proj.registry[op.Name]
        self.assertEqual(sum(1 for w in again["warnings"] if "3600" in w), 1, again["warnings"])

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

    def test_bound_survives_the_post_rounding(self):
        """A et F arrondis par le post-processeur (``--precision=2`` : un pas de 1,002° peut s'écrire 1,01°) :
        toujours sous la vitesse maximale de A, telle que le contrôle de l'export la relit."""
        import re

        from cam2027.project import wrap

        def rounded(line, p):
            return re.sub(r"([AF])(-?\d+\.\d+)", lambda m: "%s%.*f" % (m.group(1), p, float(m.group(2))), line)

        moves = [("rapid", 0.0, 0.0, 5.0), ("plunge", 0.0, 0.0, -1.0), ("cut", 3.0, 7.3, -1.0), ("cut", 6.0, 0.4, -2.0)]
        for p in (2, 3, 4):
            lines = wrap.wrap_moves(moves, 20.0, (0.0, 0.0), 1, 3000.0, 300.0, 3600.0, {}, p)
            self.assertLessEqual(max(a_rates("\n".join(rounded(ln, p) for ln in lines))), 3600.0, p)


BOX = ((-30.0, -15.0, -15.0), (30.0, 15.0, 15.0), 0.0)


def _safe_retracts(moves, safe_z):
    return sum(1 for a, b in zip(moves, moves[1:]) if a[0] != "rapid" and b[0] == "rapid" and b[3] >= safe_z - 1e-9)


class TestLinesLinks(unittest.TestCase):
    """Constats 2, 3 et 6 sur la boîte 60 x 30 x 30 (brut R25, boule 6) : remontée au plan de sécurité entre deux
    lignes voisines, tour de A à chaque niveau d'ébauche, surépaisseur gardée par la finition."""

    @classmethod
    def setUpClass(cls):
        cls.model = _model((BOX,))

    def _moves(self, **kw):
        from cam2027.project import rotary

        args = dict(stepover=0.5, sample=0.5)
        args.update(kw)
        return rotary.rotary_moves(self.model, STOCK, rotary.cutter_from_spec(BALL), 3.0, args.pop("stepover"),
                                   args.pop("sample"), 5.0, **args)

    def test_neighbour_lines_are_linked(self):
        """Avant : une remontée à R + 5 par ligne (267 sur la boîte) ; après : la fraise passe d'une ligne à la
        voisine à 1 mm au-dessus de la matière, sans rien toucher (rapides et liaisons compris). Finition seule :
        la ligne voisine est encore sous le brut plein, la plongée part toujours de R + 1 ; après une ébauche, elle
        part de 1 mm au-dessus du niveau d'ébauche ou de la pièce."""
        moves, info = self._moves()
        self.assertLessEqual(_safe_retracts(moves, 5.0), 1, info)
        starts = [a[3] for a, b in zip(moves, moves[1:]) if b[0] == "plunge"]
        self.assertLessEqual(max(starts), 1.05)  # 1 mm + ce que la boule perd sur un demi-pas (0,01 mm)
        self.assertLess(ball_gouge(moves, (BOX,), STOCK, 3.0), 0.05)
        moves, info = self._moves(stepover=1.0, step_down=2.0, leave=0.5)
        self.assertLessEqual(_safe_retracts(moves, 5.0), info["levels"] * 4, info)  # avant : 670 (une par ligne)
        plunges = sorted(a[3] - b[3] for a, b in zip(moves, moves[1:]) if b[0] == "plunge")
        self.assertLess(plunges[len(plunges) // 2], 3.6)  # liaison : 1 mm + passe ou surépaisseur
        self.assertLess(ball_gouge(moves, (BOX,), STOCK, 3.0), 0.05)

    def test_roughing_levels_do_not_turn_back(self):
        """Ébauche en lignes : un niveau sur deux à l'envers, aucun rapide de près d'un tour en A entre deux
        niveaux (avant : A357 -> A0 à chaque niveau)."""
        moves, info = self._moves(stepover=1.0, step_down=2.0, leave=0.5)
        self.assertGreater(info["levels"], 3)
        turn = 2.0 * math.pi * STOCK
        jumps = [abs(b[2] - a[2]) for a, b in zip(moves, moves[1:]) if b[0] == "rapid"]
        self.assertLess(max(jumps), turn / 4.0)
        self.assertLess(ball_gouge(moves, (BOX,), STOCK, 3.0), 0.05)

    def test_finishing_after_roughing_reaches_the_part(self):
        """Avec une ébauche et une surépaisseur, la finition va jusqu'à la pièce (avant : faces à +0,5 mm) ; sans
        ébauche, la surépaisseur reste (finition laissant de la matière)."""
        moves, _i = self._moves(stepover=1.0, step_down=2.0, leave=0.5)
        self.assertAlmostEqual(min(m[3] for m in moves if m[0] == "cut"), 15.0 - STOCK, delta=1e-6)
        moves, _i = self._moves(stepover=1.0, leave=0.5)
        self.assertAlmostEqual(min(m[3] for m in moves if m[0] == "cut"), 15.5 - STOCK, delta=1e-6)


class TestCuttingLength(unittest.TestCase):
    """Constat 5 : aucune alerte quand la pointe descend plus bas que la longueur de coupe de la fraise."""

    def test_warning_beyond_the_flute_length(self):
        from cam2027.project import rotary

        proj, asm, ball = box_project("K1 flute", size=(60.0, 10.0, 10.0))
        self.addCleanup(proj.close)
        flute = ball.geometry.flute_length
        self.assertTrue(flute and flute < 20.0, flute)  # faces à R5 : 20 mm sous le brut R25
        _op, rec = rotary.add_operation(proj, "rotary3d", "Deep", asm.id, ball.presets[0].id,
                                        params={"stepover": 1.0, "sample": 0.5})
        self.assertTrue(any(str(int(flute)) in w for w in rec["generated_warnings"]), rec["warnings"])
        _op, rec = rotary.add_operation(proj, "rotary3d", "Roughed", asm.id, ball.presets[0].id,
                                        params={"stepover": 1.0, "sample": 0.5, "step_down": 3.0})
        self.assertEqual(rec["generated_warnings"], [], rec["warnings"])

class TestOtherCuttersSorted(unittest.TestCase):
    """Constat 4 : seules les facettes utiles à la boule étaient triées ; pour la plate, la torique et la V, toute la
    bande sous la fraise allait à OpenCamLib (figurine, V de 12,7 : 535 Mo et 1,6 s par angle). Le tri vaut
    maintenant pour toutes les fraises, mêmes hauteurs qu'OpenCamLib sur toutes les facettes."""

    def test_same_heights_with_and_without_sorting(self):
        import numpy as np
        from cam2027.project import rotary

        shape = Part.makeCylinder(12, 60, V(0, 0, 0), V(1, 0, 0)).fuse(Part.makeSphere(6, V(20, 0, 11))).cut(
            Part.makeBox(8, 30, 6, V(35, -15, 8)))
        model = rotary.RotaryModel([shape, _box(SLAB), _box(BLOCK)], (0.0, 0.0), deflection=0.05)
        real = rotary._above_floor
        culled = []

        def spy(*args):
            out = real(*args)
            culled.append(int((~out[args[4]]).sum()))
            return out

        xs = np.linspace(model.x_min, model.x_max, 161)
        for spec in (("cyl", 6.0, 24.0), ("drop", 6.0, 1.0, 24.0), ("cone", 12.7, math.radians(30.0), 50.8),
                     ("cylcone", 0.4, 6.0, math.radians(45.0))):
            cutter = rotary.cutter_from_spec(spec)
            reach = cutter.getRadius() + 0.5
            for theta in (0.0, 0.7, 2.1, 3.9, 5.5):
                try:
                    rotary._above_floor = spy
                    got = model.heights(theta, xs, cutter, reach)
                    rotary._above_floor = lambda X, yr, zr, f, keep, *a: np.ones(len(f), dtype=bool)
                    ref = model.heights(theta, xs, cutter, reach)
                finally:
                    rotary._above_floor = real
                self.assertTrue(np.array_equal(np.isnan(got), np.isnan(ref)), (spec, theta))
                both = ~np.isnan(ref)
                self.assertLess(float(np.abs(got[both] - ref[both]).max()), 1e-9, (spec, theta))
            self.assertGreater(sum(culled), 0, spec)
            del culled[:]


class _FakeModel(object):
    """Pièce donnée par ses hauteurs (pointe au-dessus de l'axe) en fonction de X seulement : ``heights(xs)``."""

    def __init__(self, fn, x0=0.0, x1=20.0, r_max=STOCK):
        self.fn, self.x_min, self.x_max, self.r_max = fn, x0, x1, r_max

    def heights(self, theta, xs, cutter, reach):
        return self.fn(xs)


def max_engagement(moves):
    """Plus grande profondeur prise d'un coup en un point calculé : matière déjà enlevée là (surface du brut au
    départ) moins la nouvelle hauteur de la pointe, coupes et plongées."""
    done, worst = {}, 0.0
    for m in moves:
        if m[0] == "rapid":
            continue
        key = (round(m[1], 6), round(m[2], 6))
        before = done.get(key, 0.0)
        worst = max(worst, before - m[3])
        done[key] = min(before, m[3])
    return worst


def rapid_hits(moves, radius, kind, rt, x0, x1, res=0.25, tol=0.1):
    """Rapides qui entrent dans la matière restante : carte radiale enlevée au fur et à mesure (coupes et plongées,
    dans l'ordre), chaque rapide sondé avant (fraise : boule ou plate). Liste de (indice, profondeur)."""
    import numpy as np
    from cam2027.project import rotary

    rmap = rotary.RadialMap(x0, x1, 0.0, 2.0 * math.pi, radius, res_x=res)

    def entry(x, theta, rho):
        """Rayon où la fraise (pointe à ``rho``) entre sur chaque rayon de sa fenêtre (comme ``RadialMap.cut``)."""
        i0, i1 = np.searchsorted(rmap.xs, [x - rt, x + rt])
        half = math.asin(min(1.0, rt / max(rho, rt))) + 1e-9
        t = rmap.ts
        d = (t - theta + math.pi) % (2.0 * math.pi) - math.pi
        js = np.flatnonzero(np.abs(d) <= half)
        if i0 >= i1 or not len(js):
            return None
        dx = (rmap.xs[i0:i1] - x)[:, None]
        dd = d[js][None, :]
        if kind == "ball":
            cc = rho + rt
            b = cc * np.cos(dd)
            disc = b * b - (cc * cc + dx * dx - rt * rt)
            r = np.where(disc >= 0, b - np.sqrt(np.maximum(disc, 0.0)), np.inf)
        else:
            w = np.sqrt(np.maximum(rt * rt - dx * dx, 0.0))
            r = np.where((np.abs(dx) <= rt) & (rho * np.abs(np.tan(dd)) <= w), rho / np.cos(dd), np.inf)
        return (slice(i0, i1), js), r

    hits, prev = [], None
    for k, m in enumerate(moves):
        kind_m, x, y, z = m[:4]
        if prev is not None:
            px, py, pz = prev
            n = max(1, int(math.ceil(max(abs(x - px), abs(y - py), abs(z - pz)) / (res / 2.0))))
            for s in range(1, n + 1):
                t = float(s) / n
                qx, qy, qz = px + (x - px) * t, py + (y - py) * t, pz + (z - pz) * t
                if qz >= 0.0:
                    continue  # au-dessus du brut
                e = entry(qx, (qy / radius) % (2.0 * math.pi), radius + qz)
                if e is None:
                    continue
                (si, js), r = e
                sub = rmap.r[si][:, js]
                if kind_m == "rapid":
                    depth = float((sub - r).max())
                    if depth > tol:
                        hits.append((k, round(depth, 3)))
                        break
                else:
                    rmap.r[si.start:si.stop, js] = np.minimum(sub, r)
        prev = (x, y, z)
    return hits


class TestLinksStayInCutMaterial(unittest.TestCase):
    """Constat 2 : les liaisons sous le plan de sécurité ne traversent que de la matière déjà enlevée (brut enlevé
    niveau par niveau, dans l'ordre du parcours)."""

    def test_box_roughing_links(self):
        from cam2027.project import rotary

        model = _model((BOX,))
        moves, info = rotary.rotary_moves(model, STOCK, rotary.cutter_from_spec(BALL), 3.0, 1.0, 0.5, 5.0,
                                          step_down=2.0, leave=0.5)
        self.assertGreater(info["levels"], 4)
        links = [m for m in moves if m[0] == "rapid" and m[3] < 0.0]
        self.assertGreater(len(links), 100)  # des liaisons dans le brut (déjà enlevé)
        self.assertEqual(rapid_hits(moves, STOCK, "ball", 3.0, -34.0, 34.0), [])
        # contrôle du contrôle : un rapide à 5 mm sous le brut intact est vu
        self.assertTrue(rapid_hits([("rapid", 0.0, 0.0, 5.0), ("rapid", 0.0, 0.0, -5.0), ("rapid", 0.0, 30.0, -5.0)],
                                   STOCK, "ball", 3.0, -34.0, 34.0))


class TestAfterReview(unittest.TestCase):
    """Relecture Astra : liaisons au travers du brut laissé entre des lignes écartées, niveau d'ébauche sauté sur un
    point seul, dernière ébauche absente avec une surépaisseur, rotation sautée la pointe sur l'axe."""

    def _cutter(self):
        from cam2027.project import rotary

        return rotary.cutter_from_spec(("cyl", 6.0, 24.0))

    def test_no_link_through_stock_left_between_spread_lines(self):
        """Pièce R5 dans un brut R25, pas de 2 mm au rayon de la pièce : 10 mm entre les lignes au rayon du brut,
        plus que la fraise ; d'un niveau à l'autre il reste du brut entre les lignes, aucune liaison en A sous la
        surface du brut."""
        import numpy as np
        from cam2027.project import rotary

        model = _FakeModel(lambda xs: np.full(len(xs), 5.0), r_max=5.0)
        moves, info = rotary.rotary_moves(model, STOCK, self._cutter(), 3.0, 2.0, 1.0, 5.0, step_down=2.0)
        under = [(a, b) for a, b in zip(moves, moves[1:])
                 if a[0] == b[0] == "rapid" and abs(b[2] - a[2]) > 1e-9 and b[3] < 0.0]
        self.assertEqual(under, [])
        self.assertGreater(info["levels"], 5)

    def test_single_point_rough_levels_are_cut(self):
        """Gorge plus étroite qu'un pas d'échantillon au bout de la pièce (épaulement à -1, gorge à -15) : chaque
        niveau d'ébauche y plonge, jamais plus d'une passe d'un coup."""
        import numpy as np
        from cam2027.project import rotary

        model = _FakeModel(lambda xs: np.where(xs > 19.9, STOCK - 15.0, STOCK - 1.0))
        moves, _info = rotary.rotary_moves(model, STOCK, self._cutter(), 3.0, 3.0, 1.0, 5.0, step_down=2.0)
        self.assertLessEqual(max_engagement(moves), 2.0 + 1e-6)

    def test_last_roughing_at_the_stock_to_leave(self):
        """4 mm à enlever, passe 3, surépaisseur 1 : une ébauche à -3 (la surépaisseur) puis la finition de 1 mm ;
        avant : aucune ébauche, la finition prenait 4 mm d'un coup."""
        import numpy as np
        from cam2027.project import rotary

        model = _FakeModel(lambda xs: np.full(len(xs), STOCK - 4.0))
        moves, info = rotary.rotary_moves(model, STOCK, self._cutter(), 3.0, 3.0, 1.0, 5.0, step_down=3.0, leave=1.0)
        self.assertLessEqual(max_engagement(moves), 3.0 + 1e-6)
        self.assertAlmostEqual(min(m[3] for m in moves if m[0] != "rapid"), -4.0)
        self.assertEqual(info["levels"], 2)

    def test_rotation_with_the_tip_on_the_axis_is_written(self):
        """Pointe sur l'axe (bornée) et X constant : la rotation n'est pas sautée (avant : longueur nulle, coupes
        omises, puis un seul pas de 60° refusé à l'export)."""
        import re

        from cam2027.project import wrap

        R = 20.0
        moves = [("rapid", 0.0, 0.0, 5.0), ("plunge", 0.0, 0.0, -R), ("cut", 0.0, math.radians(60.0) * R, -R),
                 ("cut", 1.0, math.radians(61.0) * R, -R)]
        lines = wrap.wrap_moves(moves, R, (0.0, 0.0), 1, 1000.0, 300.0)
        a, steps = 0.0, []
        for ln in lines:
            m = re.search(r"A(-?\d+\.\d+)", ln)
            if m:
                if ln.startswith("G1"):
                    steps.append(abs(float(m.group(1)) - a))
                a = float(m.group(1))
        self.assertLessEqual(max(steps), 2.0 + 1e-6)


if __name__ == "__main__":
    unittest.main()
