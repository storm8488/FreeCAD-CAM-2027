# SPDX-License-Identifier: LGPL-2.1-or-later
"""Contrôle matière 4 axes sur la carte graphique (OpenCL, double précision) : entrées ``(position, cellule,
s_sortie, s_min)`` de ``sim_rotary.RadialStock._cells`` (rayon de chaque cellule de la carte de rayon contre la
fraise), pour toutes les positions d'une vague du balayage d'un coup.

Même calcul que le CPU, formule par formule (sans contraction FMA ; mêmes échantillons, dichotomies et section
dorée ; ``np.mod`` refait à l'identique). Seuls ``sin`` / ``cos`` de l'angle de la cellule viennent de la
bibliothèque OpenCL (quelques ulp : ~1e-15 mm sur ``s``).

Le CPU écarte les cellules dont la surface du moment (``r``) est sous la fraise ; la carte, elle, voit la surface
d'avant la vague précédente (envoyée avant de l'appliquer, pour calculer pendant que le CPU l'applique : plus haute
ou égale) : elle rend un **sur-ensemble** des entrées, chacune avec sa
**clé** (``max(h, lo)``, ou ``max(h, sa[, s_min])`` pour un rayon qui descend) : l'entrée est celle du CPU si
et seulement si ``clé < r`` du moment. Le tri par vague (``sim_rotary``) rend donc exactement les entrées du CPU.

Ce fichier ne dépend que de numpy et pyopencl (chargé par ``drop.py`` dans le processus GPU) ; ``pack`` et
``unpack`` servent côté Fraiz (numpy seul)."""

import math
import time

KERNEL = r"""
#pragma OPENCL EXTENSION cl_khr_fp64 : enable
#pragma OPENCL FP_CONTRACT OFF
typedef double real;

#define K_FLAT 0
#define K_BALL 1
#define K_BULL 2
#define K_CONE 3
#define K_TBALL 4
#define K_TBULL 5
#define NS1 8      /* SAMPLES */
#define NS2 17     /* 2 * SAMPLES + 1 */
#define BISECT 14
#define PEAK 30

typedef struct {
    int kind;
    real rt, rc, tip, tanh_, dt, top, g;
} prof_t;

inline real mx(real a, real b) { return a > b ? a : b; }   /* np.maximum (pas de NaN ici) */
inline real mn(real a, real b) { return a < b ? a : b; }

/* np.mod (npy_divmod) */
inline real npmod(real a, real b) {
    real m = fmod(a, b);
    if (m != 0.0) {
        if ((b < 0.0) != (m < 0.0)) m += b;
    } else {
        m = copysign(0.0, b);
    }
    return m;
}

/* ToolProfile.lift */
inline real lift(const prof_t *P, real d) {
    real r = P->rt;
    if (P->kind == K_BALL) return r - sqrt(mx(r * r - d * d, 0.0));
    if (P->kind == K_BULL) {
        real rc = P->rc;
        real flat = r - rc;
        real e = mx(d - flat, 0.0);
        return rc - sqrt(mx(rc * rc - e * e, 0.0));
    }
    if (P->kind == K_CONE) return mx(d - P->tip, 0.0) / P->tanh_;
    if (P->kind == K_TBALL) {
        real rc = P->rc;
        real m = mn(d, P->dt);
        real ball = rc - sqrt(mx(rc * rc - m * m, 0.0));
        return ball + mx(d - P->dt, 0.0) / P->tanh_;
    }
    if (P->kind == K_TBULL) {
        real rc = P->rc, f = P->tip;
        real e = mn(mx(d, f), P->dt) - f;
        real corner = rc - sqrt(mx(rc * rc - e * e, 0.0));
        return corner + mx(d - P->dt, 0.0) / P->tanh_;
    }
    return 0.0;
}

inline real qof(real s, real dx, real sd, real dy) {
    real u = s * sd - dy;
    return sqrt(dx * dx + u * u);
}

/* _inside */
inline int inside(const prof_t *P, real s, real dx, real sd, real cd, real dy, real h) {
    real q = qof(s, dx, sd, dy);
    return (q <= P->rt + 1e-9) && (s * cd - h >= lift(P, mn(q, P->rt)) - 1e-12);
}

/* _inside_margin : dedans (par la marge) et la marge */
inline int inside_margin(const prof_t *P, real s, real dx, real sd, real cd, real dy, real h, real *M) {
    real q = qof(s, dx, sd, dy);
    real m = s * cd - h - lift(P, mn(q, P->rt));
    *M = m;
    return (q <= P->rt + 1e-9) && (m >= -1e-12);
}

inline real margin(const prof_t *P, real s, real dx, real sd, real cd, real dy, real h) {
    real q = qof(s, dx, sd, dy);
    return s * cd - h - lift(P, mn(q, P->rt));
}

/* _peak */
inline real peak(const prof_t *P, real dx, real sd, real cd, real dy, real h, real lo, real hi) {
    real g = P->g;
    real a = lo, b = hi;
    real c = b - g * (b - a), d = a + g * (b - a);
    real fc = margin(P, c, dx, sd, cd, dy, h), fd = margin(P, d, dx, sd, cd, dy, h);
    for (int it = 0; it < PEAK; it++) {
        int left = fc >= fd;
        real na = left ? a : c, nb = left ? d : b;
        a = na; b = nb;
        real nw = left ? b - g * (b - a) : a + g * (b - a);
        real fn = margin(P, nw, dx, sd, cd, dy, h);
        real nc = left ? nw : d, nd = left ? c : nw, nfc = left ? fn : fd, nfd = left ? fc : fn;
        c = nc; d = nd; fc = nfc; fd = nfd;
    }
    return fc >= fd ? c : d;
}

/* _missed pour un rayon (aucun échantillon dedans) : 1 si traversé, ``pk`` et ``before`` */
inline int missed(const prof_t *P, const real *S, const real *M, int n, real dx, real sd, real cd, real dy,
                  real h, real *pk, real *before) {
    int any = 0;
    for (int j = 0; j < n - 1 && !any; j++) {
        real dS = S[j + 1] - S[j];
        real up = INFINITY, down = INFINITY;
        int upnan = 0, downnan = 0;
        if (j >= 1) {
            real dSp = S[j] - S[j - 1];
            if (dSp > 1e-9) up = M[j] + ((M[j] - M[j - 1]) / dSp) * dS; else upnan = 1;
        }
        if (j <= n - 3) {
            real dSn = S[j + 2] - S[j + 1];
            if (dSn > 1e-9) down = M[j + 1] - ((M[j + 2] - M[j + 1]) / dSn) * dS; else downnan = 1;
        }
        int okj = (upnan || isnan(up) || up >= -1e-9) && (downnan || isnan(down) || down >= -1e-9);
        if (okj) any = 1;
    }
    if (!any) return 0;
    int best = 0;
    for (int j = 1; j < n; j++) if (M[j] > M[best]) best = j;
    real sl = S[best - 1 > 0 ? best - 1 : 0], sr = S[best + 1 < n - 1 ? best + 1 : n - 1];
    real p = peak(P, dx, sd, cd, dy, h, sl, sr);
    if (!inside(P, p, dx, sd, cd, dy, h)) return 0;
    int cnt = 0;
    for (int j = 0; j < n; j++) if (S[j] < p) cnt++;
    *pk = p;
    *before = S[cnt - 1 > 0 ? cnt - 1 : 0];
    return 1;
}

/* _first_inside : 1 si trouvé, ``smin`` */
inline int first_inside(const prof_t *P, __global const real *f8, real dx, real sd, real cd, real dy, real h,
                        real sa, real sb, real lo, real *smin) {
    real hi = mn(mx(sa, (h + P->top) / cd), sb);
    hi = mx(hi, lo);
    real S[NS1], M[NS1];
    int first = -1;
    for (int k = 0; k < NS1; k++) {
        S[k] = lo + (hi - lo) * f8[k];
        int in = inside_margin(P, S[k], dx, sd, cd, dy, h, &M[k]);
        if (in && first < 0) first = k;
    }
    *smin = lo;
    real a, b;
    if (first == 0) return 1;
    if (first > 0) {
        b = S[first]; a = S[first - 1];
    } else {
        real pk, bf;
        if (!missed(P, S, M, NS1, dx, sd, cd, dy, h, &pk, &bf)) return 0;
        b = pk; a = bf;
    }
    for (int it = 0; it < BISECT; it++) {
        real m = (a + b) / 2.0;
        int im = inside(P, m, dx, sd, cd, dy, h);
        b = im ? m : b;
        a = im ? a : m;
    }
    *smin = b;
    return 1;
}

/* _last_inside (sb fini) */
inline real last_inside(const prof_t *P, real smin, real sb, real dx, real sd, real cd, real dy, real h) {
    if (inside(P, sb, dx, sd, cd, dy, h)) return sb;
    real a = smin, b = sb;
    if (P->kind == K_BALL) {
        real rt = P->rt;
        real c = h + rt;
        real hf = sd * dy + cd * c;
        real disc = hf * hf - (dy * dy + c * c + dx * dx - rt * rt);
        return mn(mx(hf + sqrt(mx(disc, 0.0)), a), b);
    }
    for (int it = 0; it < BISECT; it++) {
        real m = (a + b) / 2.0;
        int im = inside(P, m, dx, sd, cd, dy, h);
        a = im ? m : a;
        b = im ? b : m;
    }
    return b;
}

/* _bracket : entrée et sortie entre lo et hi ; 1 si trouvé */
inline int bracket(const prof_t *P, __global const real *f16, real dx, real sd, real cd, real dy, real h,
                   real lo, real hi, real *smin, real *ex) {
    real S[NS2 + 1], M[NS2 + 1];
    int n = NS2;
    real near = dy * sd / mx(sd * sd, 1e-12);
    near = mn(mx(near, lo), hi);
    for (int k = 0; k < NS2 - 1; k++) S[k] = lo + (hi - lo) * f16[k];
    S[NS2 - 1] = near;
    for (int k = 1; k < NS2; k++) {  /* tri par insertion (np.sort) */
        real v = S[k];
        int j = k - 1;
        while (j >= 0 && S[j] > v) { S[j + 1] = S[j]; j--; }
        S[j + 1] = v;
    }
    int ins[NS2 + 1];
    int any = 0;
    for (int k = 0; k < n; k++) { ins[k] = inside_margin(P, S[k], dx, sd, cd, dy, h, &M[k]); any |= ins[k]; }
    if (!any) {
        real pk, bf;
        if (!missed(P, S, M, n, dx, sd, cd, dy, h, &pk, &bf)) return 0;
        int j = n - 1;
        while (j >= 0 && S[j] > pk) { S[j + 1] = S[j]; j--; }
        S[j + 1] = pk;
        n = n + 1;
        for (int k = 0; k < n; k++) ins[k] = inside(P, S[k], dx, sd, cd, dy, h);
    }
    int first = -1, last = -1;
    for (int k = 0; k < n; k++) if (ins[k]) { if (first < 0) first = k; last = k; }
    if (first < 0) return 0;
    *smin = S[first];
    *ex = S[last];
    if (first > 0) {
        real a = S[first - 1], b = S[first];
        for (int it = 0; it < BISECT; it++) {
            real m = (a + b) / 2.0;
            int im = inside(P, m, dx, sd, cd, dy, h);
            b = im ? m : b;
            a = im ? a : m;
        }
        *smin = b;
    }
    if (last < n - 1) {
        real a = S[last + 1], b = S[last];
        for (int it = 0; it < BISECT; it++) {
            real m = (a + b) / 2.0;
            int im = inside(P, m, dx, sd, cd, dy, h);
            b = im ? m : b;
            a = im ? a : m;
        }
        *ex = a;
    }
    return 1;
}

__kernel void cells(__global const real *pos,     /* 6 x P : X, dy, h, phi, dlo, dhi */
                    __global const long *cstart,  /* P + 1 : début des candidates de chaque position */
                    __global const int *i0, __global const int *nc,
                    __global const int *K, __global const int *C, const int MT,
                    __global const real *xs, __global const real *ts, __global const real *r,
                    const int row0, const int nt, const int P,
                    const int kind, __global const real *pp, __global const real *f8, __global const real *f16,
                    const long t0, const long tn,
                    __global int *count, const int cap,
                    __global long *o_cand, __global long *o_cell, __global real *o_val)
{
    long t = t0 + (long)get_global_id(0);
    if (t >= tn) return;
    int lo_ = 0, hi_ = P;  /* plus grand i tel que cstart[i] <= t */
    while (hi_ - lo_ > 1) {
        int m = (lo_ + hi_) >> 1;
        if (cstart[m] <= t) lo_ = m; else hi_ = m;
    }
    int pe = lo_;
    long loc = t - cstart[pe];
    long ncp = nc[pe];
    int ix = i0[pe] + (int)(loc / ncp);
    long c = loc % ncp;
    long j = K[pe * MT] + c;
    long end = C[pe * MT];
    for (int m = 1; m < MT; m++) {
        if (c >= end) j = K[pe * MT + m] + c - end;
        end = end + C[pe * MT + m];
    }
    real X = pos[pe], Y = pos[P + pe], H = pos[2 * P + pe], phi = pos[3 * P + pe];
    real dlo = pos[4 * P + pe], dhi = pos[5 * P + pe];
    real rb = r[(long)(ix - row0) * nt + j];
    if (!(rb > H)) return;
    const real PI_ = 3.141592653589793;
    const real TWO_PI = 6.283185307179586;
    real d = npmod(ts[j] - phi + PI_, TWO_PI) - PI_;
    if (!((d >= dlo) && (d <= dhi))) return;

    prof_t PR;
    PR.kind = kind; PR.rt = pp[0]; PR.rc = pp[1]; PR.tip = pp[2]; PR.tanh_ = pp[3]; PR.dt = pp[4];
    PR.top = pp[5]; PR.g = pp[6];
    const prof_t *P_ = &PR;
    real rt = PR.rt;
    real dx = xs[ix] - X;
    real sd = sin(d), cd = cos(d);
    real w2 = rt * rt - dx * dx;
    real w = sqrt(mx(w2, 0.0));
    int small = fabs(sd) < 1e-12;
    real safe_sd = small ? 1.0 : sd;
    real s1 = (Y - w) / safe_sd, s2 = (Y + w) / safe_sd;
    real sa = small ? 0.0 : mn(s1, s2);
    real sb = small ? (fabs(Y) <= w ? INFINITY : -INFINITY) : mx(s1, s2);
    sa = mx(sa, 0.0);
    real ex, smin, key;
    int side = 0;
    if ((w2 >= 0.0) && (cd <= 1e-9) && (H < 0.0)) {
        side = 1;
        int neg = cd < -1e-9;
        real hi = neg ? mn(sb, H / cd) : sb;
        if (!((sa <= hi) && (sa < rb))) return;
        key = mx(H, sa);
        if (kind == K_FLAT) {
            ex = hi; smin = sa;
        } else if (kind == K_BALL) {
            real cc = H + rt;
            real hf = sd * Y + cd * cc;
            real disc = hf * hf - (Y * Y + cc * cc + dx * dx - rt * rt);
            real root = sqrt(mx(disc, 0.0));
            int ball = disc >= 0.0;
            real b0 = mx(hf - root, 0.0), b1 = hf + root;
            int negc = cd < -1e-9;
            real c_hi = negc ? cc / cd : (cc <= 0.0 ? hi : -INFINITY);
            c_hi = mn(c_hi, hi);
            int cyl = (cc <= 0.0) && (sa <= c_hi);
            smin = mn(ball ? b0 : INFINITY, cyl ? sa : INFINITY);
            ex = mx(ball ? b1 : -INFINITY, cyl ? c_hi : -INFINITY);
            if (!((smin <= ex) && (smin < rb))) return;
            key = mx(key, smin);
        } else {
            if (!bracket(P_, f16, dx, sd, cd, Y, H, sa, hi, &smin, &ex)) return;
        }
    } else {
        real safe_cd = cd > 1e-9 ? cd : 1.0;
        real lo = mx(sa, H / safe_cd);
        if (!((w2 >= 0.0) && (cd > 1e-9) && (lo <= sb) && (lo < rb))) return;
        key = mx(H, lo);
        ex = sb;
        if (kind == K_FLAT) {
            smin = lo;
        } else {
            if (!first_inside(P_, f8, dx, sd, safe_cd, Y, H, sa, sb, lo, &smin)) return;
            if (isfinite(sb)) ex = last_inside(P_, smin, sb, dx, sd, safe_cd, Y, H);
        }
    }
    int k = atomic_inc(count);
    if (k >= cap) return;
    o_cand[k] = t * 2 + side;
    o_cell[k] = (long)ix * nt + j;
    o_val[3 * k] = ex;
    o_val[3 * k + 1] = smin;
    o_val[3 * k + 2] = key;
}
"""

KINDS = {"flat": 0, "ball": 1, "bull": 2, "cone": 3, "taperball": 4, "taperbull": 5}
#: candidates (position, cellule) par lancement du noyau
SLICE = 1 << 22


def profile_params(profile):
    """``(kind, pp)`` du noyau pour un ``sim.ToolProfile`` (mêmes constantes que ``lift``, calculées en Python) ;
    None : fraise non prise en charge."""
    import numpy as np

    kind = KINDS.get(profile.kind)
    if kind is None:
        return None
    rt = float(profile.radius)
    rc = float(profile.corner_radius or 0.0)
    tip = float(profile.tip_radius or 0.0)
    tanh_ = dt = 1.0
    if profile.kind in ("cone", "taperball", "taperbull"):
        hf = math.radians(profile.included_angle_deg / 2.0)
        tanh_ = math.tan(hf)
        if profile.kind == "taperball":
            dt = rc * math.cos(hf)
        elif profile.kind == "taperbull":
            dt = tip + rc * math.cos(hf)
    top = float(profile.lift(np.array([rt]))[0])
    g = (math.sqrt(5.0) - 1.0) / 2.0
    return kind, [rt, rc, tip, tanh_, dt, top, g, 0.0]


def samples(samples):
    """Échantillons de ``_first_inside`` et de ``_bracket`` (``np.linspace`` du CPU)."""
    import numpy as np

    return np.linspace(0.0, 1.0, samples), np.linspace(0.0, 1.0, 2 * samples)


class CellsEngine(object):
    """Noyau ``cells`` sur le contexte OpenCL de ``drop.Engine`` (même processus, même carte)."""

    def __init__(self, eng):
        import pyopencl as cl

        self.eng = eng
        self.cl = cl
        self.prg = cl.Program(eng.ctx, KERNEL).build()
        self.kernel = cl.Kernel(self.prg, "cells")
        self.rate = None  # candidates par seconde (mesuré)
        self.launches = []

    def run(self, t, report=None, target_s=0.15, pause=0.0, max_launch_s=float("inf")):
        """Entrées d'une tranche (tâche ``t`` : tableaux de ``pack``) : dictionnaire de tableaux triés comme le
        CPU (position, puis rayons montants avant descendants, puis ordre des candidates). Bridage comme
        ``drop.Engine.drop`` : durée visée d'un lancement, pause, durée maximale (erreur au-delà)."""
        import numpy as np

        eng, cl = self.eng, self.cl
        cnt = t["cnt"].astype(np.int64)
        P = len(cnt)
        cstart = np.zeros(P + 1, dtype=np.int64)
        np.cumsum(cnt, out=cstart[1:])
        tot = int(cstart[-1])
        K = np.ascontiguousarray(t["K"], dtype=np.int32)
        C = np.ascontiguousarray(t["C"], dtype=np.int32)
        MT = K.shape[1]
        nc = C.sum(axis=1).astype(np.int32)
        up = eng._upload
        bufs = [up("c_pos", t["pos"].astype(np.float64)), up("c_cstart", cstart),
                up("c_i0", t["i0"].astype(np.int32)), up("c_nc", nc), up("c_K", K), up("c_C", C)]
        xs, ts, r = (up("c_" + k, np.ascontiguousarray(t[k], dtype=np.float64)) for k in ("xs", "ts", "r"))
        pp = up("c_pp", np.asarray(t["pp"], dtype=np.float64))
        f8 = up("c_f8", np.asarray(t["f8"], dtype=np.float64))
        f16 = up("c_f16", np.asarray(t["f16"], dtype=np.float64))
        counter = eng._buffer("c_count", 8)
        cand, cell, val = [], [], []
        a = 0
        while a < tot:
            size = SLICE if self.rate is None else int(min(max(self.rate * target_s, 65536), 1 << 26))
            b = min(tot, a + size)
            cap = b - a
            oc = eng._buffer("c_ocand", cap * 8)
            ol = eng._buffer("c_ocell", cap * 8)
            ov = eng._buffer("c_oval", cap * 24)
            cl.enqueue_copy(eng.queue, counter, np.zeros(2, dtype=np.int32))
            t1 = time.perf_counter()
            gsize = ((cap + 63) // 64) * 64
            self.kernel(eng.queue, (gsize,), (64,), bufs[0], bufs[1], bufs[2], bufs[3], bufs[4], bufs[5],
                        np.int32(MT), xs, ts, r, np.int32(t["row0"]), np.int32(t["nt"]), np.int32(P),
                        np.int32(t["kind"]), pp, f8, f16, np.int64(a), np.int64(b), counter, np.int32(cap),
                        oc, ol, ov)
            got = np.zeros(2, dtype=np.int32)
            cl.enqueue_copy(eng.queue, got, counter)
            eng.queue.finish()
            dt = time.perf_counter() - t1
            n = int(got[0])
            if n > cap:
                raise RuntimeError("GPU cells: output overflow (%d > %d)" % (n, cap))
            if n:
                hc = np.empty(n, dtype=np.int64)
                hl = np.empty(n, dtype=np.int64)
                hv = np.empty(3 * n, dtype=np.float64)
                cl.enqueue_copy(eng.queue, hc, oc)
                cl.enqueue_copy(eng.queue, hl, ol)
                cl.enqueue_copy(eng.queue, hv, ov)
                eng.queue.finish()
                cand.append(hc)
                cell.append(hl)
                val.append(hv.reshape(-1, 3))
            if dt > 0.005:
                rate = cap / dt
                self.rate = rate if self.rate is None else 0.5 * (self.rate + rate)
            self.launches.append((cap, n, dt))
            if dt > max_launch_s:
                raise RuntimeError("GPU kernel launch took %.2f s (limit %.2f s)" % (dt, max_launch_s))
            if pause > 0.0:
                time.sleep(pause * dt)
            a = b
            if report is not None:
                report(a, tot)
        if cand:
            cand, cell, val = np.concatenate(cand), np.concatenate(cell), np.concatenate(val)
        else:
            cand, cell, val = np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64), np.zeros((0, 3))
        tt, side = cand >> 1, cand & 1
        pe = np.searchsorted(cstart, tt, "right") - 1
        order = np.lexsort((tt, side, pe))
        return {"pe": pe[order], "cell": cell[order], "sb": val[order, 0], "smin": val[order, 1],
                "key": val[order, 2]}


def pack(stock, win, a, b, profile, samples_n):
    """Tâche des positions ``a..b`` de la fenêtre ``win`` (côté Fraiz ; surface ``r`` du moment, lignes touchées
    seulement) : tableaux pour ``CellsEngine.run`` ; None : fraise non prise en charge ou rien à calculer."""
    import numpy as np

    kp = profile_params(profile)
    if kp is None:
        return None
    p, X, dy, h, phi, i0, K, C, cnt, dlo, dhi = (v[a:b] for v in win)
    if not cnt.sum():
        return None
    nx, nt = stock.r.shape
    i1 = i0 + (cnt // np.maximum(C.sum(axis=1), 1))
    used = cnt > 0
    row0 = int(i0[used].min())
    row1 = int(min(nx, max(int(i1[used].max()), row0 + 1)))
    f8, f16 = samples(samples_n)
    return {"task": np.array("cells"), "pos": np.concatenate([X, dy, h, phi, dlo, dhi]), "i0": i0, "K": K, "C": C,
            "cnt": cnt, "xs": stock.xs, "ts": stock.ts, "r": stock.r[row0:row1].reshape(-1), "row0": np.array(row0),
            "nt": np.array(nt), "kind": np.array(kp[0]), "pp": np.array(kp[1]), "f8": f8, "f16": f16}
