# SPDX-License-Identifier: LGPL-2.1-or-later
"""Contrôle matière 3 axes sur la carte graphique (processus GPU, ``drop.py``) : carte de hauteur (Z-map).

Deux tâches, chargées par ``drop._serve`` quand le fichier de tâche porte ``task`` :

- ``zsweep`` : balayage de segments sur une fenêtre de la carte (``sim.ZMap.sweep_arrays``, parties boule /
  torique / conique à plat et toutes les pentes). Le CPU prépare les paires (segment, colonne de cellules) et
  l'intervalle de lignes de chaque paire exactement comme ``_sweep_ball_level`` / ``_sweep_pairs`` ; le noyau
  évalue les mêmes formules (``_under``, ``_slope_bottom``, ``ToolProfile.lift``) dans le même ordre d'opérations,
  en double précision sans contraction (FP_CONTRACT OFF), et garde le minimum par cellule (min atomique : le
  résultat ne dépend pas de l'ordre). Constantes calculées par Python (tan, cos) : mêmes valeurs que le CPU.
- ``zclose`` : fermeture de la carte de la pièce par la forme des fraises (``sim.reachable_heights``) : maximum
  puis minimum de différences exactes, identique au bit près.

Module autonome (numpy et pyopencl seulement) : chargé par chemin dans le processus GPU."""

import time

KERNEL = r"""
#pragma OPENCL EXTENSION cl_khr_fp64 : enable
#pragma OPENCL EXTENSION cl_khr_int64_base_atomics : enable
#pragma OPENCL FP_CONTRACT OFF

/* maximum / minimum de numpy : NaN propagé */
inline double npmax(double a, double b) { return isnan(a) ? a : (isnan(b) ? b : (a >= b ? a : b)); }
inline double npmin(double a, double b) { return isnan(a) ? a : (isnan(b) ? b : (a <= b ? a : b)); }
inline double npclip(double x, double lo, double hi) { return npmin(npmax(x, lo), hi); }
/* numpy.hypot de Fraiz (numpy 1.26, Windows) = sqrt(x*x + y*y) au bit près (vérifié sur 10 M couples) ; sqrt
   double correctement arrondi en OpenCL, sans contraction : même valeur. hypot d'OpenCL : jusqu'à 1 ulp d'écart */
inline double nphypot(double x, double y) { return sqrt(x * x + y * y); }

/* prm : 0 r, 1 r + 1e-9, 2 rc, 3 rayon de pointe (méplat), 4 r - rc, 5 tan(demi-angle), 6 dt, 7 k cône,
   8 pointe², 9 g (section dorée), 10 r*r, 11 rc*rc */
inline double lift(double d, int kind, __global const double* prm)
{
    if (kind == 1) { double r = prm[0]; return r - sqrt(npmax(prm[10] - d * d, 0.0)); }
    if (kind == 2) {
        double rc = prm[2];
        double e = npmax(d - prm[4], 0.0);
        return rc - sqrt(npmax(prm[11] - e * e, 0.0));
    }
    if (kind == 3) return npmax(d - prm[3], 0.0) / prm[5];
    if (kind == 4) {
        double rc = prm[2], dt = prm[6];
        double m = npmin(d, dt);
        double ball = rc - sqrt(npmax(prm[11] - m * m, 0.0));
        return ball + npmax(d - dt, 0.0) / prm[5];
    }
    if (kind == 5) {
        double rc = prm[2], f = prm[3], dt = prm[6];
        double e = npclip(d, f, dt) - f;
        double corner = rc - sqrt(npmax(prm[11] - e * e, 0.0));
        return corner + npmax(d - dt, 0.0) / prm[5];
    }
    return 0.0;
}

inline double fz(double tt, double X, double Y, double x0, double y0, double z0, double dx, double dy, double dz,
                 int kind, __global const double* prm)
{
    double dd = nphypot(X - (x0 + tt * dx), Y - (y0 + tt * dy));
    return z0 + tt * dz + lift(npmin(dd, prm[0]), kind, prm);
}

/* sim.ZMap._slope_bottom pour une paire */
double slope_bottom(double X, double Y, double x0, double y0, double z0, double dx, double dy, double dz,
                    double L2s, int vertical, double t_foot, int kind, __global const double* prm)
{
    double r = prm[0];
    double d_perp = nphypot(X - (x0 + t_foot * dx), Y - (y0 + t_foot * dy));
    double hw = sqrt(npmax(prm[10] - d_perp * d_perp, 0.0)) / sqrt(L2s);
    double a = vertical ? 0.0 : npmax(t_foot - hw, 0.0);
    double b = vertical ? 1.0 : npmin(t_foot + hw, 1.0);
    b = npmax(a, b);
    double best = npmin(fz(a, X, Y, x0, y0, z0, dx, dy, dz, kind, prm), fz(b, X, Y, x0, y0, z0, dx, dy, dz, kind, prm));
    if (kind == 3) {
        double k = prm[7];
        double L = sqrt(L2s);
        double s = dz / (k * L);
        double u = fabs(s) < 1.0 ? -s * d_perp / sqrt(npmax(1.0 - s * s, 1e-300)) : 0.0;
        best = npmin(best, fz(npclip(t_foot + u / L, a, b), X, Y, x0, y0, z0, dx, dy, dz, kind, prm));
        if (prm[3] > 0.0) {
            double w = sqrt(npmax(prm[8] - d_perp * d_perp, 0.0)) / L;
            best = npmin(best, npmin(fz(npclip(t_foot - w, a, b), X, Y, x0, y0, z0, dx, dy, dz, kind, prm),
                                     fz(npclip(t_foot + w, a, b), X, Y, x0, y0, z0, dx, dy, dz, kind, prm)));
        }
        return best;
    }
    double g = prm[9];
    double c = b - g * (b - a), e = a + g * (b - a);
    double fc = fz(c, X, Y, x0, y0, z0, dx, dy, dz, kind, prm), fe = fz(e, X, Y, x0, y0, z0, dx, dy, dz, kind, prm);
    for (int it = 0; it < GOLDEN_STEPS; it++) {
        int left = fc < fe;
        b = left ? e : b;
        a = left ? a : c;
        double nw = left ? b - g * (b - a) : a + g * (b - a);
        double fn = fz(nw, X, Y, x0, y0, z0, dx, dy, dz, kind, prm);
        double c2 = left ? nw : e, e2 = left ? c : nw, fc2 = left ? fn : fe, fe2 = left ? fc : fn;
        c = c2; e = e2; fc = fc2; fe = fe2;
    }
    return npmin(best, npmin(fc, fe));
}

inline void atomic_min_double(__global double* p, double v)
{
    __global volatile long* q = (__global volatile long*)p;
    long old = *q;
    while (v < as_double(old)) {
        long prev = atom_cmpxchg(q, old, as_long(v));
        if (prev == old) break;
        old = prev;
    }
}

/* une paire (segment, colonne) par élément : lignes jlo .. jlo + cnt - 1 */
__kernel void zsweep(__global const double* seg, __global const int* smode, __global const int* pseg,
                     __global const int* pcol, __global const int* pjlo, __global const int* pcnt,
                     __global const double* xs, __global const double* ys, __global double* win,
                     int i0, int j0, int wj, __global const double* prm, int kind, int base, int count)
{
    int p = get_global_id(0);
    if (p >= count) return;
    p += base;
    int s = pseg[p];
    int i = pcol[p];
    int jlo = pjlo[p];
    int cnt = pcnt[p];
    double x0 = seg[6 * s], y0 = seg[6 * s + 1], z0 = seg[6 * s + 2];
    double x1 = seg[6 * s + 3], y1 = seg[6 * s + 4], z1 = seg[6 * s + 5];
    int mode = smode[s];
    double r = prm[0];
    double dx = x1 - x0, dy = y1 - y0, dz = z1 - z0;
    double L2 = dx * dx + dy * dy;
    int vertical = L2 < 1e-18;
    double L2s = vertical ? 1.0 : L2;
    double X = xs[i];
    for (int q = 0; q < cnt; q++) {
        int j = jlo + q;
        double Y = ys[j];
        double t_foot = ((X - x0) * dx + (Y - y0) * dy) / L2s;
        double t = vertical ? 0.0 : npclip(t_foot, 0.0, 1.0);
        double d = nphypot(X - (x0 + t * dx), Y - (y0 + t * dy));
        if (!(d <= prm[1])) continue;
        double z;
        if (mode == 0) {  /* à plat (_sweep_ball_level) */
            z = z0 + lift(npmin(d, r), kind, prm);
        } else if (kind <= 1) {  /* plate et boule en pente (_under) */
            double d_perp = nphypot(X - (x0 + t_foot * dx), Y - (y0 + t_foot * dy));
            double reach = sqrt(npmax(prm[10] - d_perp * d_perp, 0.0));
            double hw = reach / sqrt(L2s);
            double lo = npmax(t_foot - hw, 0.0);
            double hi = npmin(t_foot + hw, 1.0);
            double t_low;
            if (kind == 0) t_low = dz < 0 ? hi : lo;
            else t_low = npclip(t_foot - dz / sqrt(L2s) * reach / sqrt(L2s + dz * dz), lo, hi);
            t_low = vertical ? 0.0 : t_low;
            double d_low = vertical ? d : nphypot(X - (x0 + t_low * dx), Y - (y0 + t_low * dy));
            double z_tip = vertical ? npmin(z0, z1) : z0 + t_low * dz;
            z = z_tip + lift(npmin(d_low, r), kind, prm);
        } else {  /* torique, conique, coniques à bout rond en pente */
            double z_tip = vertical ? npmin(z0, z1) : z0 + t * dz;
            z = z_tip + lift(npmin(d, r), kind, prm);
            z = npmin(z, slope_bottom(X, Y, x0, y0, z0, dx, dy, dz, L2s, vertical, t_foot, kind, prm));
        }
        atomic_min_double(win + (i - i0) * wj + (j - j0), z);
    }
}

/* fermeture (sim.reachable_heights) : pointe la plus basse de la fraise centrée sur chaque nœud de la grille
   élargie de n, puis plus basse surface atteinte */
__kernel void ztip(__global const double* H, int nx, int ny, int n, __global const int* oa, __global const int* ob,
                   __global const double* ol, int no, __global double* tip)
{
    int g = get_global_id(0);
    int wy = ny + 2 * n;
    if (g >= (nx + 2 * n) * wy) return;
    int u = g / wy, v = g % wy;
    double m = -INFINITY;
    for (int k = 0; k < no; k++) {
        int hi = u + oa[k] - n, hj = v + ob[k] - n;
        double h = (hi >= 0 && hi < nx && hj >= 0 && hj < ny) ? H[hi * ny + hj] : -INFINITY;
        m = npmax(m, h - ol[k]);
    }
    tip[g] = m;
}

__kernel void zreach(__global const double* tip, int nx, int ny, int n, __global const int* oa,
                     __global const int* ob, __global const double* ol, int no, __global double* best)
{
    int g = get_global_id(0);
    if (g >= nx * ny) return;
    int i = g / ny, j = g % ny;
    int wy = ny + 2 * n;
    double m = INFINITY;
    for (int k = 0; k < no; k++)
        m = npmin(m, tip[(n + oa[k] + i) * wy + (n + ob[k] + j)] + ol[k]);
    best[g] = npmin(best[g], m);
}

inline void atomic_max_double(__global double* p, double v)
{
    __global volatile long* q = (__global volatile long*)p;
    long old = *q;
    while (v > as_double(old)) {
        long prev = atom_cmpxchg(q, old, as_long(v));
        if (prev == old) break;
        old = prev;
    }
}

/* sim._raster_max : un triangle (non vertical) par élément, décalage (ox, oy) ; hauteur gardée au maximum */
__kernel void zraster(__global const double* tri, __global const double* det, int ntri, int base,
                      __global const double* xs, __global const double* ys, int nx, int ny, double x0, double y0,
                      double res, double ox, double oy, __global double* h)
{
    int g = get_global_id(0);
    if (g >= ntri) return;
    int t = g + base;
    const double eps = -1e-9;
    double a0 = tri[9 * t], a1 = tri[9 * t + 1], a2 = tri[9 * t + 2];
    double b0 = tri[9 * t + 3], b1 = tri[9 * t + 4], b2 = tri[9 * t + 5];
    double c0 = tri[9 * t + 6], c1 = tri[9 * t + 7], c2 = tri[9 * t + 8];
    double dt = det[t];
    double xmin = npmin(npmin(a0, b0), c0), xmax = npmax(npmax(a0, b0), c0);
    double ymin = npmin(npmin(a1, b1), c1), ymax = npmax(npmax(a1, b1), c1);
    long i0 = clamp((long)floor((xmin - ox - x0) / res), 0L, (long)nx);
    long i1 = clamp((long)ceil((xmax - ox - x0) / res) + 1, 0L, (long)nx);
    long j0 = clamp((long)floor((ymin - oy - y0) / res), 0L, (long)ny);
    long j1 = clamp((long)ceil((ymax - oy - y0) / res) + 1, 0L, (long)ny);
    if (j1 <= j0) return;
    double A1 = (c0 - b0) / dt;
    double A2 = (a0 - c0) / dt;
    for (long col = i0; col < i1; col++) {
        double X = xs[col] + ox;
        double B1 = ((b1 - c1) * (X - c0) - (c0 - b0) * c1) / dt;
        double B2 = ((c1 - a1) * (X - c0) - (a0 - c0) * c1) / dt;
        double A3 = -A1 - A2, B3 = 1.0 - B1 - B2;
        double lo = -INFINITY, hi = INFINITY;
        double AA[3] = {A1, A2, A3}, BB[3] = {B1, B2, B3};
        for (int k = 0; k < 3; k++) {
            double A = AA[k], B = BB[k];
            double y = (eps - B) / A;
            if (A > 0) lo = npmax(lo, y);
            if (A < 0) hi = npmin(hi, y);
            if (A == 0 && B < eps) lo = INFINITY;
        }
        long jl = (long)floor(npclip((lo - oy - y0) / res - 0.5, -1.0, (double)(ny + 1)));
        long jh = (long)ceil(npclip((hi - oy - y0) / res - 0.5, -2.0, (double)(ny + 1)));
        jl = max(jl, j0);
        jh = min(jh, j1 - 1);
        double Az = A1 * a2 + A2 * b2 + A3 * c2;
        double Bz = B1 * a2 + B2 * b2 + B3 * c2;
        for (long jj = jl; jj <= jh; jj++) {
            double Yc = ys[jj] + oy;
            if (A1 * Yc + B1 >= eps && A2 * Yc + B2 >= eps && A3 * Yc + B3 >= eps)
                atomic_max_double(h + col * ny + jj, Az * Yc + Bz);
        }
    }
}
"""

#: paires (segment, colonne) par lancement du noyau (quelques dizaines de ms : l'écran reste fluide)
LAUNCH_PAIRS = 1 << 19


def _program(eng, golden_steps):
    key = ("heightmap", int(golden_steps))
    prg = getattr(eng, "_hm_prg", {}).get(key)
    if prg is None:
        if not hasattr(eng, "_hm_prg"):
            eng._hm_prg = {}
        prg = eng.cl.Program(eng.ctx, KERNEL).build(options=["-DGOLDEN_STEPS=%d" % int(golden_steps)])
        eng._hm_prg[key] = prg
    return prg


def _ro(eng, name, arr):
    """Tampon ``hm_<name>`` du moteur (réutilisé d'une tâche à l'autre, jamais libéré : ``drop.Engine._buffer``)
    rempli de ``arr``."""
    return eng._upload("hm_" + name, arr)


def sweep(eng, t, report=None):
    """Tâche ``zsweep`` : fenêtre ``win`` (wi, wj) après balayage."""
    import numpy as np

    cl = eng.cl
    prg = _program(eng, int(t["golden"]))
    win = np.ascontiguousarray(t["win"], dtype=np.float64)
    wi, wj = win.shape
    pseg = t["pseg"].astype(np.int32)
    n = len(pseg)
    wbuf = _ro(eng, "win", win)
    args = [_ro(eng, "seg", t["seg"].astype(np.float64)), _ro(eng, "smode", t["smode"].astype(np.int32)),
            _ro(eng, "pseg", pseg), _ro(eng, "pcol", t["pcol"].astype(np.int32)),
            _ro(eng, "pjlo", t["pjlo"].astype(np.int32)), _ro(eng, "pcnt", t["pcnt"].astype(np.int32)),
            _ro(eng, "xs", t["xs"].astype(np.float64)), _ro(eng, "ys", t["ys"].astype(np.float64)), wbuf,
            np.int32(int(t["i0"])), np.int32(int(t["j0"])), np.int32(wj),
            _ro(eng, "prm", t["prm"].astype(np.float64)), np.int32(int(t["kind"]))]
    k = cl.Kernel(prg, "zsweep")
    a = 0
    while a < n:
        b = min(n, a + LAUNCH_PAIRS)
        t0 = time.perf_counter()
        k(eng.queue, (((b - a) + 63) // 64 * 64,), (64,), *args, np.int32(a), np.int32(b - a))
        eng.queue.finish()
        eng.launches.append((b - a, float(b - a), time.perf_counter() - t0))
        a = b
        if report is not None:
            report(a, n)
    cl.enqueue_copy(eng.queue, win, wbuf)
    eng.queue.finish()
    return win


def close(eng, t, report=None):
    """Tâche ``zclose`` : minimum sur les fraises de la plus basse surface atteinte (``best`` avant le masque)."""
    import numpy as np

    cl = eng.cl
    prg = _program(eng, 0)
    H = np.ascontiguousarray(t["H"], dtype=np.float64)
    nx, ny = H.shape
    hbuf = _ro(eng, "H", H)
    best = np.full(nx * ny, np.inf)
    bbuf = _ro(eng, "best", best)
    sizes = t["sizes"].astype(np.int64)
    ns = t["ns"].astype(np.int64)
    oa, ob, ol = t["oa"].astype(np.int32), t["ob"].astype(np.int32), t["ol"].astype(np.float64)
    start = 0
    for p, (m, n) in enumerate(zip(sizes.tolist(), ns.tolist())):
        sl = slice(start, start + m)
        start += m
        bufs = [_ro(eng, "oa", oa[sl]), _ro(eng, "ob", ob[sl]), _ro(eng, "ol", ol[sl])]
        tn = (nx + 2 * n) * (ny + 2 * n)
        tbuf = eng._buffer("hm_tip", tn * 8)
        prg.ztip(eng.queue, ((tn + 63) // 64 * 64,), (64,), hbuf, np.int32(nx), np.int32(ny), np.int32(n),
                 *bufs, np.int32(m), tbuf)
        prg.zreach(eng.queue, ((nx * ny + 63) // 64 * 64,), (64,), tbuf, np.int32(nx), np.int32(ny), np.int32(n),
                   *bufs, np.int32(m), bbuf)
        eng.queue.finish()
        if report is not None:
            report(p + 1, len(sizes))
    cl.enqueue_copy(eng.queue, best, bbuf)
    eng.queue.finish()
    return best.reshape(nx, ny)


#: triangles par lancement de ``zraster``
LAUNCH_TRIANGLES = 1 << 16


def raster(eng, t, report=None):
    """Tâche ``zraster`` : hauteurs ``h`` (k, nx, ny) gardées au maximum avec les triangles ``tri`` (n, 9), un
    plan par décalage ``offsets`` (k, 2) (``sim.model_heights``)."""
    import numpy as np

    cl = eng.cl
    prg = _program(eng, 0)
    h = np.ascontiguousarray(t["h"], dtype=np.float64)
    k, nx, ny = h.shape
    tri = np.ascontiguousarray(t["tri"], dtype=np.float64)
    n = len(tri)
    tbuf, dbuf = _ro(eng, "tri", tri), _ro(eng, "det", t["det"].astype(np.float64))
    xbuf, ybuf = _ro(eng, "xs", t["xs"].astype(np.float64)), _ro(eng, "ys", t["ys"].astype(np.float64))
    x0, y0, res = (float(v) for v in t["grid"])
    out = np.empty_like(h)
    total = max(1, n * k)
    for p, (ox, oy) in enumerate(t["offsets"].reshape(-1, 2).tolist()):
        hbuf = _ro(eng, "h", h[p])
        a = 0
        while a < n:
            b = min(n, a + LAUNCH_TRIANGLES)
            t0 = time.perf_counter()
            prg.zraster(eng.queue, (((b - a) + 63) // 64 * 64,), (64,), tbuf, dbuf, np.int32(b - a), np.int32(a),
                        xbuf, ybuf, np.int32(nx), np.int32(ny), np.float64(x0), np.float64(y0), np.float64(res),
                        np.float64(ox), np.float64(oy), hbuf)
            eng.queue.finish()
            eng.launches.append((b - a, float(b - a), time.perf_counter() - t0))
            a = b
            if report is not None:
                report(p * n + a, total)
        cl.enqueue_copy(eng.queue, out[p], hbuf)
        eng.queue.finish()
    return out


def serve(eng, t, report=None):
    """Tâche du processus GPU ; résultat (tableau numpy)."""
    task = str(t["task"])
    if task == "zsweep":
        return sweep(eng, t, report)
    if task == "zclose":
        return close(eng, t, report)
    if task == "zraster":
        return raster(eng, t, report)
    raise ValueError("unknown GPU task %r" % task)
