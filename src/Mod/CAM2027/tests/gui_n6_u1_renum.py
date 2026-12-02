# SPDX-License-Identifier: LGPL-2.1-or-later
"""[N6 U1, C135 partie 2] Sécurité machine, un même numéro T pour deux fraises différentes, vu à l'écran.

Projet 4 axes (brut rond) avec deux opérations 4 axes dont les fraises (6 mm « Keep », 3 mm « Rough ») portent le
même numéro T, comme dans un vieux projet. La page Exporter (« Vérifier et exporter ») est ouverte dans le panneau
et « Exporter » est cliqué : la boîte rouge de refus doit nommer chaque fraise avec son Ø et ses opérations et offrir
« Renuméroter ». Le scénario la photographie, clique « Renuméroter », vérifie qu'il ne reste aucun doublon de numéro
T, puis photographie la page. Captures : dossier ``U1_OUT`` (défaut : ``tests/screenshots``).
Lancement : ``on_side_screen.py`` (copie réglée sur l'écran voulu) avec ``SIDE_SCRIPT`` = ce fichier, ``MODDIR``,
``FREECAD_USER_HOME`` isolé."""
import os
import sys
import tempfile
import time
import traceback
import types

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

MOD = os.environ["MODDIR"]
sys.path.insert(0, MOD)
src_path = os.path.join(MOD, "tests", "gui_scenarios.py")
src = open(src_path, encoding="utf-8").read().split("\ntry:\n    main()")[0]
module = types.ModuleType("side_scen")
module.__file__ = src_path
sys.modules["side_scen"] = module
exec(compile(src, src_path, "exec"), module.__dict__)
G = module
OUTDIR = os.environ.get("U1_OUT") or os.path.join(MOD, "tests", "screenshots")
RESULT = {"problems": []}


def chk(msg):
    FreeCAD.Console.PrintMessage("CHK %s\n" % msg)
    G.log(msg)


def bad(msg):
    RESULT["problems"].append(msg)
    chk("PROBLEM %s" % msg)


def grab_screen(path, widget):
    """Capture de l'écran qui porte ``widget`` (jamais un autre écran)."""
    screen = widget.screen() if hasattr(widget, "screen") else QtGui.QGuiApplication.primaryScreen()
    pix = screen.grabWindow(0)
    pix.save(path)
    chk("screen grab %s %s" % (screen.name(), path))


def build_project():
    from tests.gui_scenarios_c4 import _machine_with_a
    from tests.test_jour4_c4 import ROT_R, rotary_part
    from cam2027.project import rotary
    from cam2027.tools.model import ToolAssembly, ToolDefinition

    h = vars(G)
    tr, QtW = G.tr, G.QtWidgets
    tmp = tempfile.mkdtemp(prefix="cam2027-u1-")
    step = os.path.join(tmp, "u1.step")
    rotary_part(step)
    G.new_project("u1", "Renum clash")
    G.driver.open_files.append(step)
    G.run_command("u1", "CAM2027_ImportModel")
    _machine_with_a(h)
    G.run_command("u1", "CAM2027_Machine")

    def round_bar(dlg):
        G.combo_select(G.find_combo_with(dlg, "cylinder_x"), "cylinder_x")
        for spin in dlg.findChildren(QtW.QDoubleSpinBox):
            if abs(spin.value() - 25.0) < 1e-9:
                spin.setValue(ROT_R)
        return True

    G.driver.handlers[tr("Stock and fixture")] = round_bar
    G.run_command("u1", "CAM2027_StockFixture")
    proj = G.project()
    if not proj.has_job:
        bad("round bar job not created")
        return None
    snap = proj.library
    big = snap.search("6 mm flat end mill")[0]
    # copie plus récente de la même fraise, retaillée à 3 mm, sous le même numéro T (projet d'avant le correctif)
    data = big.to_dict()
    data.pop("id")
    data["geometry"]["diameter"] = 3.0
    small = snap.add_tool(ToolDefinition.from_dict(data))
    data = snap.assemblies_for_tool(big.id)[0].to_dict()
    data.pop("id")
    data["tool_id"] = small.id
    snap.add_assembly(ToolAssembly.from_dict(data))
    proj.update_library_snapshot(snap)
    snap = proj.library
    for tool, label in ((big, "Keep"), (small, "Rough")):
        asm = snap.assemblies_for_tool(tool.id)[0]
        rotary.add_operation(proj, "rotary4_rough", label, asm.id, tool.presets[0].id,
                             params={"stepover": 2.0, "sample": 1.0, "step_down": 3.0})
    proj.doc.recompute()
    return proj


def numbers(proj):
    """{fraise (assemblage) : numéro T} des opérations du projet."""
    lib = proj.library
    out = {}
    for name, rec in proj.registry.items():
        asm_id = rec.get("assembly_id")
        if asm_id and asm_id in lib.assemblies:
            asm = lib.assembly(asm_id)
            out[(name, lib.tool(asm.tool_id).geometry.diameter)] = asm.output.tool_number
    return out


def main():
    from cam2027.gui import exportpage, inspector
    from cam2027.i18n import tr
    from cam2027.project import export as exportmod

    os.makedirs(OUTDIR, exist_ok=True)
    G.driver.install()
    FreeCADGui.activateWorkbench("CAM2027Workbench")
    G.pump(1.0)
    proj = build_project()
    if proj is None:
        return
    before = numbers(proj)
    chk("T numbers before: %s" % sorted(before.items(), key=str))
    if len(set(before.values())) != 1 or len(before) < 2:
        bad("setup: expected two different cutters on the same T number, got %s" % before)
    if not exportmod.tool_number_issues(proj):
        bad("setup: no tool number clash detected")

    inspector.page_hook = None  # la vraie page Exporter dans le vrai panneau, pas le pilote de dialogues
    page = exportpage.open_page(proj)
    G.pump(0.5)
    if page is None:
        bad("Export page not opened")
        return
    page.out.setText(os.path.join(tempfile.mkdtemp(prefix="cam2027-u1-out-"), "clash.nc"))
    G.pump(0.2)
    main_win = FreeCADGui.getMainWindow()
    seen = {}

    def on_box():
        box = QtWidgets.QApplication.activeModalWidget()
        if not isinstance(box, QtWidgets.QMessageBox):
            QtCore.QTimer.singleShot(100, on_box)
            return
        G.pump(0.4)
        seen["text"] = box.text()
        seen["info"] = box.informativeText()
        seen["critical"] = box.icon() == QtWidgets.QMessageBox.Critical
        seen["buttons"] = [b.text() for b in box.buttons()]
        box.grab().save(os.path.join(OUTDIR, "u1-renum-alert-box.png"))
        grab_screen(os.path.join(OUTDIR, "u1-renum-alert-screen.png"), main_win)
        btn = next((b for b in box.buttons() if b.text() == tr("Renumber")), None)
        seen["found_button"] = btn is not None
        if btn is not None:
            btn.click()
        else:
            box.reject()

    QtCore.QTimer.singleShot(100, on_box)
    page.primary_button.click()  # « Exporter » : refus, boîte rouge modale, « Renuméroter » cliqué par on_box
    G.pump(1.0)
    chk("box: %s" % seen)
    if not seen:
        bad("no refusal box shown")
        return
    if not seen.get("critical"):
        bad("the alert box is not the red critical one")
    if not seen.get("found_button"):
        bad("no « Renuméroter » button in the box: %s" % seen.get("buttons"))
    for part in ("Keep", "Rough", "Ø6 mm", "Ø3 mm", "T%d" % list(before.values())[0]):
        if part not in seen.get("text", ""):
            bad("refusal message does not mention %r: %s" % (part, seen.get("text")))
    after = numbers(proj)
    chk("T numbers after: %s" % sorted(after.items(), key=str))
    if len(set(after.values())) != len(after):
        bad("duplicate T number left after renumbering: %s" % after)
    if exportmod.tool_number_issues(proj):
        bad("tool_number_issues still not empty after renumbering")
    infos = [t for kind, t in G.driver.messages if kind == "info"]
    chk("info messages: %s" % infos)
    if not any("->" in t for t in infos):
        bad("no « Rough T1 -> Tn » confirmation after renumbering")
    G.pump(0.5)
    grab_screen(os.path.join(OUTDIR, "u1-renum-after-screen.png"), main_win)
    # l'export relancé passe sans refus de numéro T
    page.primary_button.click()
    G.pump(1.5)
    leftovers = [t for kind, t in G.driver.messages if "T number" in t or "numéro T" in t]
    chk("second export messages: %s" % G.driver.messages[-2:])
    if leftovers:
        bad("the second export is still refused on tool numbers: %s" % leftovers)
    G.log("%d problem(s)" % len(RESULT["problems"]))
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
    with open(os.path.join(OUTDIR, "gui_n6_u1_renum.txt"), "w", encoding="utf-8") as fp:
        fp.write("\n".join(G.lines) + "\n")
    QtCore.QTimer.singleShot(500, lambda: QtWidgets.QApplication.instance().quit())
