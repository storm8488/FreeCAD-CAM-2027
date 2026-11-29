# SPDX-License-Identifier: LGPL-2.1-or-later
"""[T3] Paramètres aléatoires et valeurs limites par stratégie (graine fixée), dans FreeCADCmd.

    T3_LOG=<journal.jsonl> T3_SEED=2027 T3_FIRST=0 T3_COUNT=50 T3_MODE=random|limits T3_KINDS=pocket,helix \
        FreeCADCmd.exe -M <mod> <mod>/tests/fuzz_t3.py

Chaque cas : une opération ajoutée comme la commande « Ajouter une opération » (géométrie automatique,
paramètres par défaut du préréglage), paramètres tirés, calcul, classement, opération supprimée. Une ligne
``start`` est écrite (et vidée) avant le cas, une ligne ``end`` après : un plantage ou un gel laisse un
``start`` sans ``end`` (le lanceur ``fuzz_t3_run.py`` reprend au cas suivant).

Classement d'un cas :
- ``ok`` : parcours calculé et sain (coordonnées finies, dans une enveloppe raisonnable du brut) ;
- ``clear`` : refus par un message destiné à l'utilisateur (``UserError``) ;
- ``failed`` : opération sans parcours valide (l'interface dit « aucun parcours valide ») ; le message d'état
  FreeCAD est gardé pour relire les exceptions brutes ;
- ``raw`` : exception Python brute remontée à l'interface (« Operation failed: list index out of range ») ;
- ``insane`` : parcours « calculé » mais faux (NaN, coordonnées démesurées, coupe sous le brut alors que la
  profondeur demandée est au-dessus).
"""

import json
import math
import os
import random
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
if MOD not in sys.path:
    sys.path.insert(0, MOD)

from tests import no_throttle  # noqa: E402

no_throttle.disable()  # Windows 11 bride un FreeCADCmd sans fenêtre : durées des tests faussées sinon

import FreeCAD  # noqa: E402
import Part  # noqa: E402

FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")

from cam2027 import i18n  # noqa: E402

i18n.set_language("en")

from cam2027.i18n import UserError, UserKeyError  # noqa: E402
from cam2027.project import operations as opsmod  # noqa: E402
from cam2027.project.project import Project  # noqa: E402
from cam2027.tools.library import starter_library  # noqa: E402
from cam2027.gui.commands import default_params  # noqa: E402

V = FreeCAD.Vector
CASE_TIMEOUT = float(os.environ.get("T3_CASE_TIMEOUT", "150"))
LOG_DRAWN = None  # journal ouvert par main()

#: pièce : bloc 80 x 60 x 20, poche 30 x 20 profonde de 8 avec un îlot, fond à 4 mm, trou débouchant de 10,
#: arête du dessus arrondie (finitions 3D), bossage cylindrique
TOP = 20.0


def make_part():
    box = Part.makeBox(80, 60, TOP)
    box = box.makeFillet(4.0, [e for e in box.Edges if abs(e.BoundBox.ZMin - TOP) < 1e-6 and abs(e.BoundBox.YMin - 60) < 1e-6
                                and abs(e.BoundBox.YMax - 60) < 1e-6])
    pocket = Part.makeBox(30, 20, 8, V(8, 8, TOP - 8))
    island = Part.makeBox(6, 6, 8, V(20, 15, TOP - 8))
    shallow = Part.makeBox(20, 14, 4, V(50, 6, TOP - 4))
    hole = Part.makeCylinder(5, TOP + 2, V(62, 40, -1))
    small = Part.makeCylinder(3, 10, V(15, 45, TOP - 10))
    tap = Part.makeCylinder(2.5, TOP + 2, V(40, 48, -1))  # avant-trou M6
    shape = box.cut(pocket.cut(island)).cut(shallow).cut(hole).cut(small).cut(tap)
    return shape.removeSplitter()


class Fixture(object):
    def __init__(self):
        self.lib = starter_library()
        self.proj = Project.create("FuzzT3", self.lib)
        self.part = self.proj.doc.addObject("Part::Feature", "Part")
        self.part.Shape = make_part()
        self.proj.doc.recompute()
        self.proj.create_job([self.part], stock={"kind": "box_margins", "xy": 3.0, "z_top": 1.0, "z_bottom": 0.0})
        self.models = list(self.proj.job.Model.Group)
        self.stock = self.proj.job.Stock.Shape.BoundBox

    def tools_for(self, kind):
        out = []
        for t in self.lib.search(""):
            if not opsmod.tool_fits(kind, t):
                continue
            asms = self.lib.assemblies_for_tool(t.id)
            if not asms or not t.presets:
                continue
            out.append((t, asms[0]))
        return out

    def base_for(self, kind):
        """Géométrie comme ``addop.create_operation`` sans sélection ; arêtes pour gravure / chanfrein / V."""
        model = self.models[0]
        if kind in ("engrave", "vcarve", "chamfer"):
            edges = ["Edge%d" % (i + 1) for i, e in enumerate(model.Shape.Edges)
                     if abs(e.BoundBox.ZMin - TOP) < 1e-6 and abs(e.BoundBox.ZMax - TOP) < 1e-6]
            if kind == "vcarve":
                faces = ["Face%d" % (i + 1) for i, f in enumerate(model.Shape.Faces)
                         if abs(f.BoundBox.ZMin - TOP) < 1e-6 and abs(f.BoundBox.ZMax - TOP) < 1e-6]
                return [(model, faces[:1])]
            return [(model, edges[:6])]
        if kind == "slot":
            return []
        auto = opsmod.auto_geometry(kind, self.models)
        if auto is None:
            return [(m, []) for m in self.models]
        if not auto and kind == "millface":
            return [(self.proj.job.Stock, [opsmod.stock_top_face(self.proj.job.Stock)])]
        return auto


LIMIT_LENGTHS = (0.0, -1.0, -50.0, 1e-4, 1e4, 1e6)
LIMIT_ANGLES = (0.0, -15.0, 90.0, 179.0, 360.0, 1e4)
LIMIT_INTS = (0, -1, 1000, 100000)


def plausible(name, kind, choices, rng, fx):
    b = fx.stock
    if kind == "bool":
        return rng.random() < 0.5
    if kind == "enum":
        return rng.choice(choices) if choices else None
    if kind == "percent":
        return rng.choice([1, 5, 10, 25, 40, 50, 75, 100, rng.randint(1, 100)])
    if kind == "int":
        return rng.choice([0, 1, 2, 3, 5, rng.randint(0, 12)])
    if kind == "angle":
        return round(rng.uniform(0.5, 89.0), 3)
    if kind == "vector":
        return (round(rng.uniform(b.XMin, b.XMax), 2), round(rng.uniform(b.YMin, b.YMax), 2), TOP)
    if kind == "string":
        if name == "ThreadName":
            return rng.choice(opsmod.thread_names(opsmod.DEFAULT_THREAD_TYPE))
        return "x"
    # longueurs / flottants, par nom
    if name in ("StartDepth",):
        return round(rng.uniform(TOP - 4, b.ZMax + 2), 3)
    if name in ("FinalDepth",):
        return round(rng.uniform(-3, TOP), 3)
    if name in ("ClearanceHeight", "SafeHeight", "RetractHeight"):
        return round(rng.uniform(TOP + 1, TOP + 30), 3)
    if name in ("StepDown", "PeckDepth"):
        return round(rng.uniform(0.2, 12), 3)
    if name in ("SampleInterval",):
        return round(rng.uniform(0.2, 2.0), 3)
    if name in ("Resolution",):
        return round(rng.uniform(0.15, 1.5), 3)
    if name in ("Tolerance",):
        return round(rng.uniform(0.01, 0.5), 3)
    if name in ("ScallopHeight",):
        return round(rng.uniform(0.005, 0.5), 4)
    if name in ("LinearDeflection", "AngularDeflection"):
        return round(rng.uniform(0.01, 0.5), 3)
    return round(rng.uniform(0.0, 8.0), 3)


def limit(name, kind, choices, rng, fx):
    if kind == "bool":
        return rng.random() < 0.5
    if kind == "enum":
        return rng.choice(choices) if choices else None
    if kind == "percent":
        return rng.choice([0, 1, 100])
    if kind == "int":
        return rng.choice(LIMIT_INTS)
    if kind == "angle":
        return rng.choice(LIMIT_ANGLES)
    if kind == "vector":
        return rng.choice([(0, 0, 0), (1e5, -1e5, 0), (40, 30, TOP)])
    if kind == "string":
        return rng.choice(["", "M999 x 7", "éè ( ) ; %"])
    return rng.choice(LIMIT_LENGTHS)


#: cas limites nommés (les mêmes pour chaque stratégie qui a le paramètre)
NAMED_LIMITS = (
    ("stepdown-0", {"StepDown": 0.0}),
    ("stepdown-neg", {"StepDown": -2.0}),
    ("stepdown-huge", {"StepDown": 1e4}),
    ("stepover-0", {"StepOver": 0}),
    ("stepover-100", {"StepOver": 100}),
    ("final-above-start", {"StartDepth": 10.0, "FinalDepth": 15.0}),
    ("final-eq-start", {"StartDepth": 12.0, "FinalDepth": 12.0}),
    ("deeper-than-stock", {"FinalDepth": -50.0}),
    ("huge-depth", {"FinalDepth": -1e5}),
    ("clearance-below-start", {"ClearanceHeight": 5.0, "SafeHeight": 3.0}),
    ("safe-above-clearance", {"ClearanceHeight": 22.0, "SafeHeight": 40.0}),
    ("stock-to-leave-huge", {"StockToLeave": 100.0, "OffsetExtra": 100.0, "ExtraOffset": 100.0}),
    ("stock-to-leave-neg", {"StockToLeave": -5.0, "OffsetExtra": -5.0, "ExtraOffset": -5.0}),
    ("sample-0", {"SampleInterval": 0.0, "Resolution": 0.0, "Tolerance": 0.0, "Discretize": 0.0, "ScallopHeight": 0.0}),
    ("sample-tiny", {"SampleInterval": 0.001, "Resolution": 0.01, "Tolerance": 0.0001, "ScallopHeight": 0.0001}),
    ("angles-0", {"HelixAngle": 0.0, "RampAngle": 0.0, "HelixConeAngle": 0.0, "ThresholdAngle": 0.0, "MaxSlope": 0.0}),
    ("angles-90", {"HelixAngle": 90.0, "RampAngle": 90.0, "ThresholdAngle": 90.0, "MaxSlope": 90.0}),
    ("tabs-many", {"TabCount": 1000, "TabWidth": 50.0, "TabHeight": 50.0}),
    ("lead-huge", {"LeadRadius": 500.0, "LeadInOut": True}),
    ("width-0", {"Width": 0.0, "ExtraDepth": 0.0}),
    ("width-huge", {"Width": 100.0}),
    ("dwell-peck", {"PeckEnabled": True, "PeckDepth": 0.0, "DwellEnabled": True, "DwellTime": -1.0}),
    ("passes-0", {"Passes": 0, "ThreadFit": 100}),
    ("biggest-tool", {}),
    ("feed-0", {}),
)


def path_check(op, fx, params):
    """Problème du parcours calculé (texte) ou None."""
    b = fx.stock
    pos = {}
    env = 1e4
    ztop = max([b.ZMax + 60.0] + [float(params[k]) for k in ("ClearanceHeight", "SafeHeight", "StartDepth", "RetractHeight")
                                  if isinstance(params.get(k), (int, float))])
    cut_min = None
    n = 0
    for c in op.Path.Commands:
        p = c.Parameters
        for k in "XYZIJKRF":
            if k in p:
                v = p[k]
                if not math.isfinite(v):
                    return "non-finite %s in %s" % (k, c.toGCode())
                if k in "XY" and abs(v) > env:
                    return "coordinate %s=%g out of range" % (k, v)
                if k == "Z" and v > ztop + 1e-3:
                    return "Z %.3f above the highest height asked (%.3f)" % (v, ztop)
        if c.Name in ("G1", "G01", "G2", "G02", "G3", "G03") and "Z" in p:
            cut_min = p["Z"] if cut_min is None else min(cut_min, p["Z"])
        n += 1
    fd = params.get("FinalDepth")
    if cut_min is not None and cut_min < b.ZMin - 1.0 and (fd is None or fd > b.ZMin):
        return "cuts at Z %.3f, below the stock bottom %.3f (final depth %s)" % (cut_min, b.ZMin, fd)
    return None


def status_string(op):
    try:
        return op.getStatusString()
    except Exception:
        return ""


def run_case(fx, kind, case, rng, mode):
    proj = fx.proj
    tools = fx.tools_for(kind)
    if not tools:
        return {"outcome": "skip", "why": "no tool"}
    if case == "biggest-tool":
        tool, asm = max(tools, key=lambda ta: ta[0].geometry.diameter)
    else:
        tool, asm = rng.choice(tools)
    preset = rng.choice(tool.presets)
    values = preset.resolve(tool)
    params = default_params(kind, tool, values)
    base = fx.base_for(kind)
    names = opsmod.STRATEGIES[kind]["params"]
    rec = {"tool": tool.name, "dia": tool.geometry.diameter, "preset": preset.id}
    op = None
    t0 = time.time()
    try:
        op, _r = proj.add_operation(kind, "Fuzz", asm.id, preset.id, base=base, params=params)
        drawn = {}
        if mode == "random":
            for name in names:
                if rng.random() < 0.5:
                    continue
                prop = name if name in op.PropertiesList else None
                if prop is None:
                    continue
                k, choices = opsmod.param_kind(op, prop)
                if k == "other":
                    continue
                gen = limit if rng.random() < 0.15 else plausible
                try:
                    v = gen(name, k, choices, rng, fx)
                except Exception as exc:
                    raise RuntimeError("HARNESS %s: %s" % (type(exc).__name__, exc))
                if v is None:
                    continue
                drawn[name] = v
        else:
            spec = dict(NAMED_LIMITS)[case]
            drawn = {k: v for k, v in spec.items() if k in op.PropertiesList}
            if not drawn and case not in ("biggest-tool", "feed-0"):
                proj.remove_operation(op)
                return {"outcome": "skip", "why": "no such parameter"}
        rec["params"] = drawn
        if LOG_DRAWN is not None:  # paramètres connus même si le calcul plante ou gèle
            LOG_DRAWN.write(json.dumps({"ev": "drawn", "kind": kind, "case": case, "tool": tool.name,
                                        "params": drawn}) + "\n")
            LOG_DRAWN.flush()
        if os.environ.get("T3_DRY"):
            proj.remove_operation(op)
            return dict(rec, outcome="dry")
        if drawn:
            proj.update_operation(op, drawn)
        if case == "feed-0":
            try:
                proj.set_operation_feeds(op, {"feed_mm_min": 0.0})
                rec["feed0"] = "accepted"
            except (UserError, UserKeyError) as exc:
                rec["feed0"] = "refused: %s" % exc
        proj.compute()
        state = proj.operation_state(op)
        rec["state"] = state
        rec["commands"] = len(op.Path.Commands)
        if state == "failed":
            rec["outcome"] = "failed"
            rec["status"] = status_string(op)
        else:
            try:
                bad = path_check(op, fx, dict(params, **drawn))
            except Exception as exc:  # erreur du pilote, pas du logiciel
                bad = "HARNESS %s: %s" % (type(exc).__name__, exc)
            rec["outcome"] = "insane" if bad else "ok"
            if bad:
                rec["why"] = bad
        if case == "feed-0" and rec.get("feed0") == "accepted":
            try:
                _text, _an, issues = proj.preview_gcode()
                rec["feed0_issues"] = [str(m) for lvl, m in issues if lvl == "error"][:3]
            except (UserError, UserKeyError) as exc:
                rec["feed0_issues"] = ["refused: %s" % exc]
    except (UserError, UserKeyError) as exc:
        rec["outcome"] = "clear"
        rec["why"] = str(exc)
    except Exception as exc:
        rec["outcome"] = "raw"
        rec["why"] = "%s: %s" % (type(exc).__name__, exc)
        rec["trace"] = traceback.format_exc()[-1500:]
    rec["seconds"] = round(time.time() - t0, 2)
    try:
        if op is not None and op.Name in [o.Name for o in proj.operations()]:
            proj.remove_operation(op)
    except Exception as exc:
        rec["cleanup"] = "%s: %s" % (type(exc).__name__, exc)
    return rec


def cases(seed, mode, kinds):
    """Liste déterministe (stratégie, nom du cas, graine du cas)."""
    out = []
    if mode == "random":
        rng = random.Random(seed)
        for i in range(int(os.environ.get("T3_RANDOM_COUNT", "330"))):
            out.append((kinds[i % len(kinds)], "random-%d" % i, rng.randrange(1 << 30)))
    else:
        i = 0
        for kind in kinds:
            for name, _spec in NAMED_LIMITS:
                out.append((kind, name, seed * 1000 + i))
                i += 1
    return out


def main():
    env = os.environ
    log, seed = env["T3_LOG"], int(env.get("T3_SEED", "2027"))
    first, count = int(env.get("T3_FIRST", "0")), int(env.get("T3_COUNT", "100000"))
    mode = env.get("T3_MODE", "random")
    kinds = env["T3_KINDS"].split(",") if env.get("T3_KINDS") else [k for k in opsmod.STRATEGIES]
    all_cases = cases(seed, mode, kinds)
    global LOG_DRAWN
    fx = Fixture()
    with open(log, "a", encoding="utf-8") as fp:
        LOG_DRAWN = fp
        for index in range(first, min(len(all_cases), first + count)):
            kind, name, cseed = all_cases[index]
            fp.write(json.dumps({"ev": "start", "i": index, "kind": kind, "case": name}) + "\n")
            fp.flush()
            timer = threading.Timer(CASE_TIMEOUT, lambda: (fp.write(json.dumps({"ev": "timeout", "i": index}) + "\n"),
                                                           fp.flush(), os._exit(3)))
            timer.daemon = True
            timer.start()
            rec = run_case(fx, kind, name, random.Random(cseed), mode)
            timer.cancel()
            rec.update({"ev": "end", "i": index, "kind": kind, "case": name})
            fp.write(json.dumps(rec) + "\n")
            fp.flush()
            if len(fx.proj.operations()) > 0:  # opération restée : repartir propre
                for o in list(fx.proj.operations()):
                    try:
                        fx.proj.remove_operation(o)
                    except Exception:
                        pass
        fp.write(json.dumps({"ev": "done", "total": len(all_cases)}) + "\n")


main()
os._exit(0)
