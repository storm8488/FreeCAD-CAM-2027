# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios de la correction C1 (nuit 5), appelés par ``gui_scenarios.py``.

- ``c1-red-round-fast`` : brut rond, plaque maillée fine qui dépasse : à l'étape Position, le rouge est calculé
  en moins de ``C1_RED_SECONDS`` s (la figurine figeait Fraiz 24 s, une plaque de 288 triangles 3 s à chaque
  changement de profondeur) ; il y a du rouge.
- ``c1-import-below-zero`` : modèle entièrement sous Z 0, « Rejeter ce qui est sous le plan zéro » coché :
  la page dit que rien n'est gardé ; Importer ne laisse aucun objet vide et le message dit pourquoi.
"""

import os
import time
import traceback

import FreeCAD

G = None
C1_RED_SECONDS = float(os.environ.get("C1_RED_SECONDS", "0.3"))  # 0,6 s avant, 0,01 s après


def _grid_stl(path, size, cell, z):
    import Mesh

    V = FreeCAD.Vector
    n = int(round(size / cell))
    lo = -size / 2.0
    tris = []
    for i in range(n):
        for j in range(n):
            x0, y0 = lo + i * cell, lo + j * cell
            a, b, c, d = V(x0, y0, z), V(x0 + cell, y0, z), V(x0 + cell, y0 + cell, z), V(x0, y0 + cell, z)
            tris += [[a, b, c], [a, c, d]]
    Mesh.Mesh(tris).write(path)


def _n5():
    return __import__("tests.gui_scenarios_n5", fromlist=["*"])


def _stock(scenario, files, kind):
    from tests import gui_scenarios_b

    proj = G.new_project(scenario, "C1 " + kind)
    if proj is None:
        return None
    G.driver.open_files.append(files["step"])
    G.run_command(scenario, "CAM2027_ImportModel")
    if kind == "cylinder":
        def stock(page):
            G.combo_select(page.kind, "cylinder")
            page.radius.setValue(30.0)
            page.height.setValue(30.0)
            return True
    else:
        stock = gui_scenarios_b._stock_page({"QtWidgets": _n5()._qt()[2], "combo_select": G.combo_select},
                                            (250.0, 250.0, 40.0))
    G.driver.handlers[G.tr("Stock and fixture")] = stock
    G.run_command(scenario, "CAM2027_StockFixture")
    proj = G.project()
    if not proj.has_stock():
        G.problem(scenario, "C1: no stock")
        return None
    return proj


def scenario_red_round_fast(scenario, files, tmp):
    from cam2027.project import modelplace

    proj = _stock(scenario, files, "cylinder")
    if proj is None:
        return
    path = os.path.join(tmp, "c1-plate.stl")
    _grid_stl(path, 100.0, 10.0, 0.0)  # 200 grands triangles, coins hors du cylindre R 30 (cas de l'audit)
    seen = {}

    def drive(page):
        page.primary_button.click()  # Position
        G.pump(0.4)
        calls = []
        real = modelplace.overflow_mesh_round

        def timed(*a, **k):
            t = time.time()
            out = real(*a, **k)
            calls.append(time.time() - t)
            return out

        modelplace.overflow_mesh_round = timed
        try:
            t = time.time()
            page._update_overflow()
            seen["update"] = time.time() - t
            page.depth_spin.setValue(page.depth_spin.value() + 1.0)  # changement de profondeur : recalcul
            G.pump(0.6)
        finally:
            modelplace.overflow_mesh_round = real
        seen["calls"] = calls
        seen["red"] = page.preview.over.getNumChildren() if page.preview is not None else -1
        page.cancel_button.click()
        return False

    _n5()._import_page_in_stock(scenario, path, drive)
    G.log("  C1 red: update %.2f s, red calls %s, red nodes %s" % (
        seen.get("update", -1), ["%.2f" % c for c in seen.get("calls", [])], seen.get("red")))
    if "update" not in seen:
        G.problem(scenario, "C1 red: the import page did not reach the Position step")
    elif seen["update"] > C1_RED_SECONDS or any(c > C1_RED_SECONDS for c in seen["calls"]):
        G.problem(scenario, "C1 red: red overflow too slow (%.2f s, limit %.1f s)" % (seen["update"], C1_RED_SECONDS))
    if not seen.get("calls"):
        G.problem(scenario, "C1 red: the red overflow was not computed")
    if not seen.get("red", 0) > 0:
        G.problem(scenario, "C1 red: the corners outside the round stock are not shown in red")
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenario_import_below_zero(scenario, files, tmp):
    import Mesh
    import Part

    proj = _stock(scenario, files, "box")
    if proj is None:
        return
    path = os.path.join(tmp, "c1-below.stl")
    Mesh.Mesh(Part.makeBox(20, 20, 10, FreeCAD.Vector(0, 0, -10)).tessellate(0.1)).write(path)
    before = {o.Name for o in proj.doc.Objects}
    seen = {}

    def drive(page):
        page.primary_button.click()  # Position
        G.pump(0.3)
        page.discard_check.setChecked(True)
        G.pump(0.3)
        seen["label"] = page.overflow_label.text()
        return True  # Importer

    G.driver.handlers[G.tr("Import a 3D model")] = drive
    G.driver.open_files.append(path)
    msgs = G.run_command(scenario, "CAM2027_ImportModel")
    G.log("  C1 below: label %r" % seen.get("label"))
    if seen.get("label") != G.tr("Nothing is kept above the zero plane."):
        G.problem(scenario, "C1 below: the Position step does not say that nothing is kept: %r" % seen.get("label"))
    new = [o for o in proj.doc.Objects if o.Name not in before]
    empty = [o.Name for o in new if o.isDerivedFrom("Part::Feature") and o.Shape.isNull()]
    if empty:
        G.problem(scenario, "C1 below: empty objects left in the document: %s" % empty)
    text = " ".join(t for _k, t in msgs)
    expected = G.tr("{file}: the whole model is below the zero plane, nothing was kept (uncheck “Discard what is below the zero plane”)",
                    file=os.path.basename(path))
    if expected not in text:
        G.problem(scenario, "C1 below: the cause is not shown: %r" % text[:300])
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def _run(scenario, fn):
    t2 = _n5()._t2()
    try:
        with t2._StandaloneLayout(), t2._ModalWatch(scenario):
            fn()
    except Exception:
        G.problem(scenario, "scenario crashed:\n%s" % traceback.format_exc())


def scenarios(h, files, tmp):
    global G
    import types

    G = types.SimpleNamespace(**h)
    _n5().G = G
    return (
        ("c1-red-round-fast", lambda: _run("c1-red-round-fast", lambda: scenario_red_round_fast("c1-red-round-fast", files, tmp))),
        ("c1-import-below-zero", lambda: _run("c1-import-below-zero", lambda: scenario_import_below_zero("c1-import-below-zero", files, tmp))),
    )
