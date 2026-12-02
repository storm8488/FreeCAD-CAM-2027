# SPDX-License-Identifier: LGPL-2.1-or-later
"""[FZ4] Durée de « Enregistrer sous » d'un projet 4 axes sur la carpe (Astra C023 : 6,4 s figées).

    set FZ4_STL=<fichier.stl> & set FZ4_OUT=<dossier de sortie>
    FreeCADCmd.exe -M <...>/src/Mod/CAM2027 <...>/tests/bench_n6_fz4_save.py

Brut rond Ø50 × 200 sur l'axe A, carpe importée, ébauche 4 axes à la boule de 6 mm, contrôle matière, puis
enregistrement : durée et plus gros fichiers du projet. ``FZ4_SAMPLE`` / ``FZ4_STEPOVER`` : réglages de l'ébauche
(plus gros = plus rapide). Une ligne ``FZ4 BENCH`` par mesure."""

import json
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
    print("FZ4 BENCH %s %s" % (what, " ".join("%s=%s" % kv for kv in sorted(kw.items()))), flush=True)


def biggest(path, n=6):
    infos = sorted(zipfile.ZipFile(path).infolist(), key=lambda i: -i.file_size)[:n]
    return ";".join("%s:%.1fMB" % (i.filename, i.file_size / 1e6) for i in infos)


def build(stl):
    from cam2027.project import rotary
    from cam2027.project.project import Project
    from tests.test_nuit5_c4 import rotary_machine
    from cam2027.tools.library import starter_library

    lib = starter_library()
    import Mesh

    mesh = Mesh.Mesh(stl)  # couchée le long de X (axe A), comme dans Fraiz
    if mesh.BoundBox.ZLength > mesh.BoundBox.XLength:
        mesh.rotate(0.0, 1.5707963267948966, 0.0)
        stl = os.path.join(os.environ["FZ4_OUT"], "carpe-x.stl")
        mesh.write(stl)
    del mesh
    t = time.time()
    proj = Project.create("FZ4Bench", lib, rotary_machine())
    surface = proj.import_model(stl, label="Carpe").objects[0]
    bb = surface.Shape.BoundBox
    say("import", s="%.1f" % (time.time() - t), bb="%.0fx%.0fx%.0f" % (bb.XLength, bb.YLength, bb.ZLength))
    pl = surface.Placement  # carpe centrée sur l'axe X, au début du brut
    pl.Base = pl.Base + FreeCAD.Vector(5.0 - bb.XMin, -bb.Center.y, -bb.Center.z)
    surface.Placement = pl
    proj.doc.recompute()
    proj.create_job([surface], stock={"kind": "cylinder_x", "radius": 25.0, "length": 200.0, "x_start": 0.0,
                                      "center": (0.0, 0.0)})
    tool = lib.search("6 mm ball end mill")[0]
    asm, preset = lib.assemblies_for_tool(tool.id)[0].id, tool.presets[0].id
    t = time.time()
    op, _rec = rotary.add_operation(proj, "rotary4_rough", "Ebauche 4 axes", asm, preset,
                                    params={"stepover": float(os.environ.get("FZ4_STEPOVER", "3.0")),
                                            "sample": float(os.environ.get("FZ4_SAMPLE", "1.0")),
                                            "step_down": 3.0})
    say("rough", s="%.1f" % (time.time() - t), commands=len(op.Path.Commands))
    t = time.time()
    try:
        proj.material_check()
        say("check", s="%.1f" % (time.time() - t), json_kb="%.0f" % (len(getattr(proj.info, "MaterialCheck", "")) / 1e3))
    except Exception as exc:  # noqa: BLE001 - le banc mesure quand même l'enregistrement
        say("check_failed", err=repr(exc)[:200])
    return proj, op


def main(stl, out):
    os.makedirs(out, exist_ok=True)
    proj, op = build(stl)
    sizes = {}
    for obj in proj.doc.Objects:
        for prop in obj.PropertiesList:
            try:
                if "Transient" in obj.getPropertyStatus(prop):
                    continue
                v = getattr(obj, prop)
                n = len(v.toGCode()) if prop == "Path" and hasattr(v, "toGCode") else (
                    len(v) if isinstance(v, (str, list, tuple)) else 0)
            except Exception:  # noqa: BLE001
                continue
            if n > 200000:
                sizes["%s.%s" % (obj.Name, prop)] = n
    say("big_props", props=json.dumps(sizes).replace(" ", ""))
    for i in range(2):
        path = os.path.join(out, "fz4-%d.FCStd" % i)
        t = time.time()
        proj.save(path)
        say("save_as", s="%.2f" % (time.time() - t), mb="%.1f" % (os.path.getsize(path) / 1e6), top=biggest(path))
    t = time.time()
    proj.doc.saveCopy(os.path.join(out, "fz4-copy.FCStd"))
    say("save_copy", s="%.2f" % (time.time() - t))
    return proj


if not getattr(FreeCAD, "_fz4_bench_done", False):  # FreeCADCmd peut exécuter le fichier deux fois
    FreeCAD._fz4_bench_done = True
    main(os.environ["FZ4_STL"], os.environ["FZ4_OUT"])
