# SPDX-License-Identifier: LGPL-2.1-or-later
"""Lecteur de la simulation animée 4 axes : les états machine ``(rapide, (X, dy, h, φ))`` de toutes les opérations
du job (``sim_rotary.operation_states``), balayés par tranches sur la carte de rayon (``RadialStock.sweep_states``)
au fil de la lecture, donc la même matière enlevée que le contrôle matière 4 axes.

- ``advance(cible, budget)`` : balaye jusqu'à l'état ``cible`` (exclu), jamais au-delà d'une opération ni d'un
  repère d'instantané, et rend la main après ``budget`` secondes (l'interface reste fluide) ;
- ``seek(cible)`` : repart de l'instantané le plus proche avant la cible (copie de ``r`` / ``deep`` et des creux
  sous la surface : un repère tous les 1 / ``snapshots`` de la lecture et après chaque ``SNAPSHOT_SECONDS`` de balayage ; mémoire bornée par
  ``max_bytes``, les instantanés les moins utiles retirés), la suite se rebalaye par ``advance`` ;
- ``distance`` : abscisse de lecture de chaque état, longueur parcourue (A compté sur le rayon du brut), les rapides
  comptés 5 fois plus vite : proche du temps machine à avance constante.
"""

import math

from . import sim_rotary
from .sim_play import CLEARANCE, RAPID_FACTOR, Player

#: un instantané au plus tard après ce temps de balayage (s) : un recul rebalaye peu
SNAPSHOT_SECONDS = 1.0


def _np():
    import numpy

    return numpy


class RotaryPlayer(Player):
    """``ops`` : (libellé, profil ou None, états, numéros de commande ou None) par opération, parcouru une fois ;
    profil None = positionnement de A (montré, aucune coupe)."""

    def __init__(self, stock, ops, center, sign, tolerance=0.02, snapshots=20, max_bytes=256 * 2 ** 20,
                 skipped=(), approximations=()):
        np = _np()
        self.stock, self.center, self.sign, self.tolerance = stock, tuple(center), sign, tolerance
        self.skipped, self.approximations = skipped, approximations  # remplies au fil de ``ops`` (générateur)
        self.ops = []  # (libellé, profil, premier état, fin)
        parts, rapids, numbers = [], [], []
        n = 0
        for label, profile, states, index in ops:
            if not states:
                continue
            parts.append(np.array([s for _r, s in states], dtype=float).reshape(-1, 4))
            rapids.append(np.fromiter((bool(r) for r, _s in states), dtype=bool, count=len(states)))
            numbers.append(np.asarray(index if index is not None else range(len(states)), dtype=np.int64))
            self.ops.append((label, profile, n, n + len(states)))
            n += len(states)
        self.count = n
        self.P = np.concatenate(parts) if parts else np.zeros((0, 4))
        self.rapid = np.concatenate(rapids) if rapids else np.zeros(0, dtype=bool)
        self.numbers = np.concatenate(numbers) if numbers else np.zeros(0, dtype=np.int64)
        R = stock.radius
        H = np.minimum(self.P[:, 2], R + CLEARANCE)
        if n:
            step = np.sqrt(np.diff(self.P[:, 0]) ** 2 + np.diff(self.P[:, 1]) ** 2 + np.diff(H) ** 2
                           + (np.diff(self.P[:, 3]) * R) ** 2)
            step = np.where(self.rapid[1:], step / RAPID_FACTOR, step)
            self.distance = np.concatenate([[0.0], np.cumsum(step)])
        else:
            self.distance = np.zeros(0)
        # coût estimé du balayage de chaque état (positions de coupe du segment qui y arrive, comme
        # ``sweep_states`` ; 0 au-dessus du brut) : une tranche se choisit en coût, pas en nombre d'états (une
        # tranche agrandie sur des rapides au-dessus du brut durait des secondes dans la matière)
        cuts = np.ones(n)
        if n:
            pas = min(stock.res_x, stock.res_t * R) / 2.0
            span = np.max(np.abs(np.diff(self.P, axis=0)) * np.array([1.0, 1.0, 1.0, R]), axis=1)
            low = np.minimum(self.P[:-1, 2], self.P[1:, 2]) < R
            cuts[1:] = np.where(low, np.maximum(1.0, np.ceil(span / pas)), 0.0) + 1.0
        self.cost = np.concatenate([[0.0], np.cumsum(cuts)])
        self.max_bytes = max_bytes
        self._setup(snapshots, max_bytes, SNAPSHOT_SECONDS)

    @classmethod
    def from_project(cls, project, resolution=None, tolerance=0.02, **kw):
        """Lecteur du job d'un projet sur brut rond (mêmes opérations, outils et brut que le contrôle matière)."""
        from . import jobsetup, sim

        resolution = resolution or jobsetup.project_resolution(project) or sim.DEFAULT_RESOLUTION
        stock, center, sign = sim_rotary.rotary_stock(project, resolution)
        skipped, approximations = [], []
        # générateur : les états d'une opération sont convertis en tableaux avant que la suivante soit lue
        ops = sim_rotary.operation_states(project, center, sign, skipped, approximations, index=True)
        return cls(stock, ops, center, sign, tolerance, skipped=skipped, approximations=approximations, **kw)

    # -- cartes et balayage (``sim_play.Player``) ------------------------------------------------------------------

    def _arrays(self):
        return [self.stock.r, self.stock.deep]

    def _store(self):
        """Instantané ; les creux copiés (``_values``) comptent dans la mémoire : nombre d'instantanés gardés revu
        d'après les cellules qui en ont (``max_bytes`` dépassé de 25 % au plus)."""
        st = self.stock
        if st.holes_a is not None:
            np = _np()
            live = int((st.holes_a < st.holes_b).any(axis=0).sum())
            maps = st.r.nbytes + st.deep.nbytes
            per = max(maps, (maps + live * (8 + 16 * st.holes_a.shape[0])) / 1.25)
            self.limit = max(1, int(self.max_bytes // per))
        super(RotaryPlayer, self)._store()

    def _values(self):
        """Compteurs et creux (rares : seulement les cellules qui en ont, hors du compte mémoire des cartes)."""
        st = self.stock
        holes = None
        if st.holes_a is not None:
            np = _np()
            idx = np.nonzero((st.holes_a < st.holes_b).any(axis=0))[0]
            holes = (idx, st.holes_a[:, idx].copy(), st.holes_b[:, idx].copy())
        return st.rapid_hits, st.rapid_hit_at, st.buried_hits, st.buried_hit_at, holes

    def _set_values(self, values):
        st = self.stock
        st.rapid_hits, st.rapid_hit_at, st.buried_hits, st.buried_hit_at, holes = values
        if st.holes_a is not None:
            st.holes_a.fill(float("inf"))
            st.holes_b.fill(float("-inf"))
            if holes is not None:
                idx, a, b = holes
                st.holes_a[:, idx], st.holes_b[:, idx] = a, b

    def _sweep(self, o, j):
        _label, profile, start, _end = self.ops[o]
        if profile is None:  # positionnement de A : aucune coupe
            return False
        resume = self.done > start  # repart du dernier état balayé, sans le recouper
        a = self.done - 1 if resume else self.done
        rows = self.P[a:j].tolist()
        states = list(zip(self.rapid[a:j].tolist(), map(tuple, rows)))
        self.stock.sweep_states(states, profile, self.tolerance, resume=resume)
        return True

    # -- position de la fraise --------------------------------------------------------------------------------------

    def pose(self, d):
        """``((X, dy, h, φ), i)`` : fraise à l'abscisse ``d`` (interpolée entre deux états, comme la machine) ;
        ``i`` : état vers lequel elle va (commande en cours)."""
        k = self.index_at(d)
        if k <= 0:
            return self._clip(self.P[0]), 0
        if k >= self.count:
            return self._clip(self.P[-1]), self.count - 1
        d0, d1 = self.distance[k - 1], self.distance[k]
        f = 0.0 if d1 <= d0 else (d - d0) / (d1 - d0)
        a, b = self._clip(self.P[k - 1]), self._clip(self.P[k])  # mêmes bouts que l'abscisse
        f = min(1.0, max(0.0, f))
        return tuple(u + (v - u) * f for u, v in zip(a, b)), k

    def _clip(self, p):
        x, dy, h, phi = (float(v) for v in p)
        return x, dy, min(h, self.stock.radius + CLEARANCE), phi

    def machine_line(self, i):
        """Position machine de l'état ``i`` en G-code (A en degrés, signe du profil)."""
        x, dy, h, phi = (float(v) for v in self.P[i])
        cy, cz = self.center
        return "%s X%.3f Y%.3f Z%.3f A%.3f" % ("G0" if self.rapid[i] else "G1", x, dy + cy, h + cz,
                                                math.degrees(phi) * self.sign)
