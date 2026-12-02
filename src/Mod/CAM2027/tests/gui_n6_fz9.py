"""[FZ9] Contrôle dans l'interface, avec la vraie horloge de récupération automatique de FreeCAD (``Gui::AutoSaver``).

Dossier utilisateur temporaire (``FREECAD_USER_HOME``) : un premier lancement règle ``AutoSaveTimeout`` à 1 min et
ferme (FreeCAD ne lit ce réglage qu'au démarrage) ; au second lancement :

A. hors calcul : la copie de récupération (``fc_recovery_file.fcstd``) est écrite par FreeCAD en moins de 75 s ;
B. pendant un bloc ``GuiTicker`` de 75 s (calcul Python simulé) : aucune copie, au moins un top ignoré ;
C. après le bloc : de nouveau écrite.

Résultat : ``FZ9_GUI_OUT``."""
import os
import time

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from cam2027.project import operations, recovery

OUT = os.environ.get("FZ9_GUI_OUT", os.path.join(FreeCAD.getUserAppDataDir(), "gui_n6_fz9.txt"))
PARAMS = "User parameter:BaseApp/Preferences/Document"
WAIT_S = 75.0
lines = []


def log(text):
    lines.append(text)
    with open(OUT, "a", encoding="utf-8") as fp:
        fp.write(text + "\n")


def touch(doc, n):
    box = doc.addObject("Part::Box", "B%d" % n)
    box.Length = 10 + n
    doc.recompute()


def wait_for(path):
    """Boucle d'événements jusqu'à la copie (ou ``WAIT_S``) ; retourne (écrite, plus long blocage de la boucle)."""
    t0 = last = time.time()
    worst = 0.0
    while time.time() - t0 < WAIT_S and not os.path.exists(path):
        QtWidgets.QApplication.processEvents()
        now = time.time()
        worst = max(worst, now - last)
        last = now
        time.sleep(0.05)
    return os.path.exists(path), worst


def run():
    g = FreeCAD.ParamGet(PARAMS)
    if g.GetInt("AutoSaveTimeout", 15) != 1:
        g.SetInt("AutoSaveTimeout", 1)
        log("reglage AutoSaveTimeout=1 : relancer")
        return
    doc = FreeCAD.newDocument("fz9")
    rec = os.path.join(doc.TransientDir, "fc_recovery_file.fcstd")
    saver = recovery._autosaver()
    log("autosaver: %s" % (saver.metaObject().className() if saver is not None else None))
    touch(doc, 1)
    done, worst = wait_for(rec)
    log("A hors calcul : copie=%s (boucle bloquee au plus %.2f s)" % (done, worst))
    if os.path.exists(rec):
        os.remove(rec)
    touch(doc, 2)
    blocked = -1
    with operations.GuiTicker():
        t0 = time.time()
        while time.time() - t0 < WAIT_S:  # calcul Python : la main revient à l'interface par l'horloge du bloc
            sum(range(20000))
        blocked = recovery._PAUSE["filter"].blocked if recovery._PAUSE["filter"] is not None else -1
        log("B pendant calcul : copie=%s, tops ignores=%d" % (os.path.exists(rec), blocked))
    log("apres calcul : filtre=%s" % (recovery._PAUSE["filter"] is not None))
    touch(doc, 3)
    done, worst = wait_for(rec)
    log("C apres calcul : copie=%s (boucle bloquee au plus %.2f s)" % (done, worst))
    FreeCAD.closeDocument(doc.Name)
    log("FIN")


try:
    run()
except Exception as exc:  # noqa: BLE001
    log("ERREUR %r" % exc)
QtCore.QTimer.singleShot(500, FreeCADGui.getMainWindow().close)
