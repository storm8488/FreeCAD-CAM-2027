# SPDX-License-Identifier: LGPL-2.1-or-later
"""Noyau « float32 + double » des hauteurs de la finition 3D rotative (boule, plate, boule-cône T11 et corps) :
même résultat que le noyau double de ``drop.py``, au bit près, en faisant le gros du travail en float32 (la carte
calcule le float32 bien plus vite que le double).

Principe (tri sûr, calcul final en double) :

1. passe float32 (coordonnées relatives à une origine locale : le premier point du groupe en X, l'axe en Y/Z) :
   hauteur approchée ``b32`` de chaque point avec les mêmes formules qu'en double (texte du noyau double recopié
   en float32) ; seuil ``thr = b32 - eps`` ;
2. passe double : une facette n'est calculée (en double, exactement comme le noyau double : même macro
   ``TEST_TRIANGLE``) pour un point que si une borne haute garantie de son contact atteint le seuil. La borne :
   tout contact est un point de la facette (hauteur <= ``zmax``) touché par la fraise à une distance XY ``rho``
   de l'axe de la fraise, au moins la distance ``qmin`` du point à la facette projetée ; la pointe est donc au plus
   ``zmax - h(qmin)`` (``h`` : profil de la fraise, croissant). ``zmax``, ``qmin`` et ``h`` sont pris en float32
   avec des marges ``eps`` (>= 1e-3 mm, 50 fois l'erreur float32 sur des pièces de 1 m) ; les couples retenus sont
   rangés dans une file en mémoire locale pour que tous les fils calculent en double ensemble ;
3. contrôle : si la hauteur double obtenue est sous le seuil (passe float32 trop haute, cas limite), le groupe
   est recalculé entièrement en double (passe 3, noyau double tel quel).

Exactitude : une facette écartée a un contact ``v <= borne < thr <= hauteur double trouvée`` : elle ne change pas
le maximum, donc le résultat est celui du noyau double (contrôlé par les tests contre le CPU et contre le noyau
double). La précision float32 ne joue que sur la vitesse (nombre de facettes calculées en double, groupes refaits).

Torique (``bull``) : pas concernée (noyau double seul)."""

import re

#: fraises du noyau mixte (``drop.KINDS``) : boule, plate (et corps), boule-cône
MIXED_KINDS = (0, 1, 3)

#: noms des fonctions du noyau double recopiées en float32 (suffixe ``_f``)
_FUNCS = ("inside_xy", "ocl_line_dist", "ball_edge", "cyl_edge", "bull_edge", "cone_edge", "facet_tip",
          "cutter_height", "contact")


def float_helpers(kernel):
    """Fonctions de contact du noyau double ``kernel`` (``drop.KERNEL``) recopiées en float32 : ``real`` ->
    ``float``, constantes en ``f``, noms suffixés ``_f``."""
    a = kernel.index("inline real inside_xy")
    b = kernel.index("#define GP")
    src = re.sub(r"/\*.*?\*/", "", kernel[a:b], flags=re.S)  # commentaires du noyau double : pas recopiés
    src = "\n".join(line for line in src.split("\n") if not line.lstrip().startswith("#"))
    src = re.sub(r"\breal\b", "float", src)
    src = re.sub(r"\bOCL_TOL\b", "1e-7f", src)
    # toutes les fonctions définies ici (dont celles ajoutées depuis au noyau double, ex. ``bull_h``) : suffixe _f
    funcs = set(_FUNCS) | set(re.findall(r"\binline\s+\w+\s+(\w+)\s*\(", src))
    src = re.sub(r"\b(%s)\(" % "|".join(sorted(funcs, key=len, reverse=True)), r"\1_f(", src)
    # constantes flottantes (1.0, 0.5, 1e-6, 1.5707963267948966) : float32 (sinon calcul promu en double)
    src = re.sub(r"(?<![\w.])(\d+\.\d*(?:[eE][-+]?\d+)?|\d+[eE][-+]?\d+)(?![\w.])", r"\1f", src)
    return src


MIXED = r"""
#define QCAP 1024            /* file des couples (facette, point) : >= WG * GP + WG, puissance de 2 */
#define QMASK (QCAP - 1)

/* facette T en float32, tournée, relative à l'origine locale (x0f en X) */
#define ROT_F(T)                                                                                             \
    __global const float *pf = tri32 + 9 * (long)(T);                                                       \
    float ax = pf[0] - x0f, ay = pf[1] * cf - pf[2] * sf - dyf, az = pf[1] * sf + pf[2] * cf;              \
    float bx = pf[3] - x0f, by = pf[4] * cf - pf[5] * sf - dyf, bz = pf[4] * sf + pf[5] * cf;              \
    float cx = pf[6] - x0f, cy = pf[7] * cf - pf[8] * sf - dyf, cz = pf[7] * sf + pf[8] * cf;

/* passe 1 : TEST_TRIANGLE en float32 */
#define TEST_TRIANGLE_F(T)                                                                                   \
    {                                                                                                        \
        ROT_F(T)                                                                                             \
        if (fmax(az, fmax(bz, cz)) > zcutf                                                                   \
            && !(fmin(ax, fmin(bx, cx)) > xhif + Rf || fmax(ax, fmax(bx, cx)) < xlof - Rf)                   \
            && !(fmin(ay, fmin(by, cy)) > Rf || fmax(ay, fmax(by, cy)) < -Rf)) {                            \
            float ux = bx - ax, uy = by - ay, uz = bz - az, vx = cx - ax, vy = cy - ay, vz = cz - az;        \
            float nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;                    \
            float nl = sqrt(nx * nx + ny * ny + nz * nz);                                                    \
            int face = 0;                                                                                    \
            if (nl > 0.0f) {                                                                                 \
                nx /= nl; ny /= nl; nz /= nl;                                                                \
                if (nz < 0.0f) { nx = -nx; ny = -ny; nz = -nz; }                                             \
                face = nz >= 1e-7f;                                                                          \
            }                                                                                                \
            for (int q = 0; q < GP; ++q)                                                                     \
                if (q < np)                                                                                  \
                    bestf[q] = fmax(bestf[q], contact_f(xsf[q], Rf, kind, Pf, ax, ay, az, bx, by, bz,        \
                                                        cx, cy, cz, nx, ny, nz, face));                      \
        }                                                                                                    \
    }

/* carré de la distance XY du point (px, 0) au segment a b */
inline float seg_d2(float px, float ax, float ay, float bx, float by) {
    float ex = bx - ax, ey = by - ay, wx = px - ax, wy = -ay;
    float l2 = ex * ex + ey * ey;
    float t = l2 > 0.0f ? clamp((wx * ex + wy * ey) / l2, 0.0f, 1.0f) : 0.0f;
    float dx = wx - t * ex, dy = wy - t * ey;
    return dx * dx + dy * dy;
}

/* distance XY du point (px, 0) au triangle projeté (0 dedans) */
inline float tri_qmin(float px, float ax, float ay, float bx, float by, float cx, float cy) {
    float d1 = (bx - ax) * (0.0f - ay) - (by - ay) * (px - ax);
    float d2 = (cx - bx) * (0.0f - by) - (cy - by) * (px - bx);
    float d3 = (ax - cx) * (0.0f - cy) - (ay - cy) * (px - cx);
    int neg = (d1 < 0.0f) || (d2 < 0.0f) || (d3 < 0.0f);
    int pos = (d1 > 0.0f) || (d2 > 0.0f) || (d3 > 0.0f);
    if (!(neg && pos)) return 0.0f;
    return sqrt(fmin(seg_d2(px, ax, ay, bx, by), fmin(seg_d2(px, bx, by, cx, cy), seg_d2(px, cx, cy, ax, ay))));
}

/* minorant du profil de la fraise (hauteur au-dessus de la pointe à la distance q de l'axe) : boule, plate,
   boule-cône (boule jusqu'au raccord, puis cône, sous la boule au-delà : la boule est convexe) ; racines prises
   avec une marge relative de 4e-6 (erreur float32 près du bord de la boule) */
inline float h_low(float q, float R, int kind, const float *P) {
    q = fmin(fmax(q, 0.0f), R);
    if (kind == 0) return R - sqrt(fmax(R * R - q * q, 0.0f) + 4e-6f * R * R);
    if (kind == 3) {
        if (q <= P[1]) return P[0] - sqrt(fmax(P[0] * P[0] - q * q, 0.0f) + 4e-6f * P[0] * P[0]);
        return q / P[6] + P[2];
    }
    return 0.0f;
}

/* passe 2, tri : couples (facette, point) dont la borne haute du contact atteint le seuil, mis dans la file
   (filtres du noyau double élargis de eps : jamais une facette utile écartée) */
#define PRODUCE(T)                                                                                           \
    {                                                                                                        \
        ROT_F(T)                                                                                             \
        float zt = fmax(az, fmax(bz, cz));                                                                   \
        if (zt > zcutf - eps                                                                                 \
            && !(fmin(ax, fmin(bx, cx)) > xhif + Rf + eps || fmax(ax, fmax(bx, cx)) < xlof - Rf - eps)       \
            && !(fmin(ay, fmin(by, cy)) > Rf + eps || fmax(ay, fmax(by, cy)) < -Rf - eps)) {                \
            zt += 2.0f * eps;                                                                                \
            for (int q = 0; q < GP; ++q)                                                                     \
                if (q < np && zt - h_low(tri_qmin(xsf[q], ax, ay, bx, by, cx, cy) - eps, Rf, kind, Pf)       \
                              >= lthr[q])                                                                    \
                    ring[atomic_inc(&tail) & QMASK] = (T) * GP + q;                                          \
        }                                                                                                    \
    }

/* passe 2, calcul : un couple de la file, en double, par la macro du noyau double (un seul point) */
#define CONSUME(IT)                                                                                          \
    {                                                                                                        \
        int it_ = (IT), q1 = it_ % GP;                                                                       \
        real xs[GP], best[GP];                                                                               \
        int np = 1;                                                                                          \
        for (int q = 0; q < GP; ++q) { xs[q] = lxs[q1]; best[q] = -INFINITY; }                              \
        TEST_TRIANGLE(it_ / GP)                                                                              \
        red[q1 * WG + lid] = fmax(red[q1 * WG + lid], best[0]);                                              \
    }

#define REDUCE()                                                                                             \
    barrier(CLK_LOCAL_MEM_FENCE);                                                                            \
    for (int h = WG / 2; h > 0; h >>= 1) {                                                                   \
        if (lid < h)                                                                                         \
            for (int q = 0; q < GP; ++q) red[q * WG + lid] = fmax(red[q * WG + lid], red[q * WG + lid + h]); \
        barrier(CLK_LOCAL_MEM_FENCE);                                                                        \
    }

/* mêmes arguments que drop, plus la pièce en float32 (X relatif à xc), xc, la marge eps et des compteurs
   (groupes, groupes refaits en double, couples calculés en double, facettes vues par la passe float32) */
__kernel __attribute__((reqd_work_group_size(WG, 1, 1)))
void drop_mix(__global const real *tri, __global const real *txmin,
              __global const int *s_start, __global const int *s_ids, __global const int *l_start,
              __global const int *l_ids, const real L0,
              __global const real *px, __global const int *pjob, __global const int *gstart,
              __global const int *gcount,
              __global const real *jc, __global const real *js, __global const real *jdy, __global const int *jsec,
              const real R, const int kind, __global const real *cp, const real zcut, const int goff,
              __global real *out, __global const float *tri32, const real xc, const float eps,
              __global int *stats) {
    __local real red[WG * GP];
    __local int ring[QCAP];
    __local int tail, bad;
    __local float lthr[GP];
    __local real lxs[GP];
    real P[8];
    float Pf[8];
    for (int i = 0; i < 8; ++i) { P[i] = cp[i]; Pf[i] = (float)cp[i]; }
    int g = get_group_id(0) + goff;
    int lid = get_local_id(0);
    int p0 = gstart[g], np = gcount[g];
    int j = pjob[p0];
    real xs[GP], best[GP];
    float xsf[GP], bestf[GP];
    real xlo = INFINITY, xhi = -INFINITY;
    for (int q = 0; q < GP; ++q) {
        xs[q] = px[p0 + (q < np ? q : 0)];
        best[q] = -INFINITY;
        xlo = fmin(xlo, xs[q]); xhi = fmax(xhi, xs[q]);
    }
    /* origine locale : premier point du groupe (X), axe (Y, Z) */
    real x0 = xs[0];
    float x0f = (float)(x0 - xc), xlof = (float)(xlo - x0), xhif = (float)(xhi - x0);
    for (int q = 0; q < GP; ++q) { xsf[q] = (float)(xs[q] - x0); bestf[q] = -INFINITY; }
    real c = jc[j], s = js[j], dy = jdy[j];
    float cf = (float)c, sf = (float)s, dyf = (float)dy, Rf = (float)R, zcutf = (float)zcut;
    int sec = jsec[j];
    real lo = xlo - R - L0, hi = xhi + R;
    int a = s_start[sec], b = s_start[sec + 1];
    while (a < b) {
        int m = a + ((b - a) >> 1);
        if (txmin[s_ids[m]] < lo) a = m + 1; else b = m;
    }
    int s_end = s_start[sec + 1];
    /* passe 1 : float32 */
    for (int k = a + lid; k < s_end; k += WG) {
        int t = s_ids[k];
        if (txmin[t] > hi) break;
        TEST_TRIANGLE_F(t)
    }
    for (int k = l_start[sec] + lid; k < l_start[sec + 1]; k += WG) {
        int t = l_ids[k];
        TEST_TRIANGLE_F(t)
    }
    for (int q = 0; q < GP; ++q) red[q * WG + lid] = bestf[q];
    REDUCE()
    if (lid < GP) {
        real b32 = red[lid * WG];
        lthr[lid] = isinf(b32) || isnan(b32) ? -INFINITY : (float)b32 - eps;
        lxs[lid] = xs[lid];
    }
    if (lid == 0) { tail = 0; bad = 0; }
    barrier(CLK_LOCAL_MEM_FENCE);
    /* passe 2 : tri float32, calcul double des couples retenus */
    for (int q = 0; q < GP; ++q) red[q * WG + lid] = -INFINITY;
    int head = 0;
    for (int ph = 0; ph < 2; ++ph) {
        int kb = ph ? l_start[sec] : a, ke = ph ? l_start[sec + 1] : s_end;
        for (int base = kb; base < ke; base += WG) {
            int k = base + lid;
            if (k < ke) {
                int t = ph ? l_ids[k] : s_ids[k];
                if (ph || txmin[t] <= hi) PRODUCE(t)
            }
            barrier(CLK_LOCAL_MEM_FENCE);
            for (int n = tail - head; n >= WG; n -= WG, head += WG) CONSUME(ring[(head + lid) & QMASK])
            int stop = !ph && txmin[s_ids[min(base + WG, ke) - 1]] > hi;
            barrier(CLK_LOCAL_MEM_FENCE);
            if (stop) break;
        }
    }
    if (lid < tail - head) CONSUME(ring[(head + lid) & QMASK])
    REDUCE()
    if (lid < np && lthr[lid] != -INFINITY && !(red[lid * WG] >= (real)lthr[lid])) bad = 1;
    barrier(CLK_LOCAL_MEM_FENCE);
    if (bad) {
        /* passe 3 : seuil faux (cas limite du float32) : groupe entier en double, comme drop */
        for (int k = a + lid; k < s_end; k += WG) {
            int t = s_ids[k];
            if (txmin[t] > hi) break;
            TEST_TRIANGLE(t)
        }
        for (int k = l_start[sec] + lid; k < l_start[sec + 1]; k += WG) {
            int t = l_ids[k];
            TEST_TRIANGLE(t)
        }
        for (int q = 0; q < GP; ++q) red[q * WG + lid] = best[q];
        REDUCE()
    }
    if (lid == 0) {
        atomic_add(stats, 1);
        atomic_add(stats + 1, bad);
        atomic_add(stats + 2, tail);
    }
    /* pointe jamais au-delà de l'axe ; rien trouvé : NaN (comme drop) */
    if (lid < np) {
        real b = red[lid * WG];
        out[p0 + lid] = isinf(b) ? NAN : fmax(b, 0.0);
    }
}
"""


def source(kernel):
    """Programme OpenCL complet : noyau double ``kernel`` (``drop.KERNEL``), ses fonctions en float32, noyau
    mixte ``drop_mix``."""
    src = kernel + float_helpers(kernel) + MIXED
    # caractères hors ASCII (commentaires : φ, ², accents) : le pilote ou le cache de pyopencl peuvent écrire la
    # source dans l'encodage de Windows (cp1252), qui n'a pas φ
    return src.encode("ascii", "replace").decode("ascii")


class Mixed(object):
    """Aiguillage du noyau : appelé comme ``pyopencl.Kernel`` avec les arguments de ``drop`` ; fraises
    ``MIXED_KINDS`` : noyau mixte (pièce en float32 envoyée une fois par pièce), autres : noyau double."""

    def __init__(self, eng, kernel_src, double_kernel):
        import numpy as np
        import pyopencl as cl

        self.cl, self.np, self.eng = cl, np, eng
        self.double = double_kernel
        self.prg = cl.Program(eng.ctx, source(kernel_src)).build()
        self.kernel = cl.Kernel(self.prg, "drop_mix")
        self.kind = None  # fraise de l'appel en cours (Engine.drop)
        self.kinds = MIXED_KINDS  # fraises passées par le noyau mixte (réglage, dans MIXED_KINDS)
        self.key = None
        self.stats = np.zeros(4, dtype=np.int32)
        self.stats_buf = cl.Buffer(eng.ctx, cl.mem_flags.READ_WRITE | cl.mem_flags.COPY_HOST_PTR,
                                   hostbuf=self.stats)
        eng._keep.append(self.stats_buf)

    def _model(self):
        np, cl, eng = self.np, self.cl, self.eng
        key = (eng.model_key, id(eng.X), len(eng.f))
        if key == self.key:
            return
        X, y, z, f = eng.X, eng.y, eng.z, eng.f
        self.xc = 0.5 * (float(X.min()) + float(X.max())) if len(X) else 0.0
        size = max(float(np.abs(X - self.xc).max()), float(np.abs(y).max()), float(np.abs(z).max())) if len(X) else 0.0
        # marge : >= 1e-3 mm, 50 fois l'erreur float32 (6e-8 relatif, quelques opérations) sur la taille de la pièce
        self.eps = 1e-3 + 2e-6 * size
        tri = np.empty((len(f), 9), dtype=np.float32)
        tri[:, 0::3], tri[:, 1::3], tri[:, 2::3] = X[f] - self.xc, y[f], z[f]
        if not len(tri):
            tri = np.zeros((1, 9), dtype=np.float32)
        self.tri32 = cl.Buffer(eng.ctx, cl.mem_flags.READ_ONLY | cl.mem_flags.COPY_HOST_PTR,
                               hostbuf=np.ascontiguousarray(tri))
        eng._keep.append(self.tri32)
        self.key = key

    def __call__(self, queue, gsize, lsize, *args):
        np = self.np
        if self.kind not in MIXED_KINDS or self.kind not in self.kinds:
            return self.double(queue, gsize, lsize, *args)
        self._model()
        return self.kernel(queue, gsize, lsize, *(args + (self.tri32, np.float64(self.xc), np.float32(self.eps),
                                                          self.stats_buf)))

    def read_stats(self, reset=True):
        """``(groupes, groupes refaits en double, couples calculés en double)`` depuis la dernière lecture."""
        cl, np = self.cl, self.np
        cl.enqueue_copy(self.eng.queue, self.stats, self.stats_buf)
        self.eng.queue.finish()
        out = tuple(int(v) for v in self.stats[:3])
        if reset:
            self.stats[:] = 0
            cl.enqueue_copy(self.eng.queue, self.stats_buf, self.stats)
            self.eng.queue.finish()
        return out
