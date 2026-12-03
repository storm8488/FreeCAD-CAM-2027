# SPDX-License-Identifier: LGPL-2.1-or-later
"""Contrôle matière 4e axe : carte de rayon sur le cylindre déroulé (brut rond le long de X, axe A).

La matière restante est un rayon par cellule (X, angle θ du repère pièce) : le long du rayon qui part de l'axe
à l'angle θ, la matière va de l'axe jusqu'à ``r``. Chaque position de la fraise est décrite dans le **repère
tourné** de la machine (A tourné, l'axe A en (cy, cz)) : fraise verticale en X, décalée de ``dy = Y − cy``,
pointe à ``h = Z − cz`` au-dessus de l'axe, la pièce tournée de ``φ`` (A = signe × φ, comme ``wrap.to_machine``
et ``indexing.rotation_matrix``). Les mouvements enroulés (X, Z, A), les parois radiales (X, Y, Z, A), les
opérations indexées et les opérations 3 axes à A = 0 passent par le même calcul.

Pour chaque cellule touchée, le rayon de la cellule coupe la fraise (solide convexe : cylindre, boule, cône,
torique) sur un intervalle ``[s_min, s_sortie]`` ; ``s_min`` est trouvé exactement (plate) ou par échantillonnage
et dichotomie (profils ``sim.ToolProfile``). Deux cartes :

- ``r`` : surface de la matière restante, abaissée à ``s_min`` quand la fraise ressort au-delà de la matière
  (sinon la coupe ferait un trou sous la surface : la carte garde la surface, le reste peut être surestimé) ;
- ``deep`` : rayon le plus bas jamais atteint par la fraise sur chaque rayon ;
- avec la pièce donnée avant le balayage (``set_part`` : intervalle plein extérieur ``[plancher, dessus]`` de
  chaque rayon), le rayon coupe la fraise (convexe) sur un seul intervalle ``[s_min, s_sortie]`` (sortie exacte,
  pas celle du cylindre, pour un bout non plat) : une position qui ressort au-dessus du dessus (ou pièce pleine
  jusqu'à l'axe) y est entrée par le dessus, son plus bas point dans la pièce est ``max(s_min, plancher)``
  (``deep_part``, minimum) ; une position qui ressort plus bas, sous la pièce ou dedans, en enlève
  ``s_sortie − max(s_min, plancher)`` (``under``, maximum) ; une fraise entre l'axe et la pièce (bouts d'une
  figurine) n'enlève rien. Chaque position ne laisse que son intervalle : la pièce est donnée avant le balayage
  (la garder hors du balayage demanderait la réunion des intervalles de chaque rayon).
  **Entaille** = max(dessus − ``deep_part``, ``under``) ; sans pièce donnée : dessus − ``deep`` (pièce pleine
  depuis l'axe). Au-delà de la tolérance, avec les triangles de la pièce (``material_check``), l'entaille est
  reprise perpendiculairement à la pièce (``_normal_gouge``) : le long du rayon, un flanc pris de biais par une
  reprise inclinée paraît bien plus entaillé qu'il ne l'est.

Le rayon de la pièce et le plancher par cellule viennent de sa triangulation (section par le demi-plan de chaque
angle : traversées la plus et la deuxième plus éloignées de l'axe). Limites : seul l'intervalle plein extérieur
compte (un creux plus bas sur le même rayon est pris pour du vide), pas de collision du porte-outil ni des brides.
"""

import math
import os

from ..i18n import Msg, UserError
from . import sim

#: nombre d'échantillons le long du rayon avant la dichotomie (fraises non plates)
SAMPLES = 8
#: itérations de la dichotomie (intervalle / 2^n)
BISECT = 14
#: itérations de la section dorée (point le plus enfoncé du rayon dans la fraise, entre deux échantillons :
#: intervalle x 0,618^n)
PEAK = 30
#: positions de la fraise interpolées ensemble
CHUNK = 50000
#: cellules candidates (position, cellule) calculées ensemble (mémoire : quelques centaines d'octets chacune)
BATCH = 100000
#: morceaux calculés en même temps (fils)
WORKERS = max(1, min(4, (os.cpu_count() or 1) // 2))
#: attente des fils par pas de (s) : l'horloge de l'interface et « Arrêter » passent entre deux
WAIT_S = 0.05
#: tours du point fixe de la carte ``r`` avant de couper un paquet en deux
FIXED_POINT = 16
#: creux gardés par cellule (intervalles enlevés sous la surface ``r``)
HOLES = 3
#: paires (rapide, entrée qui le précède) comparées dans un paquet avant de le couper en deux
PAIRS = 2_000_000
#: deux intervalles plus proches que ceci se touchent (mm)
EPS = 1e-6
#: entaille perpendiculaire à la pièce (``_normal_gouge``) : pas des échantillons le long du morceau de rayon (mm),
#: échantillons au plus par morceau, cellules au plus (au-delà : mesure le long du rayon), triangles « grands »
#: (rayon du cercle circonscrit, mm : comparés à chaque point)
NORMAL_STEP = 0.004
NORMAL_SAMPLES = 64
NORMAL_MAX_CELLS = 2000
NORMAL_BIG = 1.0
#: corps au-dessus de la pointe (queue, porte-outil) contre la matière restante, sur tout le parcours : états non
#: prouvés dégagés vérifiés par paquets de ``BODY_BLOCK`` contre la carte balayée jusqu'au premier du paquet ; pas
#: des positions vérifiées le long d'un mouvement (mm), positions au plus par mouvement
BODY_BLOCK = 64
BODY_STEP = 1.0
BODY_SAMPLES = 64

_POOL = []


def _pool():
    if not _POOL:
        from concurrent.futures import ThreadPoolExecutor

        _POOL.append(ThreadPoolExecutor(WORKERS, thread_name_prefix="CAM2027-sim-rotary"))
    return _POOL[0]


def _np():
    import numpy

    return numpy


def _merge(c, a, b):
    """Réunion des intervalles ``[a, b]`` de chaque groupe ``c`` (ceux qui se touchent à ``EPS`` près) :
    ``(c, a, b)`` triés par groupe puis par début."""
    np = _np()
    order = np.lexsort((a, c))
    c, a, b = c[order], a[order], b[order]
    first = np.ones(len(c), dtype=bool)
    first[1:] = c[1:] != c[:-1]
    vals, rk = np.unique(b, return_inverse=True)
    off = (np.cumsum(first, dtype=np.int64) - 1) * (len(vals) + 1)
    run = np.maximum.accumulate(rk.reshape(-1) + off) - off  # fin la plus haute jusqu'ici dans le groupe (rang)
    new = first.copy()
    new[1:] |= a[1:] > vals[run[:-1]] + EPS
    s = np.nonzero(new)[0]
    return c[s], a[s], np.maximum.reduceat(b, s)


def _covered(n, ids, a, b):
    """Longueur couverte par la réunion des intervalles de chaque groupe ``0..n-1``."""
    np = _np()
    out = np.zeros(n)
    if len(ids):
        c, a, b = _merge(ids, a, b)
        np.add.at(out, c, b - a)
    return out


class RadialStock(object):
    """Rayon de la matière restante sur une grille (X, θ) ; ``t0``..``t1`` : fenêtre angulaire (tour complet par
    défaut)."""

    def __init__(self, x0, x1, radius, res=sim.DEFAULT_RESOLUTION, t0=0.0, t1=2.0 * math.pi, res_t=None):
        np = _np()
        nx = max(1, int(math.ceil((x1 - x0) / res)))
        res_t = res_t or res / radius
        nt = max(8, int(math.ceil((t1 - t0) / res_t)))
        if nx * nt > sim.MAX_CELLS:
            raise UserError("material check: {nx} x {ny} cells, increase the resolution (max {m} cells)",
                            nx=nx, ny=nt, m=sim.MAX_CELLS)
        self.radius = float(radius)
        self.res_x, self.res_t = (x1 - x0) / nx, (t1 - t0) / nt
        self.xs = x0 + (np.arange(nx) + 0.5) * self.res_x
        self.ts = t0 + (np.arange(nt) + 0.5) * self.res_t
        self.full_turn = abs((t1 - t0) - 2.0 * math.pi) < 1e-9
        self.r = np.full((nx, nt), self.radius)
        self.deep = np.full((nx, nt), np.inf)
        self.floor = self.part_top = self.deep_part = self.under = None
        self.inner_lo = self.inner_hi = self.deep_inner = self.under_inner = None
        self.holes_a = self.holes_b = None  # creux (couches, cellules), vides : a = inf, b = -inf
        self.rapid_hits = 0
        self.rapid_hit_at = None
        # rapides qui traversent de la matière sans ressortir (sous un surplomb, dans une paroi) et que la règle de
        # ``rapid_hits`` (la fraise ressort au-dessus de la surface) ne voit pas : comptés à part
        self.buried_hits = 0
        self.buried_hit_at = None

    def set_part(self, part, floor, inner=None):
        """Intervalle plein extérieur de la pièce par cellule (``part_radius(..., with_floor=True)`` ; plancher NaN
        ou 0 : pleine jusqu'à l'axe), avant le balayage : ``deep_part`` et ``under`` sont notés à partir de là.
        ``inner`` : ``(bas, haut)`` des intervalles pleins plus bas sur le même rayon (``part_intervals``, couches x
        cellules, NaN : aucun), notés de même dans ``deep_inner`` / ``under_inner``."""
        np = _np()
        self.floor = np.where(np.isfinite(floor), floor, 0.0).astype(float)
        self.part_top = np.asarray(part, dtype=float)
        self.deep_part = np.full(self.r.shape, np.inf)
        self.under = np.zeros(self.r.shape)
        # bas et haut des morceaux de pièce enlevés qui donnent ``under`` (enveloppe : ``_note_under``)
        self.under_lo = np.full(self.r.shape, np.nan)
        self.under_hi = np.full(self.r.shape, np.nan)
        # les mêmes morceaux en deux familles (``_note_under``) : côté plancher et côté dessus de l'intervalle (milieu
        # du morceau), une enveloppe chacune ; la mesure perpendiculaire les prend à part (N7 : une seule enveloppe
        # réunissait un morceau près du dessous et un près du dessus et mesurait l'intérieur de la paroi entre eux)
        self.under_low_lo = np.full(self.r.shape, np.nan)
        self.under_low_hi = np.full(self.r.shape, np.nan)
        self.under_high_lo = np.full(self.r.shape, np.nan)
        self.under_high_hi = np.full(self.r.shape, np.nan)
        if inner is not None and len(inner[0]):
            self.inner_lo = np.where(np.isfinite(inner[0]), inner[0], 0.0).astype(float)
            self.inner_hi = np.asarray(inner[1], dtype=float)
            self.deep_inner = np.full(self.inner_hi.shape, np.inf)
            self.under_inner = np.zeros(self.inner_hi.shape)
            self.under_inner_lo = np.full(self.inner_hi.shape, np.nan)
            self.under_inner_hi = np.full(self.inner_hi.shape, np.nan)
            self.under_inner_low_lo = np.full(self.inner_hi.shape, np.nan)
            self.under_inner_low_hi = np.full(self.inner_hi.shape, np.nan)
            self.under_inner_high_lo = np.full(self.inner_hi.shape, np.nan)
            self.under_inner_high_hi = np.full(self.inner_hi.shape, np.nan)

    def reserve_holes(self):
        """Couches des creux (``HOLES`` par cellule), vides."""
        np = _np()
        if self.holes_a is None:
            self.holes_a = np.full((HOLES, self.r.size), np.inf)
            self.holes_b = np.full((HOLES, self.r.size), -np.inf)

    def surface(self):
        """Rayon exact de la matière restante (``r`` descendu au bas d'un creux qui touche la surface)."""
        np = _np()
        if self.holes_a is None:
            return self.r
        top = self.r.reshape(-1).copy()
        rflat = self.r.reshape(-1)
        for a, b in zip(self.holes_a, self.holes_b):
            touch = (a < b) & (b >= rflat - EPS)
            top = np.where(touch, np.minimum(top, a), top)
        return top.reshape(self.r.shape)

    def intervals(self, i, j):
        """Intervalles de matière restante sur le rayon de la cellule ``(i, j)``, de l'axe vers l'extérieur."""
        top = float(self.surface()[i, j])
        holes = [] if self.holes_a is None else sorted(
            (float(a), float(b)) for a, b in zip(self.holes_a[:, i * self.r.shape[1] + j],
                                                 self.holes_b[:, i * self.r.shape[1] + j]) if a < b and b < top - EPS)
        out, lo = [], 0.0
        for a, b in holes:
            if a > lo:
                out.append((lo, a))
            lo = max(lo, b)
        if top > lo:
            out.append((lo, top))
        return out

    @property
    def cells(self):
        return self.r.shape

    def removed_volume(self):
        np = _np()
        top = self.surface()
        area = (self.radius ** 2 - top ** 2) / 2.0
        if self.holes_a is not None:  # creux sous la surface (celui qui la touche est compté par ``top``)
            flat = top.reshape(-1)
            inside = (self.holes_a < self.holes_b) & (self.holes_b < flat - EPS)
            area = area + np.where(inside, (self.holes_b ** 2 - self.holes_a ** 2) / 2.0, 0.0).sum(axis=0).reshape(
                top.shape)
        return float(area.sum() * self.res_t * self.res_x)

    # -- positions de la fraise, par paquets ---------------------------------------------------------------

    def _windows(self, X, dy, h, phi, profile):
        """Fenêtre de chaque position de la fraise (verticale dans le repère tourné, en (X, dy), pointe à ``h``
        au-dessus de l'axe, pièce tournée de ``phi``) : lignes ``i0..i1`` de X, plages de colonnes (une par tour
        de décalage), nombre de cellules candidates ; positions au-dessus de la matière écartées. ``None`` si
        aucune."""
        np = _np()
        rt = profile.radius
        R = self.radius
        nx, nt = self.r.shape
        i0 = np.searchsorted(self.xs, X - rt)
        i1 = np.searchsorted(self.xs, X + rt)
        # pointe sur l'axe (Z0) comprise ; pointe sous le niveau de l'axe (Y décalé, flanc pris de côté) : gardée
        # si la bande de la fraise coupe le disque du brut
        keep = (h < R) & (i0 < i1) & ((h > -1e-9) | (np.abs(dy) - rt < R))
        h = np.where(h > -1e-9, np.maximum(h, 0.0), h)
        if keep.any():  # au-dessus de la matière de toute la bande de X : rien à couper
            rowmax = self.r.max(axis=1)
            w = int((i1 - i0)[keep].max())
            band, span = rowmax.copy(), 1  # maximum sur les lignes i..i + w - 1 (par doublement)
            while span < w:
                step = min(span, w - span)
                band[:nx - step] = np.maximum(band[:nx - step], band[step:])
                span += step
            keep &= h < band[np.minimum(i0, nx - 1)]
        p = np.nonzero(keep)[0]
        if not len(p):
            return None
        X, dy, h, phi, i0, i1 = X[p], dy[p], h[p], phi[p], i0[p], i1[p]
        # angles des coins de la boîte [dy - rt, dy + rt] x [h, R] (pointe sous l'axe : au-delà de ±90°, sans
        # passer par ±180° tant que la boîte ne contient pas l'axe) ; boîte autour de l'axe : un tour entier
        a1, a2 = np.arctan2(dy - rt, h), np.arctan2(dy + rt, h)
        a3, a4 = np.arctan2(dy - rt, R), np.arctan2(dy + rt, R)
        dlo = np.minimum(np.minimum(a1, a3), np.minimum(a2, a4)) - self.res_t
        dhi = np.maximum(np.maximum(a2, a4), np.maximum(a1, a3)) + self.res_t
        around = (h < 0.0) & (dy - rt <= 0.0) & (dy + rt >= 0.0)
        dlo = np.where(around, -np.inf, dlo)  # toutes les colonnes, sans filtre d'angle (plus bas)
        dhi = np.where(around, np.inf, dhi)
        # colonnes : angle de la fraise ramené dans le premier tour de la grille, puis une plage par tour de
        # décalage (fenêtre < un demi-tour : jamais deux fois la même colonne), filtrées par l'écart d'angle exact
        t0 = self.ts[0] - 0.5 * self.res_t
        two_pi = 2.0 * math.pi
        base = t0 + np.mod(phi - t0, two_pi)
        turns = int(math.ceil((self.ts[-1] - t0) / two_pi))
        K, C = [], []
        for m in range(-1, turns + 1):
            lo_k = np.maximum(np.ceil((base + m * two_pi + np.where(around, 0.0, dlo) - t0) / self.res_t - 0.5),
                              0).astype(np.int64)
            hi_k = np.minimum(np.floor((base + m * two_pi + np.where(around, 0.0, dhi) - t0) / self.res_t - 0.5),
                              nt - 1).astype(np.int64)
            K.append(lo_k)
            C.append(np.maximum(hi_k - lo_k + 1, 0))
        K, C = np.stack(K, axis=1), np.stack(C, axis=1)
        if around.any():  # boîte autour de l'axe : chaque colonne de la grille une fois
            K[around], C[around] = 0, 0
            C[around, 0] = nt
        cnt = (i1 - i0) * C.sum(axis=1)
        return p, X, dy, h, phi, i0, K, C, cnt, dlo, dhi

    def _cells(self, win, a, b, profile):
        """Entrées des positions ``a..b`` de la fenêtre ``win`` : une par position et par cellule dont le rayon
        coupe la fraise sur ``[s_min, s_sortie]`` ; ``(position, cellule, s_sortie, s_min, s_pièce)``, ``s_pièce`` :
        plus bas point dans l'intervalle plein extérieur de la pièce (inf : aucun ; ``s_min`` sans plancher).
        Seulement celles dont le bas ``lo`` est sous la surface du moment : les autres ne changent rien (``deep``
        n'est plus noté au-dessus de la surface). Ne modifie pas les cartes."""
        np = _np()
        p, X, dy, h, phi, i0, K, C, cnt, dlo, dhi = (v[a:b] for v in win)
        rt = profile.radius
        nt = self.r.shape[1]
        two_pi = 2.0 * math.pi
        ki = 0 if self.inner_lo is None else self.inner_lo.shape[0]
        none = (np.zeros(0, dtype=np.int64),) * 2 + (np.zeros(0),) * 4 + (np.zeros((0, ki)),) * 2
        tot = int(cnt.sum())
        if not tot:
            return none
        nc = C.sum(axis=1)
        pe = np.repeat(np.arange(len(p)), cnt)
        local = np.arange(tot, dtype=np.int64) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        ncp = nc[pe]
        ix = i0[pe] + local // ncp
        c = local % ncp
        j = K[pe, 0] + c
        end = C[pe, 0]
        for m in range(1, K.shape[1]):  # colonne ``c`` de la fenêtre -> plage du tour correspondant
            later = c >= end
            j = np.where(later, K[pe, m] + c - end, j)
            end = end + C[pe, m]
        cell = ix * nt + j
        rb = self.r.reshape(-1)[cell]
        ok = rb > h[pe]  # surface sous la pointe : ``lo`` >= h au-dessus d'elle, rien à couper
        pe, ix, j, cell, rb = pe[ok], ix[ok], j[ok], cell[ok], rb[ok]
        d = np.mod(self.ts[j] - phi[pe] + math.pi, two_pi) - math.pi
        ok = (d >= dlo[pe]) & (d <= dhi[pe])
        pe, ix, cell, rb, d = pe[ok], ix[ok], cell[ok], rb[ok], d[ok]
        # le rayon de chaque cellule et la fraise (mêmes calculs que pour une position)
        Y, H = dy[pe], h[pe]
        dx = self.xs[ix] - X[pe]
        sd, cd = np.sin(d), np.cos(d)
        w2 = rt * rt - dx * dx
        w = np.sqrt(np.maximum(w2, 0.0))
        small = np.abs(sd) < 1e-12
        safe_sd = np.where(small, 1.0, sd)
        s1, s2 = (Y - w) / safe_sd, (Y + w) / safe_sd
        sa = np.where(small, 0.0, np.minimum(s1, s2))
        sb = np.where(small, np.where(np.abs(Y) <= w, np.inf, -np.inf), np.maximum(s1, s2))
        sa = np.maximum(sa, 0.0)
        # rayon qui descend ou horizontal (cos <= 0) : dans la fraise seulement si la pointe est sous le niveau de
        # l'axe (Y décalé) ; calcul à part, borné par le plan de la pointe
        side = (w2 >= 0.0) & (cd <= 1e-9) & (H < 0.0)
        low = self._side_cells(profile, side, pe, cell, dx, sd, cd, Y, H, sa, sb, rb) if side.any() else None
        safe_cd = np.where(cd > 1e-9, cd, 1.0)
        lo = np.maximum(sa, H / safe_cd)
        ok = (w2 >= 0.0) & (cd > 1e-9) & (lo <= sb) & (lo < rb)
        if not ok.any() and low is None:
            return none
        pe, cell, dx, sd, safe_cd, Y, H, sa, sb, lo = (v[ok] for v in (pe, cell, dx, sd, safe_cd, Y, H, sa, sb, lo))
        if profile.kind == "flat":
            smin = lo
        elif len(pe):
            smin, found = self._first_inside(profile, dx, sd, safe_cd, Y, H, sa, sb, lo)
            pe, cell, sb, smin = pe[found], cell[found], sb[found], smin[found]
            dx, sd, safe_cd, Y, H = dx[found], sd[found], safe_cd[found], Y[found], H[found]
            # ``sb`` (sortie du cylindre) majore la sortie d'un bout non plat (rayon qui ressort par le bout) :
            # sortie exacte, sinon la surface descendrait à travers de la matière restée au-dessus de la fraise
            k = np.nonzero(np.isfinite(sb))[0]
            sb = sb.copy()
            sb[k] = self._last_inside(profile, smin[k], sb[k], dx[k], sd[k], safe_cd[k], Y[k], H[k])
        else:
            smin = lo
        if low is not None and len(low[0]):  # rayons descendants : remis dans l'ordre des positions
            pe, cell, sb, smin = (np.concatenate([u, v]) for u, v in zip((pe, cell, sb, smin), low))
            order = np.argsort(pe, kind="stable")
            pe, cell, sb, smin = pe[order], cell[order], sb[order], smin[order]
        if not len(pe):
            return none
        return self._part_terms(p[pe], cell, sb, smin)

    def _part_terms(self, pe, cell, sb, smin):
        """``(position, cellule, s_sortie, s_min, s_pièce, pen, spi, peni)`` des entrées ``(pe, cell, sb, smin)``
        (non vides) : ce qu'elles font aux intervalles pleins de la pièce (``set_part``)."""
        np = _np()
        ki = 0 if self.inner_lo is None else self.inner_lo.shape[0]
        if self.floor is None:
            return pe, cell, sb, smin, smin, np.zeros(len(pe)), np.zeros((len(pe), ki)), np.zeros((len(pe), ki))
        # la fraise (convexe) coupe le rayon sur [s_min, s_sortie], la pièce sur [plancher, dessus] : par le dessus
        # (s_sortie au-dessus du dessus, ou pièce pleine jusqu'à l'axe), son plus bas point dans la pièce est
        # max(s_min, plancher) ; sinon (sous la pièce ou dedans), elle en enlève s_sortie - max(s_min, plancher)
        fl, top = self.floor.reshape(-1)[cell], self.part_top.reshape(-1)[cell]
        exit_ = sb
        above = (fl <= 0.0) | (exit_ >= top - 1e-9)
        low = np.maximum(smin, fl)
        sp = np.where((exit_ > fl) & above, low, np.inf)
        pen = np.where((exit_ > fl) & ~above, np.maximum(exit_ - low, 0.0), 0.0)
        # intervalles pleins plus bas sur le même rayon (sous un surplomb) : même règle, chacun pour soi
        spi, peni = np.full((len(pe), ki), np.inf), np.zeros((len(pe), ki))
        for k in range(ki):
            flk = self.inner_lo[k].reshape(-1)[cell]
            tpk = self.inner_hi[k].reshape(-1)[cell]
            touch = np.isfinite(tpk) & (exit_ > flk) & (smin < tpk)
            abovek = (flk <= 0.0) | (exit_ >= tpk - 1e-9)
            lowk = np.maximum(smin, flk)
            spi[:, k] = np.where(touch & abovek, lowk, np.inf)
            peni[:, k] = np.where(touch & ~abovek, np.maximum(exit_ - lowk, 0.0), 0.0)
        return pe, cell, sb, smin, sp, pen, spi, peni

    def _gpu_wave(self, gpu, win, a, b):
        """Entrées des positions ``a..b`` de la fenêtre ``win`` (comme ``_cells``) tirées de celles de la carte
        graphique (``gpu``, sur-ensemble calculé contre une surface plus haute, celle d'avant la vague précédente) :
        celles dont la clé est sous la surface du moment, soit exactement celles du CPU."""
        np = _np()
        pe = gpu["pe"]
        lo, hi = np.searchsorted(pe, a), np.searchsorted(pe, b)
        cell = gpu["cell"][lo:hi]
        keep = gpu["key"][lo:hi] < self.r.reshape(-1)[cell]
        if not keep.any():
            ki = 0 if self.inner_lo is None else self.inner_lo.shape[0]
            return (np.zeros(0, dtype=np.int64),) * 2 + (np.zeros(0),) * 4 + (np.zeros((0, ki)),) * 2
        return self._part_terms(win[0][pe[lo:hi][keep]], cell[keep], gpu["sb"][lo:hi][keep],
                                gpu["smin"][lo:hi][keep])

    @staticmethod
    def _gpu_wanted(win):
        """La tranche ``win`` passe-t-elle par la carte graphique (``gpu.runner.cells_wanted``) ?"""
        try:
            from ..gpu import runner
        except Exception:
            return False
        return runner.cells_wanted(win)

    def _gpu_submit(self, win, wave, profile):
        """Vague ``wave`` (morceaux de positions de ``win``) envoyée à la carte contre la surface du moment ;
        ticket ou None (CPU)."""
        from ..gpu import runner

        return runner.cells_submit(self, win, wave[0][0], wave[-1][1], profile)

    @staticmethod
    def _gpu_fetch(ticket):
        """Entrées d'une vague envoyée (``_gpu_submit``) ; None : CPU."""
        from ..gpu import runner

        return runner.cells_fetch(ticket)

    def _side_cells(self, profile, side, pe, cell, dx, sd, cd, Y, H, sa, sb, rb):
        """Entrées ``(position, cellule, s_sortie, s_min)`` des rayons qui descendent ou restent horizontaux
        (``side``) : pointe sous le niveau de l'axe, le rayon est dans la bande de la fraise sur ``[sa, sb]`` et au-
        dessus du plan de la pointe jusqu'à ``h / cos`` ; bout non plat : entrée et sortie par échantillons et
        dichotomie (``_bracket``)."""
        np = _np()
        pe, cell, dx, sd, cd, Y, H, sa, sb, rb = (v[side] for v in (pe, cell, dx, sd, cd, Y, H, sa, sb, rb))
        neg = cd < -1e-9
        hi = np.where(neg, np.minimum(sb, H / np.where(neg, cd, -1.0)), sb)
        ok = (sa <= hi) & (sa < rb)
        pe, cell, dx, sd, cd, Y, H, sa, hi = (v[ok] for v in (pe, cell, dx, sd, cd, Y, H, sa, hi))
        if profile.kind == "flat" or not len(pe):
            return pe, cell, hi, sa
        if profile.kind == "ball":  # exact : sphère (centre à h + rt sur l'axe de la fraise) et cylindre au-dessus
            rt = profile.radius
            c = H + rt
            half = sd * Y + cd * c
            disc = half * half - (Y * Y + c * c + dx * dx - rt * rt)
            root = np.sqrt(np.maximum(disc, 0.0))
            ball = disc >= 0.0
            b0, b1 = np.maximum(half - root, 0.0), half + root
            negc = cd < -1e-9
            c_hi = np.where(negc, c / np.where(negc, cd, -1.0), np.where(c <= 0.0, hi, -np.inf))
            c_hi = np.minimum(c_hi, hi)
            cyl = (c <= 0.0) & (sa <= c_hi)
            smin = np.minimum(np.where(ball, b0, np.inf), np.where(cyl, sa, np.inf))
            exit_ = np.maximum(np.where(ball, b1, -np.inf), np.where(cyl, c_hi, -np.inf))
            found = (smin <= exit_) & (smin < rb[ok])
            return pe[found], cell[found], exit_[found], smin[found]
        smin, exit_, found = self._bracket(profile, dx, sd, cd, Y, H, sa, hi)
        return pe[found], cell[found], exit_[found], smin[found]

    @staticmethod
    def _bracket(profile, dx, sd, cd, dy, h, lo, hi):
        """Entrée et sortie du rayon dans la fraise (solide convexe) entre ``lo`` et ``hi`` (bornes finies) :
        échantillons, puis dichotomie de chaque côté (entrée : point dedans ; sortie : point dehors, borne haute)."""
        np = _np()
        n = 2 * SAMPLES + 1
        f = np.linspace(0.0, 1.0, n - 1)
        # plus le point du rayon le plus proche de l'axe de la fraise (un rayon qui ne fait qu'effleurer le bout)
        near = np.clip(dy * sd / np.maximum(sd * sd, 1e-12), lo, hi)
        S = np.sort(np.concatenate([lo[:, None] + (hi - lo)[:, None] * f, near[:, None]], axis=1), axis=1)
        col = (dx[:, None], sd[:, None], cd[:, None], dy[:, None], h[:, None])
        ins, M = RadialStock._inside_margin(profile, S, *col)
        miss = np.nonzero(~ins.any(axis=1))[0]
        if len(miss):
            # rayon qui ne traverse la fraise qu'entre deux échantillons : son point le plus enfoncé en plus
            m, peak, _before = RadialStock._missed(profile, S, M, miss, dx, sd, cd, dy, h)
            if len(m):
                extra = S[:, :1].copy()  # doublon du premier échantillon (sans effet) hors de ces rayons
                extra[m, 0] = peak
                S = np.sort(np.concatenate([S, extra], axis=1), axis=1)
                n = S.shape[1]
                ins = RadialStock._inside(profile, S, *col)
        found = ins.any(axis=1)
        rows = np.arange(len(lo))
        first = np.argmax(ins, axis=1)
        last = n - 1 - np.argmax(ins[:, ::-1], axis=1)
        smin, exit_ = S[rows, first], S[rows, last]
        for side in ("in", "out"):
            k = np.nonzero(found & (first > 0 if side == "in" else last < n - 1))[0]
            if not len(k):
                continue
            if side == "in":
                a, b = S[k, first[k] - 1], S[k, first[k]]  # a dehors, b dedans
            else:
                a, b = S[k, last[k] + 1], S[k, last[k]]  # a dehors, b dedans
            args = (dx[k], sd[k], cd[k], dy[k], h[k])
            for _ in range(BISECT):
                m = (a + b) / 2.0
                im = RadialStock._inside(profile, m, *args)
                b = np.where(im, m, b)
                a = np.where(im, a, m)
            if side == "in":
                smin[k] = b
            else:
                exit_[k] = a
        return smin, exit_, found

    def _apply(self, pe, cell, sb, smin, sp, pen, spi, peni, rapid, tolerance, record, buried_record=None):
        """Applique les entrées (dans l'ordre des positions ``pe``) aux cartes, puis passe à ``record`` les
        positions de rapide (``rapid`` : par position) qui enlèvent de la matière, dans l'ordre (à
        ``buried_record`` celles qui n'en enlèvent que sous la surface).

        ``deep`` : minimum des ``s_min`` ; ``deep_part`` : des ``s_pièce`` (``sp``) ; ``under`` : maximum des
        ``pen`` ; de même ``deep_inner`` / ``under_inner`` (``spi`` / ``peni``) pour les intervalles plus bas de la
        pièce. ``r`` dépend de l'ordre (la surface ne descend que si la fraise ressort
        au-delà de la surface du moment) : la surface vue par chaque entrée est le minimum des ``s_min`` des entrées
        qui la précèdent sur la cellule et qui ont abaissé la surface, cherchée par point fixe (exact : l'ensemble
        des entrées qui abaissent ne fait que grandir jusqu'à celui du balayage une position après l'autre). Au-delà
        de ``FIXED_POINT`` tours (chaque passe ne ressort qu'au fond de la précédente), en deux moitiés dans
        l'ordre. Les entrées qui ne ressortent pas (creux sous la surface) vont dans les creux (``holes``) ; un
        rapide qui traverse de la matière sous la surface sans ressortir compte aussi (``_buried_hits``)."""
        np = _np()
        R = self.radius
        rflat, dflat = self.r.reshape(-1), self.deep.reshape(-1)
        if not len(pe):
            return

        def halves():
            mid = (int(pe.min()) + int(pe.max()) + 1) // 2
            if mid <= pe.min():
                return False
            head = pe < mid
            for part in (head, ~head):
                self._apply(pe[part], cell[part], sb[part], smin[part], sp[part], pen[part], spi[part],
                            peni[part], rapid, tolerance, record, buried_record)
            return True

        # par cellule, dans l'ordre des positions (tri stable : même ordre que le tri rapide des clés uniques
        # cellule x n + rang, ~3 fois plus rapide)
        n = len(cell)
        if int(cell.max()) < (1 << 62) // max(n, 1):
            order = np.argsort(cell * n + np.arange(n))
        else:
            order = np.argsort(cell, kind="stable")
        pe_s, cell_s, sb_s, smin_s = pe[order], cell[order], sb[order], smin[order]
        first = np.ones(len(cell_s), dtype=bool)
        first[1:] = cell_s[1:] != cell_s[:-1]
        starts = np.nonzero(first)[0]
        cells = cell_s[starts]
        r0 = rflat[cell_s]
        # point fixe : ``conn`` = entrées qui abaissent la surface (la fraise ressort au-delà de la surface vue).
        # Minimum glissant par cellule sur les rangs (entiers, exacts) des ``s_min`` : rang - n° de cellule x pas
        values, ranks = np.unique(np.minimum(smin_s, R + 1.0), return_inverse=True)
        none = len(values)  # pas encore de surface abaissée (au-dessus du brut)
        values = np.append(values, R + 1.0)
        offset = (np.cumsum(first, dtype=np.int64) - 1) * (none + 1)
        seen = r0
        conn = sb_s >= seen - 1e-6
        for _ in range(FIXED_POINT):
            run = np.minimum.accumulate(np.where(conn, ranks, none) - offset) + offset
            before = np.empty_like(run)
            before[1:] = run[:-1]
            before[starts] = none
            seen = np.minimum(r0, values[before])
            new = sb_s >= seen - 1e-6
            if (new == conn).all():
                break
            conn = new
        else:
            if halves():
                return
            # une seule position : chaque cellule n'y a qu'une entrée, le premier tour est exact
        # rapide qui ressort : matière sous la surface vue, mais la vraie surface (``surface``) : un creux qui touche
        # la surface ``r`` (coupe qui n'en est pas ressortie, puis surface abaissée jusqu'à lui) a déjà enlevé la
        # matière jusqu'à son bas. Avant : ``r`` seule, fausse alerte pour un rapide qui redescend dans une colonne
        # ainsi vidée (figurine : 4 rapides). La carte ``r`` ne change pas.
        top = r0.copy()
        if self.holes_a is not None:
            ha, hb = self.holes_a[:, cell_s], self.holes_b[:, cell_s]
            touch = (ha < hb) & (hb >= r0[None, :] - EPS)
            top = np.minimum(top, np.where(touch, ha, np.inf).min(axis=0))
        hit = rapid[pe_s] & conn & (smin_s < np.minimum(seen, top) - tolerance)
        buried = rapid[pe_s] & ~conn & (sb_s - smin_s > tolerance)
        got = None
        if buried.any() and buried_record is not None:
            got = self._buried_hits(np.nonzero(buried)[0], starts, first, cell_s, sb_s, smin_s, tolerance,
                                    rapid[pe_s])
            if got is None and halves():  # trop de paires : en deux moitiés dans l'ordre
                return
        if hit.any():  # avant les cartes : un arrêt entre les deux ne perd pas le rapide
            record(np.unique(pe_s[hit]))
        if got is not None and len(got):
            buried_record(np.unique(pe_s[got]))
        dflat[cells] = np.minimum(dflat[cells], np.minimum.reduceat(smin_s, starts))
        if self.floor is not None:  # dans l'intervalle plein extérieur de la pièce seulement
            pflat, uflat = self.deep_part.reshape(-1), self.under.reshape(-1)
            pflat[cells] = np.minimum(pflat[cells], np.minimum.reduceat(sp[order], starts))
            self._note_under(uflat, self.under_lo.reshape(-1), self.under_hi.reshape(-1), cells, starts, first, sb_s,
                             pen[order], split=((self.floor.reshape(-1)[cell_s] + self.part_top.reshape(-1)[cell_s]) / 2.,
                                                self.under_low_lo.reshape(-1), self.under_low_hi.reshape(-1),
                                                self.under_high_lo.reshape(-1), self.under_high_hi.reshape(-1)))
            for k in range(spi.shape[1]):
                dk, uk = self.deep_inner[k].reshape(-1), self.under_inner[k].reshape(-1)
                dk[cells] = np.minimum(dk[cells], np.minimum.reduceat(spi[order, k], starts))
                self._note_under(uk, self.under_inner_lo[k].reshape(-1), self.under_inner_hi[k].reshape(-1), cells,
                                 starts, first, sb_s, peni[order, k],
                                 split=((self.inner_lo[k].reshape(-1)[cell_s] + self.inner_hi[k].reshape(-1)[cell_s]) / 2.,
                                        self.under_inner_low_lo[k].reshape(-1), self.under_inner_low_hi[k].reshape(-1),
                                        self.under_inner_high_lo[k].reshape(-1),
                                        self.under_inner_high_hi[k].reshape(-1)))
        rflat[cells] = np.minimum(rflat[cells], np.minimum.reduceat(np.where(conn, smin_s, np.inf), starts))
        self._dig(cells, cell_s, smin_s, sb_s)

    @staticmethod
    def _note_under(uflat, loflat, hiflat, cells, starts, first, sb_s, pen_s, split=None):
        """``under`` (maximum des ``pen``) et, pour ``_normal_gouge``, l'enveloppe ``[bas, haut]`` des morceaux de
        pièce enlevés (``[sortie - pen, sortie]``) : tous, pas seulement le plus long (un morceau plus court peut être
        plus loin de la surface quand le plus long rase un flanc presque parallèle au rayon). L'enveloppe majore la
        distance de chaque morceau ; la mesure reste bornée par ``under``. ``split`` : ``(milieu de l'intervalle de la
        pièce de chaque entrée, bas et haut côté plancher, bas et haut côté dessus)`` : les deux familles notées à part
        aussi (milieu de chaque morceau sous ou sur le milieu de l'intervalle)."""
        np = _np()
        cut = pen_s > 0.0
        if split is not None:  # côté plancher / côté dessus : milieu du morceau sous ou sur le milieu de l'intervalle
            mid_s = split[0]
            low_side = (sb_s - pen_s / 2.) < mid_s
            for fam, flo, fhi in ((cut & low_side, split[1], split[2]), (cut & ~low_side, split[3], split[4])):
                lo_f = np.minimum.reduceat(np.where(fam, sb_s - pen_s, np.inf), starts)
                hi_f = np.maximum.reduceat(np.where(fam, sb_s, -np.inf), starts)
                got_f = hi_f > -np.inf
                flo[cells] = np.where(got_f, np.fmin(flo[cells], lo_f), flo[cells])
                fhi[cells] = np.where(got_f, np.fmax(fhi[cells], hi_f), fhi[cells])
        lo = np.minimum.reduceat(np.where(cut, sb_s - pen_s, np.inf), starts)
        hi = np.maximum.reduceat(np.where(cut, sb_s, -np.inf), starts)
        got = hi > -np.inf
        loflat[cells] = np.where(got, np.fmin(loflat[cells], lo), loflat[cells])
        hiflat[cells] = np.where(got, np.fmax(hiflat[cells], hi), hiflat[cells])
        uflat[cells] = np.maximum(uflat[cells], np.maximum.reduceat(pen_s, starts))

    def _buried_hits(self, cand, starts, first, cell_s, sb_s, smin_s, tolerance, rapid_s):
        """Rapides qui ne ressortent pas (indices ``cand`` des entrées triées par cellule) : True si la matière
        laissée sur ``[s_min, s_sortie]`` avant eux (surface moins les creux du début du paquet et les coupes en
        avance qui les précèdent sur la cellule ; pas celles des rapides : un rapide qui avance dans la matière par
        petites bouchées reste vu) dépasse ``tolerance``. Indices des entrées touchées ; None si trop de paires
        (``PAIRS``)."""
        np = _np()
        g0 = starts[np.cumsum(first)[cand] - 1]
        counts = cand - g0
        total = int(counts.sum())
        if total > PAIRS:
            return None
        n = len(cand)
        wlo, whi = smin_s[cand], sb_s[cand]
        cid = np.repeat(np.arange(n), counts)
        src = np.repeat(g0, counts) + (np.arange(total) - np.repeat(np.cumsum(counts) - counts, counts))
        feed = ~rapid_s[src]
        ids, a, b = [cid[feed]], [smin_s[src][feed]], [sb_s[src][feed]]
        if self.holes_a is not None:
            c = cell_s[cand]
            for k in range(self.holes_a.shape[0]):
                ids.append(np.arange(n))
                a.append(self.holes_a[k, c])
                b.append(self.holes_b[k, c])
        ids, a, b = np.concatenate(ids), np.concatenate(a), np.concatenate(b)
        a, b = np.maximum(a, wlo[ids]), np.minimum(b, whi[ids])
        keep = a < b
        covered = _covered(n, ids[keep], a[keep], b[keep])
        return cand[(whi - wlo) - covered > tolerance]

    def _dig(self, cells, cell_s, smin_s, sb_s):
        """Creux : intervalles enlevés sous la surface ``r`` (entrées qui ne ressortent pas), réunis par cellule,
        rognés à la surface du moment ; au plus ``HOLES`` par cellule (au-delà, les plus petits sont oubliés : de
        la matière supposée, côté sûr)."""
        np = _np()
        rflat = self.r.reshape(-1)
        grp = np.cumsum(np.concatenate([[True], cell_s[1:] != cell_s[:-1]])) - 1
        rcell = rflat[cells]
        keep = smin_s < rcell[grp] - EPS
        if not keep.any() and self.holes_a is None:
            return
        if self.holes_a is None:
            self.reserve_holes()
        ha, hb = self.holes_a, self.holes_b
        old_a, old_b = ha[:, cells], hb[:, cells]  # (couches, cellules)
        live = old_a < old_b
        if not keep.any():
            clipped = live & (old_b > rcell[None, :])
            if not clipped.any():
                return
        c = np.concatenate([cell_s[keep], np.broadcast_to(cells, old_a.shape)[live]])
        a = np.concatenate([smin_s[keep], old_a[live]])
        b = np.concatenate([np.minimum(sb_s[keep], self.radius + 1.0), old_b[live]])
        ha[:, cells], hb[:, cells] = np.inf, -np.inf
        if not len(c):
            return
        c, a, b = _merge(c, a, b)
        rc = rflat[c]
        ok = a < rc - EPS
        c, a, b = c[ok], a[ok], np.minimum(b[ok], rc[ok])
        if not len(c):
            return
        touch = b >= rc[ok] - EPS
        order = np.lexsort((-(b - a), ~touch, c))  # par cellule : celui qui touche la surface, puis les plus grands
        c, a, b = c[order], a[order], b[order]
        first = np.ones(len(c), dtype=bool)
        first[1:] = c[1:] != c[:-1]
        idx = np.arange(len(c))
        rank = idx - np.maximum.accumulate(np.where(first, idx, 0))
        k = rank < ha.shape[0]
        ha[rank[k], c[k]] = a[k]
        hb[rank[k], c[k]] = b[k]

    @staticmethod
    def _inside_margin(profile, s, dx, sd, cd, dy, h):
        """``_inside`` et la hauteur du point au-dessus du dessous de la fraise (``_peak``), d'un seul calcul."""
        np = _np()
        rt = profile.radius
        q = np.sqrt(dx * dx + (s * sd - dy) ** 2)
        margin = s * cd - h - profile.lift(np.minimum(q, rt))
        return (q <= rt + 1e-9) & (margin >= -1e-12), margin

    @staticmethod
    def _inside(profile, s, dx, sd, cd, dy, h):
        """Point ``s`` du rayon dans la fraise (solide convexe, profil ``profile``)."""
        np = _np()
        rt = profile.radius
        q = np.sqrt(dx * dx + (s * sd - dy) ** 2)
        return (q <= rt + 1e-9) & (s * cd - h >= profile.lift(np.minimum(q, rt)) - 1e-12)

    @staticmethod
    def _missed(profile, S, M, rows, dx, sd, cd, dy, h):
        """Rayons ``rows`` dont aucun échantillon (``S``, croissants ; ``M`` : leur hauteur au-dessus du dessous de
        la fraise, ``_inside_margin``) n'est dans la fraise mais qui la traversent entre deux d'entre eux : ``(rayons,
        point le plus enfoncé, échantillon d'avant lui)``. Cette hauteur est concave le long du rayon (``_peak``) :
        son maximum est entre les voisins du meilleur échantillon, et les cordes des échantillons voisins, prolongées,
        la majorent (rayon écarté sans recherche quand ce majorant est sous zéro : la plupart des rayons du cylindre
        de la fraise passent à côté du cône)."""
        np = _np()
        n = S.shape[1]
        # majorant sur [S_j, S_j+1] : corde d'avant prolongée jusqu'à S_j+1, corde d'après jusqu'à S_j (infini au bout
        # ou entre deux échantillons confondus) ; calculé sur tout le paquet (tranches contiguës, sans copie indexée)
        dS = S[:, 1:] - S[:, :-1]
        with np.errstate(divide="ignore", invalid="ignore"):
            D = np.where(dS > 1e-9, (M[:, 1:] - M[:, :-1]) / dS, np.nan)
        up = np.full(dS.shape, np.inf)
        down = np.full(dS.shape, np.inf)
        up[:, 1:] = M[:, 1:-1] + D[:, :-1] * dS[:, 1:]
        down[:, :-1] = M[:, 1:-1] - D[:, 1:] * dS[:, :-1]
        ok = (np.isnan(up) | (up >= -1e-9)) & (np.isnan(down) | (down >= -1e-9))
        c = np.nonzero(ok[rows].any(axis=1))[0]
        Sr, Mr = S[rows[c]], M[rows[c]]
        i = np.arange(len(c))
        best = np.argmax(Mr, axis=1)
        sl, sr = Sr[i, np.maximum(best - 1, 0)], Sr[i, np.minimum(best + 1, n - 1)]
        args = tuple(v[rows[c]] for v in (dx, sd, cd, dy, h))
        peak = RadialStock._peak(profile, *args, sl, sr)
        got = RadialStock._inside(profile, peak, *args)
        Sr, peak = Sr[got], peak[got]
        before = Sr[np.arange(len(peak)), np.maximum((Sr < peak[:, None]).sum(axis=1) - 1, 0)]
        return rows[c[got]], peak, before

    @staticmethod
    def _peak(profile, dx, sd, cd, dy, h, lo, hi):
        """Point du rayon le plus enfoncé dans la fraise sur ``[lo, hi]`` (dans son cylindre) : maximum de la hauteur
        du point au-dessus du dessous de la fraise, concave (dessous convexe et croissant avec la distance à l'axe,
        distance convexe le long du rayon) ; section dorée. Dedans s'il y a un point du rayon dans la fraise."""
        np = _np()
        rt = profile.radius

        def margin(s):
            q = np.sqrt(dx * dx + (s * sd - dy) ** 2)
            return s * cd - h - profile.lift(np.minimum(q, rt))

        g = (math.sqrt(5.0) - 1.0) / 2.0
        a, b = np.asarray(lo, dtype=float), np.asarray(hi, dtype=float)
        c, d = b - g * (b - a), a + g * (b - a)
        fc, fd = margin(c), margin(d)
        for _ in range(PEAK):
            left = fc >= fd  # maximum dans [a, d]
            a, b = np.where(left, a, c), np.where(left, d, b)
            new = np.where(left, b - g * (b - a), a + g * (b - a))
            fn = margin(new)
            c, d, fc, fd = (np.where(left, new, d), np.where(left, c, new), np.where(left, fn, fd),
                            np.where(left, fc, fn))
        return np.where(fc >= fd, c, d)

    @staticmethod
    def _last_inside(profile, smin, sb, dx, sd, cd, dy, h):
        """Sortie du rayon de la fraise (solide convexe : dedans sur [s_min, sortie]) : ``sb`` (sortie du cylindre)
        s'il y est, sinon par la sphère (boule) ou par dichotomie entre ``s_min`` et ``sb`` (borne haute)."""
        np = _np()
        out = sb.copy()
        k = np.nonzero(~RadialStock._inside(profile, sb, dx, sd, cd, dy, h))[0]
        a, b = smin[k], sb[k]
        dx, sd, cd, dy, h = dx[k], sd[k], cd[k], dy[k], h[k]
        if profile.kind == "ball":  # sortie par la sphère : seconde racine de |P(s) - centre| = rayon
            rt = profile.radius
            c = h + rt
            half = sd * dy + cd * c
            disc = half * half - (dy * dy + c * c + dx * dx - rt * rt)
            out[k] = np.clip(half + np.sqrt(np.maximum(disc, 0.0)), a, b)
            return out
        for _ in range(BISECT):
            m = (a + b) / 2.0
            im = RadialStock._inside(profile, m, dx, sd, cd, dy, h)
            a = np.where(im, m, a)
            b = np.where(im, b, m)
        out[k] = b  # borne haute : la surface descend dès que la fraise peut l'atteindre (« ressort » à 1e-6 près)
        return out

    @staticmethod
    def _first_inside(profile, dx, sd, cd, dy, h, sa, sb, lo):
        """Premier point du rayon dans la fraise (profil quelconque, solide convexe) : échantillons entre ``lo``
        (plan du bout) et le plan à la hauteur de la partie droite, puis dichotomie (une entrée par élément)."""
        np = _np()
        rt = profile.radius
        top = float(profile.lift(np.array([rt]))[0])
        hi = np.minimum(np.maximum(sa, (h + top) / cd), sb)
        hi = np.maximum(hi, lo)

        def inside(s, dx, sd, cd, dy, h):
            return RadialStock._inside(profile, s, dx, sd, cd, dy, h)

        f = np.linspace(0.0, 1.0, SAMPLES)
        S = lo[:, None] + (hi - lo)[:, None] * f
        ins, M = RadialStock._inside_margin(profile, S, dx[:, None], sd[:, None], cd[:, None], dy[:, None], h[:, None])
        found = ins.any(axis=1)
        first = np.argmax(ins, axis=1)
        smin = lo.copy()
        k = np.nonzero(first > 0)[0]  # dedans dès le plan du bout : ``lo`` (pas de dichotomie)
        b, a = S[k, first[k]], S[k, first[k] - 1]
        miss = np.nonzero(~found)[0]
        if len(miss):
            # aucun échantillon dedans : le rayon peut ne traverser la fraise qu'entre deux d'entre eux (cône long et
            # fin, 28 mm pour 8 échantillons : 0,7 mm traversés sur la figurine, coupe perdue puis remontée vue dans
            # la matière ; boule ou torique effleurée près du bord) ; l'entrée est entre l'échantillon d'avant et son
            # point le plus enfoncé
            m, peak, before = RadialStock._missed(profile, S, M, miss, dx, sd, cd, dy, h)
            found[m] = True
            k = np.concatenate([k, m])
            b, a = np.concatenate([b, peak]), np.concatenate([a, before])
        dx, sd, cd, dy, h = dx[k], sd[k], cd[k], dy[k], h[k]
        for _ in range(BISECT):
            m = (a + b) / 2.0
            im = inside(m, dx, sd, cd, dy, h)
            b = np.where(im, m, b)
            a = np.where(im, a, m)
        smin[k] = b
        return smin, found

    # -- mouvements ---------------------------------------------------------------------------------------------

    def sweep_states(self, states, profile, tolerance=0.02, resume=False, on_done=None):
        """Balaye une suite d'états machine ``(rapide, (X, dy, h, φ))`` (le premier fixe la position), interpolés
        linéairement comme la machine (X, Y, Z, A ensemble), par pas de la moitié d'une cellule. Retourne le nombre
        de rapides dans la matière (comptés aussi dans ``rapid_hits`` ; ceux qui n'enlèvent de la matière que sous
        la surface : dans ``buried_hits``, pas dans le retour). ``resume`` : le premier état est la fin d'un
        balayage précédent, déjà coupé (suite par tranches : le recouper abaisserait des cellules en plus).
        ``on_done(n)`` : appelé après chaque tranche avec le nombre d'états balayés (avancement, C136 b)."""
        np = _np()
        states = list(states)
        if not states:
            return 0
        R = self.radius
        step = min(self.res_x, self.res_t * R) / 2.0
        B = np.array([s for _r, s in states], dtype=float).reshape(-1, 4)
        bad = np.nonzero(~np.isfinite(B).all(axis=1))[0]
        if len(bad):  # G-code abîmé (NaN, infini) : Y ou A non fini donnait des colonnes hors de la carte
            raise UserError("4-axis material check: move {n} has a coordinate that is not a number (NaN or infinite): recompute the operation", n=int(bad[0]) + 1)  # noqa: E501
        rapid = np.array([r for r, _s in states], dtype=bool)
        A = np.concatenate([B[:1], B[:-1]])  # mouvement i : état i - 1 -> état i ; le premier : sur place
        xlo, xhi = self.xs[0] - profile.radius - self.res_x, self.xs[-1] + profile.radius + self.res_x
        span = np.maximum(np.maximum(np.abs(B[:, 0] - A[:, 0]), np.abs(B[:, 1] - A[:, 1])),
                          np.maximum(np.abs(B[:, 2] - A[:, 2]), np.abs(B[:, 3] - A[:, 3]) * R))
        n = np.maximum(np.ceil(span / step), 1).astype(np.int64)
        skip = (np.minimum(A[:, 2], B[:, 2]) >= R) | (np.maximum(A[:, 0], B[:, 0]) < xlo) | \
            (np.minimum(A[:, 0], B[:, 0]) > xhi)
        skip[0] = resume
        n[skip] = 0
        end = np.cumsum(n)
        hit = np.zeros(len(n), dtype=bool)
        bur = np.zeros(len(n), dtype=bool)
        hits0 = self.rapid_hits
        total = int(end[-1])
        for q0 in range(0, total, CHUNK):
            q = np.arange(q0, min(q0 + CHUNK, total), dtype=np.int64)
            seg = np.searchsorted(end, q, "right")
            k = q - (end[seg] - n[seg]) + 1
            a, b = A[seg], B[seg]
            P = a + (b - a) * (k / n[seg])[:, None]

            def record(done, P=P, seg=seg):
                if self.rapid_hit_at is None:
                    self.rapid_hit_at = tuple(float(v) for v in P[done[0]])
                segs = np.unique(seg[done])
                fresh = segs[~hit[segs]]  # un rapide compté une fois
                hit[fresh] = True
                self.rapid_hits += len(fresh)
                self.buried_hits -= int(bur[fresh].sum())  # vu d'abord sous la surface : compté ici seulement

            def buried(done, P=P, seg=seg):
                segs = np.unique(seg[done])
                fresh = segs[~hit[segs] & ~bur[segs]]
                if len(fresh) and self.buried_hit_at is None:
                    self.buried_hit_at = tuple(float(v) for v in P[done[np.isin(seg[done], fresh)][0]])
                bur[fresh] = True
                self.buried_hits += len(fresh)

            if on_done is not None:  # mouvements finis avant cette tranche
                on_done(int(seg[0]))
            win = self._windows(P[:, 0], P[:, 1], P[:, 2], P[:, 3], profile)
            if win is None:
                continue
            # morceaux d'environ ``BATCH`` cellules candidates, calculés à plusieurs (numpy rend la main pendant
            # ses calculs) contre la carte du début de la vague, puis appliqués dans l'ordre
            cnt = win[8]
            group = (np.cumsum(cnt) - cnt) // BATCH
            edges = np.concatenate([[0], np.nonzero(group[1:] != group[:-1])[0] + 1, [len(cnt)]]).tolist()
            pieces = list(zip(edges[:-1], edges[1:]))
            waves = [pieces[w0:w0 + WORKERS] for w0 in range(0, len(pieces), WORKERS)]
            # carte graphique (si voulue) : mêmes vagues que le CPU ; la suivante est envoyée avant d'appliquer
            # celle-ci (contre la surface d'avant, plus haute : sur-ensemble trié par ``_gpu_wave``)
            gpu = self._gpu_submit(win, waves[0], profile) if self._gpu_wanted(win) else None
            for wi, wave in enumerate(waves):
                res = self._gpu_fetch(gpu) if gpu is not None else None
                gpu = None
                if res is not None and wi + 1 < len(waves):
                    gpu = self._gpu_submit(win, waves[wi + 1], profile)
                if res is not None:
                    got = [self._gpu_wave(res, win, wave[0][0], wave[-1][1])]
                else:
                    got = [self._cells(win, wave[0][0], wave[0][1], profile)] if len(wave) == 1 else \
                        self._parallel(win, wave, profile)
                pe, cell, sb, smin, sp, pen, spi, peni = (np.concatenate([g[i] for g in got]) for i in range(8))
                self._apply(pe, cell, sb, smin, sp, pen, spi, peni, rapid[seg], tolerance, record, buried)
        if on_done is not None:
            on_done(len(states))
        return self.rapid_hits - hits0

    def _parallel(self, win, wave, profile):
        """``_cells`` des morceaux de ``wave`` dans les fils ; attend par petits pas (« Arrêter » et l'horloge de
        l'interface passent entre deux). Calcul arrêté : les morceaux pas commencés sont abandonnés, on attend la
        fin de ceux en cours (ils lisent la carte)."""
        from concurrent.futures import wait

        futures = []
        try:
            for a, b in wave:
                futures.append(_pool().submit(self._cells, win, a, b, profile))
            pending = set(futures)
            while pending:
                _done, pending = wait(pending, timeout=WAIT_S)
            return [f.result() for f in futures]
        finally:
            for f in futures:
                f.cancel()
            wait(futures)

    def sweep_moves(self, moves, profile, tolerance=0.02):
        """Mouvements déroulés de ``rotary`` / ``wrap`` (``(kind, x, y, z[, dy])``) : φ = y / R, h = R + z."""
        R = self.radius
        states = [(m[0] == "rapid", (m[1], m[4] if len(m) > 4 else 0.0, R + m[3], m[2] / R)) for m in moves]
        return self.sweep_states(states, profile, tolerance)

    # -- comparaison avec la pièce ------------------------------------------------------------------------------

    def part_intervals(self, shapes, center, deflection=0.005):
        """``(rayon, plancher, (bas, haut))`` : ``part_radius(..., with_floor=True)`` et, du même passage, les
        intervalles pleins de la pièce plus bas que le plancher sur le même rayon (sous un surplomb), réunis entre
        formes, en couches (le plus haut d'abord) x cellules, NaN : aucun."""
        np = _np()
        found = []
        part, floor = self.part_radius(shapes, center, deflection, True, inner=found)
        shape = (0,) + self.r.shape
        if not found:
            return part, floor, (np.zeros(shape), np.zeros(shape))
        c, a, b = (np.concatenate([f[i] for f in found]) for i in range(3))
        c, a, b = _merge(c, a, b)
        # plusieurs formes : un intervalle réuni qui touche l'intervalle extérieur le prolonge vers l'axe
        floor = floor.copy()
        flat = floor.reshape(-1)
        fl = flat[c]
        joins = np.isfinite(fl) & (b >= fl - EPS) & (a < fl)
        np.minimum.at(flat, c[joins], a[joins])
        fl = flat[c]
        ok = np.isfinite(fl) & (fl > 0.0) & (b < fl - EPS)
        c, a, b = c[ok], a[ok], b[ok]
        if not len(c):
            return part, floor, (np.zeros(shape), np.zeros(shape))
        order = np.lexsort((-b, c))
        c, a, b = c[order], a[order], b[order]
        first = np.ones(len(c), dtype=bool)
        first[1:] = c[1:] != c[:-1]
        idx = np.arange(len(c))
        rank = idx - np.maximum.accumulate(np.where(first, idx, 0))
        lo = np.full((int(rank.max()) + 1, self.r.size), np.nan)
        hi = lo.copy()
        lo[rank, c], hi[rank, c] = a, b
        return part, floor, (lo.reshape((-1,) + self.r.shape), hi.reshape((-1,) + self.r.shape))

    def part_radius(self, shapes, center, deflection=0.005, with_floor=False, inner=None):
        """Rayon de la pièce sur chaque cellule (NaN hors de la pièce) : section de sa triangulation par le
        demi-plan de chaque angle. ``with_floor`` : ``(rayon, plancher)``, plancher = rayon intérieur de
        l'intervalle plein extérieur (deuxième traversée en partant de l'extérieur, faces de solides qui se touchent
        passées ; 0 si une seule : pleine jusqu'à l'axe ; NaN hors de la pièce). Plusieurs formes : réunion de leurs
        intervalles extérieurs qui se touchent ou se chevauchent (des solides qui se chevauchent dans une même
        forme ne sont pas démêlés). ``inner`` (liste, avec ``with_floor``) : reçoit ``(cellules, bas, haut)`` de tous
        les intervalles pleins trouvés (``part_intervals``)."""
        np = _np()
        if with_floor and len(shapes) > 1:  # chaque forme, puis réunion des intervalles qui se touchent ou mordent
            got = [self.part_radius([s], center, deflection, True, inner) for s in shapes]
            tops = np.stack([np.where(np.isfinite(t), t, -np.inf) for t, _f in got])
            floors = np.stack([f for _t, f in got])
            k = np.argmax(tops, axis=0)[None]
            top = np.take_along_axis(tops, k, axis=0)[0]
            fl = np.take_along_axis(floors, k, axis=0)[0]
            for _ in range(len(shapes)):
                joins = (tops >= fl - 1e-6) & (floors < fl)
                fl = np.where(joins.any(axis=0), np.min(np.where(joins, floors, np.inf), axis=0), fl)
            return np.where(np.isfinite(top), top, np.nan), np.where(np.isfinite(top), fl, np.nan)
        A, B, C = sim._triangles(shapes, deflection)
        cy, cz = center
        out = np.full(self.r.shape, np.nan)
        floor = np.full(self.r.shape, np.nan)
        if not len(A):
            return (out, floor) if with_floor else out
        X = np.stack([A[:, 0], B[:, 0], C[:, 0]], axis=1)
        Y = np.stack([A[:, 1], B[:, 1], C[:, 1]], axis=1) - cy
        Z = np.stack([A[:, 2], B[:, 2], C[:, 2]], axis=1) - cz
        normal = np.cross(B - A, C - A) if with_floor else None  # sens des faces (triangulation orientée)
        nx = len(self.xs)
        for j, t in enumerate(self.ts.tolist()):
            c, s = math.cos(t), math.sin(t)
            yr = Y * c - Z * s  # le rayon de l'angle t amené au sommet (+Z)
            zr = Y * s + Z * c
            keep = (yr.min(axis=1) <= 0.0) & (yr.max(axis=1) >= 0.0) & (zr.max(axis=1) > 0.0)
            if not keep.any():
                continue
            xk, yk, zk = X[keep], yr[keep], zr[keep]
            px, pz = [], []
            for a, b in ((0, 1), (1, 2), (2, 0)):
                ya, yb = yk[:, a], yk[:, b]
                den = np.where(ya != yb, ya - yb, 1.0)
                u = np.where(ya != yb, ya / den, 0.0)
                ok = ((ya <= 0) & (yb >= 0)) | ((ya >= 0) & (yb <= 0))
                px.append(np.where(ok, xk[:, a] + (xk[:, b] - xk[:, a]) * u, np.nan))
                pz.append(np.where(ok, zk[:, a] + (zk[:, b] - zk[:, a]) * u, np.nan))
            px, pz = np.stack(px, axis=1), np.stack(pz, axis=1)
            lo_i = np.nanargmin(np.where(np.isnan(px), np.inf, px), axis=1)
            hi_i = np.nanargmax(np.where(np.isnan(px), -np.inf, px), axis=1)
            rows = np.arange(len(px))
            x1, z1, x2, z2 = px[rows, lo_i], pz[rows, lo_i], px[rows, hi_i], pz[rows, hi_i]
            good = np.isfinite(x1) & np.isfinite(x2)
            x1, z1, x2, z2 = x1[good], z1[good], x2[good], z2[good]
            i_lo = np.searchsorted(self.xs, x1, "left")
            i_hi = np.searchsorted(self.xs, x2, "right")
            counts = np.maximum(i_hi - i_lo, 0)
            if not counts.sum():
                continue
            seg = np.repeat(np.arange(len(x1)), counts)
            idx = np.arange(counts.sum()) - np.repeat(np.cumsum(counts) - counts, counts) + i_lo[seg]
            span = np.where(x2 - x1 > 1e-12, x2 - x1, 1.0)[seg]
            zz = z1[seg] + (z2[seg] - z1[seg]) * (self.xs[idx] - x1[seg]) / span
            col = np.full(nx, -np.inf)
            np.maximum.at(col, idx, zz)
            if with_floor:
                facing = (normal[keep][good] @ np.array([0.0, s, c]) > 0.0)[seg]
                floor[:, j] = np.where(np.isfinite(col), self._floor_of(nx, idx, zz, facing), np.nan)
                if inner is not None:
                    rows, lo, hi = self._intervals_of(nx, idx, zz, facing)
                    inner.append((rows * len(self.ts) + j, lo, hi))
            col[~np.isfinite(col)] = np.nan
            out[:, j] = np.fmax(out[:, j], col)
        return (out, floor) if with_floor else out

    @staticmethod
    def _floor_of(nx, idx, zz, facing):
        """Plancher de chaque ligne ``idx`` (0..nx-1) d'après ses traversées (rayon ``zz``, face tournée vers
        l'extérieur du rayon : ``facing``) : en descendant depuis l'extérieur, on entre dans un solide par une face
        tournée vers l'extérieur, on en sort par l'autre ; plancher = rayon où l'on n'est plus dans aucun solide.
        Traversées confondues (à 1e-6 près) : celles de même sens comptent une fois (arête commune à deux
        triangles), une entrée et une sortie s'annulent (faces de deux solides qui se touchent). Pas de sortie, ou
        sens incohérents : 0 (pleine jusqu'à l'axe)."""
        np = _np()
        out = np.zeros(nx)
        got = RadialStock._crossings(nx, idx, zz, facing)
        if got is None:
            return out
        cidx, cz, first, depth, bad = got
        cand = np.full(nx, -np.inf)
        np.maximum.at(cand, cidx, np.where((depth == 0) & ~first, cz, -np.inf))
        return np.where(np.isfinite(cand) & ~bad, cand, 0.0)

    @staticmethod
    def _intervals_of(nx, idx, zz, facing):
        """Tous les intervalles pleins de chaque ligne (mêmes règles que ``_floor_of``) : ``(lignes, bas, haut)`` ;
        le dernier sans sortie descend jusqu'à l'axe (bas 0) ; lignes aux sens incohérents : aucun."""
        np = _np()
        got = RadialStock._crossings(nx, idx, zz, facing)
        if got is None:
            return np.zeros(0, dtype=np.int64), np.zeros(0), np.zeros(0)
        cidx, cz, first, depth, bad = got
        prev = np.zeros(len(depth), dtype=depth.dtype)
        prev[1:] = depth[:-1]
        prev[first] = 0
        start = (depth > 0) & (prev == 0)
        end = (depth == 0) & (prev > 0)
        k = np.nonzero(start | end)[0]
        is_start = start[k]
        nxt_end = np.zeros(len(k), dtype=bool)
        nxt_end[:-1] = end[k[1:]] & (cidx[k[1:]] == cidx[k[:-1]])
        lo = np.zeros(len(k))
        lo[:-1] = np.where(nxt_end[:-1], cz[k[1:]], 0.0)
        sel = is_start & ~bad[cidx[k]]
        return cidx[k][sel].astype(np.int64), lo[sel], cz[k][sel]

    @staticmethod
    def _crossings(nx, idx, zz, facing):
        """Traversées de chaque ligne en descendant depuis l'extérieur : ``(lignes, rayons, premières, solides
        traversés après chacune, lignes incohérentes)`` ; None si aucune."""
        np = _np()
        pos = zz > 0.0
        idx, zz, facing = idx[pos], zz[pos], facing[pos]
        if not len(zz):
            return None
        order = np.lexsort((-zz, idx))
        idx, zz, facing = idx[order], zz[order], facing[order]
        new = np.ones(len(zz), dtype=bool)
        new[1:] = (idx[1:] != idx[:-1]) | (zz[:-1] - zz[1:] > 1e-6)
        starts = np.nonzero(new)[0]
        net = (np.maximum.reduceat(facing.astype(np.int64), starts)
               - np.maximum.reduceat((~facing).astype(np.int64), starts))
        cidx, cz = idx[starts], zz[starts]
        keep = net != 0
        cidx, cz, net = cidx[keep], cz[keep], net[keep]
        if not len(net):
            return None
        first = np.ones(len(net), dtype=bool)
        first[1:] = cidx[1:] != cidx[:-1]
        group = np.cumsum(first) - 1
        net = net * net[first][group]  # triangulation retournée : la première traversée est une entrée
        run = np.cumsum(net)
        depth = run - (run - net)[first][group]  # solides traversés, ligne par ligne
        bad = np.zeros(nx, dtype=bool)
        np.logical_or.at(bad, cidx, depth < 0)
        return cidx, cz, first, depth, bad

    def compare(self, part, tolerance=0.02, lateral=sim.WALL_TOLERANCE, triangles=None):
        """Entaille et reste (comme ``sim.compare``) ; ``gouge_at`` / ``leftover_at`` en (X, θ, rayon de la
        pièce). À ``lateral`` mm près (parois) : l'entaille se mesure contre le rayon le plus bas de la pièce, le
        reste contre le plus haut (une lamelle au pied d'une paroi raide ne vaut pas la hauteur de la paroi).
        Avec la pièce donnée avant le balayage (``set_part``) : entaille contre ``deep_part``, et ``under`` ; sinon
        contre ``deep`` (pièce pleine depuis l'axe). Intervalles plus bas de la pièce (``set_part(..., inner)``) :
        entaille de même (à ``lateral`` près contre les dessus voisins compris dans l'intervalle), et matière laissée
        dans les creux entre deux intervalles (``hidden_leftover_*`` : épaisseur sur le dessus de l'intervalle du
        bas ou sous celui du haut)."""
        np = _np()
        on_part = np.isfinite(part)
        report = {"part_cells": int(on_part.sum()), "gouge_max": 0.0, "gouge_cells": 0, "gouge_at": None,
                  "leftover_max": 0.0, "leftover_mean": 0.0, "leftover_at": None,
                  "hidden_leftover_max": 0.0, "hidden_leftover_cells": 0, "hidden_leftover_at": None}
        if not on_part.any():
            return report
        low = np.where(on_part, part, np.inf)
        high = np.where(on_part, part, -np.inf)
        ki = int(math.ceil(lateral / self.res_x - 1e-9))
        kj = int(math.ceil(lateral / (self.res_t * self.radius) - 1e-9))
        base_low, base_high = low.copy(), high.copy()

        def shift(base, di, dj, fill):
            shifted = np.roll(np.roll(base, di, axis=0), dj, axis=1)
            if di > 0:
                shifted[:di] = fill
            elif di < 0:
                shifted[di:] = fill
            if not self.full_turn:
                if dj > 0:
                    shifted[:, :dj] = fill
                elif dj < 0:
                    shifted[:, dj:] = fill
            return shifted

        for di in range(-ki, ki + 1):
            for dj in range(-kj, kj + 1):
                if di or dj:
                    low = np.minimum(low, shift(base_low, di, dj, np.inf))
                    high = np.maximum(high, shift(base_high, di, dj, -np.inf))
        deep = self.deep if self.deep_part is None else self.deep_part
        gouge = np.where(on_part & np.isfinite(low), low - deep, -np.inf)
        # parts de l'entaille et morceau du rayon enlevé dans la pièce pour chacune (bas, haut ; NaN : inconnu)
        # plancher et dessus de l'intervalle de la pièce qui contient le morceau (bornes de la distance à la surface)
        nan = np.full(part.shape, np.nan)
        # et rayon de la pièce montré (``gouge_at``) si cette part donne l'entaille
        parts = [(gouge, deep, np.where(on_part, part, np.nan), nan, part, low)]
        if self.under is not None:  # fraise sous la pièce ou dedans : matière de la pièce enlevée sur le rayon
            parts += self._under_parts(on_part, self.under, self.under_lo, self.under_hi, self.under_low_lo,
                                       self.under_low_hi, self.under_high_lo, self.under_high_hi, self.floor, part, low)
            gouge = np.where(on_part, np.maximum(gouge, self.under), -np.inf)
        where = low  # rayon de la pièce montré pour chaque cellule
        if self.inner_hi is not None:
            tops = [base_high] + [np.where(np.isfinite(t), t, -np.inf) for t in self.inner_hi]
            for k in range(len(self.inner_hi)):
                top, fl = self.inner_hi[k], self.inner_lo[k]
                lowk = np.where(np.isfinite(top), top, np.inf)
                for di in range(-ki, ki + 1):
                    for dj in range(-kj, kj + 1):
                        if di or dj:
                            for t in tops:
                                cand = shift(t, di, dj, -np.inf)
                                ok = (cand >= fl - 1e-9) & (cand <= top)
                                lowk = np.where(ok, np.minimum(lowk, cand), lowk)
                with np.errstate(invalid="ignore"):  # inf - inf hors de l'intervalle : écarté par ``where``
                    gk = np.where(np.isfinite(top), np.maximum(lowk - self.deep_inner[k], self.under_inner[k]),
                                  -np.inf)
                    parts.append((np.where(np.isfinite(top), lowk - self.deep_inner[k], -np.inf),
                                  self.deep_inner[k], top, nan, top, lowk))
                    parts += self._under_parts(np.isfinite(top), self.under_inner[k], self.under_inner_lo[k],
                                               self.under_inner_hi[k], self.under_inner_low_lo[k],
                                               self.under_inner_low_hi[k], self.under_inner_high_lo[k],
                                               self.under_inner_high_hi[k], fl, top, lowk)
                where = np.where(gk > gouge, lowk, where)
                gouge = np.maximum(gouge, gk)
        if triangles is not None and np.max(gouge) > tolerance:
            gouge, where = self._normal_gouge(gouge, parts, triangles, tolerance, where)
        gmax = float(np.max(gouge))
        if gmax > tolerance:
            i, j = np.unravel_index(int(np.argmax(gouge)), gouge.shape)
            report.update(gouge_max=gmax, gouge_cells=int((gouge > tolerance).sum()),
                          gouge_at=(float(self.xs[i]), float(self.ts[j]), float(where[i, j])))
        surface = self.surface()
        self.hidden = None
        if self.inner_hi is not None:
            hidden, at = self._hidden_leftover(surface)
            self.hidden = hidden
            if hidden is not None:
                i, j = np.unravel_index(int(np.argmax(hidden)), hidden.shape)
                report.update(hidden_leftover_max=max(0.0, float(hidden[i, j])),
                              hidden_leftover_cells=int((hidden > tolerance).sum()),
                              hidden_leftover_at=(float(self.xs[i]), float(self.ts[j]), float(at[i, j])))
        diff = np.where(on_part, surface - high, np.nan)
        left = np.where(on_part, diff, -np.inf)
        i, j = np.unravel_index(int(np.argmax(left)), left.shape)
        report.update(leftover_max=max(0.0, float(left[i, j])), leftover_mean=float(np.nanmean(np.maximum(diff, 0.0))),
                      leftover_at=(float(self.xs[i]), float(self.ts[j]), float(part[i, j])))
        self.gouge = gouge
        return report

    @staticmethod
    def _under_parts(mask, under, lo, hi, llo, lhi, hlo, hhi, fl, top, shown):
        """Parts de ``_normal_gouge`` pour les morceaux enlevés sous le dessus (``under``) : leurs deux familles
        (côté plancher ``[llo, lhi]``, côté dessus ``[hlo, hhi]``) mesurées à part quand elles sont notées ; sinon
        l'enveloppe de tous ``[lo, hi]`` (comme avant). Un morceau près du dessous et un près du dessus réunis dans
        une enveloppe y mettaient l'intérieur de la paroi (figurine, oreilles : 0,06 mm notés, 0,011 réels)."""
        np = _np()
        split = np.isfinite(lhi) | np.isfinite(hhi)
        return [(np.where(mask & ~split, under, -np.inf), lo, hi, fl, top, shown),
                (np.where(mask & np.isfinite(lhi), under, -np.inf), llo, lhi, fl, top, shown),
                (np.where(mask & np.isfinite(hhi), under, -np.inf), hlo, hhi, fl, top, shown)]

    def _normal_gouge(self, gouge, parts, triangles, tolerance, where):
        """Entaille des cellules au-delà de ``tolerance`` mesurée perpendiculairement à la pièce : la plus grande
        distance à la surface (triangles exacts) des points du morceau de rayon enlevé dans la pièce, au lieu de sa
        longueur le long du rayon. Le long du rayon, une surface prise de biais (flanc attaqué par une reprise
        inclinée, presque parallèle au rayon) donne bien plus que la profondeur réelle : figurine, 0,042 mm le long
        du rayon pour 0,004 mm d'entaille. Distance échantillonnée tous les ``NORMAL_STEP`` au plus, majorée du
        demi-pas (elle varie de 1 mm au plus par mm) ; jamais plus que la mesure le long du rayon (un point du
        morceau est à moins de cette longueur de la surface). Morceau inconnu : mesure le long du rayon gardée.
        ``triangles`` : ``(A, B, C, (cy, cz))``, triangles de la pièce et centre de l'axe A. Au-delà de
        ``NORMAL_MAX_CELLS`` cellules : mesure le long du rayon (plus grande, côté sûr). Retourne aussi ``where``
        (rayon de la pièce montré), celui de la part (6e élément) qui donne l'entaille de chaque cellule."""
        np = _np()
        A, B, C, (cy, cz) = triangles
        flagged = np.argwhere(gouge > tolerance)
        if not len(A) or not len(flagged) or len(flagged) > NORMAL_MAX_CELLS:
            return gouge, where
        out, where = gouge.copy(), where.copy()
        fi, fj = flagged[:, 0], flagged[:, 1]
        new = np.full(len(flagged), -np.inf)
        at = where[fi, fj]
        for value, lo, hi, fl, tp, shown in parts:
            v = value[fi, fj]
            a, b, f0, f1 = lo[fi, fj], hi[fi, fj], fl[fi, fj], tp[fi, fj]
            known = np.isfinite(a) & np.isfinite(b) & np.isfinite(f1) & (b >= a) & (v > tolerance)
            exact = v.copy()
            if known.any():
                k = np.nonzero(known)[0]
                depth = self._depth_along(fi[k], fj[k], a[k], b[k], f0[k], f1[k], A, B, C, cy, cz)
                exact[k] = np.minimum(v[k], depth)
            exact = np.where(np.isfinite(v), exact, -np.inf)
            at = np.where(exact > new, shown[fi, fj], at)
            new = np.maximum(new, exact)
        out[fi, fj] = new
        where[fi, fj] = at
        return out, where

    def _depth_along(self, ii, jj, a, b, floor, top, A, B, C, cy, cz):
        """Plus grande distance aux triangles des points du rayon de chaque cellule ``(ii, jj)`` entre ``a`` et
        ``b`` (échantillons au plus ``NORMAL_STEP`` près, plus le demi-pas) ; ``floor`` / ``top`` : traversées de
        la pièce qui entourent le morceau sur le rayon (NaN ou <= 0 : pas de plancher), bornes de la distance."""
        np = _np()
        from scipy.spatial import cKDTree

        n = np.clip(np.ceil((b - a) / NORMAL_STEP).astype(int), 1, NORMAL_SAMPLES)
        seg = np.repeat(np.arange(len(a)), n + 1)
        f = (np.arange(len(seg)) - np.repeat(np.cumsum(n + 1) - (n + 1), n + 1)) / np.repeat(n, n + 1)
        s = a[seg] + (b - a)[seg] * f
        t = self.ts[jj[seg]]
        P = np.stack([self.xs[ii[seg]], cy + s * np.sin(t), cz + s * np.cos(t)], axis=1)
        ctr = (A + B + C) / 3.0
        rad = np.max(np.stack([np.linalg.norm(V - ctr, axis=1) for V in (A, B, C)]), axis=0)
        big = rad > NORMAL_BIG
        small = np.nonzero(~big)[0]
        fl = floor[seg]
        reach = np.minimum(top[seg] - s, np.where(np.isfinite(fl) & (fl > 0.0), s - fl, np.inf))
        best = np.full(len(P), np.inf)
        if len(small):
            tree = cKDTree(ctr[small])
            r_small = float(rad[small].max())
            # le centre d'un triangle est sur lui : distance au plus proche centre = autre borne (petite)
            near, _k = tree.query(P)
            reach = np.minimum(reach, near)
            lists = tree.query_ball_point(P, np.maximum(reach, 0.0) + r_small + 1e-6)
            cnt = np.array([len(x) for x in lists])
            if cnt.sum():
                pi = np.repeat(np.arange(len(P)), cnt)
                ti = small[np.concatenate([np.asarray(x, dtype=np.int64) for x in lists if len(x)])]
                for c0 in range(0, len(pi), 2000000):
                    q, tq = pi[c0:c0 + 2000000], ti[c0:c0 + 2000000]
                    np.minimum.at(best, q, sim._point_triangle_distance(P[q], A[tq], B[tq], C[tq]))
        for t_ in np.nonzero(big)[0]:
            np.minimum(best, sim._point_triangle_distance(P, A[t_][None], B[t_][None], C[t_][None]), out=best)
        best = np.minimum(best, np.maximum(reach, 0.0))
        half = (b - a) / (2.0 * n)
        depth = np.full(len(a), -np.inf)
        np.maximum.at(depth, seg, best)
        return depth + half

    def _hidden_leftover(self, surface):
        """Matière restée dans les creux de la pièce (entre un intervalle plein plus bas et celui du dessus) :
        longueur de matière dans le creux (îlots compris), le plus grand creux du rayon ; ``(longueurs, rayon du
        dessus de l'intervalle du bas)``, None si aucun creux."""
        np = _np()
        out = np.full(self.r.shape, -np.inf)
        at = np.full(self.r.shape, np.nan)
        flat = surface.reshape(-1)
        holes = [] if self.holes_a is None else list(zip(self.holes_a, self.holes_b))
        for k in range(len(self.inner_hi)):
            g_lo = self.inner_hi[k].reshape(-1)
            g_hi = (self.floor if k == 0 else self.inner_lo[k - 1]).reshape(-1)
            ok = np.isfinite(g_lo) & np.isfinite(g_hi) & (g_hi > g_lo)
            if not ok.any():
                continue
            top = np.minimum(flat, g_hi)
            mat = np.maximum(top - g_lo, 0.0)  # sous la surface, dans le creux, moins les creux du brut
            for a, b in holes:
                live = (a < b) & (b < flat - EPS)
                mat = mat - np.where(live, np.maximum(np.minimum(b, top) - np.maximum(a, g_lo), 0.0), 0.0)
            th = np.where(ok, mat, -np.inf).reshape(self.r.shape)
            at = np.where(th > out, self.inner_hi[k], at)
            out = np.maximum(out, th)
        if not np.isfinite(out).any():
            return None, None
        return np.where(np.isfinite(out), out, 0.0), at

    def excess(self, part, lateral=sim.WALL_TOLERANCE):
        """Matière laissée au-dessus de la pièce par cellule (mm ; NaN hors de la pièce) : surface restante moins le
        rayon le plus haut de la pièce à ``lateral`` mm près, comme le reste de ``compare`` (une lamelle au pied d'une
        paroi raide ne vaut pas la hauteur de la paroi). Carte de la reprise 4 axes (``rotary.rest4_moves``)."""
        np = _np()
        on_part = np.isfinite(part)
        base = np.where(on_part, part, -np.inf)
        high = base.copy()
        ki = int(math.ceil(lateral / self.res_x - 1e-9))
        kj = int(math.ceil(lateral / (self.res_t * self.radius) - 1e-9))
        for di in range(-ki, ki + 1):
            for dj in range(-kj, kj + 1):
                if not (di or dj):
                    continue
                shifted = np.roll(np.roll(base, di, axis=0), dj, axis=1)
                if di > 0:
                    shifted[:di] = -np.inf
                elif di < 0:
                    shifted[di:] = -np.inf
                if not self.full_turn:
                    if dj > 0:
                        shifted[:, :dj] = -np.inf
                    elif dj < 0:
                        shifted[:, dj:] = -np.inf
                high = np.maximum(high, shifted)
        return np.where(on_part, self.surface() - high, np.nan)

    def gouge_mask(self, tolerance=0.02):
        np = _np()
        g = getattr(self, "gouge", None)
        return np.zeros(self.r.shape, dtype=bool) if g is None else g > tolerance

    def display_mesh(self, center, max_facets):
        """Maillage d'affichage du brut simulé, au plus ``max_facets`` triangles : la grille (X, θ) prise une
        cellule sur ``k`` (bords gardés), pas de simplification de FreeCAD (Astra C082 : ``decimate`` gardait ses
        triangles sur l'axe et rendait la figurine en quelques centaines de grosses facettes)."""
        nx, nt = self.r.shape
        k = 1
        while -(-nx // k) * -(-nt // k) * 2 > max_facets:
            k += 1
        return self.surface_mesh(center, stride=k)

    def surface_mesh(self, center, mask=None, lift=0.0, stride=1):
        """Maillage de la matière restante dans le repère pièce (cellules de ``mask`` seulement si donné ;
        sans ``mask``, une cellule sur ``stride`` dans chaque sens, dernières lignes gardées)."""
        import Mesh

        np = _np()
        cy, cz = center

        def point(x, t, r):
            return np.stack([x, cy + r * np.sin(t), cz + r * np.cos(t)], axis=-1)

        if mask is None:
            nx, nt = self.r.shape
            ii = np.unique(np.append(np.arange(0, nx, stride), nx - 1))
            jj = np.arange(0, nt, stride) if self.full_turn else np.unique(np.append(np.arange(0, nt, stride), nt - 1))
            X, T = np.meshgrid(self.xs[ii], self.ts[jj], indexing="ij")
            top = self.surface()[np.ix_(ii, jj)]
            if self.full_turn:  # tour fermé
                X, T = np.concatenate([X, X[:, :1]], axis=1), np.concatenate([T, T[:, :1] + 2 * math.pi], axis=1)
                Rr = np.concatenate([top, top[:, :1]], axis=1)
            else:
                Rr = top
            P = point(X, T, Rr + lift)
            a, b = P[:-1, :-1].reshape(-1, 3), P[1:, :-1].reshape(-1, 3)
            c, d = P[1:, 1:].reshape(-1, 3), P[:-1, 1:].reshape(-1, 3)
        else:
            i, j = np.nonzero(mask)
            if not len(i):
                return Mesh.Mesh()
            x0, x1 = self.xs[i] - self.res_x / 2, self.xs[i] + self.res_x / 2
            t0, t1 = self.ts[j] - self.res_t / 2, self.ts[j] + self.res_t / 2
            r = self.surface()[i, j] + lift
            a, b, c, d = point(x0, t0, r), point(x1, t0, r), point(x1, t1, r), point(x0, t1, r)
        tri = np.concatenate([np.stack([a, b, c], axis=1), np.stack([a, c, d], axis=1)]).reshape(-1, 3)
        return Mesh.Mesh([tuple(q) for q in tri.tolist()])


# -- états machine depuis les opérations ------------------------------------------------------------------------


def _states(commands, start, a_deg, center, sign, index=None):
    """États ``(rapide, (X, dy, h, φ))`` des commandes G0 / G1 (A modal ; ``a_deg`` : angle avant) et arcs G2 / G3
    (plan XY, découpés par ``sim.path_segments``). Retourne ``(états, dernière position (X, Y, Z, A))`` ;
    ``index`` (liste) reçoit le numéro de la commande de chaque état."""
    cy, cz = center
    pos = list(start) if start is not None else None
    a = a_deg
    out = []

    def state(rapid, p, a):
        return rapid, (p[0], p[1] - cy, p[2] - cz, math.radians(a or 0.0) / sign)

    for n, c in enumerate(commands):
        name = c.Name.upper()
        p = c.Parameters
        if name not in ("G0", "G00", "G1", "G01", "G2", "G02", "G3", "G03"):
            continue
        if pos is None:
            pos = [p.get("X", 0.0), p.get("Y", cy), p.get("Z", cz + 1e6)]
            a = p.get("A", a)
            out.append(state(True, pos, a))
        elif name in ("G2", "G02", "G3", "G03"):
            segs, end = sim.path_segments([c], pos)
            for _rapid, _p0, p1 in segs:
                out.append(state(False, p1, a))
            pos = list(end)
        else:
            pos = [p.get("X", pos[0]), p.get("Y", pos[1]), p.get("Z", pos[2])]
            a = p.get("A", a)
            out.append(state(name in ("G0", "G00"), pos, a))
        if index is not None:
            index.extend([n] * (len(out) - len(index)))
    return out, (pos, a)


def operation_states(project, center, sign, skipped, approximations, index=False, approach_check=None, until=None):
    """États machine des opérations du job, dans l'ordre (calcul fait) : ``(libellé, profil, états, numéros)`` par
    opération ; profil None = positionnement de A (rapides, aucune coupe). Les opérations non simulées vont dans
    ``skipped``, les fraises approchées dans ``approximations`` ; ``index`` : numéro de commande de chaque état
    (sinon None). ``until`` : nom d'une opération, s'arrêter juste avant elle (reprise 4 axes). Un générateur : les
    états d'une opération ne restent en mémoire que si l'appelant les garde."""
    from . import dressups as dressupmod
    from . import holes as holesmod
    from . import indexing
    from . import operations as opsmod
    from . import wrap as wrapmod

    pos, a_deg = None, 0.0
    for obj in project.operations():
        base = dressupmod.base_operation(obj)
        if until is not None and base.Name == until:
            return
        if getattr(base, "Active", True) is False:
            continue
        rec = project.registry.get(base.Name) or {}
        if rec.get("failure_warning"):  # calcul en échec : aucun parcours valide, rien à contrôler [C158]
            skipped.append((obj.Label, Msg("no valid toolpath, skipped")))
            pos = None
            continue
        commands = obj.Path.Commands
        opsmod.path_digest(obj, commands)  # empreinte du contrôle enregistré, sans relire le G-code d'un bloc
        numbers = [] if index else None
        if indexing.is_index_op(obj):  # positionnement de A : rapides seulement
            states, (pos, a_deg) = _states(commands, pos, a_deg, center, sign, numbers)
            yield obj.Label, None, states, numbers
            continue
        if rec.get("kind") == "probe":
            skipped.append((obj.Label, Msg("probing (no cut)")))
            pos = None
            continue
        if not rec.get("tool_id"):
            skipped.append((obj.Label, Msg("unknown tool")))
            continue
        asm, tool, holder = project.library.resolve_assembly(rec["assembly_id"])
        profile, note = sim.ToolProfile.from_library_tool(tool)
        if note:
            approximations.append((obj.Label, note))
        if rec.get("kind") == "drilling" and holesmod.has_cycles(commands):
            commands = holesmod.expand_cycles(commands)
        if not wrapmod.is_wrap_op(obj) and rec.get("index_deg") not in (None, 0, 0.0):
            a_deg = rec["index_deg"] * sign  # opération indexée : A écrit par l'index qui la précède
        states, (pos, a_deg) = _states(commands, pos, a_deg, center, sign, numbers)
        if approach_check is not None:
            approach_check(obj, asm, tool, holder, states, numbers)
        yield obj.Label, profile, states, numbers


def first_approach_collisions(project, stock, center, obj, asm, tool, holder, states, numbers):
    """Check the entry through the first descent, before the cutter removes any stock.

    Chuck/tailstock: use the same cutter-shape keepout check as generation. Bodies against
    stock: conservative local remaining-radius envelope. The rest of the holder trajectory
    is still reported as not_checked; this is deliberately not a full body simulation.
    """
    from . import rotary

    if not states:
        return []
    prefix, cutting = [], False
    for i, (rapid, point) in enumerate(states):
        if cutting:
            # the first descent ends at the first rapid or the first feed move that no longer goes down
            # (a ramp turns A or moves X while descending: keep it down to its lowest point)
            if rapid or point[2] >= prefix[-1][1][2] - 1e-8:
                break
        prefix.append((rapid, point))
        cutting |= not rapid
    cy, cz = center
    moves = [("rapid" if rapid else "plunge", x, angle * stock.radius, h - stock.radius, dy)
             for rapid, (x, dy, h, angle) in prefix]
    from . import wrap as wrapmod
    zones, _notes = rotary.keepout_zones(project.machine, wrapmod.stock_x_range(project.job), stock.radius)
    events = []
    point = prefix[-1][1]
    at = (point[0], cy + point[1], cz + point[2])
    number = numbers[len(prefix) - 1] if numbers else 0
    bodies = rotary.tool_bodies(tool, asm, holder)
    try:
        cutter = rotary.make_cutter(tool)[0]
    except UserError:
        cutter = None  # unsupported cutter shapes: conservative cylinder
    try:
        rotary.check_keepout(moves, zones, stock.radius, tool.geometry.diameter / 2., bodies,
                             cutter=cutter)
    except UserError as exc:
        events.append(("clamp", obj.Label, number, at, 0., exc.params.get("zone", "chuck"),
                       "holder" if "holder" in exc.template else "cutter"))
    np = _np()
    surface = stock.surface()
    silhouette = sim.Envelope.from_assembly(asm, tool, holder)
    for above, _top, radius, role in silhouette.parts:
        if role == "cutter":
            continue
        for i, (_rapid, (x, dy, h, angle)) in enumerate(prefix):
            depth = _body_in_stock(np, stock, surface, x, dy, h + above, radius, angle)
            if depth > 0.02:
                events.append(("holder" if role == "holder" else "flute_length", obj.Label,
                               numbers[i] if numbers else i, (x, cy + dy, cz + h), depth))
                break
    return events


def _body_in_stock(np, stock, surface, x, dy, bottom, radius, phi, centers=False, holes=False):
    """Depth (mm, <= 0: clear) of the remaining stock inside a vertical tool body: cylinder of ``radius`` about the
    tool axis at ``x``, offset ``dy``, from ``bottom`` (distance above the A axis) upwards, the part turned by
    ``phi``. Each (X, angle) cell is solid from the axis to its remaining radius; same angle convention as the
    sweep (cell angle - phi, measured from the tool direction). ``centers``: a cell is taken at its centre X, as
    the sweep cuts it (a shank as wide as the cutter does not touch the wall the cutter left beside it);
    otherwise at its X nearest to the tool axis (whole cell width, more cautious). ``holes``: the material already
    removed under the surface of each cell (``RadialStock.holes_a`` / ``holes_b``) is not counted (a ray that left
    the cutter sideways keeps stock only beyond it: a shank there passes through emptied stock)."""
    dx = stock.xs - x
    half = 0. if centers else stock.res_x / 2.
    rows = np.flatnonzero(np.abs(dx) < radius + half)
    if not len(rows):
        return 0.0
    gap = np.maximum(np.abs(dx[rows]) - half, 0.)  # nearest X of each cell to the tool axis
    w = np.sqrt(np.maximum(radius * radius - gap * gap, 0.))[:, None]  # body half-width in Y over the cell
    r = surface[rows]
    d = np.mod(stock.ts[None, :] - phi + math.pi, 2. * math.pi) - math.pi
    sd, cd = np.sin(d), np.cos(d)
    # radial distances rho of the cell's ray inside the body: rho*cos(d) >= bottom, |rho*sin(d) - dy| <= w
    if bottom > 0.:
        lo = np.where(cd > 1e-12, bottom / np.where(cd > 1e-12, cd, 1.), np.inf)
    else:
        lo = np.zeros_like(cd)
    small = np.abs(sd) < 1e-12
    safe = np.where(small, 1., sd)
    s1, s2 = (dy - w) / safe, (dy + w) / safe
    band_lo = np.where(small, np.where(np.abs(dy) <= w, 0., np.inf), np.minimum(s1, s2))
    band_hi = np.where(small, np.inf, np.maximum(s1, s2))
    start = np.maximum(np.maximum(lo, band_lo), 0.)
    end = np.minimum(r, band_hi)
    depth = np.where(start < end, end - start, -np.inf)
    if holes and stock.holes_a is not None:  # emptied lengths of the ray inside the body taken off
        shape = (-1,) + stock.r.shape
        for ha, hb in zip(stock.holes_a.reshape(shape)[:, rows], stock.holes_b.reshape(shape)[:, rows]):
            gone = np.minimum(end, hb) - np.maximum(start, ha)
            depth = depth - np.where((ha < hb) & (gone > 0.), gone, 0.)
    return float(depth.max())


def is_warning(event):
    """Shank rubbing found along the path (not on the first descent): a warning, not a collision (N7 Q4)."""
    return event[0] == "flute_length" and len(event) > 5 and event[5] == "path"


def body_parts(asm, tool, holder):
    """Parts of the assembly above the flutes, ``[(height above the tip, radius, kind)]``: the shank above the
    flute length (``flute_length``) and the holder (``holder``), as in ``first_approach_collisions``."""
    silhouette = sim.Envelope.from_assembly(asm, tool, holder)
    return [(above, radius, "holder" if role == "holder" else "flute_length")
            for above, _top, radius, role in silhouette.parts if role != "cutter"]


def _range_max(values, i0, i1):
    """Max of ``values[i0:i1]`` for each pair (-inf for an empty range)."""
    np = _np()
    padded = np.append(values, -np.inf)
    i0 = np.clip(i0, 0, len(values))
    i1 = np.clip(i1, 0, len(values))
    idx = np.ravel(np.column_stack([i0, i1]))
    out = np.maximum.reduceat(padded, idx)[::2] if len(idx) else np.zeros(0)
    return np.where(i1 > i0, out, -np.inf)


def sweep_with_bodies(stock, label, states, numbers, profile, tolerance, parts, center, skip=(), on_done=None):
    """Sweep one operation (``RadialStock.sweep_states``) and check the parts above the flutes (``body_parts``)
    against the stock left at each move of the WHOLE path, not only the first descent. Returns the events
    ``(kind, label, command, tip point, depth, "path")``, the first one of each kind (none for the kinds in
    ``skip``): shank rubbing (``flute_length``) is a warning, the holder in the material a collision (user
    decision N7 Q4: refuse only on a real collision).

    Proof first: a move whose parts stay above the highest remaining stock (before the operation, all angles,
    over the X span of the move widened by the part radius) cannot touch it. The others are checked exactly
    (``_body_in_stock`` with cells at their centre X like the sweep, every ``BODY_STEP`` mm along the move) in blocks of ``BODY_BLOCK`` moves, against the
    stock swept up to the first move of the block (stock only goes away: at worst a contact reported for
    material that a move of the same block removes, re-checked at its own move before being reported)."""
    np = _np()
    states = list(states)
    n = len(states)
    kinds = {k for _a, _r, k in parts} - set(skip)
    parts = [p for p in parts if p[2] in kinds]
    pos = [0]  # moves [0, pos) swept (move i ends at state i; move 0: on the spot)

    def sweep_to(q):
        p = pos[0]
        if q <= p:
            return
        start = max(p - 1, 0)

        def done(k, start=start):
            if on_done is not None:
                on_done(start + k)

        stock.sweep_states(states[start:q], profile, tolerance, resume=p > 0, on_done=done)
        pos[0] = q

    if not parts or not n:
        sweep_to(n)
        return []
    B = np.array([s for _r, s in states], dtype=float).reshape(-1, 4)
    A = np.concatenate([B[:1], B[:-1]])
    low = np.minimum(A[:, 2], B[:, 2])
    xlo, xhi = np.minimum(A[:, 0], B[:, 0]), np.maximum(A[:, 0], B[:, 0])
    rowmax = stock.surface().max(axis=1)
    proven = np.ones(n, dtype=bool)
    half = stock.res_x / 2.
    for above, radius, _kind in parts:
        i0 = np.searchsorted(stock.xs, xlo - radius - half, "left")
        i1 = np.searchsorted(stock.xs, xhi + radius + half, "right")
        proven &= low + above >= _range_max(rowmax, i0, i1) - 1e-9
    cy, cz = center
    events = []
    found = set()

    def depths(k, surface):
        """Deepest part of each kind in the stock along the move ending at state ``k``."""
        a, b = A[k], B[k]
        span = max(abs(b[0] - a[0]), abs(b[1] - a[1]), abs(b[2] - a[2]), abs(b[3] - a[3]) * stock.radius)
        m = int(min(BODY_SAMPLES, max(1, math.ceil(span / BODY_STEP))))
        out = {}
        for t in np.linspace(0., 1., m + 1)[1 if k else m:]:
            x, dy, h, phi = a + (b - a) * t
            for above, radius, kind in parts:
                if kind in found:
                    continue
                d = _body_in_stock(np, stock, surface, x, dy, h + above, radius, phi, centers=True, holes=True)
                if d > max(out.get(kind, 0.), 0.02):
                    out[kind] = d
        return out

    todo = np.flatnonzero(~proven)
    for g0 in range(0, len(todo), BODY_BLOCK):
        if len(found) == len(kinds):
            break
        block = todo[g0:g0 + BODY_BLOCK]
        sweep_to(int(block[0]))
        surface = stock.surface()
        for k in block.tolist():
            hit = depths(k, surface)
            if hit and k > pos[0]:  # stock of the block's first move: re-checked with the moves before k swept
                sweep_to(k)
                surface = stock.surface()
                hit = depths(k, surface)
            for kind, d in sorted(hit.items()):
                found.add(kind)
                x, dy, h, _phi = B[k]
                events.append((kind, label, numbers[k] if numbers else k, (float(x), cy + dy, cz + h), float(d),
                               "path"))
    sweep_to(n)
    return events


def rotary_stock(project, resolution):
    """Brut rond plein du job (carte de rayon), centre (cy, cz) de l'axe A et sens ; parcours périmés recalculés."""
    from .indexing import check_machine
    from . import wrap as wrapmod

    try:
        cy, cz, sign = check_machine(project.machine)
    except ValueError as exc:
        raise UserError("material check on round stock: {error}", error=str(exc))
    radius = wrapmod.radius_of_stock(project.job)
    wrapmod.check_stock_axis(project.job, (cy, cz))
    # une opération en échec n'a pas de parcours : ni recalculée ni contrôlée ; une opération 4 axes à jour garde
    # son parcours enregistré (projet rouvert : rien n'est recalculé sans raison)
    project.compute(skip_failed=True, only_stale=True)
    bb = project.job.Stock.Shape.BoundBox
    return RadialStock(bb.XMin, bb.XMax, radius, resolution), (cy, cz), sign


def rest_map(project, op, resolution=None, tolerance=0.02):
    """Matière laissée sur la pièce par les opérations actives placées avant ``op`` dans le programme (toutes si
    None), sans recalcul (parcours déjà calculés) : ``(brut, surépaisseur, libellés simulés)`` ; ``brut`` :
    ``RadialStock`` balayé, ``surépaisseur`` : ``RadialStock.excess`` (mm par cellule, NaN hors de la pièce)."""
    from .indexing import check_machine
    from . import wrap as wrapmod

    try:
        cy, cz, sign = check_machine(project.machine)
    except ValueError as exc:
        raise UserError("material check on round stock: {error}", error=str(exc))
    radius = wrapmod.radius_of_stock(project.job)
    bb = project.job.Stock.Shape.BoundBox
    stock = RadialStock(bb.XMin, bb.XMax, radius, resolution or sim.DEFAULT_RESOLUTION)
    shapes = [o.Shape for o in project.job.Model.Group if getattr(o, "Shape", None) is not None]
    part, floor, inner = stock.part_intervals(shapes, (cy, cz))
    stock.set_part(part, floor, inner)
    simulated = []
    for label, profile, states, _n in operation_states(project, (cy, cz), sign, [], [],
                                                       until=None if op is None else op.Name):
        if profile is not None:
            stock.sweep_states(states, profile, tolerance)
            simulated.append(label)
    return stock, stock.excess(part), simulated


def material_check(project, resolution=None, tolerance=0.02):
    """Contrôle matière d'un projet sur brut rond (accroche de ``Project.material_check``) : même rapport que le
    contrôle 3 axes (``rotary`` = True, positions d'entaille en X, Y, Z du repère pièce)."""
    from . import progress

    np = _np()
    resolution = resolution or sim.DEFAULT_RESOLUTION
    stock, (cy, cz), sign = rotary_stock(project, resolution)
    try:
        report = _check_swept(project, stock, cy, cz, sign, tolerance, progress)
    finally:
        progress.end()  # rien de ce contrôle ne reste affiché après lui
    for key in ("gouge_at", "leftover_at", "hidden_leftover_at"):  # (X, θ, rayon) -> point du repère pièce
        if report[key]:
            x, t, r = report[key]
            report[key] = (x, cy + r * math.sin(t), cz + r * math.cos(t))
    simulated, skipped, approximations, entry_events = report.pop("_lists")
    checked = bool(simulated)
    rapid_hits = stock.rapid_hits + stock.buried_hits
    rapid_status = "collision" if rapid_hits else ("ok" if checked else "not_checked")
    no_holder = report.pop("_no_holder")
    not_run = [label for label, _r in skipped]

    def body_status(kind, unchecked=()):
        """Shank / holder against the stock left, checked along every simulated path (``sweep_with_bodies``):
        shank rubbing found after the first descent is a warning, anything else a collision."""
        found = [e for e in entry_events if e[0] == kind]
        if any(not is_warning(e) for e in found):
            return "collision"
        if found:
            return "warning"
        return "ok" if checked and not not_run and not unchecked else "not_checked"

    report["collisions"] = {
        "events": entry_events,
        "flute_length": body_status("flute_length"),
        "holder": body_status("holder", no_holder),
        "clamps": "collision" if any(e[0] == "clamp" for e in entry_events) else "not_checked",
        "rapids": rapid_status, "no_holder": no_holder, "clamps_defined": [], "not_run": not_run,
    }
    report.update(removed_volume=stock.removed_volume(), rapid_hits=rapid_hits, buried_rapid_hits=stock.buried_hits,
                  rapid_hit_at=stock.rapid_hit_at or stock.buried_hit_at, simulated=simulated, skipped=skipped,
                  approximations=approximations, resolution=resolution, tolerance=tolerance, cells=stock.cells,
                  rotary=True, center=(cy, cz))
    report["part_radius_ok"] = bool(np.isfinite(report.pop("_part")).any())
    project.last_zmap = None
    project.last_rotary = stock
    project._store_check(report)
    return report


def _moves_count(project):
    """Commandes des parcours actifs du job (lues dans le cache des statistiques des parcours) : travail prévu du
    balayage du contrôle matière ; 0 si inconnu."""
    from . import dressups as dressupmod
    from . import operations as opsmod

    total = 0
    for obj in project.operations():
        if getattr(dressupmod.base_operation(obj), "Active", True) is False:
            continue
        try:
            total += int(opsmod.op_path_stats(obj).get("commands") or 0)
        except Exception:
            pass
    return total


def _check_swept(project, stock, cy, cz, sign, tolerance, progress):
    """Pièce, balayage des opérations et comparaison du contrôle matière 4 axes, avec l'avancement publié
    (``progress``) : étapes sans unités nommées (carte de la pièce, comparaison), balayage en mouvements faits sur
    le total des parcours. Avant, rien n'était publié et la barre de la fenêtre restait en attente (C136 b)."""
    progress.begin("", _moves_count(project))
    progress.phase("Mapping the part around the A axis", busy=True)
    shapes = [o.Shape for o in project.job.Model.Group if getattr(o, "Shape", None) is not None]
    part, floor, inner = stock.part_intervals(shapes, (cy, cz))  # pièce avant le balayage
    stock.set_part(part, floor, inner)
    simulated, skipped, approximations, entry_events = [], [], [], []

    no_holder, current = [], {}

    def check_entry(obj, asm, tool, holder, states, numbers):
        found = first_approach_collisions(project, stock, (cy, cz), obj, asm, tool, holder, states, numbers)
        entry_events.extend(found)
        current.update(parts=body_parts(asm, tool, holder), skip={e[0] for e in found})
        if holder is None:
            no_holder.append(obj.Label)

    base = 0
    progress.phase("Material removal")
    for label, profile, states, index in operation_states(project, (cy, cz), sign, skipped, approximations,
                                                         index=True, approach_check=check_entry):
        progress.ensure_work(len(states))

        def done(n, base=base):
            progress.advance(base + n)

        if profile is not None:
            # queue et porte-outil contre la matière restante sur tout le parcours (avant : première descente)
            entry_events.extend(sweep_with_bodies(stock, label, states, index, profile, tolerance,
                                                  current.get("parts", ()), (cy, cz), current.get("skip", ()),
                                                  on_done=done))
            simulated.append(label)
        current.clear()
        base += len(states)
        progress.advance(base)
    progress.phase("Comparing the stock left with the part", busy=True)
    # entaille perpendiculaire à la pièce (triangles exacts) là où la mesure le long du rayon dépasse la tolérance
    report = stock.compare(part, tolerance, triangles=sim._triangles(shapes, 0.005) + ((cy, cz),))
    report["_lists"] = (simulated, skipped, approximations, entry_events)
    report["_part"] = part
    report["_no_holder"] = no_holder
    return report
