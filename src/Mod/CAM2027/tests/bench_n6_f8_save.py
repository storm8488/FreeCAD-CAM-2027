# SPDX-License-Identifier: LGPL-2.1-or-later
"""[F8] Taille et durée d'enregistrement d'un projet sur un gros maillage (carpe koï, 1,15 M triangles).

    set F8_STL=<fichier.stl> & set F8_OUT=<dossier de sortie>
    FreeCADCmd.exe -M <...>/src/Mod/CAM2027 <...>/tests/bench_n6_f8_save.py

Importe le maillage (surface 3D), crée un job, enregistre (préférences par défaut puis comme la copie de secours :
BREP binaire, compression 1), rouvre et contrôle la surface. Affiche une ligne ``F8 BENCH`` par mesure.
"""

import os
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
if MOD not in sys.path:
    sys.path.insert(0, MOD)

from tests import no_throttle  # noqa: E402

no_throttle.disable()

import FreeCAD  # noqa: E402

FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")


def say(what, **kw):
    print("F8 BENCH %s %s" % (what, " ".join("%s=%s" % kv for kv in sorted(kw.items()))), flush=True)


def biggest(path, n=4):
    infos = sorted(zipfile.ZipFile(path).infolist(), key=lambda i: -i.file_size)[:n]
    return ";".join("%s:%.1fMB" % (i.filename, i.file_size / 1e6) for i in infos)


def main(stl, out):
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    os.makedirs(out, exist_ok=True)
    t = time.time()
    proj = Project.create("F8Bench", starter_library())
    res = proj.import_model(stl, label="Carpe")
    surface = res.objects[0]
    say("import", kind=res.kind, s="%.1f" % (time.time() - t), faces=surface.Shape.countElement("Face"))
    bb = surface.Shape.BoundBox
    m = 5.0
    proj.create_job([surface], stock={"kind": "box", "length": bb.XLength + 2 * m, "width": bb.YLength + 2 * m,
                                      "height": bb.ZLength + 2 * m,
                                      "origin": [bb.XMin - m, bb.YMin - m, bb.ZMin - m]})
    faces, area = surface.Shape.countElement("Face"), surface.Shape.Area
    path = os.path.join(out, "f8-default.FCStd")
    t = time.time()
    proj.save(path)
    say("save_default", s="%.1f" % (time.time() - t), mb="%.1f" % (os.path.getsize(path) / 1e6), top=biggest(path))
    grp = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Document")
    binary, level = grp.GetBool("SaveBinaryBrep", False), grp.GetInt("CompressionLevel", 3)
    grp.SetBool("SaveBinaryBrep", True)
    grp.SetInt("CompressionLevel", 1)
    try:
        fast = os.path.join(out, "f8-fast.FCStd")
        t = time.time()
        proj.doc.saveCopy(fast)
        say("save_fast_copy", s="%.1f" % (time.time() - t), mb="%.1f" % (os.path.getsize(fast) / 1e6),
            top=biggest(fast))
    finally:
        grp.SetBool("SaveBinaryBrep", binary)
        grp.SetInt("CompressionLevel", level)
    sname = surface.Name
    proj.close()
    t = time.time()
    again = Project.open(path)
    surf = again.doc.getObject(sname)
    say("reopen", s="%.1f" % (time.time() - t), faces=surf.Shape.countElement("Face"),
        same_faces=surf.Shape.countElement("Face") == faces, area_diff="%.3g" % abs(surf.Shape.Area - area),
        clone_faces=again.surface_models()[0].Shape.countElement("Face"))
    again.close()
    old = os.environ.get("F8_OLD")  # projet enregistré avant le correctif (faces dans le fichier) : réouverture
    if old and os.path.isfile(old):
        t = time.time()
        before = Project.open(old)
        say("reopen_old_file", s="%.1f" % (time.time() - t), mb="%.1f" % (os.path.getsize(old) / 1e6))
        before.close()


if not getattr(FreeCAD, "_f8_bench_done", False):  # FreeCADCmd peut exécuter le fichier deux fois
    FreeCAD._f8_bench_done = True
    main(os.environ["F8_STL"], os.environ["F8_OUT"])
