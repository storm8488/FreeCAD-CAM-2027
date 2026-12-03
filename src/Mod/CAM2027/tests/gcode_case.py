# SPDX-License-Identifier: LGPL-2.1-or-later
"""One case of the G-code audit (``gcode_audit.py``), run headless in its own FreeCADCmd.

    FreeCADCmd.exe -M <mod> <mod>/tests/gcode_case.py      (variable CAM2027_GCODE_CASE = case JSON file)

The case JSON: ``part``, ``kind``, ``tool`` (T number in the library), ``params``, ``out`` (folder), ``library`` (a
copy of the user's library), ``machine`` (a copy of his machine profile JSON), ``parts`` (paths of the user files),
``resolution`` (material check). The operation is created the way « Ajouter une opération » does it (automatic
geometry, one operation per pocket floor height), computed, exported with the machine post (G-code written even when
the export is blocked: the blocking issues are recorded), then the Fraiz material check is run. Result:
``<out>/<id>.json`` with the context ``gcode_verify.verify`` needs, and ``<out>/<id>.nc``.
"""

import json
import math
import os
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
# code audited: CAM2027_GCODE_MOD (an installed version, final pass), else this tree
MOD = os.environ.get("CAM2027_GCODE_MOD") or os.path.dirname(HERE)
sys.path.insert(0, MOD)

import FreeCAD  # noqa: E402

V = FreeCAD.Vector
CASE = json.load(open(os.environ["CAM2027_GCODE_CASE"], encoding="utf-8"))
OUT = os.path.join(CASE["out"], CASE["id"])
result = {"case": CASE, "steps": [], "warnings": []}
T0 = time.time()


def save():
    with open(OUT + ".json", "w", encoding="utf-8") as fp:
        json.dump(result, fp, ensure_ascii=False, indent=1, default=str)


def step(name):
    result["steps"].append([name, round(time.time() - T0, 1)])
    save()


# -- parts -----------------------------------------------------------------------------------------------------------


def tray_step(tmp):
    """Tray of gui_scenarios (6 cells), the 3D file of the GUI bench."""
    import Part

    tray = Part.makeBox(90, 60, 12)
    for i in range(3):
        for j in range(2):
            tray = tray.cut(Part.makeBox(24, 22, 8, V(6 + i * 28, 6 + j * 26, 4)))
    path = os.path.join(tmp, "tray.step")
    tray.exportStep(path)
    return path


def dome_step(tmp):
    import Part

    plate = Part.makeBox(60, 40, 5)
    dome = Part.makeSphere(25.0, V(30, 20, -15)).common(Part.makeBox(60, 40, 30, V(0, 0, 5)))
    path = os.path.join(tmp, "dome.step")
    plate.fuse(dome).removeSplitter().exportStep(path)
    return path


def plate_step(tmp):
    """Plate of test_pipeline: 80 x 60 x 10, pocket, island, 6.8 mm through hole (M8 tap drill)."""
    import Part

    plate = Part.makeBox(80, 60, 10)
    pocket = Part.makeBox(50, 30, 6, V(15, 15, 4))
    island = Part.makeCylinder(6, 6, V(40, 30, 4))
    hole = Part.makeCylinder(3.4, 10, V(72.0, 8.0, 0))
    path = os.path.join(tmp, "plate.step")
    plate.cut(pocket).fuse(island).cut(hole).exportStep(path)
    return path


def sign_svg(tmp):
    """SVG of gui_scenarios (rectangle, circle, triangle)."""
    path = os.path.join(tmp, "sign.svg")
    with open(path, "w", encoding="utf-8") as fp:
        fp.write('<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" width="120mm" height="80mm" '
                 'viewBox="0 0 120 80"><rect x="10" y="10" width="60" height="30" fill="none" stroke="black"/>'
                 '<circle cx="95" cy="25" r="14" fill="none" stroke="black"/>'
                 '<path d="M 10 60 L 70 60 L 40 72 Z" fill="none" stroke="black"/></svg>')
    return path


def lying_matrix(path, length, radius):
    """Mesh lying along X, centred on the A axis, scaled to fit ``radius`` and ``length`` (test_n6_matrix4)."""
    import Mesh

    bb = Mesh.Mesh(path).BoundBox
    dims = sorted([(bb.XLength, "x"), (bb.YLength, "y"), (bb.ZLength, "z")])
    longest = dims[-1][1]
    cx, cy, cz = bb.Center.x, bb.Center.y, bb.Center.z
    if longest == "x":
        s = min(length / bb.XLength, 2.0 * radius / math.hypot(bb.YLength, bb.ZLength))
        return FreeCAD.Matrix(s, 0, 0, -s * cx, 0, s, 0, -s * cy, 0, 0, s, -s * cz, 0, 0, 0, 1)
    if longest == "y":  # (x, y, z) -> (s (y - cy), -s (x - cx), s (z - cz))
        s = min(length / bb.YLength, 2.0 * radius / math.hypot(bb.XLength, bb.ZLength))
        return FreeCAD.Matrix(0, s, 0, -s * cy, -s, 0, 0, s * cx, 0, 0, s, -s * cz, 0, 0, 0, 1)
    s = min(length / bb.ZLength, 2.0 * radius / math.hypot(bb.XLength, bb.YLength))
    return FreeCAD.Matrix(0, 0, s, -s * cz, 0, s, 0, -s * cy, -s, 0, 0, s * cx, 0, 0, 0, 1)


def setup(proj, tmp):
    """Imports the part, creates the job ; returns (models, drawings)."""
    part = CASE["part"]
    files = CASE.get("parts", {})
    if part == "sign":
        from cam2027.project import sheet as sheetmod

        proj.import_model(sign_svg(tmp))
        proj.create_sheet_job(thickness=12.0, margin=10.0)
        return [], list(sheetmod.vector_objects(proj.doc))
    if part in ("tray", "dome", "plate"):
        path = {"tray": tray_step, "dome": dome_step, "plate": plate_step}[part](tmp)
        obj = proj.import_model(path, label=part).objects[0]
        proj.create_job([obj])
        return list(proj.job.Model.Group), []
    if part in ("figurine3", "carpe3"):
        src = files["figurine" if part == "figurine3" else "carpe"]
        size = 60.0 if part == "figurine3" else 200.0
        import Mesh

        bb = Mesh.Mesh(src).BoundBox
        s = size / max(bb.XLength, bb.YLength)
        if part == "carpe3":
            s = 1.0  # the user's carp: real size
        m = FreeCAD.Matrix(s, 0, 0, -s * bb.XMin, 0, s, 0, -s * bb.YMin, 0, 0, s, -s * bb.ZMin, 0, 0, 0, 1)
        obj = proj.import_model(src, label=part, matrix=m).objects[0]
        proj.create_job([obj])
        return list(proj.job.Model.Group), []
    if part in ("figurine4", "carpe4", "cyl4", "twist4"):
        if part == "twist4":  # test_n6_matrix4: bar 40 x 16 x 12 off-centre, turned 25 deg about X, on a R6 core
            import Part

            bar = Part.makeBox(40.0, 16.0, 12.0, V(0.0, -4.0, -6.0))
            bar.rotate(V(0, 0, 0), V(1, 0, 0), 25.0)
            body = Part.makeCylinder(6.0, 40.0, V(0, 0, 0), V(1, 0, 0)).fuse(bar).removeSplitter()
            path = os.path.join(tmp, "twisted.step")
            body.exportStep(path)
            obj = proj.import_model(path, label="twisted").objects[0]
            stock = {"kind": "cylinder_x", "radius": 25.0, "length": 60.0, "x_start": -10.0, "center": (0.0, 0.0)}
        elif part == "cyl4":
            import Part

            body = Part.makeCylinder(20.0, 60.0, V(0, 0, 0), V(1, 0, 0))
            path = os.path.join(tmp, "cyl.step")
            body.exportStep(path)
            obj = proj.import_model(path, label="cylinder").objects[0]
            stock = {"kind": "cylinder_x", "radius": 22.0, "length": 70.0, "x_start": -5.0, "center": (0.0, 0.0)}
        elif part == "figurine4":
            src = files["figurine"]
            obj = proj.import_model(src, label="Figurine", matrix=lying_matrix(src, 70.0, 23.0)).objects[0]
            stock = {"kind": "cylinder_x", "radius": 25.0, "length": 100.0, "x_start": -50.0, "center": (0.0, 0.0)}
        else:  # carp, real size, stock Ø49 (the user's real round stock)
            src = files["carpe"]
            obj = proj.import_model(src, label="Carpe", matrix=lying_matrix(src, 200.0, 23.5)).objects[0]
            stock = {"kind": "cylinder_x", "radius": 24.5, "length": 220.0, "x_start": -110.0, "center": (0.0, 0.0)}
        proj.create_job([obj], stock=stock)
        drawings = []
        if CASE["kind"] in ("wrap_contour", "wrap_pocket", "wrap_engrave"):
            import Part

            r = stock["radius"]
            circ = 2.0 * math.pi * r
            x0 = stock["x_start"] + 10.0
            rect = Part.makePolygon([V(x0, 10, 0), V(x0 + 30, 10, 0), V(x0 + 30, circ * 0.6, 0), V(x0, circ * 0.6, 0),
                                     V(x0, 10, 0)])
            dr = proj.doc.addObject("Part::Feature", "Unrolled")
            dr.Shape = Part.Face(Part.Wire(rect)) if CASE["kind"] == "wrap_pocket" else rect
            proj.doc.recompute()
            drawings = [dr]
        return list(proj.job.Model.Group), drawings
    raise ValueError("unknown part %s" % part)


def hole_faces(models):
    """Cylindrical faces of the plate's through hole (threadmill, helix)."""
    out = []
    for obj in models:
        names = [("Face%d" % i) for i, f in enumerate(obj.Shape.Faces, 1)
                 if f.Surface.__class__.__name__ == "Cylinder" and f.Surface.Radius < 4.0]
        if names:
            out.append((obj, names))
    return out


def top_edges(models):
    out = []
    for obj in models:
        top = obj.Shape.BoundBox.ZMax
        names = ["Edge%d" % i for i, e in enumerate(obj.Shape.Edges, 1)
                 if abs(e.BoundBox.ZMin - top) < 1e-6 and abs(e.BoundBox.ZMax - top) < 1e-6]
        if names:
            out.append((obj, names))
    return out


# -- operation (the way « Ajouter une opération » makes it) -----------------------------------------------------------


def default_params(kind, tool, values):
    """Same as ``gui.commands.default_params`` (imported when FreeCADCmd can load the GUI module)."""
    try:
        from cam2027.gui.commands import default_params as dp

        return dp(kind, tool, values)
    except Exception as exc:  # noqa: BLE001
        result["warnings"].append("default_params from the GUI module not available: %s" % exc)
        return {}


def add_3axis(proj, kind, asm_id, preset_id, models, drawings):
    from cam2027.project import operations as opsmod
    from cam2027.gui.addop import drawing_depth_params

    lib = proj.library
    a, tool, _h = lib.resolve_assembly(asm_id)
    values = tool.preset(preset_id).resolve(tool)
    params = default_params(kind, tool, values)
    base = []
    if drawings:
        edges = lambda o: [(proj.drawing_clone(o), [])]  # noqa: E731
        faces = lambda o: [(proj.drawing_clone(o, face=True), ["Face1"])]  # noqa: E731
        closed = [d for d in drawings if d.Shape.Wires and d.Shape.Wires[0].isClosed()]
        if kind in ("pocket2d", "vcarve", "offsetpocket", "pocket", "adaptive", "millface"):
            for d in closed:
                base += faces(d)
        else:
            for d in drawings:
                base += edges(d)
        params.update(drawing_depth_params(proj, kind, base, params))
        if kind == "profile":
            params.setdefault("Side", "Outside")
    elif kind in ("threadmill", "helix") and CASE["part"] == "plate":
        base = hole_faces(models)
    elif kind in ("chamfer", "engrave") and models:
        base = top_edges(models)  # the GUI asks for edges: the top edges (outline and cell rims)
    params.update(CASE.get("params") or {})
    if not base:
        auto = opsmod.auto_geometry(kind, models)
        if auto is None:
            base = [(m, []) for m in models]
        elif auto:
            base = auto
        elif kind == "millface":
            top = max(m.Shape.BoundBox.ZMax for m in models)
            base = [(proj.job.Stock, [opsmod.stock_top_face(proj.job.Stock)])]
            params.update({"BoundaryShape": "Stock", "FinalDepth": top})
        else:
            raise RuntimeError("nothing to machine found automatically (the GUI asks to select faces)")
    parts = [(kind, base)]
    groups = opsmod.floor_groups(base) if kind in ("pocket", "pocket2d", "adaptive") else None
    if groups and len(groups) > 1:
        parts = [("%s Z%.2f" % (kind, z), g) for z, g in groups]
    ops = []
    for label, part_base in parts:
        p = dict(params)
        if (not drawings and kind in ("pocket2d", "adaptive") and opsmod.floor_groups(part_base)
                and not opsmod.floors_have_islands(part_base)):
            p.setdefault("UseOutline", True)
        op, rec = proj.add_operation(kind, label, a.id, preset_id, base=part_base, params=p)
        ops.append((op, rec))
    return ops


def add_4axis(proj, kind, asm_id, preset_id, drawings):
    from cam2027.project import rotary

    params = dict(CASE.get("params") or {})
    if kind == "wrap_engrave":
        op, rec = proj.add_wrapped_engraving("wrap_engrave", asm_id, preset_id, [(drawings[0], [])],
                                             depth=params.get("depth", -0.5), step_down=params.get("step_down", 0.5))
        return [(op, rec)]
    if kind == "rotary4_rest":
        # rest machining after a roughing with the 6 mm flat (T1): the GUI's usual chain
        rough_asm, rough_pre = tool_ids(proj, CASE.get("rough_tool", 1))
        rotary.add_operation(proj, "rotary4_rough", "rough before rest", rough_asm, rough_pre,
                             params=CASE.get("rough_params") or {"stepover": 3.0, "sample": 1.0, "step_down": 3.0})
    base = [(drawings[0], [])] if kind in ("wrap_contour", "wrap_pocket") else None
    op, rec = rotary.add_operation(proj, kind, kind, asm_id, preset_id, base=base, params=params)
    return [(op, rec)]


DECOR = ("texture", "prism", "fluting", "moulding", "inlay", "flatclear")


def add_decor(proj, kind, asm_id, preset_id, drawings):
    """Aspire-like operations on the sign drawing (rectangle, circle, triangle)."""
    from cam2027.project import decor

    rect = [d for d in drawings if len(d.Shape.Edges) == 4][0]
    circle = [d for d in drawings if len(d.Shape.Edges) == 1][0]
    if kind == "texture":
        return [decor.add_texture(proj, "texture", asm_id, preset_id, rect)]
    if kind == "prism":
        return [decor.add_prism(proj, "prism", asm_id, preset_id, circle)]
    if kind == "fluting":
        return [decor.add_fluting(proj, "fluting", asm_id, preset_id, [rect], depth=2.0)]
    if kind == "moulding":
        return [decor.add_moulding(proj, "moulding", asm_id, preset_id, rect, width=6.0, depth=4.0)]
    flat_asm, flat_pre = tool_ids(proj, 2)  # 3 mm flat for the floors
    if kind == "inlay":
        res = proj.create_inlay(circle, asm_id, preset_id, flat_asm, flat_pre, female_depth=4.0,
                                male_start_depth=1.0, male_flat_depth=3.0)
        result["inlay"] = str(res)[:300]
        return []
    # flatclear: V-carving of the rectangle then the flat-bottom clearing with the 3 mm flat
    v_op, v_rec = proj.add_operation("vcarve", "vcarve", asm_id, preset_id,
                                     base=[(proj.drawing_clone(rect, face=True), ["Face1"])],
                                     params={"FinalDepth": -3.0})
    proj.add_flat_clearing(v_op, flat_asm, flat_pre)  # (pocket, outline, corners) operations
    return [(v_op, v_rec)]


def add_special(proj, kind, asm_id, preset_id, models, drawings, tmp):
    """Indexed 3+1 engraving, probing before a contour, photo V-carving."""
    import Part

    if kind == "indexed":  # line engraved on the cylinder turned to A90 (round stock R22, part R20)
        line = proj.doc.addObject("Part::Feature", "IndexDrawing")
        line.Shape = Part.makePolygon([V(5, 0, 0), V(50, 0, 0)])
        proj.doc.recompute()
        return [proj.add_operation("engrave", "indexed", asm_id, preset_id, base=[(line, ["Edge1"])], index_deg=90.0,
                                   params={"StartDepth": 22.0, "FinalDepth": 21.0, "StepDown": 1.0})]
    if kind == "probe":
        from cam2027.project import probe

        probe.add_probe(proj, "z")
        return add_3axis(proj, "contour2027", asm_id, preset_id, models, drawings)
    if kind == "photo":
        from PySide import QtGui
        from cam2027.project import bitmap

        png = os.path.join(tmp, "photo.png")
        img = QtGui.QImage(80, 50, QtGui.QImage.Format_RGB32)
        for y in range(50):
            for x in range(80):
                v = int(255 * math.exp(-((x - 40) ** 2 + (y - 25) ** 2) / 300.0))
                img.setPixel(x, y, QtGui.qRgb(v, v, v))
        img.save(png)
        return [bitmap.add_photo_vcarve(proj, "photo", asm_id, preset_id, png, width=60.0, max_depth=1.5)]
    raise ValueError(kind)


def tool_ids(proj, number):
    lib = proj.library
    for asm in lib.assemblies.values():
        if asm.output.tool_number == number:
            tool = lib.tools[asm.tool_id]
            return asm.id, tool.presets[0].id
    raise RuntimeError("T%d not in the library" % number)


def tool_table(proj):
    """T number -> geometry and feeds of every tool controller of the job (what the program is cut with)."""
    out = {}
    lib = proj.library
    for asm in lib.assemblies.values():
        tool = lib.tools.get(asm.tool_id)
        if tool is None:
            continue
        g = tool.geometry
        entry = {"name": tool.name, "type": tool.tool_type, "diameter": g.diameter,
                 "flute_length": getattr(g, "flute_length", None)}
        out[asm.output.tool_number] = entry
    for tc in getattr(proj.job, "Tools", None).Group if getattr(proj.job, "Tools", None) else []:
        n = int(tc.ToolNumber)
        e = out.setdefault(n, {"name": tc.Label})
        e["feed"] = float(tc.HorizFeed.getValueAs("mm/min"))
        e["plunge"] = float(tc.VertFeed.getValueAs("mm/min"))
        e["rpm"] = float(tc.SpindleSpeed)
    return out


def run():
    from cam2027.project.machine import MachineProfile
    from cam2027.project.project import ExportBlocked, Project
    from cam2027.tools.library import ToolLibrary

    FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
    lib = ToolLibrary.load(CASE["library"])
    mdict = json.load(open(CASE["machine"], encoding="utf-8"))
    mdict.update(CASE["params"].pop("_machine", None) or {})  # variant of the profile (G94 rotary feed...)
    machine = MachineProfile.from_dict(mdict)
    proj = Project.create("Audit " + CASE["id"], lib, machine)
    tmp = tempfile.mkdtemp(prefix="fraiz-gcode-")
    models, drawings = setup(proj, tmp)
    step("setup")
    asm_id, preset_id = tool_ids(proj, CASE["tool"])
    kind = CASE["kind"]
    if kind in DECOR:
        ops = add_decor(proj, kind, asm_id, preset_id, drawings)
    elif kind in ("indexed", "probe", "photo"):
        ops = add_special(proj, kind, asm_id, preset_id, models, drawings, tmp)
    elif kind.startswith("rotary") or kind.startswith("wrap"):
        ops = add_4axis(proj, kind, asm_id, preset_id, drawings)
    else:
        ops = add_3axis(proj, kind, asm_id, preset_id, models, drawings)
    step("added")
    proj.compute(skip_failed=True)
    step("computed")
    result["states"] = {o.Label: proj.operation_state(o) for o in proj.operations()}
    result["op_warnings"] = [[o.Label, [str(w) for w in (r or {}).get("warnings", [])]] for o, r in ops]
    from cam2027.project.operations import toolpath_summary

    result["summary"] = {o.Label: {k: v for k, v in toolpath_summary(o).items()
                                   if k in ("commands", "zmin", "zmax", "length_mm")} for o in proj.operations()}
    if all(s == "failed" for s in result["states"].values()):
        result["outcome"] = "failed"
        return proj
    gcode = OUT + ".nc"
    try:
        exp = proj.export_gcode(gcode, write_sheet=False)
        result["export_issues"] = [[lvl, str(m)] for lvl, m in exp["issues"]]
        result["blocked"] = False
        text = exp["gcode"]
    except ExportBlocked as exc:
        result["blocked"] = True
        result["export_issues"] = [[lvl, str(m)] for lvl, m in exc.issues]
        text = "\n".join(g for _n, g in exc.sections)
        with open(gcode, "w", encoding="utf-8", newline="\n") as fp:
            fp.write(text)
    result["gcode"] = gcode
    if not os.path.isfile(gcode):  # several files (one per tool): the first one's text was written apart
        with open(gcode, "w", encoding="utf-8", newline="\n") as fp:
            fp.write(text)
    step("exported")
    sb = proj.stock_bounds()
    stock = dict(sb)
    radius = getattr(proj.job.Stock, "Radius", None)
    if radius is not None:
        stock["radius"] = float(radius.Value if hasattr(radius, "Value") else radius)
    result["context"] = {"machine": machine.to_dict(), "tools": tool_table(proj), "stock": stock,
                         "rotary": kind.startswith("rotary") or kind.startswith("wrap")}
    save()
    try:
        rep = proj.material_check(resolution=CASE.get("resolution"))
        events = {}
        for e in rep.get("collisions", {}).get("events", []):
            events[e[0]] = events.get(e[0], 0) + 1
        result["context"]["check"] = {
            "gouge_max": rep.get("gouge_max"), "gouge_at": rep.get("gouge_at"), "tolerance": rep.get("tolerance"),
            "rapid_hits": rep.get("rapid_hits"), "rapid_hit_at": rep.get("rapid_hit_at"), "events": events,
            "rotary": bool(rep.get("rotary")), "simulated": rep.get("simulated"),
            "skipped": [[a, str(b)] for a, b in rep.get("skipped", [])], "resolution": rep.get("resolution"),
            "collisions": {k: v for k, v in rep.get("collisions", {}).items() if isinstance(v, str)}}
    except Exception as exc:  # noqa: BLE001
        result["context"]["check"] = {"error": "%s: %s" % (type(exc).__name__, exc)}
    step("checked")
    result["outcome"] = "exported"
    return proj


def main():
    proj = None
    try:
        proj = run()
    except Exception as exc:  # noqa: BLE001
        result["outcome"] = "exception"
        result["error"] = "%s: %s" % (type(exc).__name__, exc)
        result["traceback"] = traceback.format_exc()
    result["seconds"] = round(time.time() - T0, 1)
    save()
    try:
        if proj is not None:
            proj.close()
    except Exception:
        pass


main()
