# SPDX-License-Identifier: LGPL-2.1-or-later
"""Programme des tests ``test_gpu_fp32`` (lancé à part, comme le processus GPU) : chaque cas d'un fichier pickle
(pièce, lignes, fraise, corps) calculé par le noyau double et par le noyau « float32 + double » ; une ligne JSON
par cas (résultats identiques au bit près, mêmes NaN, écart, compteurs du noyau mixte).

``python -I gpu_fp32_compare.py <site pyopencl> <dossier du module> <cas.pkl> [broken]`` (``broken`` : source du
noyau mixte cassée, pour tester le repli sur le noyau double)."""

import json
import os
import pickle
import sys


def main():
    site, mod, path = sys.argv[1:4]
    sys.path.insert(0, site)
    sys.path.insert(0, mod)
    import numpy as np

    from cam2027.gpu import drop

    os.environ["CAM2027_GPU_FP32"] = "0"
    e64 = drop.Engine()
    os.environ["CAM2027_GPU_FP32"] = "ball,cyl,ballcone,bull"  # toutes celles du noyau mixte (torique écartée)
    if len(sys.argv) > 4 and sys.argv[4] == "broken":
        k32 = drop._kernels32()
        k32.MIXED = k32.MIXED.replace("void drop_mix(", "void drop_mix(syntax error ")
        drop._kernels32 = lambda: k32
    e32 = drop.Engine()
    print(json.dumps({"engine": True, "mixed": e32.mixed is not None, "error": e32.mixed_error,
                      "off": e64.mixed is None}), flush=True)
    e32.self_test()
    if e32.mixed is not None:
        e32.mixed.read_stats()  # compteurs remis à zéro : auto-test non compté
    with open(path, "rb") as fh:
        cases = pickle.load(fh)
    for i, c in enumerate(cases):
        v, f = np.asarray(c["v"], dtype=float), np.asarray(c["f"], dtype=np.int64)
        res = []
        for e in (e64, e32):
            e.set_model(("case", i), v[:, 0].copy(), v[:, 1].copy(), v[:, 2].copy(), f)
            zs = e.heights([(float(t), np.asarray(xs, dtype=float), float(dy)) for t, xs, dy in c["jobs"]], c["R"],
                           c.get("bodies") or (), None, None, c["kind"], c.get("params") or ())
            res.append(np.concatenate(zs))
        a, b = res
        nan_same = bool(np.array_equal(np.isnan(a), np.isnan(b)))
        ok = ~np.isnan(a) & ~np.isnan(b)
        stats = e32.mixed.read_stats() if e32.mixed is not None else (0, 0, 0)
        print(json.dumps({"name": c["name"], "identical": nan_same and bool(np.array_equal(a[ok], b[ok])),
                          "nan_same": nan_same, "maxdiff": float(np.abs(a[ok] - b[ok]).max()) if ok.any() else 0.0,
                          "points": int(len(a)), "finite": int(ok.sum()), "stats": list(stats)}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
