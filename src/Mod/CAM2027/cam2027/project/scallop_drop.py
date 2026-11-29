# SPDX-License-Identifier: LGPL-2.1-or-later
"""Hauteurs de pointe OpenCamLib (``BatchDropCutter``) de la finition à crête constante, dans un processus à part.

``BatchDropCutter.setSTL`` (arbre des triangles) et ``run`` sont de longs appels C++ : la main ne revient pas à
l'interface pendant qu'ils tournent (``GuiTicker`` n'agit qu'entre deux instructions Python). Mesuré sur la figurine
de 578 258 triangles : 4 à 6 s pour l'arbre, 1 ms par point. Ici, un processus Python de FreeCAD
(``bin/python.exe``) reçoit les triangles une fois, puis chaque lot de points ; l'interface attend sa réponse en
gardant la main, « Arrêter le calcul » l'arrête aussitôt. Mêmes triangles, même fraise, même appel : mêmes
hauteurs qu'en direct.

Le même fichier sert de programme au processus :
``python.exe scallop_drop.py triangles.npy diamètre rayon longueur``, puis une ligne
``points.npy résultat.npy`` par lot sur l'entrée standard (fin : ligne vide).
"""

import os
import sys

NO_HEIGHT = -1.0e6


def ocl_module():
    try:
        import ocl
    except ImportError:
        import opencamlib as ocl
    return ocl


def stl_from(ocl, tris):
    """Surface OpenCamLib des triangles ``tris`` (tableau (n, 3, 3))."""
    stl = ocl.STLSurf()
    for a, b, c in tris.tolist():
        stl.addTriangle(ocl.Triangle(ocl.Point(*a), ocl.Point(*b), ocl.Point(*c)))
    return stl


def cutter_from(ocl, d, r, length):
    if r >= d / 2.0 - 1e-9:
        return ocl.BallCutter(d, length)
    return ocl.BullCutter(d, r, length)


def drop(ocl, stl, cutter, xy):
    """Hauteurs brutes de pointe aux points ``xy`` (tableau (n, 2)), ``NO_HEIGHT`` où rien n'est sous la fraise."""
    import numpy as np

    bdc = ocl.BatchDropCutter()
    bdc.setSTL(stl)
    bdc.setCutter(cutter)
    for x, y in xy.tolist():
        bdc.appendPoint(ocl.CLPoint(x, y, NO_HEIGHT))
    bdc.run()
    return np.array([p.z for p in bdc.getCLPoints()], dtype=float)


def main(argv):
    import numpy as np

    ocl = ocl_module()
    tris = np.load(argv[1])
    stl = stl_from(ocl, tris)
    del tris
    cutter = cutter_from(ocl, float(argv[2]), float(argv[3]), float(argv[4]))
    sys.stdin.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            break
        points, out = line.split("\t")
        z = drop(ocl, stl, cutter, np.load(points))
        part = out[:-4] + ".part.npy"
        np.save(part, z)
        os.replace(part, out)  # le fichier n'apparaît qu'entier
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
