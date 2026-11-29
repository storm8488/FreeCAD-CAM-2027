# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios de la finition 3D rotative sur la figurine de l'utilisateur (copie, ``F5_FIGURINE``), appelés par
``gui_scenarios.py`` :

- ``r-rotary-figurine`` : figurine importée dans un brut rond d'axe X, profil machine avec l'axe A ; « Usinage
  rotatif », finition 3D rotative, fraise boule 6 mm, comme l'utilisateur : durée, plus longue pause de l'interface
  (horloge Qt de 50 ms), durée des étapes, mémoire de pointe, empreinte du G-code ;
- ``r-rotary-stop`` : la même, « Arrêter le calcul » cliqué ``R_STOP_AFTER`` s après le début : délai avant que la
  main revienne, opération sans parcours (à recalculer, comme les autres stratégies), aucun processus de calcul
  restant.

Plafonds : pause ``F5_MAX_PAUSE`` s, délai d'arrêt ``F5_MAX_STOP_DELAY`` s ; un dépassement est un PROBLEM.
"""

import hashlib
import os
import shutil
import threading
import time
import traceback

import FreeCAD
import FreeCADGui

from tests import gui_scenarios_n5f5 as f5

G = None
STOP_AFTER = float(os.environ.get("R_STOP_AFTER", "20.0"))


class _Stages(object):
    """Durée des étapes de la finition rotative (fonctions enveloppées le temps de la mesure)."""

    def __init__(self):
        self.current = "-"
        self.total = {}
        self.saved = []

    def __enter__(self):
        import importlib

        from cam2027.project import project, rotary, wrap

        try:
            parallel_rotary = importlib.import_module("cam2027.project.parallel_rotary")
        except ImportError:  # code d'avant le correctif (mesure de référence)
            parallel_rotary = None

        def wrap_fn(fn, name):
            def inner(*a, **k):
                prev, self.current = self.current, name
                t = time.time()
                try:
                    return fn(*a, **k)
                finally:
                    dt = time.time() - t
                    self.total[name] = self.total.get(name, 0.0) + dt
                    self.current = prev
                    if dt > 1.0:
                        f5.note("stage %s %.1f s" % (name, dt))
            return inner

        for owner, name in ((rotary.RotaryModel, "__init__"), (rotary, "rotary_moves"), (rotary, "gcode_lines"),
                            (rotary, "preview"), (wrap, "path_gcode"), (parallel_rotary, "heights"),
                            (project.Project, "_wrap_preview"), (rotary, "generate"), (project.Project, "compute")):
            fn = owner.__dict__.get(name) if owner is not None else None
            if fn is None:
                continue
            self.saved.append((owner, name, fn))
            setattr(owner, name, wrap_fn(fn, name))
        return self

    def __exit__(self, *_exc):
        for owner, name, fn in self.saved:
            setattr(owner, name, fn)
        return False


def _figurine_round(scenario, tmp):
    """Figurine importée dans un brut rond d'axe X (rayon 40) ; profil machine avec l'axe A."""
    if not os.path.isfile(f5.FIGURINE):
        G.log("  R %s: %s not found, skipped" % (scenario, f5.FIGURINE))
        return None
    copy = os.path.join(tmp, "r-figurine.stl")
    if not os.path.isfile(copy):
        shutil.copyfile(f5.FIGURINE, copy)  # fichier de l'utilisateur : copie seulement
    proj = G.new_project(scenario, "R figurine")
    if proj is None:
        return None
    proj.create_job([], stock={"kind": "cylinder_x", "radius": 40.0, "length": 124.0, "x_start": -62.0,
                               "center": (0.0, 0.0)})
    G.driver.handlers[G.tr("Import a 3D model")] = lambda page: True
    G.driver.open_files.append(copy)
    t0 = time.time()
    G.run_command(scenario, "CAM2027_ImportModel")
    from tests import gui_scenarios_c4 as c4

    c4._machine_with_a(G.__dict__)
    G.run_command(scenario, "CAM2027_Machine")
    proj = G.project()
    G.log("  R %s: import %.1f s, models %s, bounds %s" % (
        scenario, time.time() - t0, [m.Label for m in proj.job.Model.Group] if proj.has_job else None,
        proj.job.Model.Group[0].Shape.BoundBox if proj.has_job and proj.job.Model.Group else None))
    return proj


def _fingerprint(op):
    text = "\n".join(op.Gcode)
    return len(op.Gcode), hashlib.md5(text.encode()).hexdigest()[:12]


def measure(scenario, proj, stop_after=None):
    """« Usinage rotatif » > finition 3D rotative, fraise boule 6 mm, OK : mesures ; ``stop_after`` : « Arrêter le
    calcul » cliqué après ce délai (s)."""
    import gc

    from PySide import QtCore, QtWidgets

    ball = [t for t in proj.library.search("6 mm ball end mill") if t.tool_type == "ballend"][0]
    asm = proj.library.assemblies_for_tool(ball.id)[0].id
    seen = {}

    def click_stop():
        dlg = QtWidgets.QApplication.activeModalWidget()
        seen["stop_at"] = time.time()
        button = dlg.findChild(QtWidgets.QPushButton) if isinstance(dlg, QtWidgets.QProgressDialog) else None
        if button is not None:
            button.click()  # comme l'utilisateur
        else:
            seen["no_dialog"] = repr(dlg)

    def fill(dlg):
        G.combo_select(G.find_combo_with(dlg, "rotary3d"), "rotary3d")
        dlg.asm.user_chose = True
        dlg.asm.set_assembly(asm)
        dlg._fill_presets()
        seen["t0"] = time.time()
        if stop_after is not None:
            QtCore.QTimer.singleShot(int(stop_after * 1000), click_stop)
            # processus de calcul vus pendant le calcul (dans un fil : la requête prend 1 à 2 s)
            QtCore.QTimer.singleShot(int(max(0.0, stop_after - 8.0) * 1000), lambda: threading.Thread(
                target=lambda: seen.__setitem__("workers_during", len(_workers_left())), daemon=True).start())
        return True

    G.driver.handlers[G.tr("Rotary machining (continuous A axis)")] = fill
    FreeCADGui.Selection.clearSelection()
    gc.collect()
    before = f5._memory()
    stages = _Stages()
    with stages:
        gaps = f5._Gaps(stages)
        with f5._Sampler() as mem:
            G.run_command(scenario, "CAM2027_RotaryMachining")
            seen["end"] = time.time()
        gaps.timer.stop()
    gc.collect()
    G.pump(0.5)
    seen.update(seconds=seen["end"] - seen.get("t0", seen["end"]), worst=gaps.worst, pauses=gaps.pauses,
                stages=stages.total, before=before, peak=mem.peak, after=f5._memory())
    G.log("  R %s: compute %.1f s, longest pause %.2f s in %s, pauses > 0.3 s: %s" % (
        scenario, seen["seconds"], gaps.worst[0], gaps.worst[1], gaps.pauses[:12]))
    G.log("  R %s: stages %s" % (scenario, {k: round(v, 2) for k, v in sorted(stages.total.items())}))
    G.log("  R %s: memory MB (working set, private) before %s peak %s after %s" % (
        scenario, tuple(round(v) for v in before), tuple(round(v) for v in mem.peak),
        tuple(round(v) for v in seen["after"])))
    return seen


def _workers_left():
    """Processus de calcul de la finition rotative encore en vie (lignes de commande ``parallel_rotary``)."""
    import subprocess

    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
                          "ForEach-Object { $_.CommandLine }"],
                         capture_output=True, text=True, timeout=60).stdout  # wmic : absent de Windows 11
    return [line.strip() for line in out.splitlines() if "parallel_rotary" in line]


def scenario_figurine(scenario, tmp):
    proj = _figurine_round(scenario, tmp)
    if proj is None:
        return
    seen = measure(scenario, proj)
    ops = proj.wrapped_operations()
    if len(ops) != 1:
        G.problem(scenario, "rotary 3D finishing not created (%d operations)" % len(ops))
    else:
        rec = proj.registry[ops[0].Name]
        G.log("  R %s: info %s, G-code %s" % (scenario, rec.get("info"), _fingerprint(ops[0])))
        out = os.environ.get("R_GCODE")
        if out:
            with open(out, "w", encoding="utf-8") as fp:
                fp.write("\n".join(ops[0].Gcode))
    if seen["worst"][0] > f5.MAX_PAUSE:
        G.problem(scenario, "interface paused %.2f s (> %.1f s) in %s" % (seen["worst"][0], f5.MAX_PAUSE,
                                                                          seen["worst"][1]))
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenario_stop(scenario, tmp):
    proj = _figurine_round(scenario, tmp)
    if proj is None:
        return
    seen = measure(scenario, proj, stop_after=STOP_AFTER)
    if "stop_at" not in seen or "no_dialog" in seen:
        G.problem(scenario, "Stop the computation not clicked (%s)" % seen.get("no_dialog", "timer never fired"))
    else:
        delay = seen["end"] - seen["stop_at"]
        ops = proj.wrapped_operations()
        G.log("  R %s: stopped after %.1f s, control back %.2f s after the click, operations %s" % (
            scenario, seen["stop_at"] - seen["t0"], delay,
            [(o.Label, proj.operation_state(o), len(o.Gcode)) for o in ops]))
        # comme les autres stratégies : l'opération reste, parcours incomplet (à recalculer), jamais calculée
        if any(o.Gcode for o in ops):
            G.problem(scenario, "Stop the computation clicked but the rotary toolpath was computed anyway")
        if delay > f5.MAX_STOP_DELAY:
            G.problem(scenario, "control came back %.2f s after Stop the computation (> %.1f s)" % (
                delay, f5.MAX_STOP_DELAY))
    left = _workers_left()
    G.log("  R %s: computation processes during the computation %s, after the stop %d" % (
        scenario, seen.get("workers_during"), len(left)))
    if not seen.get("workers_during"):
        G.problem(scenario, "no rotary computation process seen during the computation")
    if left:
        G.problem(scenario, "%d rotary computation process(es) still running after the stop" % len(left))
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def _run(scenario, fn):
    try:
        fn()
    except Exception:
        G.problem(scenario, "scenario crashed:\n%s" % traceback.format_exc())


def scenarios(h, files, tmp):
    global G
    import types

    G = types.SimpleNamespace(**h)
    f5.G = G
    return (
        ("r-rotary-figurine", lambda: _run("r-rotary-figurine", lambda: scenario_figurine("r-rotary-figurine", tmp))),
        ("r-rotary-stop", lambda: _run("r-rotary-stop", lambda: scenario_stop("r-rotary-stop", tmp))),
    )
