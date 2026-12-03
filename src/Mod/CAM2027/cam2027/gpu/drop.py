# SPDX-License-Identifier: LGPL-2.1-or-later
"""Hauteurs de la finition 3D rotative sur la carte graphique (OpenCL, double précision) : même calcul que
``rotary.RotaryModel.heights`` (fraise boule, plate, torique ou conique à bout rond, corps plats au-dessus de la
pointe), sans OpenCamLib.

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

/* distance du point (x, 0) à la droite de l'arête dans le plan XY, calculée comme Point::xyDistanceToLine
   d'OpenCamLib (vecteur (ey, -ex) normalisé, produit scalaire), pour trancher d <= R exactement comme lui */
#define OCL_TOL 1e-7
inline real ocl_line_dist(real x, real ax, real ay, real ex, real ey) {
    real inv = 1.0 / sqrt(ey * ey + ex * ex + 0.0);
    real vx = ey * inv, vy = -ex * inv;
    return fabs(vx * (ax - x) + vy * (ay - 0.0));
}

/* contacts d'arête : hauteur de la pointe (-inf : aucun) ; *rho : distance XY du point (x, 0) au point de contact
   (rayon de contact, pour la fraise composée) */

inline real ball_edge(real x, real R, real ax, real ay, real az, real bx, real by, real bz, real *rho) {
    real ex = bx - ax, ey = by - ay;
    if (fabs(ex) < OCL_TOL && fabs(ey) < OCL_TOL) return -INFINITY;   /* arête verticale : OpenCamLib la saute */
    real L = sqrt(ex * ex + ey * ey);
    real d = ocl_line_dist(x, ax, ay, ex, ey);
    if (d > R) return -INFINITY;                 /* d <= R : même test et même distance qu'OpenCamLib */
    real s = sqrt(R * R - d * d);
    real u0 = ((x - ax) * ex + (0.0 - ay) * ey) / L;
    real m = (bz - az) / L;
    real k = sqrt(1.0 + m * m);
    real du = s * m / k;
    real uc = u0 + du;
    if (uc < 0.0 || uc > L) return -INFINITY;
    *rho = sqrt(d * d + du * du);
    return az + m * u0 + s * k - R;
}

/* CylCutter::singleEdgeDropCanonical : le plus haut des deux points à ±s (celui à -s si égalité), puis dans l'arête */
inline real cyl_edge(real x, real R, real ax, real ay, real az, real bx, real by, real bz, real *rho) {
    real ex = bx - ax, ey = by - ay;
    if (fabs(ex) < OCL_TOL && fabs(ey) < OCL_TOL) return -INFINITY;   /* arête verticale : OpenCamLib la saute */
    real L = sqrt(ex * ex + ey * ey);
    real d = ocl_line_dist(x, ax, ay, ex, ey);
    if (d > R) return -INFINITY;                 /* d <= R : même test et même distance qu'OpenCamLib */
    real s = sqrt(R * R - d * d);
    real u0 = ((x - ax) * ex + (0.0 - ay) * ey) / L;
    real m = (bz - az) / L;
    real du = (az + m * (u0 + s) > az + m * (u0 - s)) ? s : -s;
    real uc = u0 + du;
    if (uc < 0.0 || uc > L) return -INFINITY;
    *rho = sqrt(d * d + du * du);
    return az + m * uc;
}

/* BullCutter (rayon R, anneau r1, coin r2) : arête horizontale (|dz| < 1e-7) à part ; sinon ellipse décalée
   d'OpenCamLib (section du cylindre de rayon r2 autour de l'arête au niveau de l'anneau, décalée de r1) : point de
   la demi-ellipse basse dont le point décalé tombe sur la ligne du point (même solution que son solveur de Brent,
   trouvée ici par Newton, voir plus bas), centre de l'ellipse du côté le plus haut.
   Rapide : borne de la pointe (point le plus haut de la partie de l'arête à moins de R de l'axe en XY, moins la
   hauteur de la fraise au rayon d) comparée à ``lb`` (meilleure pointe déjà trouvée pour ce point) : si elle ne
   peut pas la dépasser (marge 1e-6 mm), le solveur est sauté (maximum inchangé). Solveur : avec w = sin(φ)
   l'équation devient g(w) = w (eb + r1 ea / sqrt(eb² + k w²)) = d (k = ea² - eb² = r2² L² / dz²), g croissante et
   concave sur [0, 1] : Newton depuis 0 monte sans dépasser la racine (arrêt quand w ne monte plus), sans
   trigonométrie (coûteuse en double sur la carte). */
inline real bull_h(real q, real r1, real r2) {
    return q <= r1 ? 0.0 : r2 - sqrt(fmax(r2 * r2 - (q - r1) * (q - r1), 0.0));
}

inline real bull_edge(real x, real R, real r1, real r2, real ax, real ay, real az, real bx, real by, real bz,
                      real lb) {
    real ex = bx - ax, ey = by - ay;
    if (fabs(ex) < OCL_TOL && fabs(ey) < OCL_TOL) return -INFINITY;   /* arête verticale : OpenCamLib la saute */
    real L = sqrt(ex * ex + ey * ey);
    real d = ocl_line_dist(x, ax, ay, ex, ey);
    if (d > R) return -INFINITY;
    real u0 = ((x - ax) * ex + (0.0 - ay) * ey) / L;
    real dz = bz - az;
    if (fabs(dz) < OCL_TOL) {
        if (u0 < 0.0 || u0 > L) return -INFINITY;
        return az - bull_h(d, r1, r2);
    }
    real m = dz / L;
    {   /* rejet : contact en u (e = u - u0, côté montant de l'arête) à moins de R de l'axe, rayon q >= max(d, |e|) :
           pointe <= F(e) = z(u0) + |m| e - h(max(d, |e|)), concave pour e >= 0, maximum en e* = r1 + r2 |m| / sqrt(1 + m²)
           (h'(e) = |m|) ou en d ; croissante pour e <= 0 */
        real sR = sqrt(fmax(R * R - d * d, 0.0));
        real ua = fmax(u0 - sR, 0.0), ub = fmin(u0 + sR, L);
        if (ua > ub + 1e-5) return -INFINITY;
        real mm = fabs(m), elo = m > 0.0 ? ua - u0 : u0 - ub, ehi = m > 0.0 ? ub - u0 : u0 - ua;
        real e = ehi;
        if (ehi > 0.0) e = fmin(fmax(fmax(d, r1 + r2 * mm / sqrt(1.0 + mm * mm)), fmax(elo, 0.0)), ehi);
        if (az + m * u0 + mm * e - bull_h(fmax(d, fabs(e)), r1, r2) + 1e-6 <= lb) return -INFINITY;
    }
    real ea = r2 * sqrt(L * L + dz * dz) / fabs(dz), eb = r2;
    real k = (r2 * L / dz) * (r2 * L / dz), rea = r1 * ea, eb2 = eb * eb;
    real w = 0.0, N = eb;
    for (int it = 0; it < 100; ++it) {
        N = sqrt(eb2 + k * w * w);
        real g = w * (eb + rea / N), gp = eb + rea * eb2 / (N * N * N);
        real wn = fmin(w + (d - g) / gp, 1.0);
        if (!(wn > w)) break;
        w = wn;
    }
    N = sqrt(eb2 + k * w * w);
    real s = sqrt((1.0 - w) * (1.0 + w));
    real X = ea * s + r1 * eb * s / N;
    real zp = az + m * (u0 - X), zn = az + m * (u0 + X);
    real uc, zc, sx;
    if (zp >= zn) { uc = u0 - X; zc = zp; sx = s; } else { uc = u0 + X; zc = zn; sx = -s; }
    /* point de contact : point de l'ellipse projeté (3D) sur l'arête */
    real px = uc + ea * sx;
    real lam = (px * L + (zc - az) * dz) / (L * L + dz * dz);
    real ucc = lam * L;
    if (ucc < 0.0 || ucc > L) return -INFINITY;
    return zc - r2;
}

/* ConeCutter (rayon R, hauteur ch = R / tan, longueur ln = ch + 10 comme dans BallConeCutter) :
   ConeCutter::singleEdgeDropCanonical tel quel (hyperbole avec ln, ou bord du cône) */
inline real cone_edge(real x, real R, real ch, real ln, real tana, real ax, real ay, real az, real bx, real by, real bz,
                      real *rho) {
    real ex = bx - ax, ey = by - ay;
    if (fabs(ex) < OCL_TOL && fabs(ey) < OCL_TOL) return -INFINITY;
    real L = sqrt(ex * ex + ey * ey);
    real d = ocl_line_dist(x, ax, ay, ex, ey);
    if (d > R) return -INFINITY;
    real u0 = ((x - ax) * ex + (0.0 - ay) * ey) / L;
    real m = (bz - az) / L;
    real xu = sqrt(R * R - d * d);
    real mu = (ch / R) * xu / sqrt(xu * xu + d * d);
    real sg = m < 0.0 ? -1.0 : 1.0;
    real ccu, z;
    if (fabs(m) <= fabs(mu)) {
        ccu = sg * sqrt(R * R * m * m * d * d / (ln * ln - R * R * m * m));
        z = az + m * (u0 + ccu) - ch + (R - sqrt(ccu * ccu + d * d)) / tana;
    } else {
        ccu = sg * xu;
        z = az + m * (u0 + ccu) - ch;
    }
    real uc = u0 + ccu;
    if (uc < 0.0 || uc > L) return -INFINITY;
    *rho = sqrt(d * d + ccu * ccu);
    return z;
}

/* contact avec le plan de la facette (MillingCutter::facetDrop) : vecteur rayon xyl * normale XY + nl * normale,
   pointe à ch sous le centre ; -inf si le point de contact sort du triangle ; *rho : rayon du contact (0 : plan
   horizontal, point de contact sous la pointe) */
inline real facet_tip(real x, real xyl, real nl, real ch, real ax, real ay, real az, real bx, real by,
                      real cx, real cy, real nx, real ny, real nz, real *rho) {
    real qx, qy, rz = 0.0;
    if (fabs(nx) < OCL_TOL && fabs(ny) < OCL_TOL) { qx = x; qy = 0.0; *rho = 0.0; }   /* plan horizontal */
    else {
        real nxy = sqrt(nx * nx + ny * ny);
        real rx = xyl * nx / nxy + nl * nx, ry = xyl * ny / nxy + nl * ny;
        qx = x - rx; qy = -ry; rz = nl * nz - ch;
        *rho = sqrt(rx * rx + ry * ry);
    }
    if (inside_xy(qx, qy, ax, ay, bx, by, cx, cy) == 0.0) return -INFINITY;
    return az - (nx * (qx - ax) + ny * (qy - ay)) / nz + rz;
}

/* fraises : kind 0 boule (R), 1 plate (R), 2 torique (R, P0 = r1 anneau, P1 = r2 coin), 3 boule-cône
   BallConeCutter (R = rayon du haut du cône, P0 = r1 boule, P1 = rc rayon de raccord, P2 = décalage du cône,
   P3 = décalage du corps, P4 = hauteur du cône, P5 = longueur du cône, P6 = tan(angle)) */
inline real cutter_height(real q, real R, int kind, const real *P) {
    if (kind == 0) return R - sqrt(R * R - q * q);
    if (kind == 1) return 0.0;
    if (kind == 2) return q <= P[0] ? 0.0 : P[1] - sqrt(fmax(P[1] * P[1] - (q - P[0]) * (q - P[0]), 0.0));
    return q <= P[1] + 1e-6 ? P[0] - sqrt(P[0] * P[0] - q * q) : q / P[6] + P[2];   /* CompositeCutter::height */
}

/* contacts du triangle (repère tourné) avec la fraise au point (x, 0) ; normale unitaire (nx, ny, nz >= 0).
   Fraise composée (kind 3) : chaque sous-fraise (boule, cône, corps cylindrique) comme CompositeCutter, contact
   gardé si son rayon est dans la plage de la sous-fraise (± 1e-6) ; arêtes : la plus haute des trois par
   sous-fraise, gardée si son rayon l'est. Le maximum de tous les contacts est pris (CPU : deuxième passe de
   rotary._drop pour les fraises composées, même maximum). */
inline real contact(real x, real R, int kind, const real *P, real ax, real ay, real az, real bx, real by, real bz,
                    real cx, real cy, real cz, real nx, real ny, real nz, int face) {
    real best = -INFINITY, q, rho = 0.0;
    /* sommets : distance q <= R comme MillingCutter::vertexDrop */
    q = sqrt((x - ax) * (x - ax) + ay * ay); if (q <= R) best = fmax(best, az - cutter_height(q, R, kind, P));
    q = sqrt((x - bx) * (x - bx) + by * by); if (q <= R) best = fmax(best, bz - cutter_height(q, R, kind, P));
    q = sqrt((x - cx) * (x - cx) + cy * cy); if (q <= R) best = fmax(best, cz - cutter_height(q, R, kind, P));
    if (kind == 3) {
        real r1 = P[0], rc = P[1], off1 = P[2], h2 = P[3], ch = P[4], ln = P[5], tana = P[6];
        if (face) {
            real z = facet_tip(x, 0.0, r1, r1, ax, ay, az, bx, by, cx, cy, nx, ny, nz, &rho);   /* boule */
            if (rho <= rc + 1e-6) best = fmax(best, z);
            /* corps : contact au bord (rayon R) ; le cône seul ne donne jamais plus haut que lui */
            z = facet_tip(x, R, 0.0, 0.0, ax, ay, az, bx, by, cx, cy, nx, ny, nz, &rho);
            if (rho >= R - 1e-6 && rho <= R + 1e-6) best = fmax(best, z - h2);
        }
        real top, z, rt = 0.0;
        top = -INFINITY;
        z = ball_edge(x, r1, ax, ay, az, bx, by, bz, &rho); if (z > top) { top = z; rt = rho; }
        z = ball_edge(x, r1, bx, by, bz, cx, cy, cz, &rho); if (z > top) { top = z; rt = rho; }
        z = ball_edge(x, r1, cx, cy, cz, ax, ay, az, &rho); if (z > top) { top = z; rt = rho; }
        if (rt >= -1e-6 && rt <= rc + 1e-6) best = fmax(best, top);
        top = -INFINITY;
        z = cone_edge(x, R, ch, ln, tana, ax, ay, az, bx, by, bz, &rho); if (z > top) { top = z; rt = rho; }
        z = cone_edge(x, R, ch, ln, tana, bx, by, bz, cx, cy, cz, &rho); if (z > top) { top = z; rt = rho; }
        z = cone_edge(x, R, ch, ln, tana, cx, cy, cz, ax, ay, az, &rho); if (z > top) { top = z; rt = rho; }
        if (rt >= rc - 1e-6 && rt <= R + 1e-6) best = fmax(best, top - off1);
        top = -INFINITY;
        z = cyl_edge(x, R, ax, ay, az, bx, by, bz, &rho); if (z > top) { top = z; rt = rho; }
        z = cyl_edge(x, R, bx, by, bz, cx, cy, cz, &rho); if (z > top) { top = z; rt = rho; }
        z = cyl_edge(x, R, cx, cy, cz, ax, ay, az, &rho); if (z > top) { top = z; rt = rho; }
        if (rt >= R - 1e-6 && rt <= R + 1e-6) best = fmax(best, top - h2);
        return best;
    }
    if (face) {
        real z = kind == 0 ? facet_tip(x, 0.0, R, R, ax, ay, az, bx, by, cx, cy, nx, ny, nz, &rho)
               : kind == 1 ? facet_tip(x, R, 0.0, 0.0, ax, ay, az, bx, by, cx, cy, nx, ny, nz, &rho)
               : facet_tip(x, P[0], P[1], P[1], ax, ay, az, bx, by, cx, cy, nx, ny, nz, &rho);
        best = fmax(best, z);
    }
    if (kind == 0) {
        best = fmax(best, ball_edge(x, R, ax, ay, az, bx, by, bz, &rho));
        best = fmax(best, ball_edge(x, R, bx, by, bz, cx, cy, cz, &rho));
        best = fmax(best, ball_edge(x, R, cx, cy, cz, ax, ay, az, &rho));
    } else if (kind == 1) {
        best = fmax(best, cyl_edge(x, R, ax, ay, az, bx, by, bz, &rho));
        best = fmax(best, cyl_edge(x, R, bx, by, bz, cx, cy, cz, &rho));
        best = fmax(best, cyl_edge(x, R, cx, cy, cz, ax, ay, az, &rho));
    } else {
        best = fmax(best, bull_edge(x, R, P[0], P[1], ax, ay, az, bx, by, bz, -INFINITY));
        best = fmax(best, bull_edge(x, R, P[0], P[1], bx, by, bz, cx, cy, cz, -INFINITY));
        best = fmax(best, bull_edge(x, R, P[0], P[1], cx, cy, cz, ax, ay, az, -INFINITY));
    }
    return best;
}

#define GP 8
#define WG 64

/* un groupe de travail (WG fils) par groupe d'au plus GP points voisins de la même ligne et de la même case ;
   chaque fil lit une facette sur WG de la case, la tourne une fois et la teste contre les points du groupe */
#define TEST_TRIANGLE(T)                                                                                     \
    {                                                                                                        \
        __global const real *p = tri + 9 * (long)(T);                                                       \
        real ax = p[0], ay = p[1] * c - p[2] * s - dy, az = p[1] * s + p[2] * c;                             \
        real bx = p[3], by = p[4] * c - p[5] * s - dy, bz = p[4] * s + p[5] * c;                             \
        real cx = p[6], cy = p[7] * c - p[8] * s - dy, cz = p[7] * s + p[8] * c;                             \
        if (fmax(az, fmax(bz, cz)) > zcut                                                                    \
            && !(fmin(ax, fmin(bx, cx)) > xhi + R || fmax(ax, fmax(bx, cx)) < xlo - R)                       \
            && !(fmin(ay, fmin(by, cy)) > R || fmax(ay, fmax(by, cy)) < -R)) {                              \
            real ux = bx - ax, uy = by - ay, uz = bz - az, vx = cx - ax, vy = cy - ay, vz = cz - az;         \
            real nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;                     \
            real nl = sqrt(nx * nx + ny * ny + nz * nz);                                                     \
            int face = 0;                                                                                    \
            if (nl > 0.0) {                                                                                  \
                nx /= nl; ny /= nl; nz /= nl;                                                                \
                if (nz < 0.0) { nx = -nx; ny = -ny; nz = -nz; }                                              \
                face = nz >= OCL_TOL;   /* |nz| < 1e-7 : facette verticale, sautée par OpenCamLib */                                                                           \
            }                                                                                                \
            for (int q = 0; q < GP; ++q)                                                                     \
                if (q < np)                                                                                  \
                    best[q] = fmax(best[q], contact(xs[q], R, kind, P, ax, ay, az, bx, by, bz, cx, cy, cz,   \
                                                    nx, ny, nz, face));                                      \
        }                                                                                                    \
    }

/* un groupe de travail (WG fils) par groupe d'au plus GP points voisins d'une même ligne ; les facettes du
   secteur d'angle de la ligne sont triées par X min : recherche dichotomique de la première qui peut toucher,
   puis chaque fil lit une facette sur WG (facette tournée une fois, testée contre les points du groupe) ;
   facettes longues en X (rares) : liste à part du secteur, lue en entier. Facettes sous ``zcut`` (0 : sous
   l'axe, filtre exact du CPU ; corps : sans effet sur le résultat) ignorées. */
__kernel __attribute__((reqd_work_group_size(WG, 1, 1)))
void drop(__global const real *tri, __global const real *txmin,
          __global const int *s_start, __global const int *s_ids, __global const int *l_start,
          __global const int *l_ids, const real L0,
          __global const real *px, __global const int *pjob, __global const int *gstart, __global const int *gcount,
          __global const real *jc, __global const real *js, __global const real *jdy, __global const int *jsec,
          const real R, const int kind, __global const real *cp, const real zcut, const int goff,
          __global real *out) {
    __local real red[WG * GP];
    real P[8];
    for (int i = 0; i < 8; ++i) P[i] = cp[i];
    int g = get_group_id(0) + goff;
    int lid = get_local_id(0);
    int p0 = gstart[g], np = gcount[g];
    int j = pjob[p0];
    real xs[GP], best[GP];
    real xlo = INFINITY, xhi = -INFINITY;
    for (int q = 0; q < GP; ++q) {
        xs[q] = px[p0 + (q < np ? q : 0)];
        best[q] = -INFINITY;
        xlo = fmin(xlo, xs[q]); xhi = fmax(xhi, xs[q]);
    }
    real c = jc[j], s = js[j], dy = jdy[j];
    int sec = jsec[j];
    real lo = xlo - R - L0, hi = xhi + R;
    int a = s_start[sec], b = s_start[sec + 1];
    while (a < b) {
        int m = a + ((b - a) >> 1);
        if (txmin[s_ids[m]] < lo) a = m + 1; else b = m;
    }
    int k1 = s_start[sec + 1];
    for (int k = a + lid; k < k1; k += WG) {
        int t = s_ids[k];
        if (txmin[t] > hi) break;
        TEST_TRIANGLE(t)
    }
    k1 = l_start[sec + 1];
    for (int k = l_start[sec] + lid; k < k1; k += WG) {
        int t = l_ids[k];
        TEST_TRIANGLE(t)
    }
    for (int q = 0; q < GP; ++q) red[q * WG + lid] = best[q];
    barrier(CLK_LOCAL_MEM_FENCE);
    for (int h = WG / 2; h > 0; h >>= 1) {
        if (lid < h)
            for (int q = 0; q < GP; ++q) red[q * WG + lid] = fmax(red[q * WG + lid], red[q * WG + lid + h]);
        barrier(CLK_LOCAL_MEM_FENCE);
    }
    /* pointe jamais au-delà de l'axe (rotary._drop : np.maximum(z, 0)) ; rien trouvé : NaN */
    if (lid < np) {
        real b = red[lid * WG];
        out[p0 + lid] = isinf(b) ? NAN : fmax(b, 0.0);
    }
}

/* torique en deux passes (même découpage en groupes, mêmes facettes que ``drop``) : 1) sommets et plans des facettes
   (bon marché) ; maximum du groupe par point mis en commun (mémoire locale) ; 2) arêtes (solveur d'ellipse), avec
   ce maximum comme borne : une arête (ou une facette entière, par son plus haut sommet) qui ne peut pas le dépasser
   saute le solveur. Le maximum final est celui de ``drop`` (borne = un contact réel, rejet à 1e-6 mm de marge). */
#define BULL_TRIANGLE(T, PASS)                                                                                \
    {                                                                                                         \
        __global const real *p = tri + 9 * (long)(T);                                                        \
        real ax = p[0], ay = p[1] * c - p[2] * s - dy, az = p[1] * s + p[2] * c;                              \
        real bx = p[3], by = p[4] * c - p[5] * s - dy, bz = p[4] * s + p[5] * c;                              \
        real cx = p[6], cy = p[7] * c - p[8] * s - dy, cz = p[7] * s + p[8] * c;                              \
        if (fmax(az, fmax(bz, cz)) > zcut                                                                     \
            && !(fmin(ax, fmin(bx, cx)) > xhi + R || fmax(ax, fmax(bx, cx)) < xlo - R)                        \
            && !(fmin(ay, fmin(by, cy)) > R || fmax(ay, fmax(by, cy)) < -R)) {                               \
            if (PASS == 0) {                                                                                  \
                real ux = bx - ax, uy = by - ay, uz = bz - az, vx = cx - ax, vy = cy - ay, vz = cz - az;      \
                real nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;                  \
                real nl = sqrt(nx * nx + ny * ny + nz * nz);                                                  \
                int face = 0;                                                                                 \
                if (nl > 0.0) {                                                                               \
                    nx /= nl; ny /= nl; nz /= nl;                                                             \
                    if (nz < 0.0) { nx = -nx; ny = -ny; nz = -nz; }                                           \
                    face = nz >= OCL_TOL;                                                                     \
                }                                                                                             \
                for (int q = 0; q < GP; ++q)                                                                  \
                    if (q < np) {                                                                             \
                        real x = xs[q], v, rho;                                                               \
                        v = sqrt((x - ax) * (x - ax) + ay * ay);                                              \
                        if (v <= R) best[q] = fmax(best[q], az - bull_h(v, P[0], P[1]));                     \
                        v = sqrt((x - bx) * (x - bx) + by * by);                                              \
                        if (v <= R) best[q] = fmax(best[q], bz - bull_h(v, P[0], P[1]));                     \
                        v = sqrt((x - cx) * (x - cx) + cy * cy);                                              \
                        if (v <= R) best[q] = fmax(best[q], cz - bull_h(v, P[0], P[1]));                     \
                        if (face)                                                                             \
                            best[q] = fmax(best[q], facet_tip(x, P[0], P[1], P[1], ax, ay, az, bx, by, cx, cy, \
                                                              nx, ny, nz, &rho));                             \
                    }                                                                                         \
            } else {                                                                                          \
                real zt = fmax(az, fmax(bz, cz)) + 1e-6;                                                      \
                for (int q = 0; q < GP; ++q)                                                                  \
                    if (q < np && zt > best[q]) {                                                             \
                        real x = xs[q];                                                                       \
                        best[q] = fmax(best[q], bull_edge(x, R, P[0], P[1], ax, ay, az, bx, by, bz, best[q])); \
                        best[q] = fmax(best[q], bull_edge(x, R, P[0], P[1], bx, by, bz, cx, cy, cz, best[q])); \
                        best[q] = fmax(best[q], bull_edge(x, R, P[0], P[1], cx, cy, cz, ax, ay, az, best[q])); \
                    }                                                                                         \
            }                                                                                                 \
        }                                                                                                     \
    }

__kernel __attribute__((reqd_work_group_size(WG, 1, 1)))
void drop_bull(__global const real *tri, __global const real *txmin,
               __global const int *s_start, __global const int *s_ids, __global const int *l_start,
               __global const int *l_ids, const real L0,
               __global const real *px, __global const int *pjob, __global const int *gstart,
               __global const int *gcount, __global const real *jc, __global const real *js, __global const real *jdy,
               __global const int *jsec, const real R, const int kind, __global const real *cp, const real zcut,
               const int goff, __global real *out) {
    __local real red[WG * GP];
    real P[8];
    for (int i = 0; i < 8; ++i) P[i] = cp[i];
    int g = get_group_id(0) + goff;
    int lid = get_local_id(0);
    int p0 = gstart[g], np = gcount[g];
    int j = pjob[p0];
    real xs[GP], best[GP];
    real xlo = INFINITY, xhi = -INFINITY;
    for (int q = 0; q < GP; ++q) {
        xs[q] = px[p0 + (q < np ? q : 0)];
        best[q] = -INFINITY;
        xlo = fmin(xlo, xs[q]); xhi = fmax(xhi, xs[q]);
    }
    real c = jc[j], s = js[j], dy = jdy[j];
    int sec = jsec[j];
    real lo = xlo - R - L0, hi = xhi + R;
    int a = s_start[sec], b = s_start[sec + 1];
    while (a < b) {
        int m = a + ((b - a) >> 1);
        if (txmin[s_ids[m]] < lo) a = m + 1; else b = m;
    }
    for (int pass = 0; pass < 2; ++pass) {
        if (pass == 1) {   /* maximum du groupe (sommets et plans) : borne de départ de chaque fil */
            for (int q = 0; q < GP; ++q) red[q * WG + lid] = best[q];
            barrier(CLK_LOCAL_MEM_FENCE);
            for (int h = WG / 2; h > 0; h >>= 1) {
                if (lid < h)
                    for (int q = 0; q < GP; ++q) red[q * WG + lid] = fmax(red[q * WG + lid], red[q * WG + lid + h]);
                barrier(CLK_LOCAL_MEM_FENCE);
            }
            for (int q = 0; q < GP; ++q) best[q] = red[q * WG];
            barrier(CLK_LOCAL_MEM_FENCE);
        }
        int k1 = s_start[sec + 1];
        for (int k = a + lid; k < k1; k += WG) {
            int t = s_ids[k];
            if (txmin[t] > hi) break;
            BULL_TRIANGLE(t, pass)
        }
        k1 = l_start[sec + 1];
        for (int k = l_start[sec] + lid; k < k1; k += WG) {
            int t = l_ids[k];
            BULL_TRIANGLE(t, pass)
        }
    }
    for (int q = 0; q < GP; ++q) red[q * WG + lid] = best[q];
    barrier(CLK_LOCAL_MEM_FENCE);
    for (int h = WG / 2; h > 0; h >>= 1) {
        if (lid < h)
            for (int q = 0; q < GP; ++q) red[q * WG + lid] = fmax(red[q * WG + lid], red[q * WG + lid + h]);
        barrier(CLK_LOCAL_MEM_FENCE);
    }
    if (lid < np) {
        real b = red[lid * WG];
        out[p0 + lid] = isinf(b) ? NAN : fmax(b, 0.0);
    }
}
"""

#: fraises du noyau (``kind``) : boule, plate, torique, boule-cône (OpenCamLib ``BallCutter``, ``CylCutter``,
#: ``BullCutter``, ``BallConeCutter``)
KINDS = {"ball": 0, "cyl": 1, "bull": 2, "ballcone": 3}


def cutter_params(name, *args):
    """``(kind, R, params)`` du noyau pour une fraise OpenCamLib, calculés comme ses constructeurs :
    ``("ball", d)``, ``("cyl", d)``, ``("bull", d, r)`` (r : rayon de coin), ``("ballcone", d1, d2, angle)``
    (boule de diamètre d1 tangente au cône de demi-angle ``angle`` (rad) qui monte jusqu'au diamètre d2)."""
    if name in ("ball", "cyl"):
        return KINDS[name], args[0] / 2.0, []
    if name == "bull":
        d, r = args
        return KINDS[name], d / 2.0, [d / 2.0 - r, r]
    if name == "ballcone":
        d1, d2, angle = args
        r1, R2 = d1 / 2.0, d2 / 2.0
        rc = r1 * math.cos(angle)  # BallConeCutter::BallConeCutter
        h1 = r1 - math.sqrt(r1 * r1 - rc * rc)
        off = -(rc / math.tan(angle) - h1)
        h2 = R2 / math.tan(angle) + off
        ch = R2 / math.tan(angle)  # ConeCutter(d2, angle) : longueur par défaut 10 au-dessus du cône
        return KINDS[name], R2, [r1, rc, off, h2, ch, ch + 10.0, math.tan(angle)]
    raise ValueError("cutter not supported on the GPU: %r" % (name,))


#: secteurs d'angle de la grille (1° chacun)
SECTORS = 360
#: durée visée d'un lancement du noyau (s) : très en dessous des 2 s du TDR de Windows
TARGET_S = 0.15


def _env_float(name, default):
    try:
        v = float(os.environ.get(name, default))
    except ValueError:
        return default
    return v if v == v and v >= 0.0 else default


#: bridage (carte partagée, par ex. un jeu en cours) : durée visée d'un lancement, pause après chaque lancement en
#: multiple de sa durée, et durée au-delà de laquelle le calcul GPU s'arrête (erreur : calcul CPU)
THROTTLE_TARGET_S = _env_float("CAM2027_GPU_TARGET_S", TARGET_S)
THROTTLE_PAUSE = _env_float("CAM2027_GPU_PAUSE", 0.0)
MAX_LAUNCH_S = _env_float("CAM2027_GPU_MAX_LAUNCH_S", float("inf"))
#: premier lot (facettes lues par les groupes) avant d'avoir mesuré la vitesse de la carte
FIRST_BUDGET = 2000000
#: points au plus par groupe de travail (``GP`` du noyau)
GROUP = 8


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


def build_grid(X, y, z, f, W, sectors=SECTORS, rcut=None):
    """Listes par secteur d'angle des facettes qui peuvent toucher une fraise de demi-largeur ``W``, triées par X
    min : ``dict(sectors, L0, s_start, s_ids, l_start, l_ids, hist, hx0, hbx)`` (CSR ; ``l_*`` : facettes plus
    longues que ``L0`` en X ; ``hist`` : nombre de facettes par secteur et tranche de X, pour répartir le travail).
    ``rcut`` : facettes dont tous les sommets sont à moins de ``rcut`` de l'axe écartées (corps).

    Secteur d'un angle θ : ``floor(θ / Δ)``. À l'angle θ, un point de la pièce d'angle ψ = atan2(y, z) et de rayon r
    est en y = r sin(ψ - θ) : il est sous la fraise (|y| <= W) seulement si θ est à moins de a = asin(W / r) de ψ, ou
    de ψ + π (derrière l'axe). Une facette à la distance rmin de l'axe est donc gardée pour les θ de son étendue en
    angle [lo, hi] élargie de asin(W / rmin) ; si rmin <= W, pour tous les angles. Derrière l'axe : la facette
    ne compte que si un de ses sommets est devant (z > 0 après rotation, filtre exact du noyau), donc à moins de
    π/2 de θ, alors qu'un de ses points est à moins de a de θ + π : son étendue vaut au moins π/2 - a. Seules ces
    facettes (rares : près de l'axe ou très grandes) sont gardées derrière l'axe, et alors pour tous les angles."""
    np = _np()
    W = float(W) + 1e-6
    tx = X[f]
    txmin, txmax = tx.min(axis=1), tx.max(axis=1)
    if rcut is not None:
        sel = np.flatnonzero(np.hypot(y, z)[f].max(axis=1) > rcut)
    else:
        sel = np.arange(len(f))
    # tri par X min une fois : les listes des secteurs le restent (tri stable par secteur ensuite)
    sel = sel[np.argsort(txmin[sel], kind="stable")]
    fs = f[sel]
    ty, tz = y[fs], z[fs]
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
    full = (rmin <= W) | (hi - lo + 2.0 * a >= math.pi - 1e-9) | (hi - lo >= math.pi / 2.0 - a - 1e-9)
    start = np.mod(psi[:, 0] + lo - a, two_pi)
    s0 = np.floor(start / dsec).astype(np.int64)
    cnt = np.floor((start + (hi - lo + 2.0 * a)) / dsec).astype(np.int64) - s0 + 1
    cnt = np.where(full, sectors, np.minimum(cnt, sectors))
    s0 = np.where(full, 0, s0)
    del psi, d1, d2, lo, hi, rmin, a, start, ty, tz
    ext = (txmax - txmin)[sel]
    L0 = max(1.0, float(np.quantile(ext, 0.999)) if len(ext) else 1.0)
    long_ = ext > L0
    out = {"sectors": sectors, "L0": L0}
    xmin_all = float(X.min()) - W - 1.0
    hbx = 2.0
    nh = int((float(X.max()) + W + 1.0 - xmin_all) / hbx) + 2
    for name, part in (("s", ~long_), ("l", long_)):
        idx = np.flatnonzero(part)
        c1 = cnt[idx]
        tot = int(c1.sum())
        rep = np.repeat(idx.astype(np.int32), c1)
        sec = (np.repeat(s0[idx], c1) + (np.arange(tot) - np.repeat(np.cumsum(c1) - c1, c1))) % sectors
        sec = sec.astype(np.int16)
        order = np.argsort(sec, kind="stable")  # tri par base pour 16 bits : ordre des X min gardé
        sec, rep = sec[order], rep[order]
        del order
        if tot >= 2 ** 31 - 1:  # index 32 bits du noyau
            raise ValueError("grid too large for the GPU kernel (%d entries)" % tot)
        out[name + "_start"] = np.searchsorted(sec, np.arange(sectors + 1)).astype(np.int32)
        out[name + "_ids"] = sel[rep].astype(np.int32)
        if name == "s":
            hb = np.clip(((txmin[sel][rep] - xmin_all) / hbx).astype(np.int64), 0, nh - 1)
            out["hist"] = np.bincount(sec.astype(np.int64) * nh + hb, minlength=sectors * nh).reshape(sectors, nh)
        del sec, rep
    out["hx0"], out["hbx"] = xmin_all, hbx
    return out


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
        self.kernel_bull = cl.Kernel(self.prg, "drop_bull")  # torique : deux passes (borne commune)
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
        try:  # nom commercial (extension AMD), sinon nom de puce (« gfx1100 »)
            board = self.dev.board_name_amd.strip("\x00 ")
        except Exception:
            board = ""
        return "%s (%s)" % (board or self.dev.name.strip(), self.dev.version.strip())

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
        self.txmin = np.ascontiguousarray(X[f].min(axis=1))
        self.txmin_buf = cl.Buffer(self.ctx, cl.mem_flags.READ_ONLY | cl.mem_flags.COPY_HOST_PTR, hostbuf=self.txmin)
        self._keep += [self.tri_buf, self.txmin_buf]
        self.model_key = key
        self.grids = {}

    def grid(self, W, rcut=None):
        np = _np()
        # seuil des corps arrondi vers le bas : jamais une facette utile écartée
        key = (round(float(W), 6), None if rcut is None else math.floor(float(rcut) * 1e6) / 1e6)
        g = self.grids.get(key)
        if g is None:
            cl = self.cl
            g = build_grid(self.X, self.y, self.z, self.f, key[0], rcut=key[1])
            mf = cl.mem_flags.READ_ONLY | cl.mem_flags.COPY_HOST_PTR
            for name in ("s_start", "s_ids", "l_start", "l_ids"):
                arr = g[name] if len(g[name]) else np.zeros(1, dtype=np.int32)
                g[name + "_buf"] = cl.Buffer(self.ctx, mf, hostbuf=arr)
                self._keep.append(g[name + "_buf"])
            g["cum"] = np.cumsum(g["hist"], axis=1)
            g["entries"] = len(g["s_ids"]) + len(g["l_ids"])
            self.grids[key] = g
        return g

    def drop(self, jobs, kind, R, W, report=None, zcut=0.0, params=()):
        """Pointe de la fraise (``kind`` : ``KINDS`` ; rayon ``R``, ``params`` : ``cutter_params``) pour chaque
        ``(theta, xs, dy)`` :
        liste de tableaux (NaN : rien sous la fraise), bornée à l'axe comme ``rotary._drop``. ``zcut`` > 0 (corps) :
        facettes sous cette hauteur ignorées (résultat utile inchangé au-dessus)."""
        np = _np()
        cl = self.cl
        g = self.grid(W, zcut if zcut > 0.0 else None)
        two_pi = 2.0 * math.pi
        dsec = two_pi / g["sectors"]
        thetas = [float(j[0]) for j in jobs]
        # mêmes cos / sin que le CPU (math.cos du float Python)
        c = np.array([math.cos(t) for t in thetas])
        s = np.array([math.sin(t) for t in thetas])
        dys = np.array([float(j[2]) if len(j) > 2 else 0.0 for j in jobs])
        # secteur de l'angle réellement appliqué (atan2 des mêmes cos / sin : juste aussi pour les grands angles)
        sec = np.floor(np.mod(np.arctan2(s, c), two_pi) / dsec).astype(np.int64) % g["sectors"]
        sizes = np.array([len(j[1]) for j in jobs], dtype=np.int64)
        px = np.concatenate([np.asarray(j[1], dtype=float) for j in jobs]) if len(jobs) else np.zeros(0)
        n = len(px)
        out = np.full(n, np.nan)
        if not n:
            return np.split(out, np.cumsum(sizes)[:-1]) if len(jobs) else []
        pjob = np.repeat(np.arange(len(jobs), dtype=np.int32), sizes)
        # groupes : points consécutifs de la même ligne, GROUP au plus
        brk = np.ones(n, dtype=bool)
        brk[1:] = pjob[1:] != pjob[:-1]
        run = np.cumsum(brk) - 1
        rank = np.arange(n) - np.flatnonzero(brk)[run]
        brk |= (rank % GROUP) == 0
        gstart = np.flatnonzero(brk).astype(np.int32)
        gcount = np.diff(np.r_[gstart, n]).astype(np.int32)
        # travail d'un groupe ~ facettes du secteur dans sa fenêtre de X (histogramme) + facettes longues
        gend = gstart + gcount
        gx = [np.minimum.reduceat(px, gstart), np.maximum.reduceat(px, gstart)]
        gsec = sec[pjob[gstart]]
        nh = g["hist"].shape[1]
        hb0 = np.clip(((gx[0] - R - g["L0"] - g["hx0"]) / g["hbx"]).astype(np.int64) - 1, 0, nh - 1)
        hb1 = np.clip(((gx[1] + R - g["hx0"]) / g["hbx"]).astype(np.int64) + 1, 0, nh - 1)
        cost = g["cum"][gsec, hb1] - np.where(hb0 > 0, g["cum"][gsec, np.maximum(hb0 - 1, 0)], 0)
        cost = cost + (g["l_start"][gsec + 1] - g["l_start"][gsec]) + 64
        cum = np.cumsum(cost.astype(np.int64))
        del gend
        bufs = [self._upload(k, v) for k, v in (("px", px), ("pjob", pjob), ("gstart", gstart), ("gcount", gcount),
                                                ("jc", c), ("js", s), ("jdy", dys), ("jsec", sec.astype(np.int32)))]
        cp = np.zeros(8)
        cp[:len(params)] = params
        cbuf = self._upload("cp", cp)
        obuf = self._buffer("out", n * 8)
        ng = len(gstart)
        a = 0
        while a < ng:
            budget = FIRST_BUDGET if self.rate is None else max(1e5, self.rate * THROTTLE_TARGET_S)
            b = int(np.searchsorted(cum, (cum[a - 1] if a else 0) + budget, "right"))
            b = min(ng, max(b, a + 1))
            t0 = time.perf_counter()
            kern = self.kernel_bull if kind == KINDS["bull"] else self.kernel  # torique : noyau en deux passes
            kern(self.queue, ((b - a) * 64,), (64,), self.tri_buf, self.txmin_buf, g["s_start_buf"],
                 g["s_ids_buf"], g["l_start_buf"], g["l_ids_buf"], np.float64(g["L0"]), *bufs,
                 np.float64(R), np.int32(kind), cbuf, np.float64(zcut), np.int32(a), obuf)
            self.queue.finish()
            dt = time.perf_counter() - t0
            work = float(cum[b - 1] - (cum[a - 1] if a else 0))
            if dt > 0.005:
                r = work / dt
                self.rate = r if self.rate is None else 0.5 * (self.rate + r)
            self.launches.append((b - a, work, dt))
            if dt > MAX_LAUNCH_S:
                raise RuntimeError("GPU kernel launch took %.2f s (limit %.2f s)" % (dt, MAX_LAUNCH_S))
            if THROTTLE_PAUSE > 0.0:
                time.sleep(THROTTLE_PAUSE * dt)
            a = b
            if report is not None:
                report(int(gstart[b - 1] + gcount[b - 1]), n)
        cl.enqueue_copy(self.queue, out, obuf)
        self.queue.finish()
        return np.split(out, np.cumsum(sizes)[:-1])

    def heights(self, jobs, R, bodies=(), r_all=None, report=None, kind=0, params=()):
        """``RotaryModel.heights`` (fraise ``kind`` de rayon ``R`` et de paramètres ``params`` (``cutter_params``),
        ``bodies`` [(rayon, hauteur)]) pour chaque job."""
        np = _np()
        maxdy = max([abs(float(j[2])) for j in jobs if len(j) > 2] + [0.0])
        if maxdy > 0.0:  # demi-largeur arrondie au demi-millimètre au-dessus : grille gardée d'un appel à l'autre
            maxdy = math.ceil(maxdy * 2.0) / 2.0
        z = self.drop(jobs, kind, R, R + maxdy, report, params=params)
        if r_all is None:
            r_all = float(np.hypot(self.y, self.z).max())
        for radius, above in bodies or ():
            if above >= r_all - 1e-9:
                continue
            radius = round(float(radius), 6)  # même rayon que la fraise du corps côté CPU (rotary._body_cutter)
            bz = self.drop(jobs, 1, radius, radius + maxdy, report, zcut=max(0.0, float(above)))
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
    """Processus GPU : tâches lues sur l'entrée binaire (``T taille`` puis le .npz de la tâche, par le tube : pas de
    fichier d'échange, dont la première ouverture coûte 0,05 à 0,64 s avec l'antivirus), réponses sur la sortie
    binaire (``P fait total`` : avancement ; ``D taille`` puis le .npy / .npz du résultat ; ``E message`` : échec ;
    ``R nom`` : prêt). La pièce (``model``) n'est envoyée qu'une fois, avec sa première tâche (``m_*``)."""
    if site:
        sys.path.insert(0, site)
    import io

    import numpy as np

    out_stream, in_stream = sys.stdout.buffer, sys.stdin.buffer

    def say(line):
        out_stream.write((line + "\n").encode("utf-8", "replace"))
        out_stream.flush()

    def send(data):
        out_stream.write(b"D %d\n" % len(data))
        out_stream.write(data)
        out_stream.flush()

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
    while True:
        line = in_stream.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        payload = None
        if line.startswith(b"T "):
            try:
                n = int(line[2:])
            except ValueError:
                n = -1
            if n >= 0:
                payload = in_stream.read(n)
                if len(payload) < n:  # entrée fermée en cours de tâche
                    break
        if os.environ.get("CAM2027_GPU_TEST_CRASH") == "task":
            os._exit(3)
        if os.environ.get("CAM2027_GPU_TEST_HANG") == "task":
            time.sleep(3600)
        try:
            if payload is None:
                raise ValueError("bad task header %r" % line[:40])
            t = np.load(io.BytesIO(payload))
            if "task" in t.files:  # autres tâches : ``cells`` (rotary_cells, contrôle 4 axes), sinon heightmap.py (3 axes)
                if str(t["task"]) == "cells":
                    send(_serve_task(eng, t, say))
                else:
                    send(_heightmap_task(eng, t, say))
                continue
            mpath = str(t["model"])
            m = models.get(mpath)
            if m is None:
                if "m_v" not in t.files:
                    raise KeyError("model %s not sent" % mpath)
                m = models[mpath] = (t["m_v"][:, 0].copy(), t["m_y"], t["m_z"], t["m_f"], float(t["m_r_all"]))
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
            kind = int(t["kind"]) if "kind" in t.files else 0
            params = t["params"].tolist() if "params" in t.files else ()
            zs = eng.heights(jobs, float(t["R"]), bodies, m[4], report, kind, params)
            buf = io.BytesIO()
            np.save(buf, np.concatenate(zs) if zs else np.zeros(0))
            send(buf.getvalue())
        except Exception as e:
            say("E %s: %s" % (type(e).__name__, str(e).replace("\n", " ")))
    return 0


def _serve_task(eng, t, say):
    """Tâche nommée (``task`` dans le .npz) du processus GPU : ``cells`` (``rotary_cells.CellsEngine``, même
    contexte OpenCL). Contenu de la réponse ``D`` : .npz des tableaux rendus."""
    import io

    import numpy as np

    kind = str(t["task"])
    if kind != "cells":
        raise ValueError("unknown GPU task %r" % kind)
    cells = getattr(eng, "cells_engine", None)
    if cells is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "cam2027_gpu_rotary_cells", os.path.join(os.path.dirname(os.path.abspath(__file__)), "rotary_cells.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        cells = eng.cells_engine = mod.CellsEngine(eng)
    last = [0.0]

    def report(done, total):
        now = time.time()
        if now - last[0] > 0.2:
            last[0] = now
            say("P %d %d" % (done, total))

    res = cells.run(t, report, THROTTLE_TARGET_S, THROTTLE_PAUSE, MAX_LAUNCH_S)
    buf = io.BytesIO()
    np.savez(buf, **res)
    return buf.getvalue()


def _heightmap_task(eng, t, say):
    """Tâche ``heightmap.serve`` (module voisin chargé par chemin : ``-I`` n'ajoute pas ce dossier à
    ``sys.path``) ; contenu du résultat (.npy)."""
    import importlib.util
    import io

    import numpy as np

    mod = sys.modules.get("cam2027_gpu_heightmap")
    if mod is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "heightmap.py")
        spec = importlib.util.spec_from_file_location("cam2027_gpu_heightmap", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules["cam2027_gpu_heightmap"] = mod
    last = [0.0]

    def report(done, total):
        now = time.time()
        if now - last[0] > 0.2:
            last[0] = now
            say("P %d %d" % (done, total))

    buf = io.BytesIO()
    np.save(buf, mod.serve(eng, t, report))
    return buf.getvalue()


# -- noyau « float32 + double » (kernels32.py) : boule, plate, boule-cône et corps ; même résultat que le noyau
# double au bit près, plus rapide. ``CAM2027_GPU_FP32=0`` : noyau double seul.

def _kernels32():
    try:
        from . import kernels32
    except ImportError:  # processus GPU (``python -I drop.py``) : module chargé depuis son fichier
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "cam2027_gpu_kernels32", os.path.join(os.path.dirname(os.path.abspath(__file__)), "kernels32.py"))
        kernels32 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(kernels32)
    return kernels32


#: fraises passées par le noyau mixte par défaut (plus rapide mesuré sur la carpe et la figurine)
FP32_DEFAULT = ("ball", "cyl", "ballcone")


def fp32_kinds():
    """Fraises (``KINDS``) du noyau mixte : ``CAM2027_GPU_FP32`` = ``0`` (aucune), ``1`` (``FP32_DEFAULT``) ou
    liste de noms (``ball,cyl,ballcone``)."""
    v = os.environ.get("CAM2027_GPU_FP32", "1").strip()
    names = FP32_DEFAULT if v == "1" else () if v == "0" else [n.strip() for n in v.split(",")]
    return tuple(KINDS[n] for n in names if n in KINDS and n != "bull")


def fp32_wanted():
    return bool(fp32_kinds())


_engine_init, _engine_drop = Engine.__init__, Engine.drop


def _init_mixed(self, device=None):
    _engine_init(self, device)
    self.mixed, self.mixed_error = None, None
    if fp32_wanted():
        try:
            self.mixed = _kernels32().Mixed(self, KERNEL, self.kernel)
            self.mixed.kinds = fp32_kinds()
            self.kernel = self.mixed
        except Exception as e:  # noyau mixte non compilé : noyau double seul (même résultat)
            self.mixed_error = "%s: %s" % (type(e).__name__, e)


def _drop_mixed(self, jobs, kind, *args, **kwargs):
    if getattr(self, "mixed", None) is not None:
        self.mixed.kind = int(kind)
    return _engine_drop(self, jobs, kind, *args, **kwargs)


_engine_name = Engine.name


def _name_mixed(self):
    """Nom de la carte, `` + float32`` quand le noyau mixte est actif (état du GPU dans Fraiz)."""
    return _engine_name(self) + (" + float32" if getattr(self, "mixed", None) is not None else "")


Engine.__init__, Engine.drop, Engine.name = _init_mixed, _drop_mixed, _name_mixed


if __name__ == "__main__":
    sys.exit(_serve(sys.argv[1] if len(sys.argv) > 1 else ""))
