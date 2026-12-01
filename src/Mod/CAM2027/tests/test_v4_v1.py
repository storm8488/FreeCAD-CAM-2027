# SPDX-License-Identifier: LGPL-2.1-or-later
"""Vrai 4 axes (V1) : hauteurs avec fraise décalée en Y, corps au-dessus de la pointe (porte-outil, pince),
reprise inclinée X Y Z A, ébauche puis finition depuis le brut laissé, zones interdites du mandrin et de la
contre-pointe, écriture G93 avec Y."""

import math
import os
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector
STOCK = 25.0
BALL = ("drop", 6.0, 3.0, 24.0)
FLAT = ("cyl", 6.0, 24.0)


def _cyl_x(r, x0, x1):
    return Part.makeCylinder(r, x1 - x0, V(x0, 0, 0), V(1, 0, 0))


def _box(lo, hi):
    return Part.makeBox(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], V(*lo))


def _model(shapes, **kw):
    from cam2027.project import rotary

    return rotary.RotaryModel(shapes, (0.0, 0.0), **kw)


#: champignon sur un noyau : noyau R8 (X 0..40), pied |Y| <= 2 jusqu'à Z 15, chapeau |Y| <= 6, Z 15..18
#: (X 10..30) : sous le chapeau, la fraise radiale ne descend pas le long du pied ; inclinée, elle y entre
CORE = (8.0, 0.0, 40.0)
STEM = ((10.0, -2.0, 0.0), (30.0, 2.0, 15.0))
CAP = ((10.0, -6.0, 15.0), (30.0, 6.0, 18.0))


def _mushroom():
    return [_cyl_x(*CORE), _box(*STEM), _box(*CAP)]


def _sdf_mushroom(P):
    """Distance signée des points ``P`` (n, 3) au champignon (négative dedans)."""
    import numpy as np

    def box(lo, hi):
        lo, hi = np.array(lo), np.array(hi)
        d = np.abs(P - (lo + hi) / 2.0) - (hi - lo) / 2.0
        return np.linalg.norm(np.maximum(d, 0.0), axis=1) + np.minimum(d.max(axis=1), 0.0)

    r, x0, x1 = CORE
    dr = np.hypot(P[:, 1], P[:, 2]) - r
    dx = np.maximum(x0 - P[:, 0], P[:, 0] - x1)
    cyl = np.hypot(np.maximum(dr, 0.0), np.maximum(dx, 0.0)) + np.minimum(np.maximum(dr, dx), 0.0)
    return np.minimum.reduce([cyl, box(*STEM), box(*CAP)])


def ball_centres(moves, radius, rt, step=0.1):
    """Centres de la boule (repère pièce) le long des mouvements, rapides compris, interpolés comme la machine
    (X, A, Z, Y linéaires) : décalage Y (``dy``) compris."""
    import numpy as np

    from cam2027.project import rotary

    out, prev = [], None
    for m in moves:
        q = tuple(m[1:4]) + ((m[4] if len(m) > 4 else 0.0),)
        if prev is not None:
            n = max(1, int(math.ceil(max(abs(a - b) for a, b in zip(q, prev)) / step)))
            for k in range(1, n + 1):
                t = float(k) / n
                x, y, z, dy = (p + (c - p) * t for p, c in zip(prev, q))
                out.append(rotary._tip(x, y, z + rt, dy, radius))
        prev = q
    return np.array(out)


class TestOffsetHeights(unittest.TestCase):
    """Étape 1 : hauteurs ``heights(..., dy)`` (fraise décalée en Y) : dy = 0 inchangé, dy ≠ 0 = calcul exact."""

    def test_dy_on_cylinder_matches_analytic(self):
        import numpy as np

        from cam2027.project import rotary

        rc = 15.0
        model = _model([_cyl_x(rc, 0.0, 40.0)])
        xs = np.linspace(8.0, 32.0, 13)
        ball, flat = rotary.cutter_from_spec(BALL), rotary.cutter_from_spec(FLAT)
        for theta in (0.0, 0.7, 2.5):
            base = model.heights(theta, xs, ball, 3.5)
            self.assertTrue(np.array_equal(base, model.heights(theta, xs, ball, 3.5, dy=0.0)))
            for dy in (0.0, 5.0, -10.0, 16.0):
                got = model.heights(theta, xs, ball, 3.5, dy=dy)
                want = math.sqrt((rc + 3.0) ** 2 - dy * dy) - 3.0  # centre de la boule à rc + 3 de l'axe
                self.assertLess(float(np.abs(got - want).max()), 0.01, (theta, dy, got, want))
                got = model.heights(theta, xs, flat, 3.5, dy=dy)
                near = max(0.0, abs(dy) - 3.0)  # point du fond plat le plus proche de l'axe
                want = math.sqrt(rc * rc - near * near)
                self.assertLess(float(np.abs(got - want).max()), 0.01, (theta, dy, got, want))
        # fraise à côté de la pièce : rien sous elle
        self.assertTrue(np.isnan(model.heights(0.3, xs, ball, 3.5, dy=19.0)).all())

    def test_bodies_lift_the_tip(self):
        """Porte-outil (corps plat R15 à 5 mm au-dessus de la pointe) : posé sur la collerette R20 (X 30..40) jusqu'à
        15 mm d'elle, il relève la pointe à 20 - 5 ; plus loin la boule descend sur le noyau R10."""
        import numpy as np

        from cam2027.project import rotary

        model = _model([_cyl_x(10.0, 0.0, 40.0), _cyl_x(20.0, 30.0, 40.0)])
        xs = np.array([5.0, 10.0, 14.0, 16.0, 20.0, 25.0])
        ball = rotary.cutter_from_spec(BALL)
        for dy in (0.0, 4.0):
            free = model.heights(0.4, xs, ball, 3.5, dy=dy)
            core = math.sqrt(13.0 ** 2 - dy * dy) - 3.0
            self.assertLess(float(np.abs(free[:5] - core).max()), 0.01, free)
            got = model.heights(0.4, xs, ball, 3.5, dy=dy, bodies=[(15.0, 5.0)])
            ring = math.sqrt(400.0 - max(0.0, abs(dy) - 15.0) ** 2) - 5.0
            np.testing.assert_allclose(got[:3], free[:3], atol=1e-9)  # X <= 14 : corps à plus de 15 de la collerette
            self.assertLess(float(np.abs(got[3:] - ring).max()), 0.01, got)
            # corps plus haut que toute la pièce : sauté, hauteurs inchangées
            np.testing.assert_array_equal(model.heights(0.4, xs, ball, 3.5, dy=dy, bodies=[(15.0, 25.0)]), free)

    def test_parallel_same_as_serial(self):
        """Processus à part (``parallel_rotary``) : mêmes hauteurs qu'en série, décalage Y et corps compris."""
        import numpy as np

        from cam2027.project import parallel_rotary, rotary

        if parallel_rotary._python() is None:
            self.skipTest("python.exe de FreeCAD introuvable")
        model = _model(_mushroom())
        xs = np.linspace(5.0, 35.0, 31)
        jobs = [(0.2, xs), (1.3, xs, 6.0), (4.0, xs, -9.0)]
        bodies = [(10.0, 12.0)]
        cutter = rotary.cutter_from_spec(BALL)
        serial = [model.heights(j[0], j[1], cutter, 3.5, j[2] if len(j) > 2 else 0.0, bodies) for j in jobs]
        par = parallel_rotary.heights(model, jobs, BALL, 3.5, bodies=bodies)
        self.assertIsNotNone(par)
        for a, b in zip(serial, par):
            np.testing.assert_array_equal(a, b)


class TestTiltedRest(unittest.TestCase):
    """Étapes 2 et 3 : reprise inclinée ± α (A tourné, Y décalé), gardée là où elle descend sous la passe radiale."""

    @classmethod
    def setUpClass(cls):
        from cam2027.project import rotary

        cls.model = _model(_mushroom())
        cls.ball = rotary.cutter_from_spec(BALL)

    def _finish(self, **kw):
        from cam2027.project import rotary

        return rotary.finish_moves(self.model, STOCK, self.ball, 3.0, 1.0, 0.5, 5.0, x_range=(5.0, 35.0), **kw)

    def test_rest_goes_under_the_cap_without_gouge(self):
        import numpy as np

        from cam2027.project import rotary

        radial, rinfo = self._finish(tilt=False)
        moves, info = self._finish(tilt_deg=30.0, rest_threshold=0.2)
        self.assertEqual(moves[:len(radial)], radial)  # la passe radiale d'abord, inchangée
        rest = moves[len(radial):]
        self.assertTrue(rest and all(len(m) == 5 for m in rest))
        self.assertTrue(rotary.has_y_offset(moves))
        self.assertGreater(info["rest_segments"], 0)
        self.assertGreater(info["rest_depth"], 1.0, info)  # sous le chapeau : bien plus bas que la passe radiale
        self.assertAlmostEqual(abs(rest[0][4]), info["tilt_offset"], places=9)
        # aucune entaille : centre de la boule à au moins son rayon de la pièce, liaisons et rapides compris
        for mv in (radial, moves):
            C = ball_centres(mv, STOCK, 3.0)
            self.assertGreater(float(_sdf_mushroom(C).min()), 3.0 - 0.05)
        # pointe jamais de l'autre côté du plan de l'axe
        self.assertGreaterEqual(min(m[3] for m in moves if m[0] != "rapid"), -STOCK)
        # la reprise entre sous le chapeau (centre de la boule entre le noyau et le chapeau, contre le pied), où la
        # passe radiale n'arrive pas
        def under_cap(mv):
            C = ball_centres([m for m in mv if 10.0 < m[1] < 30.0], STOCK, 3.0)
            sel = (np.abs(C[:, 1]) < 5.5) & (C[:, 2] > 8.0) & (C[:, 2] < 11.9) & (C[:, 0] > 12) & (C[:, 0] < 28)
            return int(sel.sum())

        self.assertEqual(under_cap(radial), 0)
        self.assertGreater(under_cap(rest), 20)

    def test_threshold_and_tilt_limits(self):
        from cam2027.i18n import UserError

        _m, few = self._finish(rest_threshold=3.0)
        _m, many = self._finish(rest_threshold=0.2)
        self.assertLess(few["rest_points"], many["rest_points"])
        for bad in (0.0, 75.0):
            with self.assertRaises(UserError):
                self._finish(tilt_deg=bad)
        with self.assertRaises(UserError):
            self._finish(rest_threshold=-0.1)


class TestRoughThenFinish(unittest.TestCase):
    """Ébauche 4 axes par niveaux (fraise plate) puis finition depuis le brut qu'elle laisse."""

    def test_finish_from_rough_stock(self):
        import numpy as np

        from cam2027.project import rotary

        model = _model(_mushroom())
        flat, ball = rotary.cutter_from_spec(FLAT), rotary.cutter_from_spec(BALL)
        rough, rinfo, stock = rotary.rough_moves(model, STOCK, flat, 3.0, 2.0, 0.5, 5.0, step_down=3.0, leave=0.5,
                                                 x_range=(5.0, 35.0))
        self.assertGreater(rinfo["levels"], 3)
        cuts = [m for m in rough if m[0] != "rapid"]
        self.assertTrue(cuts)
        # pas de passe de finition : rien sous la surépaisseur (hauteurs de la fraise plate + 0,5)
        self.assertGreaterEqual(min(m[3] for m in cuts), -STOCK + 8.0 + 0.5 - 0.01)  # triangulation du noyau
        self.assertLess(stock.top(), 0.0)  # la surface du brut est partie partout sur la pièce
        self.assertEqual(float(stock.at(0.0, 0.0)), 0.0)  # hors des X de l'ébauche : brut entier
        # plus de matière que la pièce sur la ligne du dessus (chapeau à 18 de l'axe, laissé 0,5)
        self.assertGreaterEqual(float(stock.at(0.0, 20.0)), 18.0 + 0.5 - STOCK - 1e-6)
        _m, alone = rotary.finish_moves(model, STOCK, ball, 3.0, 1.0, 0.5, 5.0, x_range=(5.0, 35.0), tilt=False)
        moves, after = rotary.finish_moves(model, STOCK, ball, 3.0, 1.0, 0.5, 5.0, x_range=(5.0, 35.0), start=stock)
        # sans ébauche, la finition prend toute l'épaisseur du brut ; après elle, ce qu'elle a laissé seulement
        self.assertGreater(alone["engagement"], 10.0)
        # (au bord du chapeau, la matière restante est prise sur la plus haute des lignes voisines de l'ébauche)
        self.assertLess(after["engagement"], alone["engagement"] - 4.0, after)
        # pièce lisse : la finition n'enlève que la surépaisseur laissée (plus le bord de la fraise entre les lignes)
        smooth = _model([_cyl_x(12.0, 0.0, 40.0)])
        _r, _i, st = rotary.rough_moves(smooth, STOCK, flat, 3.0, 2.0, 0.5, 5.0, step_down=3.0, leave=0.5,
                                        x_range=(5.0, 35.0))
        _m, fin = rotary.finish_moves(smooth, STOCK, ball, 3.0, 1.0, 0.5, 5.0, x_range=(5.0, 35.0), start=st)
        self.assertLess(fin["engagement"], 0.5 + 0.3, fin)
        self.assertEqual(fin["rest_segments"], 0)  # rien à reprendre sur un cylindre
        # approches plus basses : au-dessus du brut laissé, pas de la surface du brut
        approaches = [m[3] for m in moves if m[0] == "rapid" and m[3] < 4.9]
        self.assertTrue(approaches and max(approaches) < 0.0)
        C = ball_centres(moves, STOCK, 3.0)
        self.assertGreater(float(_sdf_mushroom(C).min()), 3.0 - 0.05)
        self.assertTrue(np.isfinite(after["rest_depth"]))

    def test_rough_refuses_bad_values(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        model = _model([_cyl_x(10.0, 0.0, 20.0)])
        flat = rotary.cutter_from_spec(FLAT)
        for kw in ({"step_down": 0.0}, {"step_down": 2.0, "leave": -1.0}):
            with self.assertRaises(UserError):
                rotary.rough_moves(model, STOCK, flat, 3.0, 2.0, 0.5, 5.0, **kw)


def _project(name, chuck_d=80.0, x_start=-10.0, travel=(400.0, 400.0, 130.0), a_feed=3600.0):
    """Projet 4 axes : champignon (STEP), brut rond R25 de ``x_start`` à ``x_start + 60``, axe A sur l'origine,
    mandrin de ``chuck_d`` côté X min, courses ``travel``, avance maximale de A ``a_feed``."""
    import tempfile

    from cam2027.project.machine import MachineProfile, RotaryAxis
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
    step = os.path.join(tempfile.mkdtemp(prefix="cam2027-v4v1-"), "mushroom.step")
    shapes = _mushroom()
    shapes[0].fuse(shapes[1:]).removeSplitter().exportStep(step)
    lib = starter_library()
    machine = MachineProfile("test", controller="grbl", post_processor="grbl",
                             post_processor_args="--no-show-editor --precision=4", travel_x_mm=travel[0],
                             travel_y_mm=travel[1], travel_z_mm=travel[2], max_feed_xy_mm_min=5000.0,
                             max_feed_z_mm_min=3000.0)
    machine.rotary = RotaryAxis(present=True, about="X", center_offset_mm=(0.0, 0.0), positive_direction="right_hand",
                                min_deg=-100000.0, max_deg=100000.0, max_feed_deg_min=a_feed,
                                chuck_diameter_mm=chuck_d)
    proj = Project.create(name, lib, machine)
    part = proj.import_model(step, label="Mushroom").objects[0]
    proj.create_job([part], stock={"kind": "cylinder_x", "radius": STOCK, "length": 60.0, "x_start": x_start,
                                   "center": (0.0, 0.0)})
    return proj, lib


class TestRotary4Operations(unittest.TestCase):
    """Ébauche et finition 4 axes dans un projet : corps de l'outil, mandrin, G-code G93 avec Y (post grbl),
    vitesse de A bornée par le profil, courses 400 / 400 / 130."""

    def _ops(self, proj, lib, finish_params=None):
        from cam2027.project import rotary

        flat = lib.search("6 mm flat end mill")[0]
        ball = lib.search("6 mm ball end mill")[0]
        rough, rrec = rotary.add_operation(proj, "rotary4_rough", "Rough", lib.assemblies_for_tool(flat.id)[0].id,
                                           flat.presets[0].id, params={"stepover": 2.0, "sample": 0.5,
                                                                       "step_down": 3.0, "leave": 0.5})
        params = dict({"stepover": 1.0, "sample": 0.5, "from_rough": rough.Name}, **(finish_params or {}))
        finish, frec = rotary.add_operation(proj, "rotary4_finish", "Finish", lib.assemblies_for_tool(ball.id)[0].id,
                                            ball.presets[0].id, params=params)
        return rough, rrec, finish, frec

    def test_rough_and_finish_export(self):
        import numpy as np

        from cam2027.project import rotary

        proj, lib = _project("V4 ops")
        self.addCleanup(proj.close)
        rough, rrec, finish, frec = self._ops(proj, lib)
        self.assertGreater(rrec["info"]["levels"], 3)
        self.assertGreater(frec["info"]["rest_segments"], 0)
        self.assertLess(frec["info"]["engagement"], 12.0)  # depuis le brut de l'ébauche, pas depuis le brut rond
        self.assertNotIn("grid", frec["info"])
        text, analysis, issues = proj.preview_gcode()
        self.assertNotIn("error", [lvl for lvl, _m in issues], [str(m) for _l, m in issues])
        self.assertEqual((analysis["a_feed_lines"], analysis["g93_missing_f"], analysis["ends_in_g93"]), (0, 0, False))
        xyza = [ln for ln in text.splitlines() if ln.startswith("G1") and " Y" in ln and " A" in ln]
        self.assertGreater(len(xyza), 100)  # reprise inclinée : X Y Z A ensemble, en G93
        self.assertLessEqual(analysis["max_a_rate"], 3600.0 + 1e-6)
        ys = analysis["bbox"]["Y"]
        D = frec["info"]["tilt_offset"]
        self.assertAlmostEqual(ys[0], -D, places=2)
        self.assertAlmostEqual(ys[1], D, places=2)
        # même calcul repris (mémoire) : rien de changé
        _l, moves = rotary.generate(proj, finish)
        self.assertTrue(rotary.has_y_offset(moves))
        # courses trop petites en Y pour le décalage : export refusé
        proj.machine.travel_y_mm = 2.0 * D - 1.0
        _t, _a, issues = proj.preview_gcode()
        self.assertTrue(any(lvl == "error" and "Y envelope" in str(m) for lvl, m in issues), issues)
        # A plus lente : jamais au-delà du profil (les passes suivent X, A ne tourne qu'entre elles)
        proj.machine.travel_y_mm = 400.0
        proj.machine.rotary.max_feed_deg_min = 900.0
        rotary.generate(proj, finish)
        _t, analysis, issues = proj.preview_gcode()
        self.assertLessEqual(analysis["max_a_rate"], 900.0 + 1e-6)
        self.assertTrue(np.isfinite(frec["info"]["rest_depth"]))

    def test_finish_without_rough_and_tool_checks(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        proj, lib = _project("V4 alone")
        self.addCleanup(proj.close)
        ball = lib.search("6 mm ball end mill")[0]
        drill = lib.search("3 mm drill")[0]
        asm = lib.assemblies_for_tool(ball.id)[0].id
        _op, rec = rotary.add_operation(proj, "rotary4_finish", "Finish", asm, ball.presets[0].id,
                                        params={"stepover": 1.0, "sample": 0.5, "tilt": False})
        self.assertGreater(rec["info"]["engagement"], 12.0)  # sans ébauche : toute l'épaisseur
        self.assertTrue(any("deeper than its cutting length" in w for w in rec["warnings"]))
        with self.assertRaises(UserError):
            rotary.add_operation(proj, "rotary4_finish", "F2", lib.assemblies_for_tool(drill.id)[0].id,
                                 drill.presets[0].id)
        # nuit 6 : finition 4 axes avec une fraise plate acceptée, sa forme réelle (cylindre OpenCamLib) dans le
        # calcul et la simulation : aucune entaille mesurée, aucun rapide dans la matière, aucune approximation
        flat = lib.search("6 mm flat end mill")[0]
        _op.Active = False
        f3, _r3 = rotary.add_operation(proj, "rotary4_finish", "F3", lib.assemblies_for_tool(flat.id)[0].id,
                                       flat.presets[0].id, params={"stepover": 2.0, "sample": 1.0, "tilt": False})
        self.assertEqual(rotary.cutter_spec(flat)[0][0], "cyl")
        self.assertTrue(list(f3.Gcode))
        rep = proj.material_check()
        self.assertEqual(rep["simulated"], [f3.Label])
        self.assertEqual(rep["approximations"], [])
        self.assertEqual(rep["rapid_hits"], 0)
        self.assertEqual(rep["gouge_cells"], 0, (rep["gouge_max"], rep["gouge_at"]))
        self.assertGreater(rep["removed_volume"], 0.0)

    def test_chuck_lifts_holder_and_refuses_rapids(self):
        """Mandrin Ø 120 à 10 mm du bout de la pièce : le nez du porte-outil (ER20 R14, à la sortie d'outil au-dessus
        de la pointe) se pose dessus (marge 2 mm), la pointe reste au-dessus de 60 + 2 - sortie près du mandrin ; collé au mandrin, les rapides au plan
        de sécurité passeraient dans le mandrin : refusé, avec la raison."""
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        proj, lib = _project("V4 chuck", chuck_d=120.0)
        self.addCleanup(proj.close)
        ball = lib.search("6 mm ball end mill")[0]
        asm = lib.assemblies_for_tool(ball.id)[0]
        tool, holder = lib.tool(asm.tool_id), lib.holder(asm.holder_id)
        bodies = rotary.tool_bodies(tool, asm, holder)
        self.assertEqual(bodies[0], (14.0, asm.stickout))
        _op, rec = rotary.add_operation(proj, "rotary4_finish", "Finish", asm.id, ball.presets[0].id,
                                        params={"stepover": 1.0, "sample": 0.5, "tilt": False})
        _l, moves = rotary.generate(proj, _op)
        near = [m[3] for m in moves if m[0] != "rapid" and m[1] < -10.0 + 2.0 + 14.0 - 1e-6]
        self.assertTrue(near)
        self.assertGreaterEqual(min(near) + STOCK, 60.0 + 2.0 - asm.stickout - 0.05)
        self.assertFalse(any("chuck diameter unknown" in w for w in rec["warnings"]))
        proj2, lib2 = _project("V4 chuck touching", chuck_d=120.0, x_start=0.0)
        self.addCleanup(proj2.close)
        ball2 = lib2.search("6 mm ball end mill")[0]
        # Depuis la nuit 6 (lot A) : les rapides au plan de sécurité montent au-dessus du mandrin (rayon + marge)
        # au lieu d'être refusés ; le parcours est accepté et aucun rapide ne passe sous le mandrin.
        op2, _rec2 = rotary.add_operation(proj2, "rotary4_finish", "Finish",
                                          lib2.assemblies_for_tool(ball2.id)[0].id, ball2.presets[0].id,
                                          params={"stepover": 1.0, "sample": 0.5, "tilt": False})
        _l2, moves2 = rotary.generate(proj2, op2)
        rapids = [m for m in moves2 if m[0] == "rapid" and m[1] < 2.0 + 3.0]  # fraise au-dessus du mandrin
        self.assertTrue(rapids)
        self.assertGreaterEqual(min(m[3] for m in rapids) + STOCK, 60.0 + 2.0 - 1e-6)
        rep = proj2.material_check()
        self.assertEqual(rep["rapid_hits"], 0)
        self.assertEqual(rep["gouge_cells"], 0, (rep["gouge_max"], rep["gouge_at"]))
        with self.assertRaises(UserError) as ctx:
            rotary.check_keepout([("rapid", -5.0, 0.0, 30.0), ("rapid", 5.0, 0.0, 30.0)],
                                 [(-50.0, 0.0, 60.0, "chuck")], STOCK, 3.0)
        self.assertIn("chuck", str(ctx.exception))


class TestReviewFixes(unittest.TestCase):
    """Relecture Astra : brut intact entre des lignes d'ébauche écartées ou hors de leurs X, corps contre le brut
    restant, entrée au-dessus du mandrin, marge des zones, hauteur de sécurité, entaille entre deux points
    calculés, marches verticales à l'avance de plongée, ébauche seule sans surépaisseur, queue étagée."""

    def test_stock_untouched_between_or_beyond_rough_lines(self):
        from cam2027.project import rotary

        model = _model([_cyl_x(12.0, 0.0, 40.0)])
        flat, ball = rotary.cutter_from_spec(FLAT), rotary.cutter_from_spec(BALL)
        # lignes à 12 mm l'une de l'autre au rayon du brut, fraise de 6 : du brut R25 reste entre elles
        _r, _i, wide = rotary.rough_moves(model, STOCK, flat, 3.0, 12.0, 0.5, 5.0, step_down=12.0,
                                          x_range=(5.0, 35.0))
        self.assertEqual(wide.top(), 0.0)
        _r, _i, st = rotary.rough_moves(model, STOCK, flat, 3.0, 2.0, 0.5, 5.0, step_down=4.0, leave=0.5,
                                        x_range=(10.0, 30.0))
        self.assertLess(st.top(), -10.0)
        self.assertLess(st.top(12.0, 28.0), -10.0)
        self.assertEqual(st.top(0.0, 40.0), 0.0)  # finition plus large que l'ébauche : brut entier aux bouts
        moves, _info = rotary.finish_moves(model, STOCK, ball, 3.0, 1.0, 0.5, 5.0, x_range=(0.0, 40.0), start=st,
                                           tilt=False)
        self.assertGreaterEqual(min(m[3] for m in moves if m[0] == "rapid"), 0.0)

    def test_rough_without_leave_reaches_the_part(self):
        from cam2027.project import rotary

        model = _model([_cyl_x(24.0, 0.0, 20.0)])
        moves, info, _s = rotary.rough_moves(model, STOCK, rotary.cutter_from_spec(FLAT), 3.0, 2.0, 0.5, 5.0,
                                             step_down=2.0, x_range=(2.0, 18.0))
        cuts = [m for m in moves if m[0] != "rapid"]
        self.assertTrue(cuts)
        self.assertAlmostEqual(min(m[3] for m in cuts), -1.0, delta=0.02)

    def test_no_gouge_between_samples_and_plunge_steps(self):
        """Échantillon de 2 mm le long de X : avant, la droite entre deux hauteurs entaillait le champignon de
        0,1 mm ; marches qui descendent : à l'avance de plongée."""
        from cam2027.project import rotary

        model = _model(_mushroom())
        ball = rotary.cutter_from_spec(BALL)
        moves, _i = rotary.finish_moves(model, STOCK, ball, 3.0, 1.0, 2.0, 5.0, x_range=(5.0, 35.0))
        C = ball_centres(moves, STOCK, 3.0, step=0.05)
        self.assertGreater(float(_sdf_mushroom(C).min()), 3.0 - 0.01)
        prev = None
        for m in moves:
            if m[0] == "cut" and prev is not None and prev[0] != "rapid":
                vertical = abs(m[1] - prev[1]) < 1e-12 and abs(m[2] - prev[2]) < 1e-12
                self.assertFalse(vertical and m[3] < prev[3] - 1e-9, m)
            prev = m
        self.assertTrue(any(m[0] == "plunge" for m in moves))

    def test_bodies_against_remaining_stock(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        moves = [("rapid", 10.0, 0.0, 5.0), ("plunge", 10.0, 0.0, -17.0), ("cut", 20.0, 0.0, -17.0)]
        with self.assertRaises(UserError):  # porte-outil R14 à 10 mm de la pointe, pointe à R8, brut R25
            rotary.check_bodies_clear(moves, [(14.0, 10.0)], STOCK)
        rotary.check_bodies_clear(moves, [(14.0, 20.0)], STOCK)
        rotary.check_bodies_clear(moves, [(14.0, 10.0)], STOCK, top=-8.0)  # brut laissé à R17 par l'ébauche

    def test_entry_and_margin_over_the_chuck(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        zones = [(-60.0, -10.0, 30.0, "chuck")]
        moves = [("rapid", 20.0, 0.0, 5.0), ("plunge", 20.0, 0.0, -2.0), ("rapid", 20.0, 0.0, 5.0)]
        with self.assertRaises(UserError):  # arrivée d'une X inconnue (peut-être au-dessus du mandrin) à R15
            rotary.check_keepout(moves, zones, 10.0, 3.0)
        cleared = rotary._clear_entry(moves, zones, 10.0, 5.0)
        self.assertEqual(cleared[0][3], 30.0 + rotary.KEEPOUT_MARGIN - 10.0)
        rotary.check_keepout(cleared, zones, 10.0, 3.0)
        tangent = cleared[:1] + [("rapid", -8.0, 0.0, 20.0)]  # fraise tangente au mandrin (R30) : sans marge
        with self.assertRaises(UserError):
            rotary.check_keepout(tangent, zones, 10.0, 3.0)

    def test_stepped_shank_is_a_body(self):
        from cam2027.project import rotary
        from cam2027.tools.model import Segment, ToolDefinition

        tool = ToolDefinition("4 mm ball, 12 mm shank", "ballend",
                              dict(diameter=4, shank_diameter=4, overall_length=60, flute_length=10),
                              shank_segments=[Segment(4.0, 4.0, 5.0), Segment(12.0, 12.0, 45.0)])

        class Asm(object):
            stickout = 40.0

        self.assertEqual(rotary.tool_bodies(tool, Asm(), None), [(6.0, 15.0)])


class TestRotary4ExportChecks(unittest.TestCase):
    def test_stale_or_missing_rough_and_safe_height(self):
        from cam2027.i18n import UserError
        from cam2027.project import rotary

        proj, lib = _project("V4 checks")
        self.addCleanup(proj.close)
        rough, _rrec, finish, _frec = TestRotary4Operations._ops(None, proj, lib)

        def errors():
            return [str(m) for lvl, m in proj.preview_gcode()[2] if lvl == "error"]

        self.assertEqual(errors(), [])
        rough.Active = False
        self.assertTrue(any("must be active" in e for e in errors()), errors())
        rough.Active = True
        proj.machine.rotary.chuck_diameter_mm = 90.0  # mandrin changé après le calcul : à recalculer
        self.assertTrue(any("recompute it" in e for e in errors()), errors())
        rotary.generate(proj, rough)
        rotary.generate(proj, finish)
        self.assertEqual(errors(), [])
        with self.assertRaises(UserError):
            rotary.update_operation(proj, finish, safe_margin=-3.0)


if __name__ == "__main__":
    unittest.main()
