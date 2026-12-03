# SPDX-License-Identifier: LGPL-2.1-or-later
"""Contrôle matière : simulation d'enlèvement de matière par carte de hauteur (Z-map, 3 axes).

Le brut est une grille de colonnes verticales (pas ``resolution`` mm) ; chaque colonne garde la
hauteur de matière restante. Chaque mouvement de coupe (G1, G2, G3, découpés) balaie la grille avec
le profil de la fraise (plate, boule, torique, conique) : la hauteur devient le minimum entre la
matière et le dessous de la fraise. Les rapides (G0) qui entrent dans la matière sont comptés.

Comparaison avec la pièce (hauteur du dessus de la pièce dans chaque colonne, par triangulation) :

- **entaille** : la matière restante est sous le dessus de la pièce (la fraise a mangé la pièce) ;
- **reste** : matière laissée au-dessus de la pièce (surépaisseur, crêtes, zones non usinées).

Limites : une colonne ne voit que le dessus (pas de contre-dépouille, parois verticales non
contrôlées) ; les opérations qui utilisent A (indexées hors A0, enroulées) ne sont pas simulées ;
précision de l'ordre du pas de grille dans le plan, exacte en Z au centre des colonnes.
"""

import math

import FreeCAD

from ..i18n import Msg, UserError
from ..tools.model import tapered_ball_cutter, taper_cutter

DEFAULT_RESOLUTION = 0.5
MAX_CELLS = 2_000_000
_ARC_STEP_MM = 0.25
_SLOPE_STEP_MM = 0.5
_SLOPE_DZ_MM = 0.05
_GOLDEN_STEPS = 14  # section dorée des profils torique / conique sur pente : plage réduite à 0,1 %


#: profondeur à partir de laquelle un rapide (G0) compte comme entrant dans la matière (mm)
RAPID_TOLERANCE = 0.01


def _np():
    import numpy

    return numpy


# -- profil des fraises ------------------------------------------------------------------------------


class ToolProfile(object):
    """Hauteur du dessous de la fraise au-dessus de sa pointe, en fonction de la distance à l'axe."""

    def __init__(self, kind, diameter, corner_radius=0.0, tip_diameter=0.0, included_angle_deg=None):
        self.kind = kind
        self.radius = diameter / 2.0
        self.corner_radius = min(corner_radius or 0.0, self.radius)
        self.tip_radius = (tip_diameter or 0.0) / 2.0
        self.included_angle_deg = included_angle_deg

    @classmethod
    def from_library_tool(cls, tool):
        """Profil depuis un outil de la bibliothèque ; ``(profil, approximation ou None)``."""
        g = tool.geometry
        t = tool.tool_type
        if t in ("ballend",):
            return cls("ball", g.diameter), None
        if t in ("bullnose",) and g.corner_radius:
            return cls("bull", g.diameter, corner_radius=g.corner_radius), None
        if t in ("vbit", "chamfer", "engrave") and g.tip_included_angle_deg:
            return cls("cone", g.diameter, tip_diameter=g.tip_diameter, included_angle_deg=g.tip_included_angle_deg), None
        if t in ("drill",) and getattr(g, "tip_included_angle_deg", None):
            return cls("cone", g.diameter, included_angle_deg=g.tip_included_angle_deg), None
        if t == "taperedball":
            ball, top, half = tapered_ball_cutter(g)
            if half <= 1e-6 or top <= ball + 1e-6:
                return cls("ball", ball), None
            return cls("taperball", top, corner_radius=ball / 2.0, included_angle_deg=2.0 * half), None
        if t == "taper":
            _tip, d, rc, top, half = taper_cutter(g)
            if half <= 1e-6 or top <= d + 1e-6:  # sans cône : plate, torique ou boule du diamètre du bout
                if rc >= d / 2.0 - 1e-9:
                    return cls("ball", d), None
                return (cls("bull", d, corner_radius=rc), None) if rc > 1e-9 else (cls("flat", d), None)
            return cls("taperbull", top, corner_radius=rc, tip_diameter=d - 2.0 * rc,
                       included_angle_deg=2.0 * half), None
        if t in ("endmill", "facemill"):
            return cls("flat", g.diameter), None
        return cls("flat", g.diameter), Msg("tool type {t} simulated as a flat end mill", t=t)

    def reach(self, h):
        """Demi-largeur coupée par la fraise enfoncée de ``h`` mm (pointe à ``h`` sous la surface) : distance à
        l'axe où le dessous de la fraise remonte à ``h``, bornée au rayon (dichotomie, le dessous monte avec la
        distance)."""
        np = _np()
        r = self.radius
        if float(self.lift(np.array([r]))[0]) <= h:
            return r
        a, b = 0.0, r
        for _ in range(60):
            m = (a + b) / 2.0
            if float(self.lift(np.array([m]))[0]) <= h:
                a = m
            else:
                b = m
        return a

    def lift(self, d):
        """Hauteur du dessous de la fraise à la distance ``d`` (tableau numpy, d <= rayon)."""
        np = _np()
        r = self.radius
        if self.kind == "ball":
            return r - np.sqrt(np.maximum(r * r - d * d, 0.0))
        if self.kind == "bull":
            rc = self.corner_radius
            flat = r - rc
            e = np.maximum(d - flat, 0.0)
            return rc - np.sqrt(np.maximum(rc * rc - e * e, 0.0))
        if self.kind == "cone":
            half = math.radians(self.included_angle_deg / 2.0)
            return np.maximum(d - self.tip_radius, 0.0) / math.tan(half)
        if self.kind == "taperball":  # boule de rayon ``corner_radius`` tangente au cône (BallConeCutter)
            rc = self.corner_radius
            half = math.radians(self.included_angle_deg / 2.0)
            dt = rc * math.cos(half)
            ball = rc - np.sqrt(np.maximum(rc * rc - np.minimum(d, dt) ** 2, 0.0))
            return ball + np.maximum(d - dt, 0.0) / math.tan(half)
        if self.kind == "taperbull":  # méplat (rayon ``tip_radius``), coin torique tangent au cône (BullConeCutter)
            rc, f = self.corner_radius, self.tip_radius
            half = math.radians(self.included_angle_deg / 2.0)
            dt = f + rc * math.cos(half)
            e = np.clip(d, f, dt) - f
            corner = rc - np.sqrt(np.maximum(rc * rc - e * e, 0.0))
            return corner + np.maximum(d - dt, 0.0) / math.tan(half)
        return np.zeros_like(d)


# -- carte de hauteur ---------------------------------------------------------------------------------


class ZMap(object):
    def __init__(self, xmin, ymin, xmax, ymax, ztop, resolution=DEFAULT_RESOLUTION):
        np = _np()
        nx = int(math.ceil((xmax - xmin) / resolution))
        ny = int(math.ceil((ymax - ymin) / resolution))
        if nx * ny > MAX_CELLS:
            raise UserError("material check: {nx} x {ny} cells, increase the resolution (max {m} cells)",
                            nx=nx, ny=ny, m=MAX_CELLS)
        self.res = float(resolution)
        self.x0, self.y0 = float(xmin), float(ymin)
        self.nx, self.ny = nx, ny
        self.xs = self.x0 + (np.arange(nx) + 0.5) * self.res  # centres des colonnes
        self.ys = self.y0 + (np.arange(ny) + 0.5) * self.res
        self.top = np.full((nx, ny), float(ztop))
        self.initial = self.top.copy()
        self.rapid_hits = 0
        self.rapid_hit_at = None

    @classmethod
    def from_bounds(cls, bounds, resolution=DEFAULT_RESOLUTION):
        return cls(bounds["xmin"], bounds["ymin"], bounds["xmax"], bounds["ymax"], bounds["zmax"], resolution)

    def _window(self, xlo, xhi, ylo, yhi, grid=True):
        np = _np()
        i0 = max(0, int(math.floor((xlo - self.x0) / self.res)))
        i1 = min(self.nx, int(math.ceil((xhi - self.x0) / self.res)) + 1)
        j0 = max(0, int(math.floor((ylo - self.y0) / self.res)))
        j1 = min(self.ny, int(math.ceil((yhi - self.y0) / self.res)) + 1)
        if i0 >= i1 or j0 >= j1:
            return None
        return i0, i1, j0, j1, np.meshgrid(self.xs[i0:i1], self.ys[j0:j1], indexing="ij") if grid else None

    def sweep(self, p0, p1, tool, rapid=False):
        """Balaye le segment p0 -> p1 (pointe de la fraise) ; retourne True si de la matière est touchée."""
        np = _np()
        P0, P1 = split_segments(np.array([p0], dtype=float), np.array([p1], dtype=float), tool)
        return self._sweep_chunk(P0, P1, tool, rapid)

    def sweep_many(self, segments, tool):
        """Balaye des segments de coupe ``(p0, p1)`` : même résultat que ``sweep`` sur chacun dans l'ordre."""
        np = _np()
        self.sweep_arrays(np.array([q[0] for q in segments], dtype=float),
                          np.array([q[1] for q in segments], dtype=float), tool)

    def sweep_arrays(self, P0, P1, tool):
        """Balayage de ``n`` segments (tableaux ``(n, 3)``) : même résultat que ``sweep`` sur chacun dans
        l'ordre (le minimum ne dépend pas de l'ordre), bien plus vite sur les parcours de dizaines de
        milliers de commandes.

        Fraise plate : les segments horizontaux (et les verticaux, disque au point bas) sont regroupés par
        hauteur, quel que soit leur ordre, et chaque groupe est rempli par colonnes (``_sweep_flat_level``) ;
        autres profils : les segments horizontaux de même hauteur sont évalués sur leurs seules capsules
        (``_sweep_ball_level``) ; les segments inclinés passent par paires segment-cellule (``_sweep_pairs``), sauf
        ceux qu'un segment horizontal du même lot couvre déjà plus bas (``drop_dominated``)."""
        np = _np()
        P0, P1 = drop_dominated(P0, P1)
        P0, P1 = split_segments(P0, P1, tool)
        if tool.kind == "flat" and len(P0):
            P0, P1, rest0, rest1 = flat_groups_ready(P0, P1)
            for z in np.unique(P0[:, 2]):
                sel = P0[:, 2] == z
                self._sweep_flat_level(P0[sel], P1[sel], float(z), tool.radius)
            P0, P1 = rest0, rest1
        levels = []  # paquets de segments horizontaux de même hauteur (``_sweep_ball_level``)
        if tool.kind != "flat" and len(P0):  # boule, torique, conique : à plat, le point le plus proche est le plus bas
            level = P0[:, 2] == P1[:, 2]
            H0, H1 = P0[level], P1[level]
            # groupes de même hauteur par un seul tri (stable : chaque groupe dans l'ordre du lot), pas un
            # parcours du lot par hauteur (3 500 coupes à des Z tous différents : 0,5 s au lieu de 4 ms)
            order = np.argsort(H0[:, 2], kind="stable")
            cuts = np.nonzero(np.diff(H0[order, 2]))[0] + 1
            for sel in np.split(order, cuts) if len(order) else []:
                for s0 in range(0, len(sel), BALL_LEVEL_SEGMENTS):
                    k = sel[s0:s0 + BALL_LEVEL_SEGMENTS]
                    levels.append((H0[k], H1[k]))
            P0, P1 = P0[~level], P1[~level]
        pairs = [(P0[s0:s0 + PAIR_SEGMENTS], P1[s0:s0 + PAIR_SEGMENTS]) for s0 in range(0, len(P0), PAIR_SEGMENTS)]
        if (levels or pairs) and self._sweep_gpu(levels, pairs, tool):  # carte graphique (repli : CPU ci-dessous)
            return
        for H0, H1 in levels:
            self._sweep_ball_level(H0, H1, tool)
        for Q0, Q1 in pairs:
            self._sweep_pairs(Q0, Q1, tool)

    def _sweep_gpu(self, levels, pairs, tool):
        """Paquets ``levels`` (``_sweep_ball_level``) et ``pairs`` (``_sweep_pairs``) balayés par la carte graphique
        (``gpu.heightmap``) : mêmes paires (segment, colonne) et mêmes lignes que le CPU, mêmes formules ; True si
        c'est fait. False (rien n'est modifié) : GPU coupé, travail trop petit, forme de fraise inconnue, échec."""
        np = _np()
        kind = _GPU_KINDS.get(tool.kind)
        if kind is None:
            return False
        r = tool.radius
        res = self.res
        # travail estimé sans préparer les paires (CPU inchangé quand le GPU n'est pas voulu)
        est = 0.0
        for A, B in levels + pairs:
            est += float((((np.abs(B[:, 0] - A[:, 0]) + 2 * r) / res + 2) * ((np.abs(B[:, 1] - A[:, 1]) + 2 * r) / res + 2)).sum())
        from ..gpu import runner

        if not runner.heightmap_wanted(est):
            return False
        segs, modes, pseg, pcol, pjlo, pcnt, wins = [], [], [], [], [], [], []
        base = 0
        for mode, groups in ((0, levels), (1, pairs)):
            for A, B in groups:
                win = self._window(min(A[:, 0].min(), B[:, 0].min()) - r, max(A[:, 0].max(), B[:, 0].max()) + r,
                                   min(A[:, 1].min(), B[:, 1].min()) - r, max(A[:, 1].max(), B[:, 1].max()) + r,
                                   grid=False)
                if win is None:
                    continue
                i0, i1, j0, j1, _grid = win
                seg, cols, lo, hi, ok = self._capsule_columns(A, B, r, i0, i1)
                seg, cols, lo, hi = seg[ok], cols[ok], lo[ok], hi[ok]
                jlo = np.clip(np.ceil((lo - self.y0) / res - 0.5) - 1, j0, j1 - 1).astype(int)
                jhi = np.clip(np.floor((hi - self.y0) / res - 0.5) + 1, j0, j1 - 1).astype(int)
                counts = np.maximum(jhi - jlo + 1, 0)
                used = counts > 0
                pseg.append(seg[used] + base)
                pcol.append(cols[used])
                pjlo.append(jlo[used])
                pcnt.append(counts[used])
                segs.append(np.hstack([A, B]))
                modes.append(np.full(len(A), mode, dtype=np.int32))
                wins.append((i0, i1, j0, j1))
                base += len(A)
        if not wins:
            return True  # rien sur la carte, comme sur le CPU
        I0, I1 = min(w[0] for w in wins), max(w[1] for w in wins)
        J0, J1 = min(w[2] for w in wins), max(w[3] for w in wins)
        half = math.radians(tool.included_angle_deg / 2.0) if tool.included_angle_deg else 0.0
        rc, f = tool.corner_radius, tool.tip_radius
        dt = 0.0
        if tool.kind == "taperball":
            dt = rc * math.cos(half)
        elif tool.kind == "taperbull":
            dt = f + rc * math.cos(half)
        prm = np.array([r, r + 1e-9, rc, f, r - rc, math.tan(half) if half else 1.0, dt,
                        1.0 / math.tan(half) if half else 1.0, f ** 2, (math.sqrt(5.0) - 1.0) / 2.0, r * r, rc * rc])
        out = runner.heightmap_task({
            "task": np.array("zsweep"), "golden": np.array(_GOLDEN_STEPS), "kind": np.array(kind), "prm": prm,
            "seg": np.vstack(segs), "smode": np.concatenate(modes),
            "pseg": np.concatenate(pseg).astype(np.int32), "pcol": np.concatenate(pcol).astype(np.int32),
            "pjlo": np.concatenate(pjlo).astype(np.int32), "pcnt": np.concatenate(pcnt).astype(np.int32),
            "xs": self.xs, "ys": self.ys, "i0": np.array(I0), "j0": np.array(J0),
            "win": self.top[I0:I1, J0:J1]})
        if out is None or out.shape != (I1 - I0, J1 - J0):
            return False
        self.top[I0:I1, J0:J1] = out
        return True

    def _sweep_ball_level(self, P0, P1, tool):
        """Boule, segments horizontaux de même hauteur : seules les cellules de la capsule de chaque segment
        (``_capsule_columns``, une cellule de marge) sont évaluées, avec la formule de ``_bottom`` (distance au
        segment, profil de la boule), puis gardées au minimum. Même carte que par fenêtres communes, sans les
        cellules de la fenêtre que le segment ne couvre pas."""
        np = _np()
        r = tool.radius
        win = self._window(min(P0[:, 0].min(), P1[:, 0].min()) - r, max(P0[:, 0].max(), P1[:, 0].max()) + r,
                           min(P0[:, 1].min(), P1[:, 1].min()) - r, max(P0[:, 1].max(), P1[:, 1].max()) + r,
                           grid=False)
        if win is None:
            return
        i0, i1, j0, j1, _grid = win
        seg, cols, lo, hi, ok = self._capsule_columns(P0, P1, r, i0, i1)
        seg, cols, lo, hi = seg[ok], cols[ok], lo[ok], hi[ok]
        jlo = np.clip(np.ceil((lo - self.y0) / self.res - 0.5) - 1, j0, j1 - 1).astype(int)
        jhi = np.clip(np.floor((hi - self.y0) / self.res - 0.5) + 1, j0, j1 - 1).astype(int)
        counts = np.maximum(jhi - jlo + 1, 0)
        ends = np.cumsum(counts)
        start = 0
        while start < len(counts):  # paquets de paires d'au plus CHUNK_CELLS cellules (longs rapides)
            stop = max(int(np.searchsorted(ends, (ends[start - 1] if start else 0) + CHUNK_CELLS, "right")), start + 1)
            p, q = _ragged(counts[start:stop])  # (segment-colonne, cellule)
            p += start
            jj = jlo[p] + q
            s, ii = seg[p], cols[p]
            X, Y = self.xs[ii], self.ys[jj]
            x0, y0, z0 = P0[s, 0], P0[s, 1], P0[s, 2]
            dx, dy = P1[s, 0] - x0, P1[s, 1] - y0
            L2 = dx * dx + dy * dy
            vertical = L2 < 1e-18
            t_foot = ((X - x0) * dx + (Y - y0) * dy) / np.where(vertical, 1.0, L2)
            t = np.where(vertical, 0.0, np.clip(t_foot, 0.0, 1.0))
            d = np.hypot(X - (x0 + t * dx), Y - (y0 + t * dy))
            inside = d <= r + 1e-9
            z = z0 + tool.lift(np.minimum(d, r))
            np.minimum.at(self.top, (ii[inside], jj[inside]), z[inside])
            start = stop

    def _sweep_pairs(self, P0, P1, tool):
        """Segments quelconques (pentes, plongées) : comme ``_sweep_ball_level``, seules les cellules de la capsule
        de chaque segment vue de dessus (une cellule de marge) sont évaluées, par paires (segment, cellule), avec
        les formules de ``_bottom`` (``_under``), puis gardées au minimum. Même carte que par fenêtres communes
        sans les cellules de la fenêtre que le segment ne couvre pas (le V-carving du dragon : fenêtres de
        512 segments courts le long d'une courbe, la plupart de leurs cellules loin de chacun)."""
        np = _np()
        r = tool.radius
        win = self._window(min(P0[:, 0].min(), P1[:, 0].min()) - r, max(P0[:, 0].max(), P1[:, 0].max()) + r,
                           min(P0[:, 1].min(), P1[:, 1].min()) - r, max(P0[:, 1].max(), P1[:, 1].max()) + r,
                           grid=False)
        if win is None:
            return
        i0, i1, j0, j1, _grid = win
        seg, cols, lo, hi, ok = self._capsule_columns(P0, P1, r, i0, i1)
        seg, cols, lo, hi = seg[ok], cols[ok], lo[ok], hi[ok]
        jlo = np.clip(np.ceil((lo - self.y0) / self.res - 0.5) - 1, j0, j1 - 1).astype(int)
        jhi = np.clip(np.floor((hi - self.y0) / self.res - 0.5) + 1, j0, j1 - 1).astype(int)
        counts = np.maximum(jhi - jlo + 1, 0)
        ends = np.cumsum(counts)
        start = 0
        while start < len(counts):  # paquets de paires d'au plus PAIR_CELLS cellules
            stop = max(int(np.searchsorted(ends, (ends[start - 1] if start else 0) + PAIR_CELLS, "right")), start + 1)
            p, q = _ragged(counts[start:stop])  # (segment-colonne, cellule)
            p += start
            jj = jlo[p] + q
            s, ii = seg[p], cols[p]
            z, inside, _vertical = self._under(self.xs[ii], self.ys[jj], P0[s, 0], P0[s, 1], P0[s, 2],
                                               P1[s, 0], P1[s, 1], P1[s, 2], tool)
            np.minimum.at(self.top, (ii[inside], jj[inside]), z[inside])
            start = stop

    def excess_any(self, P0, P1, radius, offset, threshold, flat):
        """Vrai si, sur l'état courant, de la matière dépasse ``pointe + offset`` de plus de ``threshold`` dans
        ``radius`` autour d'un des segments (queue, porte-outil). ``flat`` : segments horizontaux regroupés par
        hauteur et remplis par colonnes (le disque de la queue ou du porte-outil est plat quel que soit le
        profil de la fraise)."""
        np = _np()
        if flat and len(P0):
            P0, P1, rest0, rest1 = flat_groups_ready(P0, P1)
            for z in np.unique(P0[:, 2]):
                sel = P0[:, 2] == z
                cov = self._flat_cover(P0[sel], P1[sel], radius)
                if cov is None:
                    continue
                i0, i1, j0, j1, covered = cov
                if (self.top[i0:i1, j0:j1][covered] > float(z) + offset + threshold).any():
                    return True
            P0, P1 = rest0, rest1
        for start, stop in chunk_bounds(P0, P1, self.res, radius):
            if (material_excess_many(self, P0[start:stop], P1[start:stop], radius, offset) > threshold).any():
                return True
        return False

    def _sweep_flat_level(self, P0, P1, zlev, r):
        """Fraise plate, segments horizontaux à la hauteur ``zlev`` : les cellules couvertes descendent à
        ``zlev`` (voir ``_flat_cover``)."""
        np = _np()
        cov = self._flat_cover(P0, P1, r)
        if cov is None:
            return
        i0, i1, j0, j1, covered = cov
        block = self.top[i0:i1, j0:j1]
        np.minimum(block, np.where(covered, zlev, np.inf), out=block)

    def _capsule_columns(self, P0, P1, r, i0, i1):
        """Intervalle de Y couvert par chaque segment horizontal élargi de ``r`` dans chaque colonne de cellules
        de la fenêtre ``[i0, i1)`` : union de ses trois morceaux (disque de départ, disque d'arrivée, bande entre
        les perpendiculaires aux extrémités ; la capsule est convexe, l'union est un intervalle). Paires
        (segment, colonne) à plat : ``(segment, colonne, bas, haut, non vide)``."""
        np = _np()
        rr = r + 1e-9
        res = self.res
        xA, yA, xB, yB = P0[:, 0], P0[:, 1], P1[:, 0], P1[:, 1]
        cmin = np.clip(np.floor((np.minimum(xA, xB) - rr - self.x0) / res).astype(int), i0, i1 - 1)
        cmax = np.clip(np.ceil((np.maximum(xA, xB) + rr - self.x0) / res).astype(int), i0, i1 - 1)
        # paires (segment, colonne) à plat : un long segment ne fait plus calculer sa largeur à tous les autres
        seg, rank = _ragged(cmax - cmin + 1)
        cols = cmin[seg] + rank
        valid = True
        xc = self.xs[cols]
        xA, yA, xB, yB = xA[seg], yA[seg], xB[seg], yB[seg]
        inf = np.inf
        # disques aux extrémités
        hA = rr * rr - (xc - xA) ** 2
        hB = rr * rr - (xc - xB) ** 2
        sA = np.sqrt(np.maximum(hA, 0.0))
        sB = np.sqrt(np.maximum(hB, 0.0))
        loA = np.where(hA >= 0, yA - sA, inf)
        hiA = np.where(hA >= 0, yA + sA, -inf)
        loB = np.where(hB >= 0, yB - sB, inf)
        hiB = np.where(hB >= 0, yB + sB, -inf)
        # bande entre les perpendiculaires : 0 <= t <= 1 et |perp| <= r, deux contraintes linéaires en y
        dx, dy = xB - xA, yB - yA
        L2 = dx * dx + dy * dy
        L = np.sqrt(L2)
        u = xc - xA
        eps = 1e-12
        with np.errstate(divide="ignore", invalid="ignore"):
            t_a = yA + (0.0 - u * dx) / dy
            t_b = yA + (L2 - u * dx) / dy
            p_a = yA + (u * dy - rr * L) / dx
            p_b = yA + (u * dy + rr * L) / dx
        dy_ok = np.abs(dy) > eps
        dx_ok = np.abs(dx) > eps
        t_lo = np.where(dy_ok, np.minimum(t_a, t_b), np.where((u * dx >= 0) & (u * dx <= L2), -inf, inf))
        t_hi = np.where(dy_ok, np.maximum(t_a, t_b), np.where((u * dx >= 0) & (u * dx <= L2), inf, -inf))
        p_lo = np.where(dx_ok, np.minimum(p_a, p_b), np.where(np.abs(u * dy) <= rr * L, -inf, inf))
        p_hi = np.where(dx_ok, np.maximum(p_a, p_b), np.where(np.abs(u * dy) <= rr * L, inf, -inf))
        loS = np.maximum(t_lo, p_lo)
        hiS = np.minimum(t_hi, p_hi)
        degenerate = L2 < eps
        loS = np.where(degenerate | (loS > hiS), inf, loS)
        hiS = np.where(degenerate | (loS > hiS), -inf, hiS)
        lo = np.minimum(np.minimum(loA, loB), loS)
        hi = np.maximum(np.maximum(hiA, hiB), hiS)
        ok = valid & np.isfinite(lo) & np.isfinite(hi) & (lo <= hi)
        return seg, cols, lo, hi, ok

    def _flat_cover(self, P0, P1, r):
        """Cellules couvertes par des segments horizontaux élargis de ``r`` : dans chaque colonne de cellules,
        la capsule couvre un intervalle de Y, union de ses trois morceaux (disque de départ, disque d'arrivée,
        bande entre les perpendiculaires aux extrémités) ; les intervalles sont cumulés par colonne
        (``add.at`` puis somme cumulée) : une cellule est couverte si son centre est dans l'un d'eux,
        exactement comme ``d <= r`` dans ``_bottom``. Retourne ``(i0, i1, j0, j1, masque)`` ou None."""
        np = _np()
        win = self._window(min(P0[:, 0].min(), P1[:, 0].min()) - r, max(P0[:, 0].max(), P1[:, 0].max()) + r,
                           min(P0[:, 1].min(), P1[:, 1].min()) - r, max(P0[:, 1].max(), P1[:, 1].max()) + r,
                           grid=False)
        if win is None:
            return None
        i0, i1, j0, j1, _grid = win
        res = self.res
        cols, lo, hi, ok = self._capsule_columns(P0, P1, r, i0, i1)[1:]
        # cellules dont le centre y0 + (j + 0.5) res est dans [lo, hi]
        jlo = np.ceil((lo - self.y0) / res - 0.5)
        jhi = np.floor((hi - self.y0) / res - 0.5)
        jlo = np.clip(np.where(ok, jlo, 0), j0, j1).astype(int)
        jhi = np.clip(np.where(ok, jhi, -1), j0 - 1, j1 - 1).astype(int)
        ok &= jlo <= jhi
        if not ok.any():
            return None
        ci = (cols - i0)[ok]
        D = np.zeros((i1 - i0, j1 - j0 + 1), dtype=np.int32)
        np.add.at(D, (ci, jlo[ok] - j0), 1)
        np.add.at(D, (ci, jhi[ok] - j0 + 1), -1)
        return i0, i1, j0, j1, np.cumsum(D, axis=1)[:, :-1] > 0

    def _bottom(self, P0, P1, tool):
        """Fenêtre commune et hauteur du dessous de la fraise ``(n, w, h)`` pour chaque segment (inf hors de sa
        couverture).

        Sur une pente, la fraise plate est au plus bas à l'extrémité basse de la plage de paramètres où son
        disque couvre la colonne ; la boule, sphère balayée le long du segment 3D (capsule), au paramètre
        ``t* - dz/L * sqrt((r² - d⊥²) / (L² + dz²))`` borné à cette plage (fonction convexe). Conique : minimum
        exact sur la plage, torique : découpé avant (``split_segments``), section dorée (``_slope_bottom``)."""
        np = _np()
        r = tool.radius
        win = self._window(min(P0[:, 0].min(), P1[:, 0].min()) - r, max(P0[:, 0].max(), P1[:, 0].max()) + r,
                           min(P0[:, 1].min(), P1[:, 1].min()) - r, max(P0[:, 1].max(), P1[:, 1].max()) + r,
                           grid=False)
        if win is None:
            return None
        i0, i1, j0, j1, _grid = win
        X = self.xs[i0:i1][None, :, None]
        Y = self.ys[j0:j1][None, None, :]
        x0, y0, z0 = (P0[:, k][:, None, None] for k in range(3))
        x1, y1, z1 = (P1[:, k][:, None, None] for k in range(3))
        z, inside, vertical = self._under(X, Y, x0, y0, z0, x1, y1, z1, tool)
        return i0, i1, j0, j1, np.where(inside, z, np.inf), vertical[:, 0, 0]

    def _under(self, X, Y, x0, y0, z0, x1, y1, z1, tool):
        """Dessous de la fraise au-dessus des colonnes ``(X, Y)`` pour les segments ``(x0, y0, z0)`` ->
        ``(x1, y1, z1)`` (tableaux diffusables entre eux, fenêtres communes ou paires segment-cellule) :
        ``(hauteur, couverte, vertical)``. Formules de ``_bottom``."""
        np = _np()
        r = tool.radius
        dx, dy, dz = x1 - x0, y1 - y0, z1 - z0
        L2 = dx * dx + dy * dy
        vertical = L2 < 1e-18
        L2s = np.where(vertical, 1.0, L2)
        t_foot = ((X - x0) * dx + (Y - y0) * dy) / L2s  # paramètre du pied de la colonne sur la droite
        t = np.where(vertical, 0.0, np.clip(t_foot, 0.0, 1.0))
        d = np.hypot(X - (x0 + t * dx), Y - (y0 + t * dy))  # distance au segment (couverture)
        inside = d <= r + 1e-9
        if tool.kind == "flat" and not (dz != 0).any():  # fraise plate à plat : le dessous est au Z du segment
            z = z0 + np.zeros_like(d)
        elif tool.kind == "ball" and not (dz != 0).any():
            # boule à plat (Z constant) : le point le plus bas de la plage est le point le plus proche, même
            # résultat que la formule de la pente avec dz = 0, sans ses tableaux intermédiaires
            z = z0 + tool.lift(np.minimum(d, r))
        elif tool.kind in ("flat", "ball"):
            d_perp = np.hypot(X - (x0 + t_foot * dx), Y - (y0 + t_foot * dy))
            reach = np.sqrt(np.maximum(r * r - d_perp * d_perp, 0.0))
            half = reach / np.sqrt(L2s)  # demi-plage de couverture
            lo = np.maximum(t_foot - half, 0.0)
            hi = np.minimum(t_foot + half, 1.0)
            if tool.kind == "flat":
                t_low = np.where(dz < 0, hi, lo)  # extrémité basse de la plage
            else:
                t_low = np.clip(t_foot - dz / np.sqrt(L2s) * reach / np.sqrt(L2s + dz * dz), lo, hi)
            t_low = np.where(vertical, 0.0, t_low)
            d_low = np.where(vertical, d, np.hypot(X - (x0 + t_low * dx), Y - (y0 + t_low * dy)))
            z_tip = np.where(vertical, np.minimum(z0, z1), z0 + t_low * dz)
            z = z_tip + tool.lift(np.minimum(d_low, r))
        else:
            z_tip = np.where(vertical, np.minimum(z0, z1), z0 + t * dz)
            z = z_tip + tool.lift(np.minimum(d, r))
            slope = dz != 0
            if slope.all() or (slope.any() and np.ndim(z) != 1):  # fenêtres communes : tout le paquet
                z = np.minimum(z, self._slope_bottom(X, Y, x0, y0, z0, dx, dy, dz, L2s, vertical, t_foot, tool))
            elif slope.any():  # paires segment-cellule : la recherche du point bas sur les seules paires en pente
                k = np.nonzero(slope)[0]
                z[k] = np.minimum(z[k], self._slope_bottom(X[k], Y[k], x0[k], y0[k], z0[k], dx[k], dy[k], dz[k],
                                                           L2s[k], vertical[k], t_foot[k], tool))
        return z, inside, vertical

    @staticmethod
    def _slope_bottom(X, Y, x0, y0, z0, dx, dy, dz, L2s, vertical, t_foot, tool):
        """Torique et conique sur une pente : plus bas dessous de la fraise sur la plage de paramètres où son
        disque couvre la colonne. ``z(t) + lift(distance(t))`` est convexe (profil croissant et convexe de la
        distance, elle-même convexe) : section dorée sur la plage, bornes comprises. Le point le plus proche
        laissait jusqu'au dénivelé d'un morceau (0,05 mm) de matière en trop."""
        np = _np()
        r = tool.radius
        d_perp = np.hypot(X - (x0 + t_foot * dx), Y - (y0 + t_foot * dy))
        half = np.sqrt(np.maximum(r * r - d_perp * d_perp, 0.0)) / np.sqrt(L2s)
        a = np.where(vertical, 0.0, np.maximum(t_foot - half, 0.0))
        b = np.where(vertical, 1.0, np.minimum(t_foot + half, 1.0))
        b = np.maximum(a, b)

        def f(tt):
            dd = np.hypot(X - (x0 + tt * dx), Y - (y0 + tt * dy))
            return z0 + tt * dz + tool.lift(np.minimum(dd, r))

        best = np.minimum(f(a), f(b))
        if tool.kind == "cone":
            # conique : dz t + k max(d(t) - rayon de pointe, 0), d(t) = hypot(d⊥, L (t - t_pied)). Minimum exact
            # parmi les bornes, le point où la dérivée de la partie conique s'annule (L (t - t_pied) =
            # -s d⊥ / √(1 - s²), s = dz / (k L)) et les bords de la pointe plate (d(t) = rayon de pointe) :
            # la fonction est convexe, son minimum est l'un d'eux. Remplace la section dorée (17 évaluations)
            k = 1.0 / math.tan(math.radians(tool.included_angle_deg / 2.0))
            L = np.sqrt(L2s)
            s = dz / (k * L)
            with np.errstate(divide="ignore", invalid="ignore"):
                u = np.where(np.abs(s) < 1.0, -s * d_perp / np.sqrt(np.maximum(1.0 - s * s, 1e-300)), 0.0)
            best = np.minimum(best, f(np.clip(t_foot + u / L, a, b)))
            if tool.tip_radius > 0:
                w = np.sqrt(np.maximum(tool.tip_radius ** 2 - d_perp * d_perp, 0.0)) / L
                best = np.minimum(best, np.minimum(f(np.clip(t_foot - w, a, b)), f(np.clip(t_foot + w, a, b))))
            return best
        g = (math.sqrt(5.0) - 1.0) / 2.0
        c, e = b - g * (b - a), a + g * (b - a)
        fc, fe = f(c), f(e)
        for _k in range(_GOLDEN_STEPS):
            left = fc < fe  # minimum dans [a, e]
            b = np.where(left, e, b)
            a = np.where(left, a, c)
            new = np.where(left, b - g * (b - a), a + g * (b - a))
            fn = f(new)
            c, e, fc, fe = (np.where(left, new, e), np.where(left, c, new),
                            np.where(left, fn, fe), np.where(left, fc, fn))
        return np.minimum(best, np.minimum(fc, fe))

    def _sweep_chunk(self, P0, P1, tool, rapid=False):
        np = _np()
        res = self._bottom(P0, P1, tool)
        if res is None:
            return False
        i0, i1, j0, j1, z, vertical = res
        block = self.top[i0:i1, j0:j1]
        zmin = z.min(axis=0)
        touched = zmin < block - 1e-6
        if rapid and not (vertical.all() and (P1[:, 2] > P0[:, 2]).all()) and (zmin < block - RAPID_TOLERANCE).any():
            # rapide : dégagement vertical vers le haut jamais compté ; ailleurs au-delà de RAPID_TOLERANCE
            self.rapid_hits += 1
            if self.rapid_hit_at is None:
                self.rapid_hit_at = tuple(P1[-1])
        np.minimum(block, zmin, out=block)
        return bool(touched.any())

    def rapid_hits_many(self, P0, P1, tool):
        """Pour chaque rapide, True s'il entrerait dans la matière sur l'état courant (sans la modifier)."""
        np = _np()
        hits = np.zeros(len(P0), dtype=bool)
        r = tool.radius
        win = self._window(min(P0[:, 0].min(), P1[:, 0].min()) - r, max(P0[:, 0].max(), P1[:, 0].max()) + r,
                           min(P0[:, 1].min(), P1[:, 1].min()) - r, max(P0[:, 1].max(), P1[:, 1].max()) + r,
                           grid=False)
        if win is None:
            return hits
        # le dessous de la fraise n'est jamais sous la pointe : un rapide dont la pointe reste au-dessus de la
        # plus haute matière de la fenêtre (moins la tolérance) n'entre nulle part (dégagements, liaisons hautes)
        top_max = float(self.top[win[0]:win[1], win[2]:win[3]].max())
        cand = np.nonzero(np.minimum(P0[:, 2], P1[:, 2]) < top_max - RAPID_TOLERANCE)[0]
        if not len(cand):
            return hits
        Q0, Q1 = P0[cand], P1[cand]
        res = self._bottom(Q0, Q1, tool)
        if res is None:
            return hits
        i0, i1, j0, j1, z, vertical = res
        up = vertical & (Q1[:, 2] > Q0[:, 2])
        hits[cand] = (z < self.top[i0:i1, j0:j1][None, :, :] - RAPID_TOLERANCE).any(axis=(1, 2)) & ~up
        return hits

    def removed_volume(self):
        return float((self.initial - self.top).sum() * self.res * self.res)


#: formes de fraise du noyau GPU de la carte de hauteur (``gpu/heightmap.py``)
_GPU_KINDS = {"flat": 0, "ball": 1, "bull": 2, "cone": 3, "taperball": 4, "taperbull": 5}

#: paquets vectorisés : segments × cellules de la fenêtre commune au plus (~100 Mo de tableaux temporaires)
CHUNK_CELLS = 1_500_000
CHUNK_SEGMENTS = 512
#: pentes et plongées balayées par paires (segment, cellule) : segments d'un coup, cellules par paquet
PAIR_SEGMENTS = 20000
PAIR_CELLS = 1_000_000
#: boule à Z constant : segments d'un même niveau remplis d'un coup (une centaine de cellules chacun)
BALL_LEVEL_SEGMENTS = 20000
#: suites de segments plats au même Z traitées par colonnes : au moins / au plus tant de segments d'un coup
FLAT_RUN_MIN = 4
FLAT_RUN_MAX = 20000
#: la fenêtre commune ne doit pas dépasser ce multiple de la somme des fenêtres propres (sinon les segments
#: alignés d'une longue ligne font calculer, pour chacun, les cellules de toute la ligne)
CHUNK_WASTE = 3.0


def chunk_bounds(P0, P1, res, radius):
    """Bornes ``(début, fin)`` de paquets de segments consécutifs (tableaux ``(n, 3)``) dont la fenêtre commune
    (boîte des segments élargie de ``radius``) reste petite : ``n × largeur × hauteur <= CHUNK_CELLS`` et au
    plus ``CHUNK_WASTE`` fois la somme des fenêtres propres des segments."""
    out = []
    start = 0
    total = len(P0)
    xs0, ys0, xs1, ys1 = P0[:, 0].tolist(), P0[:, 1].tolist(), P1[:, 0].tolist(), P1[:, 1].tolist()
    pad = 2 * radius

    def own(k):
        return ((abs(xs1[k] - xs0[k]) + pad) / res + 2) * ((abs(ys1[k] - ys0[k]) + pad) / res + 2)

    while start < total:
        xlo, xhi = min(xs0[start], xs1[start]), max(xs0[start], xs1[start])
        ylo, yhi = min(ys0[start], ys1[start]), max(ys0[start], ys1[start])
        n = 1
        own_sum = own(start)
        while start + n < total and n < CHUNK_SEGMENTS:
            k = start + n
            nxlo, nxhi = min(xlo, xs0[k], xs1[k]), max(xhi, xs0[k], xs1[k])
            nylo, nyhi = min(ylo, ys0[k], ys1[k]), max(yhi, ys0[k], ys1[k])
            cells = ((nxhi - nxlo + pad) / res + 2) * ((nyhi - nylo + pad) / res + 2)
            total_cells = (n + 1) * cells
            if total_cells > CHUNK_CELLS or total_cells > CHUNK_WASTE * (own_sum + own(k)):
                break
            xlo, xhi, ylo, yhi = nxlo, nxhi, nylo, nyhi
            own_sum += own(k)
            n += 1
        out.append((start, start + n))
        start += n
    return out


def flat_groups_ready(P0, P1):
    """Sépare les segments d'une fraise plate : ``(H0, H1, R0, R1)`` avec les horizontaux (et les verticaux,
    ramenés à un point à leur Z le plus bas : même disque, même hauteur que dans ``_bottom``) prêts pour le
    remplissage par colonnes, et le reste (pentes) pour les fenêtres communes."""
    np = _np()
    horizontal = P0[:, 2] == P1[:, 2]
    vertical = (P0[:, 0] == P1[:, 0]) & (P0[:, 1] == P1[:, 1]) & ~horizontal
    H0 = P0[horizontal | vertical].copy()
    H1 = P1[horizontal | vertical].copy()
    v = vertical[horizontal | vertical]
    if v.any():
        zmin = np.minimum(H0[v, 2], H1[v, 2])
        H0[v, 2] = zmin
        H1[v] = H0[v]
    rest = ~(horizontal | vertical)
    return H0, H1, P0[rest], P1[rest]


#: pas des clés XY de ``drop_dominated`` (mm) : mêmes cordes d'un tour d'hélice à l'autre, à l'arrondi du calcul près
DOMINATED_KEY_MM = 1e-9


def drop_dominated(P0, P1):
    """Retire les segments inclinés qu'un segment horizontal du même lot, aux mêmes extrémités XY (dans un sens ou
    l'autre) et pas plus haut que leur point bas, couvre déjà : en chaque point, la fraise du segment incliné est
    au-dessus de celle du segment horizontal, elle n'enlève rien de plus (minimum), quel que soit le profil. Ce
    sont les rampes des hélices, dont les demi-tours plats du fond repassent sur les mêmes cordes : 120 000 des
    143 000 segments d'une ébauche sur brut du dôme, l'essentiel du temps de son contrôle matière."""
    np = _np()
    if len(P0) < 2:
        return P0, P1
    horizontal = P0[:, 2] == P1[:, 2]
    moves = (P0[:, 0] != P1[:, 0]) | (P0[:, 1] != P1[:, 1])
    flat = horizontal & moves
    slope = ~horizontal & moves
    if not flat.any() or not slope.any():
        return P0, P1
    sel = np.nonzero(flat | slope)[0]
    a = np.rint(P0[sel, :2] / DOMINATED_KEY_MM).astype(np.int64)
    b = np.rint(P1[sel, :2] / DOMINATED_KEY_MM).astype(np.int64)
    swap = (a[:, 0] > b[:, 0]) | ((a[:, 0] == b[:, 0]) & (a[:, 1] > b[:, 1]))
    lo = np.where(swap[:, None], b, a)
    hi = np.where(swap[:, None], a, b)
    _keys, group = np.unique(np.hstack([lo, hi]), axis=0, return_inverse=True)
    group = group.reshape(-1)
    is_flat = flat[sel]
    lowest = np.full(len(_keys), np.inf)
    np.minimum.at(lowest, group[is_flat], P0[sel[is_flat], 2])
    low = np.minimum(P0[sel, 2], P1[sel, 2])
    covered = ~is_flat & (lowest[group] <= low)
    if not covered.any():
        return P0, P1
    keep = np.ones(len(P0), dtype=bool)
    keep[sel[covered]] = False
    return P0[keep], P1[keep]


def split_segments(P0, P1, tool):
    """Profil sans formule exacte sur une pente (torique) : découpe des segments inclinés en morceaux courts et peu
    inclinés ; fraise plate, boule et conique (minimum exact sur tout le segment, ``_slope_bottom``) : inchangés."""
    np = _np()
    if tool.kind in ("flat", "ball", "cone") or not len(P0):
        return P0, P1
    length = np.hypot(P1[:, 0] - P0[:, 0], P1[:, 1] - P0[:, 1])
    dz = np.abs(P1[:, 2] - P0[:, 2])
    needs = (length > 1e-9) & ((length > _SLOPE_STEP_MM) & (dz > 1e-9) | (dz > _SLOPE_DZ_MM))
    if not needs.any():
        return P0, P1
    outs0, outs1 = [], []
    for k in range(len(P0)):
        if not needs[k]:
            outs0.append(P0[k])
            outs1.append(P1[k])
            continue
        n = int(math.ceil(max(length[k] / _SLOPE_STEP_MM, dz[k] / _SLOPE_DZ_MM)))
        steps = np.arange(n + 1)[:, None] / n
        pts = P0[k][None, :] + (P1[k] - P0[k])[None, :] * steps
        outs0.extend(pts[:-1])
        outs1.extend(pts[1:])
    return np.array(outs0, dtype=float), np.array(outs1, dtype=float)


def material_excess(zmap, p0, p1, radius, offset):
    """Plus grand dépassement de matière au-dessus de ``pointe + offset`` dans ``radius`` le long du segment.

    La pointe est prise au plus bas de la plage où le disque de rayon ``radius`` couvre la colonne (dessous d'un
    cylindre balayé, ``_bottom`` d'une fraise plate) : au point le plus proche, une queue ou un porte-outil le
    long d'une rampe touchait la matière plus bas sur la rampe sans que le contrôle le voie.

    Retourne ``(dépassement, (x, y, z_pointe))`` ; dépassement <= 0 : pas de contact."""
    np = _np()
    P0, P1 = np.array([p0], dtype=float), np.array([p1], dtype=float)
    res = zmap._bottom(P0, P1, ToolProfile("flat", 2.0 * radius))
    if res is None:
        return 0.0, None
    i0, i1, j0, j1, z_low, _vertical = res
    excess = np.where(np.isfinite(z_low[0]), zmap.top[i0:i1, j0:j1] - (z_low[0] + offset), -np.inf)
    k = int(np.argmax(excess))
    worst = float(excess.flat[k])
    if not np.isfinite(worst) or worst <= 0:
        return worst if np.isfinite(worst) else 0.0, None
    i, j = np.unravel_index(k, excess.shape)
    x, y = float(zmap.xs[i0 + i]), float(zmap.ys[j0 + j])
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    L2 = dx * dx + dy * dy
    tk = 0.0 if L2 < 1e-18 else min(max(((x - p0[0]) * dx + (y - p0[1]) * dy) / L2, 0.0), 1.0)
    return worst, (p0[0] + tk * dx, p0[1] + tk * dy, float(z_low[0][i, j]))


# -- collisions ---------------------------------------------------------------------------------------


class Envelope(object):
    """Volume de révolution de l'assemblage, par tronçons au-dessus de la pointe : ``(z_bas, z_haut, rayon, rôle)``.

    Rôles : ``cutter`` (partie taillée, longueur de coupe), ``shank`` (outil non taillé jusqu'à la
    sortie), ``holder`` (porte-outil au-dessus de la sortie). Tronçons coniques : rayon maximal
    (prudent : peut signaler un contact qui n'existe pas, jamais l'inverse).
    """

    def __init__(self, parts, has_holder):
        self.parts = parts
        self.has_holder = has_holder

    @classmethod
    def from_assembly(cls, asm, tool, holder):
        parts = []
        z = 0.0
        flute = tool.geometry.flute_length
        stickout = asm.stickout
        for seg in tool.silhouette():
            lo, hi = z, min(z + seg.length, stickout)
            if hi <= lo:
                break
            r = max(seg.lower_diameter, seg.upper_diameter) / 2.0
            if hi <= flute + 1e-9:
                parts.append((lo, hi, r, "cutter"))
            elif lo >= flute - 1e-9:
                parts.append((lo, hi, r, "shank"))
            else:
                parts.append((lo, flute, r, "cutter"))
                parts.append((flute, hi, r, "shank"))
            z = hi
        if z < stickout - 1e-6:  # queue au-delà de la silhouette connue
            parts.append((z, stickout, tool.geometry.shank_diameter / 2.0, "shank"))
        if holder is not None:
            z = stickout
            for seg in holder.segments:
                parts.append((z, z + seg.length, max(seg.lower_diameter, seg.upper_diameter) / 2.0, "holder"))
                z += seg.length
        return cls(parts, holder is not None)


def material_excess_many(zmap, P0, P1, radius, offset):
    """``material_excess`` vectorisé : plus grand dépassement par segment (tableau ``(n,)``), sur l'état courant
    de la carte. Les positions ne sont pas retournées : sert de pré-contrôle d'un paquet (aucun dépassement =
    aucun événement, car la matière ne fait que baisser)."""
    np = _np()
    res = zmap._bottom(P0, P1, ToolProfile("flat", 2.0 * radius))
    if res is None:
        return np.zeros(len(P0))
    i0, i1, j0, j1, z_low, _vertical = res
    excess = np.where(np.isfinite(z_low), zmap.top[i0:i1, j0:j1][None, :, :] - (z_low + offset), -np.inf)
    worst = excess.max(axis=(1, 2))
    return np.where(np.isfinite(worst), worst, 0.0)


def _segment_rect_distance(ax, ay, bx, by, x0, y0, x1, y1):
    """Plus courte distance entre le segment 2D ``a``-``b`` et le rectangle ``[x0, x1] x [y0, y1]`` (plein) :
    ``(distance, t)``, ``t`` = paramètre sur le segment du point le plus proche (entrée dans le rectangle s'il
    le traverse)."""
    dx, dy = bx - ax, by - ay
    # traversée (Liang-Barsky) : distance nulle dès l'entrée
    lo, hi = 0.0, 1.0
    for p, q in ((-dx, ax - x0), (dx, x1 - ax), (-dy, ay - y0), (dy, y1 - ay)):
        if p == 0.0:
            if q < 0.0:
                lo, hi = 1.0, 0.0
                break
        else:
            r = q / p
            if p < 0.0:
                lo = max(lo, r)
            else:
                hi = min(hi, r)
    if lo <= hi:
        return 0.0, lo

    def to_rect(x, y):
        return math.hypot(max(x0 - x, 0.0, x - x1), max(y0 - y, 0.0, y - y1))

    best = min((to_rect(ax, ay), 0.0), (to_rect(bx, by), 1.0))
    L2 = dx * dx + dy * dy
    if L2 > 0.0:
        for cx, cy in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            t = min(max(((cx - ax) * dx + (cy - ay) * dy) / L2, 0.0), 1.0)
            d = math.hypot(ax + t * dx - cx, ay + t * dy - cy)
            if d < best[0]:
                best = (d, t)
    return best


def clamp_contacts(p0, p1, envelope, boxes):
    """Contacts entre l'assemblage (toutes ses parties) et des brides (``FreeCAD.BoundBox``) le long du segment,
    calculés exactement : pour chaque tronçon (cylindre au-dessus de la pointe), plage du segment où il est à
    la hauteur de la bride, puis plus courte distance de cette portion à la bride vue de dessus. Avant (jour 3),
    le segment était échantillonné tous les 1 mm : coin d'une bride ou rampe qui sort de sa hauteur manqués.

    Retourne une liste ``(bride, rôle, pénétration, (x, y, z_pointe))`` : par bride, le tronçon qui la touche le
    premier le long du mouvement (à égalité, le plus bas), sa plus grande pénétration et où."""
    dz = p1[2] - p0[2]

    def dist(t, bb):
        x, y = p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t
        return math.hypot(max(bb.XMin - x, 0.0, x - bb.XMax), max(bb.YMin - y, 0.0, y - bb.YMax))

    rmax = max(r for _lo, _hi, r, _role in envelope.parts)
    xlo, xhi = min(p0[0], p1[0]) - rmax, max(p0[0], p1[0]) + rmax
    ylo, yhi = min(p0[1], p1[1]) - rmax, max(p0[1], p1[1]) + rmax
    zlo = min(p0[2], p1[2]) + min(lo for lo, _hi, _r, _role in envelope.parts)
    out = []
    for name, bb in boxes:
        if xhi <= bb.XMin or xlo >= bb.XMax or yhi <= bb.YMin or ylo >= bb.YMax or zlo >= bb.ZMax - 1e-6:
            continue  # loin de la bride ou au-dessus
        first = None  # (t du premier contact, sortie)
        for lo, hi, r, role in envelope.parts:
            # z(t) + lo < ZMax et z(t) + hi > ZMin (marges de 1e-6 comme avant)
            t0, t1 = 0.0, 1.0
            top, bottom = bb.ZMax - 1e-6 - lo - p0[2], bb.ZMin + 1e-6 - hi - p0[2]
            if dz == 0.0:
                if not (0.0 < top and 0.0 > bottom):
                    continue
            elif dz > 0.0:
                t1, t0 = min(t1, top / dz), max(t0, bottom / dz)
            else:
                t0, t1 = max(t0, top / dz), min(t1, bottom / dz)
            if t0 > t1:
                continue
            ax, ay = p0[0] + (p1[0] - p0[0]) * t0, p0[1] + (p1[1] - p0[1]) * t0
            bx, by = p0[0] + (p1[0] - p0[0]) * t1, p0[1] + (p1[1] - p0[1]) * t1
            d, u = _segment_rect_distance(ax, ay, bx, by, bb.XMin, bb.YMin, bb.XMax, bb.YMax)
            if d >= r - 1e-6:
                continue
            t = t0 + (t1 - t0) * u
            # premier contact : la distance (convexe) décroît de t0 à t ; bissection sur cette portion
            a, b = t0, t
            if dist(a, bb) >= r - 1e-6:
                for _k in range(50):
                    m = 0.5 * (a + b)
                    if dist(m, bb) < r - 1e-6:
                        b = m
                    else:
                        a = m
                a = b
            if first is None or a < first[0] - 1e-12:
                first = (a, (name, role, r - d, tuple(p0[c] + (p1[c] - p0[c]) * t for c in range(3))))
        if first is not None:
            out.append(first[1])
    return out


# -- dogbones -----------------------------------------------------------------------------------------


def bone_moves(segments, radius):
    """Os des dogbones (``DogboneII`` de FreeCAD) dans des segments ``(rapid, p0, p1, index)`` : aller-retour
    horizontal en coupe, du coin jusqu'à la pointe de l'os et retour, d'au plus un diamètre. Retourne
    ``[((x, y) du coin, (x, y) de la pointe)]``."""
    out = []
    limit = 2.0 * radius + 0.01
    for (r0, a0, b0, _i0), (r1, a1, b1, _i1) in zip(segments, segments[1:]):
        if r0 or r1 or a0[2] != b0[2] or a1[2] != b1[2] or a0[2] != a1[2]:
            continue
        if math.dist(b0, a1) > 1e-6 or math.dist(b1, a0) > 1e-6:
            continue
        if 1e-6 < math.dist(a0, b0) <= limit:
            out.append(((a0[0], a0[1]), (b0[0], b0[1])))
    return out


def bone_mask(zmap, bones):
    """Colonnes balayées par la fraise le long des os ``[((x0, y0), (x1, y1), rayon)]`` (rayon + une maille)."""
    np = _np()
    mask = np.zeros((zmap.nx, zmap.ny), dtype=bool)
    for (x0, y0), (x1, y1), r in bones:
        rr = r + zmap.res
        win = zmap._window(min(x0, x1) - rr, max(x0, x1) + rr, min(y0, y1) - rr, max(y0, y1) + rr)
        if win is None:
            continue
        i0, i1, j0, j1, (X, Y) = win
        dx, dy = x1 - x0, y1 - y0
        L2 = dx * dx + dy * dy
        t = np.clip(((X - x0) * dx + (Y - y0) * dy) / L2, 0.0, 1.0) if L2 > 0 else 0.0
        mask[i0:i1, j0:j1] |= np.hypot(X - (x0 + t * dx), Y - (y0 + t * dy)) <= rr
    return mask


# -- parcours -----------------------------------------------------------------------------------------


def path_segments(commands, start=None, with_index=False):
    """``(rapid, p0, p1)`` en coordonnées machine depuis des commandes Path (arcs G17 découpés).

    ``start`` : position avant le premier mouvement ; inconnue (None) -> le premier mouvement fixe
    seulement la position (aucun balayage depuis une origine supposée)."""
    pos = list(start) if start is not None else None
    out = []
    for index, c in enumerate(commands, 1):
        name = c.Name.upper()
        p = c.Parameters
        if name not in ("G0", "G00", "G1", "G01", "G2", "G02", "G3", "G03"):
            continue
        if pos is None:
            pos = [p.get("X", 0.0), p.get("Y", 0.0), p.get("Z", 0.0)]
            continue
        end = [p.get("X", pos[0]), p.get("Y", pos[1]), p.get("Z", pos[2])]
        if name in ("G2", "G02", "G3", "G03"):
            cx, cy = pos[0] + p.get("I", 0.0), pos[1] + p.get("J", 0.0)
            a0 = math.atan2(pos[1] - cy, pos[0] - cx)
            a1 = math.atan2(end[1] - cy, end[0] - cx)
            radius = math.hypot(pos[0] - cx, pos[1] - cy)
            cw = name in ("G2", "G02")
            sweep = a1 - a0
            if cw and sweep >= -1e-12:
                sweep -= 2 * math.pi
            elif not cw and sweep <= 1e-12:
                sweep += 2 * math.pi
            n = max(2, int(math.ceil(abs(sweep) * radius / _ARC_STEP_MM)))
            prev = list(pos)
            for k in range(1, n + 1):
                a = a0 + sweep * k / n
                q = [cx + radius * math.cos(a), cy + radius * math.sin(a), pos[2] + (end[2] - pos[2]) * k / n]
                out.append((False, prev, q, index) if with_index else (False, prev, q))
                prev = q
        else:
            seg = (name in ("G0", "G00"), list(pos), end)
            out.append(seg + (index,) if with_index else seg)
        pos = end
    return out, pos


# -- dessus de la pièce ---------------------------------------------------------------------------------


#: tolérance latérale du contrôle d'entaille au droit des parois verticales (mm)
WALL_TOLERANCE = 0.05
#: flèche de la triangulation de la pièce (mm) : les facettes passent jusqu'à cette distance au-dessus d'une
#: surface concave (fausses entailles) ou au-dessous d'une convexe (entailles manquées) ; à 0,05 mm, 0,045 mm
#: d'écart sur un bol, plus que la tolérance d'entaille (0,02 mm)
MODEL_DEFLECTION = 0.01


#: triangles rastérisés d'un coup (tableaux de quelques Mo)
_RASTER_TRIANGLES = 20000


def _ragged(counts):
    """``(propriétaire, rang)`` de chaque élément d'une liste à plat de ``counts[k]`` éléments par propriétaire."""
    np = _np()
    owner = np.repeat(np.arange(len(counts)), counts)
    start = np.cumsum(counts) - counts
    return owner, np.arange(int(counts.sum())) - start[owner]


def _raster_max(zmap, a, b, c, det, ox, oy, flat):
    """Hauteur des triangles ``(a, b, c)`` (non verticaux, ``det`` : double aire signée en XY) aux centres des
    colonnes décalés de ``(ox, oy)``, gardée au maximum dans ``flat`` (``zmap.top`` à plat).

    Pour chaque colonne de cellules de la fenêtre d'un triangle, les coordonnées barycentriques sont linéaires
    en Y : l'intervalle de Y où elles sont toutes >= -1e-9 donne les cellules à évaluer (une de marge de chaque
    côté), puis le test et la hauteur (linéaire en Y aussi) cellule par cellule. Travail proportionnel à la
    surface des triangles et non à leur boîte (les triangles longs des faces planes coûtaient des milliers de
    cellules chacun)."""
    np = _np()
    eps = -1e-9
    xmin = np.minimum(np.minimum(a[:, 0], b[:, 0]), c[:, 0])
    xmax = np.maximum(np.maximum(a[:, 0], b[:, 0]), c[:, 0])
    ymin = np.minimum(np.minimum(a[:, 1], b[:, 1]), c[:, 1])
    ymax = np.maximum(np.maximum(a[:, 1], b[:, 1]), c[:, 1])
    # colonne (i, j) décalée de (ox, oy) : même fenêtre que ``_window`` sur le triangle décalé de -o
    i0 = np.clip(np.floor((xmin - ox - zmap.x0) / zmap.res).astype(int), 0, zmap.nx)
    i1 = np.clip(np.ceil((xmax - ox - zmap.x0) / zmap.res).astype(int) + 1, 0, zmap.nx)
    j0 = np.clip(np.floor((ymin - oy - zmap.y0) / zmap.res).astype(int), 0, zmap.ny)
    j1 = np.clip(np.ceil((ymax - oy - zmap.y0) / zmap.res).astype(int) + 1, 0, zmap.ny)
    t, r = _ragged(np.where(j1 > j0, np.maximum(i1 - i0, 0), 0))  # (triangle, colonne)
    col = i0[t] + r
    X = zmap.xs[col] + ox
    at, bt, ct, dt = a[t], b[t], c[t], det[t]
    # l1 = A1 Y + B1, l2 = A2 Y + B2, l3 = 1 - l1 - l2
    A1 = (ct[:, 0] - bt[:, 0]) / dt
    B1 = ((bt[:, 1] - ct[:, 1]) * (X - ct[:, 0]) - (ct[:, 0] - bt[:, 0]) * ct[:, 1]) / dt
    A2 = (at[:, 0] - ct[:, 0]) / dt
    B2 = ((ct[:, 1] - at[:, 1]) * (X - ct[:, 0]) - (at[:, 0] - ct[:, 0]) * ct[:, 1]) / dt
    lo = np.full(len(t), -np.inf)
    hi = np.full(len(t), np.inf)
    with np.errstate(divide="ignore", invalid="ignore"):
        for A, B in ((A1, B1), (A2, B2), (-A1 - A2, 1.0 - B1 - B2)):
            y = (eps - B) / A
            lo = np.where(A > 0, np.maximum(lo, y), lo)
            hi = np.where(A < 0, np.minimum(hi, y), hi)
            lo = np.where((A == 0) & (B < eps), np.inf, lo)
    jl = np.maximum(np.floor(np.clip((lo - oy - zmap.y0) / zmap.res - 0.5, -1, zmap.ny + 1)).astype(int), j0[t])
    jh = np.minimum(np.ceil(np.clip((hi - oy - zmap.y0) / zmap.res - 0.5, -2, zmap.ny + 1)).astype(int), j1[t] - 1)
    A3, B3 = -A1 - A2, 1.0 - B1 - B2
    Az = A1 * at[:, 2] + A2 * bt[:, 2] + A3 * ct[:, 2]  # hauteur sur la colonne : Az Y + Bz
    Bz = B1 * at[:, 2] + B2 * bt[:, 2] + B3 * ct[:, 2]
    counts = np.maximum(jh - jl + 1, 0)
    ends = np.cumsum(counts)
    start = 0
    while start < len(counts):  # paquets d'au plus CHUNK_CELLS cellules (grands triangles des faces planes)
        stop = max(int(np.searchsorted(ends, (ends[start - 1] if start else 0) + CHUNK_CELLS, "right")), start + 1)
        p, q = _ragged(counts[start:stop])  # (triangle-colonne, cellule)
        p += start
        jj = jl[p] + q
        Yc = zmap.ys[jj] + oy
        inside = (A1[p] * Yc + B1[p] >= eps) & (A2[p] * Yc + B2[p] >= eps) & (A3[p] * Yc + B3[p] >= eps)
        if inside.any():
            p, Yc = p[inside], Yc[inside]
            np.maximum.at(flat, col[p] * zmap.ny + jj[inside], Az[p] * Yc + Bz[p])
        start = stop


#: [N4] dernières triangulations des pièces : (forme, déflexion, points, triangles). Le contrôle matière triangule
#: la même pièce deux fois (``model_heights``, puis ``refine_gouges``) : un appel C++ d'un tenant chacun, 0,6-0,8 s
#: d'interface figée sur un dessin de 186 contours ; la seconde est reprise de la première.
_TESSELLATIONS = []
_TESSELLATIONS_MAX = 8  # bornée (une pièce de plusieurs corps : un par corps ; pas de croissance en longue session)


def _tessellation(shape, deflection):
    """``(points (n, 3), triangles (m, 3))`` de ``shape`` triangulée à ``deflection`` sur une copie sans
    triangulation (OCC garde la plus fine demandée : une finition 3D à 0,0025 mm en laisse une dix fois plus dense) ;
    mémorisée pour la même forme (``isSame``) et la même déflexion. Tableaux en lecture seule."""
    np = _np()
    for i, (known, defl, pts, tri) in enumerate(_TESSELLATIONS):
        if defl == deflection:
            try:
                same = known.isSame(shape)
            except Exception:
                same = False
            if same:
                _TESSELLATIONS.append(_TESSELLATIONS.pop(i))
                return pts, tri
    source = _mesh_source(shape)
    if source is not None:
        pts, tri = source
    else:
        try:
            fresh = shape.copy(True, False)
        except TypeError:
            fresh = shape
        points, triangles = fresh.tessellate(deflection)
        pts = np.array([[v.x, v.y, v.z] for v in points]) if points else np.zeros((0, 3))
        tri = np.asarray(triangles, dtype=int) if triangles else np.zeros((0, 3), dtype=int)
    pts.setflags(write=False)
    tri.setflags(write=False)
    _TESSELLATIONS.append((shape, deflection, pts, tri))
    del _TESSELLATIONS[:-_TESSELLATIONS_MAX]
    return pts, tri


_FACE_COUNT_MEMO = {}


def _face_count(doc, obj, shape):
    """[N6 FZ3] ``shape.countElement("Face")`` gardé pour la même forme (``isSame``, forme gardée comme
    ``wrap.shape_bound_box``) : 0,3-0,5 s d'interface figée par appel pour la carpe koï (1,15 M faces), deux fois
    par calcul 4 axes (pièce et empreinte)."""
    key = (getattr(doc, "Uid", doc.Name), obj.Name)
    held = _FACE_COUNT_MEMO.get(key)
    if held is not None and held[0].isSame(shape):
        return held[1]
    n = shape.countElement("Face")
    if len(_FACE_COUNT_MEMO) >= 64:
        _FACE_COUNT_MEMO.clear()
    _FACE_COUNT_MEMO[key] = (shape, n)
    return n


def _mesh_source(shape):
    """Triangles ``(points, triangles)`` du maillage d'origine quand ``shape`` est une surface 3D issue d'un maillage
    (``importers.mesh_to_surface`` : une face plane par facette), ou la forme d'un clone ou d'une copie retournée de
    celle-ci (mêmes faces, autre placement) ; None sinon. Ce sont ses triangles : la copie et la triangulation par
    OpenCascade des 578 000 faces de la figurine prenaient 80 s par calcul (0,4 s ainsi). Le maillage doit encore
    correspondre à la surface (même nombre de faces, première facette sur la première face), sinon None."""
    np = _np()
    from . import importers

    try:
        docs = list(FreeCAD.listDocuments().values())
    except Exception:
        return None
    for doc in docs:
        for obj in doc.Objects:
            if not obj.Name.endswith("_surface") or not importers.is_mesh_surface(obj):
                continue
            mesh = doc.getObject(obj.Name[:-len("_surface")])
            src = getattr(obj, "Shape", None)
            if mesh is None or not hasattr(mesh, "Mesh") or src is None:
                continue
            try:
                if not src.isPartner(shape):
                    continue
                kernel = mesh.Mesh
                signature = (kernel.CountPoints, kernel.CountFacets, repr(kernel.BoundBox))
                known = _mesh_source_known(src, signature)
                if known is not None:
                    raw, tri = known
                else:
                    # [N6 FZ3] sommets et triangles lus par le PLY binaire (``mesh_arrays``) : ``Topology`` et ses
                    # listes Python figeaient l'interface ~1 s par appel pour la carpe koï, deux fois par calcul (C007)
                    from .modelplace import mesh_arrays

                    raw, tri = mesh_arrays(kernel)
                    if not len(tri) or len(tri) != _face_count(doc, obj, shape):
                        return None
                m = shape.Placement.multiply(src.Placement.inverse()).toMatrix()
                R = np.array([[m.A11, m.A12, m.A13], [m.A21, m.A22, m.A23], [m.A31, m.A32, m.A33]])
                pts = raw @ R.T + np.array([m.A14, m.A24, m.A34])
            except Exception:
                return None
            if known is not None:
                # déjà contrôlés sur cette surface (mêmes faces, même placement) et ce maillage : contrôle identique
                return pts, tri
            # première face de chaque morceau de la surface (``importers.MESH_SURFACE_CHUNK`` facettes) et dernière
            # face : mêmes sommets que les facettes correspondantes du maillage, sinon maillage déplacé ou modifié
            # depuis (ou autre découpage) : triangulation de la surface
            try:
                parts = shape.childShapes()
                if all(part.ShapeType == "Face" for part in parts):
                    parts = [shape]  # un seul morceau : ``Part.Compound`` en a gardé les faces
                probes = [(k * importers.MESH_SURFACE_CHUNK, part.getElement("Face1")) for k, part in enumerate(parts)]
                last = parts[-1].countElement("Face")
                probes.append((len(tri) - 1, parts[-1].getElement("Face%d" % last)))
            except Exception:
                return None
            for index, face in probes:
                corners = np.array([[v.X, v.Y, v.Z] for v in face.Vertexes])
                if (index >= len(tri) or len(corners) != 3
                        or max(np.abs(pts[tri[index]] - p).max(axis=1).min() for p in corners) > 1e-6):
                    return None
            raw.setflags(write=False)
            tri.setflags(write=False)
            _MESH_SOURCES.append((src, signature, raw, tri))
            del _MESH_SOURCES[:-_MESH_SOURCES_MAX]
            return pts, tri
    return None


#: triangles lus et contrôlés par ``_mesh_source`` : ``[(forme de la surface, signature du maillage, points dans le
#: repère du maillage, triangles)]``. Relire les 577 600 sommets de la carpe prenait 1 à 3 s, à chaque calcul et à
#: chaque empreinte d'opération 4 axes (``rotary._model_fingerprint``) : pauses de l'interface. La forme gardée ici
#: reste vivante (son TShape ne peut pas être réutilisé par une autre) : même forme (``isSame``) = mêmes faces au
#: même placement ; une surface remplacée (relief modifié) ou un maillage changé (nombre de points ou de facettes,
#: boîte) ne correspond plus et se relit.
_MESH_SOURCES = []
_MESH_SOURCES_MAX = 2


def _mesh_source_known(src, signature):
    for i, (held, sig, raw, tri) in enumerate(_MESH_SOURCES):
        try:
            same = sig == signature and held.isSame(src)
        except Exception:
            same = False
        if same:
            _MESH_SOURCES.append(_MESH_SOURCES.pop(i))
            return raw, tri
    return None


def _raster_gpu(zmap, a, b, c, det, offsets, hs):
    """``_raster_max`` de tous les triangles pour chaque décalage de ``offsets`` par la carte graphique
    (``gpu.heightmap``, tâche ``zraster`` : mêmes formules, maximum atomique) ; True si ``hs`` est à jour, False
    (rien n'est modifié) : calcul CPU."""
    np = _np()
    from ..gpu import runner

    res = zmap.res
    xspan = np.maximum(np.maximum(a[:, 0], b[:, 0]), c[:, 0]) - np.minimum(np.minimum(a[:, 0], b[:, 0]), c[:, 0])
    yspan = np.maximum(np.maximum(a[:, 1], b[:, 1]), c[:, 1]) - np.minimum(np.minimum(a[:, 1], b[:, 1]), c[:, 1])
    work = float(((xspan / res + 2) * (yspan / res + 2)).sum()) * len(offsets)
    if not runner.heightmap_wanted(work):
        return False
    out = runner.heightmap_task({"task": np.array("zraster"), "h": np.stack(hs), "tri": np.hstack([a, b, c]),
                                 "det": det, "xs": zmap.xs, "ys": zmap.ys,
                                 "grid": np.array([zmap.x0, zmap.y0, zmap.res]),
                                 "offsets": np.array(offsets, dtype=float).reshape(-1, 2)})
    if out is None or out.shape != (len(hs),) + hs[0].shape:
        return False
    for h, o in zip(hs, out):
        h[...] = o
    return True


def model_heights(zmap, shapes, deflection=MODEL_DEFLECTION, lateral=0.0):
    """Hauteur du dessus des pièces au centre de chaque colonne (-inf hors pièce).

    ``lateral`` > 0 : retourne ``(hauteurs au centre, hauteurs basses)``, les basses étant la plus basse des
    hauteurs au centre et à ``lateral`` mm de lui (4 directions ; -inf si l'un de ces points est hors pièce). Sert au contrôle d'entaille : une colonne
    dont le centre tombe pile sur une paroi verticale (grille alignée sur les cotes de la pièce) prendrait
    le haut de la paroi alors que la fraise passe tangente à côté.

    Triangles rastérisés par colonnes (``_raster_max``)."""
    np = _np()
    offsets = [(0.0, 0.0)]
    if lateral > 0:
        offsets += [(lateral, 0.0), (-lateral, 0.0), (0.0, lateral), (0.0, -lateral)]
    hs = [np.full((zmap.nx, zmap.ny), -np.inf) for _o in offsets]
    for shape in shapes:
        # copie sans triangulation : OCC garde la triangulation la plus fine demandée (une finition 3D à
        # 0,0025 mm en laisse une dix fois plus dense, 8 s de rastérisation au lieu de 1,5)
        pts, tri = _tessellation(shape, deflection)
        if not len(tri):
            continue
        a, b, c = pts[tri[:, 0]], pts[tri[:, 1]], pts[tri[:, 2]]
        det = (b[:, 1] - c[:, 1]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 1] - c[:, 1])
        keep = np.abs(det) >= 1e-12  # faces verticales vues de dessus
        a, b, c, det = a[keep], b[keep], c[keep], det[keep]
        if not len(det):
            continue
        if _raster_gpu(zmap, a, b, c, det, offsets, hs):  # carte graphique : mêmes hauteurs au bit près
            continue
        for (ox, oy), h in zip(offsets, hs):
            for s0 in range(0, len(det), _RASTER_TRIANGLES):
                k = slice(s0, s0 + _RASTER_TRIANGLES)
                _raster_max(zmap, a[k], b[k], c[k], det[k], ox, oy, h.reshape(-1))
    if len(hs) == 1:
        return hs[0]
    low = hs[0].copy()
    for h in hs[1:]:
        # hors pièce à ``lateral`` mm (-inf) : colonne sur le bord de la silhouette, pas contrôlée non plus
        # (une colonne pile sur le bord d'un surplomb comptait toute sa hauteur comme entaillée)
        low = np.minimum(low, h)
    return hs[0], low


def surface_mesh(zmap, mask=None, lift=0.0):
    """Maillage du dessus du brut simulé (cellules de ``mask`` seulement si donné) : ``Mesh.Mesh``."""
    import Mesh

    np = _np()
    if mask is None:  # surface continue par les centres des colonnes : l'éclairage montre le relief
        X, Y = np.meshgrid(zmap.xs, zmap.ys, indexing="ij")
        P = np.stack([X, Y, zmap.top + lift], axis=2)
        a, b = P[:-1, :-1].reshape(-1, 3), P[1:, :-1].reshape(-1, 3)
        c, d = P[1:, 1:].reshape(-1, 3), P[:-1, 1:].reshape(-1, 3)
        tri = np.concatenate([np.stack([a, b, c], axis=1), np.stack([a, c, d], axis=1)]).reshape(-1, 3)
        return Mesh.Mesh([tuple(q) for q in tri.tolist()])
    keep = mask
    i, j = np.nonzero(keep)
    if not len(i):
        return Mesh.Mesh()
    x0 = zmap.x0 + i * zmap.res
    y0 = zmap.y0 + j * zmap.res
    x1, y1 = x0 + zmap.res, y0 + zmap.res
    z = zmap.top[i, j] + lift
    a = np.stack([x0, y0, z], axis=1)
    b = np.stack([x1, y0, z], axis=1)
    c = np.stack([x1, y1, z], axis=1)
    d = np.stack([x0, y1, z], axis=1)
    tri = np.concatenate([np.stack([a, b, c], axis=1), np.stack([a, c, d], axis=1)]).reshape(-1, 3)
    return Mesh.Mesh([tuple(p) for p in tri.tolist()])


_DISPLAY_WORKER = """
import os, sys, types
bindir = os.path.dirname(sys.executable)
for d in (bindir, os.path.join(os.path.dirname(bindir), "lib")):
    if os.path.isdir(d):
        sys.path.insert(0, d)
        os.add_dll_directory(d)
sys.path.insert(0, sys.argv[1])
import numpy as np
import FreeCAD, Mesh
from cam2027.project import sim
tmp = sys.argv[2]
zmap = types.SimpleNamespace(**{k: np.load(os.path.join(tmp, k + ".npy")) for k in ("xs", "ys", "top")})
mesh = sim.surface_mesh(zmap)
if mesh.CountFacets > int(sys.argv[3]):
    mesh.decimate(float(sys.argv[4]), float(sys.argv[5]))
mesh.write(os.path.join(tmp, "part.bms"))
os.replace(os.path.join(tmp, "part.bms"), os.path.join(tmp, "out.bms"))
"""


def display_mesh(zmap, max_facets, tolerance=0.01, reduction=0.9, in_process=None):
    """Maillage d'affichage du brut simulé : ``surface_mesh(zmap)``, simplifié par ``decimate(tolerance,
    reduction)`` de FreeCAD au-delà de ``max_facets`` triangles. Quand l'interface tourne, calculé dans un
    processus ``bin/python.exe`` (deux appels C++ : 0,6 s puis 2,3 s pour le plateau, interface figée
    sinon) : même code, carte échangée en ``.npy`` et maillage en ``.bms`` natif (exacts)."""
    import os
    import shutil
    import subprocess
    import tempfile
    import time

    import Mesh

    np = _np()
    exe = os.path.join(FreeCAD.getHomePath(), "bin", "python.exe")
    if in_process is None:
        in_process = not FreeCAD.GuiUp
    if in_process or not os.path.isfile(exe):
        mesh = surface_mesh(zmap)
        if mesh.CountFacets > max_facets:
            try:
                mesh.decimate(tolerance, reduction)
            except Exception:
                pass
        return mesh
    from .operations import keep_gui_alive

    tmp = tempfile.mkdtemp(prefix="cam2027-mesh-")
    proc = None
    try:
        for k in ("xs", "ys", "top"):
            np.save(os.path.join(tmp, k + ".npy"), getattr(zmap, k))
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from . import workers

        proc = workers.start([exe, "-c", _DISPLAY_WORKER, root, tmp, str(int(max_facets)), repr(tolerance),
                              repr(reduction)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while proc.poll() is None:
            keep_gui_alive()
            time.sleep(0.02)
        out = os.path.join(tmp, "out.bms")
        if proc.returncode != 0 or not os.path.isfile(out):
            return display_mesh(zmap, max_facets, tolerance, reduction, in_process=True)
        return Mesh.Mesh(out)
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()  # « Arrêter le calcul »
        shutil.rmtree(tmp, ignore_errors=True)


#: portée de la recherche de la surface autour d'une colonne entaillée (mm) ; au-delà, l'entaille verticale
#: est gardée
REFINE_REACH = 10.0
#: portées croissantes de la recherche (mm) : la plupart des colonnes trouvent la surface tout près
REFINE_PASSES = (0.5, 2.0)
#: [T1] point de départ du test dedans / dehors sous le point coupé (mm), bien sous la tolérance d'entaille : le
#: contour FreeCAD s'arrête à Z 0,000001 au lieu du fond à 0
REFINE_BELOW = 1e-3
#: triangles dont la boîte (élargie de la portée) couvre plus de tant de cases de la grille des colonnes : traités
#: un par un (grandes faces planes en longues lamelles : l'énumération des cases coûterait plus)
_BIG_TRIANGLE_CELLS = 256
#: paires (triangle, colonne) traitées d'un coup (mémoire bornée)
_PAIR_CHUNK = 1_000_000


def _triangles(shapes, deflection):
    """Triangles ``(A, B, C)`` (tableaux ``(n, 3)``) des formes, triangulées sur une copie."""
    np = _np()
    As, Bs, Cs = [], [], []
    for shape in shapes:
        pts, tri = _tessellation(shape, deflection)
        if not len(tri):
            continue
        As.append(pts[tri[:, 0]]); Bs.append(pts[tri[:, 1]]); Cs.append(pts[tri[:, 2]])
    if not As:
        z = np.zeros((0, 3))
        return z, z, z
    return np.concatenate(As), np.concatenate(Bs), np.concatenate(Cs)


def _point_triangle_distance(p, A, B, C):
    """Distance du point ``p`` à chaque triangle (vectorisé) : projection sur le plan si elle tombe dans le
    triangle, sinon distance aux trois arêtes."""
    np = _np()

    def seg(P0, P1):
        d = P1 - P0
        L2 = (d * d).sum(1)
        t = np.clip(((p - P0) * d).sum(1) / np.where(L2 > 0, L2, 1.0), 0.0, 1.0)
        return np.linalg.norm(p - (P0 + d * t[:, None]), axis=1)

    ab, ac = B - A, C - A
    n = np.cross(ab, ac)
    nn = np.linalg.norm(n, axis=1)
    ok = nn > 1e-15
    nu = n / np.where(ok, nn, 1.0)[:, None]
    dist_plane = ((p - A) * nu).sum(1)
    q = p - nu * dist_plane[:, None]
    # q dans le triangle : mêmes signes des trois produits mixtes
    c1 = (np.cross(B - A, q - A) * n).sum(1)
    c2 = (np.cross(C - B, q - B) * n).sum(1)
    c3 = (np.cross(A - C, q - C) * n).sum(1)
    inside = ok & (c1 >= 0) & (c2 >= 0) & (c3 >= 0)
    face = np.where(inside, np.abs(dist_plane), np.inf)
    return np.minimum.reduce([face, seg(A, B), seg(B, C), seg(C, A)])


def _triangle_point_pairs(lo, hi, px, py, reach, cell):
    """Paires ``(triangle, point)`` où le point ``(px, py)`` est dans la boîte XY du triangle élargie de ``reach`` :
    tableaux d'indices, par paquets d'au plus ``_PAIR_CHUNK`` paires environ (générateur). Points rangés dans une
    grille de pas ``cell`` ; chaque petit triangle énumère les cases de sa boîte, les grands parcourent les points
    triés en X."""
    np = _np()
    if not len(px) or not len(lo):
        return
    gx0, gy0 = float(px.min()), float(py.min())
    nx = int((float(px.max()) - gx0) / cell) + 1
    ny = int((float(py.max()) - gy0) / cell) + 1
    ci = np.minimum(((px - gx0) / cell).astype(np.int64), nx - 1)
    cj = np.minimum(((py - gy0) / cell).astype(np.int64), ny - 1)
    key = ci * ny + cj
    order = np.argsort(key, kind="stable")
    starts = np.searchsorted(key[order], np.arange(nx * ny + 1))
    xl, xh = lo[:, 0] - reach, hi[:, 0] + reach
    yl, yh = lo[:, 1] - reach, hi[:, 1] + reach
    outside = (xh < gx0) | (yh < gy0) | (xl > gx0 + nx * cell) | (yl > gy0 + ny * cell)
    i0 = np.clip(np.floor((xl - gx0) / cell), 0, nx - 1).astype(np.int64)
    i1 = np.clip(np.floor((xh - gx0) / cell), 0, nx - 1).astype(np.int64)
    j0 = np.clip(np.floor((yl - gy0) / cell), 0, ny - 1).astype(np.int64)
    j1 = np.clip(np.floor((yh - gy0) / cell), 0, ny - 1).astype(np.int64)
    nj = j1 - j0 + 1
    ncell = np.where(outside, 0, (i1 - i0 + 1) * nj)
    small = np.nonzero((ncell > 0) & (ncell <= _BIG_TRIANGLE_CELLS))[0]
    big = np.nonzero(ncell > _BIG_TRIANGLE_CELLS)[0]
    # petits triangles : (triangle, case) puis (triangle, point), par paquets de triangles
    step = max(1, _PAIR_CHUNK // 64)
    for k in range(0, len(small), step):
        tri = small[k:k + step]
        reps = ncell[tri]
        t = np.repeat(tri, reps)
        local = np.arange(len(t)) - np.repeat(np.cumsum(reps) - reps, reps)
        cells = (i0[t] + local // nj[t]) * ny + (j0[t] + local % nj[t])
        cnt = starts[cells + 1] - starts[cells]
        t = np.repeat(t, cnt)
        pts = order[np.repeat(starts[cells], cnt) + (np.arange(len(t)) - np.repeat(np.cumsum(cnt) - cnt, cnt))]
        ok = (px[pts] >= xl[t]) & (px[pts] <= xh[t]) & (py[pts] >= yl[t]) & (py[pts] <= yh[t])
        if ok.any():
            yield t[ok], pts[ok]
    # grands triangles : points triés en X, tranche de la boîte
    if len(big):
        xo = np.argsort(px, kind="stable")
        xs = px[xo]
        bt, bp, size = [], [], 0
        for tr in big.tolist():
            a, b = np.searchsorted(xs, xl[tr], "left"), np.searchsorted(xs, xh[tr], "right")
            if a >= b:
                continue
            cand = xo[a:b]
            cand = cand[(py[cand] >= yl[tr]) & (py[cand] <= yh[tr])]
            if len(cand):
                bt.append(np.full(len(cand), tr, dtype=np.int64))
                bp.append(cand)
                size += len(cand)
            if size >= _PAIR_CHUNK:
                yield np.concatenate(bt), np.concatenate(bp)
                bt, bp, size = [], [], 0
        if bt:
            yield np.concatenate(bt), np.concatenate(bp)


def refine_gouges(zmap, shapes, gouge_heights, tolerance=0.02, deflection=MODEL_DEFLECTION):
    """Vérifie en 3D les colonnes que la carte de hauteur dit entaillées et remplace leur entaille verticale
    par la vraie pénétration : distance du point coupé ``(x, y, matière restante)`` à la surface de la pièce ;
    si ce point est hors de la pièce (dessous d'un surplomb), la fraise verticale traverse le surplomb : distance
    du milieu de la première traversée de la pièce au-dessus du point.

    Près d'une paroi raide, une fraise qui entre de 0,05 mm sur le côté abaisse la colonne de toute la hauteur
    de la paroi (1,85 mm signalés sur le casse-noix de l'utilisateur pour 0,05 mm réels). Toutes les colonnes
    signalées sont vérifiées (jour 3 : les 4 000 plus profondes, les suivantes gardaient leur hauteur de paroi),
    par paires (triangle, colonne) vectorisées : traversées de la verticale de chaque colonne, puis distance à la
    surface par portées croissantes (``REFINE_PASSES``, puis la portée de la colonne). Retourne les hauteurs
    d'entaille corrigées (copie)."""
    np = _np()
    gh = np.array(gouge_heights, dtype=float, copy=True)
    vertical = np.where(np.isfinite(gh), gh - zmap.top, -np.inf)
    cand = np.argwhere(vertical > tolerance)
    if not len(cand):
        return gh
    A, B, C = _triangles(shapes, deflection)
    if not len(A):
        return gh
    lo = np.minimum(np.minimum(A, B), C)
    hi = np.maximum(np.maximum(A, B), C)
    ci, cj = cand[:, 0], cand[:, 1]
    x, y, z = zmap.xs[ci].astype(float), zmap.ys[cj].astype(float), zmap.top[ci, cj].astype(float)
    v = vertical[ci, cj]
    reach = np.minimum(v, REFINE_REACH) + 0.05
    cell = max(2.0, 4.0 * zmap.res)
    # dedans / dehors : traversées de la verticale au-dessus du point (légèrement décalée pour ne pas tomber sur
    # une arête) ; les deux plus basses sont gardées. [T1] Comptées depuis ``REFINE_BELOW`` sous le point : une
    # colonne coupée jusqu'au dessous de la pièce a son point coupé sur la face du dessous (ou 1e-6 au-dessus), que
    # la parité comptait ou non selon le bruit de 1e-14 de l'import (le contrôle de l'interface effaçait l'entaille,
    # FreeCADCmd la gardait) ; comptée, la fraise traverse la pièce (cas du surplomb).
    qx, qy = x + 1.3e-5, y + 0.7e-5
    zq = z - REFINE_BELOW
    hits_p, hits_z = [], []
    for t, p in _triangle_point_pairs(lo, hi, qx, qy, 0.0, cell):
        a, b, c = A[t], B[t], C[t]
        det = (b[:, 1] - c[:, 1]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 1] - c[:, 1])
        okd = np.abs(det) > 1e-15
        dets = np.where(okd, det, 1.0)
        l1 = ((b[:, 1] - c[:, 1]) * (qx[p] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (qy[p] - c[:, 1])) / dets
        l2 = ((c[:, 1] - a[:, 1]) * (qx[p] - c[:, 0]) + (a[:, 0] - c[:, 0]) * (qy[p] - c[:, 1])) / dets
        l3 = 1.0 - l1 - l2
        zc = l1 * a[:, 2] + l2 * b[:, 2] + l3 * c[:, 2]
        ok = okd & (l1 >= 0) & (l2 >= 0) & (l3 >= 0) & (zc > zq[p])
        hits_p.append(p[ok])
        hits_z.append(zc[ok])
    hp = np.concatenate(hits_p) if hits_p else np.zeros(0, dtype=np.int64)
    hz = np.concatenate(hits_z) if hits_z else np.zeros(0)
    srt = np.lexsort((hz, hp))
    hp, hz = hp[srt], hz[srt]
    count = np.bincount(hp, minlength=len(x))
    start = np.cumsum(count) - count
    pad = np.append(hz, [np.nan, np.nan])
    first = np.where(count > 0, pad[np.minimum(start, len(hz))], np.nan)
    second = np.where(count > 1, pad[np.minimum(start + 1, len(hz))], first)
    even = count % 2 == 0
    # point coupé hors de la pièce, pièce au-dessus (surplomb) : le corps de la fraise, vertical au-dessus de sa
    # pointe, traverse la pièce. Pénétration prise au milieu de la première traversée.
    probe = np.where(even & (count > 0), 0.5 * (first + second), z)
    free = even & (count == 0)  # rien au-dessus : hors de la pièce, pas d'entaille
    # distance à la surface : portées croissantes, chaque colonne réglée dès que la surface est à sa portée
    d = np.full(len(x), np.inf)
    todo = ~free
    P = np.stack([x, y, probe], axis=1)
    for radius in REFINE_PASSES + (None,):
        idx = np.nonzero(todo)[0]
        if not len(idx):
            break
        r = reach[idx] if radius is None else np.minimum(reach[idx], radius)
        rmax = float(r.max())
        dd = np.full(len(idx), np.inf)
        for t, p in _triangle_point_pairs(lo, hi, x[idx], y[idx], rmax, max(cell, rmax)):
            np.minimum.at(dd, p, _point_triangle_distance(P[idx[p]], A[t], B[t], C[t]))
        d[idx] = dd
        todo[idx] = (dd > r) & (r < reach[idx])  # pas encore réglée : rien dans ce passage, portée pas atteinte
    near = ~free & (d < reach)
    gh[ci[free], cj[free]] = z[free]
    gh[ci[near], cj[near]] = z[near] + np.minimum(d[near], v[near])
    return gh


def gouge_mask(zmap, heights, tolerance=0.02):
    np = _np()
    return np.isfinite(heights) & (zmap.top < heights - tolerance)


def reachable_heights(zmap, heights, profiles):
    """Plus basse surface que les fraises ``profiles`` peuvent atteindre sur la pièce ``heights`` (fermeture de la
    carte de hauteur par la forme de chaque fraise, centres aux nœuds de la grille) : au-dessus de la pièce dans
    les coins intérieurs plus serrés que la fraise, égale à la pièce ailleurs. Hors pièce : -inf."""
    np = _np()
    H = np.where(np.isfinite(heights), heights, -np.inf)
    nx, ny = H.shape
    shapes = []
    for prof in profiles:
        n = int(math.floor(prof.radius / zmap.res + 1e-9))
        ii, jj = np.mgrid[-n:n + 1, -n:n + 1]
        dist = np.hypot(ii, jj) * zmap.res
        keep = dist <= prof.radius + 1e-9
        shapes.append((n, list(zip(ii[keep].tolist(), jj[keep].tolist(),
                                   prof.lift(np.minimum(dist[keep], prof.radius)).tolist()))))
    best = _reachable_gpu(H, shapes) if shapes else None  # carte graphique : même résultat au bit près
    if best is None:
        best = np.full(H.shape, np.inf)
        for n, offs in shapes:
            # pointe la plus basse de la fraise centrée sur chaque nœud (grille élargie de n : fraise hors de la carte)
            Hp = np.pad(H, 2 * n, constant_values=-np.inf)
            tip = np.full((nx + 2 * n, ny + 2 * n), -np.inf)
            for a, b, lift in offs:
                np.maximum(tip, Hp[n + a:n + a + nx + 2 * n, n + b:n + b + ny + 2 * n] - lift, out=tip)
            reach = np.full(H.shape, np.inf)
            for a, b, lift in offs:
                np.minimum(reach, tip[n + a:n + a + nx, n + b:n + b + ny] + lift, out=reach)
            np.minimum(best, reach, out=best)
    if not profiles:
        best = H
    return np.where(np.isfinite(heights), np.maximum(best, H), -np.inf)


def _reachable_gpu(H, shapes):
    """``best`` de ``reachable_heights`` (minimum sur les fraises ``shapes`` [(n, [(a, b, lift)])]) par la carte
    graphique (``gpu.heightmap``, tâche ``zclose``) ; None : calcul CPU."""
    np = _np()
    from ..gpu import runner

    nx, ny = H.shape
    work = float(sum(((nx + 2 * n) * (ny + 2 * n) + nx * ny) * len(offs) for n, offs in shapes))
    if not runner.heightmap_wanted(work):
        return None
    oa = np.array([a for _n, offs in shapes for a, _b, _l in offs], dtype=np.int32)
    ob = np.array([b for _n, offs in shapes for _a, b, _l in offs], dtype=np.int32)
    ol = np.array([lift for _n, offs in shapes for _a, _b, lift in offs], dtype=float)
    out = runner.heightmap_task({"task": np.array("zclose"), "H": H, "oa": oa, "ob": ob, "ol": ol,
                                 "sizes": np.array([len(offs) for _n, offs in shapes], dtype=np.int64),
                                 "ns": np.array([n for n, _offs in shapes], dtype=np.int64)})
    if out is None or out.shape != H.shape:
        return None
    return out


def compare(zmap, heights, tolerance=0.02, gouge_heights=None, reachable=None):
    """Entailles et reste sur les colonnes de pièce : dict de mesures (mm, mm³).

    ``gouge_heights`` : hauteurs pour l'entaille seulement (tolérance latérale aux parois, voir
    ``model_heights``) ; le reste se mesure toujours au centre des colonnes. ``reachable`` (voir
    ``reachable_heights``) : le reste se mesure au-dessus de ce que les fraises peuvent atteindre ; la matière des
    coins intérieurs hors de leur portée est comptée à part (``unreachable_left``)."""
    np = _np()
    on_part = np.isfinite(heights)
    report = {"part_cells": int(on_part.sum()), "gouge_max": 0.0, "gouge_cells": 0, "gouge_at": None,
              "leftover_max": 0.0, "leftover_mean": 0.0, "leftover_at": None,
              "unreachable_left": {"max": 0.0, "cells": 0, "at": None}}
    if not on_part.any():
        return report
    if reachable is not None:
        with np.errstate(invalid="ignore"):  # hors pièce : -inf - nan, écarté par le masque
            corner = np.where(on_part, np.minimum(zmap.top, reachable) - heights, -np.inf)
        cmax = float(np.max(corner))
        if cmax > tolerance:
            i, j = np.unravel_index(int(np.argmax(corner)), corner.shape)
            report["unreachable_left"] = {"max": cmax, "cells": int((corner > tolerance).sum()),
                                          "at": (float(zmap.xs[i]), float(zmap.ys[j]), float(heights[i, j]))}
    floor = heights if reachable is None else np.where(on_part, np.maximum(heights, reachable), heights)
    diff = np.where(on_part, zmap.top - floor, np.nan)  # > 0 : reste ; < 0 : entaille
    gh = heights if gouge_heights is None else gouge_heights
    gouge = np.where(on_part, gh - zmap.top, -np.inf)
    gmax = float(np.max(gouge))
    if gmax > tolerance:
        i, j = np.unravel_index(int(np.argmax(gouge)), gouge.shape)
        report.update(gouge_max=gmax, gouge_cells=int((gouge > tolerance).sum()),
                      gouge_at=(float(zmap.xs[i]), float(zmap.ys[j]), float(gh[i, j])))
    left = np.where(on_part, diff, -np.inf)
    lmax = float(np.max(left))
    i, j = np.unravel_index(int(np.argmax(left)), left.shape)
    report.update(leftover_max=max(0.0, lmax), leftover_mean=float(np.nanmean(np.maximum(diff, 0.0))),
                  leftover_at=(float(zmap.xs[i]), float(zmap.ys[j]), float(heights[i, j])))
    return report


# -- brut restant (reprise de matière, finitions) ------------------------------------------------------------


def simulate_paths(zmap, items, start=None):
    """Enlève de ``zmap`` la matière de parcours ``[(commandes Path, ToolProfile)]`` dans l'ordre, sans contrôle
    (ni entaille ni collision) ; rapides compris. Retourne la dernière position connue."""
    np = _np()
    pos = start
    for commands, profile in items:
        segments, pos = path_segments(commands, pos)
        if not segments:
            continue
        P0 = np.array([s[1] for s in segments], dtype=float)
        P1 = np.array([s[2] for s in segments], dtype=float)
        zmap.sweep_arrays(P0, P1, profile)
    return pos


def disc_max(grid, radius_cells):
    """Maximum de ``grid`` sur un disque de ``radius_cells`` cellules autour de chaque cellule (-inf au-delà)."""
    np = _np()
    rc = int(math.floor(radius_cells))
    nx, ny = grid.shape
    out = grid.copy()
    pad = np.full((nx + 2 * rc, ny + 2 * rc), -np.inf)
    pad[rc:rc + nx, rc:rc + ny] = grid
    for di in range(-rc, rc + 1):
        for dj in range(-rc, rc + 1):
            if (di or dj) and di * di + dj * dj <= radius_cells * radius_cells:
                np.maximum(out, pad[rc + di:rc + di + nx, rc + dj:rc + dj + ny], out=out)
    return out
