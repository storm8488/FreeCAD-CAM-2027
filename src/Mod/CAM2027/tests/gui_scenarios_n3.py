# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénario d'interface du flux N3 (page de réglage du parcours par blocs, façon Aspire), appelé par
``gui_scenarios.py``.

``n3-editor-blocks``, comme l'utilisateur : projet, import, brut ; « Ajouter une opération » en blocs à
pictogramme (résultat, stratégie, outil, nom) ; l'éditeur ouvert dans le vrai panneau de tâche pour un contour,
une poche et une finition 3D : blocs dans l'ordre de la capture (Outil, Profondeurs, Limite d'usinage, Surcote,
Stratégie, Descente en rampe, Dégagement Z, Nom), un pictogramme par bloc, seulement les blocs qui ont un sens
pour la stratégie, réglages avancés repliés ; limite d'usinage changée (brut / modèle) et appliquée, Ctrl+Z /
Ctrl+Y suivis par la page ; clavier (nom tapé, Ctrl+Entrée, Entrée dans un champ, Échap) ; chaque opération
rouverte sans modification en attente et appliquée sans rien changer ; textes traduits ; aucun défilement
horizontal à la largeur du panneau. Captures ``screenshots/n3/``.
"""

import json
import os
import re

import FreeCAD
import FreeCADGui

SCALE = os.environ.get("QT_SCALE_FACTOR", "1")
_TAG = re.compile(r"<[^>]+>")

#: ordre des blocs de la capture (clé interne -> titre anglais)
BLOCK_ORDER = ("tool", "depths", "limit", "allowance", "strategy", "thread", "ramp", "clearance", "name", "advanced")


def _shot(h, widget, name):
    from cam2027 import i18n

    out = os.path.join(h["OUT"], "n3")
    os.makedirs(out, exist_ok=True)
    widget.grab().save(os.path.join(out, "%s_x%s_%s.png" % (i18n.language(), SCALE, name)))


def _catalog(h):
    path = os.path.join(h["MOD"], "cam2027", "i18n", "fr.json")
    with open(path, "r", encoding="utf-8") as fp:
        return {k: v for k, v in json.load(fp).items() if not k.startswith("_")}


def _visible_texts(root):
    from PySide import QtWidgets

    out = []
    for w in [root] + list(root.findChildren(QtWidgets.QWidget)):
        try:
            if not w.isVisible():
                continue
        except RuntimeError:
            continue
        texts = []
        if isinstance(w, QtWidgets.QLabel):
            texts.append(w.text())
        elif isinstance(w, QtWidgets.QAbstractButton):
            texts.append(w.text())
        elif isinstance(w, QtWidgets.QGroupBox):
            texts.append(w.title())
        elif isinstance(w, QtWidgets.QComboBox):
            texts.extend(w.itemText(i) for i in range(w.count()))
        for t in texts:
            t = _TAG.sub("", t or "").replace("&amp;", "&").replace("&nbsp;", " ").strip()
            if t and any(c.isalpha() for c in t):
                out.append((type(w).__name__, t))
    return out


def _language_check(h, scenario, root, where):
    """Français : aucune clé anglaise traduisible affichée telle quelle ; anglais : aucune traduction française."""
    from cam2027 import i18n

    cat = _catalog(h)
    french_values = {v for k, v in cat.items() if v != k} - set(cat)
    lang = i18n.language()
    bad = set()
    for cls, text in _visible_texts(root):
        for piece in [text] + [p.strip() for p in text.split("·")]:
            if lang == "fr" and piece in cat and cat[piece] != piece and piece not in set(cat.values()):
                bad.add("%s %r" % (cls, piece[:50]))
            elif lang == "en" and piece in french_values:
                bad.add("%s %r" % (cls, piece[:50]))
    if bad:
        h["problem"](scenario, "N3 %s at %s: %s" % ("untranslated English text" if lang == "fr" else "French text in English",
                                                   where, "; ".join(sorted(bad)[:8])))


def _check_blocks(h, scenario, ed, kind, expected, absent):
    """Blocs présents dans l'ordre de la capture, pictogramme sur chacun, blocs attendus / absents."""
    from PySide import QtWidgets

    problem, log = h["problem"], h["log"]
    blocks = getattr(ed, "blocks", None)
    if not blocks:
        problem(scenario, "N3 %s: the editor has no blocks (ed.blocks)" % kind)
        return
    keys = [k for k in blocks if blocks[k].isVisibleTo(ed)]
    log("  N3 %s blocks: %s" % (kind, keys))
    order = [BLOCK_ORDER.index(k) for k in keys if k in BLOCK_ORDER]
    if order != sorted(order):
        problem(scenario, "N3 %s: blocks out of the capture order: %s" % (kind, keys))
    for k in expected:
        if k not in keys:
            problem(scenario, "N3 %s: block %r missing" % (kind, k))
    for k in absent:
        if k in keys:
            problem(scenario, "N3 %s: block %r shown although it has no meaning for this strategy" % (kind, k))
    for k in keys:
        pic = getattr(blocks[k], "pictogram", None)
        if pic is None or pic.pixmap() is None or pic.pixmap().isNull():
            problem(scenario, "N3 %s: block %r has no pictogram" % (kind, k))
        if not blocks[k].title_text:
            problem(scenario, "N3 %s: block %r has no title" % (kind, k))
    adv = blocks.get("advanced")
    if adv is not None and adv.expanded():
        problem(scenario, "N3 %s: the advanced settings open by default" % kind)
    # aucun défilement horizontal, chaque bloc tient dans la largeur du panneau
    area = ed.scroll_area
    if area.horizontalScrollBar().maximum() > 0:
        wide = sorted(((w.minimumSizeHint().width(), type(w).__name__, (getattr(w, "text", lambda: "")() or "")[:40])
                       for w in area.widget().findChildren(QtWidgets.QWidget) if w.isVisible()), reverse=True)[:4]
        problem(scenario, "N3 %s: horizontal scroll needed (%d px) in a %d px panel; widest: %s"
                % (kind, area.horizontalScrollBar().maximum(), ed.width(), wide))
    view_w = area.viewport().width()
    for k in keys:
        if blocks[k].width() > view_w + 2:
            problem(scenario, "N3 %s: block %r is %d px wide for a %d px viewport" % (kind, k, blocks[k].width(), view_w))
    fields = [w for w in ed.findChildren(QtWidgets.QWidget)
              if isinstance(w, (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox, QtWidgets.QLineEdit)) and w.isVisible()
              and w.mapTo(area.viewport(), w.rect().topRight()).x() > view_w + 2]
    if fields:
        problem(scenario, "N3 %s: %d fields stick out of the panel on the right" % (kind, len(fields)))


def _press(widget, key, modifier=None):
    from PySide6 import QtTest
    from PySide import QtCore

    QtTest.QTest.keyClick(widget, key, modifier or QtCore.Qt.NoModifier)


def scenario_blocks(h, scenario, files):
    from PySide import QtCore, QtWidgets
    from cam2027.gui import inspector, opeditor, shell
    from cam2027.project.operations import read_params

    tr, log, problem, pump = h["tr"], h["log"], h["problem"], h["pump"]
    proj = h["new_project"](scenario, "N3 blocks")
    if proj is None:
        return
    h["driver"].open_files.append(files["step"])
    h["run_command"](scenario, "CAM2027_ImportModel")
    h["run_command"](scenario, "CAM2027_StockFixture")
    s = shell.shell()

    # -- « Ajouter une opération » en blocs -----------------------------------------------------------------
    def add_page(page):
        blocks = getattr(page, "blocks", None)
        if not blocks:
            problem(scenario, "N3 Add operation has no blocks (page.blocks)")
        else:
            keys = list(blocks)
            log("  N3 add page blocks: %s" % keys)
            for k in ("result", "strategy", "tool", "name"):
                if k not in keys:
                    problem(scenario, "N3 Add operation: block %r missing" % k)
            for k in keys:
                pic = getattr(blocks[k], "pictogram", None)
                if pic is None or pic.pixmap() is None or pic.pixmap().isNull():
                    problem(scenario, "N3 Add operation: block %r has no pictogram" % k)
        if not page.select_strategy("contour2027"):
            problem(scenario, "N3 Add operation: contour2027 not selectable")
        _language_check(h, scenario, page, "add operation")
        _shot(h, page, "0-add-operation")
        _shot(h, page.scroll_area.widget(), "0-add-operation-full")
        return True

    h["driver"].handlers[tr("Add operation")] = add_page
    h["run_command"](scenario, "CAM2027_AddOperation")
    h["accept_open_editors"](scenario)
    for kind in ("offsetpocket", "surface3d", "millface"):
        FreeCADGui.Selection.clearSelection()
        h["driver"].handlers[tr("Add operation")] = lambda dlg, k=kind: (h["combo_select"](h["find_combo_with"](dlg, k), k), True)[1]
        h["run_command"](scenario, "CAM2027_AddOperation")
        h["accept_open_editors"](scenario)
    proj = h["project"]()
    by_kind = {}
    for o in proj.operations():
        base = proj.base_operation(o)
        by_kind.setdefault(proj.registry.get(base.Name, {}).get("kind"), base)
    log("  N3 operations: %s" % sorted(by_kind))
    if "contour2027" not in by_kind or "surface3d" not in by_kind:
        problem(scenario, "N3 operations missing: %s" % sorted(by_kind))
        return

    # -- éditeur dans le vrai panneau : blocs par stratégie ----------------------------------------------------
    hook, inspector.page_hook = inspector.page_hook, None
    try:
        expectations = {
            "contour2027": (("tool", "depths", "limit", "allowance", "strategy", "ramp", "clearance", "name", "advanced"), ("thread",)),
            "offsetpocket": (("tool", "depths", "limit", "allowance", "strategy", "ramp", "clearance", "name", "advanced"), ("thread",)),
            "surface3d": (("tool", "depths", "limit", "strategy", "clearance", "name", "advanced"), ("thread", "ramp")),
            "millface": (("tool", "depths", "limit", "strategy", "clearance", "name", "advanced"), ("thread",)),
        }
        for kind, (expected, absent) in expectations.items():
            op = by_kind.get(kind)
            if op is None:
                continue
            ed = opeditor.open_editor(proj, op)
            pump(0.4)
            if s.inspector.page is not ed:
                problem(scenario, "N3 %s: editor not shown in the task panel" % kind)
                ed.done(0)
                continue
            _check_blocks(h, scenario, ed, kind, expected, absent)
            if ed.has_unsaved_changes():
                problem(scenario, "N3 %s: the editor opens with pending changes" % kind)
            names = sorted(ed.widgets)
            # chaque paramètre de la stratégie présent sur l'opération a son champ (scénarios, scripts)
            from cam2027.project.operations import STRATEGIES
            missing = [n for n in STRATEGIES[kind]["params"] if n in op.PropertiesList and n not in ed.widgets]
            if missing:
                problem(scenario, "N3 %s: parameters without a field: %s" % (kind, missing))
            # Ouvrir puis appliquer sans rien toucher ne change rien à l'opération
            before = read_params(op, names)
            base_before = [(o.Name, tuple(subs)) for o, subs in (op.Base or [])]
            if not ed.apply():
                problem(scenario, "N3 %s: apply without a change failed: %s" % (kind, ed.status.text()[:200]))
            after = read_params(op, names)
            changed = {n: (before.get(n), after.get(n)) for n in names if before.get(n) != after.get(n)}
            if changed:
                problem(scenario, "N3 %s: apply without a change altered %s" % (kind, changed))
            if base_before != [(o.Name, tuple(subs)) for o, subs in (op.Base or [])]:
                problem(scenario, "N3 %s: apply without a change altered the geometry" % kind)
            _language_check(h, scenario, ed, "editor %s" % kind)
            _shot(h, ed, "1-editor-%s" % kind)
            _shot(h, ed.scroll_area.widget(), "1-editor-%s-full" % kind)
            if kind == "contour2027":
                adv = ed.blocks.get("advanced")
                if adv is not None:
                    adv.set_expanded(True)
                    pump(0.2)
                    titles = [ed.tabs.tabText(i) for i in range(ed.tabs.count())]
                    for wanted in ("Feeds and speeds", "Entry, exit and tabs", "Strategy settings", "Rest and area"):
                        if tr(wanted) not in titles:
                            problem(scenario, "N3 advanced section %r missing: %s" % (wanted, titles))
                    sub = next((i for i in range(ed.tabs.count()) if ed.tabs.tabText(i) == tr("Entry, exit and tabs")), None)
                    if sub is not None:
                        ed.tabs.setCurrentIndex(sub)
                        pump(0.2)
                        if not ed.tabs.widget(sub).isVisible():
                            problem(scenario, "N3 advanced sub-section does not open from the sections facade")
                    _shot(h, ed.scroll_area.widget(), "2-editor-advanced-full")
                    adv.set_expanded(False)
            ed.done(0)
            pump(0.2)

        # -- limite d'usinage : brut / modèle sur la finition 3D, appliqué, Ctrl+Z / Ctrl+Y ----------------------
        op = by_kind["surface3d"]
        ed = opeditor.open_editor(proj, op)
        pump(0.3)
        limit = getattr(ed, "limit", None)
        if limit is None or "stock" not in limit.radios or "model" not in limit.radios:
            problem(scenario, "N3 surface3d: no machining limit choice model / stock")
            ed.done(0)
        else:
            if limit.current() != "model":
                problem(scenario, "N3 surface3d: limit shown as %r for a whole-model operation" % limit.current())
            limit.select("stock")
            pump(0.1)
            if not ed.has_unsaved_changes():
                problem(scenario, "N3 surface3d: choosing the stock boundary is not seen as a change")
            if not ed.apply():
                problem(scenario, "N3 surface3d: apply with the stock boundary failed: %s" % ed.status.text()[:200])
            elif op.BoundBox != "Stock":
                problem(scenario, "N3 surface3d: BoundBox is %r after choosing the stock boundary" % op.BoundBox)
            _shot(h, ed, "3-editor-limit-stock")
            FreeCADGui.getMainWindow().activateWindow()
            FreeCADGui.runCommand("Std_Undo")
            pump(0.8)
            if op.BoundBox == "Stock":
                problem(scenario, "N3 surface3d: Ctrl+Z did not bring the model boundary back")
            ed = s.inspector.page
            if not isinstance(ed, opeditor.OperationEditor):
                problem(scenario, "N3 surface3d: editor closed by Ctrl+Z")
            elif ed.limit.current() != "model":
                problem(scenario, "N3 surface3d: editor shows %r after Ctrl+Z" % ed.limit.current())
            FreeCADGui.runCommand("Std_Redo")
            pump(0.8)
            if op.BoundBox != "Stock":
                problem(scenario, "N3 surface3d: Ctrl+Y did not bring the stock boundary back")
            ed = s.inspector.page
            if isinstance(ed, opeditor.OperationEditor):
                if ed.limit.current() != "stock":
                    problem(scenario, "N3 surface3d: editor shows %r after Ctrl+Y" % ed.limit.current())
                ed.done(0)
            pump(0.2)

        # -- géométrie choisie : le contour sur une face, limite « sélection » ------------------------------------
        op = by_kind["contour2027"]
        ed = opeditor.open_editor(proj, op)
        pump(0.3)
        limit = getattr(ed, "limit", None)
        if limit is not None and "selected" in limit.radios:
            model = proj.job.Model.Group[0]
            FreeCADGui.Selection.clearSelection()
            FreeCADGui.Selection.addSelection(proj.doc.Name, model.Name, "Face1")
            limit.select("selected")
            limit.take_selection(replace=True)
            pump(0.1)
            if limit.current() != "selected" or not ed.has_unsaved_changes():
                problem(scenario, "N3 contour: taking the 3D selection as the limit is not a pending change")
            ed.revert()
            pump(0.3)
            ed = s.inspector.page
            if isinstance(ed, opeditor.OperationEditor) and (ed.limit.current() != "model" or ed.has_unsaved_changes()):
                problem(scenario, "N3 contour: Discard changes did not bring the whole model back")
        FreeCADGui.Selection.clearSelection()

        # -- clavier : nom tapé, Ctrl+Entrée applique, Entrée dans un champ applique et ferme, Échap ferme ------
        ed = s.inspector.page if isinstance(s.inspector.page, opeditor.OperationEditor) else opeditor.open_editor(proj, op)
        pump(0.3)
        mw = FreeCADGui.getMainWindow()
        mw.raise_()
        mw.activateWindow()
        pump(0.3)
        active = QtWidgets.QApplication.activeWindow() is mw
        if not active:
            log("  N3 keyboard: main window not active, keyboard checks reduced")
        ed.name.setFocus(QtCore.Qt.OtherFocusReason)
        ed.name.end(False)
        from PySide6 import QtTest

        QtTest.QTest.keyClicks(ed.name, " n3")
        _press(ed.name, QtCore.Qt.Key_Return, QtCore.Qt.ControlModifier)
        pump(0.4)
        if not op.Label.endswith(" n3"):
            problem(scenario, "N3 keyboard: Ctrl+Enter did not apply the name (%r)" % op.Label)
        if ed.is_done() or s.inspector.page is not ed:
            problem(scenario, "N3 keyboard: Ctrl+Enter closed the page (it applies and stays)")
            ed = opeditor.open_editor(proj, op)
            pump(0.3)
        spin = ed.widgets["StepDown"][1] if "StepDown" in ed.widgets else None
        if spin is not None:
            spin.setFocus(QtCore.Qt.OtherFocusReason)
            spin.setValue(spin.value() + 0.5)
            wanted = spin.value()
            _press(spin, QtCore.Qt.Key_Return)
            pump(0.8)
            if abs(float(op.StepDown.getValueAs("mm")) - wanted) > 1e-6:
                problem(scenario, "N3 keyboard: Enter in a field did not apply (StepDown %s)" % op.StepDown)
            if s.inspector.page is ed and not ed.is_done():
                problem(scenario, "N3 keyboard: Enter applied but the page stayed open")
        ed = s.inspector.page if isinstance(s.inspector.page, opeditor.OperationEditor) else opeditor.open_editor(proj, op)
        pump(0.3)
        ed.name.setFocus(QtCore.Qt.OtherFocusReason)
        _press(ed.name, QtCore.Qt.Key_Escape)
        pump(0.3)
        if s.inspector.page is ed and not ed.is_done():
            problem(scenario, "N3 keyboard: Esc does not close the editor")
    finally:
        inspector.page_hook = hook
    for e in list(opeditor._open_editors):
        e.done(0)
    log("  messages %s" % h["driver"].take())


def scenarios(h, files, tmp):
    """(nom, fonction) des scénarios N3 pour la boucle de ``gui_scenarios.main``."""
    return (("n3-editor-blocks", lambda: scenario_blocks(h, "n3-editor-blocks", files)),)
