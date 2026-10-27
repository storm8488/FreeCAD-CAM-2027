# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 3, flux T5 : G-code de chaque stratégie par chaque postprocesseur proposé (construction, FreeCAD requis).

    FreeCADCmd.exe -M <CAM2027> <CAM2027>/tests/machine_trials/t5_matrix.py

Sortie : variable ``CAM2027_T5_OUT`` (dossier vidé d'abord). Variables facultatives : ``CAM2027_T5_KINDS``
(stratégies séparées par des virgules), ``CAM2027_T5_POSTS`` (postprocesseurs).

Une opération par stratégie, réglages initiaux de l'interface (``default_params``) et géométrie comme « Ajouter
une opération » sans sélection, ou une sélection simple quand la stratégie en exige une (arêtes, trou, dessin).
Profil LUNYEE 4040 Nova complété de courses, avances et plage de broche connues pour que leur contrôle soit fait.
Pour chaque (stratégie, post) : ``<kind>/<post>.nc`` (aperçu d'export de Fraiz, bloquant ou non) ; dans
``manifest.json`` la référence des positions (parcours avant postprocesseur, ``reference.py``), les hauteurs de
l'opération, le brut, l'analyse et les contrôles de Fraiz. Le contrôle se fait sans FreeCAD par ``t5_check.py``.
"""

import json
import os
import shutil
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(os.path.dirname(HERE))
for p in (MOD, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import FreeCAD  # noqa: E402
import Part  # noqa: E402

from tests.machine_trials import build  # noqa: E402  (aides des essais : default_params ; importé, ne construit rien)
from tests.machine_trials import reference as refmod  # noqa: E402
from cam2027 import i18n  # noqa: E402
from cam2027.project import export as exportmod  # noqa: E402
from cam2027.project import operations as opsmod  # noqa: E402
from cam2027.project.project import Project  # noqa: E402
from cam2027.tools.library import starter_library  # noqa: E402

V = FreeCAD.Vector
OUT = os.environ.get("CAM2027_T5_OUT") or os.path.join(tempfile.gettempdir(), "fraiz-t5-matrix")

#: profil d'essai : courses, avances et broche renseignées (valeurs plausibles pour une 4040 ; seul leur contrôle
#: compte ici, pas les chiffres)
MACHINE = {"travel_x_mm": 400.0, "travel_y_mm": 400.0, "travel_z_mm": 90.0, "max_feed_xy_mm_min": 5000.0,
           "max_feed_z_mm_min": 3000.0, "spindle_min_rpm": 8000.0, "spindle_max_rpm": 24000.0}

#: postprocesseurs non G-code (dessin, ShopBot, découpe à fil, HPGL...) : exportés, pas comparés
NOT_GCODE = ("dxf", "svg", "opensbp", "rml", "wedm", "heidenhain", "philips", "dynapath", "dynapath_4060", "nccad",
             "fablin", "KineticNCBeamicon2", "jtech", "estlcam", "comparams", "example", "slic3r", "gcode")


#: variantes en plus des stratégies (outil ou réglage des flux récents)
VARIANTS = ("stockrough-ball",)


def machine():
    m = build.machine()
    for k, v in MACHINE.items():
        setattr(m, k, v)
    return m


# -- pièces -----------------------------------------------------------------------------------------------


def plate():
    """Plaque 80 x 60 x 10 (dessus Z 10) : poche 50 x 30 jusqu'à Z 4, îlot Ø12, avant-trou M8 débouchant."""
    from tests.test_pipeline import make_part

    path = os.path.join(TMP, "plate.step")
    make_part(path)
    return path


def dome():
    """Plaque 60 x 40 x 5 avec un dôme (sommet Z 10)."""
    p = Part.makeBox(60, 40, 5)
    d = Part.makeSphere(25.0, V(30, 20, -15)).common(Part.makeBox(60, 40, 30, V(0, 0, 5)))
    path = os.path.join(TMP, "dome.step")
    p.fuse(d).removeSplitter().exportStep(path)
    return path


def new_project(name, step, margins=(2.0, 1.0)):
    lib = starter_library()
    proj = Project.create(name, lib, machine())
    part = proj.import_model(step, label=name).objects[0]
    proj.create_job([part], stock={"kind": "box_margins", "xy": margins[0], "z_top": margins[1], "z_bottom": 0.0})
    return proj, proj.job.Model.Group[0]


def tool_for(lib, kind, want=None):
    """Outil compatible de la bibliothèque de démarrage : ``want`` (nom) sinon le premier par ``tool_rank``."""
    tools = [t for t in lib.tools.values() if opsmod.tool_fits(kind, t)]
    if want:
        tools = [t for t in tools if t.name == want] or tools
    tools.sort(key=lambda t: opsmod.tool_rank(kind, t))
    t = tools[0]
    return t, lib.assemblies_for_tool(t.id)[0], t.presets[0]


def add(proj, kind, base=None, want=None, **extra):
    t, asm, preset = tool_for(proj.library, kind, want)
    params = build.default_params(kind, t, preset.resolve(t))
    if kind in ("pocket2d", "adaptive") and base and opsmod.floor_groups(base) and not opsmod.floors_have_islands(base):
        params.setdefault("UseOutline", True)
    params.update(extra)
    op, _rec = proj.add_operation(kind, kind, asm.id, preset.id, base=base, params=params)
    return op, t


def setup(kind):
    """Projet + opération de la stratégie ``kind`` ; retourne ``(projet, opération, outil, note)``."""
    from tests.test_pipeline import hole_face, plate_top_outer_edges

    flat = "6 mm flat end mill 2F"
    ball = "6 mm ball end mill 2F"
    if kind == "stockrough-ball":  # D3 : ébauche sur brut avec fraise boule (profil de boule, marches reprises)
        proj, clone = new_project("T5 " + kind, DOME)
        op, t = add(proj, "stockrough", base=[(clone, [])], want=ball, StepDown=2.0)
        return proj, op, t, "dôme"
    if kind in ("rough3d", "surface3d", "waterline", "scallop", "pencil"):
        proj, clone = new_project("T5 " + kind, DOME)
        want = flat if kind == "rough3d" else ball
        extra = {"StepDown": 2.0} if kind == "rough3d" else {}
        if kind == "waterline":
            extra = {"StepDown": 2.0}
        op, t = add(proj, kind, base=[(clone, [])], want=want, **extra)
        return proj, op, t, "dôme"
    if kind in ("pocket2d", "vcarve", "engrave"):
        from cam2027.project import vectors

        proj = Project.create("T5 " + kind, starter_library(), machine())
        obj = proj.doc.addObject("Part::Feature", "Vector")
        obj.Label = "Text"
        if kind == "pocket2d":  # traits du texte plus fins que la fraise de 3 mm : un rectangle 30 x 20
            obj.Shape = Part.Wire(Part.makePolygon([V(15, 10, 0), V(45, 10, 0), V(45, 30, 0), V(15, 30, 0), V(15, 10, 0)]))
        else:
            obj.Shape = vectors.text_shape("Fz", size=20.0, origin=(10.0, 10.0))
        proj.doc.recompute()
        proj.create_sheet_job(vectors=[obj], thickness=12.0, sheet_rect=(0.0, 0.0, 60.0, 40.0))
        face = proj.drawing_clone(obj, face=True)
        subs = ["Face%d" % (i + 1) for i in range(len(face.Shape.Faces))]
        if kind == "vcarve":
            op, t = add(proj, kind, base=[(face, subs)], FinalDepth=-3.0)
        elif kind == "engrave":
            op, t = add(proj, kind, base=[(obj, [])], FinalDepth=-0.5)
        else:
            op, t = add(proj, kind, base=[(face, subs)], want="3 mm flat end mill 2F", FinalDepth=-2.0)
        return proj, op, t, "rectangle 30 x 20 sur panneau" if kind == "pocket2d" else "texte « Fz » sur panneau"
    proj, clone = new_project("T5 " + kind, PLATE)
    base = None
    want = flat
    extra = {}
    if kind in ("pocket", "offsetpocket", "adaptive", "millface", "flat3d"):
        base = opsmod.auto_geometry(kind, list(proj.job.Model.Group))
        if kind in ("pocket", "adaptive") and opsmod.floor_groups(base) and len(opsmod.floor_groups(base)) > 1:
            base = opsmod.floor_groups(base)[-1][1]  # le fond de la poche (Z 4)
    elif kind in ("chamfer",):
        base = [(clone, plate_top_outer_edges(clone))]
        want = None
    elif kind in ("drilling", "helix", "threadmill"):
        base = [(clone, [hole_face(clone)])]
        if kind == "threadmill":
            want = None
            extra = {"ThreadType": "MetricInternal6H", "ThreadName": "M8 x 1.25", "StartDepth": 10.0,
                     "FinalDepth": 0.0}
        if kind == "helix":
            want = "3 mm flat end mill 2F"
        if kind == "drilling":
            want = "3 mm drill"
    elif kind == "slot":
        base = [(clone, plate_top_outer_edges(clone)[:1])]
        want = "3 mm flat end mill 2F"
        extra = {"FinalDepth": 9.0}
    else:  # profile, contour2027, stockrough : pièce entière
        base = [(clone, [])]
    op, t = add(proj, kind, base=base, want=want, **extra)
    return proj, op, t, "plaque à poche, îlot et avant-trou"


# -- export ------------------------------------------------------------------------------------------------


def path_commands(proj):
    return build.path_commands(proj.job)


def heights(op):
    base = op
    out = {}
    for name in ("ClearanceHeight", "SafeHeight", "StartDepth", "FinalDepth"):
        v = getattr(base, name, None)
        if v is not None:
            out[name] = float(getattr(v, "Value", v))
    return out


def post_args(post):
    if post in ("grbl", "refactored_grbl"):
        return "--no-show-editor --precision=3"
    return "--no-show-editor"


def run_kind(kind, posts, log=print, keep=None):
    """Construit, calcule et postprocesse ``kind`` ; ``keep(proj, op)`` appelé avant la fermeture du projet."""
    t0 = time.time()
    rec = {"kind": kind, "posts": {}}
    proj, op, tool, part = setup(kind)
    try:
        rec["part"] = part
        rec["tool"] = {"name": tool.name, "type": tool.tool_type, "diameter": tool.geometry.diameter}
        proj.compute()
        rec["state"] = proj.operation_state(op)
        rec["compute_s"] = round(time.time() - t0, 2)
        base = proj.base_operation(op)
        rec["heights"] = heights(base)
        tc = base.ToolController
        rec["tc"] = {"feed_h": float(tc.HorizFeed.Value) * 60.0, "feed_v": float(tc.VertFeed.Value) * 60.0,
                     "rapid_h": float(tc.HorizRapid.Value) * 60.0, "spindle": float(tc.SpindleSpeed),
                     "dir": str(tc.SpindleDir), "number": int(tc.ToolNumber)}
        rec["stock"] = proj.stock_bounds()
        rec["model_top"] = max(m.Shape.BoundBox.ZMax for m in proj.job.Model.Group)
        cmds = path_commands(proj)
        rec["path_commands"] = len(cmds)
        try:
            rec["reference"] = refmod.reference(cmds)
        except ValueError as exc:  # G83 / G73 non développés par la référence
            rec["reference"] = None
            rec["reference_error"] = str(exc)
        rec["path_codes"] = sorted({c for c, _p in cmds})
        folder = os.path.join(OUT, kind)
        os.makedirs(folder, exist_ok=True)
        for post in posts:
            prec = {"args": post_args(post)}
            with open(os.path.join(OUT, "progress.log"), "a", encoding="utf-8") as fp:  # dernier post commencé
                fp.write("%s %s\n" % (kind, post))
            t1 = time.time()
            try:
                text, an, issues = proj.preview_gcode(post, prec["args"])
                prec["ok"] = True
                prec["analysis"] = {k: v for k, v in an.items() if k not in ("probe", "a_positions")}
                prec["analysis"]["bbox"] = {k: list(v) for k, v in an["bbox"].items()}
                prec["issues"] = [[lvl, str(m)] for lvl, m in issues]
                nc = os.path.join(folder, post + ".nc")
                with open(nc, "w", encoding="utf-8", newline="\n") as fp:
                    fp.write(text)
                prec["nc"] = "%s/%s.nc" % (kind, post)
            except (Exception, SystemExit) as exc:  # SystemExit : postprocesseur qui appelle sys.exit (argparse)
                prec["ok"] = False
                prec["exception"] = "%s: %s" % (type(exc).__name__, exc)
                prec["trace"] = traceback.format_exc()[-1500:]
            prec["s"] = round(time.time() - t1, 2)
            rec["posts"][post] = prec
        log("%-13s %-8s %6d cmds  %5.1f s  posts ok %d/%d" % (
            kind, rec["state"], len(cmds), time.time() - t0, sum(1 for p in rec["posts"].values() if p["ok"]),
            len(posts)))
        if keep is not None:
            keep(proj, op)
    finally:
        proj.close()
    return rec


def prepare(out=None):
    """Dossiers et pièces (STEP) ; ``out`` : dossier de sortie (vidé)."""
    global TMP, PLATE, DOME, OUT
    OUT = out or OUT
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    TMP = tempfile.mkdtemp(prefix="fraiz-t5-")
    PLATE, DOME = plate(), dome()


def cleanup():
    shutil.rmtree(TMP, ignore_errors=True)


def main():
    i18n.set_language("en")
    FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
    prepare()
    kinds = os.environ.get("CAM2027_T5_KINDS")
    kinds = kinds.split(",") if kinds else list(opsmod.STRATEGIES) + list(VARIANTS)
    posts = os.environ.get("CAM2027_T5_POSTS")
    posts = posts.split(",") if posts else exportmod.available_postprocessors()
    manifest = {"machine": MACHINE, "posts": posts, "not_gcode": NOT_GCODE, "kinds": {}}
    logf = open(os.path.join(OUT, "build.log"), "w", encoding="utf-8")

    def log(msg):
        print(msg)
        logf.write(msg + "\n")
        logf.flush()

    for kind in kinds:
        try:
            manifest["kinds"][kind] = run_kind(kind, posts, log)
        except Exception as exc:
            manifest["kinds"][kind] = {"kind": kind, "setup_error": "%s: %s" % (type(exc).__name__, exc),
                                       "trace": traceback.format_exc()[-2000:]}
            log("%-13s ÉCHEC préparation : %s" % (kind, exc))
        with open(os.path.join(OUT, "manifest.json"), "w", encoding="utf-8", newline="\n") as fp:
            json.dump(manifest, fp, indent=1, ensure_ascii=False)
    cleanup()
    logf.close()


if __name__ == "__main__" or not __package__:  # lancé par FreeCADCmd (pas importé par les tests)
    main()
