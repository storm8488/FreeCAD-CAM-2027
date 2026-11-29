# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénario du flux F4 (nuit 5), appelé par ``gui_scenarios.py``.

- ``n5-grbl-readout`` : page Machine, « Lire un relevé GRBL $$ » : texte collé, changements montrés avant de
  remplir, cases remplies, « Appliquer » les enregistre ; puis le même relevé lu dans un .txt UTF-16 : aucun
  changement montré, bouton de remplissage grisé.
"""

import os
import traceback

G = None

READOUT = "$30=24000\n$31=0\n$110=3000.000\n$111=2500.000\n$112=800.000\n$120=200.000\n$121=150.000\n" \
          "$122=50.000\n$130=400.000\n$131=390.000\n$132=80.000\nok\n"
EXPECTED = {"travel_x_mm": 400.0, "travel_y_mm": 390.0, "travel_z_mm": 80.0, "max_feed_xy_mm_min": 2500.0,
            "max_feed_z_mm_min": 800.0, "acceleration_mm_s2": 150.0, "spindle_max_rpm": 24000.0,
            "spindle_min_rpm": 0.0}


def _grbl_button(page):
    from cam2027.gui.qt import QtWidgets

    return next((b for b in page.findChildren(QtWidgets.QPushButton) if b.text() == G.tr("Read a GRBL $$ readout...")), None)


def scenario_grbl_readout(scenario, files, tmp):
    from cam2027.gui.qt import QtWidgets

    proj = G.new_project(scenario, "GrblReadout")
    seen = {}

    def paste(dlg):
        dlg.text.setPlainText(READOUT)
        G.pump(0.05)
        seen["changes"] = dlg.changes.text()
        return True

    def page_paste(page):
        button = _grbl_button(page)
        if button is None:
            G.problem(scenario, "machine page: no 'Read a GRBL $$ readout' button")
            return False
        for k in EXPECTED:  # profil enregistré d'un passage précédent : cases vides, changements à montrer
            page.widgets[k].setText("")
        G.driver.handlers[G.tr("Read a GRBL $$ readout")] = paste
        button.click()
        seen["filled"] = {k: page.widgets[k].text() for k in EXPECTED}
        return True

    G.driver.handlers[G.tr("Machine profile")] = page_paste
    G.run_command(scenario, "CAM2027_Machine")
    text = seen.get("changes", "")
    G.log("  changes shown: %r" % text)
    if G.tr("Travel X (mm)") not in text or "400" not in text or "24000" not in text:
        G.problem(scenario, "changes not shown before filling: %r" % text)
    G.log("  filled: %s" % seen.get("filled"))
    m = G.project().machine
    got = {k: getattr(m, k) for k in EXPECTED}
    if got != EXPECTED:
        G.problem(scenario, "applied machine profile %s, expected %s" % (got, EXPECTED))

    path = os.path.join(tmp, "grbl-settings.txt")
    with open(path, "w", encoding="utf-16") as f:  # comme « $$ > grbl.txt » de Windows PowerShell 5.1
        f.write(READOUT.replace("\n", "\r\n"))

    def from_file(dlg):
        G.driver.open_files.append(path)
        dlg.open_file()
        G.pump(0.05)
        ok = dlg.findChildren(QtWidgets.QDialogButtonBox)[0].button(QtWidgets.QDialogButtonBox.Ok)
        seen["file"] = (dlg.changes.text(), ok.isEnabled())
        return False

    def page_file(page):
        G.driver.handlers[G.tr("Read a GRBL $$ readout")] = from_file
        _grbl_button(page).click()
        return False

    G.driver.handlers[G.tr("Machine profile")] = page_file
    G.run_command(scenario, "CAM2027_Machine")
    G.log("  from .txt: %r" % (seen.get("file"),))
    if seen.get("file") != (G.tr("No change: the page already has these values."), False):
        G.problem(scenario, ".txt readout of the same values: %r" % (seen.get("file"),))
    import FreeCAD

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
    return (
        ("n5-grbl-readout", lambda: _run("n5-grbl-readout", lambda: scenario_grbl_readout("n5-grbl-readout", files, tmp))),
    )
