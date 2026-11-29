# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios du flux F5 (nuit 5 : pauses et mémoire de la finition à crête constante), appelés par
``gui_scenarios.py``.

- ``n5-scallop-pauses`` : dôme de ``scallop-dome`` : plus longue pause de l'interface (horloge Qt 50 ms) pendant
  « Calculer », durée des étapes, mémoire de pointe (échantillonnée par un autre processus), mémoire gardée après,
  empreinte du parcours (identique avant / après une modification).
- ``n5-scallop-figurine`` : la figurine de l'utilisateur (copie, ``F5_FIGURINE``) dans un brut rond : mêmes mesures.
- ``n5-scallop-stop`` : « Arrêter le calcul » cliqué ``F5_STOP_AFTER`` s après le début du calcul de la figurine :
  délai avant que la main revienne, parcours marqué incomplet.

Plafonds (``F5_MAX_PAUSE`` s) : un dépassement est un PROBLEM.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback

import FreeCAD
import FreeCADGui

G = None
NOTES = r"C:\Users\damou\AppData\Local\Claude-Data\claude_pzs8sxrjxfjjc\side-session-notes\local_1b6a2a22-0ca4-416f-bece-1ed370ba0168"
FIGURINE = os.environ.get("F5_FIGURINE", os.path.join(NOTES, "figurine.stl"))
MAX_PAUSE = float(os.environ.get("F5_MAX_PAUSE", "1.0"))
STOP_AFTER = float(os.environ.get("F5_STOP_AFTER", "4.0"))
#: délai maximal entre « Arrêter le calcul » et la fin du calcul
MAX_STOP_DELAY = float(os.environ.get("F5_MAX_STOP_DELAY", "1.5"))
#: réglages de la figurine (crête, intervalle d'échantillonnage) : aux réglages par défaut, plus de 25 min
FIG_SCALLOP = float(os.environ.get("F5_FIG_SCALLOP", "0.1"))
FIG_SAMPLE = float(os.environ.get("F5_FIG_SAMPLE", "0.5"))
#: journal écrit au fil du calcul (lisible même si le banc est arrêté)
LOG = os.environ.get("F5_LOG")


def note(msg):
    if LOG:
        with open(LOG, "a", encoding="utf-8") as fp:
            fp.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))

_SAMPLER = r"""
import ctypes, ctypes.wintypes as w, os, sys, time
class PMC(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("PageFaultCount", w.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t)]
pid, out = int(sys.argv[1]), sys.argv[2]
k = ctypes.windll.kernel32
k.OpenProcess.restype = w.HANDLE
k.K32GetProcessMemoryInfo.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD]
h = k.OpenProcess(0x1000 | 0x0010, False, pid)
c = PMC(); c.cb = ctypes.sizeof(PMC)
ws = pb = 0
while not os.path.exists(out + ".stop"):
    k.K32GetProcessMemoryInfo(h, ctypes.byref(c), c.cb)
    ws, pb = max(ws, c.WorkingSetSize), max(pb, c.PagefileUsage)
    time.sleep(0.02)
open(out, "w").write("%d %d" % (ws, pb))
"""


def _memory():
    """(ensemble de travail, octets privés) du processus, en Mo."""
    import ctypes
    import ctypes.wintypes as w

    class PMC(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("PageFaultCount", w.DWORD)] + [(n, ctypes.c_size_t) for n in (
            "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
            "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

    c = PMC()
    c.cb = ctypes.sizeof(PMC)
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = w.HANDLE
    k.K32GetProcessMemoryInfo.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD]
    k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return c.WorkingSetSize / 1048576.0, c.PagefileUsage / 1048576.0


class _Sampler(object):
    """Mémoire de pointe vue d'un autre processus (le fil principal est pris par OpenCamLib)."""

    def __enter__(self):
        exe = os.path.join(FreeCAD.getHomePath(), "bin", "python.exe")
        self.out = os.path.join(tempfile.mkdtemp(), "mem.txt")
        self.proc = subprocess.Popen([exe, "-I", "-c", _SAMPLER, str(os.getpid()), self.out])
        time.sleep(0.3)
        return self

    def __exit__(self, *_exc):
        open(self.out + ".stop", "w").close()
        self.proc.wait(10)
        try:
            ws, pb = (int(v) for v in open(self.out).read().split())
        except Exception:
            ws = pb = 0
        self.peak = (ws / 1048576.0, pb / 1048576.0)
        return False


class _Gaps(object):
    """Pauses de l'interface : horloge Qt de 50 ms, plus long écart entre deux tops."""

    def __init__(self, stages):
        from PySide import QtCore

        self.stages = stages
        self.last = time.time()
        self.worst = (0.0, "")
        self.pauses = []
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.tick)
        self.timer.start(50)

    def tick(self):
        now = time.time()
        gap = now - self.last
        if gap > 0.3:
            self.pauses.append((round(gap, 2), self.stages.current))
            if gap > 1.0:
                note("pause %.2f s in %s" % (gap, self.stages.current))
        if gap > self.worst[0]:
            self.worst = (gap, self.stages.current)
        self.last = now


class _Stages(object):
    """Durée des étapes du calcul (fonctions de ``scallop`` enveloppées le temps de la mesure)."""

    NAMES = ("make_stl", "triangles", "geodesic", "iso_lines", "_cover", "_ridge_lines", "order_passes", "moves_for",
             "refine_steep", "path_commands", "compute_passes")

    def __init__(self):
        self.current = "-"
        self.total = {}
        self.saved = []

    def __enter__(self):
        from cam2027.project import scallop

        def wrap(fn, name):
            def inner(*a, **k):
                prev, self.current = self.current, name
                t = time.time()
                try:
                    return fn(*a, **k)
                finally:
                    dt = time.time() - t
                    self.total[name] = self.total.get(name, 0.0) + dt
                    self.current = prev
                    if dt > 1.0:
                        note("stage %s %.1f s" % (name, dt))
            return inner

        for name in self.NAMES:
            fn = getattr(scallop, name, None)
            if fn is not None:
                self.saved.append((scallop, name, fn))
                setattr(scallop, name, wrap(fn, name))
        for owner, name in ((scallop.Surface, "drop"), (scallop.ObjectScallop, "opExecute")):
            fn = owner.__dict__[name]
            self.saved.append((owner, name, fn))
            setattr(owner, name, wrap(fn, name))
        self._watch = True
        threading.Thread(target=self._watchdog, daemon=True).start()
        import gc

        self._gc_t = 0.0
        gc.callbacks.append(self._gc)
        return self

    def _gc(self, phase, info):
        """Ramassage des cycles de Python : long sur un gros processus (tient le verrou de Python)."""
        if phase == "start":
            self._gc_t = time.time()
        elif time.time() - self._gc_t > 0.5:
            note("gc generation %s %.2f s in %s (%s collected)" % (info.get("generation"), time.time() - self._gc_t,
                                                                  self.current, info.get("collected")))

    def _watchdog(self):
        """Pause longue pendant du Python (le fil obtient la main) : pile du fil principal, une fois par lieu."""
        main = threading.main_thread().ident
        seen = set()
        while self._watch:
            time.sleep(0.5)
            gaps = getattr(self, "gaps", None)
            if gaps is None or time.time() - gaps.last < 2.0:
                continue
            frame = sys._current_frames().get(main)
            where = []
            while frame is not None and len(where) < 6:
                where.append("%s:%d" % (frame.f_code.co_name, frame.f_lineno))
                frame = frame.f_back
            key = tuple(where[:3])
            if key not in seen:
                seen.add(key)
                note("in pause (%s): %s" % (self.current, " < ".join(where)))

    def __exit__(self, *_exc):
        self._watch = False
        import gc

        gc.callbacks.remove(self._gc)
        for owner, name, fn in self.saved:
            setattr(owner, name, fn)
        return False


def fingerprint(op):
    """Nombre de commandes et empreinte du G-code (parcours identique ou non)."""
    cmds = op.Path.Commands
    text = "\n".join(c.toGCode() for c in cmds)
    return len(cmds), hashlib.md5(text.encode()).hexdigest()[:12]


def _add_scallop(scenario):
    FreeCADGui.Selection.clearSelection()
    G.driver.handlers[G.tr("Add operation")] = lambda dlg: (G.combo_select(G.find_combo_with(dlg, "scallop"), "scallop"), True)[1]
    G.run_command(scenario, "CAM2027_AddOperation")
    G.accept_open_editors(scenario)
    proj = G.project()
    ops = proj.operations() if proj is not None else []
    if not ops:
        G.problem(scenario, "no scallop operation created")
    return proj, ops


def measure_compute(scenario, proj, stop_after=None):
    """« Calculer » mesuré ; ``stop_after`` : « Arrêter le calcul » cliqué après ce délai (s)."""
    import gc

    from PySide import QtCore, QtWidgets

    seen = {}

    def click_stop():
        dlg = QtWidgets.QApplication.activeModalWidget()
        seen["stop_at"] = time.time()
        button = dlg.findChild(QtWidgets.QPushButton) if isinstance(dlg, QtWidgets.QProgressDialog) else None
        if button is not None:
            button.click()  # comme l'utilisateur (``QProgressDialog.cancel`` n'émet pas ``canceled``)
        else:
            seen["no_dialog"] = repr(dlg)

    for o in proj.operations():  # déjà calculée à la fermeture de l'éditeur : « Calculer » la refait
        proj.base_operation(o).touch()
    gc.collect()
    before = _memory()
    stages = _Stages()
    with stages:
        gaps = stages.gaps = _Gaps(stages)
        if stop_after is not None:
            QtCore.QTimer.singleShot(int(stop_after * 1000), click_stop)
        with _Sampler() as mem:
            t0 = time.time()
            G.run_command(scenario, "CAM2027_Compute")
            seen["end"] = time.time()
        gaps.timer.stop()
    gc.collect()
    G.pump(0.5)
    after = _memory()
    seen.update(seconds=seen["end"] - t0, worst=gaps.worst, pauses=gaps.pauses, stages=stages.total,
                before=before, peak=mem.peak, after=after)
    from cam2027.project import operations

    note("%s compute %.1f s worst %s, stops raised at %s" % (scenario, seen["seconds"], gaps.worst,
                                                           operations.GUI_STATS["stops"][-8:]))
    G.log("  F5 %s: compute %.1f s, longest pause %.2f s in %s, pauses > 0.3 s: %s" % (
        scenario, seen["seconds"], gaps.worst[0], gaps.worst[1], gaps.pauses[:12]))
    G.log("  F5 %s: stages %s" % (scenario, {k: round(v, 2) for k, v in sorted(stages.total.items())}))
    G.log("  F5 %s: memory MB (working set, private) before %s peak %s after %s" % (
        scenario, tuple(round(v) for v in before), tuple(round(v) for v in mem.peak), tuple(round(v) for v in after)))
    return seen


def scenario_dome(scenario, tmp):
    import Part

    V = FreeCAD.Vector
    dome = Part.makeSphere(25.0, V(30, 20, -15)).common(Part.makeBox(60, 40, 30, V(0, 0, 5)))
    path = os.path.join(tmp, "f5-dome.step")
    Part.makeBox(60, 40, 5).fuse(dome).removeSplitter().exportStep(path)
    from cam2027.project import scallop

    G.log("  F5 module %s" % scallop.__file__)
    proj = G.new_project(scenario, "F5 dome")
    G.driver.open_files.append(path)
    G.run_command(scenario, "CAM2027_ImportModel")
    G.run_command(scenario, "CAM2027_StockFixture")
    proj, ops = _add_scallop(scenario)
    if not ops:
        return
    seen = measure_compute(scenario, proj)
    op = proj.base_operation(ops[0])
    G.log("  F5 %s: state %s, path %s" % (scenario, proj.operation_state(ops[0]), fingerprint(op)))
    if seen["worst"][0] > MAX_PAUSE:
        G.problem(scenario, "interface paused %.2f s (> %.1f s) in %s" % (seen["worst"][0], MAX_PAUSE, seen["worst"][1]))
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def _figurine_project(scenario, tmp):
    if not os.path.isfile(FIGURINE):
        G.log("  F5 %s: %s not found, skipped" % (scenario, FIGURINE))
        return None, []
    copy = os.path.join(tmp, "f5-figurine.stl")
    if not os.path.isfile(copy):
        shutil.copyfile(FIGURINE, copy)  # fichier de l'utilisateur : copie seulement
    proj = G.new_project(scenario, "F5 figurine")
    if proj is None:
        return None, []
    proj.create_job([], stock={"kind": "cylinder", "radius": 45.0, "height": 125.0, "origin": [0.0, 0.0, 0.0]})
    G.driver.handlers[G.tr("Import a 3D model")] = lambda page: True
    G.driver.open_files.append(copy)
    t0 = time.time()
    G.run_command(scenario, "CAM2027_ImportModel")
    proj = G.project()
    G.log("  F5 %s: import %.1f s, models %s" % (scenario, time.time() - t0,
                                                  [m.Label for m in proj.job.Model.Group] if proj.has_job else None))
    return _add_scallop(scenario)


def _light(proj, ops):
    base = proj.base_operation(ops[0])
    base.ScallopHeight = FIG_SCALLOP
    base.SampleInterval = FIG_SAMPLE
    G.log("  F5 figurine: scallop %s, sample %s, tool %s" % (FIG_SCALLOP, FIG_SAMPLE, base.ToolController.Label))


def scenario_figurine(scenario, tmp):
    proj, ops = _figurine_project(scenario, tmp)
    if not ops:
        return
    _light(proj, ops)
    shape = proj.job.Model.Group[0].Shape
    kids = shape.childShapes()
    G.log("  F5 %s: model shape %s, %d children (%s)" % (scenario, shape.ShapeType, len(kids),
                                                       kids[0].ShapeType if kids else None))
    del shape, kids
    seen = measure_compute(scenario, proj)
    op = proj.base_operation(ops[0])
    G.log("  F5 %s: state %s, path %s" % (scenario, proj.operation_state(ops[0]), fingerprint(op)))
    if seen["worst"][0] > MAX_PAUSE:
        G.problem(scenario, "interface paused %.2f s (> %.1f s) in %s" % (seen["worst"][0], MAX_PAUSE, seen["worst"][1]))
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenario_stop(scenario, tmp):
    proj, ops = _figurine_project(scenario, tmp)
    if not ops:
        return
    _light(proj, ops)
    seen = measure_compute(scenario, proj, stop_after=STOP_AFTER)
    if "stop_at" not in seen or "no_dialog" in seen:
        G.problem(scenario, "Stop the computation not clicked (%s)" % seen.get("no_dialog", "timer never fired"))
    else:
        delay = seen["end"] - seen["stop_at"]
        G.log("  F5 %s: stopped after %.1f s, control back %.2f s after the click, state %s" % (
            scenario, seen["stop_at"] - (seen["end"] - seen["seconds"]), delay, proj.operation_state(ops[0])))
        if proj.operation_state(ops[0]) == "computed":
            G.problem(scenario, "Stop the computation clicked but the toolpath was computed anyway")
        if delay > MAX_STOP_DELAY:
            G.problem(scenario, "control came back %.2f s after Stop the computation (> %.1f s)" % (delay, MAX_STOP_DELAY))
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
        ("n5-scallop-pauses", lambda: _run("n5-scallop-pauses", lambda: scenario_dome("n5-scallop-pauses", tmp))),
        ("n5-scallop-figurine", lambda: _run("n5-scallop-figurine", lambda: scenario_figurine("n5-scallop-figurine", tmp))),
        ("n5-scallop-stop", lambda: _run("n5-scallop-stop", lambda: scenario_stop("n5-scallop-stop", tmp))),
    )
