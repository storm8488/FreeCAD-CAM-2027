# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios d'interface du flux T5 (nuit 3 : G-code et machine), appelés par ``gui_scenarios.py``.

- ``t5-post-args`` : page « Exporter le G-code » ; argument de post mal tapé (« --precison=3 ») puis post
  ``snapmaker`` (argument ``--machine`` obligatoire) : Aperçu et Exporter doivent afficher un message, et
  l'application rester ouverte (argparse appelle ``sys.exit(2)`` : sans garde, ``SystemExit`` traversait la page).

Les aides du pilote sont passées par ``h`` (globals du script principal) : ce module ne lance rien à l'import.
"""

import os


def _click(h, dlg, text):
    for b in dlg.findChildren(h["QtWidgets"].QPushButton):
        if b.text() == text:
            b.click()
            h["pump"](0.5)
            return True
    return False


def scenario_post_args(h, scenario, files, tmp):
    tr, log, problem = h["tr"], h["log"], h["problem"]
    QtWidgets = h["QtWidgets"]
    proj = h["new_project"](scenario, "T5 post args")
    h["driver"].open_files.append(files["step"])
    h["run_command"](scenario, "CAM2027_ImportModel")
    h["run_command"](scenario, "CAM2027_StockFixture")
    h["driver"].handlers[tr("Add operation")] = lambda dlg: True
    h["run_command"](scenario, "CAM2027_AddOperation")
    h["accept_open_editors"](scenario)
    out = os.path.join(tmp, "%s.nc" % scenario)
    seen = []

    def handler(dlg):
        args = [e for e in dlg.findChildren(QtWidgets.QLineEdit) if e.text().startswith("--")]
        combo = [c for c in dlg.findChildren(QtWidgets.QComboBox) if c.findText("grbl") >= 0]
        paths = [e for e in dlg.findChildren(QtWidgets.QLineEdit) if e.text().endswith(".nc")]
        if not args or not combo:
            problem(scenario, "export page: post arguments or post list not found")
            return True
        if paths:
            paths[0].setText(out)
        for post, text in (("grbl", "--no-show-editor --precison=3"), ("snapmaker", "--no-show-editor")):
            combo[0].setCurrentText(post)
            args[0].setText(text)
            for button in (tr("Preview"), tr("Export G-code")):
                h["driver"].messages[:] = []
                _click(h, dlg, button)
                shown = dlg.checks.toPlainText() if hasattr(dlg, "checks") else ""
                seen.append((post, button, shown[:200], list(h["driver"].messages)))
        return True

    h["driver"].handlers[tr("Export G-code")] = handler
    h["run_command"](scenario, "CAM2027_Export")
    alive = h["FreeCADGui"].getMainWindow() is not None
    log("  post arguments: %s" % seen)
    if len(seen) != 4:
        problem(scenario, "export page: %d of 4 post-processing attempts came back (application left?)" % len(seen))
    for post, button, shown, msgs in seen:
        text = shown + " ".join(t for _k, t in msgs)
        if "argument" not in text:
            problem(scenario, "%s / %s: no message about the post arguments: %r" % (post, button, text[:200]))
    if os.path.isfile(out):
        problem(scenario, "a G-code file was written with rejected post arguments")
    if not alive:
        problem(scenario, "main window gone after post-processing")


def scenarios(h, files, tmp):
    return (("t5-post-args", lambda: scenario_post_args(h, "t5-post-args", files, tmp)),)
