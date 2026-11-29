# SPDX-License-Identifier: LGPL-2.1-or-later
"""Lecteur de la simulation animée 4 axes : les états machine ``(rapide, (X, dy, h, φ))`` de toutes les opérations
du job (``sim_rotary.operation_states``), balayés par tranches sur la carte de rayon (``RadialStock.sweep_states``)
au fil de la lecture, donc la même matière enlevée que le contrôle matière 4 axes.

- ``advance(cible, budget)`` : balaye jusqu'à l'état ``cible`` (exclu), jamais au-delà d'une opération ni d'un
  repère d'instantané, et rend la main après ``budget`` secondes (l'interface reste fluide) ;
- ``seek(cible)`` : repart de l'instantané le plus proche avant la cible (copie de ``r`` / ``deep`` : un repère tous
  les 1 / ``snapshots`` de la lecture et après chaque ``SNAPSHOT_SECONDS`` de balayage ; mémoire bornée par
  ``max_bytes``, les instantanés les moins utiles retirés), la suite se rebalaye par ``advance`` ;
- ``distance`` : abscisse de lecture de chaque état, longueur parcourue (A compté sur le rayon du brut), les rapides
  comptés 5 fois plus vite : proche du temps machine à avance constante.
"""

import math
import time

from . import sim_rotary

#: vitesse des rapides face aux avances de coupe, pour l'abscisse de lecture
RAPID_FACTOR = 5.0
#: un instantané au plus tard après ce temps de balayage (s) : un recul rebalaye peu
SNAPSHOT_SECONDS = 1.0
#: hauteur affichée et comptée au-dessus du brut au plus (premier état sans Z : à l'infini)
CLEARANCE = 30.0


def _np():
    import numpy

    return numpy


class RotaryPlayer(object):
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
        self.starts = np.array([o[2] for o in self.ops], dtype=np.int64)
        R = stock.radius
        H = np.minimum(self.P[:, 2], R + CLEARANCE)
        if n:
            step = np.sqrt(np.diff(self.P[:, 0]) ** 2 + np.diff(self.P[:, 1]) ** 2 + np.diff(H) ** 2
                           + (np.diff(self.P[:, 3]) * R) ** 2)
            step = np.where(self.rapid[1:], step / RAPID_FACTOR, step)
            self.distance = np.concatenate([[0.0], np.cumsum(step)])
        else:
            self.distance = np.zeros(0)
        self.length = float(self.distance[-1]) if n else 0.0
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
        self._rate = 1000.0  # positions de coupe balayées par seconde (mesuré)
        self.done = 0  # états déjà balayés : 0 .. done - 1
        per = stock.r.nbytes + stock.deep.nbytes
        self.limit = max(1, int(max_bytes // max(per, 1)))  # instantanés gardés au plus
        keep = max(1, min(int(snapshots or 1), self.limit))
        self.marks = sorted({int(k * n // keep) for k in range(keep)})
        self.work = 0.0  # secondes de balayage cumulées jusqu'à l'état ``done`` (reprises par un instantané)
        self.seeks = 0  # instantanés repris (la carte a changé sans balayage)
        self.snapshots = {}  # état -> (r, deep, rapides, premier rapide, travail cumulé)
        self._store()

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

    # -- instantanés --------------------------------------------------------------------------------------------

    def snapshot_marks(self):
        return list(self.marks)

    def _store(self):
        st = self.stock
        self.snapshots[self.done] = (st.r.copy(), st.deep.copy(), st.rapid_hits, st.rapid_hit_at, self.work)
        self._last_snap = self.work
        while len(self.snapshots) > self.limit and len(self.snapshots) > 1:
            # mémoire pleine : retire l'instantané (ni le premier ni le dernier) dont l'absence coûte le moins de
            # rebalayage ; deux seulement : le plus ancien après le premier
            keys = sorted(self.snapshots)
            if len(keys) < 3:
                del self.snapshots[keys[-1]]
                continue
            work = [self.snapshots[k][4] for k in keys]
            gaps = [work[i + 1] - work[i - 1] for i in range(1, len(keys) - 1)]
            del self.snapshots[keys[1 + gaps.index(min(gaps))]]

    def seek(self, target):
        """Va à l'instantané le plus proche avant ``target`` : en arrière toujours, en avant s'il évite du
        balayage (instantané pris lors d'une lecture précédente)."""
        np = _np()
        target = max(0, min(int(target), self.count))
        k = max(m for m in self.snapshots if m <= target)
        if target >= self.done and k <= self.done:
            return
        r, deep, hits, at, self.work = self.snapshots[k]
        self.seeks += 1
        self._last_snap = self.work
        np.copyto(self.stock.r, r)
        np.copyto(self.stock.deep, deep)
        self.stock.rapid_hits, self.stock.rapid_hit_at = hits, at
        self.done = k

    # -- balayage -------------------------------------------------------------------------------------------------

    def op_at(self, i):
        np = _np()
        return int(np.searchsorted(self.starts, i, "right") - 1)

    def advance(self, target, budget=None, stop=None):
        """Balaye les états jusqu'à ``target`` (exclu) ; ``budget`` (s) : rend la main dès qu'il est dépassé (au
        moins une tranche) ; ``stop`` : rend aussi la main après la tranche où il devient vrai. Retourne ``done``."""
        import bisect

        np = _np()
        target = max(0, min(int(target), self.count))
        stop_at = None if budget is None else time.perf_counter() + budget
        while self.done < target:
            o = self.op_at(self.done)
            _label, profile, start, end = self.ops[o]
            m = bisect.bisect_right(self.marks, self.done)
            j = min(target, end, self.marks[m] if m < len(self.marks) else self.count)
            if budget is not None:  # tranche d'environ 1/4 du budget au rythme mesuré, un état au moins
                limit = self.cost[self.done] + max(1.0, self._rate * budget / 4.0)
                j = max(self.done + 1, min(j, int(np.searchsorted(self.cost, limit, "right")) - 1))
            if profile is not None:
                resume = self.done > start  # repart du dernier état balayé, sans le recouper
                a = self.done - 1 if resume else self.done
                rows = self.P[a:j].tolist()
                states = list(zip(self.rapid[a:j].tolist(), map(tuple, rows)))
                t = time.perf_counter()
                self.stock.sweep_states(states, profile, self.tolerance, resume=resume)
                dt = time.perf_counter() - t
                self.work += dt
                if dt > 0.002:  # rythme lissé (une tranche trop courte mesure surtout le surcoût)
                    rate = (self.cost[j] - self.cost[self.done]) / dt
                    self._rate = max(50.0, 0.7 * self._rate + 0.3 * rate)
            self.done = j
            due = self.done in self.marks or self.work - self._last_snap >= SNAPSHOT_SECONDS
            if due and self.done not in self.snapshots:
                self._store()
            if stop_at is not None and time.perf_counter() >= stop_at or stop is not None and stop():
                break
        return self.done

    # -- position de la fraise --------------------------------------------------------------------------------------

    def index_at(self, d):
        """Nombre d'états appliqués quand la lecture est à l'abscisse ``d``."""
        np = _np()
        return int(min(self.count, np.searchsorted(self.distance, d, "right")))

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

    def operation(self, i):
        """``(libellé, profil)`` de l'opération de l'état ``i``."""
        label, profile, _s, _e = self.ops[self.op_at(i)]
        return label, profile

    def command_number(self, i):
        return int(self.numbers[i])

    def machine_line(self, i):
        """Position machine de l'état ``i`` en G-code (A en degrés, signe du profil)."""
        x, dy, h, phi = (float(v) for v in self.P[i])
        cy, cz = self.center
        return "%s X%.3f Y%.3f Z%.3f A%.3f" % ("G0" if self.rapid[i] else "G1", x, dy + cy, h + cz,
                                                math.degrees(phi) * self.sign)
