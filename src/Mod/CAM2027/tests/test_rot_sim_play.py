# SPDX-License-Identifier: LGPL-2.1-or-later
"""Simulation animée 4 axes (``sim_rotary_play``) : lecteur sans interface (avance par tranches, recul par les
instantanés, résultat final identique au contrôle matière 4 axes) et page de l'interface (Qt hors écran)."""

import math
import unittest

import FreeCAD

from tests.test_rotary_speed import _mesh_project


def _synthetic():
    """Brut R 10 x 40, deux opérations plate 3 mm (rainure le long de X puis tour en A) et un positionnement."""
    from cam2027.project import sim, sim_rotary

    stock = sim_rotary.RadialStock(0.0, 40.0, 10.0, res=0.5)
    flat = sim.ToolProfile("flat", 3.0)
    ball = sim.ToolProfile("ball", 2.0)
    groove = [(True, (2.0, 0.0, 15.0, 0.0)), (False, (2.0, 0.0, 8.0, 0.0)), (False, (30.0, 0.0, 8.0, 0.0)),
              (False, (30.0, 0.0, 7.0, 0.0)), (False, (5.0, 0.0, 7.0, 0.0)), (True, (5.0, 0.0, 15.0, 0.0))]
    index = [(True, (5.0, 0.0, 15.0, 0.0)), (True, (5.0, 0.0, 15.0, math.pi / 2))]
    turn = [(True, (20.0, 0.0, 15.0, math.pi / 2)), (False, (20.0, 0.0, 8.5, math.pi / 2))]
    turn += [(False, (20.0 + k * 0.5, 0.0, 8.5, math.pi / 2 + k * 0.3)) for k in range(1, 30)]
    turn += [(True, (34.5, 0.0, 15.0, math.pi / 2 + 29 * 0.3))]
    ops = [("Groove", flat, groove, list(range(len(groove)))), ("Index", None, index, [0, 1]),
           ("Turn", ball, turn, list(range(len(turn))))]
    return stock, ops


def _reference(ops):
    from cam2027.project import sim_rotary

    ref, _ops = _synthetic()
    assert isinstance(ref, sim_rotary.RadialStock)
    for _label, profile, states, _n in ops:
        if profile is not None:
            ref.sweep_states(states, profile)
    return ref


class TestRotaryPlayer(unittest.TestCase):
    def player(self, snapshots=None):
        from cam2027.project import sim_rotary_play

        stock, ops = _synthetic()
        p = sim_rotary_play.RotaryPlayer(stock, ops, (0.0, 0.0), 1, snapshots=snapshots)
        return p, ops

    def assertSameStock(self, a, b):
        import numpy as np

        self.assertTrue(np.array_equal(a.r, b.r))
        self.assertTrue(np.array_equal(a.deep, b.deep))
        self.assertEqual(a.rapid_hits, b.rapid_hits)

    def test_chunks_give_the_full_sweep(self):
        """Avance par petites tranches (une opération jamais traversée) : même carte qu'un balayage d'un coup."""
        p, ops = self.player()
        self.assertEqual(p.count, sum(len(o[2]) for o in ops))
        k = 0
        while p.done < p.count:
            k = min(p.count, k + 3)
            p.advance(k)
            self.assertEqual(p.done, k)
        self.assertSameStock(p.stock, _reference(ops))
        self.assertLess(p.stock.r.min(), 9.0)  # la matière est bien enlevée

    def test_chunk_seed_not_cut_twice(self):
        """Relecture d'Astra : la tranche suivante repart du dernier état sans le recouper (une plongée puis une
        remontée de fraise plate, recoupées au point de reprise, abaissaient des cellules en plus)."""
        from cam2027.project import sim, sim_rotary, sim_rotary_play

        flat = sim.ToolProfile("flat", 3.0)
        path = [(True, (10.0, 0.4, 15.0, 0.0)), (False, (10.0, 0.4, 7.5, 0.0)), (False, (10.0, 0.4, 2.4, 0.0)),
                (False, (10.0, 0.4, 7.5, 0.0)), (False, (11.3, -0.7, 2.4, 0.2)), (False, (10.0, 0.4, 7.5, 0.0))]
        ref = sim_rotary.RadialStock(0.0, 20.0, 10.0, res=0.5)
        ref.sweep_states(path, flat)
        p = sim_rotary_play.RotaryPlayer(sim_rotary.RadialStock(0.0, 20.0, 10.0, res=0.5),
                                         [("Plunge", flat, path, None)], (0.0, 0.0), 1)
        for k in range(1, p.count + 1):
            p.advance(k)
        self.assertSameStock(p.stock, ref)

    def test_seek_back_uses_snapshots(self):
        """Recul : repart de l'instantané le plus proche puis rebalaye ; même carte qu'une avance directe."""
        import numpy as np

        p, ops = self.player(snapshots=4)
        p.advance(p.count)
        end = p.stock.r.copy()
        middle = p.count // 2
        p.seek(middle)
        self.assertLessEqual(p.done, middle)
        self.assertIn(p.done, p.snapshot_marks())
        p.advance(middle)
        fresh, _o = self.player()
        fresh.advance(middle)
        self.assertSameStock(p.stock, fresh.stock)
        p.seek(0)
        self.assertEqual(p.done, 0)
        self.assertTrue(np.all(p.stock.r == p.stock.radius))
        p.advance(p.count)
        self.assertTrue(np.array_equal(p.stock.r, end))

    def test_time_budget(self):
        """Avance bornée dans le temps : au moins un état par appel, jamais au-delà de la cible."""
        p, _ops = self.player()
        p.advance(p.count, budget=0.0)
        self.assertGreater(p.done, 0)
        self.assertLess(p.done, p.count)
        while p.done < p.count:
            before = p.done
            p.advance(p.count, budget=0.0)
            self.assertGreater(p.done, before)
        self.assertEqual(p.done, p.count)

    def test_snapshots_by_work_and_forward_jump(self):
        """Instantané après chaque ``SNAPSHOT_SECONDS`` de balayage (ici à chaque tranche), éclaircis à la limite de
        mémoire ; après un recul, aller en avant repart de l'instantané déjà pris (pas de rebalayage)."""
        from cam2027.project import sim_rotary_play

        saved = sim_rotary_play.SNAPSHOT_SECONDS
        sim_rotary_play.SNAPSHOT_SECONDS = 0.0
        self.addCleanup(setattr, sim_rotary_play, "SNAPSHOT_SECONDS", saved)
        stock, ops = _synthetic()
        p = sim_rotary_play.RotaryPlayer(stock, ops, (0.0, 0.0), 1, snapshots=2, max_bytes=stock.r.size * 16 * 6)
        k = 0
        while p.done < p.count:
            k = min(p.count, k + 2)
            p.advance(k)
        self.assertEqual(len(p.snapshots), 6)
        self.assertIn(0, p.snapshots)
        late = max(p.snapshots)
        self.assertGreater(late, p.count // 2)
        p.seek(0)
        self.assertEqual(p.done, 0)
        p.seek(late)  # en avant : l'instantané, sans balayer
        self.assertEqual(p.done, late)
        p.advance(p.count)
        self.assertSameStock(p.stock, _reference(ops))

    def test_snapshot_memory_bounded(self):
        from cam2027.project import sim_rotary_play

        stock, ops = _synthetic()
        cells = stock.r.size
        p = sim_rotary_play.RotaryPlayer(stock, ops, (0.0, 0.0), 1, max_bytes=cells * 16 * 3)
        p.advance(p.count)
        self.assertLessEqual(len(p.snapshots), 3)
        self.assertIn(0, p.snapshots)

    def test_pose_and_text(self):
        """Pose de la fraise interpolée sur la distance parcourue ; opération, commande et ligne machine."""
        p, ops = self.player()
        self.assertAlmostEqual(p.length, p.distance[-1])
        x, dy, h, phi = p.pose(p.distance[1] + 0.25 * (p.distance[2] - p.distance[1]))[0]
        self.assertAlmostEqual(x, 2.0 + 28.0 * 0.25)
        self.assertAlmostEqual(h, 8.0)
        pose, i = p.pose(p.length)
        self.assertEqual(i, p.count - 1)
        self.assertEqual(p.operation(i)[0], "Turn")
        self.assertEqual(p.operation(0)[0], "Groove")
        self.assertIsNone(p.operation(len(ops[0][2]))[1])  # positionnement : pas de fraise
        line = p.machine_line(3)
        self.assertIn("G1", line)
        self.assertIn("X30.000", line)
        self.assertIn("Z7.000", line)
        self.assertIn("A0.000", line)
        self.assertEqual(p.command_number(3), 3)
        self.assertEqual(p.index_at(p.distance[4]), 5)  # états appliqués quand la fraise atteint l'état 4

    def test_index_operation_not_cut(self):
        """Un positionnement de A ne coupe rien (comme le contrôle matière) ; la fraise y est montrée."""
        import numpy as np

        p, ops = self.player()
        n0 = len(ops[0][2])
        p.advance(n0)
        r = p.stock.r.copy()
        p.advance(n0 + 2)
        self.assertTrue(np.array_equal(p.stock.r, r))


class TestRotaryPlayerProject(unittest.TestCase):
    def test_final_map_equals_material_check(self):
        """Projet réel (finition 3D rotative, boule 6) : la lecture jusqu'au bout donne les mêmes cartes ``r`` /
        ``deep`` que le contrôle matière 4 axes, donc les mêmes entailles."""
        import numpy as np
        from cam2027.project import rotary, sim_rotary, sim_rotary_play

        proj, _surf, _mesh, _kind = _mesh_project("Rotary sim play")
        self.addCleanup(proj.close)
        ball = proj.library.search("6 mm ball end mill")[0]
        asm = proj.library.assemblies_for_tool(ball.id)[0]
        rotary.add_operation(proj, "rotary3d", "Rotary", asm.id, ball.presets[0].id,
                             params={"stepover": 2.0, "sample": 1.0})
        player = sim_rotary_play.RotaryPlayer.from_project(proj, resolution=0.5)
        self.assertGreater(player.count, 100)
        k = 0
        while player.done < player.count:  # tranches irrégulières, comme la lecture
            k = min(player.count, k + 997)
            player.advance(k)
        sim_rotary.material_check(proj, 0.5)
        ref = proj.last_rotary
        self.assertTrue(np.array_equal(player.stock.r, ref.r))
        self.assertTrue(np.array_equal(player.stock.deep, ref.deep))
        self.assertEqual(player.stock.rapid_hits, ref.rapid_hits)
        self.assertEqual([o[0] for o in player.ops], ["Rotary"])


def _app():
    """QApplication hors écran (comme test_nuit3_t2), ou None si FreeCADCmd ne peut pas en ouvrir une."""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from cam2027.gui.qt import QtWidgets

        return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    except Exception:
        return None


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestRotarySimulationPage(unittest.TestCase):
    def test_page_controls(self):
        """Page sans vue 3D : lecture, pause, vitesse, barre (avance et recul), fin directe, fermeture."""
        from cam2027.gui import rotarysim
        from cam2027.project import sim_rotary_play

        stock, ops = _synthetic()
        player = sim_rotary_play.RotaryPlayer(stock, ops, (0.0, 0.0), 1, snapshots=4)
        page = rotarysim.RotarySimulationPage(player, view=None)
        self.addCleanup(page.close_simulation)
        page.play_button.click()
        self.assertTrue(page.playing)
        page.speed.setCurrentIndex(page.speed.count() - 1)  # la plus rapide
        for _ in range(200):
            page.tick()
            if player.done == player.count:
                break
        self.assertEqual(player.done, player.count)
        self.assertFalse(page.playing)  # arrêt au bout
        self.assertIn("Turn", page.where.text())
        page.slider.setValue(page.slider.maximum() // 3)  # recul
        for _ in range(50):
            page.tick()
        self.assertLess(player.done, player.count)
        self.assertGreater(player.done, 0)
        page.end_button.click()
        for _ in range(200):
            page.tick()
        self.assertEqual(player.done, player.count)
        self.assertEqual(page.slider.value(), page.slider.maximum())
        page.play_button.click()  # au bout : relance du début
        self.assertTrue(page.playing)
        page.tick()
        self.assertLess(player.done, player.count)
        page.play_button.click()
        self.assertFalse(page.playing)
        page.close_simulation()
        self.assertFalse(page.timer.isActive())

    def test_target_set_during_a_sweep(self):
        """Relecture d'Astra : une cible posée pendant un balayage (rendu de main) n'est pas prise pour atteinte ;
        en pause, la fraise reste où la matière est calculée."""
        from cam2027.gui import rotarysim
        from cam2027.project import sim_rotary_play

        stock, ops = _synthetic()
        player = sim_rotary_play.RotaryPlayer(stock, ops, (0.0, 0.0), 1)
        page = rotarysim.RotarySimulationPage(player, view=None)
        self.addCleanup(page.close_simulation)
        page.slider.setValue(2)
        real = player.advance

        def advance(target, budget=None, **kw):
            done = real(target, budget, **kw)
            if not getattr(page, "_moved", False):
                page._moved = True
                page.go_to_end()  # clic pendant le balayage
            return done
        player.advance = advance
        page.tick()
        self.assertTrue(page.seeking)
        self.assertLess(player.done, player.count)
        self.assertLessEqual(page.shown, player.distance[max(0, player.done - 1)] + 1e-9)
        for _ in range(100):
            page.tick()
        self.assertEqual(player.done, player.count)
        self.assertFalse(page.seeking)
        self.assertEqual(page.shown, player.length)


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestGoToEnd(unittest.TestCase):
    def test_long_slices_and_rare_redraws(self):
        """« Aller à la fin » : budget de calcul long (sous la pause maximale) et vue du brut redessinée au plus
        toutes les ``REDRAW_S`` secondes, puis à la fin ; la lecture garde le petit budget."""
        from cam2027.gui import rotarysim
        from cam2027.project import sim_rotary_play

        self.assertGreater(rotarysim.END_BUDGET, 10 * rotarysim.BUDGET)
        self.assertLess(rotarysim.END_BUDGET, 1.0)
        stock, ops = _synthetic()
        player = sim_rotary_play.RotaryPlayer(stock, ops, (0.0, 0.0), 1, snapshots=4)
        page = rotarysim.RotarySimulationPage(player, view=None)
        self.addCleanup(page.close_simulation)
        redraws = []

        class Scene(object):
            def place(self, *a):
                pass

            def refresh_stock(self):
                redraws.append(player.done)

            def remove(self):
                pass

        page.scene = Scene()
        budgets = []
        real = player.advance

        def advance(target, budget=None, **kw):
            budgets.append(budget)
            return real(min(target, player.done + 1), budget, **kw)  # un état par image : beaucoup d'images
        player.advance = advance
        page.play_button.click()
        page.tick()
        self.assertEqual(budgets[-1], rotarysim.BUDGET)
        page.play_button.click()
        del budgets[:], redraws[:]
        page.go_to_end()
        page._drawn = __import__("time").perf_counter()  # dernière vue : maintenant
        for _ in range(player.count + 5):
            page.tick()
        self.assertEqual(player.done, player.count)
        self.assertTrue(budgets and all(b == rotarysim.END_BUDGET for b in budgets))
        self.assertGreater(len(budgets), 10)
        self.assertLessEqual(len(redraws), 2)  # pas une par image
        self.assertEqual(redraws[-1], player.count)  # la fin est montrée


if __name__ == "__main__":
    unittest.main()
