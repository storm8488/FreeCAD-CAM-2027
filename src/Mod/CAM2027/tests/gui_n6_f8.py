# SPDX-License-Identifier: LGPL-2.1-or-later
"""[F8] Interface : copie de secours, suppression d'une finition 4 axes générée et réouverture sur un gros maillage.

À lancer dans un FreeCAD 1.1.4 à interface, profil isolé (``FREECAD_USER_HOME``), par ``on_side_screen.py`` :

    set F8_MODEL=<fichier.stl> & set F8_OUT=<dossier> & set SIDE_SCRIPT=<...>/tests/gui_n6_f8.py
    FreeCAD.exe on_side_screen.py

1. importe le modèle (carpe koï : 1,15 M triangles) dans un projet, crée un job ;
2. ajoute une finition 4 axes « générée » : son G-code (``F8_LINES`` lignes, 300 000 par défaut, la taille de celle
   de l'utilisateur) et son aperçu posés directement (le vrai calcul prend 45 min) ;
3. écrit la copie de secours comme le fait Fraiz avant un calcul (``Document.saveCopy``, BREP binaire, compression
   1) : durée, taille, plus gros fichiers ;
4. supprime l'opération par le navigateur (« Supprimer », question acceptée) : durée, plus longue pause de la
   boucle d'événements ;
5. enregistre, ferme, rouvre : durée, faces de la surface.

Relevés dans ``F8_OUT/gui_n6_f8.txt`` (ligne ``F8 GUI`` par mesure), capture ``gui_n6_f8.png``.
"""

import os
import sys
import time
import traceback
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
if MOD not in sys.path:
    sys.path.insert(0, MOD)

import FreeCAD  # noqa: E402
import FreeCADGui  # noqa: E402
from PySide import QtCore, QtWidgets  # noqa: E402

MODEL = os.environ["F8_MODEL"]
OUT = os.environ["F8_OUT"]
LINES = int(os.environ.get("F8_LINES", "300000"))
os.makedirs(OUT, exist_ok=True)
TXT = os.path.join(OUT, "gui_n6_f8.txt")
lines = []


def say(what, **kw):
    line = "F8 GUI %s %s" % (what, " ".join("%s=%s" % kv for kv in sorted(kw.items())))
    lines.append(line)
    FreeCAD.Console.PrintMessage(line + "\n")
    with open(TXT, "w", encoding="utf-8") as fp:
        fp.write("\n".join(lines) + "\n")


def pump(seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 50)
        time.sleep(0.01)


class Gaps(object):
    """Plus longue pause de la boucle d'événements (minuterie de 20 ms)."""

    def __init__(self):
        self.worst = 0.0
        self.last = time.time()
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self._tick)
        self.timer.start(20)

    def _tick(self):
        now = time.time()
        self.worst = max(self.worst, now - self.last)
        self.last = now

    def stop(self):
        self._tick()
        self.timer.stop()
        return self.worst


def biggest(path, n=4):
    infos = sorted(zipfile.ZipFile(path).infolist(), key=lambda i: -i.file_size)[:n]
    return ";".join("%s:%.1fMB" % (i.filename, i.file_size / 1e6) for i in infos)


def fake_finish(proj):
    """Finition 4 axes « générée » : G-code et aperçu de la taille de ceux de l'utilisateur."""
    from cam2027.project import rotary

    lib = proj.library
    ball = next(t for t in lib.tools.values() if t.tool_type == "ballend")
    asm = lib.assemblies_for_tool(ball.id)[0]
    real = rotary.generate
    rotary.generate = lambda *a, **k: ([], [])  # calcul remplacé par le résultat posé ci-dessous
    try:
        op, _rec = rotary.add_operation(proj, "rotary4_finish", "Finition 4 axes", asm.id, ball.presets[0].id,
                                        params={"stepover": 0.3})
    finally:
        rotary.generate = real
    gcode, polyline, polylines = [], [], []
    for i in range(LINES):
        x, a = -90.0 + 180.0 * i / LINES, (i * 7.3) % 360.0
        gcode.append("G93 G1 X%.4f Y0.0000 Z%.4f A%.4f F%.6f" % (x, 20.0 + (i % 50) * 0.01, a, 50.0))
        polyline.append(FreeCAD.Vector(x, 20.0 * __import__("math").cos(a), 20.0))
        if len(polyline) == 500:
            polylines.append(polyline)
            polyline = []
    op.Gcode = gcode
    proj._wrap_preview(op, rotary.thin_preview(polylines))
    proj.doc.recompute()
    return op


def main():
    from cam2027.gui import navigator
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    from cam2027.project import autorecompute

    FreeCADGui.activateWorkbench("CAM2027Workbench")
    pump(1.0)
    # la finition posée sans calcul passerait pour « à recalculer » : le recalcul automatique la viderait
    autorecompute.uninstall()
    from cam2027.project.machine import MachineProfile, RotaryAxis

    machine = MachineProfile("f8", controller="grbl", post_processor="grbl",
                             post_processor_args="--no-show-editor --precision=4")
    machine.rotary = RotaryAxis(present=True, about="X", center_offset_mm=(0.0, 0.0), positive_direction="right_hand",
                                min_deg=-100000.0, max_deg=100000.0, max_feed_deg_min=3600.0)
    t = time.time()
    proj = Project.create("Projet", starter_library(), machine)
    res = proj.import_model(MODEL, label="Carpe")
    surface = res.objects[0]
    say("import", kind=res.kind, s="%.1f" % (time.time() - t), faces=surface.Shape.countElement("Face"))
    bb = surface.Shape.BoundBox
    # brut rond d'axe X (mode 4 axes), comme la carpe de l'utilisateur (Ø49)
    proj.create_job([surface], stock={"kind": "cylinder_x", "radius": 24.5, "length": bb.XLength + 10.0,
                                      "x_start": bb.XMin - 5.0, "center": (0.0, 0.0)})
    pump(0.5)
    faces = surface.Shape.countElement("Face")
    op = fake_finish(proj)
    say("operation", gcode_lines=len(op.Gcode), path_commands=len(op.Path.Commands))
    pump(0.5)

    # 3. copie de secours (comme ``recovery.save_before_computation`` de F1)
    grp = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Document")
    grp.SetBool("SaveBinaryBrep", True)
    grp.SetInt("CompressionLevel", 1)
    copy = os.path.join(OUT, "f8-recovery.FCStd")
    gaps = Gaps()
    t = time.time()
    proj.doc.saveCopy(copy)
    took = time.time() - t
    pump(0.1)
    say("recovery_copy", s="%.2f" % took, mb="%.1f" % (os.path.getsize(copy) / 1e6), top=biggest(copy),
        worst_gap="%.2f" % gaps.stop())
    grp.RemBool("SaveBinaryBrep")
    grp.RemInt("CompressionLevel")

    # 4. suppression par le navigateur, question acceptée
    navs = FreeCADGui.getMainWindow().findChildren(navigator.Navigator)
    nav = navs[0] if navs else None
    name = op.Name
    ask = QtWidgets.QMessageBox.question
    QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes)
    gaps = Gaps()
    t = time.time()
    try:
        if nav is not None:
            nav._selected = lambda *a, **k: (proj, op)
            nav.delete_selected()
            how = "navigator"
        else:
            from cam2027.project import undo

            with undo.transaction(proj.doc, "Delete"):
                proj.remove_operation(op)
                proj.compute()
            how = "project"
    finally:
        QtWidgets.QMessageBox.question = ask
    took = time.time() - t
    pump(0.3)
    say("delete", how=how, s="%.2f" % took, gone=proj.doc.getObject(name) is None,
        worst_gap="%.2f" % gaps.stop())

    # 5. enregistrer, fermer, rouvrir
    path = os.path.join(OUT, "f8-projet.FCStd")
    t = time.time()
    proj.save(path)
    say("save", s="%.2f" % (time.time() - t), mb="%.1f" % (os.path.getsize(path) / 1e6), top=biggest(path))
    sname = surface.Name
    proj.close()
    pump(0.5)
    t = time.time()
    again = Project.open(path)
    pump(0.5)
    surf = again.doc.getObject(sname)
    say("reopen", s="%.1f" % (time.time() - t), faces=surf.Shape.countElement("Face"),
        same=surf.Shape.countElement("Face") == faces,
        clone_faces=again.surface_models()[0].Shape.countElement("Face"))
    FreeCADGui.SendMsgToActiveView("ViewFit")
    pump(1.0)
    FreeCADGui.getMainWindow().grab().save(os.path.join(OUT, "gui_n6_f8.png"))
    again.close()
    say("done", ok=True)


def run():
    try:
        main()
    except Exception:
        say("FAILED", trace=traceback.format_exc().replace("\n", " | "))
    finally:
        QtCore.QTimer.singleShot(500, lambda: FreeCADGui.getMainWindow().close())  # quit() laissait FreeCAD ouvert


QtCore.QTimer.singleShot(1000, run)
