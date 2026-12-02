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


#: relevés au commit a3cd7ef019 (avant les accélérations de wrap / rotary)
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
