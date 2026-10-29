# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios d'interface du flux T2 (nuit 3 : l'interface comme un utilisateur), appelés par ``gui_scenarios.py``.

À lancer en français et en anglais (``CAM2027_LANG=fr`` / ``en``), à 100 et 150 % (``QT_SCALE_FACTOR``) :

- ``t2-journey`` : parcours complet dans les quatre espaces. Nouveau projet, import STEP, brut, machine, une
  opération par famille, éditeur (chaque section : une valeur changée, appliquée, Ctrl+Z / Ctrl+Y ; changement
  d'espace pendant l'édition ; annulation sans perte), calcul, simulation, vérification, export, enregistrer,
  fermer, rouvrir, état comparé ; Ctrl+Z / Ctrl+Y vérifiés à chaque étape ; capture de la fenêtre à chaque étape.
- ``t2-imports`` : chaque genre de fichier (STEP, STL, SVG, DXF, image PNG) jusqu'à une opération calculée.
- ``t2-keyboard`` : clavier seul (``QTest``, vraies touches) : Ctrl+1…4, tabulation dans le navigateur de
  chaque espace, opération choisie aux flèches puis ouverte, nom changé, Ctrl+Entrée, Échap, Alt+Bas, Suppr,
  Ctrl+Z / Ctrl+Y.

À chaque étape : textes visibles de la coquille, du navigateur et du panneau contrôlés contre le catalogue
(texte anglais resté en français, texte français en anglais) et boutons dont le texte est coupé.
Captures : ``screenshots/t2/<langue>_x<échelle>_<n>_<étape>.png``.
"""

import json
import os
import re
import time
import traceback

import FreeCAD
import FreeCADGui

G = None  # outils du script principal (SimpleNamespace)
SCALE = os.environ.get("QT_SCALE_FACTOR", "1")
_shots = [0]


# -- outils ---------------------------------------------------------------------------------------------------


def _qt():
    from PySide import QtCore, QtGui, QtWidgets

    return QtCore, QtGui, QtWidgets


def _lang():
    from cam2027 import i18n

    return i18n.language()


def _shell():
    from cam2027.gui import shell

    return shell.shell()


def _fr_catalog():
    path = os.path.join(G.MOD, "cam2027", "i18n", "fr.json")
    with open(path, "r", encoding="utf-8") as fp:
        data = json.load(fp)
    return {k: v for k, v in data.items() if not k.startswith("_")}


_TAG = re.compile(r"<[^>]+>")


def _texts(root):
    """(classe, texte) visibles sous ``root`` : libellés, boutons, titres, entêtes, éléments de listes."""
    QtCore, QtGui, QtWidgets = _qt()
    out = []
    widgets = [root] + list(root.findChildren(QtWidgets.QWidget))
    for w in widgets:
        try:
            if not w.isVisible():
                continue
        except RuntimeError:
            continue
        texts = []
        if isinstance(w, QtWidgets.QLabel):
            texts.append(w.text())
        elif isinstance(w, QtWidgets.QAbstractButton):
            act = w.defaultAction() if isinstance(w, QtWidgets.QToolButton) else None
            if act is None or not act.objectName().startswith("Std_"):  # commandes FreeCAD : langue de FreeCAD
                texts.append(w.text())
        elif isinstance(w, QtWidgets.QGroupBox):
            texts.append(w.title())
        elif isinstance(w, QtWidgets.QComboBox):
            texts.extend(w.itemText(i) for i in range(w.count()))
        elif isinstance(w, QtWidgets.QTreeWidget):
            head = w.headerItem()
            texts.extend(head.text(c) for c in range(w.columnCount()))
        elif isinstance(w, QtWidgets.QListWidget):
            texts.extend(w.item(i).text() for i in range(min(w.count(), 30)))
        for t in texts:
            t = _TAG.sub("", t or "").replace("&amp;", "&").replace("&nbsp;", " ").strip()
            if t and any(c.isalpha() for c in t):
                out.append((type(w).__name__, t))
    return out


_cat = {}


def language_audit(scenario, where):
    """Textes visibles comparés au catalogue : clé anglaise affichée telle quelle en français (non traduite),
    traduction française affichée en anglais."""
    if not _cat:
        cat = _fr_catalog()
        _cat["fr"] = cat
        _cat["values"] = {v for k, v in cat.items() if v != k} - set(cat)
        _cat["fr_values"] = set(cat.values())  # « Export G-code » : traduction de « G-code export » et clé anglaise
    cat = _cat["fr"]
    s = _shell()
    roots = [s.bar, s.navigator, s.inspector, s.mw.statusBar()]
    lang = _lang()
    bad = []
    for root in roots:
        for cls, text in _texts(root):
            for piece in [text] + [p.strip() for p in text.split("·")]:
                if lang == "fr" and piece in cat and cat[piece] != piece and piece != cat[piece].upper() and                         piece not in _cat["fr_values"]:
                    bad.append("%s %r (fr %r)" % (cls, piece[:60], cat[piece][:40]))
                    break
                if lang == "en" and piece in _cat["values"]:
                    bad.append("%s %r" % (cls, piece[:60]))
                    break
    bad = sorted(set(bad))
    key = (scenario, "lang", tuple(bad))
    if bad and key not in _reported:
        _reported.add(key)
        what = "untranslated English text" if lang == "fr" else "French text in the English interface"
        G.problem(scenario, "T2 %s at %s: %s" % (what, where, "; ".join(bad[:8])))
    return bad


def clipped_buttons(scenario, where):
    """Boutons visibles du navigateur et du panneau dont le texte ne tient pas (largeur < besoin)."""
    QtCore, QtGui, QtWidgets = _qt()
    s = _shell()
    out = []
    for root in (s.navigator, s.inspector, s.bar):
        for b in root.findChildren(QtWidgets.QAbstractButton):
            try:
                if not b.isVisible() or not b.text() or b.width() <= 0:
                    continue
                if isinstance(b, (QtWidgets.QCheckBox, QtWidgets.QRadioButton)):
                    continue
                if b.width() + 2 < b.sizeHint().width() and b.width() + 2 < b.minimumSizeHint().width():
                    out.append("%r (%d < %d px)" % (b.text()[:40], b.width(), b.minimumSizeHint().width()))
            except RuntimeError:
                continue
    out = sorted(set(out))
    key = (scenario, "clipped", tuple(out))
    if out and key not in _reported:  # une fois par scénario
        _reported.add(key)
        G.problem(scenario, "T2 clipped button text at %s: %s" % (where, "; ".join(out[:6])))
    # boutons de l'espace courant du navigateur qu'il faut faire défiler pour atteindre
    page = s.navigator.pages.get(s.space)
    hidden = []
    if page is not None and s.nav_dock.isVisible():
        view = s.navigator.scroll.viewport()
        for b in page.findChildren(QtWidgets.QAbstractButton):
            try:
                if b.isVisibleTo(page) and b.text():
                    bottom = b.mapTo(view, QtCore.QPoint(0, b.height())).y()
                    if bottom > view.height() + 1:
                        hidden.append(b.text()[:30])
            except RuntimeError:
                continue
    key = (scenario, "scroll", s.space, tuple(hidden))
    if hidden and key not in _reported:
        _reported.add(key)
        G.problem(scenario, "T2 %s at %s: buttons below the visible navigator (scroll needed, window %dx%d): %s" % (
            s.space, where, s.mw.width(), s.mw.height(), hidden[:6]))
    return out


_reported = set()


def shot(scenario, step):
    """Capture de la fenêtre principale ; contrôle des textes."""
    _QtCore, _QtGui, _QtWidgets = _qt()
    if _shell().standalone:
        __import__("cam2027.gui.standalone", fromlist=["x"]).tidy_task_dock()
    G.pump(0.3)
    _shots[0] += 1
    folder = os.path.join(G.OUT, "t2")
    os.makedirs(folder, exist_ok=True)
    name = "%s_x%s_%02d_%s_%s.png" % (_lang(), SCALE.replace(".", ""), _shots[0], scenario.replace("t2-", ""), step)
    try:
        FreeCADGui.getMainWindow().grab().save(os.path.join(folder, name))
    except Exception:
        G.problem(scenario, "T2 screenshot %s failed:\n%s" % (name, traceback.format_exc()))
    language_audit(scenario, step)
    clipped_buttons(scenario, step)
    try:  # journal vivant : lisible même si l'instance est arrêtée avant la fin
        with open(os.path.join(G.OUT, "gui_scenarios_t2_live.txt"), "w", encoding="utf-8") as fp:
            fp.write("\n".join(G.lines) + "\n")
    except OSError:
        pass


def window_size():
    """Fenêtre réaliste : 1366 × 768 à 100 %, 1280 × 720 points à 150 % (écran 1920 × 1080)."""
    QtCore, _QtGui, _QtWidgets = _qt()
    mw = FreeCADGui.getMainWindow()
    if mw.isMaximized() or mw.isFullScreen():
        mw.showNormal()
    w, h = (1280, 720) if float(SCALE) >= 1.4 else (1366, 768)
    mw.resize(w, h)
    G.pump(0.5)


def b3():
    from tests import gui_scenarios_b3

    return gui_scenarios_b3


def undo_redo(scenario, label, doc, before, after=None):
    """Ctrl+Z jusqu'à ``before``, Ctrl+Y jusqu'à l'état d'après ; nombre d'étapes relevé."""
    mod = b3()
    after = after if after is not None else mod.doc_state(doc, derived=False)
    if not mod.state_diff(before, after):
        G.log("  T2 %s: nothing changed in the document (no undo to check)" % label)
        return 0
    steps = 0
    for _i in range(6):
        if not mod.state_diff(before, mod.doc_state(doc, derived=False)) or doc.UndoCount == 0:
            break
        mod._gui_undo(doc)
        steps += 1
    G.pump(0.3)
    diff = mod.state_diff(before, mod.doc_state(doc, derived=False))
    if diff:
        G.problem(scenario, "T2 %s: Ctrl+Z (%d) did not restore the project: %s" % (label, steps, diff))
    elif steps != 1:
        G.problem(scenario, "T2 %s: %d undo steps instead of one" % (label, steps))
    for _i in range(steps):
        mod._gui_undo(doc, redo=True)
    G.pump(0.3)
    diff = mod.state_diff(after, mod.doc_state(doc, derived=False))
    if diff:
        G.problem(scenario, "T2 %s: Ctrl+Y did not restore the change: %s" % (label, diff))
    shown, real = mod.panel_ops(), mod.project_ops(doc)
    if shown is not None and real is not None and shown != real and [s for s in shown if s] != real:
        G.problem(scenario, "T2 %s: navigator shows %s after Ctrl+Z / Ctrl+Y instead of %s" % (label, shown, real))
    G.log("  T2 %s: %d undo step(s), redo ok" % (label, steps))
    return steps


def step(scenario, label, action, undo=True):
    """Une action de l'utilisateur sur le projet actif, puis Ctrl+Z / Ctrl+Y et capture."""
    proj = G.project()
    doc = proj.doc if proj is not None else None
    before = b3().doc_state(doc, derived=False) if doc is not None else None
    t0 = time.time()
    result = action()
    G.log("  T2 %s: %.1f s" % (label, time.time() - t0))
    proj = G.project()
    if undo and doc is not None and proj is not None and proj.doc is doc:
        undo_redo(scenario, label, doc, before)
    shot(scenario, label)
    return result


def add_operation(scenario, kind):
    FreeCADGui.Selection.clearSelection()
    G.driver.handlers[G.tr("Add operation")] = lambda dlg: (G.combo_select(G.find_combo_with(dlg, kind), kind), True)[1]
    msgs = G.run_command(scenario, "CAM2027_AddOperation")
    G.accept_open_editors(scenario)
    return msgs


def snapshot(proj):
    """État comparable avant / après réouverture : opérations (nom, genre, outil, profondeurs, actif), brut."""
    out = {"ops": [], "stock": {k: round(v, 3) for k, v in proj.stock_bounds().items()} if proj.has_job else {}}
    for o in proj.operations() if proj.has_job else []:
        base = proj.base_operation(o)
        rec = proj.registry.get(base.Name, {})
        vals = []
        for p in ("StartDepth", "FinalDepth", "StepDown", "SafeHeight", "ClearanceHeight", "StepOver", "Active"):
            v = getattr(base, p, None)
            vals.append(round(float(v.getValueAs("mm")), 3) if hasattr(v, "getValueAs") else v)
        out["ops"].append((o.Label, rec.get("kind"), getattr(base.ToolController, "Label", None), tuple(vals)))
    return out


# -- parcours complet -----------------------------------------------------------------------------------------


#: une stratégie principale par famille (dans l'ordre de la page « Ajouter une opération »)
JOURNEY_KINDS = ("millface", "offsetpocket", "contour2027", "drilling", "engrave", "stockrough", "surface3d")


def scenario_journey(scenario, files, tmp):
    from cam2027.gui import opeditor, shell as shellmod

    _QtCore, _QtGui, QtWidgets = _qt()
    window_size()
    s = _shell()
    s.show_space("prepare", user=True)
    shot(scenario, "start")
    proj = G.new_project(scenario, "T2 journey")
    if proj is None:
        return
    shot(scenario, "new")
    G.driver.open_files.append(files["step"])
    step(scenario, "import", lambda: G.run_command(scenario, "CAM2027_ImportModel"))
    if not G.steps_done().get("model"):
        G.problem(scenario, "T2 part step not done after import")
    step(scenario, "stock", lambda: G.run_command(scenario, "CAM2027_StockFixture"))
    proj = G.project()
    if not proj.has_job:
        G.problem(scenario, "T2 no job after Stock and fixture")
        return
    G.driver.handlers[G.tr("Machine profile")] = lambda dlg: True
    step(scenario, "machine", lambda: G.run_command(scenario, "CAM2027_Machine"))
    # Usiner : une opération par famille
    s.show_space("machine", user=True)
    for kind in JOURNEY_KINDS:
        n0 = len(G.project().operations())
        msgs = step(scenario, "add-%s" % kind, lambda k=kind: add_operation(scenario, k))
        n1 = len(G.project().operations())
        if n1 == n0:
            # refus attendu quand la pièce n'a rien pour cette stratégie : il faut un message
            if not msgs:
                G.problem(scenario, "T2 Add operation %s: no operation and no message" % kind)
            else:
                G.log("  T2 %s refused with a message: %s" % (kind, msgs[0][1][:160]))
    proj = G.project()
    ops = proj.operations()
    G.log("  T2 operations: %s" % [(o.Label, proj.registry.get(proj.base_operation(o).Name, {}).get("kind")) for o in ops])
    if len(ops) < 4:
        G.problem(scenario, "T2 only %d operations created out of %d families" % (len(ops), len(JOURNEY_KINDS)))
    # éditeur : chaque section sur la première opération de contour (ou la première)
    target = next((o for o in ops if proj.registry.get(proj.base_operation(o).Name, {}).get("kind") == "contour2027"),
                  ops[0] if ops else None)
    if target is not None:
        editor_sections(scenario, proj, target)
        editor_space_switch(scenario, proj, target)
    s.show_space("machine", user=True)
    step(scenario, "compute", lambda: G.run_command(scenario, "CAM2027_Compute"), undo=False)
    proj = G.project()
    states = [(o.Label, proj.operation_state(o)) for o in proj.operations()]
    G.log("  T2 states after compute: %s" % states)
    if any(st in ("failed", "todo") for _l, st in states):
        G.problem(scenario, "T2 operation states after compute: %s" % states)
    s.show_space("verify", user=True)
    shot(scenario, "verify-space")
    # simulation
    G.run_command(scenario, "CAM2027_Simulate")
    G.pump(1.5)
    shot(scenario, "simulate")
    FreeCADGui.Control.closeDialog()
    G.pump(0.5)
    mw = FreeCADGui.getMainWindow()
    for w in _QtGui.QGuiApplication.topLevelWindows():
        try:
            if w.isVisible() and int(w.winId()) != int(mw.winId()) and "CAM" in w.title() and w.title() != mw.windowTitle():
                w.close()
        except RuntimeError:
            pass
    G.pump(0.3)
    seen = []
    G.driver.handlers[G.tr("Verification")] = lambda dlg: (seen.append(dlg.status), True)[1]
    G.run_command(scenario, "CAM2027_MaterialCheck")
    G.log("  T2 verification status %s" % seen)
    if not seen:
        G.problem(scenario, "T2 material check showed no verification page")
    elif seen[0] == "danger":
        G.problem(scenario, "T2 verification says danger on the tray journey")
    shot(scenario, "checked")
    out = os.path.join(tmp, "t2-journey-%s.nc" % _lang())
    G.driver.handlers[G.tr("Export G-code")] = lambda dlg: G._export(dlg, out)
    msgs = G.run_command(scenario, "CAM2027_Export")
    if not os.path.isfile(out) or os.path.getsize(out) < 200:
        G.problem(scenario, "T2 export wrote no G-code (%s)" % [t[:120] for _k, t in msgs])
    else:
        with open(out, "r", encoding="utf-8", errors="replace") as fp:
            gcode = fp.read()
        G.log("  T2 G-code %d lines" % gcode.count("\n"))
    shot(scenario, "exported")
    save_reopen(scenario, tmp)


def editor_sections(scenario, proj, op):
    """Chaque section de l'éditeur : déplier, une valeur changée, Appliquer, Ctrl+Z, Ctrl+Y ; puis Annuler."""
    from cam2027.gui import opeditor

    _QtCore, _QtGui, QtWidgets = _qt()
    mod = b3()
    doc = proj.doc
    base = proj.base_operation(op)
    ed = opeditor.open_editor(proj, base)
    G.pump(0.4)
    if _shell().inspector.page is not ed:
        G.problem(scenario, "T2 editor not shown in the task panel")
        return
    titles = [ed.tabs.tabText(i) for i in range(ed.tabs.count())]
    G.log("  T2 editor sections: %s" % titles)
    for i in range(ed.tabs.count()):
        if ed.is_done():
            ed = opeditor.open_editor(proj, base)
            G.pump(0.3)
        names_by_widget = {id(w): n for n, (_k, w) in ed.widgets.items()}
        ed.tabs.setCurrentIndex(i)
        G.pump(0.2)
        shift = ed.scroll_area.horizontalScrollBar().value()
        if shift:  # barre horizontale coupée : un décalage rogne le début des libellés
            G.problem(scenario, "T2 editor section %r shown shifted %d px to the left (labels cut)" % (titles[i], shift))
        body = ed.tabs.widget(i)
        if not body.isVisible():
            G.problem(scenario, "T2 editor section %r does not open" % titles[i])
            continue
        spins = [w for w in body.findChildren(QtWidgets.QAbstractSpinBox)
                 if w.isVisible() and w.isEnabled() and not w.isReadOnly() and id(w) in names_by_widget]
        if not spins:
            G.log("  T2 section %r: no numeric field" % titles[i])
            continue
        w = spins[0]
        name = names_by_widget[id(w)]
        v = w.value()
        nv = v + w.singleStep() if v + w.singleStep() <= w.maximum() else v - w.singleStep()
        before = mod.doc_state(doc, derived=False)
        w.setValue(nv)
        G.pump(0.1)
        if not ed.has_unsaved_changes():
            G.problem(scenario, "T2 section %r: changing %s is not seen as a change" % (titles[i], name))
        ok = ed.apply()
        G.pump(0.3)
        if not ok:
            G.problem(scenario, "T2 section %r: apply %s=%s failed: %s" % (titles[i], name, nv, ed.status.text()[:200]))
            continue
        after = mod.doc_state(doc, derived=False)
        if not mod.state_diff(before, after):
            G.problem(scenario, "T2 section %r: %s=%s applied but nothing changed in the document" % (titles[i], name, nv))
            continue
        undo_redo(scenario, "editor %s" % name, doc, before, after)
        # Ctrl+Z avec l'éditeur ouvert : l'éditeur doit montrer la valeur revenue (ou se fermer), sinon le
        # prochain Appliquer remet en silence la valeur annulée ; le document reste dans l'état annulé
        mod._gui_undo(doc)
        G.pump(0.3)
        ed = _shell().inspector.page if isinstance(_shell().inspector.page, opeditor.OperationEditor) else ed
        if not ed.is_done() and name in ed.widgets:
            shown = ed.widgets[name][1].value()
            prop = getattr(proj.base_operation(op), name, None)
            try:  # longueurs seulement (avances et angles : unités d'affichage différentes)
                real = float(prop.getValueAs("mm")) if hasattr(prop, "getValueAs") else prop
            except Exception:
                real = None
            if isinstance(real, (int, float)) and abs(shown - real) > 1e-6:
                G.problem(scenario, "T2 editor open during Ctrl+Z still shows %s=%s while the operation is back to %s"
                          % (name, shown, real))
            # conséquence : changer un autre champ (le nom) et Appliquer ne doit pas remettre la valeur annulée
            undone = mod.doc_state(doc, derived=False)
            ed.name.setText(ed.name.text() + " u")
            if ed.apply():
                G.pump(0.3)
                changed = [d for d in mod.state_diff(undone, mod.doc_state(doc, derived=False)) if ".%s " % name in d]
                if changed:
                    G.problem(scenario, "T2 Apply after Ctrl+Z re-applied the undone value: %s" % changed[:2])
                mod._gui_undo(doc)
                G.pump(0.3)
                ed = _shell().inspector.page if isinstance(_shell().inspector.page, opeditor.OperationEditor) else ed
        G.pump(0.2)
    shot(scenario, "editor")
    if not ed.is_done():
        ed.done(0)
    G.pump(0.3)


def editor_space_switch(scenario, proj, op):
    """Changer d'espace pendant l'édition : la page et la saisie restent ; Annuler ne change rien ; Appliquer garde."""
    from cam2027.gui import opeditor

    _QtCore, _QtGui, QtWidgets = _qt()
    s = _shell()
    base = proj.base_operation(op)
    ed = opeditor.open_editor(proj, base)
    G.pump(0.3)
    spin = next((w for n, (_k, w) in ed.widgets.items() if n == "StepDown"), None) or \
        next((w for n, (_k, w) in ed.widgets.items() if isinstance(w, QtWidgets.QDoubleSpinBox)), None)
    if spin is None:
        G.problem(scenario, "T2 editor: no numeric field for the space switch test")
        ed.done(0)
        return
    old = spin.value()
    new = old + spin.singleStep() if old + spin.singleStep() <= spin.maximum() else old - spin.singleStep()
    spin.setValue(new)
    for key in ("prepare", "draw", "verify", "machine"):
        s.show_space(key, user=True)
        G.pump(0.3)
        if key == "draw":
            shot(scenario, "editing-in-draw")
        if s.inspector.page is not ed or ed.is_done():
            G.problem(scenario, "T2 switching to %s closed the operation editor" % key)
            return
        if abs(spin.value() - new) > 1e-9:
            G.problem(scenario, "T2 switching to %s lost the typed value (%s -> %s)" % (key, new, spin.value()))
    if not ed.has_unsaved_changes():
        G.problem(scenario, "T2 typed value no longer pending after switching spaces")
    ed.reject()  # le pilote répond « Abandonner »
    G.pump(0.3)
    stored = proj.base_operation(op)
    names = [n for n, (_k, w) in ed.widgets.items() if w is spin]
    if names and hasattr(getattr(stored, names[0], None), "getValueAs"):
        val = float(getattr(stored, names[0]).getValueAs("mm"))
        if abs(val - new) < 1e-6 and abs(old - new) > 1e-6:
            G.problem(scenario, "T2 cancel kept the discarded value %s" % new)
    if s.inspector.page is not None and s.inspector.page is ed:
        G.problem(scenario, "T2 editor still open after cancel")


def save_reopen(scenario, tmp):
    """Enregistrer, fermer, rouvrir : opérations, outils, profondeurs, brut, navigateur et espace identiques."""
    from cam2027.project.project import Project

    proj = G.project()
    doc = proj.doc
    before = snapshot(proj)
    shown_before = b3().panel_ops()
    path = os.path.join(tmp, "t2-%s-%s.FCStd" % (scenario, _lang()))
    doc.saveAs(path)
    G.pump(0.3)
    shot(scenario, "saved")
    FreeCAD.closeDocument(doc.Name)
    G.pump(0.5)
    t0 = time.time()
    try:
        doc = FreeCAD.openDocument(path)
    except Exception:
        G.problem(scenario, "T2 reopen failed:\n%s" % traceback.format_exc())
        return
    FreeCADGui.ActiveDocument = FreeCADGui.getDocument(doc.Name)
    G.pump(1.0)
    G.log("  T2 reopen %.1f s" % (time.time() - t0))
    proj = Project.from_document(doc)
    after = snapshot(proj)
    if after != before:
        G.problem(scenario, "T2 state differs after reopening: before %s / after %s" % (
            [x for x in before["ops"] if x not in after["ops"]][:3], [x for x in after["ops"] if x not in before["ops"]][:3]))
        if after["stock"] != before["stock"]:
            G.problem(scenario, "T2 stock differs after reopening: %s / %s" % (before["stock"], after["stock"]))
    shown = b3().panel_ops()
    if shown != shown_before:
        G.problem(scenario, "T2 navigator after reopening shows %s instead of %s" % (shown, shown_before))
    s = _shell()
    G.log("  T2 space after reopening: %s" % s.space)
    if s.space != "machine":
        G.problem(scenario, "T2 reopened project with operations opens in %s instead of machining" % s.space)
    shot(scenario, "reopened")
    # recalcul après réouverture : mêmes états
    G.run_command(scenario, "CAM2027_Compute")
    states = [proj.operation_state(o) for o in proj.operations()]
    if any(st in ("failed", "todo") for st in states):
        G.problem(scenario, "T2 states after reopening and computing: %s" % states)
    # Ctrl+Z juste après l'ouverture : rien à annuler, rien de cassé
    n = doc.UndoCount
    b3()._gui_undo(doc)
    G.pump(0.2)
    if snapshot(Project.from_document(doc))["ops"] != after["ops"] and n == 0:
        G.problem(scenario, "T2 Ctrl+Z right after reopening changed the operations")
    FreeCAD.closeDocument(doc.Name)
    G.pump(0.3)


# -- imports ---------------------------------------------------------------------------------------------------


DXF = "0\nSECTION\n2\nENTITIES\n" + "".join(
    "0\nLINE\n8\n0\n10\n%s\n20\n%s\n30\n0.0\n11\n%s\n21\n%s\n31\n0.0\n" % seg
    for seg in ((0, 0, 60, 0), (60, 0, 60, 40), (60, 40, 0, 40), (0, 40, 0, 0))) + \
    "0\nCIRCLE\n8\n0\n10\n90.0\n20\n20.0\n30\n0.0\n40\n12.0\n0\nENDSEC\n0\nEOF\n"


def scenario_imports(scenario, files, tmp):
    """Chaque genre de fichier jusqu'à une opération calculée ; Ctrl+Z / Ctrl+Y de l'import."""
    dxf = os.path.join(tmp, "t2-shapes.dxf")
    with open(dxf, "w", encoding="utf-8") as fp:
        fp.write(DXF)
    window_size()
    for label, path, kind in (("step", files["step"], "contour2027"), ("stl", files["stl"], "offsetpocket"),
                              ("svg", files["svg"], "profile"), ("dxf", dxf, "profile"), ("png", files["png"], "surface3d")):
        proj = G.new_project(scenario, "T2 %s" % label)
        if proj is None:
            continue
        doc = proj.doc
        before = b3().doc_state(doc, derived=False)
        G.driver.open_files.append(path)
        msgs = G.run_command(scenario, "CAM2027_ImportModel")
        if not G.steps_done().get("model"):
            G.problem(scenario, "T2 import %s: part step not done (%s)" % (label, [t[:100] for _k, t in msgs]))
            FreeCAD.closeDocument(doc.Name)
            continue
        undo_redo(scenario, "import %s" % label, doc, before)
        shot(scenario, "import-%s" % label)
        if label in ("svg", "dxf"):
            G.driver.handlers[G.tr("Stock and fixture")] = lambda dlg: (G.combo_select(G.find_combo_with(dlg, "sheet"), "sheet"), True)[1]
        G.run_command(scenario, "CAM2027_StockFixture")
        proj = G.project()
        if not proj.has_job:
            G.problem(scenario, "T2 import %s: no job" % label)
            FreeCAD.closeDocument(doc.Name)
            continue
        if label in ("svg", "dxf"):
            from cam2027.project import sheet as sheetmod

            vecs = sheetmod.vector_objects(proj.doc)
            desc = [(v.Label, len(v.Shape.Edges), v.Shape.isClosed() if v.Shape.Wires else False) for v in vecs]
            G.log("  T2 %s vectors (label, edges, closed): %s" % (label, desc))
            # le rectangle du fichier (4 traits LINE dans le DXF) : un contour fermé attendu, comme en SVG
            if not any(n >= 4 and closed for _l, n, closed in desc):
                G.problem(scenario, "T2 import %s: the rectangle drawn with 4 lines is not one closed contour: %s"
                          % (label, desc))
            FreeCADGui.Selection.clearSelection()
            closed = [v for v, d in zip(vecs, desc) if d[2]]
            if closed:
                FreeCADGui.Selection.addSelection(closed[0])
            elif vecs:
                FreeCADGui.Selection.addSelection(vecs[0])
            G.driver.handlers[G.tr("Add operation")] = lambda dlg, k=kind: (G.combo_select(G.find_combo_with(dlg, k), k), True)[1]
            G.run_command(scenario, "CAM2027_AddOperation")
            G.accept_open_editors(scenario)
        else:
            add_operation(scenario, kind)
        G.run_command(scenario, "CAM2027_Compute")
        proj = G.project()
        states = [(o.Label, proj.operation_state(o)) for o in proj.operations()]
        G.log("  T2 import %s: %s" % (label, states))
        if not states or any(st in ("failed", "todo") for _l, st in states):
            G.problem(scenario, "T2 import %s: operation not computed: %s" % (label, states))
        shot(scenario, "ops-%s" % label)
        FreeCAD.closeDocument(proj.doc.Name)
        G.pump(0.3)


# -- clavier seul ----------------------------------------------------------------------------------------------


def _press(widget, key, mods=None, text=None):
    QtCore, _QtGui, _QtWidgets = _qt()
    from PySide6 import QtTest

    mods = mods if mods is not None else QtCore.Qt.NoModifier
    QtTest.QTest.keyClick(widget, key, mods)
    G.pump(0.15)


def _focus_desc():
    _QtCore, _QtGui, QtWidgets = _qt()
    w = QtWidgets.QApplication.focusWidget()
    if w is None:
        return None, ""
    text = ""
    for attr in ("text", "title"):
        f = getattr(w, attr, None)
        if callable(f):
            try:
                text = f()
            except Exception:
                text = ""
            break
    chain, p = [], w.parentWidget()
    while p is not None and len(chain) < 4:
        chain.append(p.objectName() or type(p).__name__)
        p = p.parentWidget()
    return w, "%s %r in %s" % (type(w).__name__, (text or w.objectName())[:30], "/".join(chain))


def _tab_until(target_test, start, limit=60):
    """Tabulation réelle depuis ``start`` jusqu'à un widget qui passe ``target_test`` ; liste des étapes."""
    QtCore, _QtGui, _QtWidgets = _qt()
    start.setFocus(QtCore.Qt.TabFocusReason)
    G.pump(0.1)
    seen = []
    for _i in range(limit):
        w, desc = _focus_desc()
        seen.append(desc)
        if w is not None and target_test(w):
            return w, seen
        _press(w if w is not None else start, QtCore.Qt.Key_Tab)
    return None, seen


def _active(mw):
    _QtCore, _QtGui, QtWidgets = _qt()
    if QtWidgets.QApplication.activeWindow() is not mw:
        mw.activateWindow()
        G.pump(0.3)
    return QtWidgets.QApplication.activeWindow() is mw


def scenario_keyboard(scenario, files, tmp):
    from cam2027.gui import opeditor

    QtCore, _QtGui, QtWidgets = _qt()
    window_size()
    s = _shell()
    mw = s.mw
    proj = G.new_project(scenario, "T2 keyboard")
    if proj is None:
        return
    G.driver.open_files.append(files["step"])
    G.run_command(scenario, "CAM2027_ImportModel")
    G.run_command(scenario, "CAM2027_StockFixture")
    for kind in ("contour2027", "offsetpocket"):
        add_operation(scenario, kind)
    proj = G.project()
    doc = proj.doc
    # raccourcis et tabulation : seulement dans la fenêtre active (deux instances lancées ensemble : l'autre a la
    # main, Windows refuse de la lui prendre)
    mw.raise_()
    mw.activateWindow()
    G.pump(0.5)
    if QtWidgets.QApplication.activeWindow() is not mw:
        G.log("  T2 keyboard: SKIPPED, the main window is not the active window (%s)" % QtWidgets.QApplication.activeWindow())
        FreeCAD.closeDocument(doc.Name)
        return
    # Ctrl+1…4 depuis la vue 3D, depuis le navigateur
    for origin_name, origin in (("3D view", mw.centralWidget()), ("navigator", s.navigator)):
        for i, key in enumerate(("prepare", "draw", "machine", "verify")):
            origin.setFocus(QtCore.Qt.OtherFocusReason)
            _press(origin, getattr(QtCore.Qt, "Key_%d" % (i + 1)), QtCore.Qt.ControlModifier)
            if s.space != key:
                G.problem(scenario, "T2 keyboard: Ctrl+%d from the %s gives %s instead of %s" % (i + 1, origin_name, s.space, key))
    # tabulation dans le navigateur de chaque espace : chaque bouton visible atteint
    for i, key in enumerate(("prepare", "draw", "machine", "verify")):
        s.show_space(key, user=True)
        G.pump(0.3)
        page = s.navigator.pages[key]
        wanted = [b for b in page.findChildren(QtWidgets.QAbstractButton) if b.isVisible() and b.isEnabled()]
        reached = set()
        first = next((b for b in wanted), None)
        if first is None:
            continue
        first.setFocus(QtCore.Qt.TabFocusReason)
        G.pump(0.1)
        lost = not _active(mw)
        for _j in range(len(wanted) * 2 + 20):
            w = QtWidgets.QApplication.focusWidget()
            lost = lost or QtWidgets.QApplication.activeWindow() is not mw
            if w is None:  # plus de focus du tout : la fenêtre n'a plus la main
                lost = True
                break
            for b in wanted:
                if b is w:
                    reached.add(id(b))
            _press(w, QtCore.Qt.Key_Tab)
        missing = [b.text() or b.toolTip()[:30] for b in wanted if id(b) not in reached]
        G.log("  T2 keyboard %s: %d/%d buttons reached by Tab" % (key, len(wanted) - len(missing), len(wanted)))
        if missing and lost:
            G.log("  T2 keyboard %s: window no longer active (another window took the focus), Tab check skipped" % key)
        elif missing:
            G.problem(scenario, "T2 keyboard: Tab never reaches in %s: %s" % (key, missing[:8]))
    # Usiner : flèches dans la liste, ouvrir l'opération au clavier
    s.show_space("machine", user=True)
    tree = s.navigator.tree
    tree.setFocus(QtCore.Qt.TabFocusReason)
    tree.setCurrentItem(None)
    G.pump(0.1)
    _press(tree, QtCore.Qt.Key_Down)
    if tree.currentItem() is None:
        _press(tree, QtCore.Qt.Key_Home)
    item = tree.currentItem()
    if item is None:
        G.problem(scenario, "T2 keyboard: arrows do not select an operation in the list")
        return
    opened = None
    G.log("  T2 keyboard: current %r, %d selected" % (item.text(0), len(tree.selectedItems())))
    changes = []
    focused = []

    def on_focus(old, new):  # qui déplace le focus (pile Python au moment du changement)
        focused.append(new)
        st = traceback.extract_stack()[-7:-1]
        changes.append("%s -> %s @ %s" % (type(old).__name__ if old is not None else None,
                                          type(new).__name__ if new is not None else None,
                                          " <- ".join("%s:%s" % (os.path.basename(f.filename), f.lineno) for f in reversed(st))))

    QtWidgets.QApplication.instance().focusChanged.connect(on_focus)
    for name, key in (("Enter", QtCore.Qt.Key_Return), ("F2", QtCore.Qt.Key_F2)):  # Espace coche / décoche
        tree.setFocus(QtCore.Qt.OtherFocusReason)
        _press(tree, key)
        G.pump(0.3)
        if isinstance(s.inspector.page, opeditor.OperationEditor):
            opened = name
            break
    G.pump(0.5)
    QtWidgets.QApplication.instance().focusChanged.disconnect(on_focus)
    G.log("  T2 keyboard: operation opened by %s; focus changes: %s" % (opened, changes[:8]))
    if opened != "Enter":
        G.problem(scenario, "T2 keyboard: Enter on a selected operation does not open its editor (opened by %s)" % opened)
    if not isinstance(s.inspector.page, opeditor.OperationEditor):
        # le bouton Modifier reste au clavier : Tab jusqu'à lui puis Espace
        btn = s.navigator.buttons["edit"]
        w, seen = _tab_until(lambda w: w is btn, tree, 20)
        if w is None:
            G.problem(scenario, "T2 keyboard: Edit button not reached from the list: %s" % seen[-6:])
            return
        _press(w, QtCore.Qt.Key_Space)
        G.pump(0.3)
    ed = s.inspector.page
    if not isinstance(ed, opeditor.OperationEditor):
        G.problem(scenario, "T2 keyboard: no way to open the editor with the keyboard")
        return
    # le nom a le focus : taper, Ctrl+Entrée applique
    first = ed.first_field()
    timeline = []
    for _i in range(6):
        timeline.append(_focus_desc()[1][:60])
        G.pump(0.1)
    G.log("  T2 keyboard: editor first field %s, focus timeline %s" % (type(first).__name__, timeline))
    w, desc = _focus_desc()
    if not any(f is ed.name for f in focused) and not _active(mw):
        G.log("  T2 keyboard: window not active, editor focus not checked (%s)" % desc)
    elif not any(f is ed.name for f in focused):
        G.problem(scenario, "T2 keyboard: editor opens with focus on %s instead of the name" % desc)
    elif w is not ed.name:
        # le nom a eu le focus ; une réactivation de la fenêtre (autre fenêtre au premier plan) l'a rendu à la
        # vue 3D (zone MDI de FreeCAD) : pas un défaut de l'ouverture
        G.log("  T2 keyboard: name had the focus, then window activation moved it to %s" % desc)
    if w is not ed.name:
        ed.name.setFocus(QtCore.Qt.OtherFocusReason)
    op_name = ed.op.Name
    before = b3().doc_state(doc, derived=False)
    from PySide6 import QtTest

    QtTest.QTest.keyClick(ed.name, QtCore.Qt.Key_End)
    QtTest.QTest.keyClicks(ed.name, " kbd")
    G.pump(0.1)
    _press(ed.name, QtCore.Qt.Key_Return, QtCore.Qt.ControlModifier)
    G.pump(0.3)
    if not doc.getObject(op_name).Label.endswith(" kbd"):
        G.problem(scenario, "T2 keyboard: Ctrl+Enter did not apply the new name (%r)" % doc.getObject(op_name).Label)
    shot(scenario, "editor-keyboard")
    # Ctrl+Z / Ctrl+Y au clavier (vue 3D)
    after = b3().doc_state(doc, derived=False)
    view = mw.centralWidget()
    n0 = doc.UndoCount
    # une vraie touche va au widget qui a le focus (le champ Nom de la page, rendu par N5 après Alt+Tab)
    focus_target = QtWidgets.QApplication.focusWidget() or FreeCADGui.getMainWindow()
    _press(focus_target, QtCore.Qt.Key_Z, QtCore.Qt.ControlModifier)
    G.pump(0.3)
    if doc.UndoCount == n0:
        G.problem(scenario, "T2 keyboard: Ctrl+Z did nothing (undo count %d)" % n0)
    elif b3().state_diff(before, b3().doc_state(doc, derived=False)):
        G.problem(scenario, "T2 keyboard: Ctrl+Z did not undo the rename: %s" % b3().state_diff(before, b3().doc_state(doc, derived=False)))
    _press(QtWidgets.QApplication.focusWidget() or FreeCADGui.getMainWindow(), QtCore.Qt.Key_Y, QtCore.Qt.ControlModifier)
    G.pump(0.3)
    if b3().state_diff(after, b3().doc_state(doc, derived=False)):
        G.problem(scenario, "T2 keyboard: Ctrl+Y did not redo the rename")
    # Échap ferme l'éditeur
    ed = s.inspector.page
    if isinstance(ed, opeditor.OperationEditor):
        ed.name.setFocus(QtCore.Qt.OtherFocusReason)
        _press(ed.name, QtCore.Qt.Key_Escape)
        G.pump(0.3)
        if s.inspector.page is ed:
            G.problem(scenario, "T2 keyboard: Esc does not close the operation editor")
    # Alt+Bas : l'opération descend ; Suppr : supprimée
    order0 = [o.Name for o in G.project().operations()]
    tree = s.navigator.tree
    tree.setFocus(QtCore.Qt.OtherFocusReason)
    tree.setCurrentItem(tree.topLevelItem(0))
    G.pump(0.1)
    _press(tree, QtCore.Qt.Key_Down, QtCore.Qt.AltModifier)
    G.pump(0.3)
    order1 = [o.Name for o in G.project().operations()]
    if len(order0) >= 2 and order1 == order0:
        G.problem(scenario, "T2 keyboard: Alt+Down did not move the operation")
    n = len(order1)
    tree = s.navigator.tree
    tree.setFocus(QtCore.Qt.OtherFocusReason)
    tree.setCurrentItem(tree.topLevelItem(0))
    G.pump(0.1)
    objects = len(doc.Objects)
    _press(tree, QtCore.Qt.Key_Delete)
    G.pump(0.5)
    if len(G.project().operations()) == n:
        G.problem(scenario, "T2 keyboard: Delete key does nothing on a selected operation")
    else:
        G.log("  T2 keyboard: Delete removed 1 operation and %d document objects" % (objects - len(doc.Objects)))
        if doc.UndoCount and doc.UndoNames and doc.UndoNames[0] != G.tr("Delete"):
            G.problem(scenario, "T2 keyboard: Delete went through %r instead of the project's Delete" % doc.UndoNames[0])
    shot(scenario, "keyboard-end")
    FreeCAD.closeDocument(doc.Name)
    G.pump(0.3)


class _StandaloneLayout(object):
    """Disposition du logiciel Fraiz (arbre « Modèle », panneau « Tâches » et barres FreeCAD rangés) dans un
    FreeCAD lancé par ``freecad.exe -M`` : ``is_standalone`` vrai le temps du scénario, disposition par défaut
    reposée à l'entrée et à la sortie. ``CAM2027_T2_STANDALONE=0`` : disposition de l'atelier dans FreeCAD."""

    def __enter__(self):
        from cam2027.gui import standalone

        self.mod = standalone
        self.saved = standalone.is_standalone
        self.on = os.environ.get("CAM2027_T2_STANDALONE", "1") != "0" and not standalone.is_standalone()
        if self.on:
            standalone.is_standalone = lambda: True
            _shell().standalone = True
            standalone.reset_layout()
            standalone.tidy_task_dock()  # dans le logiciel, une horloge le fait (install_task_dock_tidier)
            G.pump(0.6)
        return self

    def __exit__(self, *_exc):
        if self.on:
            self.mod.is_standalone = self.saved
            _shell().standalone = False
            self.mod.reset_layout()
            G.pump(0.3)
        return False


class _ModalWatch(object):
    """Boîte modale imprévue (non pilotée : celles de FreeCAD, d'un module tiers) : signalée puis refusée, au lieu
    de geler le scénario (vu au premier import DXF : « Importation des fichiers DXF » de Draft)."""

    def __init__(self, scenario):
        self.scenario = scenario

    def _check(self):
        _QtCore, _QtGui, QtWidgets = _qt()
        w = QtWidgets.QApplication.activeModalWidget()
        if w is None or isinstance(w, QtWidgets.QProgressDialog):  # progression d'un calcul : la sienne
            return
        title = w.windowTitle()
        G.problem(self.scenario, "T2 unexpected modal dialog %r (%s) closed by the driver" % (title, type(w).__name__))
        try:
            w.grab().save(os.path.join(G.OUT, "t2", "modal_%s.png" % "".join(c if c.isalnum() else "_" for c in title)[:30]))
        except Exception:
            pass
        if hasattr(w, "reject"):
            w.reject()
        else:
            w.close()

    def __enter__(self):
        QtCore, _QtGui, _QtWidgets = _qt()
        self.timer = QtCore.QTimer()
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self._check)
        self.timer.start()
        return self

    def __exit__(self, *_exc):
        self.timer.stop()
        return False


def scenario_welcome_buttons(scenario):
    """Sans document, la page d'accueil seule propose Nouveau projet / Ouvrir : pas de doublon dans le navigateur.
    Avec un document sans projet Fraiz, les boutons du navigateur reviennent."""
    from cam2027.gui import welcome

    page = welcome.install()
    nav = _shell().navigator
    for name in list(FreeCAD.listDocuments()):
        FreeCAD.closeDocument(name)
    if page is not None:
        page._follower.area.closeAllSubWindows()  # hors distribution : page Start de FreeCAD encore ouverte
    G.pump(0.5)
    if page is not None:
        page._follower.update()  # posée en cours de session : pas encore de changement de fenêtre suivi
    nav.refresh()
    G.pump(0.3)
    if page is None or page.isHidden():  # isHidden : les scénarios tournent avant l'affichage de la fenêtre
        G.problem(scenario, "T2 welcome page not shown without a document")
    if nav.start_row.isVisibleTo(nav):
        G.problem(scenario, "T2 New project / Open shown twice: welcome page and navigator")
    doc = FreeCAD.newDocument("T2_plain")
    G.pump(0.5)
    nav.refresh()
    G.pump(0.3)
    if not nav.start_row.isVisibleTo(nav):
        G.problem(scenario, "T2 document without a Fraiz project: navigator offers no New project / Open")
    FreeCAD.closeDocument(doc.Name)
    G.pump(0.5)
    if nav.start_row.isVisibleTo(nav):
        G.problem(scenario, "T2 last document closed: navigator buttons back next to the welcome page")
    G.log("  welcome page %s, navigator start buttons %s" % (page is not None and not page.isHidden(),
                                                              nav.start_row.isVisibleTo(nav)))


def scenario_task_overlay(scenario):
    """Profil avec le panneau Tâches en superposition FreeCAD : son cadre vide restait par-dessus la vue 3D. Le
    nettoyeur du panneau le remet à sa place."""
    QtCore, QtGui, QtWidgets = _qt()
    from cam2027.gui import standalone

    mw = FreeCADGui.getMainWindow()
    dock = mw.findChild(QtWidgets.QDockWidget, "Tasks")
    timer = standalone._task_timer
    if timer is not None:
        timer.stop()  # le nettoyeur périodique ne doit pas défaire la mise en place
    try:
        dock.show()  # FreeCAD ne met en superposition que les panneaux visibles
        G.pump(0.3)
        FreeCADGui.runCommand("Std_DockOverlayAll")  # tous les panneaux en superposition, comme le profil fautif
        G.pump(0.3)
        if not standalone._in_overlay(dock):
            FreeCADGui.runCommand("Std_DockOverlayAll")  # une superposition existait déjà : la bascule l'a vidée
            G.pump(0.3)
        if not standalone._in_overlay(dock):
            G.problem(scenario, "T2 setup: Tasks panel not put in overlay by Std_DockOverlayAll")
            return
    finally:
        if timer is not None:
            timer.start()
    standalone.tidy_task_dock()
    G.pump(0.5)
    left = [w.objectName() for w in mw.findChildren(QtWidgets.QWidget)
            if w.metaObject().className() == "Gui::OverlayTabWidget" and w.count()]
    if standalone._in_overlay(dock) or left:
        G.problem(scenario, "T2 panels still in overlay over the 3D view: %s" % left)
    G.log("  Tasks in overlay after tidy: %s, overlays with panels %s" % (standalone._in_overlay(dock), left))


def scenario_qt_messages(scenario):
    """Fermeture du simulateur : « wglMakeCurrent() failed » de Qt n'arrive plus dans le rapport (journal
    seulement) ; les autres avertissements Qt y arrivent toujours."""
    QtCore, QtGui, QtWidgets = _qt()
    from cam2027.gui import standalone

    seen = []
    forward = standalone._forward
    standalone._forward = lambda kind, text: seen.append((kind, text.strip()))
    try:
        standalone.install_qt_message_filter()
        QtCore.qWarning("QWindowsGLContext::makeCurrent: wglMakeCurrent() failed (Le format pixel n'est pas valide.)")
        QtCore.qWarning("T2 other Qt warning")
    finally:
        standalone._forward = forward
    kinds = dict((text, kind) for kind, text in seen)
    gl = [k for t, k in kinds.items() if "wglMakeCurrent" in t]
    if gl != ["log"]:
        G.problem(scenario, "T2 simulator GL message not kept out of the report: %s" % seen)
    if kinds.get("T2 other Qt warning") != "warning":
        G.problem(scenario, "T2 other Qt warnings no longer reach the report: %s" % seen)
    G.log("  Qt messages relayed: %s" % seen)


def scenario_check_view(scenario):
    """Résultat du contrôle matière lisible : pièce et parcours masqués (le brut simulé dessiné par-dessus rendait
    la vue illisible), rendus à la sortie de l'espace Vérifier et exporter, résultat alors masqué."""
    import Part
    from cam2027.gui import commands, shell

    doc = FreeCAD.newDocument("T2_check_view")
    part = doc.addObject("Part::Feature", "Part")
    part.Shape = Part.makeBox(10, 10, 5)
    hidden_before = doc.addObject("Part::Feature", "Hidden")
    hidden_before.Shape = Part.makeBox(1, 1, 1)
    sim = doc.addObject("Part::Feature", "CAM2027SimStock")
    sim.Shape = Part.makeBox(10, 10, 4)
    doc.recompute()
    G.pump(0.3)
    hidden_before.ViewObject.Visibility = False
    try:
        commands._hide_for_check(doc, ["CAM2027SimStock"])
        if part.ViewObject.Visibility or not sim.ViewObject.Visibility:
            G.problem(scenario, "T2 after the material check: part shown %s, simulated stock shown %s" % (
                part.ViewObject.Visibility, sim.ViewObject.Visibility))
        shell.show_space("machine")
        G.pump(0.3)
        if not part.ViewObject.Visibility or sim.ViewObject.Visibility or hidden_before.ViewObject.Visibility:
            G.problem(scenario, "T2 leaving Verify: part %s, simulated stock %s, object hidden by the user %s" % (
                part.ViewObject.Visibility, sim.ViewObject.Visibility, hidden_before.ViewObject.Visibility))
    finally:
        FreeCAD.closeDocument(doc.Name)


def scenario_task_tab_raised(scenario):
    """Navigateur et Tâche rangés en onglets : « Régler… » (brut, machine) ou « Ajouter une opération » met l'onglet
    Tâche devant (avant : la page s'ouvrait derrière l'onglet Navigateur, il fallait cliquer sur Tâche)."""
    QtCore, QtGui, QtWidgets = _qt()
    import Part
    from cam2027.gui import addop, inspector, preparepages, shell
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    s = shell.shell()
    mw = FreeCADGui.getMainWindow()

    def front_tab():
        titles = {s.nav_dock.windowTitle(), s.insp_dock.windowTitle()}
        for bar in mw.findChildren(QtWidgets.QTabBar):
            texts = {bar.tabText(i) for i in range(bar.count())}
            if titles <= texts:
                return bar.tabText(bar.currentIndex())
        return None

    proj = Project.create("T2_tabs", starter_library())
    FreeCADGui.ActiveDocument = FreeCADGui.getDocument(proj.doc.Name)
    part = proj.doc.addObject("Part::Feature", "Part")
    part.Shape = Part.makeBox(60, 40, 10)
    proj.doc.recompute()
    proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
    hook, inspector.page_hook = inspector.page_hook, None  # le pilote des scénarios interceptait les pages
    try:
        s.nav_dock.show()
        s.insp_dock.show()
        mw.tabifyDockWidget(s.nav_dock, s.insp_dock)
        G.pump(0.3)
        if front_tab() is None:
            G.problem(scenario, "T2 setup: Navigator and Task not tabbed")
            return
        for name, opener in (("stock", lambda: preparepages.open_stock(proj)),
                             ("machine", lambda: preparepages.open_machine(proj)),
                             ("add operation", lambda: addop.open_page(proj))):
            s.inspector.release()
            s.nav_dock.setFloating(False)
            s.insp_dock.setFloating(False)
            s.nav_dock.show()
            s.insp_dock.show()
            mw.tabifyDockWidget(s.nav_dock, s.insp_dock)  # disposition de l'utilisateur, quel que soit l'ordre des scénarios
            s.nav_dock.raise_()
            G.pump(0.3)
            if front_tab() != s.nav_dock.windowTitle():
                G.problem(scenario, "T2 setup: Navigator tab not in front before the %s page (%s)" % (name, front_tab()))
                continue
            opener()
            G.pump(0.3)
            alone = front_tab() is None and s.nav_dock.isHidden() and not s.insp_dock.isHidden()  # fenêtre étroite
            if front_tab() != s.insp_dock.windowTitle() and not alone:
                G.problem(scenario, "T2 %s page opened behind the %s tab" % (name, front_tab()))
        s.inspector.release()
    finally:
        inspector.page_hook = hook
        FreeCAD.closeDocument(proj.doc.Name)
        G.pump(0.3)


def scenario_apply_compute_closes(scenario):
    """« Appliquer et calculer » : le parcours est calculé et la page de l'opération se ferme (avant : elle restait
    ouverte, il fallait cliquer sur Fermer)."""
    import Part
    from cam2027.gui import inspector, opeditor
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    lib = starter_library()
    proj = Project.create("T2_apply_close", lib)
    FreeCADGui.ActiveDocument = FreeCADGui.getDocument(proj.doc.Name)
    part = proj.doc.addObject("Part::Feature", "Part")
    part.Shape = Part.makeBox(60, 40, 10)
    proj.doc.recompute()
    job = proj.create_job([part], stock={"kind": "box_margins", "xy": 4.0, "z_top": 1.0, "z_bottom": 0.0})
    endmill = lib.search(tool_type="endmill")[0]
    asm = lib.assemblies_for_tool(endmill.id)[0]
    op, _rec = proj.add_operation("profile", "Contour", asm.id, endmill.presets[0].id,
                                  base=[(job.Model.Group[0], [])], params={"FinalDepth": 0.0})
    hook, inspector.page_hook = inspector.page_hook, None
    try:
        ed = opeditor.open_editor(proj, op)
        G.pump(0.3)
        ed.name.setText("Contour bis")
        ed.primary_button.click()
        G.pump(0.5)
        if not ed.is_done():
            G.problem(scenario, "T2 Apply and compute left the operation page open: %s" % ed.status.text())
        if op.Label != "Contour bis" or not op.Path.Commands:
            G.problem(scenario, "T2 Apply and compute: label %r, %d commands" % (op.Label, len(op.Path.Commands)))
    finally:
        inspector.page_hook = hook
        FreeCAD.closeDocument(proj.doc.Name)
        G.pump(0.3)


def _run(scenario, fn):
    try:
        with _StandaloneLayout(), _ModalWatch(scenario):
            fn()
    except Exception:
        G.problem(scenario, "scenario crashed:\n%s" % traceback.format_exc())


def scenarios(h, files, tmp):
    global G
    import types

    G = types.SimpleNamespace(**h)
    return (
        ("t2-journey", lambda: _run("t2-journey", lambda: scenario_journey("t2-journey", files, tmp))),
        ("t2-imports", lambda: _run("t2-imports", lambda: scenario_imports("t2-imports", files, tmp))),
        ("t2-keyboard", lambda: _run("t2-keyboard", lambda: scenario_keyboard("t2-keyboard", files, tmp))),
        ("t2-welcome-buttons", lambda: _run("t2-welcome-buttons", lambda: scenario_welcome_buttons("t2-welcome-buttons"))),
        ("t2-task-overlay", lambda: _run("t2-task-overlay", lambda: scenario_task_overlay("t2-task-overlay"))),
        ("t2-qt-messages", lambda: _run("t2-qt-messages", lambda: scenario_qt_messages("t2-qt-messages"))),
        ("t2-check-view", lambda: _run("t2-check-view", lambda: scenario_check_view("t2-check-view"))),
        ("t2-task-tab", lambda: _run("t2-task-tab", lambda: scenario_task_tab_raised("t2-task-tab"))),
        ("t2-apply-close", lambda: _run("t2-apply-close", lambda: scenario_apply_compute_closes("t2-apply-close"))),
    )
