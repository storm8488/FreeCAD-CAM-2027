# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios d'interface du flux D5 (jour 5 : mémoire), appelés par ``gui_scenarios.py``.

- ``d5-memory-ops`` : un projet (plateau importé, brut), puis ``CAM2027_D5_CYCLES`` cycles (5 par défaut) de
  ``CAM2027_D5_OPS`` opérations (20 par défaut) ajoutées par la vraie commande (dialogue, éditeur, calcul) puis
  toutes supprimées du panneau Projet. Mémoire privée relevée après chaque cycle (ramasse-miettes passé) : au-delà
  du premier cycle (chargements, caches, pile d'annulation qui se remplit), la hausse moyenne doit rester sous
  ``GROWTH_MB_PER_OP`` par opération. Le rapport donne aussi ce qui reste : objets Python par type, documents
  (cachés compris), fenêtres Qt.
"""

import gc
import os
import sys

import FreeCAD
import FreeCADGui

G = None  # module gui_scenarios (outils du pilote)

#: hausse moyenne laissée par une opération ajoutée puis supprimée, après le premier cycle (critère du brief n° 5)
GROWTH_MB_PER_OP = 0.2
STRATEGIES = ("profile", "pocket2d", "pocket", "adaptive", "millface")


def _b3():
    return sys.modules.get("tests.gui_scenarios_b3") or __import__("tests.gui_scenarios_b3", fromlist=["*"])


def _census():
    from PySide import QtWidgets

    gc.collect()
    counts = {}
    for o in gc.get_objects():
        t = type(o)
        key = "%s.%s" % (getattr(t, "__module__", "?"), t.__name__)
        counts[key] = counts.get(key, 0) + 1
    return {"types": counts, "docs": sorted(FreeCAD.listDocuments(True)),
            "widgets": len(QtWidgets.QApplication.allWidgets())}


def _widget_roots():
    """Widgets vivants regroupés par ancêtre le plus haut nommé (classe, nom d'objet) : où s'accumulent-ils ?"""
    from PySide import QtWidgets

    out = {}
    for w in QtWidgets.QApplication.allWidgets():
        top, named = w, None
        while top is not None:
            if named is None and top.objectName():
                named = top
            parent = top.parentWidget()
            if parent is None:
                break
            top = parent
        key = "%s/%s > %s/%s" % (type(top).__name__, top.objectName(), type(named).__name__ if named else "-",
                                 named.objectName() if named else "-")
        out[key] = out.get(key, 0) + 1
    return out


def _diff(a, b, limit=10):
    keys = set(a["types"]) | set(b["types"])
    d = sorted(((b["types"].get(k, 0) - a["types"].get(k, 0), k) for k in keys), reverse=True)
    return [(k, n) for n, k in d[:limit] if n > 0]


def _deferred_deletes():
    """Suppressions différées (``deleteLater``) faites comme par la boucle d'événements de l'application : les
    scénarios tournent avant elle (script de démarrage) et ``processEvents`` ne les traite pas — sans cela chaque
    page fermée du panneau de tâche (éditeur, ajout d'opération : ~340 widgets) restait jusqu'à la fin.
    ``CAM2027_D5_NODEFER=1`` : comme le pilote seul."""
    if os.environ.get("CAM2027_D5_NODEFER"):
        return
    from PySide import QtCore

    probe = os.environ.get("CAM2027_D5_DUMPMW")  # diagnostic : la fenêtre principale survit-elle ?
    if probe:
        import shiboken6
        from cam2027.gui import shell

        mw = shell._shell.mw if shell._shell is not None else FreeCADGui.getMainWindow()
        before = [(o, type(o).__name__) for o in gc.get_objects()
                  if isinstance(o, QtCore.QObject) and shiboken6.isValid(o)]
        G.log("  D5 probe: main window valid %s before, %d valid wrappers, released by qtrelease so far %s" % (
            shiboken6.isValid(mw), len(before), getattr(G, "d5_released", None)))
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
    if probe:
        gone = {}
        for o, name in before:
            if not shiboken6.isValid(o):
                gone[name] = gone.get(name, 0) + 1
        G.log("  D5 probe: main window valid %s after; wrappers invalidated by the deferred deletions %s" % (
            shiboken6.isValid(mw), sorted(gone.items(), key=lambda kv: -kv[1])[:30]))
        del before


def _cycle(scenario, i, n_ops):
    b3 = _b3()
    p = G.panel()
    for k in range(n_ops):
        b3._add(scenario, STRATEGIES[k % len(STRATEGIES)])
        _deferred_deletes()
    added = p.tree.topLevelItemCount()
    while p.tree.topLevelItemCount():
        b3._select_row(0)
        p.buttons["del"].click()
        G.pump(0.05)
        _deferred_deletes()
    if added < n_ops * 0.8:
        G.problem(scenario, "D5 cycle %d: only %d operations added out of %d" % (i, added, n_ops))
    if os.environ.get("CAM2027_D5_CLEARUNDO"):  # diagnostic : opérations supprimées gardées pour Ctrl+Z libérées
        G.project().doc.clearUndos()
    return added


def scenario_memory_ops(scenario, files):
    b3 = _b3()
    b3.G = G
    cycles = int(os.environ.get("CAM2027_D5_CYCLES", "5"))
    n_ops = int(os.environ.get("CAM2027_D5_OPS", "20"))
    proj = b3._tray_project(scenario, files, "D5 memory")
    doc = proj.doc
    G.pump(0.5)
    gc.collect()
    mem = [b3.memory_mb()[0]]
    census = [_census()]
    G.log("  D5 memory with the project open, before any operation: %.0f MB, %d widgets, %d objects in the project" % (
        mem[0], census[0]["widgets"], len(doc.Objects)))
    roots = _widget_roots() if os.environ.get("CAM2027_D5_WIDGETS") else None
    for i in range(1, cycles + 1):
        added = _cycle(scenario, i, n_ops)
        if roots is not None:  # diagnostic : où restent les widgets ajoutés par le cycle
            now = _widget_roots()
            grown = sorted(((n - roots.get(k, 0), k) for k, n in now.items() if n > roots.get(k, 0)), reverse=True)
            G.log("  D5 widgets added by cycle %d, by top / first named ancestor: %s" % (i, grown[:8]))
            roots = now
        G.pump(0.5)
        gc.collect()
        mem.append(b3.memory_mb()[0])
        census.append(_census())
        c = census[-1]
        G.log("  D5 after cycle %d (%d operations added and deleted): %.0f MB (%+.1f MB, %+.2f MB/op), %d widgets, "
              "documents %s, %d objects in the project, undo steps %d" % (
                  i, added, mem[-1], mem[-1] - mem[-2], (mem[-1] - mem[-2]) / max(added, 1), c["widgets"], c["docs"],
                  len(doc.Objects), doc.UndoCount))
        G.log("  D5 Python objects added by cycle %d: %s" % (i, _diff(census[-2], c)))
        if os.environ.get("CAM2027_D5_DEBUG"):  # diagnostic : qui garde ces objets (outil du flux C3)
            c3 = sys.modules.get("tests.gui_scenarios_c3") or __import__("tests.gui_scenarios_c3", fromlist=["*"])
            c3.G = G
            c3._holders(("QScrollBar", "QLineEdit", "PropertyBag"), sample=20)
    per_op = [(mem[k + 1] - mem[k]) / float(n_ops) for k in range(1, len(mem) - 1)]
    mean = sum(per_op) / len(per_op) if per_op else 0.0
    G.log("  D5 memory per operation after the first cycle: %s MB, mean %.3f MB (first cycle %+.0f MB)" % (
        [round(g, 2) for g in per_op], mean, mem[1] - mem[0]))
    if per_op and mean > GROWTH_MB_PER_OP:
        G.problem(scenario, "D5 memory grows by %.2f MB per operation (> %.1f MB): %s" % (
            mean, GROWTH_MB_PER_OP, [round(g, 2) for g in per_op]))
    FreeCAD.closeDocument(doc.Name)
    G.pump(0.3)


def _orphan_tc_dialogs():
    """Dialogues de premier niveau de l'éditeur du contrôleur d'outil de FreeCAD (``DlgToolControllerEdit``)."""
    from PySide import QtCore, QtWidgets

    return [w for w in QtWidgets.QApplication.topLevelWidgets()
            if isinstance(w, QtWidgets.QDialog) and w.findChild(QtCore.QObject, "tc_layout") is not None]


def scenario_task_page_release(scenario, files, rounds=8):
    """Double-clic sur un contour dans l'arbre (page de tâches FreeCAD), Annuler, ``rounds`` fois : aucun dialogue
    orphelin de l'éditeur du contrôleur d'outil ne reste (un par ouverture avant), et la page fermée ne tient plus
    aucun enveloppeur PySide valide (ceux qui restaient étaient ressortis, périmés, par la page suivante :
    ``b3-reopen`` intermittent)."""
    import shiboken6
    from PySide import QtCore

    b3 = _b3()
    b3.G = G
    proj = b3._tray_project(scenario, files, "D5 task page")
    b3._add(scenario, "profile")
    proj = G.project()
    op = proj.operations()[0]
    gdoc = FreeCADGui.getDocument(proj.doc.Name)
    before = len(_orphan_tc_dialogs())
    held = []
    for _k in range(rounds):
        FreeCADGui.Selection.clearSelection()
        gdoc.setEdit(op.Name)
        G.pump(0.3)
        panel = getattr(op.ViewObject.Proxy, "panel", None)
        if panel is None:
            G.problem(scenario, "D5 no task page on double-click")
            break
        panel.reject()
        G.pump(0.3)
        editors = [getattr(p, "tcEditor", None) for p in panel.featurePages]
        for ed in [e for e in editors if e is not None]:
            for w in (ed.form, ed.controller) + tuple(v for v in vars(ed.form).values() if isinstance(v, QtCore.QObject)):
                if shiboken6.isValid(w):
                    held.append(type(w).__name__)
    left = len(_orphan_tc_dialogs()) - before
    G.log("  D5 %d task pages opened and cancelled: %d orphan tool controller dialog(s) left, %d valid wrapper(s) held "
          "by the closed pages %s" % (rounds, left, len(held), sorted(set(held))))
    if left > 0:
        G.problem(scenario, "D5 %d orphan tool controller dialog(s) left by %d task pages" % (left, rounds))
    if held:
        G.problem(scenario, "D5 closed task pages still hold %d valid PySide wrapper(s): %s" % (len(held), sorted(set(held))))
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenarios(gs, files, tmp):
    global G
    G = sys.modules[gs["__name__"]] if isinstance(gs, dict) else gs  # ``globals()`` du pilote
    return (("d5-memory-ops", lambda: scenario_memory_ops("d5-memory-ops", files)),
            ("d5-task-page-release", lambda: scenario_task_page_release("d5-task-page-release", files)))
