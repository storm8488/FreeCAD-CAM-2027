# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios d'interface du flux T4 (nuit 3 : performance, fluidité, longue durée), appelés par ``gui_scenarios.py``.

- ``t4-fluidity`` : mesures en millisecondes, comme l'utilisateur, sur la plaque de test : plus longue pause de la
  boucle d'événements (horloge Qt de 50 ms, ``Heartbeat`` de C2) pendant l'ajout d'une poche (dialogue, éditeur,
  calcul), un recalcul et le contrôle matière ; durée d'un changement d'espace (4 espaces, 3 tours) ; durée
  d'ouverture de l'éditeur d'une opération (3 fois). Au-delà des seuils ``SPACE_S`` / ``EDITOR_S`` / ``FREEZE_S`` :
  ``PROBLEM``.
- ``t4-endurance`` : ``CAM2027_T4_ENDURANCE_MIN`` minutes (sinon ignoré) de tours des scénarios des modules
  (S2, B4, S5, B3, B5, C1 à D5, sauf les plus longs : ``SKIP``) dans la même instance ; mémoire privée, widgets,
  documents ouverts et objets Python après chaque tour. Hausse moyenne de la mémoire au-delà de ``ROUND_MB`` par
  tour (après le premier, qui remplit les caches) : ``PROBLEM``. ``CAM2027_T4_ENDURANCE_SET="a;b"`` : seulement
  ces scénarios.
"""

import gc
import os
import sys
import time

import FreeCAD
import FreeCADGui

#: changement d'espace (clic sur un bouton d'espace jusqu'à l'affichage) au-delà duquel c'est signalé
SPACE_S = 0.3
#: ouverture de l'éditeur d'une opération (construction + premier affichage)
EDITOR_S = 1.0
#: pause de la boucle d'événements pendant un calcul (comme C2)
FREEZE_S = 0.5
#: hausse moyenne de la mémoire privée par tour de l'endurance (après le premier)
ROUND_MB = 50.0
#: scénarios trop longs pour des tours répétés (dragon : 1 à 2 min chacun ; mesures mémoire : leurs propres boucles)
SKIP = ("s5-dragon-vcarve", "d2-dragon-check", "c3-memory-cycles", "d5-memory-ops", "b3-long-session", "c2-summary",
        "d5-task-page-release")  # fenêtre principale détruite après les autres scénarios (problème connu, flux D5)

G = None  # module gui_scenarios (globals du pilote)


def _mod(name):
    return sys.modules.get(name) or __import__(name, fromlist=["*"])


def _c2():
    c2 = _mod("tests.gui_scenarios_c2")
    if c2.G is None:
        import types

        c2.G = types.SimpleNamespace(**G)
    return c2


def _b3():
    b3 = _mod("tests.gui_scenarios_b3")
    import types

    b3.G = types.SimpleNamespace(**G)
    return b3


def _deferred_deletes():
    """Suppressions différées (``deleteLater``) faites comme par la boucle d'événements de l'application : les
    scénarios tournent avant elle et ``processEvents`` ne les traite pas (bilan D5) ; sans cela chaque tour
    garde ~7 500 widgets des pages fermées, 0.1.6 comme aujourd'hui, et la mémoire mesurée est celle du pilote."""
    from PySide import QtCore

    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)


def _ms(seconds):
    return int(round(seconds * 1000.0))


def _pause(fn):
    """``fn()`` sous l'horloge Qt : (durée, plus longue pause) en secondes."""
    hb = _c2().Heartbeat()
    t = time.perf_counter()
    with hb:
        fn()
    return time.perf_counter() - t, hb.worst


def scenario_fluidity(scenario, files):
    from PySide import QtWidgets
    from cam2027.gui import opeditor, shell

    log, problem = G["log"], G["problem"]
    b3 = _b3()
    proj = b3._tray_project(scenario, files, "T4 fluidity")
    if proj is None:
        problem(scenario, "no project")
        return
    took, worst = _pause(lambda: b3._add(scenario, "pocket"))
    log("  T4 add pocket (dialog, editor, compute): %d ms, longest pause %d ms" % (_ms(took), _ms(worst)))
    if worst > FREEZE_S:
        problem(scenario, "T4 add pocket: interface paused %d ms" % _ms(worst))
    proj = G["project"]()
    ops = proj.operations()
    if not ops:
        problem(scenario, "T4: no operation added")
        return
    for o in ops:
        o.touch()
    took, worst = _pause(lambda: G["run_command"](scenario, "CAM2027_Compute"))
    log("  T4 recompute: %d ms, longest pause %d ms" % (_ms(took), _ms(worst)))
    if worst > FREEZE_S:
        problem(scenario, "T4 recompute: interface paused %d ms" % _ms(worst))
    G["driver"].handlers[G["tr"]("Verification")] = lambda dlg: True
    took, worst = _pause(lambda: G["run_command"](scenario, "CAM2027_MaterialCheck"))
    log("  T4 material check: %d ms, longest pause %d ms" % (_ms(took), _ms(worst)))
    if worst > FREEZE_S:
        problem(scenario, "T4 material check: interface paused %d ms" % _ms(worst))

    sh = shell.shell()
    spaces = {}
    if sh is None:
        problem(scenario, "T4: no shell")
    else:
        for _round in range(3):
            for key in shell.SPACES:
                t = time.perf_counter()
                sh.space_buttons[key[0]].click()
                QtWidgets.QApplication.processEvents()
                spaces.setdefault(key[0], []).append(time.perf_counter() - t)
        sh.space_buttons["machine"].click()
        G["pump"](0.2)
        log("  T4 space switch (ms, 3 rounds): %s" % {k: [_ms(v) for v in vs] for k, vs in spaces.items()})
        slow = {k: _ms(max(vs)) for k, vs in spaces.items() if max(vs) > SPACE_S}
        if slow:
            problem(scenario, "T4 space switch slower than %d ms: %s" % (_ms(SPACE_S), slow))

    opened = []
    base = proj.base_operation(ops[0])
    for _i in range(3):
        t = time.perf_counter()
        ed = opeditor.open_editor(proj, base)
        QtWidgets.QApplication.processEvents()
        opened.append(time.perf_counter() - t)
        ed.done(0)
        G["pump"](0.2)
    log("  T4 open the operation editor (ms): %s" % [_ms(v) for v in opened])
    if max(opened) > EDITOR_S:
        problem(scenario, "T4 opening the editor took %d ms" % _ms(max(opened)))
    FreeCAD.closeDocument(proj.doc.Name)
    G["pump"](0.3)


def _module_scenarios(files, tmp):
    """(nom, fonction) des scénarios des modules, comme la liste de ``gui_scenarios.main``."""
    g = G
    mod = sys.modules[g["__name__"]]
    out = []
    calls = [("tests.gui_scenarios_s2", "scenarios", g), ("tests.gui_scenarios_b4", "scenarios", g),
             ("tests.scenarios_s5", "entries", mod), ("tests.gui_scenarios_b3", "entries", mod)]
    calls += [("tests.gui_scenarios_%s" % n, "scenarios", g) for n in ("b5", "c1", "c2", "c3", "c4", "d1", "d2", "d3",
                                                                     "d4", "d5")]
    for module, fn, arg in calls:
        try:
            m = _mod(module)
        except ImportError:  # version plus ancienne (comparaison avec la 0.1.6)
            continue
        out += list(getattr(m, fn)(arg, files, tmp))
    return out


def scenario_endurance(scenario, files, tmp):
    log, problem = G["log"], G["problem"]
    minutes = float(os.environ.get("CAM2027_T4_ENDURANCE_MIN", "0") or 0)
    if minutes <= 0:
        log("  skipped: CAM2027_T4_ENDURANCE_MIN not set")
        return
    from PySide import QtWidgets

    only = [n for n in os.environ.get("CAM2027_T4_ENDURANCE_SET", "").split(";") if n]
    entries = [(n, f) for n, f in _module_scenarios(files, tmp)
               if (n in only if only else n not in SKIP and not n.startswith("t4-"))]
    b3 = _b3()
    gc.collect()
    mem = [b3.memory_mb()[0]]
    log("  T4 endurance: %.0f min, %d scenarios per round, %.0f MB at start" % (minutes, len(entries), mem[0]))
    start = time.time()
    rounds = 0
    while time.time() - start < minutes * 60.0:
        rounds += 1
        n_problems = len(G["problems"])
        t = time.time()
        for name, fn in entries:
            G["CURRENT_SCENARIO"] = name
            try:
                fn()
            except Exception:
                import traceback

                problem(name, "T4 endurance round %d: scenario crashed:\n%s" % (rounds, traceback.format_exc()))
            for doc in list(FreeCAD.listDocuments()):
                try:
                    FreeCAD.closeDocument(doc)
                except Exception:
                    pass
            G["pump"](0.2)
            _deferred_deletes()
        G["CURRENT_SCENARIO"] = scenario
        G["pump"](0.5)
        gc.collect()
        mem.append(b3.memory_mb()[0])
        log("  T4 endurance round %d: %.0f s, %.0f MB (%+.0f MB), %d widgets, documents %s, %d Python objects, "
            "%d new problem(s), %.0f min elapsed" % (
                rounds, time.time() - t, mem[-1], mem[-1] - mem[-2], len(QtWidgets.QApplication.allWidgets()),
                sorted(FreeCAD.listDocuments(True)), len(gc.get_objects()), len(G["problems"]) - n_problems,
                (time.time() - start) / 60.0))
    growth = [mem[k + 1] - mem[k] for k in range(1, len(mem) - 1)]
    mean = sum(growth) / len(growth) if growth else 0.0
    log("  T4 endurance: %d rounds, memory %s MB, growth per round after the first %s MB (mean %.0f)" % (
        rounds, [round(m) for m in mem], [round(g) for g in growth], mean))
    if growth and mean > ROUND_MB:
        problem(scenario, "T4 endurance: memory grows by %.0f MB per round (> %.0f): %s" % (
            mean, ROUND_MB, [round(m) for m in mem]))


def scenarios(g, files, tmp):
    """(nom, fonction) des scénarios T4 pour la boucle de ``gui_scenarios.main``."""
    global G
    G = g
    return (("t4-fluidity", lambda: scenario_fluidity("t4-fluidity", files)),
            ("t4-endurance", lambda: scenario_endurance("t4-endurance", files, tmp)))
