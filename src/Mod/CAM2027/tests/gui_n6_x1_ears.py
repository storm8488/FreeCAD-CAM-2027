# SPDX-License-Identifier: LGPL-2.1-or-later
"""[N6 X1, C136] Figurine en 4 axes : ébauche plate 6 mm, finition 4 axes à la boule 6 mm, contrôle matière, vus à l'écran.

Projet rotatif (brut rond R25 qui ajuste la figurine), « Ébauche 4 axes » à la fraise plate de 6 mm puis « Finition 4 axes »
à la fraise boule de 6 mm, puis « Contrôle matière ». Vérifie : la finition est calculée ; la matière laissée dans la
zone des oreilles (X 34..48,5, cellules sans pièce avec plus de 0,5 mm de matière : la mesure de S4) est petite devant
celle d'après l'ébauche ; « Problèmes à consulter » donne le 1er avertissement et « (+N autres) » avec l'infobulle quand
il y en a plusieurs ; le contrôle matière a publié des étapes nommées et un pourcentage réel.
Captures dans ``X1_OUT`` : brut simulé (oreilles), zone « Problèmes à consulter ». Lancement : ``on_screen2.py`` avec
``SIDE_SCRIPT`` = ce fichier, ``MODDIR`` = dossier du module, ``FREECAD_USER_HOME`` isolé, ``F5_FIGURINE`` = copie de
la figurine. Réglages grossiers (durée) : ``X1_ROUGH_STEP``, ``X1_FIN_STEP``, ``X1_SAMPLE``."""
import os
import sys
import tempfile
import time
import traceback
import types

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

MOD = os.environ["MODDIR"]
sys.path.insert(0, MOD)
src_path = os.path.join(MOD, "tests", "gui_scenarios.py")
src = open(src_path, encoding="utf-8").read().split("\ntry:\n    main()")[0]
module = types.ModuleType("side_scen")
module.__file__ = src_path
sys.modules["side_scen"] = module
exec(compile(src, src_path, "exec"), module.__dict__)
G = module
OUTDIR = os.environ.get("X1_OUT") or os.path.join(MOD, "tests", "screenshots")
RESULT = {"problems": []}
EARS = (34.0, 48.5)  # zone des oreilles de la figurine (X du repère pièce), comme les mesures de S4
THRESHOLD = 0.5  # mm de matière au-dessus du rayon sans pièce


def chk(msg):
    FreeCAD.Console.PrintMessage("CHK %s\n" % msg)
    G.log(msg)


def bad(msg):
    RESULT["problems"].append(msg)
    chk("PROBLEM %s" % msg)


def leftover(stock):
    """(cellules sans pièce avec plus de 0,5 mm de matière, hauteur max) dans la zone des oreilles."""
    import numpy as np

    zone = ((stock.xs >= EARS[0]) & (stock.xs <= EARS[1]))[:, None] & ~np.isfinite(stock.part_top)
    over = np.where(zone, stock.surface(), 0.0)
    return int((over > THRESHOLD).sum()), float(over.max())


def main():
    import numpy as np

    from tests import gui_scenarios_c4 as c4
    from tests import gui_scenarios_n5f5 as f5
    from tests import gui_scenarios_n6r as n6r
    from tests import gui_scenarios_rs as rs
    from tests import gui_scenarios_v4 as v4
    from cam2027.gui import shell
    from cam2027.project import progress, sim_rotary

    os.makedirs(OUTDIR, exist_ok=True)
    for mod in (n6r, f5, rs, v4):
        mod.G = G
        mod.SHOTS = OUTDIR
    G.driver.install()
    FreeCADGui.activateWorkbench("CAM2027Workbench")
    G.pump(1.0)
    tmp = tempfile.mkdtemp(prefix="cam2027-x1-")
    if not os.path.isfile(f5.FIGURINE):
        bad("figurine not found: %s" % f5.FIGURINE)
        return
    real = c4._machine_with_a
    try:
        c4._machine_with_a = lambda h: (real(h), v4._wrap400(h))
        proj = n6r._figurine_round("x1", tmp, radius=25.0, length=140.0, fit=True)
    finally:
        c4._machine_with_a = real
    if proj is None:
        bad("project not built")
        return
    rough_step = float(os.environ.get("X1_ROUGH_STEP", "3"))
    fin_step = float(os.environ.get("X1_FIN_STEP", "1.5"))
    sample = float(os.environ.get("X1_SAMPLE", "1.0"))

    def rough_fill(dlg, seen):
        dlg.stepover.setValue(rough_step)
        dlg.step_down.setValue(rough_step)
        dlg.sample.setValue(max(sample, 1.0))

    def fin_fill(dlg, seen):
        if hasattr(dlg, "manual_stepover"):
            dlg.manual_stepover.setChecked(True)
        dlg.stepover.setValue(fin_step)
        dlg.sample.setValue(sample)

    t0 = time.time()
    rough, _s = v4._rotary("x1", proj, "rotary4_rough", "6 mm flat end mill", rough_fill)
    chk("roughing computed in %.0f s" % (time.time() - t0))
    if rough is None:
        bad("roughing not computed")
        return
    # matière laissée par l'ébauche seule (balayage sans recalcul : ``rest_map``)
    t0 = time.time()
    before_stock, _exc, _labels = sim_rotary.rest_map(proj, None)
    cells0, max0 = leftover(before_stock)
    chk("after roughing only: ears area %d cells > %.1f mm, max %.2f mm (%.0f s)" % (cells0, THRESHOLD, max0,
                                                                               time.time() - t0))
    # axe A lent (réglage machine) : un 2e avertissement (avance réduite près de l'axe) s'ajoute à celui de la longueur
    # de coupe, pour vérifier « (+N autres) » dans « Problèmes à consulter »
    machine = proj.machine
    machine.rotary.max_feed_deg_min = float(os.environ.get("X1_A_FEED", "600"))
    proj.set_machine(machine)
    t0 = time.time()
    fin, _s = v4._rotary("x1", proj, "rotary4_finish", "6 mm ball end mill", fin_fill)
    chk("finishing computed in %.0f s" % (time.time() - t0))
    if fin is None:
        bad("finishing not computed")
        return
    rec = proj.registry[fin.Name]
    warns = rec.get("warnings") or []
    chk("finishing state %s, %d warning(s): %s" % (proj.operation_state(fin), len(warns), [w[:160] for w in warns]))
    if not fin.Gcode:
        bad("finishing has no G-code")

    # contrôle matière 4 axes : étapes nommées + pourcentage réel
    seen = []

    def listener(state):
        if state:
            seen.append((state.get("phase"), bool(state.get("busy")), state.get("shown"), state.get("total")))

    progress.add_listener(listener)
    reports, check = [], sim_rotary.material_check

    def capture(project, *a, **k):
        rep = check(project, *a, **k)
        reports.append((rep, project.last_rotary))
        return rep

    G.driver.handlers[G.tr("Verification")] = lambda dlg: True
    sim_rotary.material_check = capture
    t0 = time.time()
    try:
        G.run_command("x1", "CAM2027_MaterialCheck")
    finally:
        sim_rotary.material_check = check
        progress.remove_listener(listener)
    chk("material check %.0f s" % (time.time() - t0))
    if not reports:
        bad("material check did not run")
        return
    rep, after_stock = reports[-1]
    phases = []
    for ph, _b, _s2, _t in seen:
        if ph and ph not in phases:
            phases.append(ph)
    pcts = [s for ph, b, s, t in seen if not b and t]
    chk("progress phases %s, determinate samples %d, last shown %s" % (phases, len(pcts), pcts[-1] if pcts else None))
    if len(phases) < 2:
        bad("material check showed no named steps: %s" % phases)
    if not pcts or max(pcts) <= 0.5:
        bad("material check showed no real percentage")
    if progress.current() is not None:
        bad("progress left after the check: %s" % progress.current())
    cells1, max1 = leftover(after_stock)
    chk("after finishing: ears area %d cells > %.1f mm, max %.2f mm; gouge %.3f mm (%d cells)" % (
        cells1, THRESHOLD, max1, rep["gouge_max"], rep["gouge_cells"]))
    if not cells0 or cells1 > 0.3 * cells0:
        bad("ears area not much cleaner after the finishing: %d -> %d cells" % (cells0, cells1))

    # simulation jusqu'à la fin : brut simulé, oreilles visibles
    page = rs._open("x1", proj, "CAM2027_Simulate")
    if page is not None:
        t0 = time.time()
        page.end_button.click()
        while page.player.done < page.player.count and time.time() - t0 < 1800:
            rs._loop(0.3)
        chk("simulation to the end %.0f s (%d / %d)" % (time.time() - t0, page.player.done, page.player.count))
        try:
            view = FreeCADGui.ActiveDocument.ActiveView
            view.viewIsometric()
            view.fitAll()
            G.pump(0.5)
            view.saveImage(os.path.join(OUTDIR, "x1-stock-simulated-3d.png"), 1600, 1100, "Current")
            view.viewRear()
            view.fitAll()
            G.pump(0.5)
            view.saveImage(os.path.join(OUTDIR, "x1-stock-simulated-rear-3d.png"), 1600, 1100, "Current")
            shell.inspector().grab().save(os.path.join(OUTDIR, "x1-simulation-panel.png"))
        except Exception:
            bad("stock screenshot failed:\n%s" % traceback.format_exc())
        shell.inspector().close_page()
        G.pump(0.3)

    if len(warns) < 2:  # un seul avertissement réel : on en ajoute un 2e au registre pour voir « (+N autres) » à l'écran
        reg = proj.registry
        reg[fin.Name]["warnings"] = list(warns) + ["A axis max feed 600 deg/min: the feed is reduced on 12 of 300 "
                                                   "cutting moves (down to 120 mm/min, near the axis)"]
        proj._save_registry(reg)
        warns = reg[fin.Name]["warnings"]
        chk("second warning injected in the registry (only one real warning): the A-axis feed change did not add any")
    # « Problèmes à consulter » : 1er avertissement + « (+N autres) » + infobulle
    nav = shell.navigator()
    nav.set_space("verify")
    nav._refresh()
    G.pump(0.5)
    items = [(nav.problems.item(i).text(), nav.problems.item(i).toolTip()) for i in range(nav.problems.count())]
    chk("problems list: %s" % [(t[:200], len(tip)) for t, tip in items])
    nav.problems.grab().save(os.path.join(OUTDIR, "x1-problems.png"))
    try:
        shell.shell().grab().save(os.path.join(OUTDIR, "x1-problems-window.png"))
    except Exception:
        pass
    fin_items = [(t, tip) for t, tip in items if fin.Label in t]
    if len(warns) > 1:
        if not fin_items or "(+" not in fin_items[0][0] or fin_items[0][1].count("\n") < 1:
            bad("several warnings but no « (+N autres) » with a tooltip: %s" % fin_items)
    elif len(warns) == 1:
        chk("only one warning: « (+N autres) » not expected (%s)" % fin_items)
    else:
        chk("no warning on the finishing: problems check not applicable")
    chk("RESULT %s" % ("OK" if not RESULT["problems"] else "FAILED"))


try:
    main()
except Exception:
    bad("crashed:\n%s" % traceback.format_exc())
finally:
    for _doc in list(FreeCAD.listDocuments()):  # sinon « Enregistrer ? » bloque la fermeture
        try:
            FreeCAD.closeDocument(_doc)
        except Exception:
            pass
    with open(os.path.join(OUTDIR, "gui_n6_x1_ears.txt"), "w", encoding="utf-8") as fp:
        fp.write("\n".join(G.lines) + "\n")
    QtCore.QTimer.singleShot(500, lambda: QtWidgets.QApplication.instance().quit())
