# SPDX-License-Identifier: LGPL-2.1-or-later
"""Hauteurs de la finition 3D rotative sur la carte graphique (OpenCL, double précision) : même calcul que
``rotary.RotaryModel.heights`` (fraise boule, corps plats au-dessus de la pointe), sans OpenCamLib.

La pièce est envoyée une seule fois ; la rotation de chaque angle se fait dans le noyau. Pour ne tester que les
facettes utiles, elles sont rangées dans une grille (case de X × secteur d'angle) : une facette est mise dans
toutes les cases où elle peut toucher une fraise de rayon ``W`` (rayon + décalage ``dy``) ; un point (angle, X)
ne lit que sa case. Les calculs se font comme le CPU (mêmes formules de rotation, sans contraction FMA) ; seuls
le tri et la tolérance des cas limites diffèrent d'OpenCamLib (écart attendu ~1e-9 mm).

Ce fichier ne dépend que de numpy et pyopencl : il sert aussi de programme au processus GPU
(``python.exe -I drop.py <dossier pyopencl>``), qui lit des tâches sur son entrée et répond sur sa sortie
(``runner.py``). Un plantage du pilote tue ce processus, jamais Fraiz : le calcul repart sur le CPU."""

import math
import os
import sys
import time

KERNEL = r"""
#pragma OPENCL EXTENSION cl_khr_fp64 : enable
#pragma OPENCL FP_CONTRACT OFF
typedef double real;

/* point (x, 0) de la fraise ; triangle a, b, c dans le repère tourné ; renvoie la plus haute pointe (-inf : aucun) */

inline real inside_xy(real px, real py, real ax, real ay, real bx, real by, real cx, real cy) {
    real d1 = (bx - ax) * (py - ay) - (by - ay) * (px - ax);
    real d2 = (cx - bx) * (py - by) - (cy - by) * (px - bx);
    real d3 = (ax - cx) * (py - cy) - (ay - cy) * (px - cx);
    int neg = (d1 < 0.0) || (d2 < 0.0) || (d3 < 0.0);
    int pos = (d1 > 0.0) || (d2 > 0.0) || (d3 > 0.0);
    return (neg && pos) ? 0.0 : 1.0;
}

inline real ball_edge(real x, real R, real ax, real ay, real az, real bx, real by, real bz) {
    real ex = bx - ax, ey = by - ay;
    real L2 = ex * ex + ey * ey;
    if (L2 < 1e-24) return -INFINITY;
    real L = sqrt(L2);
    real d = fabs(ex * (0.0 - ay) - ey * (x - ax)) / L;
    if (d > R + 1e-9) return -INFINITY;          /* tangente (d = R, aux arrondis près) comprise, comme OpenCamLib */
    real s = sqrt(fmax(R * R - d * d, 0.0));
    real u0 = ((x - ax) * ex + (0.0 - ay) * ey) / L;
    real m = (bz - az) / L;
    real k = sqrt(1.0 + m * m);
    real uc = u0 + s * m / k;
    if (uc < 0.0 || uc > L) return -INFINITY;
    return az + m * u0 + s * k - R;
}

inline real cyl_edge(real x, real R, real ax, real ay, real az, real bx, real by, real bz) {
    real ex = bx - ax, ey = by - ay;
    real L2 = ex * ex + ey * ey;
    if (L2 < 1e-24) return -INFINITY;
    real L = sqrt(L2);
    real d = fabs(ex * (0.0 - ay) - ey * (x - ax)) / L;
    if (d > R + 1e-9) return -INFINITY;
    real s = sqrt(fmax(R * R - d * d, 0.0));
    real u0 = ((x - ax) * ex + (0.0 - ay) * ey) / L;
    real m = (bz - az) / L;
    real best = -INFINITY;
    real u1 = u0 - s, u2 = u0 + s;
    if (u1 >= 0.0 && u1 <= L) best = fmax(best, az + m * u1);
    if (u2 >= 0.0 && u2 <= L) best = fmax(best, az + m * u2);
    return best;
}

__kernel void drop(__global const real *tri, __global const int *cell_start, __global const int *cell_tris,
                   __global const real *px, __global const int *pjob,
                   __global const real *jc, __global const real *js, __global const real *jdy,
                   __global const int *jsec,
                   const real x0, const real bxw, const int nxb, const int nsec,
                   const real R, const int kind, const int off, const int npts, __global real *out) {
    int i = get_global_id(0);
    if (i >= npts) return;
    i += off;
    real x = px[i];
    int j = pjob[i];
    real best = -INFINITY;
    real xbf = floor((x - x0) / bxw);
    if (xbf >= 0.0 && xbf < (real)nxb) {
        int cell = ((int)xbf) * nsec + jsec[j];
        real c = jc[j], s = js[j], dy = jdy[j];
        real R2 = R * R;
        int k1 = cell_start[cell + 1];
        for (int k = cell_start[cell]; k < k1; ++k) {
            __global const real *p = tri + 9 * (long)cell_tris[k];
            real ax = p[0], ay = p[1] * c - p[2] * s - dy, az = p[1] * s + p[2] * c;
            real bx = p[3], by = p[4] * c - p[5] * s - dy, bz = p[4] * s + p[5] * c;
            real cx = p[6], cy = p[7] * c - p[8] * s - dy, cz = p[7] * s + p[8] * c;
            if (fmax(az, fmax(bz, cz)) <= 0.0) continue;                 /* facette sous l'axe (CPU : tzmax > 0) */
            if (fmin(ax, fmin(bx, cx)) > x + R || fmax(ax, fmax(bx, cx)) < x - R) continue;
            if (fmin(ay, fmin(by, cy)) > R || fmax(ay, fmax(by, cy)) < -R) continue;
            /* sommets */
            real d2;
            if (kind == 0) {
                d2 = (ax - x) * (ax - x) + ay * ay; if (d2 <= R2) best = fmax(best, az + sqrt(R2 - d2) - R);
                d2 = (bx - x) * (bx - x) + by * by; if (d2 <= R2) best = fmax(best, bz + sqrt(R2 - d2) - R);
                d2 = (cx - x) * (cx - x) + cy * cy; if (d2 <= R2) best = fmax(best, cz + sqrt(R2 - d2) - R);
            } else {
                d2 = (ax - x) * (ax - x) + ay * ay; if (d2 <= R2) best = fmax(best, az);
                d2 = (bx - x) * (bx - x) + by * by; if (d2 <= R2) best = fmax(best, bz);
                d2 = (cx - x) * (cx - x) + cy * cy; if (d2 <= R2) best = fmax(best, cz);
            }
            /* face */
            real ux = bx - ax, uy = by - ay, uz = bz - az, vx = cx - ax, vy = cy - ay, vz = cz - az;
            real nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
            real nl = sqrt(nx * nx + ny * ny + nz * nz);
            if (nl > 0.0) {
                nx /= nl; ny /= nl; nz /= nl;
                if (nz < 0.0) { nx = -nx; ny = -ny; nz = -nz; }
                if (nz > 1e-12) {
                    real qx, qy;
                    if (kind == 0) { qx = x - R * nx; qy = -R * ny; }
                    else {
                        real nxy = sqrt(nx * nx + ny * ny);
                        if (nxy > 0.0) { qx = x - R * nx / nxy; qy = -R * ny / nxy; } else { qx = x; qy = 0.0; }
                    }
                    if (inside_xy(qx, qy, ax, ay, bx, by, cx, cy) > 0.0) {
                        real zq = az - (nx * (qx - ax) + ny * (qy - ay)) / nz;
                        best = fmax(best, kind == 0 ? zq + R * nz - R : zq);
                    }
                }
            }
            /* arêtes */
            if (kind == 0) {
                best = fmax(best, ball_edge(x, R, ax, ay, az, bx, by, bz));
                best = fmax(best, ball_edge(x, R, bx, by, bz, cx, cy, cz));
                best = fmax(best, ball_edge(x, R, cx, cy, cz, ax, ay, az));
            } else {
                best = fmax(best, cyl_edge(x, R, ax, ay, az, bx, by, bz));
                best = fmax(best, cyl_edge(x, R, bx, by, bz, cx, cy, cz));
                best = fmax(best, cyl_edge(x, R, cx, cy, cz, ax, ay, az));
            }
        }
    }
    /* pointe jamais au-delà de l'axe (rotary._drop : np.maximum(z, 0)) ; rien trouvé : NaN */
    out[i] = isinf(best) ? NAN : fmax(best, 0.0);
}
"""

#: secteurs d'angle de la grille (2° chacun)
SECTORS = 180
#: durée visée d'un lancement du noyau (s) : très en dessous des 2 s du TDR de Windows
TARGET_S = 0.15
#: premier lot (tests facette-point) avant d'avoir mesuré la vitesse de la carte
FIRST_BUDGET = 20000000


def _np():
    import numpy

    return numpy


def tri_dist_origin(ty, tz):
    """Distance (plan YZ) de l'axe à chaque triangle ``(ty, tz)`` (n, 3) : 0 si l'axe le traverse."""
    np = _np()
    best = np.full(len(ty), np.inf)
    for i, j in ((0, 1), (1, 2), (2, 0)):
        ay, az, by, bz = ty[:, i], tz[:, i], ty[:, j], tz[:, j]
        ey, ez = by - ay, bz - az
        l2 = ey * ey + ez * ez
        with np.errstate(invalid="ignore", divide="ignore"):
            t = np.where(l2 > 0.0, np.clip(-(ay * ey + az * ez) / l2, 0.0, 1.0), 0.0)
        best = np.minimum(best, np.hypot(ay + t * ey, az + t * ez))
    d = [(ty[:, j] - ty[:, i]) * (0.0 - tz[:, i]) - (tz[:, j] - tz[:, i]) * (0.0 - ty[:, i])
         for i, j in ((0, 1), (1, 2), (2, 0))]
    inside = ((d[0] >= 0) & (d[1] >= 0) & (d[2] >= 0)) | ((d[0] <= 0) & (d[1] <= 0) & (d[2] <= 0))
    best[inside] = 0.0
    return best


def build_grid(X, y, z, f, W, sectors=SECTORS, bx=None):
    """Grille (case de X × secteur d'angle) des facettes qui peuvent toucher une fraise de demi-largeur ``W`` :
    ``(x0, bx, nxb, sectors, start, ids)`` (``start`` : début de chaque case dans ``ids``, CSR).

    Secteur d'un angle θ : ``floor(θ / Δ)``. À l'angle θ, un point de la pièce d'angle ψ = atan2(y, z) et de rayon r
    est en y = r sin(ψ - θ) : il est sous la fraise (|y| <= W) seulement si θ est à moins de asin(W / r) de ψ (ou de
    ψ + π, derrière l'axe). Une facette à la distance rmin de l'axe est donc gardée pour les θ de son étendue en
    angle élargie de asin(W / rmin), et de la même plage + π ; si rmin <= W, pour tous les angles."""
    np = _np()
    W = float(W) + 1e-6
    tx, ty, tz = X[f], y[f], z[f]
    n = len(f)
    two_pi = 2.0 * math.pi
    dsec = two_pi / sectors
    psi = np.arctan2(ty, tz)
    d1 = np.mod(psi[:, 1] - psi[:, 0] + math.pi, two_pi) - math.pi
    d2 = np.mod(psi[:, 2] - psi[:, 0] + math.pi, two_pi) - math.pi
    lo = np.minimum(0.0, np.minimum(d1, d2))
    hi = np.maximum(0.0, np.maximum(d1, d2))
    rmin = tri_dist_origin(ty, tz)
    with np.errstate(divide="ignore", invalid="ignore"):
        a = np.arcsin(np.clip(W / np.where(rmin > 0.0, rmin, 1.0), 0.0, 1.0)) + 1e-9
    full = (rmin <= W) | (hi - lo + 2.0 * a >= math.pi - 1e-9)
    s0 = np.floor(np.mod(psi[:, 0] + lo - a, two_pi) / dsec).astype(np.int64)
    width = psi[:, 0] + hi + a - (psi[:, 0] + lo - a)
    cnt = (np.floor((np.mod(psi[:, 0] + lo - a, two_pi) + width) / dsec).astype(np.int64) - s0 + 1)
    cnt = np.minimum(cnt, sectors)
    # deux plages (devant et derrière l'axe) ; facettes « pleines » : tous les secteurs une fois
    half = sectors // 2
    s_starts = np.concatenate([np.where(full, 0, s0), np.where(full, 0, s0 + half)])
    s_counts = np.concatenate([np.where(full, sectors, cnt), np.where(full, 0, cnt)])
    s_tri = np.concatenate([np.arange(n), np.arange(n)])
    keep = s_counts > 0
    s_starts, s_counts, s_tri = s_starts[keep], s_counts[keep], s_tri[keep]
    tot = int(s_counts.sum())
    rep = np.repeat(np.arange(len(s_counts)), s_counts)
    sec = (np.repeat(s_starts, s_counts) + (np.arange(tot) - np.repeat(np.cumsum(s_counts) - s_counts, s_counts)))
    sec %= sectors
    tri = s_tri[rep]
    del rep
    # doublons de secteurs (deux plages qui se recouvrent) : enlevés
    key = tri * sectors + sec
    key = np.unique(key)
    tri, sec = key // sectors, key % sectors
    del key
    # cases de X
    xmin_all, xmax_all = float(X.min()), float(X.max())
    if bx is None:
        bx = max(2.0 * W, 0.5)
    x0 = xmin_all - W - 1.0
    nxb = int(math.floor((xmax_all + W + 1.0 - x0) / bx)) + 1
    txmin, txmax = tx.min(axis=1), tx.max(axis=1)
    b_lo = np.floor((txmin - W - x0) / bx).astype(np.int64)
    b_hi = np.floor((txmax + W - x0) / bx).astype(np.int64)
    bc = (b_hi - b_lo + 1)[tri]
    tot = int(bc.sum())
    rep = np.repeat(np.arange(len(tri)), bc)
    xb = np.repeat(b_lo[tri], bc) + (np.arange(tot) - np.repeat(np.cumsum(bc) - bc, bc))
    cell = xb * sectors + sec[rep]
    ids = tri[rep]
    del rep, xb
    order = np.argsort(cell, kind="stable")
    cell, ids = cell[order], ids[order].astype(np.int32)
    start = np.searchsorted(cell, np.arange(nxb * sectors + 1)).astype(np.int32)
    return x0, float(bx), nxb, sectors, start, ids


class Engine(object):
    """Contexte OpenCL, pièce envoyée une fois, grilles gardées par demi-largeur."""

    def __init__(self, device=None):
        import pyopencl as cl

        self.cl = cl
        devs = [d for p in cl.get_platforms() for d in p.get_devices()
                if d.type & cl.device_type.GPU and d.double_fp_config]
        if not devs:
            raise RuntimeError("no OpenCL GPU with double precision")
        self.dev = devs[int(device or 0)]
        self.ctx = cl.Context([self.dev])
        self.queue = cl.CommandQueue(self.ctx)
        self.prg = cl.Program(self.ctx, KERNEL).build()
        self.kernel = cl.Kernel(self.prg, "drop")
        self.rate = None  # tests facette-point par seconde (mesuré)
        self.model_key = None
        self.grids = {}
        self._bufs = {}
        self.launches = []  # (points, tests, secondes) de chaque lancement du noyau
        self._keep = []  # tampons gardés jusqu'à la fin du processus (plantage signalé à leur libération)

    def _buffer(self, name, nbytes):
        """Tampon de travail ``name`` d'au moins ``nbytes`` octets, réutilisé d'un appel à l'autre (jamais libéré
        avant la fin du processus : plantage du pilote AMD signalé à la libération)."""
        cl = self.cl
        buf = self._bufs.get(name)
        if buf is None or buf.size < nbytes:
            buf = cl.Buffer(self.ctx, cl.mem_flags.READ_WRITE, max(int(nbytes), 64) * 2)
            self._bufs[name] = buf
            self._keep.append(buf)
        return buf

    def _upload(self, name, arr):
        np = _np()
        arr = np.ascontiguousarray(arr)
        buf = self._buffer(name, arr.nbytes)
        if arr.nbytes:
            self.cl.enqueue_copy(self.queue, buf, arr)
        return buf

    def name(self):
        return "%s (%s)" % (self.dev.name.strip(), self.dev.version.strip())

    def set_model(self, key, X, y, z, f):
        np = _np()
        if key == self.model_key:
            return
        cl = self.cl
        self.X, self.y, self.z, self.f = X, y, z, f
        tri = np.empty((len(f), 9))
        tri[:, 0::3], tri[:, 1::3], tri[:, 2::3] = X[f], y[f], z[f]
        self.tri_buf = cl.Buffer(self.ctx, cl.mem_flags.READ_ONLY | cl.mem_flags.COPY_HOST_PTR,
                                 hostbuf=np.ascontiguousarray(tri))
        self._keep.append(self.tri_buf)
        self.model_key = key
        self.grids = {}

    def grid(self, W):
        np = _np()
        key = round(float(W), 6)
        g = self.grids.get(key)
        if g is None:
            cl = self.cl
            x0, bx, nxb, sectors, start, ids = build_grid(self.X, self.y, self.z, self.f, key)
            if len(ids) == 0:
                ids = np.zeros(1, dtype=np.int32)
            mf = cl.mem_flags.READ_ONLY | cl.mem_flags.COPY_HOST_PTR
            g = dict(x0=x0, bx=bx, nxb=nxb, sectors=sectors, start=start,
                     start_buf=cl.Buffer(self.ctx, mf, hostbuf=start), ids_buf=cl.Buffer(self.ctx, mf, hostbuf=ids),
                     entries=len(ids))
            self._keep += [g["start_buf"], g["ids_buf"]]
            self.grids[key] = g
        return g

    def drop(self, jobs, kind, R, W, report=None):
        """Pointe de la fraise (``kind`` 0 boule, 1 plate ; rayon ``R``) pour chaque ``(theta, xs, dy)`` :
        liste de tableaux (NaN : rien sous la fraise), bornée à l'axe comme ``rotary._drop``."""
        np = _np()
        cl = self.cl
        g = self.grid(W)
        two_pi = 2.0 * math.pi
        dsec = two_pi / g["sectors"]
        thetas = np.array([float(j[0]) for j in jobs])
        # mêmes cos / sin que le CPU (math.cos du float Python)
        c = np.array([math.cos(t) for t in thetas.tolist()])
        s = np.array([math.sin(t) for t in thetas.tolist()])
        dys = np.array([float(j[2]) if len(j) > 2 else 0.0 for j in jobs])
        sec = (np.floor(np.mod(thetas, two_pi) / dsec).astype(np.int64) % g["sectors"]).astype(np.int32)
        sizes = np.array([len(j[1]) for j in jobs], dtype=np.int64)
        px = np.concatenate([np.asarray(j[1], dtype=float) for j in jobs]) if len(jobs) else np.zeros(0)
        pjob = np.repeat(np.arange(len(jobs), dtype=np.int32), sizes)
        out = np.full(len(px), np.nan)
        if len(px):
            xb = np.floor((px - g["x0"]) / g["bx"])
            ok = (xb >= 0) & (xb < g["nxb"])
            cell = np.where(ok, xb, 0).astype(np.int64) * g["sectors"] + sec[pjob]
            cost = np.where(ok, g["start"][cell + 1] - g["start"][cell], 0).astype(np.int64) + 1
            cum = np.cumsum(cost)
            jc = self._upload("jc", c)
            js = self._upload("js", s)
            jdy = self._upload("jdy", dys)
            jsec = self._upload("jsec", sec)
            pbuf_all = self._upload("px", px)
            jbuf_all = self._upload("pjob", pjob)
            obuf = self._buffer("out", len(px) * 8)
            a = 0
            n = len(px)
            while a < n:
                budget = FIRST_BUDGET if self.rate is None else max(1e5, self.rate * TARGET_S)
                b = int(np.searchsorted(cum, (cum[a - 1] if a else 0) + budget, "right"))
                b = min(n, max(b, a + 64))
                m = b - a
                gsz = (m + 63) // 64 * 64
                t0 = time.perf_counter()
                self.kernel(self.queue, (gsz,), (64,), self.tri_buf, g["start_buf"], g["ids_buf"], pbuf_all,
                            jbuf_all, jc, js, jdy, jsec, np.float64(g["x0"]), np.float64(g["bx"]),
                            np.int32(g["nxb"]), np.int32(g["sectors"]), np.float64(R), np.int32(kind), np.int32(a),
                            np.int32(m), obuf)
                self.queue.finish()
                dt = time.perf_counter() - t0
                work = float(cum[b - 1] - (cum[a - 1] if a else 0))
                if dt > 0.005:
                    r = work / dt
                    self.rate = r if self.rate is None else 0.5 * (self.rate + r)
                self.launches.append((m, work, dt))
                a = b
                if report is not None:
                    report(a, n)
            cl.enqueue_copy(self.queue, out, obuf)
            self.queue.finish()
        return np.split(out, np.cumsum(sizes)[:-1]) if len(jobs) else []

    def heights(self, jobs, R, bodies=(), r_all=None, report=None):
        """``RotaryModel.heights`` (fraise boule de rayon ``R``, ``bodies`` [(rayon, hauteur)]) pour chaque job."""
        np = _np()
        maxdy = max([abs(float(j[2])) for j in jobs if len(j) > 2] + [0.0])
        z = self.drop(jobs, 0, R, R + maxdy, report)
        if r_all is None:
            r_all = float(np.hypot(self.y, self.z).max())
        for radius, above in bodies or ():
            if above >= r_all - 1e-9:
                continue
            bz = self.drop(jobs, 1, float(radius), float(radius) + maxdy, report)
            z = [np.where(np.isnan(a), np.where(b - above > 0.0, b - above, np.nan), np.fmax(a, b - above))
                 for a, b in zip(z, bz)]
        return z

    def self_test(self):
        """Auto-test (~50 ms) : une facette inclinée, la boule et la plate, contre le calcul à la main."""
        np = _np()
        X = np.array([-5.0, 5.0, 0.0])
        y = np.array([-5.0, -5.0, 5.0])
        z = np.array([10.0, 10.0, 12.0])
        f = np.array([[0, 1, 2]])
        self.set_model(("selftest",), X, y, z, f)
        got_b = self.drop([(0.0, np.array([0.0, 20.0]))], 0, 1.0, 1.0)[0]
        got_c = self.drop([(0.0, np.array([0.0]))], 1, 1.0, 1.0)[0]
        # plan z = 11 + 0.2 y ; normale (0, -0.2, 1)/k : boule pointe = z(contact) + R nz - R
        k = math.sqrt(1.04)
        ball = 11.0 + 0.2 * (-1.0 * (-0.2 / k)) + 1.0 / k - 1.0
        flat = 11.0 + 0.2 * 1.0
        if not (abs(got_b[0] - ball) < 1e-9 and np.isnan(got_b[1]) and abs(got_c[0] - flat) < 1e-9):
            raise RuntimeError("GPU self-test failed: %r %r" % (got_b, got_c))
        self.model_key = None


def _serve(site):
    """Processus GPU : tâches lues sur l'entrée (chemin d'un .npz par ligne), réponses sur la sortie
    (``P fait total`` : avancement ; ``D chemin`` : résultat ; ``E message`` : échec ; ``R nom`` : prêt)."""
    if site:
        sys.path.insert(0, site)
    import numpy as np

    def say(line):
        sys.stdout.write(line + "\n")
        sys.stdout.flush()

    if os.environ.get("CAM2027_GPU_TEST_CRASH") == "start":
        os._exit(3)
    try:
        eng = Engine(os.environ.get("CAM2027_GPU_DEVICE"))
        eng.self_test()
    except Exception as e:  # pas de carte, pilote absent, auto-test faux
        say("E %s" % str(e).replace("\n", " "))
        return 2
    say("R %s" % eng.name())
    models = {}
    for line in sys.stdin:
        task = line.strip()
        if not task:
            continue
        if os.environ.get("CAM2027_GPU_TEST_CRASH") == "task":
            os._exit(3)
        if os.environ.get("CAM2027_GPU_TEST_HANG") == "task":
            time.sleep(3600)
        try:
            t = np.load(task)
            mpath = str(t["model"])
            m = models.get(mpath)
            if m is None:
                d = np.load(mpath)
                m = models[mpath] = (d["v"][:, 0].copy(), d["y"], d["z"], d["f"], float(d["r_all"]))
                if len(models) > 2:
                    models.pop(next(iter(models)))
            eng.set_model(mpath, m[0], m[1], m[2], m[3])
            sizes = t["sizes"]
            xs = t["xs"]
            ends = np.cumsum(sizes)
            jobs = [(th, xs[a:b], dy) for th, dy, a, b in zip(t["thetas"].tolist(), t["dys"].tolist(),
                                                               (ends - sizes).tolist(), ends.tolist())]
            last = [0.0]

            def report(done, total):
                now = time.time()
                if now - last[0] > 0.2:
                    last[0] = now
                    say("P %d %d" % (done, total))

            say("P 0 %d" % len(xs))
            bodies = [tuple(map(float, b)) for b in t["bodies"].reshape(-1, 2).tolist()]
            zs = eng.heights(jobs, float(t["R"]), bodies, m[4], report)
            out = task[:-4] + ".out.npy"
            np.save(out + ".part.npy", np.concatenate(zs) if zs else np.zeros(0))
            os.replace(out + ".part.npy", out)
            say("D %s" % out)
        except Exception as e:
            say("E %s: %s" % (type(e).__name__, str(e).replace("\n", " ")))
    return 0


if __name__ == "__main__":
    sys.exit(_serve(sys.argv[1] if len(sys.argv) > 1 else ""))
