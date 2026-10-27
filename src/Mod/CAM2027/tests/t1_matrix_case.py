# SPDX-License-Identifier: LGPL-2.1-or-later
"""[T1] Une case de la matrice de non-régression (stratégie × pièce), lancée par ``run_matrix_t1.py`` dans son
propre ``freecad.exe -M <module> t1_matrix_case.py``.

Même script pour la version testée et la référence 0.1.6 : il n'appelle que ce qui existe dans les deux
(``Project.create`` / ``import_model`` / ``create_job``, puis ``gui.addop.create_operation``, le chemin de la
page « Ajouter une opération » : outil choisi comme le sélecteur, géométrie automatique, une opération par
fond, opérations sans parcours retirées), puis le contrôle matière.

Variables : ``T1_MOD`` (dossier du module à charger), ``T1_PART`` (chemin ou nom de pièce synthétique),
``T1_STRATEGY``, ``T1_TOOLTYPE`` (type d'outil imposé, facultatif), ``T1_OUT`` (résultat JSON).
"""

import faulthandler
import hashlib
import json
import os
import sys
import tempfile
import time
import traceback

MOD = os.environ["T1_MOD"]
if MOD not in sys.path:
    sys.path.insert(0, MOD)
OUT = os.environ["T1_OUT"]
faulthandler.enable(open(OUT + ".fault.txt", "w"), all_threads=True)
result = {"part": os.environ.get("T1_PART"), "strategy": os.environ.get("T1_STRATEGY"),
          "tooltype": os.environ.get("T1_TOOLTYPE") or None, "steps": [], "messages": []}

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

T0 = time.time()


def save():
    with open(OUT, "w", encoding="utf-8") as fp:
        json.dump(result, fp, ensure_ascii=False, indent=1)


def step(name):
    result["steps"].append([name, round(time.time() - T0, 2)])
    save()


SYNTHETIC = ("plate", "dome", "islands", "slot", "wall", "tiny")


def make_part(kind, tmp):
    """Pièces synthétiques (STEP) : plaque du pipeline, dôme, poche à îlots, rainure étroite, paroi mince
    verticale, pièce plus petite que l'outil."""
    import Part

    V = FreeCAD.Vector
    if kind not in SYNTHETIC:
        return kind
    if kind == "plate":  # poche 50 x 30 x 6, îlot rond, avant-trou débouchant
        plate = Part.makeBox(80, 60, 10)
        shape = plate.cut(Part.makeBox(50, 30, 6, V(15, 15, 4))).fuse(Part.makeCylinder(6, 6, V(40, 30, 4))) \
            .cut(Part.makeCylinder(3, 10, V(10, 10, 0)))
    elif kind == "dome":
        dome = Part.makeSphere(25.0, V(30, 20, -15)).common(Part.makeBox(60, 40, 30, V(0, 0, 5)))
        shape = Part.makeBox(60, 40, 5).fuse(dome)
    elif kind == "islands":  # poche 60 x 40 x 8 et trois îlots de hauteurs différentes
        shape = Part.makeBox(80, 60, 12).cut(Part.makeBox(60, 40, 8, V(10, 10, 4)))
        shape = shape.fuse(Part.makeCylinder(5, 8, V(25, 30, 4))).fuse(Part.makeBox(10, 10, 5, V(45, 18, 4))) \
            .fuse(Part.makeCylinder(4, 3, V(62, 40, 4)))
    elif kind == "slot":  # rainure de 4 mm, 60 de long, 5 de profondeur
        shape = Part.makeBox(80, 30, 10).cut(Part.makeBox(60, 4, 5, V(10, 13, 5)))
    elif kind == "wall":  # socle et paroi verticale de 2 mm, 20 de haut
        shape = Part.makeBox(60, 40, 3).fuse(Part.makeBox(2, 30, 20, V(29, 5, 3)))
    else:  # tiny : cylindre Ø 2 sur 3 de haut
        shape = Part.makeCylinder(1.0, 3.0)
    path = os.path.join(tmp, kind + ".step")
    shape.removeSplitter().exportStep(path)
    return path


def starter_with_bullnose():
    """Bibliothèque de démarrage + la torique 6 mm R1,5 de ``test_jour5_d3`` (la bibliothèque n'en a pas)."""
    from cam2027.tools.library import starter_library
    from cam2027.tools.model import CuttingPreset, ToolAssembly, ToolDefinition

    lib = starter_library()
    tool = lib.add_tool(ToolDefinition("6 mm bull nose R1.5 2F", "bullnose",
                                       dict(diameter=6, shank_diameter=6, overall_length=50, flute_length=15,
                                            corner_radius=1.5), flute_count=2))
    tool.add_preset(CuttingPreset("Wood roughing", usage="roughing", material="wood", spindle_rpm=18000,
                                  feed_mm_min=1800, plunge_feed_mm_min=600, axial_engagement_mm=3.0,
                                  radial_engagement_mm=2.4))
    holder = lib.assemblies_for_tool(lib.search("6 mm flat end mill")[0].id)[0].holder_id
    lib.add_assembly(ToolAssembly("T99 bull nose", tool.id, holder, stickout=35.0,
                                  output={"tool_number": 99, "manual_tool_change": True}))
    return lib


def pick_assembly(proj, kind, tooltype):
    """Outil choisi comme ``toolpicker.ToolField.set_kind`` : le type le mieux classé pour la stratégie, puis le
    numéro d'outil ; ``tooltype`` impose le type."""
    from cam2027.project.operations import tool_fits, tool_rank

    lib = proj.library
    fitting = [a for a in lib.assemblies.values() if tool_fits(kind, lib.tool(a.tool_id))
               and (tooltype is None or lib.tool(a.tool_id).tool_type == tooltype)]
    fitting.sort(key=lambda a: (tool_rank(kind, lib.tool(a.tool_id)), a.output.tool_number))
    return fitting[0] if fitting else None


def run():
    from cam2027.gui import addop, commands
    from cam2027.project.project import Project
    from cam2027.project import operations as opsmod
    from cam2027.tools.library import starter_library

    commands._warn = lambda t: result["messages"].append(["warn", str(t)])
    commands._info = lambda t: result["messages"].append(["info", str(t)])
    try:
        from cam2027.gui import opeditor

        opeditor.open_editor = lambda *a, **k: None  # pas d'éditeur : l'opération reste telle que créée
    except Exception:
        pass
    FreeCADGui.activateWorkbench("CAM2027Workbench")
    QtWidgets.QApplication.processEvents()
    kind, tooltype = result["strategy"], result["tooltype"]
    tmp = tempfile.mkdtemp(prefix="t1-mx-")
    path = make_part(result["part"], tmp)
    proj = Project.create("T1", starter_with_bullnose() if tooltype == "bullnose" else starter_library())
    proj.import_model(path)
    proj.create_job(proj.model_candidates(), stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
    step("stock")
    asm = pick_assembly(proj, kind, tooltype)
    if asm is None:
        result["outcome"] = "no-tool"
        return
    tool = proj.library.tool(asm.tool_id)
    result["tool"] = "%s Ø%g (%s)" % (tool.name, tool.geometry.diameter, tool.tool_type)
    t = time.time()
    addop.create_operation(proj, kind, "", asm.id, tool.presets[0].id, [])
    result["compute_s"] = round(time.time() - t, 2)
    step("computed")
    ops = proj.operations()
    if not ops:
        result["outcome"] = "refused" if result["messages"] else "refused-silently"
        return
    result["states"] = [proj.operation_state(o) for o in ops]
    summ, md5, rapids, cuts = [], hashlib.md5(), 0, 0
    for o in ops:
        s = opsmod.toolpath_summary(o)
        summ.append({k: s.get(k) for k in ("name", "commands", "zmin", "zmax", "length_mm")})
        for c in o.Path.Commands:
            if c.Name in ("G0", "G00"):
                rapids += 1
            elif c.Name in ("G1", "G01", "G2", "G02", "G3", "G03"):
                cuts += 1
        md5.update(o.Path.toGCode().encode())
    with open(OUT + ".gcode", "w", encoding="utf-8") as fp:  # pour comparer à la référence ligne à ligne
        fp.write("".join(o.Path.toGCode() for o in ops))
    result["ops"] = summ
    result["commands"] = sum(s["commands"] or 0 for s in summ)
    result["rapids"], result["cuts"] = rapids, cuts
    result["length_mm"] = round(sum(s["length_mm"] or 0 for s in summ), 1)
    result["md5"] = md5.hexdigest()[:12]
    if any(s == "failed" for s in result["states"]):
        result["outcome"] = "failed"
        return
    t = time.time()
    try:
        rep = proj.material_check()
        ev = rep["collisions"]["events"]
        result["check"] = {"gouge_max": round(rep["gouge_max"] or 0.0, 4), "gouge_cells": rep.get("gouge_cells"),
                           "removed_cm3": round((rep["removed_volume"] or 0.0) / 1000.0, 3),
                           "leftover_max": round(rep.get("leftover_max") or 0.0, 3),
                           "rapid_hits": rep.get("rapid_hits"),
                           "events": sorted(set(e[0] for e in ev)),
                           "rapids_in_material": sum(1 for e in ev if e[0] == "rapid"),
                           "skipped": [str(s[1]) for s in rep.get("skipped", [])],
                           "dogbone_overcut": (rep.get("dogbone_overcut") or {}).get("max")}
    except Exception as exc:
        result["check"] = {"error": "%s: %s" % (type(exc).__name__, exc)}
    result["check_s"] = round(time.time() - t, 2)
    step("material-check")
    result["outcome"] = "computed"


def main():
    try:
        run()
    except Exception:
        result["outcome"] = "exception"
        result["traceback"] = traceback.format_exc()
    result["seconds"] = round(time.time() - T0, 1)
    save()
    for name in list(FreeCAD.listDocuments()):  # sinon FreeCAD demande d'enregistrer et ne quitte pas
        try:
            FreeCAD.closeDocument(name)
        except Exception:
            pass
    QtCore.QTimer.singleShot(200, QtWidgets.QApplication.instance().quit)


QtCore.QTimer.singleShot(1000, main)
