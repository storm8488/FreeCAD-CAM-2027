# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios d'interface du flux T3 (nuit 3 : robustesse), appelés par ``gui_scenarios.py``.

- ``t3-undo-burst`` : plateau, brut ; ``CAM2027_T3_ACTIONS`` actions (200 par défaut, graine fixée) par les vrais
  boutons — ajouter une opération (commande, éditeur OK), boutons du panneau Projet (monter, descendre,
  dupliquer, supprimer, cocher), éditeur (passe modifiée, OK) — entrecoupées de rafales de Ctrl+Z / Ctrl+Y.
  Après chaque action : pas d'exception, pas de « Operation failed », panneau Projet identique au projet,
  registre cohérent. À la fin : tout annuler, tout rétablir.
- ``t3-editor-limits`` : éditeur d'une opération, valeurs limites saisies (passe 0, profondeur finale au-dessus
  du départ, surépaisseur énorme) puis OK : un message lisible, jamais une exception Python brute.
"""

import random
import os
import sys
import traceback

import FreeCAD

G = None  # module gui_scenarios (outils du pilote)

STRATEGIES = ("profile", "contour2027", "pocket", "offsetpocket", "millface", "adaptive", "pocket2d")
#: textes d'exceptions Python brutes qui ne doivent pas atteindre l'utilisateur
RAW_MARKERS = ("division by zero", "has no len()", "list index out of range", "NoneType", "object has no attribute",
               "invalid extra count", "Traceback", "unsupported operand", "not subscriptable", "KeyError", "math domain")


def _b3():
    mod = sys.modules.get("tests.gui_scenarios_b3") or __import__("tests.gui_scenarios_b3", fromlist=["*"])
    mod.G = G
    return mod


def _consistent(scenario, step, action, doc, proj):
    b3 = _b3()
    shown, real = b3.panel_ops(), b3.project_ops(doc)
    if shown != real:
        G.problem(scenario, "T3 step %d (%s): Project panel %s, project %s" % (step, action, shown, real))
        return False
    reg = proj.registry
    for op in proj.operations():
        rec = reg.get(op.Name)
        if rec is not None and doc.getObject(rec["tool_controller"]) is None:
            G.problem(scenario, "T3 step %d (%s): %s lost its tool controller" % (step, action, op.Label))
            return False
    return True


def _raw(texts):
    return [t for t in texts if any(m in t for m in RAW_MARKERS) or G.tr("Operation failed: {error}", error="")[:12] in t]


def scenario_undo_burst(scenario, files):
    from cam2027.gui import opeditor
    from PySide import QtCore, QtWidgets

    b3 = _b3()
    n_actions = int(os.environ.get("CAM2027_T3_ACTIONS", "200"))
    rng = random.Random(int(os.environ.get("CAM2027_T3_SEED", "27")))
    proj = b3._tray_project(scenario, files, "T3 undo burst")
    doc = proj.doc
    doc.clearUndos()  # la rafale porte sur les opérations : le brut et le job restent (Ctrl+Z du brut : b3-undo-redo-job)
    p = G.panel()
    counts = {}
    undos = redos = 0
    action = None
    for step in range(n_actions):
        proj = G.project()
        n = p.tree.topLevelItemCount()
        if action == "undo" and rng.random() < 0.5:
            action = "redo"  # une nouvelle action vide la pile Rétablir : Ctrl+Y juste après les Ctrl+Z
        else:
            action = rng.choice(["add", "add", "up", "down", "dup", "del", "check", "edit", "undo", "undo", "redo"])
        if n == 0 and action not in ("add", "undo", "redo"):
            action = "add"
        counts[action] = counts.get(action, 0) + 1
        try:
            if action == "add":
                b3._add(scenario, rng.choice(STRATEGIES))
            elif action in ("undo", "redo"):
                for _i in range(rng.randint(1, 5)):
                    if (doc.UndoCount if action == "undo" else doc.RedoCount):
                        b3._gui_undo(doc, redo=(action == "redo"))
                        if action == "undo":
                            undos += 1
                        else:
                            redos += 1
            else:
                b3._select_row(rng.randrange(n))
                if action == "check":
                    item = p.tree.currentItem()
                    item.setCheckState(0, QtCore.Qt.Unchecked if item.checkState(0) == QtCore.Qt.Checked else QtCore.Qt.Checked)
                elif action == "edit":
                    item = p.tree.currentItem()
                    op = next((o for o in proj.operations() if o.Label == item.text(0)), None)
                    if op is not None:
                        ed = opeditor.open_editor(proj, proj.base_operation(op))
                        G.pump(0.1)
                        for name, (_k, w) in ed.widgets.items():
                            if name == "StepDown" and isinstance(w, QtWidgets.QDoubleSpinBox):
                                w.setValue(rng.choice([0.5, 1.0, 2.0]))
                        ed.accept()
                        G.pump(0.1)
                        if not b3._deleted(ed) and ed.isVisible():
                            G.problem(scenario, "T3 step %d: editor did not close: %s" % (step, ed.status.text()[:200]))
                            ed.done(0)
                else:
                    p.buttons[action].click()
            G.pump(0.1)
        except Exception:
            G.problem(scenario, "T3 step %d (%s) raised:\n%s" % (step, action, traceback.format_exc()[-1500:]))
            break
        msgs = [t for _k, t in G.driver.take()]
        bad = _raw(msgs)
        if bad:
            G.problem(scenario, "T3 step %d (%s): %s" % (step, action, bad[0][:200]))
        if not _consistent(scenario, step, action, doc, G.project()):
            break
    G.log("  T3 %d actions %s, %d Ctrl+Z, %d Ctrl+Y, %d operations, undo steps %d" % (
        n_actions, sorted(counts.items()), undos, redos, p.tree.topLevelItemCount(), doc.UndoCount))
    final = b3.project_ops(doc)
    while doc.UndoCount:
        b3._gui_undo(doc)
    _consistent(scenario, -1, "undo all", doc, G.project())
    while doc.RedoCount:
        b3._gui_undo(doc, redo=True)
    _consistent(scenario, -2, "redo all", doc, G.project())
    if b3.project_ops(doc) != final:
        G.problem(scenario, "T3 undo all + redo all: %s instead of %s" % (b3.project_ops(doc), final))
    FreeCAD.closeDocument(doc.Name)
    G.pump(0.3)


#: (nom du cas, valeurs saisies dans l'éditeur)
EDITOR_LIMITS = (
    ("step down 0", {"StepDown": 0.0}),
    ("final above start", {"FinalDepth": 30.0}),
    ("huge stock to leave", {"StockToLeave": 1000.0, "OffsetExtra": 1000.0, "ExtraOffset": 1000.0}),
    ("negative step down", {"StepDown": -3.0}),
)


def scenario_editor_limits(scenario, files):
    from cam2027.gui import opeditor
    from PySide import QtWidgets

    b3 = _b3()
    proj = b3._tray_project(scenario, files, "T3 editor limits")
    for strategy in ("profile", "pocket", "contour2027", "adaptive"):
        b3._add(scenario, strategy)
    proj = G.project()
    for op in proj.operations():
        for case, values in EDITOR_LIMITS:
            ed = opeditor.open_editor(proj, proj.base_operation(op))
            G.pump(0.1)
            touched = False
            for name, (_k, w) in ed.widgets.items():
                if name in values and isinstance(w, QtWidgets.QDoubleSpinBox):
                    w.setValue(values[name])
                    touched = True
            if not touched:
                ed.done(0)
                continue
            try:
                ok = ed.apply()
            except Exception:
                G.problem(scenario, "T3 %s / %s: Apply raised:\n%s" % (op.Label, case, traceback.format_exc()[-800:]))
                ok = False
            G.pump(0.1)
            status = ed.status.text()
            msgs = [t for _k, t in G.driver.take()]
            G.log("  T3 %s / %s: apply %s, status %r" % (op.Label, case, ok, status[:200]))
            bad = [t for t in [status] + msgs if any(m in t for m in RAW_MARKERS)]
            if bad:
                G.problem(scenario, "T3 %s / %s: raw error shown to the user: %s" % (op.Label, case, bad[0][:200]))
            ed.revert() if hasattr(ed, "revert") else None
            ed.on_close = None
            ed.done(0)
            G.pump(0.1)
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenario_open_broken(scenario, tmp):
    """Accueil, liste « Récents » : un projet abîmé ou supprimé depuis l'affichage de la liste donne un message
    (avant T3 : exception dans le slot Qt, rien à l'écran)."""
    import FreeCADGui
    from PySide import QtCore, QtWidgets

    from cam2027.gui import welcome

    page = welcome._page or welcome.install()  # installé par Fraiz.exe (mode autonome), pas par freecad.exe
    if page is None:
        G.problem(scenario, "T3 welcome page not found")
        return
    broken = os.path.join(tmp, "t3-broken.FCStd")
    with open(broken, "wb") as fp:
        fp.write(b"PK\x03\x04 not a project" * 50)
    for path, what in ((broken, "damaged"), (os.path.join(tmp, "t3-deleted.FCStd"), "deleted")):
        item = QtWidgets.QListWidgetItem("x")
        item.setData(QtCore.Qt.UserRole, path)
        docs = set(FreeCAD.listDocuments())
        try:
            page._open_item(item)
        except Exception:
            G.problem(scenario, "T3 recent %s project raised:\n%s" % (what, traceback.format_exc()[-600:]))
        G.pump(0.2)
        msgs = [t for _k, t in G.driver.take()]
        G.log("  T3 recent %s project: messages %s" % (what, [m[:160] for m in msgs]))
        if not msgs:
            G.problem(scenario, "T3 recent %s project: nothing shown to the user" % what)
        for d in set(FreeCAD.listDocuments()) - docs:
            FreeCAD.closeDocument(d)


def scenarios(gs, files, tmp):
    global G
    G = sys.modules[gs["__name__"]] if isinstance(gs, dict) else gs  # ``globals()`` du pilote
    return (("t3-undo-burst", lambda: scenario_undo_burst("t3-undo-burst", files)),
            ("t3-editor-limits", lambda: scenario_editor_limits("t3-editor-limits", files)),
            ("t3-open-broken", lambda: scenario_open_broken("t3-open-broken", tmp)))
