# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios d'interface du flux N1 (nuit 4 : parcours sûrs), appelés par ``gui_scenarios.py``.

- ``n1-stacked-profile`` : pièce de deux corps empilés (STEP de deux solides : socle et plaque posée dessus ;
  l'import par l'interface les réunit), brut, « Ajouter une opération » -> Contour (moteur FreeCAD) sans sélection, calcul, contrôle matière :
  aucune entaille, aucune position de fraise dans le socle (FreeCAD contournait chaque corps seul jusqu'au fond).
- ``n1-heater-profile`` : la même chose sur une copie du chauffage Vz330 de l'utilisateur
  (``C:\\Users\\<user>\\Downloads\\Vz330 Concept Chamber Heater v1.step``), s'il est présent : 30,8 mm d'entaille
  avant le correctif.
"""

import os
import re
import shutil

import FreeCAD
import FreeCADGui

HEATER = os.path.join(os.path.expanduser("~"), "Downloads", "Vz330 Concept Chamber Heater v1.step")


def _stacked_step(tmp):
    import Part

    V = FreeCAD.Vector
    path = os.path.join(tmp, "n1-stacked.step")
    Part.makeCompound([Part.makeBox(60, 60, 10), Part.makeBox(40, 40, 5, V(10, 10, 10))]).exportStep(path)
    return path


def _centres_inside(op, solids):
    import Part

    pos, bad = FreeCAD.Vector(), []
    for c in op.Path.Commands:
        p = c.Parameters
        pos = FreeCAD.Vector(p.get("X", pos.x), p.get("Y", pos.y), p.get("Z", pos.z))
        if c.Name in ("G1", "G2", "G3"):
            for s in solids:
                if s.isInside(pos, 0.01, False) and Part.Vertex(pos).distToShape(s.Shells[0])[0] > 0.5:
                    bad.append(tuple(round(v, 2) for v in pos))
    return bad


def _deepest_inside(op, solids):
    """Plus grande distance (mm) d'une position de fraise en coupe à l'intérieur d'un corps à sa surface."""
    import Part

    pos, deepest = FreeCAD.Vector(), 0.0
    for c in op.Path.Commands:
        p = c.Parameters
        pos = FreeCAD.Vector(p.get("X", pos.x), p.get("Y", pos.y), p.get("Z", pos.z))
        if c.Name in ("G1", "G2", "G3"):
            for s in solids:
                if s.isInside(pos, 0.01, False):
                    deepest = max(deepest, Part.Vertex(pos).distToShape(s.Shells[0])[0])
    return deepest


def scenario_through_check(G, scenario, path, tmp):
    """Contrôle matière de l'interface face à une vraie entaille : contour FreeCAD d'origine (sans le correctif
    N1) sur les corps empilés, la fraise descend dans le socle (10,9 mm sur le chauffage) ; l'entaille affichée
    doit être au moins cette pénétration (0,93 mm affiché dans l'interface en 0.1.6, 30,8 mm sous FreeCADCmd)."""
    from tests.test_nuit4_n1 import original_profile

    with original_profile():
        proj = G.new_project(scenario, "N1 " + os.path.splitext(os.path.basename(path))[0][:20])
        if proj is None:
            return
        # corps gardés séparés comme en 0.1.6 (l'import de l'interface les réunit désormais : le contour d'origine
        # ne descendrait plus dans le socle) ; brut à marges comme le test console
        proj.import_model(path)
        proj.create_job(proj.model_candidates(), stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        G.pump(0.3)
        proj = G.project()
        if proj is None or not proj.has_job:
            G.problem(scenario, "no job on %s" % os.path.basename(path))
            return
        solids = [s for m in proj.job.Model.Group if getattr(m, "Shape", None) is not None for s in m.Shape.Solids]
        FreeCADGui.Selection.clearSelection()
        G.driver.handlers[G.tr("Add operation")] = lambda dlg: (G.combo_select(G.find_combo_with(dlg, "profile"), "profile"), True)[1]
        G.run_command(scenario, "CAM2027_AddOperation")
        G.accept_open_editors(scenario)
        proj = G.project()
        ops = [o for o in proj.operations() if (proj.registry.get(proj.base_operation(o).Name) or {}).get("kind") == "profile"]
        if not ops:
            G.problem(scenario, "Add operation (profile, whole part) created no operation")
            return
        G.run_command(scenario, "CAM2027_Compute")
        op = proj.base_operation(ops[0])
        deepest = _deepest_inside(op, solids)
        seen = []
        G.driver.handlers[G.tr("Verification")] = lambda page: (seen.append(page), True)[1]
        G.run_command(scenario, "CAM2027_MaterialCheck")
        proj = G.project()
    # ce que la page Vérification affiche (ligne « Entailles sur la pièce » : « … {d} mm … »)
    rows = [r for p in seen for r in p.rows if r[0] == G.tr("Gouges on the part")]
    nums = re.findall(r"(\d+(?:[.,]\d+)?)\s*mm", rows[0][2]) if rows else []
    shown = float(nums[0].replace(",", ".")) if nums and rows[0][1] == "danger" else 0.0
    G.log("  N1 through check: %d solid(s), cutter %.2f mm inside the part, page shows %s (%s), stored gouge %s" % (
        len(solids), deepest, rows[0][2] if rows else None, shown, (proj.last_check() or {}).get("gouge_max")))
    if not rows:
        G.problem(scenario, "material check showed no verification page")
    elif deepest < 1.0:
        G.problem(scenario, "FreeCAD's original profile no longer cuts into the lower body (%.2f mm): nothing to check" % deepest)
    elif shown < deepest - 0.05:
        G.problem(scenario, "material check shows a gouge of %.2f mm, the cutter is %.2f mm inside the part" % (shown, deepest))
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenario_profile(G, scenario, path, tmp):
    proj = G.new_project(scenario, "N1 " + os.path.splitext(os.path.basename(path))[0][:20])
    if proj is None:
        return
    G.driver.open_files.append(path)
    G.run_command(scenario, "CAM2027_ImportModel")
    G.run_command(scenario, "CAM2027_StockFixture")
    proj = G.project()
    if proj is None or not proj.has_job:
        G.problem(scenario, "no job on %s" % os.path.basename(path))
        return
    bodies = [m for m in proj.job.Model.Group if getattr(m, "Shape", None) is not None and m.Shape.Solids]
    solids = [s for m in bodies for s in m.Shape.Solids]
    # l'import par l'interface réunit les corps empilés (« Dimensions du brut », import dans le brut) ; le
    # contour doit être sûr dans les deux cas
    G.log("  N1 %d body(ies), %d solid(s)" % (len(bodies), len(solids)))
    if not solids:
        G.problem(scenario, "no solid in the part")
        return
    FreeCADGui.Selection.clearSelection()
    G.driver.handlers[G.tr("Add operation")] = lambda dlg: (G.combo_select(G.find_combo_with(dlg, "profile"), "profile"), True)[1]
    G.run_command(scenario, "CAM2027_AddOperation")
    G.accept_open_editors(scenario)
    proj = G.project()
    ops = [o for o in proj.operations() if (proj.registry.get(proj.base_operation(o).Name) or {}).get("kind") == "profile"]
    if not ops:
        G.problem(scenario, "Add operation (profile, whole part) created no operation")
        return
    G.run_command(scenario, "CAM2027_Compute")
    op = proj.base_operation(ops[0])
    if proj.operation_state(op) != "computed" or len(op.Path.Commands) < 5:
        G.problem(scenario, "profile not computed: state %s, %d commands" % (proj.operation_state(op), len(op.Path.Commands)))
        return
    inside = _centres_inside(op, solids)
    if inside:
        G.problem(scenario, "%d tool positions inside a body, e.g. %s" % (len(inside), inside[:3]))
    seen = []
    G.driver.handlers[G.tr("Verification")] = lambda dlg: (seen.append((dlg.status, dlg.rows)), True)[1]
    G.run_command(scenario, "CAM2027_MaterialCheck")
    rep = proj.material_check()
    G.log("  N1 %s: %d commands, gouge %s (%s cells), removed %.1f cm3, panel %s" % (
        op.Label, len(op.Path.Commands), rep["gouge_max"], rep.get("gouge_cells"), rep["removed_volume"] / 1000.0,
        seen[0][0] if seen else None))
    if (rep["gouge_max"] or 0.0) > 0.05:
        G.problem(scenario, "profile gouges the part: %.3f mm at %s" % (rep["gouge_max"], rep["gouge_at"]))
    # seules les lignes d'entaille et de rapides comptent ici : le porte-outil d'une fraise de 6 mm contre une pièce
    # de 47 mm (chauffage) est une vraie collision, signalée aussi en 0.1.6 (T1), hors du sujet de ce scénario
    bad = [r for r in (seen[0][1] if seen else []) if r[1] == "danger" and r[0] in (G.tr("Gouges"), G.tr("Rapid moves"), G.tr("Gouges on the part"))]
    if bad:
        G.problem(scenario, "verification panel: %s" % bad)
    if not seen:
        G.problem(scenario, "material check showed no verification panel")
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenarios(g, files, tmp):
    """(nom, fonction) des scénarios N1."""
    import types

    G = types.SimpleNamespace(**g)
    out = [("n1-stacked-profile", lambda: scenario_profile(G, "n1-stacked-profile", _stacked_step(tmp), tmp))]
    if os.path.isfile(HEATER):
        def heater():
            copy = os.path.join(tmp, "n1-heater.step")
            shutil.copyfile(HEATER, copy)  # jamais le fichier de l'utilisateur lui-même
            return copy
        out.append(("n1-heater-profile", lambda: scenario_profile(G, "n1-heater-profile", heater(), tmp)))
        out.append(("n1-heater-through-check", lambda: scenario_through_check(G, "n1-heater-through-check", heater(), tmp)))
    return tuple(out)
