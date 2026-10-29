# SPDX-License-Identifier: LGPL-2.1-or-later
"""[T3] Robustesse : géométries dégénérées, fichiers vides ou corrompus, valeurs limites, enregistrement /
réouverture, Annuler / Rétablir en rafale. Chaque chemin finit par un parcours sain ou un message destiné à
l'utilisateur (``UserError``), jamais par une exception Python brute (« Operation failed: list index out of
range »)."""

import math
import os
import shutil
import stat
import tempfile
import unittest

import FreeCAD
import Part

from cam2027.i18n import UserError, UserKeyError
from cam2027.project import operations as opsmod
from cam2027.project.project import Project
from cam2027.tools.library import starter_library
from cam2027.gui.commands import default_params

V = FreeCAD.Vector
CLEAR = (UserError, UserKeyError)


def close_all():
    for name in list(FreeCAD.listDocuments()):
        FreeCAD.closeDocument(name)


def tool_for(lib, kind, diameter=None):
    tools = [t for t in lib.search("") if opsmod.tool_fits(kind, t) and lib.assemblies_for_tool(t.id) and t.presets]
    if diameter is not None:
        tools.sort(key=lambda t: abs(t.geometry.diameter - diameter))
    return tools[0] if tools else None


def add_and_compute(proj, kind, base, params=None):
    """Comme la commande « Ajouter une opération » : paramètres par défaut du préréglage, calcul. Retourne
    ``(op, état)`` ; une ``UserError`` est laissée passer (message clair)."""
    lib = proj.library
    tool = tool_for(lib, kind, 3.0)
    asm = lib.assemblies_for_tool(tool.id)[0]
    preset = tool.presets[0]
    p = default_params(kind, tool, preset.resolve(tool))
    p.update(params or {})
    op, _rec = proj.add_operation(kind, "T3 " + kind, asm.id, preset.id, base=base, params=p)
    proj.compute()
    return op, proj.operation_state(op)


def finite_path(op):
    for c in op.Path.Commands:
        for k, v in c.Parameters.items():
            if not math.isfinite(v):
                return False
    return True


class _Robust(unittest.TestCase):
    def tearDown(self):
        close_all()

    def attempt(self, what, fn, *args, **kw):
        """Appelle ``fn`` : un résultat ou un message clair ; une autre exception fait échouer le test."""
        try:
            return ("ok", fn(*args, **kw))
        except CLEAR as exc:
            self.assertTrue(str(exc).strip(), what)
            return ("clear", str(exc))
        except Exception as exc:  # noqa: BLE001 : c'est justement ce qu'on cherche
            self.fail("%s: raw %s: %s" % (what, type(exc).__name__, exc))


# -- dessins 2D dégénérés --------------------------------------------------------------------------------------

DRAWING_KINDS = ("profile", "contour2027", "pocket2d", "offsetpocket", "engrave", "vcarve", "adaptive", "pocket")


def drawings():
    return {
        "open-polyline": Part.makePolygon([V(0, 0, 0), V(40, 0, 0), V(40, 30, 0)]),
        "bow-tie": Part.makePolygon([V(0, 0, 0), V(40, 30, 0), V(40, 0, 0), V(0, 30, 0), V(0, 0, 0)]),
        "tiny-square": Part.makePolygon([V(0, 0, 0), V(0.01, 0, 0), V(0.01, 0.01, 0), V(0, 0.01, 0), V(0, 0, 0)]),
        "tiny-circle": Part.Wire(Part.makeCircle(0.005, V(5, 5, 0))),
        "short-line": Part.makeLine(V(0, 0, 0), V(1e-4, 0, 0)),
        "huge-square": Part.makePolygon([V(0, 0, 0), V(5000, 0, 0), V(5000, 3000, 0), V(0, 3000, 0), V(0, 0, 0)]),
        "slit": Part.makePolygon([V(0, 0, 0), V(40, 0, 0), V(40, 0.05, 0), V(0, 0.05, 0), V(0, 0, 0)]),
    }


class TestDegenerateDrawings(_Robust):
    def test_degenerate_drawings_every_strategy(self):
        """Contour ouvert, nœud papillon, faces minuscules, ligne quasi nulle, dessin de 5 m, fente de 0,05 mm :
        chaque stratégie 2D donne un parcours fini ou un message clair."""
        seen = {}
        for name, shape in drawings().items():
            for kind in DRAWING_KINDS:
                if name == "huge-square" and kind in ("adaptive", "pocket", "pocket2d", "offsetpocket", "vcarve"):
                    continue  # vider 15 m² à la fraise de 3 mm : calcul légitimement long, pas un cas limite
                proj = Project.create("T3 %s %s" % (name, kind), starter_library())
                vec = proj.doc.addObject("Part::Feature", "Vec")
                vec.Shape = shape
                proj.doc.recompute()
                outcome, value = self.attempt("%s / job" % name, proj.create_sheet_job, thickness=10.0)
                if outcome == "clear":
                    seen[(name, kind)] = "job: " + value
                    proj.close()
                    continue
                outcome, value = self.attempt("%s / %s" % (name, kind), add_and_compute, proj, kind, [(vec, [])],
                                              {"FinalDepth": -3.0, "StepDown": 1.5})
                if outcome == "ok":
                    op, state = value
                    self.assertTrue(finite_path(op), (name, kind))
                    seen[(name, kind)] = state
                else:
                    seen[(name, kind)] = value
                proj.close()
        self.assertTrue(seen)


# -- fichiers vides ou corrompus ------------------------------------------------------------------------------

EMPTY_SVG = '<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100"></svg>\n'
TEXT_SVG = ('<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100">'
            '<text x="10" y="10">Hello</text></svg>\n')


def stl_ascii(facets):
    out = ["solid t3"]
    for a, b, c in facets:
        out += ["facet normal 0 0 0", " outer loop"] + [" vertex %g %g %g" % p for p in (a, b, c)] + [" endloop", "endfacet"]
    out.append("endsolid t3")
    return "\n".join(out) + "\n"


def cube_facets(s=20.0, drop_top=False):
    p = [(0, 0, 0), (s, 0, 0), (s, s, 0), (0, s, 0), (0, 0, s), (s, 0, s), (s, s, s), (0, s, s)]
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    if drop_top:
        quads = [q for q in quads if q != (4, 5, 6, 7)]
    out = []
    for a, b, c, d in quads:
        out += [(p[a], p[b], p[c]), (p[a], p[c], p[d])]
    return out


class TestBrokenFiles(_Robust):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cam2027-t3-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def write(self, name, data, mode="w"):
        path = os.path.join(self.tmp, name)
        with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as fp:
            fp.write(data)
        return path

    def import_then_job(self, path):
        """Import puis job comme l'interface (pièce : job sur les candidats ; dessin : panneau)."""
        proj = Project.create("T3 import", starter_library())
        outcome, res = self.attempt(os.path.basename(path) + " / import", proj.import_model, path)
        if outcome == "clear":
            return proj, "import: " + res
        kind = res.kind
        if kind == "vector":
            outcome, value = self.attempt(os.path.basename(path) + " / sheet", proj.create_sheet_job)
        else:
            models = proj.model_candidates()
            if not models:
                return proj, "no model (%s)" % ", ".join(str(w) for w in res.warnings)
            outcome, value = self.attempt(os.path.basename(path) + " / job", proj.create_job, models)
        return proj, outcome if outcome == "ok" else value

    def test_empty_and_corrupt_files(self):
        """SVG vide, SVG texte seul, SVG pas XML, fichier vide, STEP tronqué, DXF vide, STL vide / ouvert /
        à facettes nulles : un message clair ou un projet utilisable, jamais une exception brute."""
        files = {
            "empty.svg": EMPTY_SVG,
            "text-only.svg": TEXT_SVG,
            "not-xml.svg": "this is not xml <<<",
            "zero.svg": "",
            "zero.step": "",
            "truncated.step": "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('x'),'2;1');\n",
            "garbage.step": "\x00\x01garbage" * 100,
            "empty.dxf": "0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n",
            "garbage.dxf": "nothing here\n",
            "empty.stl": "solid t3\nendsolid t3\n",
            "zero.stl": "",
            "open.stl": stl_ascii(cube_facets(drop_top=True)),
            "degenerate.stl": stl_ascii([((0, 0, 0), (0, 0, 0), (0, 0, 0)), ((0, 0, 0), (1, 0, 0), (2, 0, 0))]
                                        + cube_facets()),
        }
        results = {}
        for name, data in files.items():
            path = self.write(name, data)
            proj, results[name] = self.import_then_job(path)
            proj.close()
        self.assertEqual(len(results), len(files))

    def test_open_mesh_machinable_in_3d(self):
        """Maillage non fermé (cube sans dessus) : surface 3D ; les finitions 3D calculent ou refusent
        clairement, les stratégies 2D refusent clairement."""
        path = self.write("open-cube.stl", stl_ascii(cube_facets(drop_top=True)))
        proj = Project.create("T3 open mesh", starter_library())
        res = proj.import_model(path)
        models = proj.model_candidates()
        if not models:
            self.skipTest("open mesh not offered as a model: %s" % res.warnings)
        self.attempt("open mesh job", proj.create_job, models)
        if not proj.has_job:
            return
        clones = list(proj.job.Model.Group)
        for kind in ("surface3d", "waterline", "scallop", "profile", "pocket", "stockrough"):
            self.attempt("open mesh / " + kind, add_and_compute, proj, kind, [(c, []) for c in clones])

    def test_white_and_broken_images(self):
        """Image toute blanche, image 1 x 1, PNG corrompu : vectorisation, Photo V-carve et relief répondent par
        un message clair."""
        from PySide import QtGui
        from cam2027.project import bitmap, relief

        white = os.path.join(self.tmp, "white.png")
        img = QtGui.QImage(64, 48, QtGui.QImage.Format_RGB32)
        img.fill(0xFFFFFFFF)
        self.assertTrue(img.save(white))
        one = os.path.join(self.tmp, "one.png")
        QtGui.QImage(1, 1, QtGui.QImage.Format_RGB32).save(one)
        broken = self.write("broken.png", b"\x89PNG\r\n\x1a\nbroken", "wb")
        proj = Project.create("T3 images", starter_library())
        for path in (white, one, broken):
            n = os.path.basename(path)
            out, _v = self.attempt(n + " / trace", bitmap.trace_to_vector, proj, path, 50.0)
            if n == "white.png":
                self.assertEqual(out, "clear")
            self.attempt(n + " / photo", bitmap.photo_lines, path, 50.0, 2.0, 1.0)
            self.attempt(n + " / relief", relief.make_relief, proj.doc, path, 50.0, 5.0)
        # paramètres limites de la vectorisation et du Photo V-carve
        black = os.path.join(self.tmp, "black.png")
        img.fill(0xFF000000)
        img.save(black)
        for kw in ({"threshold": 0.0}, {"threshold": 1.0}, {"cells": 0}, {"tolerance": 0.0}, {"min_area": -1.0},
                   {"tolerance": 1e6}, {"min_area": 1e9}):
            self.attempt("trace %s" % kw, bitmap.trace, black, 50.0, **kw)
        for args in ((0.0, 2.0, 1.0), (50.0, 0.0, 1.0), (50.0, 2.0, 0.0), (-5.0, 2.0, 1.0)):
            self.attempt("photo %s" % (args,), bitmap.photo_lines, black, *args)
        lines = bitmap.photo_lines(black, 50.0, 2.0, 1.0)
        self.assertTrue(lines)
        self.attempt("relief 0 width", relief.make_relief, proj.doc, black, 0.0, 5.0)
        self.attempt("relief neg height", relief.make_relief, proj.doc, black, 50.0, -5.0)

    def test_part_smaller_than_tool(self):
        """Pièce de 1 x 1 x 1 mm, fraise de 6 mm : chaque stratégie calcule ou refuse clairement."""
        lib = starter_library()
        for kind in opsmod.STRATEGIES:
            proj = Project.create("T3 tiny " + kind, lib)
            part = proj.doc.addObject("Part::Feature", "Tiny")
            part.Shape = Part.makeBox(1, 1, 1)
            proj.doc.recompute()
            proj.create_job([part], stock={"kind": "box_margins", "xy": 1.0, "z_top": 0.5, "z_bottom": 0.0})
            clone = proj.job.Model.Group[0]
            base = opsmod.auto_geometry(kind, [clone])
            if base is None:
                base = [(clone, [])]
            elif not base:
                base = [(clone, ["Face6"])]
            if kind in ("engrave", "chamfer"):
                base = [(clone, ["Edge2", "Edge4"])]
            if kind == "slot":
                base = []
            out, value = self.attempt("tiny / " + kind, add_and_compute, proj, kind, base)
            if out == "ok":
                self.assertTrue(finite_path(value[0]), kind)
            proj.close()


# -- enregistrement et réouverture ----------------------------------------------------------------------------

TOP = 20.0


def make_part():
    """Bloc 80 x 60 x 20 : poche à îlot, fond à 4 mm, trou débouchant de 10, avant-trou M6, lamage, arête
    arrondie (le même que ``fuzz_t3.py``)."""
    box = Part.makeBox(80, 60, TOP)
    box = box.makeFillet(4.0, [e for e in box.Edges if abs(e.BoundBox.ZMin - TOP) < 1e-6 and abs(e.BoundBox.YMin - 60) < 1e-6
                                and abs(e.BoundBox.YMax - 60) < 1e-6])
    pocket = Part.makeBox(30, 20, 8, V(8, 8, TOP - 8))
    island = Part.makeBox(6, 6, 8, V(20, 15, TOP - 8))
    shallow = Part.makeBox(20, 14, 4, V(50, 6, TOP - 4))
    hole = Part.makeCylinder(5, TOP + 2, V(62, 40, -1))
    small = Part.makeCylinder(3, 10, V(15, 45, TOP - 10))
    tap = Part.makeCylinder(2.5, TOP + 2, V(40, 48, -1))
    return box.cut(pocket.cut(island)).cut(shallow).cut(hole).cut(small).cut(tap).removeSplitter()


def base_for(kind, models):
    model = models[0]
    top_edges = ["Edge%d" % (i + 1) for i, e in enumerate(model.Shape.Edges)
                 if abs(e.BoundBox.ZMin - TOP) < 1e-6 and abs(e.BoundBox.ZMax - TOP) < 1e-6]
    if kind in ("engrave", "chamfer"):
        return [(model, top_edges[:6])], {}
    if kind == "vcarve":
        faces = ["Face%d" % (i + 1) for i, f in enumerate(model.Shape.Faces)
                 if abs(f.BoundBox.ZMin - TOP) < 1e-6 and abs(f.BoundBox.ZMax - TOP) < 1e-6]
        return [(model, faces[:1])], {}
    if kind == "slot":
        return [], {"CustomPoint1": V(10, 50, TOP), "CustomPoint2": V(50, 50, TOP), "FinalDepth": TOP - 2}
    auto = opsmod.auto_geometry(kind, models)
    return ([(m, []) for m in models] if auto is None else auto), {}


def all_ops_project(name, kinds=None):
    lib = starter_library()
    proj = Project.create(name, lib)
    part = proj.doc.addObject("Part::Feature", "Part")
    part.Shape = make_part()
    proj.doc.recompute()
    proj.create_job([part], stock={"kind": "box_margins", "xy": 3.0, "z_top": 1.0, "z_bottom": 0.0})
    models = list(proj.job.Model.Group)
    for kind in kinds or opsmod.STRATEGIES:
        tool = tool_for(lib, kind, 3.0)
        asm = lib.assemblies_for_tool(tool.id)[0]
        params = default_params(kind, tool, tool.presets[0].resolve(tool))
        base, extra = base_for(kind, models)
        params.update(extra)
        proj.add_operation(kind, "Op " + kind, asm.id, tool.presets[0].id, base=base, params=params)
    proj.compute()
    return proj


def gcode_of(proj):
    return {o.Label: [c.toGCode() for c in o.Path.Commands] for o in proj.operations()}


def paths_of(proj):
    return {o.Label: [(c.Name, dict(c.Parameters)) for c in o.Path.Commands if not c.Name.startswith("(")]
            for o in proj.operations()}


def differing(a, b, tol=1e-4):
    """Opérations dont les parcours diffèrent de plus de ``tol`` mm : le parcours est relu du fichier avec 6
    décimales (écarts jusqu'à 7e-7 mm après réouverture, sur l'ébauche, le surfaçage, le scallop)."""
    out = []
    for k, x in a.items():
        y = b.get(k)
        if y is None or len(x) != len(y) or any(n1 != n2 or set(p1) != set(p2) or any(abs(p1[q] - p2[q]) > tol for q in p1)
                                                for (n1, p1), (n2, p2) in zip(x, y)):
            out.append(k)
    return sorted(out)


class TestSaveReopen(_Robust):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cam2027-t3-save-")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_every_strategy_same_toolpath_after_reopening(self):
        """Une opération de chaque stratégie : parcours identiques après enregistrement / réouverture, puis après
        un recalcul complet du projet rouvert ; registre, états et paramètres de l'éditeur relus."""
        proj = all_ops_project("T3 all ops")
        before = gcode_of(proj)
        before_p = paths_of(proj)
        states = {o.Label: proj.operation_state(o) for o in proj.operations()}
        self.assertEqual(len(before), len(opsmod.STRATEGIES))
        reg = dict(proj.registry)
        path = os.path.join(self.tmp, "all-ops.FCStd")
        proj.save(path)
        proj.close()
        proj = Project.open(path)
        self.assertEqual(gcode_of(proj), before)
        self.assertEqual({o.Label: proj.operation_state(o) for o in proj.operations()}, states)
        self.assertEqual(sorted(proj.registry), sorted(reg))
        for op in proj.operations():
            kind = proj.registry[op.Name]["kind"]
            opsmod.read_params(op, opsmod.STRATEGIES[kind]["params"])  # l'éditeur relit chaque valeur
        for op in proj.operations():
            op.touch()
        proj.compute()
        diff = differing(before_p, paths_of(proj))
        # la poche dans un dessin change de point de départ à chaque recalcul, même sans réouverture (T3-4,
        # ``test_pocket2d_recompute_is_deterministic``) : seule exception admise
        self.assertEqual([k for k in diff if k != "Op pocket2d"], [], "toolpaths changed after recomputing the reopened project")
        self.assertEqual({o.Label: proj.operation_state(o) for o in proj.operations()}, states)

    def test_reopened_in_a_new_session_keeps_the_fraiz_patches(self):
        """[T3-8] BLOQUANT : les correctifs Fraiz des stratégies FreeCAD n'étaient posés qu'à la création d'une
        opération (``strategy_module``). Projet 0.1.6 rouvert dans une session neuve puis recalculé : V-carving
        4 366 -> 1 098 commandes (code FreeCAD d'origine, morsure des coins revenue) ; de même la poche dans un
        dessin, la fusion des faces, les modèles maillés et le Z constant parallèle. Rouvert et recalculé dans un
        FreeCADCmd neuf : mêmes parcours, correctifs posés."""
        import json
        import subprocess

        proj = all_ops_project("T3 new session", kinds=("vcarve", "pocket2d", "waterline", "adaptive"))
        before = {k: len(v) for k, v in gcode_of(proj).items()}
        path = os.path.join(self.tmp, "new-session.FCStd")
        proj.save(path)
        proj.close()
        out = os.path.join(self.tmp, "new-session.json")
        script = os.path.join(self.tmp, "new_session.py")
        mod = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(script, "w", encoding="utf-8") as fp:
            fp.write("import json, os, sys\nsys.path.insert(0, %r)\nimport FreeCAD\n"
                     "FreeCAD.ConfigSet('SuppressRecomputeRequiredDialog', 'True')\n"
                     "from cam2027.project.project import Project\n"
                     "import Path.Op.Vcarve as V\n"
                     "p = Project.open(%r)\n"
                     "patched = bool(getattr(V.ObjectVcarve.buildMedialWires, 'cam2027_patched', False))\n"
                     "[o.touch() for o in p.operations()]\np.compute()\n"
                     "json.dump({'patched': patched, 'n': {o.Label: len(o.Path.Commands) for o in p.operations()}},"
                     " open(%r, 'w'))\nos._exit(0)\n" % (mod, path, out))
        exe = os.path.join(FreeCAD.getHomePath(), "bin", "FreeCADCmd.exe")
        subprocess.run([exe, "-M", mod, script], timeout=900, capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        res = json.load(open(out))
        self.assertTrue(res["patched"], "V-carving patch not installed after Project.open in a new session")
        self.assertEqual(res["n"], before)

    def test_pocket2d_recompute_is_deterministic(self):
        """[T3-4] MINEUR, déjà en 0.1.6 (``3aa90b08``) : la poche dans un dessin (``Path.Op.PocketShape``)
        sur trois fonds partait d'un autre coin à chaque recalcul (X32 Y21, X14 Y14, X14 Y21...) : même nombre de
        commandes, G-code différent d'un calcul à l'autre. Corrigé par N1 (``operations.stable_wire_order``)."""
        proj = all_ops_project("T3 pocket2d", kinds=("pocket2d",))
        first = gcode_of(proj)
        for _i in range(3):
            proj.operations()[0].touch()
            proj.compute()
            self.assertEqual(gcode_of(proj), first)

    def test_corrupt_projects_give_a_clear_error(self):
        """Projet tronqué, zip sans Document.xml, Document.xml abîmé, fichier vide, document FreeCAD sans
        projet Fraiz : ``Project.open`` refuse par une exception, jamais un projet à moitié ouvert ; le
        document FreeCAD sans projet est refusé par un message clair."""
        import zipfile

        proj = all_ops_project("T3 corrupt src", kinds=("profile", "pocket"))
        good = os.path.join(self.tmp, "good.FCStd")
        proj.save(good)
        proj.close()
        raw = open(good, "rb").read()
        cases = {"truncated.FCStd": raw[: len(raw) // 2], "empty.FCStd": b"", "garbage.FCStd": bytes(range(256)) * 8}
        with zipfile.ZipFile(good) as z:
            members = {n: z.read(n) for n in z.namelist()}
        for name, mutate in (("no-document.FCStd", lambda m: m.pop("Document.xml")),
                             ("bad-xml.FCStd", lambda m: m.__setitem__("Document.xml", m["Document.xml"][: len(m["Document.xml"]) // 3])),
                             ("no-guidoc.FCStd", lambda m: m.pop("GuiDocument.xml", None))):
            m = dict(members)
            mutate(m)
            with zipfile.ZipFile(os.path.join(self.tmp, name), "w") as z:
                for n, data in m.items():
                    z.writestr(n, data)
            cases[name] = None
        for name, data in cases.items():
            path = os.path.join(self.tmp, name)
            if data is not None:
                with open(path, "wb") as fp:
                    fp.write(data)
            before = set(FreeCAD.listDocuments())
            try:
                p = Project.open(path)
            except CLEAR:
                pass
            except Exception as exc:  # noqa: BLE001 : FreeCAD refuse le fichier (OSError, Base.FreeCADError)
                self.assertTrue(str(exc), name)
            else:
                # ouvert quand même (zip partiellement lisible) : un projet cohérent ou un refus à l'usage
                if name == "no-guidoc.FCStd":
                    self.assertEqual(len(p.operations()), 2)
                else:
                    self.attempt(name + " / compute", p.compute)
            for d in set(FreeCAD.listDocuments()) - before:
                FreeCAD.closeDocument(d)
        plain = FreeCAD.newDocument("T3Plain")
        plain.addObject("Part::Box", "Box")
        plain_path = os.path.join(self.tmp, "plain.FCStd")
        plain.saveAs(plain_path)
        FreeCAD.closeDocument(plain.Name)
        with self.assertRaises(UserError):
            Project.open(plain_path)

    def test_read_only_file(self):
        """Projet en lecture seule : il s'ouvre ; enregistrer refuse par une exception (le fichier n'est pas
        abîmé), « Enregistrer sous » ailleurs marche."""
        proj = all_ops_project("T3 read only", kinds=("profile",))
        path = os.path.join(self.tmp, "ro.FCStd")
        proj.save(path)
        proj.close()
        size = os.path.getsize(path)
        os.chmod(path, stat.S_IREAD)
        self.addCleanup(os.chmod, path, stat.S_IREAD | stat.S_IWRITE)
        proj = Project.open(path)
        proj.operations()[0].Label = "Changed"
        with self.assertRaises(Exception):
            proj.save()
        self.assertEqual(os.path.getsize(path), size)
        other = os.path.join(self.tmp, "ro-copy.FCStd")
        proj.save(other)
        self.assertTrue(os.path.isfile(other))


# -- valeurs limites des moteurs Fraiz ------------------------------------------------------------------------


class TestEngineLimits(_Robust):
    def test_depth_levels_refuse_zero_negative_and_endless(self):
        """[T3-1] Passe axiale 0 ou négative : ``offsetpocket`` / ``stockrough`` bouclaient sans fin (8,8 Go en 26 s,
        fuzz ``limits`` cas 75-76) ; ``contour2027`` faisait une seule passe à pleine profondeur. Profondeur
        finale à -100 000 mm : des dizaines de milliers de niveaux. Refus par un message clair."""
        from cam2027.i18n import Msg
        from cam2027.project.stockrough import MAX_LEVELS, depth_levels

        self.assertEqual(depth_levels(20.0, 10.0, 2.5, Msg("2D pocket")), [17.5, 15.0, 12.5, 10.0])
        self.assertEqual(depth_levels(20.0, 19.0, 5.0, Msg("2D pocket")), [19.0])
        for step in (0.0, -2.0, 1e-9):
            with self.assertRaises(UserError):
                depth_levels(20.0, 10.0, step, Msg("2D pocket"))
        with self.assertRaises(UserError) as cm:
            depth_levels(20.0, -1e5, 1.5, Msg("stock roughing"))
        self.assertIn("depth passes", str(cm.exception))
        self.assertEqual(len(depth_levels(20.0, 20.0 - MAX_LEVELS * 0.1, 0.1, Msg("2D contour"))), MAX_LEVELS)

    def _project(self, name):
        proj = Project.create(name, starter_library())
        part = proj.doc.addObject("Part::Feature", "Part")
        part.Shape = make_part()
        proj.doc.recompute()
        proj.create_job([part], stock={"kind": "box_margins", "xy": 3.0, "z_top": 1.0, "z_bottom": 0.0})
        return proj

    def test_fraiz_engines_with_limit_values(self):
        """Poche 2D, ébauche sur brut, contour Fraiz : passe 0 / négative / profondeur énorme refusées (opération
        en échec avec le message, calcul court) ; angle d'hélice 0 (division par zéro, cas 90) ou 0,001° :
        parcours calculé, angle borné."""
        import time

        proj = self._project("T3 engines")
        models = list(proj.job.Model.Group)
        for kind in ("offsetpocket", "stockrough", "contour2027"):
            base, _extra = base_for(kind, models)
            for params, refused in (({"StepDown": 0.0}, True), ({"StepDown": -2.0}, True),
                                    ({"StartDepth": 21.0, "FinalDepth": -1e5}, True), ({"HelixAngle": 0.0}, False),
                                    ({"HelixAngle": 0.001}, False), ({"RampAngle": 0.0}, False)):
                n_objects = len(proj.doc.Objects)
                t0 = time.time()
                try:
                    op, state = add_and_compute(proj, kind, base, params)
                except UserError as exc:  # refus avant toute création : rien laissé dans le projet
                    self.assertTrue(refused, (kind, params, exc))
                    self.assertTrue("step down" in str(exc) or "depth passes" in str(exc), exc)
                    self.assertEqual(len(proj.doc.Objects), n_objects, (kind, params))
                    continue
                if not set(params) <= set(op.PropertiesList):
                    proj.remove_operation(op)
                    continue
                self.assertFalse(refused, (kind, params, state))
                self.assertLess(time.time() - t0, 60.0, (kind, params))
                self.assertNotEqual(state, "failed", (kind, params, op.getStatusString()))
                self.assertTrue(finite_path(op))
                proj.remove_operation(op)
            # éditeur : la valeur refusée n'est pas appliquée ; propriété écrite à la main (vue des propriétés de
            # FreeCAD, projet ancien) : le moteur refuse vite, avec le message
            op, state = add_and_compute(proj, kind, base)
            good = op.StepDown.Value
            with self.assertRaises(UserError):
                proj.update_operation(op, {"StepDown": 0.0})
            self.assertEqual(op.StepDown.Value, good)
            with self.assertRaises(UserError):
                proj.update_operation(op, {"FinalDepth": -1e5})
            op.StepDown = 0.0
            t0 = time.time()
            proj.compute()
            self.assertLess(time.time() - t0, 60.0, kind)
            self.assertEqual(proj.operation_state(op), "failed", kind)
            self.assertIn("step down", op.getStatusString(), kind)
            proj.remove_operation(op)

    def test_freecad_strategies_step_down_zero(self):
        """[T3-2] Passe axiale 0 sur le contour, la poche FreeCAD, la poche dans un dessin : FreeCAD répondait
        « float division by zero » (rapport seulement, « aucun parcours valide » dans l'interface). Refusée à la
        création et dans l'éditeur par un message clair, même en passe unique (la surface 3D de FreeCAD divise
        par la passe dans tous les modes) ; une finition 3D en passe unique avec une profondeur finale très basse
        n'est pas refusée (pas de niveaux)."""
        proj = self._project("T3 step 0")
        models = list(proj.job.Model.Group)
        for kind in ("profile", "pocket", "pocket2d", "adaptive", "millface", "helix", "engrave", "surface3d"):
            base, extra = base_for(kind, models)
            with self.assertRaises(UserError, msg=kind) as cm:
                add_and_compute(proj, kind, base, dict(extra, StepDown=0.0))
            self.assertIn("step down must be above 0", str(cm.exception))
        base, _extra = base_for("surface3d", models)
        op, state = add_and_compute(proj, "surface3d", base, {"StepDown": 0.01, "FinalDepth": -1e4,
                                                               "SampleInterval": 1.0, "StepOver": 50})
        self.assertNotEqual(state, "failed", op.getStatusString())


class TestOtherLimits(_Robust):
    def test_sampling_step_over_and_chamfer(self):
        """[T3-5] Campagne de valeurs limites sur ``f322093b`` : surface 3D à intervalle 0 = 6,1 Go, Z constant à
        intervalle 0 = plantage natif, à 0,001 mm = 6,4 Go, chanfrein à passe -2 = 6,1 Go, recouvrement 0 % de
        l'adaptative / hélice = « Caught an unknown exception! » / « Invalid value for parameter 'step_over' ».
        Refusés par un message clair, avant toute création ; les valeurs normales passent."""
        proj = TestEngineLimits._project(self, "T3 other limits")
        models = list(proj.job.Model.Group)
        cases = (("surface3d", {"SampleInterval": 0.0}, "sample interval must be above 0"),
                 ("waterline", {"SampleInterval": 0.0}, "sample interval must be above 0"),
                 ("waterline", {"SampleInterval": 0.001}, "surface samples"),
                 ("chamfer", {"StepDown": -2.0}, "step down must be above 0"),
                 ("adaptive", {"StepOver": 0}, "step over must be above 0"),
                 ("helix", {"StepOver": 0}, "step over must be above 0"),
                 ("stockrough", {"Resolution": 0.0}, "resolution must be above 0"),
                 ("surface3d", {"SampleInterval": 0.0001}, "surface samples"),  # fuzz random-56 : > 300 s, 4,4 Go
                 ("waterline", {"SampleInterval": 1.072, "BoundaryAdjustment": 10000.0}, "surface samples"),  # random-78 : plantage
                 ("rough3d", {"StockToLeave": 1e6}, "larger than the stock"),  # random-244 : > 390 s
                 ("chamfer", {"Width": 1e4}, "larger than the tool radius"))  # random-143 : coupe à Z -17 301
        for kind, params, text in cases:
            base, extra = base_for(kind, models)
            n = len(proj.doc.Objects)
            with self.assertRaises(UserError, msg=(kind, params)) as cm:
                add_and_compute(proj, kind, base, dict(extra, **params))
            self.assertIn(text, str(cm.exception))
            self.assertEqual(len(proj.doc.Objects), n, kind)
        op, state = add_and_compute(proj, "waterline", base_for("waterline", models)[0], {"SampleInterval": 0.5})
        self.assertNotEqual(state, "failed", op.getStatusString())
        with self.assertRaises(UserError):
            proj.update_operation(op, {"SampleInterval": 0.001})
        self.assertAlmostEqual(op.SampleInterval.Value, 0.5)


class TestEmptySurface(unittest.TestCase):
    def test_no_triangle_is_refused_before_opencamlib(self):
        """[T3-17] BLOQUANT : OpenCamLib sur une surface sans triangle (« KDTree::build_node() called with
        tris->size()==0 ») = segmentation fault, FreeCAD fermé ; vu pendant la suite complète sur le scallop d'une
        pièce de 1 mm³. Refus clair avant OpenCamLib (scallop, reprise des angles, modèles de la surface 3D),
        rotatif sans facette sous la fraise : hauteurs inconnues."""
        import numpy as np
        from cam2027.project import pencil, scallop

        with self.assertRaises(UserError):
            scallop.Surface([Part.Shape()], 6.0, 3.0, deflection=0.01)
        with self.assertRaises(UserError):
            pencil.drop_ball([Part.Shape()], [[(0.0, 0.0), (1.0, 0.0)]], 6.0, 0.0)
        s = scallop.Surface([Part.makeBox(10, 10, 5)], 6.0, 3.0, deflection=0.01)
        z = s.drop(np.array([5.0]), np.array([5.0]))
        self.assertAlmostEqual(float(z[0]), 5.0, places=3)


class TestStalledWorker(unittest.TestCase):
    def test_stalled_process_is_stopped_and_reported(self):
        """[T3-3] BLOQUANT : un processus de niveaux de l'ébauche 3D est resté figé 10 min (1 s de processeur)
        pendant ``test_every_strategy_same_toolpath_after_reopening`` ; ``parallel_levels.compute`` l'attendait
        sans limite. ``workers.wait`` arrête un processus encore là bien après les autres : False (calcul refait
        en série) ; tous finis : True ; « Arrêter » : None."""
        import subprocess
        import time
        from cam2027.project import workers

        exe = os.path.join(FreeCAD.getHomePath(), "bin", "python.exe")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        start = lambda code: subprocess.Popen([exe, "-I", "-c", code], creationflags=flags)
        saved = workers.STALL_MIN_S
        workers.STALL_MIN_S = 3.0
        self.addCleanup(setattr, workers, "STALL_MIN_S", saved)
        procs = [start("pass"), start("import time; time.sleep(600)")]
        t0 = time.time()
        self.assertIs(workers.wait(procs), False)
        self.assertLess(time.time() - t0, 30.0)
        self.assertIsNotNone(procs[1].returncode)  # arrêté et récolté
        self.assertIs(workers.wait([start("pass"), start("import time; time.sleep(0.5)")]), True)
        sleeper = start("import time; time.sleep(600)")
        self.assertIsNone(workers.wait([sleeper], stop=lambda: True))
        sleeper.kill()

    @unittest.skipUnless(os.name == "nt", "objet job Windows")
    def test_workers_die_with_freecad(self):
        """[T3-7] MAJEUR : FreeCAD arrêté pendant un calcul laissait ses processus de calcul tourner seuls (7
        orphelins de ``parallel_levels`` figés à 3 Go chacun, 19 Go de mémoire virtuelle). Lancés par
        ``workers.start``, ils s'arrêtent avec le processus parent."""
        import subprocess
        import time

        exe = os.path.join(FreeCAD.getHomePath(), "bin", "python.exe")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        tmp = tempfile.mkdtemp(prefix="cam2027-t3-job-")
        self.addCleanup(shutil.rmtree, tmp, True)
        pid_file = os.path.join(tmp, "child.pid")
        parent = ("import sys, os; sys.path.insert(0, %r)\n"
                  "from cam2027.project import workers\n"
                  "c = workers.start([%r, '-I', '-c', 'import time; time.sleep(600)'])\n"
                  "open(%r, 'w').write(str(c.pid))\n"
                  "os._exit(0)\n") % (root, exe, pid_file)
        subprocess.run([exe, "-I", "-c", parent], timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        child = int(open(pid_file).read())

        def alive(pid):
            out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True).stdout
            return str(pid) in out

        deadline = time.time() + 15
        while alive(child) and time.time() < deadline:
            time.sleep(0.5)
        if alive(child):
            subprocess.run(["taskkill", "/F", "/PID", str(child)], capture_output=True)  # par PID
            self.fail("worker %d survived its parent" % child)


# -- Annuler / Rétablir en rafale -----------------------------------------------------------------------------


class TestUndoRedoBurst(_Robust):
    def check(self, proj):
        """Invariants après chaque étape : chaque opération du registre a son contrôleur d'outil ; le projet se
        relit."""
        reg = proj.registry
        for op in proj.operations():
            rec = reg.get(op.Name)
            if rec is not None:
                self.assertIsNotNone(proj.doc.getObject(rec["tool_controller"]), (op.Label, rec["tool_controller"]))
        Project.from_document(proj.doc)

    def test_two_hundred_actions_with_undo_redo(self):
        """200 actions tirées (graine fixée) : ajouter, modifier, renommer, désactiver, déplacer, dupliquer,
        supprimer, changer l'avance, chacune une étape d'annulation, entrecoupées de rafales d'Annuler /
        Rétablir ; puis tout annuler et tout rétablir : même projet."""
        import random
        from cam2027.project import undo

        rng = random.Random(3)
        lib = starter_library()
        proj = Project.create("T3 undo", lib)
        doc = proj.doc
        doc.UndoMode = 1
        part = doc.addObject("Part::Feature", "Part")
        part.Shape = make_part()
        doc.recompute()
        proj.create_job([part], stock={"kind": "box_margins", "xy": 3.0, "z_top": 1.0, "z_bottom": 0.0})
        doc.clearUndos()
        models = list(proj.job.Model.Group)
        kinds = ("profile", "contour2027", "pocket", "offsetpocket", "drilling", "millface", "helix", "engrave", "adaptive")
        undos = redos = 0
        for step in range(200):
            ops = proj.operations()
            action = rng.choice(["add", "add", "edit", "rename", "active", "move", "dup", "remove", "feed",
                                 "undo", "undo", "redo"])
            if not ops and action not in ("add", "undo", "redo"):
                action = "add"
            if action == "undo":
                for _ in range(rng.randint(1, 6)):
                    if doc.UndoCount:
                        doc.undo()
                        undos += 1
            elif action == "redo":
                for _ in range(rng.randint(1, 6)):
                    if doc.RedoCount:
                        doc.redo()
                        redos += 1
            else:
                op = rng.choice(ops) if ops else None
                with undo.transaction(doc, "T3 %s %d" % (action, step)):
                    try:
                        if action == "add":
                            kind = rng.choice(kinds)
                            tool = tool_for(lib, kind, rng.choice([3.0, 6.0]))
                            asm = lib.assemblies_for_tool(tool.id)[0]
                            params = default_params(kind, tool, tool.presets[0].resolve(tool))
                            base, extra = base_for(kind, models)
                            params.update(extra)
                            proj.add_operation(kind, "Op%d" % step, asm.id, tool.presets[0].id, base=base, params=params)
                        elif action == "edit":
                            proj.update_operation(op, {"StepDown": rng.choice([0.5, 1.0, 2.5]),
                                                       "ClearanceHeight": rng.uniform(25, 40)})
                        elif action == "rename":
                            op.Label = "R%d" % step
                        elif action == "active":
                            proj.set_operation_active(op, not op.Active)
                        elif action == "move":
                            proj.move_operation(op, rng.choice([-1, 1]))
                        elif action == "dup":
                            proj.duplicate_operation(op)
                        elif action == "remove":
                            proj.remove_operation(op)
                        elif action == "feed":
                            proj.set_operation_feeds(op, {"feed_mm_min": rng.choice([300.0, 800.0, None])})
                    except CLEAR:
                        pass
                    except Exception as exc:  # noqa: BLE001
                        self.fail("step %d %s on %s: raw %s: %s" % (step, action, op and op.Label, type(exc).__name__, exc))
            if step % 10 == 9:
                self.attempt("compute at step %d" % step, proj.compute)
            self.check(proj)
        self.assertGreater(undos, 20)
        self.assertGreater(redos, 0)
        while doc.RedoCount:  # dernières actions tirées : des Ctrl+Z ; la référence est le haut de la pile
            doc.redo()
        proj.compute()
        # sans les commentaires : un renommage annulé puis rétabli garde l'ancien nom dans « (Op190) » (T3-6)
        final = (sorted(o.Label for o in proj.operations()), paths_of(proj))
        depth = 0
        while doc.UndoCount:  # pile limitée par FreeCAD (20 étapes par défaut) : jusqu'au plus ancien gardé
            doc.undo()
            depth += 1
            self.check(proj)
        self.assertGreater(depth, 5)
        while doc.RedoCount:
            doc.redo()
            self.check(proj)
        self.assertEqual(sorted(o.Label for o in proj.operations()), final[0])
        proj.compute()
        self.assertEqual(differing(paths_of(proj), final[1]), [])


if __name__ == "__main__":
    unittest.main()
