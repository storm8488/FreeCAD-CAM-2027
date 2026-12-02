# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios « finition 3D rotative » sur la figurine de l'utilisateur (copie), brut rond R 25 x 100, comme lui :

- ``fc-tapered`` : la bibliothèque de l'utilisateur (copie, sinon la fraise conique R0,5 - 5,4° - Ø6,35 ajoutée),
  « Usinage rotatif » > « Finition 3D rotative » avec cette fraise, simulation jusqu'à la fin, contrôle matière ;
- ``fc-ball6`` : la même chose avec la fraise boule de 6 mm ;
- ``fc-4axes-tapered`` : « Ébauche 4 axes » (fraise plate de 6 mm) puis « Finition 4 axes » avec la fraise conique.

Captures dans ``FC_SHOTS`` si défini.
"""

import os
import shutil
import time
import traceback

import FreeCAD

SHOTS = os.environ.get("FC_SHOTS")
USER_LIBRARY = os.path.join(os.environ.get("APPDATA", ""), "Fraiz", "v1-1", "CAM2027", "library.cam2027tools")
TAPERED = "Conique R0,5"
#: la fraise demandée (session du 30/11) si la bibliothèque de l'utilisateur est absente
GEOM = dict(diameter=1.0, corner_radius=0.5, taper_half_angle_deg=5.4, shank_diameter=6.35, overall_length=76.2,
            flute_length=28.8)
G = None


def _user_library():
    """La bibliothèque de l'utilisateur copiée à l'emplacement par défaut de cette session (jamais modifiée)."""
    from cam2027.tools.library import default_library_path

    dest = default_library_path()
    if os.path.isfile(USER_LIBRARY) and not os.path.isfile(dest):
        shutil.copyfile(USER_LIBRARY, dest)
    return dest


def _ensure_tapered(proj):
    lib = proj.library
    found = [t for t in lib.tools.values() if t.name.startswith(TAPERED)]
    if found:
        return found[0]
    from cam2027.tools.model import ToolDefinition

    G.log("  FC: user library without the tapered ball, added")
    tool = lib.add_tool(ToolDefinition(TAPERED + " - 5,4 - 6,35", "taperedball", dict(GEOM), flute_count=2))
    lib.ensure_usable(tool.id)
    return tool


def scenario(scenario, tmp, tool_name, kind="rotary3d", length=100.0):
    import numpy as np

    from cam2027.gui import shell
    from tests import gui_scenarios_rs as rs
    from tests import gui_scenarios_v4 as v4

    rs.G = v4.G = G
    rs.SHOTS = v4.SHOTS = SHOTS
    _user_library()
    real = __import__("tests.gui_scenarios_c4", fromlist=["*"])._machine_with_a
    from tests import gui_scenarios_n5f5 as f5
    from tests import gui_scenarios_n6r as n6r

    n6r.G = f5.G = G
    try:
        __import__("tests.gui_scenarios_c4", fromlist=["*"])._machine_with_a = lambda h: (real(h), v4._wrap400(h))
        proj = n6r._figurine_round(scenario, tmp, radius=25.0, length=length, fit=True)
    finally:
        __import__("tests.gui_scenarios_c4", fromlist=["*"])._machine_with_a = real
    if proj is None:
        return
    tapered = _ensure_tapered(proj)
    G.log("  FC %s: library %d tools, tapered %s %s" % (scenario, len(proj.library.tools), tapered.name,
                                                       tapered.geometry.to_dict() if hasattr(tapered.geometry, "to_dict")
                                                       else vars(tapered.geometry)))

    def fill(dlg, seen):
        seen["fits"] = dlg._tool_fits(tapered)
        seen["tool"] = dlg.asm.tool().name if dlg.asm.tool() else None
        if kind == "rotary3d" and os.environ.get("FC_STEP_DOWN"):  # « Passe radiale d'ébauche »
            dlg.step_down.setValue(float(os.environ["FC_STEP_DOWN"]))
        if kind == "rotary3d" and os.environ.get("FC_SPIRAL"):  # « Motif » : hélice
            dlg.spiral.setCurrentIndex(dlg.spiral.findData(True))
        if os.environ.get("FC_STEPOVER"):  # pas et échantillon plus grossiers (calcul plus court)
            if hasattr(dlg, "manual_stepover"):  # pas saisi : « Pas manuel » coché (sinon pas tiré de la crête)
                dlg.manual_stepover.setChecked(True)
            dlg.stepover.setValue(float(os.environ["FC_STEPOVER"]))
            dlg.sample.setValue(float(os.environ["FC_SAMPLE"]))

    name = tapered.name if tool_name == TAPERED else tool_name
    if os.environ.get("FC_DUMP"):  # mouvements et zones du contrôle du mandrin qui refuse, pour l'analyse
        import numpy as np
        from cam2027.project import rotary

        check = rotary.check_keepout

        def dump(moves, zones, *a, **k):
            try:
                return check(moves, zones, *a, **k)
            except Exception:
                np.save(os.environ["FC_DUMP"], np.array([tuple(m[1:4]) + ((m[4] if len(m) > 4 else 0.0),)
                                                         for m in moves], dtype=float))
                G.log("  FC %s: keep-out refusal dumped, zones %s, args %s" % (scenario, zones, a))
                raise

        rotary.check_keepout = dump
    if kind == "rotary4_finish":  # « Finition 4 axes » part d'une « Ébauche 4 axes » (fraise plate de 6 mm)
        rough, _s = v4._rotary(scenario, proj, "rotary4_rough", "6 mm flat end mill", lambda dlg, seen: None)
        if rough is None:
            return
    op, seen = v4._rotary(scenario, proj, kind, name, fill)
    G.log("  FC %s: dialog accepts the tapered ball %s, tool %s" % (scenario, seen.get("fits"), seen.get("tool")))
    if not seen.get("fits"):
        G.problem(scenario, "%s dialog refuses the tapered ball" % kind)
    if op is None:
        return
    rec = proj.registry[op.Name]
    used = proj.library.tool(proj.library.assembly(rec["assembly_id"]).tool_id)
    G.log("  FC %s: operation tool %s (%s)" % (scenario, used.name, used.tool_type))
    if not used.name.startswith(name):
        G.problem(scenario, "operation uses %s instead of %s" % (used.name, name))

    page = rs._open(scenario, proj, "CAM2027_Simulate")
    if page is None:
        return
    rs._shot("fc-%s-sim-open" % scenario)
    t0 = time.time()
    page.end_button.click()
    while page.player.done < page.player.count and time.time() - t0 < 3600:
        rs._loop(0.2)
    G.log("  FC %s: go to the end %.1f s (%d / %d)" % (scenario, time.time() - t0, page.player.done,
                                                     page.player.count))
    rs._shot("fc-%s-sim-end" % scenario)
    got = page.player.stock

    from cam2027.project import sim_rotary

    reports, check = [], sim_rotary.material_check

    def capture(project, *a, **k):
        rep = check(project, *a, **k)
        reports.append((rep, project.last_rotary))
        return rep

    seen_check = []
    G.driver.handlers[G.tr("Verification")] = lambda dlg: (seen_check.append((dlg.status, dlg.rows)), True)[1]
    sim_rotary.material_check = capture
    t0 = time.time()
    try:
        G.run_command(scenario, "CAM2027_MaterialCheck")
    finally:
        sim_rotary.material_check = check
    if not reports:
        G.problem(scenario, "material check did not run")
        return
    rep, ref = reports[-1]
    same = page.player.done == page.player.count and np.array_equal(ref.r, got.r) and np.array_equal(ref.deep, got.deep)
    G.log("  FC %s: material check %.1f s, status %s, gouge max %.3f mm (%d cells) at %s, rapids %d, same map %s" % (
        scenario, time.time() - t0, seen_check[0][0] if seen_check else None, rep["gouge_max"], rep["gouge_cells"],
        rep.get("gouge_at"), rep["rapid_hits"], same))
    if seen_check:
        G.log("  FC %s: verification rows %s" % (scenario, [(c, s, r) for c, s, r, _p in seen_check[0][1]]))
    if rep["gouge_cells"]:
        G.problem(scenario, "material check: %d gouged cells (max %.3f mm at %s)" % (
            rep["gouge_cells"], rep["gouge_max"], rep.get("gouge_at")))
    if rep["rapid_hits"]:
        G.problem(scenario, "material check: %d rapids in the material" % rep["rapid_hits"])
    if not same:
        G.problem(scenario, "simulation end differs from the material check")
    shell.inspector().close_page()
    G.pump(0.3)
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenario_jaws_refused(scenario, tmp):
    """Figurine ajustée au brut R25 x 100, collée aux mors du K12-100 (2,2 mm) : la finition 3D rotative à la boule
    de 6 mm est refusée (vraie collision, décision de l'utilisateur du 01/12), avec le mors et l'endroit."""
    from tests import gui_scenarios_v4 as v4
    from tests import gui_scenarios_n5f5 as f5
    from tests import gui_scenarios_n6r as n6r

    v4.G = n6r.G = f5.G = G
    _user_library()
    real = __import__("tests.gui_scenarios_c4", fromlist=["*"])._machine_with_a
    try:
        __import__("tests.gui_scenarios_c4", fromlist=["*"])._machine_with_a = lambda h: (real(h), v4._wrap400(h))
        proj = n6r._figurine_round(scenario, tmp, radius=25.0, length=100.0, fit=True)
    finally:
        __import__("tests.gui_scenarios_c4", fromlist=["*"])._machine_with_a = real
    if proj is None:
        return
    tool = proj.library.search("6 mm ball end mill")[0]
    asm = proj.library.assemblies_for_tool(tool.id)[0].id

    def fill(dlg):
        G.combo_select(G.find_combo_with(dlg, "rotary3d"), "rotary3d")
        dlg.asm.user_chose = True
        dlg.asm.set_assembly(asm)
        dlg._fill_presets()
        if os.environ.get("FC_STEPOVER"):
            dlg.manual_stepover.setChecked(True)
            dlg.stepover.setValue(float(os.environ["FC_STEPOVER"]))
            dlg.sample.setValue(float(os.environ["FC_SAMPLE"]))
        return True

    from cam2027.project.rotary import KINDS

    # le titre de la fenêtre suit la stratégie (G4, C049) : elle s'ouvre sur la stratégie par défaut (poche enroulée)
    G.driver.handlers[G.tr(KINDS["wrap_pocket"])] = fill
    before = set(o.Name for o in proj.wrapped_operations())
    msgs = G.run_command(scenario, "CAM2027_RotaryMachining") or []
    new = [o for o in proj.wrapped_operations() if o.Name not in before]
    text = " | ".join(t for _k, t in msgs)
    G.log("  FC %s: %d new operation(s), messages %s" % (scenario, len(new), text[:300]))
    if new:
        G.problem(scenario, "rotary 3D finishing against the jaws was accepted")
    if "mors du mandrin" not in text or "X -47.8" not in text:
        G.problem(scenario, "refusal message without the jaws and X -47.8: %r" % text[:300])


def _run(name, fn):
    try:
        fn()
    except Exception:
        G.problem(name, "scenario crashed:\n%s" % traceback.format_exc())


def scenarios(h, files, tmp):
    global G
    import types

    G = types.SimpleNamespace(**h)
    return (
        # brut de 140 : la figurine (ajustée au rayon, 95,6 mm de long) reste à 22 mm des mors du K12-100, assez
        # pour que le porte-outil passe au-dessus d'eux, comme l'utilisateur la placerait ; collée aux mors (brut de
        # 100), le refus est vérifié par fc-jaws-refused
        ("fc-tapered", lambda: _run("fc-tapered", lambda: scenario("fc-tapered", tmp, TAPERED, length=140.0))),
        ("fc-ball6", lambda: _run("fc-ball6", lambda: scenario("fc-ball6", tmp, "6 mm ball end mill",
                                                               length=140.0))),
        ("fc-jaws-refused", lambda: _run("fc-jaws-refused", lambda: scenario_jaws_refused("fc-jaws-refused", tmp))),
        ("fc-4axes-tapered", lambda: _run("fc-4axes-tapered", lambda: scenario("fc-4axes-tapered", tmp, TAPERED,
                                                                              "rotary4_finish"))),
    )
