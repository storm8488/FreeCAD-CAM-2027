# SPDX-License-Identifier: LGPL-2.1-or-later
"""Étape 4 du plan GPU (partie hors hauteurs de la finition 3D rotative accélérée) : sorties figées au bit près.
Empreintes (md5) relevées avec le code d'avant ces accélérations : lignes G-code enroulées (``wrap.wrap_moves``,
``rotary.gcode_lines``), lignes de l'opération (``wrap.path_gcode``), aperçu (``wrap.preview_polylines``) et
mouvements de ``rotary.rotary_moves`` sur une petite pièce maillée."""

import hashlib
import random
import unittest

import FreeCAD  # noqa: F401


def _md5(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def _moves(seed=3, n=3000):
    """Mouvements déroulés variés : rapides, plongées, coupes courtes et longues (subdivisées), nulles, sous l'axe."""
    rng = random.Random(seed)
    moves, x, y, z = [("rapid", 0.0, 0.0, -0.5)], 0.0, 0.0, -0.5
    for i in range(n):
        r = rng.random()
        if r < 0.05:
            kind, z = "rapid", 5.0
        elif r < 0.1:
            kind, z = "plunge", -rng.uniform(0.0, 8.0)
        else:
            kind = "cut"
            if r < 0.9:
                x += rng.uniform(-0.3, 0.3)
                y += rng.uniform(-0.3, 0.3)
                z = min(0.0, z + rng.uniform(-0.2, 0.2))
            elif r < 0.95:  # longue : plusieurs segments
                x += rng.uniform(-6.0, 6.0)
                y += rng.uniform(-9.0, 9.0)
                z = -rng.uniform(0.0, 19.0)  # près de l'axe : A rapide (ralenti)
        moves.append((kind, x, y, z))
    return moves


def _vec_text(polylines):
    return "|".join(";".join("%r,%r,%r" % (v.x, v.y, v.z) for v in p) for p in polylines)


class TestWrapWritersPinned(unittest.TestCase):
    def test_wrap_moves_path_gcode_preview(self):
        from cam2027.project import rotary, wrap

        moves = _moves()
        got = {}
        for name, sign, rate, prec in (("free", 1, None, 4), ("capped", -1, 2000.0, 4), ("prec3", 1, 2000.0, 3)):
            stats = {}
            lines = wrap.wrap_moves(moves, 20.0, (0.5, -0.25), sign, 1200.0, 300.0, rate, stats, prec)
            same = rotary.gcode_lines(moves, 20.0, (0.5, -0.25), sign, 1200.0, 300.0, rate, None, prec)
            self.assertEqual(same, lines)
            got[name] = (_md5("\n".join(lines)), _md5("\n".join(wrap.path_gcode(lines))), sorted(stats.items()))
        got["preview"] = _md5(_vec_text(wrap.preview_polylines(moves, 20.0, (0.5, -0.25))))
        self.assertEqual(got, PINNED_WRAP)


class TestRotaryMovesPinned(unittest.TestCase):
    def setUp(self):
        # empreintes des sorties du calcul CPU (OpenCamLib) : le GPU donne les mêmes hauteurs à ~1e-13 mm, pas au
        # bit près (comparaison CPU/GPU : test_gpu_rotary, test_gpu_cutters) ; ici le CPU, même si CAM2027_GPU=1
        import os

        old = os.environ.get("CAM2027_GPU")
        os.environ["CAM2027_GPU"] = "0"
        self.addCleanup(lambda: os.environ.__setitem__("CAM2027_GPU", old) if old is not None
                        else os.environ.pop("CAM2027_GPU", None))

    def test_rotary_moves(self):
        from cam2027.project import rotary
        from tests.test_rotary_speed import _mesh_project

        proj, surf, mesh, kind = _mesh_project("Rotary pin")
        self.addCleanup(proj.close)
        if kind != "surface":
            self.skipTest("FreeCAD sans surface de maillage")
        model = rotary.RotaryModel([o.Shape for o in proj.job.Model.Group], (0.0, 0.0))
        ball = proj.library.search("6 mm ball end mill")[0]
        spec, tool_r = rotary.cutter_spec(ball)
        cutter = rotary.cutter_from_spec(spec)
        got = {}
        for name, kw in (("finish", {}), ("levels", {"step_down": 2.0, "leave": 0.3}),
                         ("refine", {"refine": True, "flute": 6.0})):
            moves, _info = rotary.rotary_moves(model, 20.0, cutter, tool_r, 1.0, 0.5, 5.0, **kw)
            got[name] = (len(moves), _md5(repr(moves)))
        self.assertEqual(got, PINNED_MOVES)


def _moves_dy(seed=5, n=3000):
    """Mouvements déroulés décalés en Y (passes inclinées XYZA, reprise 4 axes) : ``_moves`` plus un décalage
    ``dy`` par mouvement (nul, constant, changeant, pivot sur place)."""
    rng = random.Random(seed)
    out = []
    for kind, x, y, z in _moves(seed, n):
        r = rng.random()
        dy = 0.0 if r < 0.2 else (1.5 if r < 0.5 else rng.uniform(-4.0, 4.0))
        if r > 0.97 and out:  # pivot sur place : même X / Y / Z, décalage changé
            kind, x, y, z = "cut", out[-1][1], out[-1][2], out[-1][3]
        out.append((kind, x, y, z, dy))
    return out


class TestTiltedWritersPinned(unittest.TestCase):
    """Nuit 7 E : écriture XYZA (``rotary.gcode_lines`` avec décalage Y) et son aperçu (``rotary._preview``),
    figés au bit près avant leur accélération."""

    def test_gcode_lines_and_preview_with_y_offset(self):
        from cam2027.project import rotary

        moves = _moves_dy()
        self.assertTrue(rotary.has_y_offset(moves))
        got = {}
        for name, sign, rate, prec in (("free", 1, None, 4), ("capped", -1, 2000.0, 4), ("prec3", 1, 900.0, 3)):
            stats = {}
            lines = rotary.gcode_lines(moves, 20.0, (0.5, -0.25), sign, 1200.0, 300.0, rate, stats, prec)
            got[name] = (len(lines), _md5("\n".join(lines)), sorted(stats.items()))
        got["preview"] = _md5(_vec_text(rotary._preview(moves, 20.0, (0.5, -0.25))))
        self.assertEqual(got, PINNED_TILTED)

    def test_path_gcode_with_y_offset(self):
        """Lignes de l'opération « Custom » (``wrap.path_gcode`` : F en mm/s) des lignes XYZA, et lignes
        quelconques (espaces multiples, F au milieu, mots en F sans nombre lisible écartés)."""
        from cam2027.project import rotary, wrap

        lines = rotary.gcode_lines(_moves_dy(), 20.0, (0.5, -0.25), 1, 1200.0, 300.0, 2000.0, {}, 4)
        odd = ["G1 X1 F100", "G1  X1   F100.5 ", " G1 F20 X3", "G1 X1 F100 F200", "(F comment)", "G0 X1",
               "G93", "G1 X-1.5000 Y2.0000 A-30.0000 Z3.0000 F12.3456", "G1\tX1 F7", "F5"]
        got = (_md5("\n".join(wrap.path_gcode(lines))), wrap.path_gcode(odd))
        self.assertEqual(got, PINNED_TILTED_PATH)


class TestRWithinSameAsScan(unittest.TestCase):
    """Nuit 7 E : ``RotaryModel.r_within`` (tranche triée + facettes larges à part) rend exactement le plus grand rayon
    du balayage de toutes les facettes d'avant, facettes larges (zones interdites) et bornes vides comprises."""

    def test_random_ranges(self):
        import numpy as np

        from tests.test_gpu_rotary import _bumpy_model

        m = _bumpy_model(60, 40)
        rng = np.random.default_rng(7)
        # facettes longues (cylindre d'une zone interdite, triangle étiré) et une facette de largeur nulle
        extra_v = np.array([[-30.0, 20.0, 0.0], [-2.0, 20.0, 0.5], [-30.0, 19.0, 1.0], [10.0, 0.0, 30.0],
                            [55.0, 0.0, 30.5], [30.0, 1.0, 29.0], [40.0, 3.0, 3.0], [40.0, 3.5, 3.0],
                            [40.0, 3.0, 3.5]])
        base = len(m.v)
        m.v = np.vstack([m.v, extra_v])
        m.f = np.vstack([m.f, np.array([[0, 1, 2], [3, 4, 5], [6, 7, 8]]) + base])
        m.y, m.z = m.v[:, 1], m.v[:, 2]
        fr = np.hypot(m.y, m.z)[m.f].max(axis=1)
        fx = m.v[:, 0][m.f]
        fxmin, fxmax = fx.min(axis=1), fx.max(axis=1)
        queries = [(-100.0, -50.0), (-31.0, -29.0), (40.0, 40.0), (39.9999, 40.0), (70.0, 80.0), (0.0, 0.0),
                   (float("nan"), 3.0)]
        queries += [tuple(sorted(rng.uniform(-40.0, 70.0, 2))) for _ in range(400)]
        queries += [(float(a), float(a) + float(w)) for a, w in zip(rng.uniform(-35.0, 65.0, 400),
                                                                   rng.uniform(0.0, 3.0, 400))]
        for x0, x1 in queries:
            sel = (fxmax >= x0) & (fxmin <= x1)
            want = float(fr[sel].max()) if sel.any() else -float("inf")
            self.assertEqual(m.r_within(x0, x1), want, (x0, x1))


class TestEdgeRisePinned(unittest.TestCase):
    """Nuit 7 E : bord des fraises (``_fine_rise``, ``_rise_table`` : ``_edge_rise`` par OpenCamLib) figé au bit
    près, relevé avec ``BatchDropCutter`` avant le passage à la chute directe sur la facette."""

    def test_fine_rise_and_rise_table(self):
        from cam2027.project import rotary

        def h(r):
            return None if r is None else hashlib.md5(r[0].tobytes() + r[1].tobytes()).hexdigest()

        got = {}
        for spec in PINNED_RISE:
            c = rotary.cutter_from_spec(spec)
            got[spec] = (h(rotary._fine_rise(c)), h(rotary._rise_table(c)))
        self.assertEqual(got, PINNED_RISE)


#: relevés au commit a3cd7ef019 (avant les accélérations de wrap / rotary)
#: relevés au commit 5b11eb8a35 (avant l'accélération de l'écriture XYZA)
PINNED_TILTED = {
    "free": (17041, "7fc5bbeb7752ee7a1a7a35db48863dd3", [("cuts", 16557)]),
    "capped": (17041, "0ccc52c6932eefe577203691b3a92489",
               [("cuts", 16557), ("min_feed", 207.21765427181126), ("slowed", 1150)]),
    "prec3": (17041, "e720bff02d0e97829921e300974b48f3",
              [("cuts", 16557), ("min_feed", 93.24683304061773), ("slowed", 2655)]),
    "preview": "cdab407c27e6e4b8beb0764ccb710e33",
}
PINNED_TILTED_PATH = ("b9aff7bf32f2abeea63dc3204577a887",
                      ["G1 X1 F1.666667", "G1 X1 F1.675000", "G1 F0.333333 X3", "G1 X1 F1.666667 F3.333333",
                       "(F comment)", "G0 X1", "G93", "G1 X-1.5000 Y2.0000 A-30.0000 Z3.0000 F0.205760",
                       "G1 X1 F0.116667", "F0.083333"])
#: relevés au commit 5b11eb8a35 (``BatchDropCutter`` sur une facette)
PINNED_RISE = {
    ("drop", 6.0, 3.0, 50.0): ("e4e42187b4eb1357c68decc69032fad4", "b4b767538d93254cbac63fd9ed471351"),
    ("drop", 6.0, 1.0, 50.0): ("1d55b3639211c79d0fa5115b2e422a36", "b700c0ef597555984c2fc318311db131"),
    ("cyl", 6.0, 50.0): ("516dd0f78784b9dd862d00c6c297244d", "615a78316303656597f133c0bd8c63a4"),
    ("cone", 6.0, 0.5235987755982988, 50.0): ("094bea08ed25937c9d3a4866f3bbd9a9", "5762d0ffd4aedd5f653927200380e69d"),
    ("ballcone", 1.0, 6.0, 0.2): ("586969f5b6a8e6c43117e749edfeef39", "452b63ee704205766ae5f2fdf75241a7"),
    ("bullcone", 2.0, 0.5, 6.0, 0.3): ("6cd54f1e6ce2b47022bcb8ed80af8dfa", "6cc28f4638175a5e9d1f303f7b222615"),
    ("cylcone", 1.0, 6.0, 0.4): ("a6ec7d9b145aba029cd75f2fe4f3b3e6", "7dbdcb952a7af6a24b16c99d836b5a08"),
}

PINNED_WRAP = {
    "free": ("4ddea589492c4e4abf2c02febe849dae", "e5352652f6f7d26a0431def211903ab9", [("cuts", 3849)]),
    "capped": ("12b12595309e60e01843d68c18470f77", "a38a925aa69d14c65825efb358f0ef0b",
               [("cuts", 3849), ("min_feed", 171.60216633849055), ("slowed", 2114)]),
    "prec3": ("f4aaab230c15169d192d3001d0c319d9", "6fc5812d5d96fa3d64e5b338a6a4abfe",
              [("cuts", 3849), ("min_feed", 171.60216633849055), ("slowed", 2114)]),
    "preview": "fe84bd9a1b0b704f9e441951ebb33f8e",
}
PINNED_MOVES = {
    "finish": (8384, "b9ceb8b7fb7bf63f7eb84ec0d505cf94"),
    "levels": (41684, "fa52fb84f395e46d692cff3c7b99f647"),
    "refine": (8592, "fe4c23b7bfaa32046cf19c7af0acf9de"),
}

if __name__ == "__main__":
    unittest.main()
