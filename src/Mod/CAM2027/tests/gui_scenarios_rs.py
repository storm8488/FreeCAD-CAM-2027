# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios de la simulation animée 4 axes (``gui/rotarysim.py``), appelés par ``gui_scenarios.py`` :

- ``rs-sim-small`` : pièce maillée dans un brut rond, finition 3D rotative boule 6 ; « Simulation 4 axes » :
  nœuds dans la vue, lecture (la matière s'enlève, A tourne), pause, recul par la barre, fin directe : même carte
  que le contrôle matière 4 axes ; fermeture : nœuds retirés, objets du document rendus visibles ;
- ``rs-sim-figurine`` : figurine de l'utilisateur (copie) dans un brut rond R 25 x 100, finition 3D rotative avec
  ébauche (passe radiale 2 mm), ouverte par « Simulation » (job à axe A) : préparation, images/s et plus longue
  pause en lecture (x100, Max), recul, « Aller à la fin » (durée, pause) puis même carte que le contrôle matière,
  captures (``RS_SHOTS`` : dossier, sinon pas de capture) ; ``RS_MAX_SECONDS`` : durée de la lecture « Max ».

Plafonds : pause ``RS_MAX_PAUSE`` s (0,25), images/s ``RS_MIN_FPS`` (20) ; un dépassement est un PROBLEM.
"""

import os
import time
import traceback

import FreeCAD
import FreeCADGui

G = None
MAX_PAUSE = float(os.environ.get("RS_MAX_PAUSE", "0.25"))
MIN_FPS = float(os.environ.get("RS_MIN_FPS", "20"))
SHOTS = os.environ.get("RS_SHOTS")
MAX_SECONDS = float(os.environ.get("RS_MAX_SECONDS", "60"))


class _Gaps(object):
    """Plus long écart entre deux tops d'une horloge Qt de 50 ms (pause de l'interface)."""

    def __init__(self):
        from PySide import QtCore

        self.last = time.time()
        self.worst = 0.0
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.tick)
        self.timer.start(50)

    def tick(self):
        now = time.time()
        self.worst = max(self.worst, now - self.last)
        self.last = now

    def reset(self):
        self.last, self.worst = time.time(), 0.0


def _shot(name):
    """Captures rendues par Fraiz lui-même (jamais l'écran : une autre fenêtre peut le couvrir) : vue 3D
    (``saveImage``) et panneau de la simulation (``grab``)."""
    if not SHOTS:
        return
    from cam2027.gui import shell

    os.makedirs(SHOTS, exist_ok=True)
    view = FreeCADGui.ActiveDocument.ActiveView
    path = os.path.join(SHOTS, name + "-3d.png")
    view.saveImage(path, 1280, 900, "Current")
    panel = os.path.join(SHOTS, name + "-panel.png")
    shell.inspector().grab().save(panel)
    G.log("  RS capture %s, %s" % (path, panel))


def _open(scenario, proj, command="CAM2027_RotarySimulation"):
    from cam2027.gui import shell

    t0 = time.time()
    G.run_command(scenario, command)
    page = shell.inspector().page
    from cam2027.gui.rotarysim import RotarySimulationPage

    if not isinstance(page, RotarySimulationPage):
        G.problem(scenario, "4-axis simulation page not shown (%r)" % page)
        return None
    G.log("  RS %s: opened in %.1f s, %d states, %d operations, path %.0f mm, cells %s, display %s" % (
        scenario, time.time() - t0, page.player.count, len(page.player.ops), page.player.length,
        page.player.stock.r.shape, page.scene.shown.shape))
    return page


def _play(page, seconds, speed_index, gaps):
    """Lecture pendant ``seconds`` à la vitesse ``speed_index`` : (images/s, pause max, états balayés)."""
    page.speed.setCurrentIndex(speed_index)
    if not page.playing:
        page.play_button.click()
    gaps.reset()
    before, frames0, t0 = page.player.done, page.ticks, time.time()
    _loop(seconds)
    dt = time.time() - t0
    return (page.ticks - frames0) / dt, gaps.worst, page.player.done - before


def _loop(seconds):
    """Boucle d'événements réelle pendant ``seconds`` (``pump`` dort 20 ms entre deux passes : images/s faussées)."""
    from PySide import QtCore

    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(int(seconds * 1000), loop.quit)
    loop.exec_()


def _count_ticks(page):
    page.ticks = 0
    tick = page.tick

    def counted():
        page.ticks += 1
        tick()
    page.timer.timeout.disconnect()
    page.timer.timeout.connect(counted)


def scenario_small(scenario):
    import numpy as np

    from cam2027.gui import shell
    from cam2027.project import rotary
    from tests.test_rotary_speed import _mesh_project

    proj, _surf, _mesh, _kind = _mesh_project("RS small")
    ball = proj.library.search("6 mm ball end mill")[0]
    asm = proj.library.assemblies_for_tool(ball.id)[0]
    rotary.add_operation(proj, "rotary3d", "Rotary", asm.id, ball.presets[0].id,
                         params={"stepover": 2.0, "sample": 1.0})
    FreeCAD.setActiveDocument(proj.doc.Name)
    G.pump(0.3)
    visible = sorted(o.Name for o in proj.doc.Objects if o.ViewObject is not None and o.ViewObject.Visibility)
    page = _open(scenario, proj)
    if page is None:
        return
    _count_ticks(page)
    graph = FreeCADGui.getDocument(proj.doc.Name).ActiveView.getSceneGraph()
    if graph.findChild(page.scene.root) < 0:
        G.problem(scenario, "simulation nodes not in the 3D view")
    if any(proj.doc.getObject(n).ViewObject.Visibility for n in visible):
        G.problem(scenario, "document objects still shown during the simulation")
    gaps = _Gaps()
    fps, pause, swept = _play(page, 3.0, 1, gaps)
    phi = page.scene.turn.rotation.getValue().getValue()
    G.log("  RS %s: x10 %.0f images/s, pause %.2f s, %d states, rotation %s, longest tick %.3f s" % (
        scenario, fps, pause, swept, phi, page.worst))
    if swept <= 0 or page.player.stock.r.min() >= page.player.stock.radius:
        G.problem(scenario, "no material removed while playing")
    _shot("rs-small-play")
    page.play_button.click()  # pause
    done = page.player.done
    G.pump(0.5)
    if page.player.done != done or page.playing:
        G.problem(scenario, "pause did not stop the simulation")
    page.end_button.click()
    t0 = time.time()
    while page.player.done < page.player.count and time.time() - t0 < 120:
        _loop(0.2)
    proj.material_check()  # même pas de grille que la simulation (réglage du projet)
    ref = proj.last_rotary
    if page.player.done != page.player.count:
        G.problem(scenario, "go to the end did not finish (%d / %d)" % (page.player.done, page.player.count))
    elif not (np.array_equal(ref.r, page.player.stock.r) and np.array_equal(ref.deep, page.player.stock.deep)):
        G.problem(scenario, "final map differs from the 4-axis material check")
    page.slider.setValue(page.slider.maximum() // 4)  # recul
    G.pump(1.0)
    if not 0 < page.player.done < page.player.count:
        G.problem(scenario, "seek back did not go back (%d / %d)" % (page.player.done, page.player.count))
    gaps.timer.stop()
    root = page.scene.root
    shell.inspector().close_page()
    G.pump(0.3)
    if graph.findChild(root) >= 0:
        G.problem(scenario, "simulation nodes left in the 3D view after closing")
    hidden = [n for n in visible if not proj.doc.getObject(n).ViewObject.Visibility]
    if hidden:
        G.problem(scenario, "objects not shown again after closing: %s" % hidden)
    FreeCAD.closeDocument(proj.doc.Name)


def scenario_figurine(scenario, tmp):
    from tests import gui_scenarios_n5f5 as f5
    from tests import gui_scenarios_n6r as n6r

    from cam2027.gui import shell
    from cam2027.gui.rotarysim import SPEEDS

    n6r.G = f5.G = G
    proj = n6r._figurine_round(scenario, tmp, radius=25.0, length=100.0, fit=True)
    if proj is None:
        return
    n6r.measure(scenario, proj, step_down=2.0)
    ops = proj.wrapped_operations()
    if len(ops) != 1:
        G.problem(scenario, "rotary 3D finishing with roughing not created")
        return
    G.log("  RS %s: G-code lines %d" % (scenario, len(ops[0].Gcode)))
    gaps = _Gaps()
    page = _open(scenario, proj, "CAM2027_Simulate")  # « Simulation » d'un job à axe A : la vue animée
    if FreeCADGui.Control.activeDialog():
        G.problem(scenario, "the FreeCAD simulator (no A axis) was opened on a rotary job")
    G.log("  RS %s: longest pause while preparing %.2f s, memory MB %s" % (
        scenario, gaps.worst, tuple(round(v) for v in f5._memory())))
    if page is None:
        return
    _count_ticks(page)
    G.pump(0.5)
    _shot("rs-01-open")
    for k, (label, seconds) in enumerate((("x1", 4.0), ("x100", 8.0))):
        fps, pause, swept = _play(page, seconds, [s[0] for s in SPEEDS].index(label), gaps)
        G.log("  RS %s: %s %.1f images/s, longest pause %.2f s, %d states, at %.2f %%" % (
            scenario, label, fps, pause, swept, 100.0 * page.shown / page.player.length))
        if fps < MIN_FPS:
            G.problem(scenario, "%s: %.1f images/s (< %.0f)" % (label, fps, MIN_FPS))
        if pause > MAX_PAUSE:
            G.problem(scenario, "%s: interface paused %.2f s (> %.2f)" % (label, pause, MAX_PAUSE))
        _shot("rs-%02d-%s" % (k + 2, label))
    t0 = time.time()
    fps, pause, swept = _play(page, MAX_SECONDS, len(SPEEDS) - 1, gaps)
    rate = swept / (time.time() - t0)
    G.log("  RS %s: Max %.1f images/s, longest pause %.2f s, %d states (%.0f states/s), at %.2f %% (%d / %d), "
          "estimated end of the program %.0f min" % (
              scenario, fps, pause, swept, rate, 100.0 * page.shown / page.player.length, page.player.done,
              page.player.count, (page.player.count - page.player.done) / max(rate, 1e-9) / 60.0))
    if fps < MIN_FPS:
        G.problem(scenario, "Max: %.1f images/s (< %.0f)" % (fps, MIN_FPS))
    if pause > MAX_PAUSE:
        G.problem(scenario, "Max: interface paused %.2f s (> %.2f)" % (pause, MAX_PAUSE))
    _shot("rs-04-max")
    G.log("  RS %s: longest tick %.3f s" % (scenario, page.worst))
    page.play_button.click()  # pause
    done = page.player.done
    G.pump(0.5)
    G.log("  RS %s: pause holds %s (%d -> %d)" % (scenario, page.player.done == done, done, page.player.done))
    if page.player.done != done:
        G.problem(scenario, "pause did not stop the simulation")
    back = page.slider.value() // 2
    gaps.reset()
    t0 = time.time()
    page.slider.setValue(back)  # recul à mi-chemin de ce qui a été lu
    while page.seeking and time.time() - t0 < 120:
        _loop(0.1)
    G.log("  RS %s: seek back to %d / %d reached in %.1f s, longest pause %.2f s" % (
        scenario, back, page.slider.maximum(), time.time() - t0, gaps.worst))
    if page.seeking:
        G.problem(scenario, "seek back not reached in 120 s")
    if gaps.worst > MAX_PAUSE:
        G.problem(scenario, "seek back: interface paused %.2f s (> %.2f)" % (gaps.worst, MAX_PAUSE))
    _shot("rs-05-back")
    gaps.reset()
    t0 = time.time()
    page.end_button.click()  # « Aller à la fin »
    while page.player.done < page.player.count and time.time() - t0 < 3600:
        _loop(0.2)
    G.log("  RS %s: go to the end %.1f s (%d / %d), longest pause %.2f s" % (
        scenario, time.time() - t0, page.player.done, page.player.count, gaps.worst))
    if page.player.done != page.player.count:
        G.problem(scenario, "go to the end did not finish in 1 h (%d / %d)" % (page.player.done, page.player.count))
    if gaps.worst > f5.MAX_PAUSE:  # « aussi vite que le calcul » : même plafond que le contrôle matière
        G.problem(scenario, "go to the end: interface paused %.2f s (> %.2f)" % (gaps.worst, f5.MAX_PAUSE))
    _shot("rs-06-end")
    gaps.timer.stop()
    if page.player.done == page.player.count:
        import numpy as np

        t0 = time.time()
        rep = proj.material_check()  # même pas de grille que la simulation (réglage du projet)
        ref, got = proj.last_rotary, page.player.stock
        same = np.array_equal(ref.r, got.r) and np.array_equal(ref.deep, got.deep)
        G.log("  RS %s: material check %.1f s, same r and deep %s, rapids %d / %d, gouge max %.3f mm (%d cells)" % (
            scenario, time.time() - t0, same, got.rapid_hits, ref.rapid_hits, rep["gouge_max"], rep["gouge_cells"]))
        if not same or got.rapid_hits != ref.rapid_hits:
            G.problem(scenario, "final map differs from the 4-axis material check")
    G.log("  RS %s: memory MB %s, snapshots %d" % (scenario, tuple(round(v) for v in f5._memory()),
                                                    len(page.player.snapshots)))
    shell.inspector().close_page()
    G.pump(0.3)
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
        ("rs-sim-small", lambda: _run("rs-sim-small", lambda: scenario_small("rs-sim-small"))),
        ("rs-sim-figurine", lambda: _run("rs-sim-figurine", lambda: scenario_figurine("rs-sim-figurine", tmp))),
    )
