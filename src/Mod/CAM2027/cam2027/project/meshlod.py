# SPDX-License-Identifier: LGPL-2.1-or-later
"""Maillage allégé pour le calcul des parcours, à écart garanti de la surface d'origine.

Un modèle importé d'un STL de 1,15 M triangles (carpe koï de l'utilisateur) coûtait ~5 s par angle à
OpenCamLib pour l'ébauche 4 axes (tri des facettes et surface de chaque angle) : plusieurs dizaines de minutes.
Le calcul des parcours se fait donc sur un maillage allégé (``Mesh.decimate`` de FreeCAD, ~20 % des triangles),
corrigé pour que l'écart à la surface d'origine ne dépasse jamais ``tol`` (0,02 mm par défaut) :

- **sens entaille** (surface d'origine loin de la surface allégée : la fraise posée sur la surface allégée
  entrerait dans la pièce) : distance exacte (point-triangle) à la surface allégée de chaque sommet et du centre
  de chaque triangle d'origine (carpe : triangles de 0,2 mm, un point mesuré tous les 0,1 mm au plus). Les
  triangles d'origine au-delà de ``tol`` sont ajoutés tels quels au maillage allégé (écart nul). Une fraise posée
  sur la surface allégée ne pénètre pas la pièce de plus que cet écart : un point de la pièce dans la fraise à la
  profondeur ``p`` a un point de la surface allégée à moins de l'écart, hors de la fraise, donc ``p`` <= écart.
- **sens surépaisseur** (surface allégée au-dessus de la pièce : matière laissée en plus) : distance exacte à la
  surface d'origine en 10 points de chaque triangle allégé (sommets, tiers des côtés, centre) ; les triangles
  allégés au-delà de ``tol`` sont retirés (les triangles d'origine dessous sont alors remis par la passe
  d'entaille).

Les distances aux surfaces sont mesurées sur les ``CANDIDATES`` triangles les plus proches (centres) : une
distance mesurée n'est jamais sous la vraie (au pire un triangle remis de trop).

Les petits maillages (moins de ``MIN_TRIANGLES``) et les formes non issues d'un maillage ne sont pas touchés.
Le contrôle matière garde la pièce entière (``sim``) : il juge les parcours calculés sur le maillage allégé.

Le même fichier sert de programme au processus de calcul (``python.exe meshlod.py entrée.npz sortie.npz``) : avec
l'interface, l'allègement (un appel C++ de ~10 s) tourne à part, l'interface garde la main.
"""

import hashlib
import os
import subprocess
import sys
import tempfile
import time

#: écart maximal par défaut à la surface d'origine (mm) ; 0 : maillage d'origine
DEFAULT_TOL = 0.02
#: en dessous, maillage gardé tel quel (le calcul y est déjà rapide)
MIN_TRIANGLES = 50000
#: part des triangles visée par ``Mesh.decimate`` (carpe : 1,15 M -> 230 k avant correction)
KEEP_RATIO = 0.2
#: part des triangles après correction (carpe : 1,15 M -> 314 k), pour l'estimation du temps de calcul
EXPECTED_RATIO = 0.27
#: triangles allégés les plus proches essayés pour chaque triangle d'origine
CANDIDATES = 8
CHUNK = 60000
#: fils des mesures de distance (``distance_to``) ; un morceau de ``CHUNK`` / 2 points garde ~100 Mo
WORKERS = 8

_CACHE = {}
CACHE_MAX = 2


def _closest(p, a, b, c):
    """Point le plus proche de ``p`` sur chaque triangle ``(a, b, c)`` (tableaux (n, 3), Ericson 5.1.5). Région de
    chaque point d'abord (sommet, côté, intérieur ; même priorité que les ``np.where`` successifs d'avant), puis le
    point de sa seule région : mêmes opérations élément par élément, résultat identique au bit près."""
    import numpy as np

    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = (ab * ap).sum(1), (ac * ap).sum(1)
    bp = p - b
    d3, d4 = (ab * bp).sum(1), (ac * bp).sum(1)
    cp = p - c
    d5, d6 = (ab * cp).sum(1), (ac * cp).sum(1)
    vc = d1 * d4 - d3 * d2
    vb = d5 * d2 - d1 * d6
    va = d3 * d6 - d5 * d4
    region = np.zeros(len(p), dtype=np.int8)  # 0 : intérieur ; la dernière région vraie l'emporte
    with np.errstate(invalid="ignore"):
        region[(va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)] = 1  # côté bc
        region[(vb <= 0) & (d2 >= 0) & (d6 <= 0)] = 2  # côté ac
        region[(d6 >= 0) & (d5 <= d6)] = 3  # sommet c
        region[(vc <= 0) & (d1 >= 0) & (d3 <= 0)] = 4  # côté ab
        region[(d3 >= 0) & (d4 <= d3)] = 5  # sommet b
        region[(d1 <= 0) & (d2 <= 0)] = 6  # sommet a
    q = np.empty_like(p)
    with np.errstate(divide="ignore", invalid="ignore"):
        i = np.flatnonzero(region == 0)
        den = va[i] + vb[i] + vc[i]
        q[i] = a[i] + ab[i] * (vb[i] / den)[:, None] + ac[i] * (vc[i] / den)[:, None]
        i = np.flatnonzero(region == 1)
        w = (d4[i] - d3[i]) / ((d4[i] - d3[i]) + (d5[i] - d6[i]))
        q[i] = b[i] + (c[i] - b[i]) * w[:, None]
        i = np.flatnonzero(region == 2)
        q[i] = a[i] + ac[i] * (d2[i] / (d2[i] - d6[i]))[:, None]
        i = np.flatnonzero(region == 4)
        q[i] = a[i] + ab[i] * (d1[i] / (d1[i] - d3[i]))[:, None]
    for code, corner in ((3, c), (5, b), (6, a)):
        i = region == code
        q[i] = corner[i]
    return q


def point_triangle_distance(p, a, b, c):
    """Distance de chaque point ``p`` au triangle ``(a, b, c)`` de même rang ; inf pour un triangle dégénéré."""
    import numpy as np

    d = np.linalg.norm(p - _closest(p, a, b, c), axis=1)
    return np.where(np.isfinite(d), d, np.inf)


def _tree(v, f):
    from scipy.spatial import cKDTree

    return cKDTree(v[f].mean(axis=1))


def distance_to(points, v, f, tree=None, k=CANDIDATES):
    """Distance de chaque point à la surface ``(v, f)`` : la plus petite distance exacte aux ``k`` triangles dont
    le centre est le plus proche (jamais sous la vraie distance). Morceaux de points répartis sur ``WORKERS``
    fils (numpy et l'arbre rendent le GIL) ; chaque point ne dépend que de lui : résultat identique au bit près."""
    import numpy as np

    tree = tree or _tree(v, f)
    k = min(k, len(f))
    corners = v[f]  # (triangles, 3 sommets, 3)
    out = np.empty(len(points))
    step = max(1, CHUNK // 2)

    def part(s):
        pts = points[s:s + step]
        _d, cand = tree.query(pts, k=k)
        tri = corners[cand.ravel()]
        p = np.repeat(pts, k, axis=0)
        d = point_triangle_distance(p, tri[:, 0], tri[:, 1], tri[:, 2])
        out[s:s + step] = d.reshape(len(pts), k).min(axis=1)

    starts = range(0, len(points), step)
    workers = max(1, min(WORKERS, (os.cpu_count() or 2) - 1, len(starts)))
    if workers == 1:
        for s in starts:
            part(s)
        return out
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(part, starts))
    return out


def gouge(va, fa, vb, fb, tree=None):
    """Écart de chaque triangle d'origine ``fa`` à la surface ``(vb, fb)`` : distance la plus grande de ses trois
    sommets et de son centre (triangles d'origine de 0,2 mm sur la carpe : un point mesuré tous les 0,1 mm)."""
    import numpy as np

    tree = tree or _tree(vb, fb)
    dv = distance_to(va, vb, fb, tree)
    dc = distance_to(va[fa].mean(axis=1), vb, fb, tree)
    return np.maximum(dv[fa].max(axis=1), dc)


#: points de chaque triangle allégé où la surépaisseur est mesurée (barycentriques : sommets, tiers, centre)
_SAMPLES = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (2 / 3., 1 / 3., 0), (1 / 3., 2 / 3., 0), (0, 2 / 3., 1 / 3.),
            (0, 1 / 3., 2 / 3.), (2 / 3., 0, 1 / 3.), (1 / 3., 0, 2 / 3.), (1 / 3., 1 / 3., 1 / 3.)]


def excess(vb, fb, va, fa, tree=None):
    """Distance à la surface ``(va, fa)`` mesurée en 10 points de chaque triangle ``fb`` (la plus grande)."""
    import numpy as np

    w = np.array(_SAMPLES, dtype=float)
    pts = np.einsum("sj,njk->nsk", w, vb[fb]).reshape(-1, 3)
    return distance_to(pts, va, fa, tree).reshape(len(fb), len(w)).max(axis=1)


def _decimate(v, f, ratio):
    import Mesh
    import numpy as np

    m = Mesh.Mesh()
    m.addFacets(v[f].tolist())
    m.decimate(0.0, 1.0 - ratio)
    pts, fac = m.Topology
    return (np.array([(p.x, p.y, p.z) for p in pts], dtype=float).reshape(-1, 3),
            np.asarray(fac, dtype=np.int64).reshape(-1, 3))


def _merge(vb, fb, va, fa):
    """Surface ``(vb, fb)`` plus les triangles ``fa`` (sommets ``va``) : ``(sommets, triangles)``."""
    import numpy as np

    if not len(fa):
        return vb, fb
    used, inv = np.unique(fa.ravel(), return_inverse=True)
    return np.vstack([vb, va[used]]), np.vstack([fb, inv.reshape(-1, 3) + len(vb)])


def reduce(v, f, tol=DEFAULT_TOL, ratio=KEEP_RATIO):
    """Maillage allégé de ``(v, f)`` à ``tol`` près (voir le module) : ``(sommets, triangles, info)``.
    ``info`` : ``before``, ``after``, ``tol``, ``gouge`` (plus grand écart d'entaille mesuré, ≤ tol), ``excess`` (plus grande
    surépaisseur mesurée, ≤ tol), ``restored`` (triangles d'origine remis), ``seconds``."""
    import numpy as np

    t0 = time.perf_counter()
    v = np.asarray(v, dtype=float)
    f = np.asarray(f, dtype=np.int64)
    vb, fb = _decimate(v, f, ratio)
    ex = excess(vb, fb, v, f, _tree(v, f))
    fb = fb[ex <= tol]  # trop au-dessus de la pièce : retirés (remplacés ci-dessous par les triangles d'origine)
    ex_max = float(ex[ex <= tol].max()) if len(fb) else 0.0
    dev = gouge(v, f, vb, fb) if len(fb) else np.full(len(f), np.inf)
    bad = ~(dev <= tol)
    vo, fo = _merge(vb, fb, v, f[bad])
    info = {"before": int(len(f)), "after": int(len(fo)), "tol": float(tol), "restored": int(bad.sum()),
            "gouge": float(dev[~bad].max()) if (~bad).any() else 0.0, "excess": ex_max,
            "seconds": round(time.perf_counter() - t0, 2)}
    return vo, fo, info


def _key(v, f, tol):
    h = hashlib.md5()
    h.update(memoryview(v).cast("B"))
    h.update(memoryview(f).cast("B"))
    return h.hexdigest(), float(tol)


def _python():
    import FreeCAD

    exe = os.path.join(FreeCAD.getHomePath(), "bin", "python.exe")
    return exe if os.path.isfile(exe) else None


def _gui_up():
    try:
        import FreeCAD

        return bool(FreeCAD.GuiUp)
    except Exception:
        return False


def _in_process(v, f, tol):
    """``reduce`` dans un processus à part (l'interface garde la main) ; None en cas d'échec."""
    import numpy as np

    from . import workers

    exe = _python()
    if exe is None:
        return None
    tmp = tempfile.mkdtemp(prefix="cam2027-meshlod-")
    src, out = os.path.join(tmp, "in.npz"), os.path.join(tmp, "out.npz")
    proc = None
    try:
        np.savez(src, v=v, f=f, tol=np.array(float(tol)), root=np.array(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
        proc = workers.start([exe, "-I", os.path.abspath(__file__), src, out], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        if not workers.wait([proc], label="mesh reduction") or proc.returncode != 0 or not os.path.isfile(out):
            return None
        d = np.load(out)
        import json

        return d["v"], d["f"], json.loads(str(d["info"]))
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
        for name in os.listdir(tmp):
            try:
                os.remove(os.path.join(tmp, name))
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass


def for_toolpath(v, f, tol=DEFAULT_TOL):
    """Triangles ``(v, f)`` d'un maillage importé pour le calcul d'un parcours : allégés à ``tol`` près (mémorisés
    pour le même maillage et la même tolérance), ou tels quels (petit maillage, ``tol`` nul). ``(v, f, info)``,
    ``info`` None si rien n'a été fait."""
    import numpy as np

    v = np.ascontiguousarray(v, dtype=float)
    f = np.ascontiguousarray(f, dtype=np.int64)
    if not tol or tol <= 0 or len(f) < MIN_TRIANGLES:
        return v, f, None
    key = _key(v, f, tol)
    hit = _CACHE.get(key)
    if hit is None:
        hit = _in_process(v, f, tol) if _gui_up() else None
        if hit is None:
            hit = reduce(v, f, tol)
        _CACHE[key] = hit
        while len(_CACHE) > CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
        try:
            import FreeCAD

            i = hit[2]
            FreeCAD.Console.PrintLog("CAM2027 mesh for toolpaths: %d -> %d triangles (tolerance %.3f mm, gouge "
                                     "%.4f, excess %.4f, %d restored, %.1f s)\n" % (
                                         i["before"], i["after"], i["tol"], i["gouge"], i["excess"],
                                         i["restored"], i["seconds"]))
        except Exception:
            pass
    return hit


def toolpath_mesh(shape, tol=DEFAULT_TOL):
    """``(sommets, triangles)`` allégés pour un parcours 3 axes quand ``shape`` est la surface d'un gros maillage
    importé (ou son clone) ; None sinon (l'appelant triangule comme avant)."""
    if not tol or tol <= 0:
        return None
    from .sim import _mesh_source

    src = _mesh_source(shape)
    if src is None or len(src[1]) < MIN_TRIANGLES:
        return None
    v, f, _info = for_toolpath(src[0], src[1], tol)
    return v, f


def _worker(src, out):
    import json

    bindir = os.path.dirname(sys.executable)
    for d in (bindir, os.path.join(os.path.dirname(bindir), "lib")):
        if os.path.isdir(d):
            sys.path.insert(0, d)
            os.add_dll_directory(d)
    import numpy as np

    t = np.load(src)
    sys.path.insert(0, str(t["root"]))
    kept = dict(globals())  # FreeCAD 26 : cet import retire des globales du script (comme parallel_rotary)
    import FreeCAD  # noqa: F401
    globals().update((k, v) for k, v in kept.items() if k not in globals())
    from cam2027.project import meshlod

    v, f, info = meshlod.reduce(t["v"], t["f"], float(t["tol"]))
    part = out[:-4] + ".part.npz"
    np.savez(part, v=v, f=f, info=np.array(json.dumps(info)))
    os.replace(part, out)


if __name__ == "__main__":
    _worker(sys.argv[1], sys.argv[2])
