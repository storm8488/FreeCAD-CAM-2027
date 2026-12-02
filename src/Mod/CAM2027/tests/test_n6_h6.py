# SPDX-License-Identifier: LGPL-2.1-or-later
"""Lot H6 (boucle Astra, matin) : brut simulé 4 axes lisible (C082), barre d'état qui dit quel problème (C085)."""

import math
import time
import unittest


def _figurine_stock():
    """Barreau Ø50 x 200 (grille 0,5 mm, comme le contrôle du projet M3) creusé en forme de figurine."""
    from cam2027.project import sim_rotary

    np = sim_rotary._np()
    st = sim_rotary.RadialStock(0.0, 200.0, 25.0, res=0.5)
    X, T = np.meshgrid(st.xs, st.ts, indexing="ij")
    body = 9.0 + 6.0 * np.sin(X / 14.0) + 2.0 * np.cos(3.0 * T)
    st.r = np.where((X > 25.0) & (X < 175.0), body, np.where((X > 15.0) & (X < 185.0), 0.3, 25.0))
    return st


def _steps(mesh):
    """Écart en X (mm) et en angle (rad) de chaque arête : la taille des facettes sur la grille (X, θ), sans les
    marches radiales voulues."""
    np = __import__("numpy")
    P = np.array([[p.x, p.y, p.z] for p in mesh.Points])
    F = np.array(mesh.Topology[1])
    t = np.arctan2(P[:, 1], P[:, 2])
    dx, dt = [], []
    for a, b in ((0, 1), (1, 2), (2, 0)):
        dx.append(np.abs(P[F[:, a], 0] - P[F[:, b], 0]))
        d = np.abs(t[F[:, a]] - t[F[:, b]])
        dt.append(np.minimum(d, 2 * math.pi - d))
    return np.concatenate(dx), np.concatenate(dt)


class TestRotaryDisplayMesh(unittest.TestCase):
    """C082 : après le contrôle matière 4 axes, le brut simulé (figurine sur barreau Ø50) s'affichait en gros
    polyèdres. Mesuré sur le projet M3 : 252 k triangles, ``decimate(0.01, 0.9)`` en gardait 28 687 mais 666
    couvraient 90 % de la surface (le reste entassé sur l'axe). Le maillage d'affichage doit suivre la grille."""

    def test_fine_and_bounded(self):
        from cam2027.gui.commands import DISPLAY_MESH_MAX_FACETS

        st = _figurine_stock()
        t = time.time()
        mesh = st.display_mesh((0.0, 0.0), DISPLAY_MESH_MAX_FACETS)
        took = time.time() - t
        self.assertLessEqual(mesh.CountFacets, DISPLAY_MESH_MAX_FACETS)
        self.assertGreater(mesh.CountFacets, DISPLAY_MESH_MAX_FACETS // 2)
        dx, dt = _steps(mesh)
        # facettes de 2 cellules au plus dans chaque sens (avant : facettes jusqu'à 45 mm de long en X)
        self.assertLessEqual(float(dx.max()), 2 * st.res_x + 1e-6)
        self.assertLessEqual(float(dt.max()), 2 * st.res_t + 1e-6)
        self.assertLess(took, 10.0)

    def test_every_vertex_on_the_remaining_stock(self):
        st = _figurine_stock()
        np = __import__("numpy")
        mesh = st.display_mesh((0.0, 0.0), 100000)
        P = np.array([[p.x, p.y, p.z] for p in mesh.Points])
        i = np.clip(np.round((P[:, 0] - st.xs[0]) / st.res_x).astype(int), 0, len(st.xs) - 1)
        t = np.mod(np.arctan2(P[:, 1], P[:, 2]), 2 * math.pi)
        j = np.clip(np.round((t - st.ts[0]) / st.res_t).astype(int) % len(st.ts), 0, len(st.ts) - 1)
        self.assertLess(float(np.max(np.abs(np.hypot(P[:, 1], P[:, 2]) - st.surface()[i, j]))), 1e-6)

    def test_small_grid_untouched(self):
        from cam2027.project import sim_rotary

        st = sim_rotary.RadialStock(0.0, 20.0, 12.0, res=0.5)
        self.assertEqual(st.display_mesh((0.0, 0.0), 100000).CountFacets, st.surface_mesh((0.0, 0.0)).CountFacets)


class TestProblemsButton(unittest.TestCase):
    """C085 : la barre d'état disait « 1 problème(s) à consulter » juste après la création d'une poche, sans dire
    lequel. Un seul problème : son texte est dans le bouton ; plusieurs : la liste dans l'infobulle."""

    def test_one_problem_is_named(self):
        from cam2027.gui.shell import problems_label

        text, tip = problems_label(["△ Pocket 1: to recompute"])
        self.assertIn("Pocket 1: to recompute", text)
        self.assertIn("Pocket 1: to recompute", tip)

    def test_several_listed_in_the_tooltip(self):
        from cam2027.gui.shell import problems_label

        text, tip = problems_label(["✕ Roughing: no valid toolpath", "• Material check not run for these toolpaths"])
        self.assertIn("2", text)
        self.assertIn("Roughing: no valid toolpath", text)  # le plus grave, nommé
        self.assertIn("Material check not run", tip)

    def test_long_text_cut(self):
        from cam2027.gui.shell import problems_label

        text, tip = problems_label(["✕ " + "x" * 200])
        self.assertLess(len(text), 100)
        self.assertIn("x" * 200, tip)

    def test_none(self):
        from cam2027.gui.shell import problems_label

        self.assertEqual(problems_label([])[0], "No problem to review")


if __name__ == "__main__":
    unittest.main()
