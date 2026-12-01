# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénario d'interface du flux Aspire C (bibliothèque d'outils en fenêtre libre), appelé par ``gui_scenarios.py``.

``aspire-c-choose-tool``, comme l'utilisateur : projet, import, brut, contour ; dans l'éditeur, bloc Outil >
« Choisir… » : la bibliothèque s'ouvre en fenêtre libre non modale (la fenêtre principale reste utilisable),
recherche, outil choisi dans l'arbre par type, préréglage, « Choisir » : l'opération change d'outil et est
recalculée ; la fenêtre est déplacée / redimensionnée, fermée, rouverte par la commande Bibliothèque d'outils
(même place, sans « Choisir ») ; Ctrl+Z rend l'outil d'avant. Captures ``screenshots/aspire-c/``.
"""

import os

import FreeCAD
import FreeCADGui

SCALE = os.environ.get("QT_SCALE_FACTOR", "1")


def _shot(h, widget, name):
    from cam2027 import i18n

    out = os.path.join(h["OUT"], "aspire-c")
    os.makedirs(out, exist_ok=True)
    widget.grab().save(os.path.join(out, "%s_x%s_%s.png" % (i18n.language(), SCALE, name)))


def scenario_choose_tool(h, scenario, files):
    from PySide import QtCore, QtWidgets
    from cam2027.gui import opeditor, panels, toolpicker

    tr, log, problem, pump = h["tr"], h["log"], h["problem"], h["pump"]
    proj = h["new_project"](scenario, "Aspire C")
    if proj is None:
        return
    h["driver"].open_files.append(files["step"])
    h["run_command"](scenario, "CAM2027_ImportModel")
    h["run_command"](scenario, "CAM2027_StockFixture")
    picked = {}

    def add_with_library(page):
        """« Ajouter une opération » : Choisir… > un autre outil adapté > Choisir, puis Créer l'opération."""
        field = page.asm
        win = field.select()
        pump(0.2)
        if win.isModal():
            problem(scenario, "the library opened from Add operation is modal")
        others = [t for t, _lib in toolpicker._all_tools(proj) if field.fits(t) and t.name != field.tool().name]
        if not others:
            return True
        win.focus_tool(others[-1].id)
        win.preset_combo.setCurrentIndex(win.preset_combo.count() - 1)
        picked["tool"], picked["preset"] = others[-1].name, win.preset_combo.currentText()
        if not win.choose():
            problem(scenario, "Choose failed in Add operation: %s" % win.message.text())
        if field.tool().name != others[-1].name:
            problem(scenario, "Add operation tool block not updated by Choose")
        if page.preset.currentText() != picked["preset"]:
            problem(scenario, "Add operation preset not taken from the library (%s)" % page.preset.currentText())
        _shot(h, page, "0-add-operation")
        win.close()
        return True

    h["driver"].handlers[tr("Add operation")] = add_with_library
    h["run_command"](scenario, "CAM2027_AddOperation")
    h["accept_open_editors"](scenario)
    proj = h["project"]()
    if picked:
        rec = proj.registry[proj.base_operation(proj.operations()[0]).Name]
        if proj.library.tool(rec["tool_id"]).name != picked["tool"]:
            problem(scenario, "operation created with %s, chosen %s" % (proj.library.tool(rec["tool_id"]).name, picked["tool"]))
    op = proj.base_operation(proj.operations()[0])
    rec0 = dict(proj.registry[op.Name])
    old_tool = proj.library.tool(rec0["tool_id"])
    ed = opeditor.open_editor(proj, op)
    pump(0.3)
    field = ed.asm_combo
    _shot(h, ed, "1-editor-tool-block")

    # « Choisir… » : fenêtre libre, non modale
    field.select_button.click()
    pump(0.3)
    win = panels.tool_library_window()
    if win is None or not win.isVisible():
        problem(scenario, "Choose... did not open the tool library window")
        return
    if win.isModal() or QtWidgets.QApplication.activeModalWidget() is not None:
        problem(scenario, "the tool library window is modal")
    if isinstance(win, QtWidgets.QDockWidget) or win.parent() is not None and not win.isWindow():
        problem(scenario, "the tool library is not a free window")
    if not win.choose_button.isVisible():
        problem(scenario, "no Choose button when opened from the operation")
    panel = win.widget()
    if not isinstance(getattr(panel, "tree", None), QtWidgets.QTreeWidget) or panel.tree.topLevelItemCount() == 0:
        problem(scenario, "the library shows no tree of tools by type")
        return
    groups = [panel.tree.topLevelItem(i).text(0) for i in range(panel.tree.topLevelItemCount())]
    log("  type groups: %s" % groups)

    # un autre outil compatible, d'un autre diamètre, trouvé par la recherche
    others = [t for t, _lib in toolpicker._all_tools(proj)
              if field.fits(t) and t.id != old_tool.id and abs(t.geometry.diameter - old_tool.geometry.diameter) > 1e-6]
    if not others:
        problem(scenario, "no other suitable tool to choose")
        return
    new_tool = others[0]
    panel.search.setText("%.4g" % new_tool.geometry.diameter)
    pump(0.2)
    item = panel.tool_item(new_tool.id)
    if item is None:
        problem(scenario, "tool %s not listed after searching its diameter" % new_tool.name)
        return
    panel.tree.setCurrentItem(item)
    pump(0.2)
    if panel.current is None or panel.current.id != new_tool.id:
        problem(scenario, "clicking the tool did not show its sheet")
    if win.preset_combo.count() != len(new_tool.presets):
        problem(scenario, "preset list shows %d presets, tool has %d" % (win.preset_combo.count(), len(new_tool.presets)))
    win.preset_combo.setCurrentIndex(win.preset_combo.count() - 1)
    preset_id = win.preset_combo.currentData()
    log("  window size %s, minimum %s" % (win.size(), win.minimumSizeHint()))
    _shot(h, win, "2-library-choose")
    # la fenêtre principale n'est pas bloquée pendant ce temps
    if not FreeCADGui.getMainWindow().isEnabled():
        problem(scenario, "main window disabled while the library is open")
    win.choose_button.click()
    pump(0.5)
    rec1 = proj.registry[op.Name]
    tc = op.ToolController
    log("  tool %s -> %s, preset %s, TC %s D %s" % (old_tool.name, proj.library.tool(rec1["tool_id"]).name,
                                                    rec1.get("preset_id"), tc.Label if tc else None,
                                                    tc.Tool.Diameter if tc else None))
    if rec1["tool_id"] != new_tool.id:
        problem(scenario, "Choose did not change the operation's tool")
    if rec1.get("preset_id") != preset_id:
        problem(scenario, "Choose did not apply the chosen preset (%s, wanted %s)" % (rec1.get("preset_id"), preset_id))
    if tc is None or abs(float(tc.Tool.Diameter) - new_tool.geometry.diameter) > 1e-6:
        problem(scenario, "tool controller not recreated with the new diameter")
    state = proj.operation_state(proj.operations()[0])
    if state != "computed" or not op.Path.Commands:
        problem(scenario, "operation not recomputed after Choose (state %s)" % state)
    if win.isVisible():
        problem(scenario, "the library window stayed open after Choose (F3: it must close)")
    _shot(h, ed, "3-editor-after-choose")
    # double clic sur un outil : choisit et ferme aussi
    win = field.select()
    pump(0.3)
    win.focus_tool(old_tool.id)
    pump(0.2)
    item = win.panel.tool_item(old_tool.id)
    win.panel.tree.itemDoubleClicked.emit(item, 0)
    pump(0.5)
    if win.isVisible():
        problem(scenario, "the library window stayed open after a double click on a tool (F3)")
    if proj.registry[op.Name]["tool_id"] != old_tool.id:
        problem(scenario, "double click did not choose the tool")
    win = field.select()
    pump(0.3)
    win.focus_tool(new_tool.id)
    win.choose_button.click()
    pump(0.5)
    # Ctrl+Z : la bibliothèque est rouverte pour la suite du scénario
    win = field.select()
    pump(0.3)

    # Ctrl+Z (bibliothèque ouverte) : l'outil d'avant revient, l'éditeur est reconstruit et la fenêtre le suit
    FreeCADGui.getMainWindow().activateWindow()
    FreeCADGui.runCommand("Std_Undo")
    pump(0.8)
    rec2 = proj.registry[op.Name]
    if rec2["tool_id"] != old_tool.id:
        problem(scenario, "Ctrl+Z did not bring the previous tool back (%s)" % rec2["tool_id"])
    editors = [e for e in opeditor._open_editors if e.op_key == (proj.doc.Name, op.Name)]
    if not editors or editors[-1].asm_combo.tool().id != old_tool.id:
        problem(scenario, "editor does not show the previous tool after Ctrl+Z")
    if not win.is_picking() or (editors and win.field is not editors[-1].asm_combo):
        problem(scenario, "library window no longer serves the rebuilt editor after Ctrl+Z: %s" % win.message.text())
    FreeCADGui.runCommand("Std_Redo")
    pump(0.8)
    if proj.registry[op.Name]["tool_id"] != new_tool.id:
        problem(scenario, "Ctrl+Y did not bring the chosen tool back")

    # déplacée, redimensionnée, fermée, rouverte par la commande : même place, sans « Choisir »
    win.resize(900, 520)
    win.move(140, 120)
    pump(0.2)
    geo = (win.pos(), win.size())
    win.close_button.click()
    pump(0.2)
    if win.isVisible():
        problem(scenario, "Close did not close the library window")
    h["run_command"](scenario, "CAM2027_ToolLibrary")
    pump(0.3)
    win2 = panels.tool_library_window()
    if win2 is None or not win2.isVisible():
        problem(scenario, "Tool library command did not open the window")
    else:
        if (win2.pos(), win2.size()) != geo:
            problem(scenario, "window place not kept: %s -> %s" % (geo, (win2.pos(), win2.size())))
        if win2.choose_button.isVisible():
            problem(scenario, "Choose button shown when opened from the Tool library command")
        _shot(h, win2, "4-library-command")
        win2.close()

    for e in list(opeditor._open_editors):
        e.done(0)
    log("  messages %s" % h["driver"].take())


def scenarios(h, files, tmp):
    """(nom, fonction) des scénarios Aspire C pour la boucle de ``gui_scenarios.main``."""
    return (("aspire-c-choose-tool", lambda: scenario_choose_tool(h, "aspire-c-choose-tool", files)),)
