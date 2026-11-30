# SPDX-License-Identifier: LGPL-2.1-or-later
"""Lecteurs de la simulation animée : la matière du job enlevée au fil de la lecture, par le même balayage que le
contrôle matière, donc le même résultat au bout.

- ``Player`` : partie commune (tranches bornées en temps, instantanés pour reculer, abscisse de lecture) ;
- ``ZMapPlayer`` : 3 axes, carte de hauteur ``sim.ZMap`` balayée par ``sweep_arrays`` (segments de
  ``Project.cut_operations``, comme ``Project.material_check``) ;
- ``TwoSidedPlayer`` : recto-verso, face A, retournement du brut (``twosided.start_side_b``), puis face B sur la
  carte retournée, comme ``twosided.material_check`` ;
- ``sim_rotary_play.RotaryPlayer`` : brut rond, carte de rayon (4 axes, indexé) ;
- ``player_for(project)`` : le lecteur du job, choisi comme le contrôle matière choisit son calcul.

Interface commune utilisée par la page : ``count``, ``ops`` (libellé, profil ou None, premier élément, fin),
``distance`` / ``length``, ``done``, ``seeks``, ``rapid``, ``advance``, ``seek``, ``index_at``, ``pose``,
``operation``, ``op_at``, ``command_number``, ``machine_line``, ``skipped``, ``approximations``.
"""

import bisect
import time

from ..i18n import Msg

#: vitesse des rapides face aux avances de coupe, pour l'abscisse de lecture
RAPID_FACTOR = 5.0
#: un instantané au plus tard après ce temps de balayage (s) : un recul rebalaye peu
SNAPSHOT_SECONDS = 1.0
#: hauteur affichée et comptée au-dessus du brut au plus (premier état sans Z : à l'infini)
CLEARANCE = 30.0
#: retournement du brut (recto-verso) : abscisse de lecture qu'il occupe, part du reste du programme (au moins
#: ``FLIP_MIN`` mm : une seconde à ×1)
FLIP_SHARE = 0.03
FLIP_MIN = 25.0


def _np():
    import numpy

    return numpy


class Player(object):
    """Lecture par tranches d'éléments (états ou segments) ; une sous-classe fournit ``_arrays`` (cartes à copier
    dans un instantané), ``_sweep(o, j)`` (balaye les éléments ``done`` .. ``j`` de l'opération ``o`` ; True si du
    calcul a été fait), ``pose`` et ``machine_line``, et remplit avant ``_setup`` : ``ops``, ``count``, ``rapid``,
    ``numbers``, ``distance`` (abscisse de fin de chaque élément), ``cost`` (coût cumulé, ``count + 1`` valeurs)."""

    def _setup(self, snapshots, max_bytes, snapshot_seconds=None):
        np = _np()
        self.snapshot_seconds = SNAPSHOT_SECONDS if snapshot_seconds is None else snapshot_seconds
        self.starts = np.array([o[2] for o in self.ops], dtype=np.int64)
        self.length = float(self.distance[-1]) if self.count else 0.0
        self._rate = 1000.0  # unités de coût balayées par seconde (mesuré)
        self.done = 0  # éléments déjà balayés : 0 .. done - 1
        per = sum(a.nbytes for a in self._arrays())
        self.limit = max(1, int(max_bytes // max(per, 1)))  # instantanés gardés au plus
        keep = max(1, min(int(snapshots or 1), self.limit))
        n = self.count
        self.marks = sorted({int(k * n // keep) for k in range(keep)})
        self.work = 0.0  # secondes de balayage cumulées jusqu'à l'élément ``done`` (reprises par un instantané)
        self.seeks = 0  # instantanés repris (la carte a changé sans balayage)
        self.snapshots = {}  # élément -> (copies des cartes, valeurs, travail cumulé)
        self._store()

    # -- à fournir ----------------------------------------------------------------------------------------------

    def _arrays(self):
        raise NotImplementedError

    def _values(self):
        """Valeurs simples à garder dans un instantané (compteurs)."""
        return ()

    def _set_values(self, values):
        pass

    # -- instantanés --------------------------------------------------------------------------------------------

    def snapshot_marks(self):
        return list(self.marks)

    def _store(self):
        self.snapshots[self.done] = ([a.copy() for a in self._arrays()], self._values(), self.work)
        self._last_snap = self.work
        while len(self.snapshots) > self.limit and len(self.snapshots) > 1:
            # mémoire pleine : retire l'instantané (ni le premier ni le dernier) dont l'absence coûte le moins de
            # rebalayage ; deux seulement : le plus ancien après le premier
            keys = sorted(self.snapshots)
            if len(keys) < 3:
                del self.snapshots[keys[-1]]
                continue
            work = [self.snapshots[k][2] for k in keys]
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
        arrays, values, self.work = self.snapshots[k]
        self.seeks += 1
        self._last_snap = self.work
        for dst, src in zip(self._arrays(), arrays):
            np.copyto(dst, src)
        self._set_values(values)
        self.done = k

    # -- balayage -------------------------------------------------------------------------------------------------

    def op_at(self, i):
        np = _np()
        return int(np.searchsorted(self.starts, i, "right") - 1)

    def advance(self, target, budget=None, stop=None):
        """Balaye les éléments jusqu'à ``target`` (exclu), jamais au-delà d'une opération ni d'un repère
        d'instantané ; ``budget`` (s) : rend la main dès qu'il est dépassé (au moins une tranche) ; ``stop`` : rend
        aussi la main après la tranche où il devient vrai. Retourne ``done``."""
        np = _np()
        target = max(0, min(int(target), self.count))
        stop_at = None if budget is None else time.perf_counter() + budget
        while self.done < target:
            o = self.op_at(self.done)
            end = self.ops[o][3]
            m = bisect.bisect_right(self.marks, self.done)
            j = min(target, end, self.marks[m] if m < len(self.marks) else self.count)
            if budget is not None:  # tranche d'environ 1/4 du budget au rythme mesuré, un élément au moins
                limit = self.cost[self.done] + max(1.0, self._rate * budget / 4.0)
                j = max(self.done + 1, min(j, int(np.searchsorted(self.cost, limit, "right")) - 1))
            t = time.perf_counter()
            if self._sweep(o, j):
                dt = time.perf_counter() - t
                self.work += dt
                if dt > 0.002:  # rythme lissé (une tranche trop courte mesure surtout le surcoût)
                    rate = (self.cost[j] - self.cost[self.done]) / dt
                    self._rate = max(50.0, 0.7 * self._rate + 0.3 * rate)
            self.done = j
            due = self.done in self.marks or self.work - self._last_snap >= self.snapshot_seconds
            if due and self.done not in self.snapshots:
                self._store()
            if stop_at is not None and time.perf_counter() >= stop_at or stop is not None and stop():
                break
        return self.done

    # -- lecture --------------------------------------------------------------------------------------------------

    def index_at(self, d):
        """Nombre d'éléments appliqués quand la lecture est à l'abscisse ``d``."""
        np = _np()
        return int(min(self.count, np.searchsorted(self.distance, d, "right")))

    def operation(self, i):
        """``(libellé, profil)`` de l'opération de l'élément ``i``."""
        label, profile, _s, _e = self.ops[self.op_at(i)]
        return label, profile

    def command_number(self, i):
        return int(self.numbers[i])


class ZMapPlayer(Player):
    """3 axes : ``ops`` = (libellé, profil, segments ``(rapide, p0, p1, n° de commande)``) par opération (un
    élément = un segment, balayé par ``ZMap.sweep_arrays`` comme dans le contrôle matière, rapides compris).
    ``side`` : carte de chaque opération (``zmaps``) ; une opération sans profil ne coupe rien. ``floor`` : bas du
    brut (affichage ; par défaut le dessus le plus bas de la carte)."""

    def __init__(self, zmap, ops, snapshots=20, max_bytes=256 * 2 ** 20, skipped=(), approximations=(), floor=None):
        self.floor = float(zmap.top.min()) if floor is None else float(floor)
        self._build([zmap], [(label, profile, segs, 0) for label, profile, segs in ops], skipped, approximations,
                    snapshots, max_bytes)

    @property
    def zmap(self):
        return self.zmaps[0]

    def _build(self, zmaps, ops, skipped, approximations, snapshots, max_bytes):
        np = _np()
        self.zmaps = zmaps
        self.skipped, self.approximations = skipped, approximations
        self.ops, self.side = [], []
        P0, P1, rapids, numbers = [], [], [], []
        n = 0
        for label, profile, segs, side in ops:
            if not segs:
                continue
            P0 += [s[1] for s in segs]
            P1 += [s[2] for s in segs]
            rapids += [bool(s[0]) for s in segs]
            numbers += [int(s[3]) - 1 for s in segs]
            self.ops.append((label, profile, n, n + len(segs)))
            self.side.append(side)
            n += len(segs)
        self.count = n
        self.P0 = np.array(P0, dtype=float).reshape(-1, 3)
        self.P1 = np.array(P1, dtype=float).reshape(-1, 3)
        self.rapid = np.array(rapids, dtype=bool)
        self.numbers = np.array(numbers, dtype=np.int64)
        self.ceiling = max(float(z.top.max()) for z in zmaps) + CLEARANCE
        d = self.P1 - self.P0
        d[:, 2] = np.minimum(self.P1[:, 2], self.ceiling) - np.minimum(self.P0[:, 2], self.ceiling)
        length = np.sqrt((d ** 2).sum(axis=1))
        self.distance = np.cumsum(np.where(self.rapid, length / RAPID_FACTOR, length))
        # coût estimé : cellules longées par le segment (le rythme mesuré fait le reste)
        res = min(z.res for z in zmaps)
        self.cost = np.concatenate([[0.0], np.cumsum(1.0 + np.ceil(length / res))])
        self._setup(snapshots, max_bytes)

    @classmethod
    def from_project(cls, project, resolution=None, **kw):
        """Lecteur d'un job 3 axes (mêmes opérations, outils, brut et grille que ``Project.material_check``)."""
        from . import jobsetup, sim

        resolution = resolution or jobsetup.project_resolution(project) or sim.DEFAULT_RESOLUTION
        project.compute()
        bounds = project.stock_bounds()
        zmap = sim.ZMap.from_bounds(bounds, resolution)
        skipped, approximations = [], []
        ops = [(obj.Label, profile, segments)
               for obj, _b, _r, _a, _t, _h, profile, segments in project.cut_operations(skipped, approximations)]
        return cls(zmap, ops, skipped=skipped, approximations=approximations, floor=bounds["zmin"], **kw)

    def _arrays(self):
        return [z.top for z in self.zmaps]

    def _sweep(self, o, j):
        profile = self.ops[o][1]
        if profile is None:
            return False
        a = self.done
        self.zmaps[self.side[o]].sweep_arrays(self.P0[a:j], self.P1[a:j], profile)
        return True

    def turn(self, i, f=1.0):
        """Retournement du brut à l'élément ``i`` avancé de ``f`` : 0 = face A (ou 3 axes), 1 = face B."""
        return float(self.side[self.op_at(i)])

    def pose(self, d):
        """``((X, Y, Z, retournement), i)`` : fraise à l'abscisse ``d`` sur le segment ``i`` en cours (interpolée,
        comme la machine)."""
        k = self.index_at(d)
        if k >= self.count:
            k, f = self.count - 1, 1.0
        else:
            d0 = float(self.distance[k - 1]) if k > 0 else 0.0
            d1 = float(self.distance[k])
            f = 0.0 if d1 <= d0 else min(1.0, max(0.0, (d - d0) / (d1 - d0)))
        a, b = self.P0[k], self.P1[k]
        x, y = (float(u + (v - u) * f) for u, v in zip(a[:2], b[:2]))
        za, zb = min(float(a[2]), self.ceiling), min(float(b[2]), self.ceiling)
        return (x, y, za + (zb - za) * f, self.turn(k, f)), k

    def machine_line(self, i):
        """Fin du segment ``i`` en G-code ; rien pour une étape sans fraise (retournement)."""
        if self.operation(i)[1] is None:
            return ""
        x, y, z = (float(v) for v in self.P1[i])
        return "%s X%.3f Y%.3f Z%.3f" % ("G0" if self.rapid[i] else "G1", x, y, z)


class TwoSidedPlayer(ZMapPlayer):
    """Recto-verso : opérations de la face A sur ``zmaps[0]``, retournement (une étape sans fraise : la carte de la
    face B part de celle de la face A retournée, ``twosided.start_side_b``), opérations de la face B sur
    ``zmaps[1]`` (grille en miroir, ``twosided.mirror_grid``)."""

    def __init__(self, zmap_a, zmap_b, ops_a, ops_b, axis, center, zmin, zmax, snapshots=20,
                 max_bytes=256 * 2 ** 20, skipped=(), approximations=()):
        np = _np()
        self.axis, self.center, self.zmin, self.zmax = axis, tuple(center), zmin, zmax
        self.floor = zmin
        self.bottom = np.full(zmap_b.top.shape, -np.inf)  # bas de la matière de la face B (après retournement)
        ops = [(label, profile, segs, 0) for label, profile, segs in ops_a]
        last = next((s[-1][2] for _l, _p, s in reversed(ops_a) if s), None)
        park = [last[0], last[1], zmax + CLEARANCE] if last else [center[0], center[1], zmax + CLEARANCE]
        ops.append((Msg("Turn the stock over"), None, [(False, park, list(park), 1)], 1))
        ops += [(label, profile, segs, 1) for label, profile, segs in ops_b]
        self._build([zmap_a, zmap_b], ops, skipped, approximations, snapshots, max_bytes)
        self.flip_op = next(k for k, o in enumerate(self.ops) if o[1] is None)
        # le retournement prend une part visible de la lecture (sa longueur propre est nulle)
        s = self.ops[self.flip_op][2]
        rest = float(self.distance[-1]) if self.count else 0.0
        self.distance[s:] += max(FLIP_MIN, FLIP_SHARE * rest)
        self.length = float(self.distance[-1])

    @classmethod
    def from_project(cls, project, resolution=None, **kw):
        """Lecteur d'un recto-verso : mêmes faces, grilles et départ de la face B que ``twosided.material_check``."""
        from . import jobsetup, sim, twosided

        cfg = twosided.config(project)
        js = twosided.jobs(project)
        resolution = resolution or jobsetup.project_resolution(project)
        current = project.info.Job
        skipped, approximations = [], []
        sides = []
        try:
            for side in ("A", "B"):
                project.info.Job = js[side]
                res = resolution or jobsetup.project_resolution(project) or sim.DEFAULT_RESOLUTION
                project.compute()
                if side == "A":
                    zmap = sim.ZMap.from_bounds(project.stock_bounds(), res)
                else:
                    zmap = twosided.mirror_grid(sim.ZMap.from_bounds(project.stock_bounds(), sides[0][0].res),
                                                cfg["axis"], cfg["center"], sides[0][0])
                ops = [(obj.Label, profile, segments) for obj, _b, _r, _a, _t, _h, profile, segments
                       in project.cut_operations(skipped, approximations)]
                sides.append((zmap, ops))
        finally:
            project.info.Job = current
        bb = js["B"].Stock.Shape.BoundBox
        return cls(sides[0][0], sides[1][0], sides[0][1], sides[1][1], cfg["axis"], cfg["center"], bb.ZMin, bb.ZMax,
                   skipped=skipped, approximations=approximations, **kw)

    def _arrays(self):
        return [self.zmaps[0].top, self.zmaps[1].top, self.bottom]

    def _sweep(self, o, j):
        if o == self.flip_op:
            from . import twosided

            self.bottom[...] = twosided.start_side_b(self.axis, self.zmaps[0], self.zmaps[1], self.zmin, self.zmax)
            return True
        return super(TwoSidedPlayer, self)._sweep(o, j)

    def turn(self, i, f=1.0):
        o = self.op_at(i)
        if o == self.flip_op:
            return f
        return 0.0 if o < self.flip_op else 1.0

    def side_b_heights(self):
        """Dessus affiché de la face B : la matière restante, ``zmin`` là où il n'en reste plus."""
        np = _np()
        top = self.zmaps[1].top
        return np.where(top > self.bottom, top, self.zmin)


def player_for(project, **kw):
    """Lecteur du job, choisi comme ``Project.material_check`` choisit son calcul : recto-verso, brut rond (carte
    de rayon : 4 axes, indexé, ou brut rond sans A), sinon 3 axes."""
    from . import twosided

    if twosided.is_two_sided(project):
        return TwoSidedPlayer.from_project(project, **kw)
    if getattr(project.job.Stock, "Radius", None) is not None:
        from . import sim_rotary_play

        return sim_rotary_play.RotaryPlayer.from_project(project, **kw)
    return ZMapPlayer.from_project(project, **kw)
