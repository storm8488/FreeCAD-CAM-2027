# SPDX-License-Identifier: LGPL-2.1-or-later
"""« Simulation » de Fraiz pour tous les jobs : plus de message ni de simulateur de FreeCAD ; lecteur 3 axes sur la
carte de hauteur du contrôle matière (``sim_play.ZMapPlayer``), recto-verso avec retournement du brut
(``TwoSidedPlayer``), brut rond par le lecteur 4 axes existant. « Aller à la fin » = contrôle matière."""

import math
import os
import tempfile
import unittest

import FreeCAD
import Part


def _profiles():
    from cam2027.project import sim

    return [sim.ToolProfile("flat", 6.0), sim.ToolProfile("ball", 6.0),
            sim.ToolProfile("cone", 6.0, tip_diameter=0.2, included_angle_deg=60.0),
            sim.ToolProfile("taperball", 6.0, corner_radius=1.0, included_angle_deg=20.0),
            sim.ToolProfile("bull", 6.0, corner_radius=1.0)]


def _segments():
    """Parcours synthétique d'une opération : niveaux plats, rampes, plongée, arc découpé, rapides au-dessus et un
    rapide qui redescend ; ``(rapide, p0, p1, n° de commande)`` comme ``sim.path_segments(with_index=True)``."""
    pts = [(False, (5.0, 5.0, 12.0))]
    pts.append((False, (5.0, 5.0, 8.0)))  # plongée
    for k in range(6):  # aller-retour à Z 8 puis rampe vers Z 6
        y = 5.0 + 2.5 * k
        pts.append((False, (35.0 if k % 2 == 0 else 5.0, y, 8.0)))
        pts.append((False, (35.0 if k % 2 == 0 else 5.0, y + 2.5, 8.0 - 0.3 * k)))
    for t in range(13):  # arc
        a = math.pi * t / 12.0
        pts.append((False, (20.0 + 8.0 * math.cos(a), 12.0 + 8.0 * math.sin(a), 6.0)))
    pts.append((True, (20.0, 12.0, 15.0)))  # dégagement
    pts.append((True, (30.0, 20.0, 15.0)))
    pts.append((True, (30.0, 20.0, 9.0)))  # rapide qui redescend
    pts.append((False, (10.0, 18.0, 7.0)))
    out = []
    for i in range(1, len(pts)):
        out.append((pts[i][0], list(pts[i - 1][1]), list(pts[i][1]), i))
    return out


def _zmap():
    from cam2027.project import sim

    return sim.ZMap(0.0, 0.0, 40.0, 30.0, 10.0, 0.5)


def _synthetic_ops():
    """Une opération par profil, les mêmes segments décalés en Z (chaque profil coupe encore)."""
    ops = []
    for k, profile in enumerate(_profiles()):
        segs = [(r, [a[0], a[1], a[2] - 0.4 * k], [b[0], b[1], b[2] - 0.4 * k], i) for r, a, b, i in _segments()]
        ops.append(("Op %s" % profile.kind, profile, segs))
    return ops


def _reference(ops):
    """Carte du contrôle matière 3 axes : chaque opération balayée d'un coup (``sweep_arrays``)."""
    import numpy as np

    z = _zmap()
    for _label, profile, segs in ops:
        z.sweep_arrays(np.array([s[1] for s in segs], dtype=float), np.array([s[2] for s in segs], dtype=float),
                       profile)
    return z


class TestZMapPlayer(unittest.TestCase):
    def player(self, ops=None, **kw):
        from cam2027.project import sim_play

        ops = ops or _synthetic_ops()
        return sim_play.ZMapPlayer(_zmap(), ops, **kw), ops

    def test_each_profile_chunks_give_the_check_map(self):
        """Chaque fraise (plate, boule, V, conique à bout rond, torique) : la lecture par tranches irrégulières donne
        exactement la carte du balayage d'un coup (contrôle matière)."""
        import numpy as np

        for op in _synthetic_ops():
            p, ops = self.player([op])
            k = 0
            while p.done < p.count:
                k = min(p.count, k + 3)
                p.advance(k)
            ref = _reference(ops)
            self.assertLess(float(ref.top.min()), 9.0, op[0])  # le profil coupe
            self.assertTrue(np.array_equal(p.zmap.top, ref.top), op[0])

    def test_seek_back_and_forward(self):
        """Recul par instantanés puis avance : même carte qu'une avance directe ; au début : brut neuf."""
        import numpy as np

        p, ops = self.player(snapshots=4)
        p.advance(p.count)
        end = p.zmap.top.copy()
        self.assertTrue(np.array_equal(end, _reference(ops).top))
        middle = p.count // 2
        p.seek(middle)
        self.assertLessEqual(p.done, middle)
        p.advance(middle)
        fresh, _o = self.player()
        fresh.advance(middle)
        self.assertTrue(np.array_equal(p.zmap.top, fresh.zmap.top))
        p.seek(0)
        self.assertEqual(p.done, 0)
        self.assertTrue(np.all(p.zmap.top == 10.0))
        p.advance(p.count, budget=0.0)
        self.assertGreater(p.done, 0)
        while p.done < p.count:
            p.advance(p.count, budget=0.0)
        self.assertTrue(np.array_equal(p.zmap.top, end))

    def test_pose_and_text(self):
        """Pose interpolée le long du segment en cours ; opération, commande et ligne machine G-code."""
        p, ops = self.player()
        self.assertAlmostEqual(p.length, float(p.distance[-1]))
        (x, y, z, turn), i = p.pose(p.distance[0] + 0.5 * (p.distance[1] - p.distance[0]))
        self.assertEqual(i, 1)  # 2e segment : plongée de Z 8 vers... aller à Z 8
        self.assertAlmostEqual(x, 20.0)
        self.assertAlmostEqual(y, 5.0)
        self.assertAlmostEqual(z, 8.0)
        self.assertEqual(turn, 0.0)
        self.assertEqual(p.operation(0)[0], "Op flat")
        self.assertEqual(p.operation(p.count - 1)[0], "Op bull")
        self.assertEqual(p.command_number(1), 1)  # commande 2 (affichée + 1)
        line = p.machine_line(1)
        self.assertIn("G1", line)
        self.assertIn("X35.000", line)
        self.assertIn("Z8.000", line)
        self.assertNotIn("A", line)
        n = len(_segments())
        self.assertIn("G0", p.machine_line(n - 3))
        self.assertEqual(p.index_at(p.distance[4]), 5)


class _Plate(object):
    """Plaque 80 x 60 x 10, une poche ronde par face (``test_nuit_s3``)."""

    @classmethod
    def setUpClass(cls):
        from tests.test_nuit_s3 import make_two_sided_part

        cls.tmp = tempfile.mkdtemp(prefix="cam2027-simall-")
        cls.step = os.path.join(cls.tmp, "plate.step")
        make_two_sided_part(cls.step)
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")

    def _project(self, name, two_sided=False):
        from cam2027.project.project import Project
        from cam2027.project import twosided
        from cam2027.tools.library import starter_library
        from tests.test_nuit_s3 import machine

        proj = Project.create(name, starter_library(), machine())
        self.addCleanup(proj.close)
        part = proj.import_model(self.step, label="Plate").objects[0]
        proj.create_job([part], stock={"kind": "box_margins", "xy": 15.0, "z_top": 0.0, "z_bottom": 0.0})
        if two_sided:
            twosided.enable(proj, "Y")
        return proj

    def _pocket_a(self, proj, label="Pocket A", tool="6 mm flat end mill"):
        from tests.test_nuit_s3 import POCKET_A, planar_face_at

        lib = proj.library
        mill = lib.search(tool)[0]
        asm = lib.assemblies_for_tool(mill.id)[0]
        clone = proj.job.Model.Group[0]
        face = planar_face_at(clone, 10 - POCKET_A[3], math.pi * POCKET_A[2] ** 2)
        self.assertIsNotNone(face)
        op, _r = proj.add_operation("pocket", label, asm.id, mill.presets[0].id, base=[(clone, [face])],
                                    params={"StepDown": 1.5, "StepOver": 40, "OffsetPattern": "Offset",
                                            "ClearingPattern": "Offset"})
        return op


class TestThreeAxisProject(_Plate, unittest.TestCase):
    def test_end_equals_material_check(self):
        """Poche, perçage en cycles (développés), opération désactivée, chanfrein en V : la lecture jusqu'au bout
        donne exactement la carte (donc les entailles) du contrôle matière 3 axes ; mêmes opérations non simulées."""
        import numpy as np
        from cam2027.project import sim, sim_play

        proj = self._project("Sim all 3 axes")
        self._pocket_a(proj)
        off = self._pocket_a(proj, "Disabled pocket")
        proj.base_operation(off).Active = False
        clone = proj.job.Model.Group[0]
        edges = ["Edge%d" % i for i, e in enumerate(clone.Shape.Edges, 1)
                 if e.Curve.__class__.__name__ == "Circle" and abs(e.BoundBox.ZMax - 10.0) < 1e-6]
        self.assertTrue(edges)
        lib = proj.library
        vbit = lib.search("90° V-bit")[0]
        asm = lib.assemblies_for_tool(vbit.id)[0]
        proj.add_operation("profile", "Chamfer", asm.id, vbit.presets[0].id, base=[(clone, edges[:1])],
                           params={"StepDown": 0.5, "FinalDepth": 9.5})
        proj.compute()
        player = sim_play.player_for(proj)
        self.assertIsInstance(player, sim_play.ZMapPlayer)
        self.assertGreater(player.count, 50)
        k = 0
        while player.done < player.count:
            k = min(player.count, k + 211)
            player.advance(k)
        rep = proj.material_check()
        self.assertTrue(np.array_equal(player.zmap.top, proj.last_zmap.top))
        mask = sim.gouge_mask(player.zmap, proj.last_heights, rep["tolerance"])
        self.assertTrue(np.array_equal(mask, sim.gouge_mask(proj.last_zmap, proj.last_heights, rep["tolerance"])))
        self.assertEqual([o[0] for o in player.ops], rep["simulated"])
        self.assertNotIn("Disabled pocket", [o[0] for o in player.ops])

    def test_drilling_cycles_expanded(self):
        """Perçage : les cycles G81/G83 sont développés comme dans le contrôle matière (le trou est creusé)."""
        import numpy as np
        from cam2027.project import sim_play
        from tests.test_nuit_s3 import POCKET_A

        proj = self._project("Sim all drilling")
        lib = proj.library
        drill = lib.search("3 mm drill")[0]
        asm = lib.assemblies_for_tool(drill.id)[0]
        clone = proj.job.Model.Group[0]
        edge = ["Edge%d" % i for i, e in enumerate(clone.Shape.Edges, 1)
                if e.Curve.__class__.__name__ == "Circle" and abs(e.Curve.Radius - POCKET_A[2]) < 1e-6
                and abs(e.BoundBox.ZMax - 10.0) < 1e-6][:1]
        self.assertTrue(edge)
        proj.add_operation("drilling", "Drill", asm.id, drill.presets[0].id, base=[(clone, edge)],
                           params={"FinalDepth": 4.0})
        proj.compute()
        player = sim_play.player_for(proj)
        player.advance(player.count)
        proj.material_check()
        self.assertTrue(np.array_equal(player.zmap.top, proj.last_zmap.top))
        self.assertLess(float(player.zmap.top.min()), 5.0)


class TestTwoSidedProject(_Plate, unittest.TestCase):
    def test_flip_then_side_b_equals_check(self):
        """Face A, retournement (pose : de 0 à 1), face B sur la carte retournée ; « Aller à la fin » = contrôle
        recto-verso (cartes A et B identiques) ; recul avant le retournement puis retour : mêmes cartes."""
        import numpy as np
        from cam2027.project import sim_play, twosided
        from tests.test_nuit_s3 import POCKET_B, planar_face_at

        proj = self._project("Sim all two sided", two_sided=True)
        self._pocket_a(proj)
        twosided.set_side(proj, "B")
        clone_b = proj.job.Model.Group[0]
        face_b = planar_face_at(clone_b, 10 - POCKET_B[3], math.pi * POCKET_B[2] ** 2)
        mill = proj.library.search("6 mm flat end mill")[0]
        asm = proj.library.assemblies_for_tool(mill.id)[0]
        proj.add_operation("pocket", "Pocket B", asm.id, mill.presets[0].id, base=[(clone_b, [face_b])],
                           params={"StepDown": 1.5, "StepOver": 40, "OffsetPattern": "Offset",
                                   "ClearingPattern": "Offset"})
        proj.compute()
        player = sim_play.player_for(proj)
        self.assertIsInstance(player, sim_play.TwoSidedPlayer)
        labels = [o[0] for o in player.ops]
        self.assertEqual(labels[0], "Pocket A")
        self.assertEqual(labels[-1], "Pocket B")
        flip = [k for k, o in enumerate(player.ops) if o[1] is None]
        self.assertEqual(len(flip), 1)
        _l, _p, start, end = player.ops[flip[0]]
        d0 = float(player.distance[start - 1])
        d1 = float(player.distance[start])
        self.assertGreater(d1 - d0, 0.0)
        self.assertEqual(player.pose(d0 * 0.5)[0][3], 0.0)
        self.assertAlmostEqual(player.pose(0.5 * (d0 + d1))[0][3], 0.5)
        self.assertEqual(player.pose(player.length)[0][3], 1.0)
        player.advance(end)  # retournement fait : la face B part de la carte de A retournée
        sb = twosided.jobs(proj)["B"].Stock.Shape.BoundBox
        flipped = twosided.flip_grid("Y", player.zmaps[0].top)
        through = flipped <= sb.ZMin + 1e-6
        self.assertTrue(np.array_equal(player.zmaps[1].top, np.where(through, sb.ZMin, sb.ZMax)))
        k = player.done
        while player.done < player.count:
            k = min(player.count, k + 157)
            player.advance(k)
        top_a, top_b = player.zmaps[0].top.copy(), player.zmaps[1].top.copy()
        proj.material_check()
        data = proj.last_two_sided
        self.assertTrue(np.array_equal(top_a, data["zmap_A"].top))
        self.assertTrue(np.array_equal(top_b, data["zmap_B"].top))
        self.assertEqual((player.zmaps[1].x0, player.zmaps[1].y0), (data["zmap_B"].x0, data["zmap_B"].y0))
        player.seek(start - 1)
        self.assertLess(player.done, start)
        player.advance(player.count)
        self.assertTrue(np.array_equal(player.zmaps[0].top, top_a))
        self.assertTrue(np.array_equal(player.zmaps[1].top, top_b))


def _rotary_project(name, indexed):
    """Brut rond d'axe X : barre avec une rainure, poche indexée à A90 (``test_nuit5_c4``) ; sinon finition
    rotative 4 axes continue (``test_rotary_speed``)."""
    from cam2027.project import rotary
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library
    from tests.test_nuit5_c4 import rotary_machine
    from tests.test_rotary_speed import _mesh_project

    if not indexed:
        proj, _s, _m, _k = _mesh_project(name)
        ball = proj.library.search("6 mm ball end mill")[0]
        asm = proj.library.assemblies_for_tool(ball.id)[0]
        rotary.add_operation(proj, "rotary3d", "Rotary", asm.id, ball.presets[0].id,
                             params={"stepover": 3.0, "sample": 1.0})
        return proj
    tmp = tempfile.mkdtemp(prefix="cam2027-simall-idx-")
    step = os.path.join(tmp, "bar.step")
    Part.makeBox(80, 30, 30, FreeCAD.Vector(0, -15, -15)).cut(
        Part.makeBox(30, 5, 10, FreeCAD.Vector(25, 10, -5))).exportStep(step)
    m = rotary_machine()
    m.rotary.min_deg, m.rotary.max_deg = -360.0, 360.0
    proj = Project.create(name, starter_library(), m)
    part = proj.import_model(step, label="Bar").objects[0]
    proj.create_job([part], stock={"kind": "cylinder_x", "radius": 22.0, "length": 84.0, "x_start": -2.0,
                                   "center": (0.0, 0.0)})
    clone = proj.job.Model.Group[0]
    side = ["Face%d" % i for i, f in enumerate(clone.Shape.Faces, 1)
            if f.Surface.__class__.__name__ == "Plane" and abs(f.BoundBox.YMin - 10) < 1e-6
            and abs(f.BoundBox.YMax - 10) < 1e-6 and abs(f.Area - 300) < 1e-3][0]
    mill = proj.library.search("6 mm flat end mill")[0]
    asm = proj.library.assemblies_for_tool(mill.id)[0]
    proj.add_operation("pocket2d", "Side", asm.id, mill.presets[0].id, base=[(clone, [side])],
                       params={"StepDown": 2.0, "StartDepth": 15.0, "FinalDepth": 10.0}, index_deg=90)
    return proj


def _app_ok():
    from tests.test_rot_sim_play import _app as app

    return app()


class TestSimulateCommand(_Plate, unittest.TestCase):
    """La commande Simulation ouvre directement la vue de Fraiz, sans message, pour chaque type de job."""

    def _simulate(self, proj):
        from cam2027.gui import commands, rotarysim

        seen = []
        page = object()

        def open_simulation(p):
            seen.append(("simulation", p))
            return page

        saved = (commands._need_project, commands._info, commands._warn, rotarysim.open_simulation)
        commands._need_project = lambda: proj
        commands._info = lambda *a, **k: seen.append(("info",) + a)
        commands._warn = lambda *a, **k: seen.append(("warn",) + a)
        rotarysim.open_simulation = open_simulation
        try:
            result = commands.Simulate().Activated()
        finally:
            (commands._need_project, commands._info, commands._warn, rotarysim.open_simulation) = saved
        self.assertEqual(seen, [("simulation", proj)])  # aucun message, la vue de Fraiz
        self.assertIs(result, page)

    def test_two_sided_display_not_restored_during_simulation(self):
        """Écran 3 : pendant la simulation (objets du document masqués), le panneau Projet ne remet pas
        l'affichage de la face courante (``twosided.sync_display``) ; à la fermeture, il le refait."""
        from cam2027.gui import rotarysim
        from cam2027.project import twosided

        proj = self._project("Sim display", two_sided=True)
        calls = []
        saved = (FreeCAD.GuiUp, twosided.display_mismatch, twosided.apply_display)
        self.addCleanup(lambda: (setattr(FreeCAD, "GuiUp", saved[0]),
                                 setattr(twosided, "display_mismatch", saved[1]),
                                 setattr(twosided, "apply_display", saved[2])))
        FreeCAD.GuiUp = True
        twosided.display_mismatch = lambda p: True
        twosided.apply_display = lambda p: calls.append(p)
        seen = rotarysim._hide_document(proj.doc)
        twosided.sync_display(proj)
        self.assertEqual(calls, [])  # simulation ouverte : rien de réaffiché
        rotarysim._restore_document(proj.doc, seen)
        twosided.sync_display(proj)
        self.assertEqual(calls, [proj])

    def test_side_switch_does_not_show_objects_during_simulation(self):
        """Relecture Astra 2 : un clic sur une face (``apply_display``) pendant la simulation ne remontre rien."""
        from cam2027.gui import rotarysim
        from cam2027.project import twosided

        proj = self._project("Sim side switch", two_sided=True)
        calls = []
        saved = (FreeCAD.GuiUp, twosided.display_plan)
        self.addCleanup(lambda: (setattr(FreeCAD, "GuiUp", saved[0]), setattr(twosided, "display_plan", saved[1])))
        FreeCAD.GuiUp = True
        twosided.display_plan = lambda p: calls.append(p) or {"part": [], "show": [], "hide": []}
        seen = rotarysim._hide_document(proj.doc)
        twosided.apply_display(proj)
        self.assertEqual(calls, [])
        rotarysim._restore_document(proj.doc, seen)
        twosided.apply_display(proj)
        self.assertEqual(calls, [proj])

    @unittest.skipIf(_app_ok() is None, "no offscreen Qt application in FreeCADCmd")
    def test_page_failure_releases_everything(self):
        """Relecture Astra 2 : une erreur pendant la construction de la page retire la scène et rend l'affichage
        (plus de suspension de ``sync_display``)."""
        from pivy import coin
        from cam2027.gui import rotarysim
        from cam2027.project import twosided

        proj = self._project("Sim page failure", two_sided=True)

        class View(object):
            graph = coin.SoSeparator()

            def getSceneGraph(self):
                return self.graph

        p, _ops = TestZMapPlayer.player(self)
        saved = rotarysim.SimulationPage._show
        self.addCleanup(setattr, rotarysim.SimulationPage, "_show", saved)

        def broken(self, lazy=False):
            raise RuntimeError("test")
        rotarysim.SimulationPage._show = broken
        view = View()
        with self.assertRaises(RuntimeError):
            rotarysim.SimulationPage(p, view, proj.doc)
        self.assertEqual(view.graph.getNumChildren(), 0)
        self.assertNotIn(proj.doc.Name, twosided._display_held)

    def test_no_freecad_simulator_left(self):
        from cam2027.gui import commands

        for name in ("start_simulator", "free_task_panel", "side_b_note"):
            self.assertFalse(hasattr(commands, name), name)
        self.assertNotIn("FreeCAD", commands.Simulate.tooltip)

    def test_every_job_kind(self):
        """3 axes, recto-verso, indexé 3+1, 4 axes continu : la commande ouvre la simulation ; le lecteur choisi est
        celui du contrôle matière ; la page se construit (sans vue 3D) et va jusqu'au bout."""
        from cam2027.gui import rotarysim
        from cam2027.project import sim_play, sim_rotary_play

        three = self._project("Sim kind 3 axes")
        self._pocket_a(three)
        two = self._project("Sim kind two sided", two_sided=True)
        self._pocket_a(two)
        indexed = _rotary_project("Sim kind indexed", True)
        self.addCleanup(indexed.close)
        cont = _rotary_project("Sim kind rotary", False)
        self.addCleanup(cont.close)
        for proj, kind in ((three, sim_play.ZMapPlayer), (two, sim_play.TwoSidedPlayer),
                           (indexed, sim_rotary_play.RotaryPlayer), (cont, sim_rotary_play.RotaryPlayer)):
            self._simulate(proj)
            player = sim_play.player_for(proj)
            self.assertIsInstance(player, kind)
            self.assertGreater(player.count, 0, proj.doc.Name)
            if _app() is None:
                continue
            page = rotarysim.SimulationPage(player, view=None)
            self.addCleanup(page.close_simulation)
            page.go_to_end()
            for _ in range(2000):
                page.tick()
                if player.done >= player.count and not page.seeking:
                    break
            self.assertEqual(player.done, player.count)
            self.assertTrue(page.where.text())

    def test_two_sided_with_empty_current_side(self):
        """Relecture Astra : recto-verso dont la face courante (B) est vide : la simulation s'ouvre quand même (face A
        puis retournement), sans « aucune opération »."""
        from cam2027.project import twosided

        proj = self._project("Sim empty side B", two_sided=True)
        self._pocket_a(proj)
        twosided.set_side(proj, "B")
        self.assertFalse(proj.operations())
        self._simulate(proj)


def _app():
    from tests.test_rot_sim_play import _app as app

    return app()


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestMaxRedraw(unittest.TestCase):
    def test_max_speed_redraws_the_stock_less_often(self):
        """Écran 3 : à « Max », le brut n'est redessiné qu'au plus toutes les ``MAX_REDRAW_S`` secondes (et à la fin) :
        images/s tenues sur une grande carte ; aux autres vitesses, à chaque image où la carte change."""
        from cam2027.gui import rotarysim

        p, _ops = TestZMapPlayer.player(self)
        page = rotarysim.SimulationPage(p, view=None)
        self.addCleanup(page.close_simulation)
        redraws = []

        class Scene(object):
            def place(self, *a):
                pass

            def refresh_stock(self):
                redraws.append(p.done)

            def remove(self):
                pass

        page.scene = Scene()
        saved = rotarysim.MAX_REDRAW_S
        rotarysim.MAX_REDRAW_S = 1000.0
        self.addCleanup(setattr, rotarysim, "MAX_REDRAW_S", saved)
        real = p.advance
        p.advance = lambda target, budget=None, **kw: real(min(target, p.done + 1), budget, **kw)
        page.speed.setCurrentIndex(page.speed.count() - 1)  # Max
        page.play_button.click()
        page._drawn = __import__("time").perf_counter()
        for _ in range(p.count + 5):
            page.tick()
        self.assertEqual(p.done, p.count)
        self.assertLessEqual(len(redraws), 2)
        self.assertEqual(redraws[-1], p.count)  # la fin est montrée
        del redraws[:]
        page.speed.setCurrentIndex(2)  # ×100 : chaque image
        page.play_button.click()  # relance du début
        for _ in range(10):
            page.last -= 0.25  # images de 0,25 s : la lecture avance à chaque image
            page.tick()
        self.assertGreaterEqual(len(redraws), 5)


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestZMapScene(unittest.TestCase):
    def test_rows_follow_the_map(self):
        """Vue 3 axes (Coin, sans fenêtre) : dessus du bloc = minimum par blocs de la carte (plafond de sommets),
        seules les rangées changées réécrites ; recto-verso : brut A tourné pendant le retournement, puis face B."""
        import numpy as np
        from cam2027.gui import rotarysim
        from cam2027.project import sim_play

        saved = rotarysim.DISPLAY_VERTICES
        rotarysim.DISPLAY_VERTICES = 1200  # 80 x 60 cellules -> blocs de 2 x 2
        self.addCleanup(setattr, rotarysim, "DISPLAY_VERTICES", saved)
        p, _ops = TestZMapPlayer.player(self, snapshots=4)
        scene = rotarysim.make_scene(None, p)
        self.assertIsInstance(scene, rotarysim.ZMapScene)
        self.assertEqual(scene.refresh_stock(), 0)
        p.advance(3)
        rows = scene.refresh_stock()
        self.assertGreater(rows, 0)
        self.assertLess(rows, scene.shown.shape[0])
        p.advance(p.count)
        scene.refresh_stock()
        z = np.array([v[2] for v in scene.top_coords.point.getValues()[:scene.shown.size]])
        self.assertLessEqual(scene.shown.size, rotarysim.DISPLAY_VERTICES)
        self.assertTrue(np.allclose(z, rotarysim._block_min(p.zmap.top, scene.fx, scene.fy).reshape(-1)))
        scene.place(p.pose(p.length * 0.5)[0], p.operation(p.count // 2)[1], False)
        x, y, zt = scene.tool_at.translation.getValue().getValue()
        self.assertAlmostEqual(x, p.pose(p.length * 0.5)[0][0], places=4)
        scene.remove()

    def test_one_cell_wide_block_and_outward_faces(self):
        """Relecture Astra : carte d'une seule colonne (ou rangée) : le bloc garde la largeur du brut ; côtés et
        dessous tournés vers l'extérieur (comme le dessus)."""
        import numpy as np
        from cam2027.gui import rotarysim
        from cam2027.project import sim, sim_play

        for x1, y1 in ((0.5, 10.0), (10.0, 0.5), (0.5, 0.5), (10.0, 6.0)):
            z = sim.ZMap(0.0, 0.0, x1, y1, 10.0, 0.5)
            p = sim_play.ZMapPlayer(z, [], floor=0.0)
            scene = rotarysim.make_scene(None, p)
            block = scene.blocks[0]
            pts = np.array(block.coords.point.getValues())
            self.assertAlmostEqual(pts[:, 0].min(), 0.0)
            self.assertAlmostEqual(pts[:, 0].max(), x1)
            self.assertAlmostEqual(pts[:, 1].min(), 0.0)
            self.assertAlmostEqual(pts[:, 1].max(), y1)
            centre = np.array([x1 / 2.0, y1 / 2.0, 5.0])
            idx = list(block.sides.coordIndex.getValues())
            faces, cur = [], []
            for k in idx:
                if k < 0:
                    faces.append(cur)
                    cur = []
                else:
                    cur.append(k)
            for f in faces:
                q = pts[f]
                n = np.zeros(3)
                for a in range(len(q)):  # normale de Newell (sens des sommets)
                    b = q[(a + 1) % len(q)]
                    n += np.cross(q[a], b)
                if np.linalg.norm(n) < 1e-12:
                    continue
                self.assertGreater(float(np.dot(n, q.mean(axis=0) - centre)), 0.0, (x1, y1, f))
            scene.remove()


if __name__ == "__main__":
    unittest.main()
