# SPDX-License-Identifier: LGPL-2.1-or-later
"""[H1] Interface : Fichier > Enregistrer sous... et Fichier > Fermer sur un gros projet 4 axes (Astra C087-C093).

À lancer dans un FreeCAD 1.1.4 à interface, profil isolé (``FREECAD_USER_HOME``), par ``on_side_screen.py`` :

    set H1_PROJECT=<copie de astra-m1.FCStd> & set H1_OUT=<dossier> & set H1_WAIT=<s menu ouvert, 0 par défaut>
    set SIDE_SCRIPT=<...>/tests/gui_n6_h1.py & FreeCAD.exe on_side_screen.py

Ouvre le projet puis, pour « Enregistrer sous... » et « Fermer » du menu Fichier tel que Fraiz le construit :
1. ``QAction.trigger()`` ;
2. clics par messages Windows postés (WM_MOUSEMOVE / WM_LBUTTONDOWN / WM_LBUTTONUP), comme le pilote d'Astra, menu
   resté ouvert 0 ou ``H1_WAIT`` s, fenêtre principale active ou non (vrai curseur jamais déplacé).
``H1_MODE=save`` : délai du dialogue natif et chronologie d'un vrai enregistrement (C088, C091) ; ``H1_MODE=driver`` :
clics postés seuls sur l'entrée, sans autre interaction avant.
Chaque dialogue modal qui s'ouvre est noté (délai depuis le clic) puis refermé (Annuler) : le projet reste ouvert.
Relevés dans ``H1_OUT/gui_n6_h1.txt`` (lignes ``H1 GUI``).
"""

import ctypes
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

PROJECT = os.environ["H1_PROJECT"]
OUT = os.environ["H1_OUT"]
WAIT = float(os.environ.get("H1_WAIT", "0"))
MODE = os.environ.get("H1_MODE", "menu")  # menu : essais du menu ; save : enregistrement réel et retour
os.makedirs(OUT, exist_ok=True)
TXT = os.path.join(OUT, "gui_n6_h1.txt")
lines = []


def say(what, **kw):
    line = "H1 GUI %s %s" % (what, " ".join("%s=%s" % kv for kv in sorted(kw.items())))
    lines.append(line)
    FreeCAD.Console.PrintMessage(line + "\n")
    with open(TXT, "w", encoding="utf-8") as fp:
        fp.write("\n".join(lines) + "\n")


def pump(seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 50)
        time.sleep(0.01)


class ModalWatch(object):
    """Note le premier dialogue modal (classe, titre, délai) et le referme."""

    def __init__(self):
        self.t0 = None
        self.seen = []
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self._tick)
        self.timer.start(30)

    def arm(self):
        self.t0 = time.time()
        self.seen = []

    def _tick(self):
        w = QtWidgets.QApplication.activeModalWidget()
        if w is None or self.t0 is None:
            return
        self.seen.append((type(w).__name__, w.windowTitle(), round(time.time() - self.t0, 2)))
        if isinstance(w, QtWidgets.QMessageBox):
            btn = w.button(QtWidgets.QMessageBox.Cancel)
            if btn is not None:
                btn.click()
                return
        w.reject()


def state(tag):
    mw = FreeCADGui.getMainWindow()
    mdi = mw.findChild(QtWidgets.QMdiArea)
    say("state", tag=tag, mw_active=mw.isActiveWindow(),
        app_active=type(QtWidgets.QApplication.activeWindow()).__name__,
        mdi_active=mdi.activeSubWindow() is not None if mdi else "nomdi",
        mdi_current=mdi.currentSubWindow() is not None if mdi else "nomdi",
        docs=",".join(sorted(FreeCAD.listDocuments())), windows=len(mdi.subWindowList()) if mdi else -1)


def file_menu():
    bar = FreeCADGui.getMainWindow().menuBar()
    top = bar.actions()[0]
    return bar, top, top.menu()


def entry(menu, command):
    for a in menu.actions():
        if a.objectName() == command:
            return a
    names = [(a.objectName(), a.text()) for a in menu.actions()]
    raise RuntimeError("no %s in %s" % (command, names))


def probe(menu, pos):
    """État du menu juste avant le clic sur l'entrée."""
    under = menu.actionAt(pos)
    popup = QtWidgets.QApplication.activePopupWidget()
    say("probe", visible=menu.isVisible(), popup=type(popup).__name__ if popup else None,
        popup_is_menu=popup is menu, under=under.objectName() if under else None,
        active=menu.activeAction().objectName() if menu.activeAction() else None,
        geo="%d,%d,%dx%d" % (menu.x(), menu.y(), menu.width(), menu.height()))


WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0200, 0x0201, 0x0202


def _post(widget, pos, msg, wp):
    """Message posté à la fenêtre native de ``widget`` (coordonnées client en pixels physiques)."""
    native = widget.window()
    hwnd = int(native.winId())
    ratio = native.devicePixelRatioF()
    local = widget.mapTo(native, pos) if widget is not native else pos
    x, y = int(local.x() * ratio), int(local.y() * ratio)
    ctypes.windll.user32.PostMessageW(hwnd, msg, wp, ((y & 0xFFFF) << 16) | (x & 0xFFFF))


def posted_click(widget, pos):
    _post(widget, pos, WM_MOUSEMOVE, 0)
    pump(0.05)
    _post(widget, pos, WM_LBUTTONDOWN, 1)
    pump(0.05)
    _post(widget, pos, WM_LBUTTONUP, 0)


def posted_menu_click(watch, command, wait):
    bar, top, menu = file_menu()
    posted_click(bar, bar.actionGeometry(top).center())
    pump(0.5)
    opened = menu.isVisible()
    pump(wait)
    act = entry(menu, command)
    probe(menu, menu.actionGeometry(act).center())
    watch.arm()
    posted_click(menu, menu.actionGeometry(act).center())
    pump(2.0)
    return opened, act.isEnabled()


def main():
    import shutil

    from cam2027.gui import standalone

    standalone.is_standalone = lambda: True  # logiciel tel que livré (menus réduits, accueil)
    standalone.install_manipulator()
    BarSpy.start()
    FreeCADGui.activateWorkbench("CAM2027Workbench")
    pump(5.0)
    FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Dialog").SetBool("DontUseNativeDialog", True)
    src = os.path.join(OUT, "h1-projet.FCStd")
    shutil.copy(PROJECT, src)
    t = time.time()
    FreeCAD.openDocument(src)
    say("open", s="%.1f" % (time.time() - t))
    pump(15.0)  # fin du chargement et des calculs différés
    doc = FreeCAD.ActiveDocument
    say("doc", name=doc.Name if doc else None, objects=len(doc.Objects) if doc else 0)
    watch = ModalWatch()
    state("loaded")
    BarSpy.report("loaded")

    if MODE == "save":
        return save_feedback(doc, watch)
    if MODE == "driver":
        return driver_artifact(watch)
    bar, top, menu = file_menu()
    say("menu", title=top.text(), entries="|".join("%s=%s" % (a.objectName(), a.text().replace(" ", "_"))
                                                   for a in menu.actions() if not a.isSeparator()))
    mdi = FreeCADGui.getMainWindow().findChild(QtWidgets.QMdiArea)
    say("subwindows", titles="|".join(w.windowTitle().replace(" ", "_") for w in mdi.subWindowList()))
    fired = {"Std_SaveAs": 0, "Std_CloseActiveWindow": 0}
    for name in fired:
        entry(menu, name).triggered.connect(lambda *_a, n=name: fired.__setitem__(n, fired[n] + 1))

    # autre fenêtre de Fraiz active (panneau flottant, ou fenêtre Fraiz pas au premier plan comme sous le pilote)
    other = QtWidgets.QWidget(None, QtCore.Qt.Tool)
    other.setWindowTitle("H1 other")
    other.resize(200, 100)

    def deactivate():
        other.show()
        other.activateWindow()
        other.raise_()
        pump(0.5)

    def activate():
        other.hide()
        mw = FreeCADGui.getMainWindow()
        mw.activateWindow()
        pump(0.5)

    plan = [("active", "trigger", "Std_SaveAs", 0.0), ("active", "posted", "Std_SaveAs", 0.0),
            ("active", "posted", "Std_SaveAs", WAIT), ("inactive", "trigger", "Std_SaveAs", 0.0),
            ("inactive", "posted", "Std_SaveAs", 0.0), ("inactive", "posted", "Std_SaveAs", WAIT),
            ("inactive", "posted", "Std_CloseActiveWindow", 0.0), ("inactive", "trigger", "Std_CloseActiveWindow", 0.0),
            ("active", "posted", "Std_CloseActiveWindow", 0.0), ("active", "trigger", "Std_CloseActiveWindow", 0.0)]
    for where, how, command, wait in plan:
        (activate if where == "active" else deactivate)()
        state("before_%s_%s" % (where, how))
        n0, docs0 = fired[command], len(FreeCAD.listDocuments())
        t = time.time()
        if how == "trigger":
            act = entry(menu, command)
            opened, enabled = True, act.isEnabled()
            watch.arm()
            act.trigger()
            pump(1.0)
        else:
            opened, enabled = posted_menu_click(watch, command, wait)
        say("try", command=command, where=where, how=how, wait=wait, menu_opened=opened, enabled=enabled,
            fired=fired[command] - n0, modal=watch.seen[:1], docs_before=docs0,
            docs_after=len(FreeCAD.listDocuments()), s="%.1f" % (time.time() - t))
        if menu.isVisible():
            menu.hide()
        pump(0.3)


class BarSpy(QtCore.QObject):
    """Reconstructions de la barre de menus (menus ajoutés / retirés), avec leur instant."""

    t0 = time.time()
    events = []
    spy = None

    def eventFilter(self, obj, event):
        if event.type() in (QtCore.QEvent.ActionAdded, QtCore.QEvent.ActionRemoved):
            kind = "add" if event.type() == QtCore.QEvent.ActionAdded else "rem"
            BarSpy.events.append("%s@%.1f" % (kind, time.time() - BarSpy.t0))
        return False

    @classmethod
    def start(cls):
        cls.spy = cls()
        FreeCADGui.getMainWindow().menuBar().installEventFilter(cls.spy)

    @classmethod
    def report(cls, tag):
        # suites d'événements groupées : une reconstruction = une rafale
        say("menubar", tag=tag, n=len(cls.events), first=cls.events[:3], last=cls.events[-3:])


def driver_artifact(watch):
    """Clic posté sur l'entrée de menu, avec ou sans mouvement de souris ailleurs entre l'appui et le relâché (le
    vrai curseur de l'utilisateur qui bouge : le menu ouvert capture la souris)."""
    for outside in (False, True, False, True):
        bar, top, menu = file_menu()
        act = entry(menu, "Std_SaveAs")
        fired = []
        def hit(*_a):
            fired.append(1)

        act.triggered.connect(hit)
        posted_click(bar, bar.actionGeometry(top).center())
        pump(0.5)
        opened = menu.isVisible()
        pos = menu.actionGeometry(act).center()
        watch.arm()
        _post(menu, pos, WM_MOUSEMOVE, 0)
        pump(0.05)
        _post(menu, pos, WM_LBUTTONDOWN, 1)
        pump(0.05)
        if outside:
            _post(menu, QtCore.QPoint(menu.width() + 300, pos.y() + 200), WM_MOUSEMOVE, 0)
            pump(0.05)
        _post(menu, pos, WM_LBUTTONUP, 0)
        pump(1.5)
        say("driver", move_between=outside, menu_opened=opened, fired=len(fired), modal=watch.seen[:1],
            menu_still_open=menu.isVisible())
        act.triggered.disconnect(hit)
        if menu.isVisible():
            menu.hide()
        pump(0.5)


def native_dialog_hwnd():
    """Dialogue natif de Windows (classe #32770) visible de ce processus, ou 0."""
    user32 = ctypes.windll.user32
    pid = os.getpid()
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _l):
        p = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, buf, 64)
            if buf.value == "#32770":
                found.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else 0


def save_feedback(doc, watch):
    """C088 : délai du dialogue natif d'« Enregistrer sous » ; C091 : retour visible après un vrai enregistrement."""
    mw = FreeCADGui.getMainWindow()
    grp = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Dialog")
    act = next(a for m in mw.findChildren(QtWidgets.QMenu) for a in m.actions() if a.objectName() == "Std_SaveAs")
    # 1. dialogue natif (celui de l'utilisateur) : délai d'apparition, refermé
    grp.SetBool("DontUseNativeDialog", False)
    watch.t0 = None
    for i in range(2):
        seen = {}
        t0 = time.time()

        def poll():
            h = native_dialog_hwnd()
            if h and "t" not in seen:
                seen["t"] = time.time() - t0
                ctypes.windll.user32.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE

        timer = QtCore.QTimer()
        timer.timeout.connect(poll)
        timer.start(20)
        act.trigger()
        timer.stop()
        pump(0.5)
        say("native_dialog", attempt=i, shown_after=("%.2f" % seen["t"]) if seen else None,
            total="%.2f" % (time.time() - t0))
    grp.SetBool("DontUseNativeDialog", True)

    # 2. vrai enregistrement par le dialogue Qt : chronologie des retours visibles
    from cam2027.gui import shell

    target = os.path.join(OUT, "h1-saved.FCStd")
    if os.path.exists(target):
        os.remove(target)
    marks = []
    t0 = [time.time()]

    def mark(what):
        marks.append("%s@%.2f" % (what, time.time() - t0[0]))

    class Spy(QtCore.QObject):
        def eventFilter(self, obj, event):
            if event.type() == QtCore.QEvent.Paint and isinstance(obj, QtWidgets.QLabel):
                text = obj.text().split("·")[-1].split("<")[0].strip().replace(" ", "_")
                if text != getattr(self, "painted", None):
                    self.painted = text
                    mark("label_painted=" + text)
            if event.type() == QtCore.QEvent.ModifiedChange:
                mark("%s_modified=%s" % ("main" if obj is mw else "view", obj.isWindowModified()))
            return False

    spy = Spy()
    mw.installEventFilter(spy)
    for w in mw.findChild(QtWidgets.QMdiArea).subWindowList():
        w.widget().installEventFilter(spy)
    sh = shell.shell()
    last = {"label": None, "status": None}
    mw.statusBar().messageChanged.connect(lambda m: mark("message=" + m.replace(" ", "_")))
    if sh is not None:
        sh.project_label.installEventFilter(spy)

    def poll2():
        label = sh.project_label.text() if sh is not None else ""
        status = mw.statusBar().currentMessage()
        if label != last["label"]:
            last["label"] = label
            mark("label=" + label.split("·")[-1].split("<")[0].strip().replace(" ", "_"))
        if status != last["status"]:
            last["status"] = status
            mark("status=" + status.replace(" ", "_"))

    timer = QtCore.QTimer()
    timer.timeout.connect(poll2)
    timer.start(10)
    watch.t0 = None

    def accept():
        w = QtWidgets.QApplication.activeModalWidget()
        if isinstance(w, QtWidgets.QFileDialog):
            mark("dialog")
            w.selectFile(target)
            t0[0] = time.time()
            mark("accept")
            w.accept()
        else:
            QtCore.QTimer.singleShot(20, accept)

    QtCore.QTimer.singleShot(20, accept)
    act.trigger()
    mark("command_returned")
    pump(6.0)
    timer.stop()
    say("save_timeline", saved=os.path.exists(target), marks="|".join(marks))


def run():
    try:
        main()
    except Exception:  # noqa: BLE001
        say("error", trace=traceback.format_exc().replace("\n", " | "))
    finally:
        BarSpy.report("end")
        say("done")
        QtCore.QTimer.singleShot(500, lambda: os._exit(0))


QtCore.QTimer.singleShot(3000, run)
