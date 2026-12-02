# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios F1 (nuit 6) : l'interface pendant un calcul 4 axes sur un gros maillage, comme l'utilisateur.

Modèle : ``F1_MODEL`` (la carpe koï de l'utilisateur, 1,15 M triangles, copiée, jamais modifiée), sinon la figurine.
La page « Usinage rotatif » est posée dans le vrai panneau (pas le pilote), remplie, et « Appliquer » est cliqué
depuis la boucle d'événements (minuterie), comme un clic. Pendant le calcul, un fil de mesure relève toutes les
0,5 s : fenêtre « Ne répond pas » (``IsHungAppWindow`` de Windows), rendus de main (``GUI_STATS``), processus de
calcul vivants ; une minuterie de la boucle principale relève la plus longue pause, les documents ouverts (les
temporaires ``tmpXXXX`` ne doivent pas être visibles dans l'arbre) et le dialogue (rempli, visible).

- ``f1-carp-stop`` : « Ébauche 4 axes » fraise plate de 6 mm ; « Arrêter le calcul » cliqué après ``F1_STOP_S``
  secondes (20 par défaut) : tous les processus de calcul arrêtés en 5 s, l'interface jamais figée ;
- ``f1-carp-kill`` : « Finition 4 axes », un processus de calcul tué par PID (point 9) ;
- ``f1-carp`` : les trois sur le même projet (un seul import) : arrêt, processus tué, nouveau calcul arrêté.
"""

import os
import shutil
import threading
import time

import FreeCAD

G = None
NOTES = r"C:\Users\damou\AppData\Local\Claude-Data\claude_pzs8sxrjxfjjc\side-session-notes\local_1b6a2a22-0ca4-416f-bece-1ed370ba0168"
MODEL = os.environ.get("F1_MODEL", os.path.join(NOTES, "figurine.stl"))
STOP_S = float(os.environ.get("F1_STOP_S", "20"))
#: Windows marque une fenêtre « Ne répond pas » après 5 s sans lire ses messages
HUNG_S = 5.0
#: relevés du fil de mesure, écrits au fil de l'eau (lisibles même si l'interface reste figée)
TRACE = os.environ.get("F1_TRACE")


class Watch(object):
    """Mesures pendant un calcul : fil à part (Windows, processus) + minuterie de la boucle principale."""

    def __init__(self, scenario, procs):
        from PySide import QtCore

        import FreeCADGui
        from cam2027.project import operations

        self.scenario = scenario
        self.procs = procs
        self.ops = operations
        self.hwnd = int(FreeCADGui.getMainWindow().winId())
        self.samples = []
        self.hung = 0
        self.worst_gap = 0.0
        self.last_tick = time.time()
        self.tmp_docs = set()
        self.tree_tmp = set()
        self.dialog_hidden = 0
        self.dialog_seen = 0
        self.page = None
        self.halt = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self._tick)

    def start(self):
        import FreeCADGui

        self.slow_updates = []  # rendus de main de plus de 0,5 s (durée, instant)
        real = self.real_update = FreeCADGui.updateGui

        def update():
            t = time.time()
            try:
                return real()
            finally:
                if time.time() - t > 0.5:
                    self.slow_updates.append((round(time.time() - t, 2), round(t - self.t0, 1)))

        FreeCADGui.updateGui = update
        if TRACE:  # piles de tous les fils toutes les 2 s, même quand le fil principal garde la main en C++
            import faulthandler

            self.fh = open(TRACE + ".stacks.txt", "a", encoding="utf-8")
            faulthandler.dump_traceback_later(2.0, repeat=True, file=self.fh)
        self.t0 = time.time()
        self.last_tick = self.t0
        self.thread.start()
        self.timer.start(100)

    def stop(self):
        import FreeCADGui

        FreeCADGui.updateGui = self.real_update
        if TRACE:
            import faulthandler

            faulthandler.cancel_dump_traceback_later()
            self.fh.close()
        self.halt.set()
        self.thread.join(5)
        self.timer.stop()

    def alive(self):
        return [p for p in self.procs if p.poll() is None]

    def _run(self):
        import ctypes

        user32 = ctypes.windll.user32
        while not self.halt.wait(0.5):
            hung = bool(user32.IsHungAppWindow(self.hwnd))
            self.hung += hung
            row = (round(time.time() - self.t0, 1), hung, self.ops.GUI_STATS["calls"], len(self.alive()),
                   round(time.time() - self.last_tick, 2), self.slow_updates[-3:])
            self.samples.append(row)
            if hung or len(self.samples) % 10 == 0:
                FreeCAD.Console.PrintMessage("[f1] t %s hung %s gui calls %s workers %s gap %s slow %s\n" % row)
            if TRACE:
                where = ""
                if row[4] > 1.0:  # boucle d'événements arrêtée : où est le fil principal
                    import sys

                    f = sys._current_frames().get(threading.main_thread().ident)
                    stack = []
                    while f is not None and len(stack) < 12:
                        stack.append("%s:%s:%d" % (os.path.basename(f.f_code.co_filename), f.f_code.co_name,
                                                   f.f_lineno))
                        f = f.f_back
                    where = " main " + " < ".join(stack)
                with open(TRACE, "a", encoding="utf-8") as fp:
                    fp.write("%s t %s hung %s gui calls %s workers %s gap %s slow %s%s\n" % ((self.scenario,) + row + (where,)))

    def _tick(self):
        import FreeCADGui
        from PySide import QtWidgets

        now = time.time()
        self.worst_gap = max(self.worst_gap, now - self.last_tick)
        self.last_tick = now
        for name, doc in FreeCAD.listDocuments().items():
            if name.startswith("tmp"):
                self.tmp_docs.add(name)
        tree = [w for w in FreeCADGui.getMainWindow().findChildren(QtWidgets.QTreeWidget)
                if w.objectName() in ("treeWidget",) or type(w).__name__ == "TreeWidget"]
        for t in tree:
            for i in range(t.topLevelItemCount()):
                top = t.topLevelItem(i)
                for k in range(top.childCount()):
                    if top.child(k).text(0).startswith("tmp"):
                        self.tree_tmp.add(top.child(k).text(0))
        if self.page is not None:
            try:
                self.dialog_seen += 1
                if not self.page.dialog.isVisible():
                    self.dialog_hidden += 1
            except RuntimeError:
                pass


def _carp_project(scenario, tmp):
    from tests import gui_scenarios_n5f5 as f5
    from tests import gui_scenarios_n6r as n6r
    from tests import gui_scenarios_v4 as v4

    n6r.G = f5.G = v4.G = G
    copy = os.path.join(tmp, "r-figurine.stl")
    if not os.path.isfile(copy):
        shutil.copyfile(MODEL, copy)  # fichier de l'utilisateur : copie seulement
    c4 = __import__("tests.gui_scenarios_c4", fromlist=["*"])
    real = c4._machine_with_a
    try:
        c4._machine_with_a = lambda h: (real(h), v4._wrap400(h))
        return n6r._figurine_round(scenario, tmp, radius=24.5, length=230.0, fit=False)
    finally:
        c4._machine_with_a = real


def _launch(scenario, proj, kind, tool_name, watch):
    """« Usinage rotatif » dans le vrai panneau, ``kind`` et ``tool_name`` choisis, « Appliquer » cliqué depuis la
    boucle d'événements ; retourne la page."""
    from PySide import QtCore

    from cam2027.gui import commands, inspector, shell

    tool = [t for t in proj.library.search(tool_name)][0]
    asm = proj.library.assemblies_for_tool(tool.id)[0].id
    hook, inspector.page_hook = inspector.page_hook, None
    try:
        commands.open_wrap_dialog(proj, rotary=True)
    finally:
        inspector.page_hook = hook
    page = shell.inspector().page
    dlg = page.dialog
    G.combo_select(G.find_combo_with(dlg, kind), kind)
    dlg.asm.user_chose = True
    dlg.asm.set_assembly(asm)
    dlg._fill_presets()
    if os.environ.get("F1_STEPOVER"):
        if hasattr(dlg, "manual_stepover"):
            dlg.manual_stepover.setChecked(True)
        dlg.stepover.setValue(float(os.environ["F1_STEPOVER"]))
    watch.page = page
    QtCore.QTimer.singleShot(50, page.primary_button.click)
    return page


def _click_stop():
    from PySide import QtWidgets

    for w in QtWidgets.QApplication.topLevelWidgets():
        if isinstance(w, QtWidgets.QProgressDialog) and w.isVisible():
            for b in w.findChildren(QtWidgets.QPushButton):
                b.click()
                return True
    return False


def _loop_until(cond, seconds):
    from tests import gui_scenarios_rs as rs

    end = time.time() + seconds
    while time.time() < end and not cond():
        rs._loop(0.2)


ROUGH = ("stop", "rotary4_rough", "6 mm flat end mill")
KILL_FINISH = ("kill", "rotary4_finish", "6 mm ball end mill")


def scenario_stop(scenario, tmp, rounds=(ROUGH,)):
    """Calculs successifs sur le même projet : ``("stop", ...)`` « Arrêter le calcul » cliqué ``STOP_S`` secondes
    après le départ des processus ; ``("kill", ...)`` (point 9) un processus de calcul tué par PID, comme
    l'utilisateur : calcul annulé avec un message clair, jamais refait en série dans le fil de l'interface. Ensuite :
    aucun processus vivant, aucun relancé par le recalcul automatique dans les 10 s."""
    from PySide import QtCore

    from cam2027.project import recovery, workers

    proj = _carp_project(scenario, tmp)
    if proj is None:
        return
    G.log("  F1 %s: model %s, %d triangles" % (scenario, os.path.basename(MODEL), sum(
        getattr(o, "Mesh", None).CountFacets if hasattr(o, "Mesh") else 0 for o in proj.job.Model.Group)))
    procs = []
    real_start = workers.start

    def start(*a, **k):
        p = real_start(*a, **k)
        procs.append(p)
        return p

    workers.start = start
    try:
        for r, (action, kind, tool) in enumerate(rounds):
            kill = action == "kill"
            if [p for p in procs if p.poll() is None]:
                G.problem(scenario, "round %d starts with %d live workers" % (r, len([p for p in procs if p.poll() is None])))
            n0 = len(procs)
            watch = Watch(scenario, procs)
            stopped = {}
            watch.start()
            recovery.LAST.clear()
            page = _launch(scenario, proj, kind, tool, watch)
            first = {}

            def poll(stopped=stopped, first=first, n0=n0):
                if "at" in stopped or len(procs) <= n0:
                    return
                first.setdefault("t", time.time())
                if time.time() - first["t"] >= STOP_S:
                    stop_later(stopped)

            poller = QtCore.QTimer()
            poller.timeout.connect(poll)
            poller.start(500)

            def stop_later(stopped=stopped, kill=kill):
                stopped["at"] = time.time()
                if kill:
                    victims = watch.alive()
                    if victims:
                        victims[0].kill()
                    stopped["clicked"] = bool(victims)
                else:
                    stopped["clicked"] = _click_stop()

            # boucle d'événements réelle ; le calcul tourne dans le clic (comme pour l'utilisateur)
            _loop_until(lambda: "at" in stopped and not watch.alive() or watch.hung * 0.5 > 120, STOP_S + 1800)
            poller.stop()
            t_stop = stopped.get("at")
            dead_after = None
            if t_stop:
                _loop_until(lambda: not watch.alive(), 30)
                dead_after = time.time() - t_stop
                n1 = len(procs)
                _loop_until(lambda: False, 10)  # le recalcul automatique ne relance rien
                if len(procs) > n1:
                    G.problem(scenario, "%d workers started again by themselves after the stop" % (len(procs) - n1))
            watch.stop()
            alive = watch.alive()
            G.log("  F1 %s round %d: %d workers started, stop clicked %s, %d alive %s s after, hung %.1f s, "
                  "worst event gap %.2f s, GUI calls %d, tmp docs %s, tmp in tree %s, dialog hidden %d/%d" % (
                      scenario, r, len(procs), stopped.get("clicked"), len(alive),
                      None if dead_after is None else round(dead_after, 1), watch.hung * 0.5, watch.worst_gap,
                      watch.ops.GUI_STATS["calls"], sorted(watch.tmp_docs), sorted(watch.tree_tmp),
                      watch.dialog_hidden, watch.dialog_seen))
            G.log("  F1 %s round %d: slow GUI updates (s, at) %s" % (scenario, r, watch.slow_updates[:20]))
            for _w in range(20):
                G.pump(0.05)
            msgs = G.driver.take()
            saved = recovery.LAST.get("path")
            G.log("  F1 %s round %d: messages %s" % (scenario, r, [t[:400] for _k, t in msgs]))
            G.log("  F1 %s round %d: recovery copy %s (%s s, %s bytes)" % (
                scenario, r, saved, round(recovery.LAST.get("seconds", 0), 1),
                os.path.getsize(saved) if saved and os.path.isfile(saved) else None))
            if not saved or not os.path.isfile(saved):
                G.problem(scenario, "no recovery copy of the project before the computation")
            if kill and not any(("processus de calcul" in t or "computation process" in t) for _k, t in msgs):
                G.problem(scenario, "no clear message after a worker was killed: %s" % [t[:200] for _k, t in msgs])
            if not procs:
                G.problem(scenario, "no parallel worker started (model too small?)")
            if not stopped.get("clicked"):
                G.problem(scenario, "Stop / kill not done (computation over or GUI frozen)")
            if alive:
                G.problem(scenario, "%d worker(s) still alive after Stop / kill" % len(alive))
                for p in alive:  # nos processus : arrêtés pour la suite
                    p.kill()
            if watch.hung:
                G.problem(scenario, "Windows marked Fraiz 'Not responding' for %.1f s" % (watch.hung * 0.5))
            if watch.worst_gap > 2.0:
                G.problem(scenario, "event loop paused %.1f s" % watch.worst_gap)
            if watch.tree_tmp:
                G.problem(scenario, "temporary documents visible in the tree: %s" % sorted(watch.tree_tmp))
            if watch.dialog_hidden:
                G.problem(scenario, "rotary dialog hidden during the computation (%d/%d ticks)" % (
                    watch.dialog_hidden, watch.dialog_seen))
            try:
                from cam2027.gui import shell

                shell.inspector().close_page()
            except Exception:
                pass
            G.pump(0.3)
    finally:
        workers.start = real_start
        for p in procs:
            if p.poll() is None:
                p.kill()


def _run(name, fn):
    import traceback

    try:
        fn()
    except Exception:
        G.problem(name, "scenario crashed:\n%s" % traceback.format_exc())


def scenarios(h, files, tmp):
    global G
    import types

    G = types.SimpleNamespace(**h)
    return (
        ("f1-carp-stop", lambda: _run("f1-carp-stop", lambda: scenario_stop("f1-carp-stop", tmp))),
        ("f1-carp-kill", lambda: _run("f1-carp-kill", lambda: scenario_stop("f1-carp-kill", tmp, (KILL_FINISH,)))),
        # le tout sur le même projet (un seul import de la carpe) : arrêt, processus tué, nouveau calcul arrêté
        ("f1-carp", lambda: _run("f1-carp", lambda: scenario_stop("f1-carp", tmp, (ROUGH, KILL_FINISH, ROUGH)))),
    )
