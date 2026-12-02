# SPDX-License-Identifier: LGPL-2.1-or-later
"""[R2] Interface : réouverture d'un projet 4 axes enregistré calculé (Astra C129 / C130).

À lancer dans un FreeCAD 1.1.4 à interface, profil isolé (``FREECAD_USER_HOME``), par ``on_side_screen.py`` :

    set R2_PROJECT=<copie de astra-w1.FCStd> & set R2_OUT=<dossier>
    set SIDE_SCRIPT=<...>/tests/gui_n6_r2.py & FreeCAD.exe on_side_screen.py

Ouvre le projet (``FreeCAD.openDocument``, comme ``gui_n6_h1``) et relève toutes les 20 ms, pendant la lecture
(``Document.Restoring``) et après : drapeau « modifié » du document, titre de la fenêtre, texte du bouton
« Recalculer les parcours », état affiché des opérations, ligne des problèmes ; ainsi que chaque rafraîchissement
du navigateur et chaque activation de document fait pendant la lecture (avec la pile). Relevés dans
``R2_OUT/gui_n6_r2.txt`` (lignes ``R2 GUI``) ; la dernière ligne ``R2 GUI verdict`` dit si « À calculer » / « en
attente » / l'astérisque sont apparus pendant ou après la lecture.
"""

import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
if MOD not in sys.path:
    sys.path.insert(0, MOD)

import FreeCAD  # noqa: E402
import FreeCADGui  # noqa: E402
from PySide import QtCore, QtWidgets  # noqa: E402

PROJECT = os.environ["R2_PROJECT"]
OUT = os.environ["R2_OUT"]
os.makedirs(OUT, exist_ok=True)
TXT = os.path.join(OUT, "gui_n6_r2.txt")
lines = []
T0 = time.time()


def say(what, **kw):
    line = "R2 GUI %6.2f %s %s" % (time.time() - T0, what, " ".join("%s=%s" % kv for kv in sorted(kw.items())))
    lines.append(line)
    FreeCAD.Console.PrintMessage(line + "\n")
    with open(TXT, "w", encoding="utf-8") as fp:
        fp.write("\n".join(lines) + "\n")


def pump(seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 50)
        time.sleep(0.01)


def _stack():
    return " < ".join("%s:%d:%s" % (os.path.basename(f.filename), f.lineno, f.name)
                      for f in traceback.extract_stack()[-9:-2][::-1])


def _doc():
    for d in FreeCAD.listDocuments().values():
        if d.FileName and os.path.normcase(d.FileName) == os.path.normcase(SRC):
            return d
    return None


def snapshot():
    from cam2027.gui import shell

    doc = _doc()
    gdoc = FreeCADGui.getDocument(doc.Name) if doc is not None else None
    mw = FreeCADGui.getMainWindow()
    nav = getattr(shell._shell, "navigator", None) if shell._shell is not None else None
    states, button, problems = "", "", ""
    if nav is not None:
        states = "|".join("%s:%s" % (nav.tree.topLevelItem(i).text(0), nav.tree.topLevelItem(i).text(1))
                          for i in range(nav.tree.topLevelItemCount()))
        button = nav.recompute_button.text()
        problems = "|".join(nav.problems.item(i).text() for i in range(nav.problems.count()))
    mdi = mw.findChild(QtWidgets.QMdiArea)
    star = mw.isWindowModified() or any(w.isWindowModified() or (w.widget() is not None and w.widget().isWindowModified())
                                        for w in (mdi.subWindowList() if mdi is not None else []))
    return {"restoring": bool(doc is not None and doc.Restoring), "modified": gdoc.Modified if gdoc else None,
            "star": star,
            "title": mw.windowTitle(), "states": states, "button": button, "problems": problems}


SRC = os.path.join(OUT, "r2-projet.FCStd")
seen = {"bad_during": [], "bad_after": [], "last": None}


def _bad(snap):
    out = []
    if "en attente" in snap["button"] or "pending" in snap["button"]:
        out.append("pending")
    if "calculer" in snap["states"] or "compute" in snap["states"].lower():
        out.append("todo_or_stale")
    if snap["star"]:
        out.append("star")
    if "recalculer" in snap["problems"] or "recompute" in snap["problems"]:
        out.append("problem_recompute")
    return out


def tick():
    try:
        snap = snapshot()
    except Exception as exc:  # document en cours de création
        snap = {"error": repr(exc)}
    key = tuple(sorted((k, str(v)) for k, v in snap.items()))
    if key != seen["last"]:
        seen["last"] = key
        say("snap", last_view=seen.get("last_view"), last_app=seen.get("last_app"),
            **{k: str(v).replace(" ", "_") for k, v in snap.items()})
        if "error" not in snap:
            bad = _bad(snap)
            if bad:
                seen["bad_during" if snap["restoring"] else "bad_after"].append(",".join(bad))


def spy():
    """Rafraîchissements du navigateur, activations et changements de vue faits pendant la lecture (avec la pile)."""
    from cam2027.gui import navigator, panels

    original = navigator.Navigator.refresh

    def refresh(self):
        doc = _doc()
        if doc is not None and doc.Restoring:
            say("nav_refresh_during_restore", stack=_stack())
        return original(self)

    navigator.Navigator.refresh = refresh

    class ViewSpy(object):
        """Signaux des fournisseurs de vue pendant la lecture : les premiers, avec l'état « modifié »."""

        def _seen(self, signal, vo, prop=""):
            obj = getattr(vo, "Object", None)
            doc = getattr(obj, "Document", None)
            if doc is None or not doc.Restoring:
                return
            calls = seen.setdefault("view_calls", {})
            calls[signal] = calls.get(signal, 0) + 1
            gdoc = FreeCADGui.getDocument(doc.Name)
            seen["last_view"] = "%s:%s.%s:modified=%s" % (signal, obj.Name, prop, gdoc.Modified)
            n = seen.setdefault("view_logged", [0])
            if n[0] < 4 or (gdoc.Modified and not seen.get("modified_reported")):
                n[0] += 1
                if gdoc.Modified:
                    seen["modified_reported"] = True
                say("view_signal_during_restore", signal=signal, obj=obj.Name, prop=prop, modified=gdoc.Modified,
                    stack=_stack())

        def slotCreatedObject(self, vo):
            self._seen("created", vo)

        def slotChangedObject(self, vo, prop):
            self._seen("changed", vo, prop)

    class AppSpy(object):
        """Signaux du document (App) pendant la lecture : premier signal vu avec le document déjà « modifié »."""

        def _seen(self, signal, doc, what=""):
            if doc is None or not doc.Restoring:
                return
            seen["last_app"] = "%s:%s" % (signal, what)
            seen.setdefault("app_calls", {}).setdefault(signal, 0)
            seen["app_calls"][signal] += 1
            gdoc = FreeCADGui.getDocument(doc.Name)
            if gdoc is not None and gdoc.Modified and not seen.get("app_modified_reported"):
                seen["app_modified_reported"] = True
                say("first_app_signal_modified", signal=signal, what=what)

        def slotCreatedObject(self, obj):
            self._seen("created", obj.Document, obj.Name)

        def slotChangedObject(self, obj, prop):
            self._seen("changed", obj.Document, "%s.%s" % (obj.Name, prop))

        def slotChangedDocument(self, doc, prop):
            self._seen("doc_changed", doc, prop)

    global _view_spy, _app_spy
    _view_spy = ViewSpy()
    FreeCADGui.addDocumentObserver(_view_spy)
    _app_spy = AppSpy()
    FreeCAD.addDocumentObserver(_app_spy)
    del panels


_view_spy = None
_app_spy = None


def main():
    import shutil

    from cam2027.gui import standalone

    standalone.is_standalone = lambda: True  # logiciel tel que livré (menus réduits, accueil)
    standalone.install_manipulator()
    spy()  # avant l'atelier : les espions passent avant les observateurs de Fraiz
    FreeCADGui.activateWorkbench("CAM2027Workbench")
    pump(5.0)
    shutil.copy(PROJECT, SRC)
    from cam2027.gui import rawpath

    say("guards", raw_path=rawpath._guard is not None, reading=getattr(rawpath, "_reading_guard", None) is not None)
    timer = QtCore.QTimer()
    timer.timeout.connect(tick)
    timer.start(20)
    t = time.time()
    FreeCAD.openDocument(SRC)
    say("open_returned", s="%.1f" % (time.time() - t))
    pump(25.0)  # fin du chargement et des calculs différés
    tick()
    timer.stop()
    say("app_signals_during_restore", **{k: v for k, v in seen.get("app_calls", {}).items()})
    say("view_signals_during_restore", **{k: v for k, v in seen.get("view_calls", {}).items()})
    say("verdict", bad_during=";".join(sorted(set(seen["bad_during"]))) or "none",
        bad_after=";".join(sorted(set(seen["bad_after"]))) or "none")


try:
    main()
except Exception:
    say("crash", tb=traceback.format_exc().replace("\n", " | "))
finally:
    if os.environ.get("R2_KEEP") != "1":
        QtCore.QTimer.singleShot(500, lambda: os._exit(0))  # sans « Enregistrer les modifications ? »
