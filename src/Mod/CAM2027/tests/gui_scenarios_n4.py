# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scénarios d'interface du flux N4 (nuit 4 : mémoire, longue session, fluidité), appelés par ``gui_scenarios.py``.

- ``n4-memory-bisect`` : où va la mémoire d'une opération ajoutée puis supprimée. ``CAM2027_N4_MODE`` :
  ``gui`` (vraie commande, suppression par le panneau : comme ``d5-memory-ops``), ``api`` (``add_operation`` +
  calcul + ``remove_operation``, étapes d'annulation comme l'interface), ``api-nocompute`` (sans calcul),
  ``api-sametool`` (un seul ToolBit partagé : pas d'ouverture de document de forme par opération),
  ``api-noundo`` (pile d'annulation vidée à chaque cycle). ``CAM2027_N4_CYCLES`` × ``CAM2027_N4_OPS``
  (8 × 10), ``CAM2027_N4_KINDS`` (« profile;pocket;… », profile seul par défaut). Relevé par cycle : mémoire
  privée, tas Python suivi par ``tracemalloc`` (et ses lignes qui grossissent), objets du document, documents
  ouverts (cachés compris), widgets.
"""

import gc
import os
import sys
import tracemalloc

import FreeCAD

G = None  # module gui_scenarios (outils du pilote)


def _b3():
    b3 = sys.modules.get("tests.gui_scenarios_b3") or __import__("tests.gui_scenarios_b3", fromlist=["*"])
    b3.G = G
    return b3


def _deferred_deletes():
    from PySide import QtCore

    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)


def _measure():
    from PySide import QtWidgets

    G.pump(0.3)
    _deferred_deletes()
    gc.collect()
    mem = _b3().memory_mb()[0]
    traced = tracemalloc.get_traced_memory()[0] / 1048576.0 if tracemalloc.is_tracing() else 0.0
    snap = tracemalloc.take_snapshot() if tracemalloc.is_tracing() else None
    return {"mb": mem, "traced": traced, "snap": snap, "widgets": len(QtWidgets.QApplication.allWidgets()),
            "docs": sorted(FreeCAD.listDocuments(True))}


def _top_growth(a, b, n=6):
    if a is None or b is None:
        return []
    stats = b.compare_to(a, "lineno")
    return ["%s %+.0f KB (%+d)" % (str(s.traceback[0]).replace("\\", "/").split("/Mod/")[-1][-70:],
                                  s.size_diff / 1024.0, s.count_diff) for s in stats[:n] if s.size_diff > 0]


def _describe(o):
    t = type(o).__name__
    if isinstance(o, dict):
        keys = list(o.keys())[:6]
        return "dict%s" % keys
    if t == "frame":
        return "frame %s:%d" % (o.f_code.co_filename.replace("\\", "/").split("/")[-1], o.f_lineno)
    if t == "cell":
        return "cell"
    if isinstance(o, (list, tuple)):
        return "%s(len %d)" % (t, len(o))
    return t


def _holders(files, sample=15):
    """Objets suivis par le ramasse-miettes alloués dans ``files`` (tracemalloc) et toujours vivants : qui les tient
    (deux niveaux de référents)."""
    gc.collect()
    me = sys._getframe()
    found = {}
    for o in gc.get_objects():
        tb = tracemalloc.get_object_traceback(o)
        if tb is None:
            continue
        where = str(tb[0]).replace("\\", "/").split("/")[-1]
        if not where.startswith(files):
            continue
        found.setdefault(where, []).append(o)
    for where, objs in sorted(found.items(), key=lambda kv: -len(kv[1]))[:6]:
        chains = {}
        for o in objs[:sample]:
            refs = [r for r in gc.get_referrers(o) if r is not me and r is not objs and r is not found]
            for r in refs[:3]:
                up = [x for x in gc.get_referrers(r) if x is not refs and x is not me][:2]
                key = "%s <- %s" % (_describe(r), ", ".join(_describe(u) for u in up))
                chains[key] = chains.get(key, 0) + 1
        G.log("    N4 holders of %d %s from %s: %s" % (len(objs), type(objs[0]).__name__, where,
                                                     sorted(chains.items(), key=lambda kv: -kv[1])[:5]))
    del found


def scenario_memory_bisect(scenario, files):
    from cam2027.project import undo
    from cam2027.tools import bridge

    b3 = _b3()
    mode = os.environ.get("CAM2027_N4_MODE", "api")
    cycles = int(os.environ.get("CAM2027_N4_CYCLES", "8"))
    n_ops = int(os.environ.get("CAM2027_N4_OPS", "10"))
    kinds = [k for k in os.environ.get("CAM2027_N4_KINDS", "profile").split(";") if k]
    proj = b3._tray_project(scenario, files, "N4 bisect")
    if proj is None:
        G.problem(scenario, "N4: no project")
        return
    doc = proj.doc
    lib = proj.library
    endmill = lib.search("6 mm flat end mill")[0]
    asm = lib.assemblies_for_tool(endmill.id)[0]
    preset = endmill.presets[0]
    model = proj.job.Model.Group[0]
    patched = []
    if mode == "api-sametool":
        real_create, real_remove = bridge.create_toolbit, bridge.remove_toolbit
        shared = {}

        def create_once(d, tool, label=None):
            key = (d.Name, tool.id)
            if key not in shared or d.getObject(shared[key][0].Name) is None:
                shared[key] = real_create(d, tool, label)
            return shared[key]

        bridge.create_toolbit = create_once
        bridge.remove_toolbit = lambda d, bit: None
        patched.append(lambda: setattr(bridge, "create_toolbit", real_create))
        patched.append(lambda: setattr(bridge, "remove_toolbit", real_remove))
    tracemalloc.start(int(os.environ.get("CAM2027_N4_FRAMES", "1")))
    try:
        before = _measure()
        G.log("  N4 mode %s, %d cycles x %d ops (%s): %.0f MB, Python %.1f MB, %d widgets, docs %s, %d objects" % (
            mode, cycles, n_ops, kinds, before["mb"], before["traced"], before["widgets"], before["docs"],
            len(doc.Objects)))
        history = [before]
        for i in range(1, cycles + 1):
            if mode in ("editor-only", "addpage-only"):  # une page ouverte puis fermée, rien d'ajouté
                from cam2027.gui import opeditor

                if not proj.operations():
                    b3._add(scenario, kinds[0])
                    _deferred_deletes()
                for k in range(n_ops):
                    if mode == "editor-only":
                        cur = G.project()
                        ed = opeditor.open_editor(cur, cur.base_operation(cur.operations()[0]))
                        G.pump(0.05)
                        ed.done(0)
                    else:
                        G.driver.handlers[G.tr("Add operation")] = lambda dlg: False
                        G.run_command(scenario, "CAM2027_AddOperation")
                    G.pump(0.05)
                    _deferred_deletes()
            elif mode == "gui":
                p = G.panel()
                for k in range(n_ops):
                    b3._add(scenario, kinds[k % len(kinds)])
                    _deferred_deletes()
                while p.tree.topLevelItemCount():
                    b3._select_row(0)
                    p.buttons["del"].click()
                    G.pump(0.05)
                    _deferred_deletes()
            else:
                ops = []
                for k in range(n_ops):
                    kind = kinds[k % len(kinds)]
                    with undo.transaction(doc, "Add operation"):
                        op, _rec = proj.add_operation(kind, "N4 %d" % k, asm.id, preset.id, base=[(model, [])])
                        if mode != "api-nocompute":
                            proj.compute()
                    ops.append(op)
                    G.pump(0.02)
                for op in ops:
                    with undo.transaction(doc, "Delete"):
                        proj.remove_operation(op)
                    G.pump(0.02)
                if mode == "api-noundo":
                    doc.clearUndos()
            now = _measure()
            prev = history[-1]
            history.append(now)
            G.log("  N4 cycle %d: %.0f MB (%+.1f MB, %+.2f MB/op), Python %.1f MB (%+.2f MB, %+.0f KB/op), %d widgets, "
                  "docs %s, %d objects, undo %d" % (
                      i, now["mb"], now["mb"] - prev["mb"], (now["mb"] - prev["mb"]) / n_ops, now["traced"],
                      now["traced"] - prev["traced"], (now["traced"] - prev["traced"]) * 1024.0 / n_ops, now["widgets"],
                      now["docs"], len(doc.Objects), doc.UndoCount))
            for line in _top_growth(prev["snap"], now["snap"]):
                G.log("    N4 Python growth: %s" % line)
            if os.environ.get("CAM2027_N4_STALE"):
                _report_stale("cycle %d" % i)
            if os.environ.get("CAM2027_N4_TOOLBITS"):
                _report_toolbits("cycle %d" % i)
        if os.environ.get("CAM2027_N4_HOLDERS"):
            _holders(("operations.py", "bridge.py", "navigator.py"))
        per_op = [(history[k + 1]["mb"] - history[k]["mb"]) / n_ops for k in range(1, len(history) - 1)]
        tail = per_op[len(per_op) // 2:] if len(per_op) >= 2 else per_op
        G.log("  N4 %s: MB/op per cycle after the first %s, mean %.3f, last half mean %.3f" % (
            mode, [round(v, 2) for v in per_op], sum(per_op) / max(len(per_op), 1), sum(tail) / max(len(tail), 1)))
    finally:
        tracemalloc.stop()
        for undo_patch in patched:
            undo_patch()
    FreeCAD.closeDocument(doc.Name)
    G.pump(0.3)


def stale_wrappers():
    """Enveloppeurs PySide de widgets encore « valides » pour PySide alors que le widget C++ n'existe plus (absent de
    ``QApplication.allWidgets()``) : PySide ne les invalide pas (widgets créés côté C++ : barres de défilement d'une
    zone, champ d'une boîte numérique…) ; une page suivante allouée à la même adresse les reçoit, avec l'ancien
    type. Retourne la liste."""
    import shiboken6
    from PySide import QtWidgets

    gc.collect()
    live = set(shiboken6.getCppPointer(w)[0] for w in QtWidgets.QApplication.allWidgets())
    out = []
    for o in gc.get_objects():
        if isinstance(o, QtWidgets.QWidget) and shiboken6.isValid(o):
            try:
                ptr = shiboken6.getCppPointer(o)[0]
            except Exception:
                continue
            if ptr not in live:
                out.append(o)
    return out


def _report_stale(label):
    out = stale_wrappers()
    where = {}
    for o in out:
        tb = tracemalloc.get_object_traceback(o) if tracemalloc.is_tracing() else None
        frames = " <- ".join("%s:%d" % (str(f.filename).replace("\\", "/").split("/")[-1], f.lineno)
                             for f in reversed(list(tb)[-5:])) if tb is not None else "?"
        key = "%s @ %s" % (type(o).__name__, frames)
        where[key] = where.get(key, 0) + 1
    G.log("  N4 %s: %d stale PySide widget wrappers: %s" % (label, len(out), sorted(where.items(), key=lambda kv: -kv[1])[:12]))
    return out


def _report_toolbits(label):
    """Objets Python des ToolBit (proxy, forme) encore vivants et qui les tient : un outil supprimé (et sorti de la
    pile d'annulation) ne devrait plus en avoir."""
    gc.collect()
    proxies = [o for o in gc.get_objects() if type(o).__name__ == "ToolBit" and type(o).__module__.startswith("Path.Tool")]
    shapes = [o for o in gc.get_objects() if type(o).__name__.startswith("ToolBitShape")]
    bags = [o for o in gc.get_objects() if type(o).__name__ == "PropertyBag"]
    dead = []
    for p in proxies:
        try:
            p.obj.Name
        except Exception:
            dead.append(p)
    G.log("  N4 %s: %d ToolBit proxies (%d on a deleted object), %d ToolBitShape, %d PropertyBag" % (
        label, len(proxies), len(dead), len(shapes), len(bags)))
    me = sys._getframe()
    for p in dead[:2]:
        chain = []
        cur = p
        for _depth in range(6):
            refs = [r for r in gc.get_referrers(cur) if r is not me and r is not dead and r is not proxies
                    and type(r).__name__ != "frame"]
            if not refs:
                chain.append("(no Python referrer: held from C++)")
                break
            cur = refs[0]
            chain.append(_describe(cur) + (" x%d" % len(refs) if len(refs) > 1 else ""))
        G.log("    N4 deleted ToolBit proxy held by: %s" % " <- ".join(chain))


def garbage_qt(label):
    """Objets Qt qu'un passage du ramasse-miettes détruirait côté C++ : enveloppeurs encore valides, propriété de
    Python, dans des cycles devenus inaccessibles (relevés avec ``DEBUG_SAVEALL``, puis rendus au ramasse-miettes).
    Retourne {type (parent C++ : oui / non) : nombre}."""
    import shiboken6
    from PySide import QtCore

    gc.set_debug(gc.DEBUG_SAVEALL)
    try:
        gc.collect()
        found = {}
        for o in gc.garbage:
            if isinstance(o, QtCore.QObject) and shiboken6.isValid(o) and shiboken6.ownedByPython(o):
                try:
                    parent = o.parent()
                except RuntimeError:
                    parent = None
                key = "%s (parent %s, %s)" % (type(o).__name__, type(parent).__name__ if parent is not None else "none",
                                              "created by Python" if shiboken6.createdByPython(o) else "created by C++")
                found[key] = found.get(key, 0) + 1
    finally:
        gc.set_debug(0)
        del gc.garbage[:]
    gc.collect()
    G.log("  N4 %s: Python-owned Qt objects in garbage cycles: %s" % (label, sorted(found.items(), key=lambda kv: -kv[1])))
    return found


def _trace(text):
    """Ligne écrite tout de suite dans le journal de FreeCAD (``--log-file``) : le rapport des scénarios n'est écrit
    qu'à la fin, rien ne reste si le processus plante."""
    FreeCAD.Console.PrintMessage("[n4] %s%s" % (text, chr(10)))


def scenario_crash_repro(scenario, files):
    """``d5-memory-ops`` pas à pas (chaque ajout, chaque suppression écrits au journal avant d'être faits) pour
    situer le plantage par tas corrompu. ``CAM2027_N4_KINDS`` : stratégies (les 5 de D5 par défaut),
    ``CAM2027_N4_CYCLES`` × ``CAM2027_N4_OPS`` (6 × 20). ``CAM2027_N4_NODEL=1`` : suppressions par l'API."""
    b3 = _b3()
    if os.environ.get("CAM2027_N4_NOGC"):  # diagnostic : ramasse-miettes automatique coupé
        gc.disable()
    kinds = [k for k in os.environ.get("CAM2027_N4_KINDS", "profile;pocket2d;pocket;adaptive;millface").split(";") if k]
    cycles = int(os.environ.get("CAM2027_N4_CYCLES", "6"))
    n_ops = int(os.environ.get("CAM2027_N4_OPS", "20"))
    proj = b3._tray_project(scenario, files, "N4 crash")
    if proj is None:
        G.problem(scenario, "N4: no project")
        return
    doc = proj.doc
    for i in range(1, cycles + 1):
        p = G.panel()
        for k in range(n_ops):
            kind = kinds[k % len(kinds)]
            _trace("cycle %d add %d %s" % (i, k, kind))
            b3._add(scenario, kind)
            _trace("cycle %d added %d, deferred deletes" % (i, k))
            if os.environ.get("CAM2027_N4_GARBAGE"):
                garbage_qt("cycle %d after add %d (%s), before the deferred deletions" % (i, k, kind))
            _deferred_deletes()
            if os.environ.get("CAM2027_N4_GARBAGE"):
                garbage_qt("cycle %d after add %d, after the deferred deletions" % (i, k))
        k = 0
        while p.tree.topLevelItemCount():
            _trace("cycle %d delete %d" % (i, k))
            if os.environ.get("CAM2027_N4_NODEL"):
                from cam2027.project import undo

                op = G.project().operations()[0]
                with undo.transaction(doc, "Delete"):
                    G.project().remove_operation(op)
                from cam2027.gui import panels

                panels.refresh_project_panel()
            else:
                b3._select_row(0)
                p.buttons["del"].click()
            G.pump(0.05)
            _trace("cycle %d deleted %d, deferred deletes" % (i, k))
            _deferred_deletes()
            k += 1
        G.log("  N4 crash repro: cycle %d done, %.0f MB" % (i, b3.memory_mb()[0]))
    FreeCAD.closeDocument(doc.Name)
    G.pump(0.3)


def scenario_orphan_widgets(scenario, files):
    """[N4] Pages ouvertes puis fermées comme l'utilisateur (« Ajouter une opération » des 5 stratégies de D5,
    éditeur de chaque opération, bibliothèque d'outils) : après les destructions différées, aucun widget propriété
    de Python ne reste dans un cycle à ramasser. Un tel widget (champ « Index A » créé sans parent et jamais posé
    sans axe A) était détruit côté C++ par le ramasse-miettes à un moment quelconque, au besoin pendant que PySide
    convertissait ``QApplication.allWidgets()`` : tas corrompu (``d5-memory-ops`` 2 fois sur 3, T4-6)."""
    from PySide import QtWidgets
    from cam2027.gui import opeditor, panels

    b3 = _b3()
    proj = b3._tray_project(scenario, files, "N4 orphans")
    if proj is None:
        G.problem(scenario, "N4: no project")
        return
    gc.collect()
    steps = []
    for kind in ("profile", "pocket2d", "pocket", "adaptive", "millface", "scallop"):
        b3._add(scenario, kind)
        steps.append("add %s" % kind)
        G.pump(0.1)
        _deferred_deletes()
        steps.append(("after add %s" % kind, garbage_qt("after adding %s" % kind)))
    proj = G.project()
    for op in proj.operations():
        ed = opeditor.open_editor(proj, proj.base_operation(op))
        G.pump(0.1)
        ed.done(0)
        G.pump(0.1)
        _deferred_deletes()
        steps.append(("after the editor of %s" % op.Label, garbage_qt("after the editor of %s" % op.Label)))
    win = panels.show_tool_library()
    G.pump(0.2)
    win.close()
    G.pump(0.1)
    _deferred_deletes()
    steps.append(("after the tool library", garbage_qt("after the tool library")))
    for label, found in [s for s in steps if isinstance(s, tuple)]:
        widgets = {k: n for k, n in found.items() if not k.startswith(("QTimer", "QAction", "QObject"))}
        if widgets:
            G.problem(scenario, "N4 %s: Python-owned widgets left for the garbage collector to destroy: %s" % (
                label, widgets))
    hidden = [w for w in QtWidgets.QApplication.topLevelWidgets() if not w.isVisible()
              and isinstance(w, (QtWidgets.QAbstractSpinBox, QtWidgets.QLineEdit, QtWidgets.QComboBox))]
    if hidden:
        G.problem(scenario, "N4 hidden parentless input widgets: %s" % sorted(type(w).__name__ for w in hidden))
    FreeCAD.closeDocument(proj.doc.Name)
    G.pump(0.3)


def scenario_widget_growth(scenario, files, tmp):
    """Deux tours des scénarios de ``t4-endurance`` ; au second, widgets et mémoire laissés par chacun (après les
    destructions différées), avec le premier ancêtre nommé des widgets restés. ``CAM2027_T4_ENDURANCE_SET="a;b"`` :
    seulement ces scénarios."""
    from PySide import QtWidgets

    t4 = sys.modules.get("tests.gui_scenarios_t4") or __import__("tests.gui_scenarios_t4", fromlist=["*"])
    t4.G = vars(G)
    d5 = sys.modules.get("tests.gui_scenarios_d5") or __import__("tests.gui_scenarios_d5", fromlist=["*"])
    only = [n for n in os.environ.get("CAM2027_T4_ENDURANCE_SET", "").split(";") if n]
    entries = [(n, f) for n, f in t4._module_scenarios(files, tmp)
               if (n in only if only else n not in t4.SKIP and not n.startswith(("t4-", "n4-")))]
    b3 = _b3()
    for rnd in (1, 2):
        for name, fn in entries:
            G.CURRENT_SCENARIO = name
            roots = d5._widget_roots() if rnd == 2 else None
            n0, m0 = len(QtWidgets.QApplication.allWidgets()), b3.memory_mb()[0]
            try:
                fn()
            except Exception:
                import traceback

                G.problem(name, "N4 widget growth: scenario crashed:\n%s" % traceback.format_exc())
            for doc in list(FreeCAD.listDocuments()):
                try:
                    FreeCAD.closeDocument(doc)
                except Exception:
                    pass
            G.pump(0.2)
            _deferred_deletes()
            gc.collect()
            if rnd == 2:
                n1, m1 = len(QtWidgets.QApplication.allWidgets()), b3.memory_mb()[0]
                now = d5._widget_roots()
                grown = sorted(((k_n - roots.get(k, 0), k) for k, k_n in now.items() if k_n > roots.get(k, 0)),
                               reverse=True)
                if n1 != n0 or m1 - m0 > 10:
                    G.log("  N4 growth %s: %+d widgets, %+.0f MB %s" % (name, n1 - n0, m1 - m0, grown[:4]))
    G.CURRENT_SCENARIO = scenario


def scenario_doc_cycles(scenario, files):
    """Mémoire laissée par un document ouvert puis fermé : ``CAM2027_N4_DOCMODE`` ``empty`` (document FreeCAD vide,
    avec sa vue 3D), ``project`` (Nouveau projet), ``tray`` (projet, pièce STEP, brut : comme la plupart des
    scénarios), ``tray-op`` (plus un contour calculé). ``CAM2027_N4_CYCLES`` (10) cycles, mémoire après chacun."""
    import FreeCADGui

    b3 = _b3()
    mode = os.environ.get("CAM2027_N4_DOCMODE", "tray")
    cycles = int(os.environ.get("CAM2027_N4_CYCLES", "10"))
    mem = []
    for i in range(cycles):
        if mode == "empty":
            doc = FreeCAD.newDocument("N4Empty")
            G.pump(0.2)
        elif mode == "project":
            doc = G.new_project(scenario, "N4 project").doc
        else:
            doc = b3._tray_project(scenario, files, "N4 tray").doc
            if mode == "tray-op":
                b3._add(scenario, "profile")
        G.pump(0.2)
        FreeCAD.closeDocument(doc.Name)
        G.pump(0.3)
        _deferred_deletes()
        gc.collect()
        mem.append(b3.memory_mb()[0])
    steps = [round(mem[k + 1] - mem[k], 1) for k in range(len(mem) - 1)]
    tail = steps[len(steps) // 2:]
    G.log("  N4 doc cycles %s: MB after each %s, growth %s, last half mean %.1f MB per document" % (
        mode, [round(m) for m in mem], steps, sum(tail) / max(len(tail), 1)))
    FreeCADGui.updateGui()


def scenario_stats_spy(scenario, files):
    """Diagnostic : clés de ``path_stats`` demandées pendant « Ajouter une opération » (adaptative puis poche) et
    nombre de recalculs de l'opération ; une clé neuve après le calcul = parcours relu en entier hors fenêtre de
    progression."""
    import traceback

    from cam2027.project import operations as opsmod

    b3 = _b3()
    proj = b3._tray_project(scenario, files, "N4 spy")
    if proj is None:
        return
    real = opsmod.path_stats
    seen = []

    def spy(path, owner=None):
        n = len(opsmod._PATH_STATS)
        out = real(path, owner)
        where = " <- ".join("%s:%d" % (os.path.basename(f.filename), f.lineno) for f in traceback.extract_stack()[-4:-1])
        seen.append((getattr(owner, "Name", None), path.Size, "miss" if len(opsmod._PATH_STATS) > n else "hit", where))
        return out

    opsmod.path_stats = spy
    try:
        for kind in ("adaptive", "pocket"):
            del seen[:]
            b3._add(scenario, kind)
            G.log("  N4 stats spy %s: %s" % (kind, [s for s in seen if s[2] == "miss" or "addop" in s[3]][:12]))
    finally:
        opsmod.path_stats = real
    FreeCAD.closeDocument(proj.doc.Name)


def scenarios(gs, files, tmp):
    global G
    G = sys.modules[gs["__name__"]] if isinstance(gs, dict) else gs
    return (("n4-memory-bisect", lambda: scenario_memory_bisect("n4-memory-bisect", files)),
            ("n4-crash-repro", lambda: scenario_crash_repro("n4-crash-repro", files)),
            ("n4-orphan-widgets", lambda: scenario_orphan_widgets("n4-orphan-widgets", files)),
            ("n4-widget-growth", lambda: scenario_widget_growth("n4-widget-growth", files, tmp)),
            ("n4-doc-cycles", lambda: scenario_doc_cycles("n4-doc-cycles", files)),
            ("n4-stats-spy", lambda: scenario_stats_spy("n4-stats-spy", files)))
