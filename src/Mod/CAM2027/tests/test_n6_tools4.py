# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, lot B : toutes les fraises de la bibliothèque Vectric Aspire de l'utilisateur (21 géométries, fixture
``fixtures/aspire_tools.json``) et les styles ajoutés (torique, V, conique à bout plat / torique / rond, chanfrein)
dans les parcours 4 axes : décodage des types Vectric, import en lecture seule, même forme de fraise dans le calcul
(OpenCamLib) et dans la simulation / le contrôle (``sim.ToolProfile``), puis matrice parcours × fraises.

Matrice rapide : une fraise par type Vectric et chaque style ajouté. Matrice complète (20 fraises Aspire + styles ;
le traçage diamant, 21e géométrie, ne tourne pas) :
``CAM2027_N6_LONG=1``."""

import json
import math
import os
import tempfile
import unittest

import FreeCAD
import Part

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, "fixtures", "aspire_tools.json")
VTDB = r"C:\ProgramData\Vectric\Aspire\V12.5\ToolDatabase\tools.vtdb"
LONG = os.environ.get("CAM2027_N6_LONG") == "1"
V = FreeCAD.Vector


def aspire_rows():
    with open(FIXTURE, encoding="utf-8") as fp:
        return json.load(fp)["tools"]


def aspire_tools():
    from cam2027.tools.vectric_import import vectric_tool

    return [(r["id"], vectric_tool(r)) for r in aspire_rows() if r["tool_type"] != 9]  # 9 : traçage, non importé


def extra_tools():
    """Styles absents de la base Aspire mais proposés par Fraiz (forme réelle à tenir aussi)."""
    from cam2027.tools.model import ToolDefinition, ToolGeometry as G

    return [
        ("bullnose-6-r1", ToolDefinition("Bull 6 R1", "bullnose", G(diameter=6, corner_radius=1, flute_length=18,
                                                                    overall_length=50))),
        ("vbit-90", ToolDefinition("V 90", "vbit", G(diameter=6, tip_included_angle_deg=90, flute_length=8,
                                                     overall_length=40))),
        ("chamfer-60-tip1", ToolDefinition("Chamfer 60", "chamfer", G(diameter=8, tip_included_angle_deg=60,
                                                                      tip_diameter=1, flute_length=10,
                                                                      overall_length=45))),
        ("taper-flat", ToolDefinition("Taper flat", "taper", G(diameter=1.0, taper_half_angle_deg=5, taper_tip="flat",
                                                               flute_length=20, shank_diameter=6, overall_length=50))),
        ("taper-bull", ToolDefinition("Taper bull", "taper", G(diameter=2.0, corner_radius=0.5, taper_tip="bullnose",
                                                               taper_half_angle_deg=5, flute_length=20,
                                                               shank_diameter=6, overall_length=50))),
        ("taper-ball", ToolDefinition("Taper ball", "taper", G(diameter=1.5, taper_half_angle_deg=4,
                                                               taper_tip="ball", corner_radius=0.75, flute_length=20,
                                                               shank_diameter=6, overall_length=50))),
    ]


class TestVectricDecode(unittest.TestCase):
    """Décodage des 21 géométries de la base Aspire réelle (géométrie seule, fixture)."""

    def test_all_21_decoded(self):
        """21 géométries : 20 fraises (8 droites, 5 boules, 4 coniques à bout rond, 3 gravures) et un traçage
        diamant (type 9, pointe fixe : refusé avec sa raison)."""
        from collections import Counter

        self.assertEqual(len(aspire_rows()), 21)
        tools = aspire_tools()
        self.assertEqual(len(tools), 20)
        self.assertEqual(Counter(t.tool_type for _i, t in tools),
                         Counter({"endmill": 8, "ballend": 5, "taperedball": 4, "engrave": 3}))
        for _i, t in tools:
            g = t.geometry
            self.assertGreater(g.flute_length, 0)
            self.assertGreater(g.overall_length, g.flute_length)

    def test_tapered_ball_nose_values(self):
        """Vectric type 5 : ``diameter`` = haut du cône (6,35), ``included_angle`` = 10,8 (5,4° par côté),
        ``tip_radius`` = rayon de la boule ; le cône atteint la queue au haut de la longueur de coupe."""
        from cam2027.tools.model import tapered_ball_cutter

        row = [r for r in aspire_rows() if r["tool_type"] == 5 and r["diameter"] == 6.35][0]
        from cam2027.tools.vectric_import import vectric_tool

        t = vectric_tool(row)
        g = t.geometry
        self.assertEqual(t.tool_type, "taperedball")
        self.assertAlmostEqual(g.corner_radius, 0.5)
        self.assertAlmostEqual(g.diameter, 1.0)
        self.assertAlmostEqual(g.taper_half_angle_deg, 5.4)
        self.assertAlmostEqual(g.shank_diameter, 6.35)
        ball, top, half = tapered_ball_cutter(g)
        self.assertAlmostEqual(ball, 1.0)
        self.assertAlmostEqual(top, 6.35, places=1)  # longueur arrondie au dixième au-dessus : queue atteinte
        self.assertAlmostEqual(half, 5.4)

    def test_engraving_and_drag(self):
        """Type 4 (gravure) : V à méplat (angle inclus, ``flat_diameter``) ; type 9 (traçage diamant) : refusé."""
        from cam2027.tools.vectric_import import vectric_tool, geometry_of

        rows = aspire_rows()
        eng = [vectric_tool(r) for r in rows if r["tool_type"] == 4]
        self.assertEqual(sorted(t.geometry.tip_included_angle_deg for t in eng), [30.0, 30.0, 60.0])
        for t in eng:
            self.assertEqual(t.tool_type, "engrave")
            self.assertAlmostEqual(t.geometry.tip_diameter, 0.1)
            cone = (t.geometry.diameter - 0.1) / 2.0 / math.tan(math.radians(t.geometry.tip_included_angle_deg / 2))
            self.assertGreaterEqual(t.geometry.flute_length, cone - 1e-9)
        drag = [r for r in rows if r["tool_type"] == 9][0]
        with self.assertRaises(ValueError):
            geometry_of(drag)

    def test_unknown_type_and_inches(self):
        from cam2027.tools.vectric_import import geometry_of

        with self.assertRaises(ValueError):
            geometry_of({"tool_type": 8, "units": 0, "diameter": 6.0})
        kind, g, _n = geometry_of({"tool_type": 1, "units": 1, "diameter": 0.25})
        self.assertEqual(kind, "endmill")
        self.assertAlmostEqual(g["diameter"], 6.35)
        kind, g, _n = geometry_of({"tool_type": 2, "units": 0, "diameter": 6.0, "tip_radius": 1.0})
        self.assertEqual((kind, g["corner_radius"]), ("bullnose", 1.0))


@unittest.skipUnless(os.path.exists(VTDB), "Vectric Aspire tool database not installed")
class TestVectricImport(unittest.TestCase):
    def test_import_read_only_and_idempotent(self):
        """Import de la vraie base : 20 fraises, chacune utilisable (préréglage, assemblage), le traçage diamant
        écarté avec sa raison ; base intacte ; un second import n'ajoute rien."""
        import hashlib

        from cam2027.tools.library import ToolLibrary
        from cam2027.tools.vectric_import import import_vectric_library

        def digest():
            with open(VTDB, "rb") as fp:
                return hashlib.sha256(fp.read()).hexdigest()

        before = digest()
        lib = ToolLibrary("aspire")
        rep = import_vectric_library(VTDB, lib)
        self.assertEqual(len(rep.imported), 20, rep.to_text())
        self.assertEqual([why for _n, why in rep.skipped], ["diamond drag tool (does not spin): not a milling cutter"])
        for t in lib.tools.values():
            self.assertTrue(t.presets and lib.assemblies_for_tool(t.id), t.name)
        rep2 = import_vectric_library(VTDB, lib)
        self.assertEqual(len(rep2.imported), 0)
        self.assertEqual(len(lib.tools), 20)
        self.assertEqual(digest(), before)


class TestSameShapeEverywhere(unittest.TestCase):
    """La simulation et le contrôle 4 axes (``sim.ToolProfile``) ont la forme de la fraise du calcul (OpenCamLib,
    ``rotary.cutter_spec``) : hauteur du bord à chaque distance de l'axe, à 0,005 mm près, aucune approximation."""

    def test_profile_matches_ocl_cutter(self):
        import numpy as np

        from cam2027.project import rotary, sim

        for ident, tool in aspire_tools() + extra_tools():
            spec, radius = rotary.cutter_spec(tool)
            cutter = rotary.cutter_from_spec(spec)
            profile, note = sim.ToolProfile.from_library_tool(tool)
            self.assertIsNone(note, ident)
            self.assertAlmostEqual(profile.radius, radius, places=6, msg=ident)
            self.assertAlmostEqual(float(cutter.getRadius()), radius, places=6, msg=ident)
            ds = np.linspace(0.0, radius * 0.98, 25)
            ocl_h = np.array([rotary._edge_rise(cutter, d) for d in ds.tolist()])
            sim_h = profile.lift(ds)
            err = float(np.max(np.abs(ocl_h - sim_h)))
            self.assertLess(err, 0.005, "%s %s: %s / %s" % (ident, spec, ocl_h.round(3), sim_h.round(3)))


# -- matrice parcours 4 axes x fraises -------------------------------------------------------------------------------

#: pièce test : noyau R9 (X 0..24) et une bosse |Y| <= 3 jusqu'à Z 11 (X 6..18), brut rond R12 de X -30 à X 30 (mandrin loin)
CORE_R, STOCK_R = 9.0, 12.0


def _part():
    core = Part.makeCylinder(CORE_R, 24.0, V(0, 0, 0), V(1, 0, 0))
    bump = Part.makeBox(12.0, 6.0, 11.0, V(6.0, -3.0, 0.0))
    return core.fuse(bump).removeSplitter()


def _project(name, with_part=True):
    from cam2027.project.machine import MachineProfile, RotaryAxis
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
    machine = MachineProfile("n6b", controller="grbl", post_processor="grbl",
                             post_processor_args="--no-show-editor --precision=4", travel_x_mm=400.0,
                             travel_y_mm=400.0, travel_z_mm=130.0, max_feed_xy_mm_min=5000.0,
                             max_feed_z_mm_min=3000.0)
    machine.rotary = RotaryAxis(present=True, about="X", center_offset_mm=(0.0, 0.0), positive_direction="right_hand",
                                min_deg=-100000.0, max_deg=100000.0, max_feed_deg_min=3600.0, chuck_diameter_mm=60.0)
    proj = Project.create(name, starter_library(), machine)
    models = []
    if with_part:
        step = os.path.join(tempfile.mkdtemp(prefix="cam2027-n6b-"), "part.step")
        _part().exportStep(step)
        models = [proj.import_model(step, label="Part").objects[0]]
    proj.create_job(models, stock={"kind": "cylinder_x", "radius": STOCK_R, "length": 60.0, "x_start": -30.0,
                                   "center": (0.0, 0.0)})
    return proj


def _add_tool(proj, tool):
    lib = proj.library
    tool = tool.duplicate() if tool.id in lib.tools else tool
    lib.add_tool(tool)
    lib.ensure_usable(tool.id)
    return lib.assemblies_for_tool(tool.id)[0].id, tool.presets[0].id, tool


def _cut_width(tool):
    """Pas des passes : largeur utile de la fraise à 0,5 mm (bornée) en version longue ; 2 mm en version rapide
    (lignes qui ne se recouvrent pas toujours : de la matière reste, aucune entaille permise)."""
    from cam2027.project import sim

    if not LONG:
        return 2.0

    profile = sim.ToolProfile.from_library_tool(tool)[0]
    return max(0.5, min(2.0, 2.0 * profile.reach(0.5)))


def matrix_tools():
    """Fraises de la matrice : toutes (``CAM2027_N6_LONG=1``) ou une par type Vectric + chaque style ajouté."""
    tools = aspire_tools()
    if not LONG:
        seen, short = set(), []
        for ident, t in tools:
            if t.tool_type not in seen:
                seen.add(t.tool_type)
                short.append((ident, t))
        tools = short
    return tools + extra_tools()


class TestFourAxisMatrix(unittest.TestCase):
    """Chaque fraise dans l'ébauche 4 axes, la finition 4 axes et la finition 3D rotative d'une même pièce : aucune
    exception, contrôle matière 4 axes (forme réelle) sans entaille ni rapide dans la matière, matière enlevée ;
    contour, poche et gravure enroulés : calcul sans exception, rayon de décalage = demi-largeur réelle de la fraise
    à la profondeur (bord OpenCamLib)."""

    def test_surface_paths_every_tool(self):
        import numpy as np

        from cam2027.project import rotary, sim_rotary_play

        for ident, tool in matrix_tools():
            with self.subTest(tool=ident):
                proj = _project("n6b " + ident)
                try:
                    asm, pre, tool = _add_tool(proj, tool)
                    step = _cut_width(tool)
                    rough, _r = rotary.add_operation(proj, "rotary4_rough", "Rough", asm, pre,
                                                     params={"stepover": step, "sample": 1.0, "step_down": 2.0,
                                                             "leave": 0.3})
                    finish, _f = rotary.add_operation(proj, "rotary4_finish", "Finish", asm, pre,
                                                      params={"stepover": step, "sample": 1.0,
                                                              "from_rough": rough.Name})
                    r3d, _3 = rotary.add_operation(proj, "rotary3d", "R3D", asm, pre,
                                                   params={"stepover": step, "sample": 1.0, "step_down": 0.0})
                    for op in (rough, finish, r3d):
                        self.assertTrue(list(op.Gcode), (ident, op.Label))
                    rep = proj.material_check()
                    self.assertEqual(rep["simulated"], [rough.Label, finish.Label, r3d.Label], ident)
                    self.assertEqual(rep["approximations"], [], ident)
                    self.assertEqual(rep["rapid_hits"], 0, ident)
                    self.assertEqual(rep["gouge_cells"], 0, (ident, rep["gouge_max"], rep["gouge_at"]))
                    self.assertGreater(rep["removed_volume"], 0.0, ident)
                    # simulation animée jouée jusqu'au bout : même matière que le contrôle (même forme de fraise)
                    ref = proj.last_rotary
                    player = sim_rotary_play.RotaryPlayer.from_project(proj, resolution=rep["resolution"])
                    player.advance(player.count)
                    self.assertEqual(player.approximations, [], ident)
                    self.assertTrue(np.array_equal(player.stock.r, ref.r), ident)
                finally:
                    proj.close()

    def test_wrapped_paths_every_tool(self):
        import numpy as np

        from cam2027.project import rotary, sim, wrap

        depth = -1.0
        for ident, tool in matrix_tools():
            with self.subTest(tool=ident):
                proj = _project("n6b wrap " + ident, with_part=False)
                try:
                    asm, pre, tool = _add_tool(proj, tool)
                    reach = wrap.engrave_reach(tool, depth)
                    if tool.tool_type in rotary.CONE_TOOLS:  # demi-largeur réelle : bord OpenCamLib à 1 mm
                        cutter = rotary.make_cutter(tool)[0]
                        self.assertAlmostEqual(rotary._edge_rise(cutter, reach * 0.999), -depth, delta=0.02)
                        self.assertAlmostEqual(sim.ToolProfile.from_library_tool(tool)[0].reach(-depth), reach)
                    w = max(8.0, 4.0 * reach + 2.0)
                    drw = proj.doc.addObject("Part::Feature", "Drw")
                    drw.Shape = Part.makePolygon([V(0, 10, 0), V(w, 10, 0), V(w, 10 + w, 0), V(0, 10 + w, 0),
                                                  V(0, 10, 0)])
                    proj.doc.recompute()
                    ops = [rotary.add_operation(proj, kind, kind, asm, pre, base=[(drw, [])],
                                                params={"depth": depth, "step_down": 0.5,
                                                        "stepover": 0.4})[0]
                           for kind in ("wrap_contour", "wrap_pocket")]
                    ops.append(proj.add_wrapped_engraving("engrave", asm, pre, [(drw, [])], depth, 0.5)[0])
                    for op in ops:
                        self.assertTrue(list(op.Gcode), (ident, op.Label))
                    # aucune entaille du dessin : axe à la demi-largeur réelle du bord, du bon côté
                    for op, want_inside in zip(ops[:2], (False, True)):
                        _l, moves = rotary.generate(proj, op)
                        inside, dist = wrap_clearance(moves, (0.0, 10.0, w, 10.0 + w), STOCK_R, depth)
                        self.assertTrue(len(dist), (ident, op.Label))
                        self.assertTrue((inside == want_inside).all(), (ident, op.Label))
                        self.assertGreaterEqual(float(dist.min()), reach - 0.02, (ident, op.Label))
                        if not want_inside:  # contour : la fraise touche le trait (rayon effectif exact)
                            self.assertAlmostEqual(float(dist.min()), reach, delta=0.05, msg=(ident, op.Label))
                    rep = proj.material_check()
                    self.assertEqual(rep["approximations"], [], ident)
                    self.assertEqual(rep["rapid_hits"], 0, ident)
                    self.assertGreater(rep["removed_volume"], 0.0, ident)
                    self.assertTrue(np.isfinite(rep["removed_volume"]))
                finally:
                    proj.close()


def _qt_app():
    from tests.test_nuit5_c4 import _app

    return _app()


@unittest.skipUnless(os.path.exists(VTDB), "Vectric Aspire tool database not installed")
class TestVectricImportMenu(unittest.TestCase):
    def test_library_menu_imports_aspire_tools(self):
        """Bibliothèque d'outils > Bibliothèque... > « Importer les fraises Aspire / VCarve... » : fichier choisi,
        20 fraises ajoutées à la bibliothèque (temporaire, jamais enregistrée), rapport affiché."""
        if _qt_app() is None:
            self.skipTest("Qt offscreen unavailable")
        from unittest import mock

        from cam2027.gui import panels, state
        from cam2027.i18n import tr
        from cam2027.tools.library import starter_library

        saved = state._library
        self.addCleanup(state.set_library, saved)
        lib = starter_library()
        state.set_library(lib)
        before = len(lib.tools)
        p = panels.ToolLibraryPanel()
        self.addCleanup(p.deleteLater)
        labels = [a.text() for m in p.menus.values() for a in m.actions()]
        self.assertIn(tr("Import Aspire / VCarve tools..."), labels)
        shown = []
        with mock.patch.object(panels.QtWidgets.QFileDialog, "getOpenFileName", return_value=(VTDB, "")), \
                mock.patch.object(panels, "exec_dialog", side_effect=lambda box: shown.append(box.text())):
            p.import_vectric()
        self.assertEqual(len(p.lib.tools) - before, 20)
        self.assertEqual(len(shown), 1)
        self.assertIn("20", shown[0])


class TestReviewFixes(unittest.TestCase):
    """Relecture indépendante du lot B (sous-agent Claude), chaque point reproduit avant correction."""

    def test_taper_without_shank_keeps_its_cone(self):
        """Fraise conique sans diamètre de queue saisi (queue = diamètre du bout par défaut) : le cône restait
        coupé au diamètre du bout (cylindre de 3 mm au lieu de 4,75 mm à 10 mm) : entaille de 0,87 mm sur une paroi."""
        from cam2027.project import rotary, sim
        from cam2027.tools.model import ToolDefinition, ToolGeometry as G

        for kind, extra in (("taper", {"taper_tip": "flat"}), ("taperedball", {})):
            g = G(diameter=3.0, taper_half_angle_deg=5.0, flute_length=20.0, overall_length=50.0, **extra)
            tool = ToolDefinition("T", kind, g)
            spec, radius = rotary.cutter_spec(tool)
            self.assertGreater(radius, 1.5 + 20.0 * math.tan(math.radians(5.0)) - 0.2, (kind, spec))
            profile = sim.ToolProfile.from_library_tool(tool)[0]
            self.assertAlmostEqual(profile.radius, radius, places=6)
            if kind == "taper":
                self.assertAlmostEqual(profile.reach(10.0), 1.5 + 10.0 * math.tan(math.radians(5.0)), places=4)

    def test_vectric_drag_tool_not_imported_and_radiused_without_radius(self):
        """Traçage diamant (type 9) : ne tourne pas, aucune opération de fraisage ne doit le proposer (écarté de
        l'import, raison dans le rapport) ; « torique » sans rayon (type 2, rayon 0) : fraise plate."""
        from cam2027.tools.vectric_import import geometry_of

        with self.assertRaises(ValueError):
            geometry_of({"tool_type": 9, "units": 0, "diameter": 3.0, "included_angle": 90.0})
        kind, g, _n = geometry_of({"tool_type": 2, "units": 0, "diameter": 6.0, "tip_radius": 0.0})
        self.assertEqual(kind, "endmill")


def wrap_clearance(moves, rect, radius, depth):
    """Positions de coupe d'un parcours enroulé à la profondeur finale ``depth`` (mouvements déroulés
    ``(kind, x, y, z)``) contre le rectangle dessiné ``rect`` = ``(x0, y0, x1, y1)``, mesurées dans le plan réel au
    rayon de coupe (Y déroulé x (rayon + z) / rayon, comme ``contour_moves``) : ``(dedans, distance au bord)``
    (tableaux numpy). Un parcours sans entaille du dessin a son axe à au moins la demi-largeur réelle de la fraise à
    cette profondeur du bord, du côté voulu."""
    import numpy as np

    x0, y0, x1, y1 = rect
    k = (radius + depth) / radius
    pts = np.array([(m[1], m[2] * k) for m in moves if m[0] == "cut" and abs(m[3] - depth) < 1e-6])
    if not len(pts):
        return np.zeros(0, bool), np.zeros(0)
    X, Y = pts[:, 0], pts[:, 1]
    a, b = y0 * k, y1 * k
    inside = (X > x0) & (X < x1) & (Y > a) & (Y < b)
    dx = np.maximum(np.maximum(x0 - X, X - x1), 0.0)
    dy = np.maximum(np.maximum(a - Y, Y - b), 0.0)
    outside_d = np.hypot(dx, dy)
    inside_d = np.minimum.reduce([X - x0, x1 - X, Y - a, b - Y])
    return inside, np.where(inside, inside_d, outside_d)


def _mini_vtdb(path, rows):
    """Petite base Vectric de test (tables et colonnes lues par l'import) ; ``rows`` : dicts de ``tool_geometry``."""
    import sqlite3

    con = sqlite3.connect(path)
    con.execute("CREATE TABLE tool_geometry (id TEXT, name_format TEXT, tool_type INTEGER, units INTEGER, "
                "diameter REAL, included_angle REAL, flat_diameter REAL, num_flutes INTEGER, flute_length REAL, "
                "tip_radius REAL)")
    con.execute("CREATE TABLE tool_tree_entry (id TEXT, parent_group_id TEXT, sibling_order INTEGER, "
                "tool_geometry_id TEXT, name TEXT)")
    for i, r in enumerate(rows):
        r = dict({"id": "g%d" % i, "name_format": "{Tool Type}", "units": 0}, **r)
        cols = sorted(r)
        con.execute("INSERT INTO tool_geometry (%s) VALUES (%s)" % (",".join(cols), ",".join("?" * len(cols))),
                    [r[c] for c in cols])
    con.commit()
    con.close()


def _v90_contact(R, z):
    """Angle (rad) entre l'axe d'une V 90° pointue (pointe au rayon ``R + z``) et le point où elle sort de la
    surface du cylindre ``R`` : R sin d = R cos d - (R + z), par dichotomie (indépendant de ``sim``)."""
    a, b = 0.0, 0.5
    for _ in range(80):
        m = (a + b) / 2.0
        if R * math.sin(m) < R * math.cos(m) - (R + z):
            a = m
        else:
            b = m
    return a


def _rect_drawing(proj, x0, y0, x1, y1):
    drw = proj.doc.addObject("Part::Feature", "Drw")
    drw.Shape = Part.makePolygon([V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0), V(x0, y0, 0)])
    proj.doc.recompute()
    return drw


class TestAstraReviewB(unittest.TestCase):
    """Relecture croisée Mammouth gpt-6-astra du lot B : chaque point reproduit par un test."""

    def test_1_read_only_uri_with_special_characters(self):
        """Chemin avec « # », « % », « ; » : la base choisie est lue (aucun autre fichier créé à côté) et la
        connexion refuse toute écriture."""
        import sqlite3

        from cam2027.tools.vectric_import import read_vtdb, connect_ro

        for folder in ("Tools #1", "100% bois", "a;b c"):
            base = tempfile.mkdtemp(prefix="n6b-uri-")
            root = os.path.join(base, folder)
            os.makedirs(root)
            path = os.path.join(root, "tools.vtdb")
            _mini_vtdb(path, [{"tool_type": 1, "diameter": 6.0}])
            rows = read_vtdb(path)
            self.assertEqual([r["diameter"] for r in rows], [6.0], folder)
            self.assertEqual(sorted(os.listdir(root)), ["tools.vtdb"], folder)
            self.assertEqual(sorted(os.listdir(base)), [folder], folder)  # rien créé à côté
            con = connect_ro(path)
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    con.execute("INSERT INTO tool_geometry (id, tool_type) VALUES ('x', 1)")
            finally:
                con.close()

    def test_5_null_tool_type_row_skipped(self):
        """Ligne ``tool_type`` NULL : ignorée avec un diagnostic, les autres fraises sont importées."""
        from cam2027.tools.library import ToolLibrary
        from cam2027.tools.vectric_import import import_vectric_library

        path = os.path.join(tempfile.mkdtemp(prefix="n6b-null-"), "tools.vtdb")
        _mini_vtdb(path, [{"tool_type": None, "diameter": 6.0}, {"tool_type": 0, "diameter": 3.0}])
        lib = ToolLibrary("t")
        rep = import_vectric_library(path, lib)
        self.assertEqual(len(rep.imported), 1)
        self.assertEqual(len(rep.skipped), 1)
        self.assertIn("type", rep.skipped[0][1])

    def test_4_estimated_lengths_flagged(self):
        """Longueur de coupe absente de la base : valeurs déduites marquées (étiquette, description), signalées
        dans le rapport d'import ; un parcours 4 axes avec cette fraise avertit que le dégagement de la queue et
        du porte-outil repose sur des longueurs non vérifiées."""
        from cam2027.project import rotary
        from cam2027.tools.library import ToolLibrary
        from cam2027.tools.vectric_import import import_vectric_library, vectric_tool, ESTIMATED_TAG

        path = os.path.join(tempfile.mkdtemp(prefix="n6b-len-"), "tools.vtdb")
        _mini_vtdb(path, [{"tool_type": 1, "diameter": 24.0},
                          {"tool_type": 1, "diameter": 6.0, "flute_length": 20.0}])
        lib = ToolLibrary("t")
        rep = import_vectric_library(path, lib)
        est = [t for t in lib.tools.values() if ESTIMATED_TAG in t.tags]
        self.assertEqual([t.geometry.diameter for t in est], [24.0])
        self.assertTrue(est[0].description)
        self.assertEqual(len([w for w in rep.warnings if "estimated" in w]), 1, rep.warnings)
        tool = vectric_tool({"tool_type": 0, "units": 0, "diameter": 3.0})
        proj = _project("n6b estimated")
        try:
            asm, pre, tool = _add_tool(proj, tool)
            _op, rec = rotary.add_operation(proj, "rotary4_rough", "R", asm, pre,
                                            params={"stepover": 2.0, "sample": 1.5, "step_down": 2.0})
            self.assertTrue(any("estimated" in w for w in rec["warnings"]), rec["warnings"])
        finally:
            proj.close()

    def test_2_shallow_wrapped_ball_reaches_the_line(self):
        """Boule Ø6 en contour enroulé à 0,1 mm : la fraise doit toucher le trait (demi-largeur réelle
        sqrt(2 x 3 x 0,1 - 0,1²) = 0,768 mm), pas rester à 3 mm (2,23 mm de matière laissée) ; torique R2 de
        même (1 + sqrt(2 x 2 x 0,1 - 0,1²))."""
        from cam2027.project import rotary
        from cam2027.tools.model import ToolDefinition, ToolGeometry as G

        depth = -0.1
        proj = _project("n6b shallow ball", with_part=False)
        try:
            drw = _rect_drawing(proj, 0.0, 10.0, 20.0, 30.0)
            for kind, geo, want in (("ballend", dict(diameter=6.0), math.sqrt(2 * 3.0 * 0.1 - 0.01)),
                                    ("bullnose", dict(diameter=6.0, corner_radius=2.0),
                                     1.0 + math.sqrt(2 * 2.0 * 0.1 - 0.01))):
                asm, pre, _t = _add_tool(proj, ToolDefinition(kind, kind, G(flute_length=18, overall_length=50,
                                                                            **geo)))
                op, _r = rotary.add_operation(proj, "wrap_contour", kind, asm, pre, base=[(drw, [])],
                                              params={"depth": depth, "step_down": 0.5})
                _l, moves = rotary.generate(proj, op)
                inside, dist = wrap_clearance(moves, (0.0, 10.0, 20.0, 30.0), STOCK_R, depth)
                self.assertFalse(inside.any(), kind)
                self.assertAlmostEqual(float(dist.min()), want, delta=0.02, msg=kind)
        finally:
            proj.close()

    def test_3_cone_contact_on_the_cylinder_side_safe(self):
        """V 90° pointue, brut R12, contour extérieur enroulé à 1 mm : contact fraise / cylindre calculé à part
        (R sin d = R cos d - 11). Le long d'un bord à angle constant, le décalage plan (1 mm au rayon 11) laisse
        0,128 mm à la surface (relecture : exact) ; jamais d'entaille. Le long d'un bord à X constant, le
        décalage plan est le contact exact (pas de courbure le long de l'axe). Correction exacte non faite (il
        faudrait un décalage différent selon la direction du bord) : côté sûr gardé, documenté."""
        import numpy as np

        from cam2027.project import rotary
        from cam2027.tools.model import ToolDefinition, ToolGeometry as G

        R, depth = STOCK_R, -1.0
        proj = _project("n6b cone contact", with_part=False)
        try:
            v = ToolDefinition("V90", "vbit", G(diameter=6.0, tip_included_angle_deg=90.0, flute_length=4.0,
                                                overall_length=40.0))
            asm, pre, v = _add_tool(proj, v)
            drw = _rect_drawing(proj, 0.0, 10.0, 20.0, 30.0)
            op, _r = rotary.add_operation(proj, "wrap_contour", "V", asm, pre, base=[(drw, [])],
                                          params={"depth": depth, "step_down": 1.0})
            _l, moves = rotary.generate(proj, op)
            # segments de coupe à la profondeur finale : (x, y) milieu et direction
            segs = [((p[1] + m[1]) / 2.0, (p[2] + m[2]) / 2.0, m[1] - p[1], m[2] - p[2])
                    for p, m in zip(moves, moves[1:]) if m[0] == "cut" and abs(m[3] - depth) < 1e-6
                    and abs(p[3] - depth) < 1e-6]
            segs = np.array(segs)
            delta = _v90_contact(R, depth)
            # bord à angle constant y = 10 (unités déroulées au rayon R) : segments le long de X sous le dessin
            low = segs[(np.abs(segs[:, 3]) < 1e-6) & (np.abs(segs[:, 2]) > 1.0) & (segs[:, 1] < 10.0)]
            self.assertTrue(len(low))
            gap = (10.0 - low[:, 1]) / R - delta  # angle de matière laissée entre le trait et le bord de la V
            self.assertGreaterEqual(float(gap.min()) * R, -1e-3)  # aucune entaille
            self.assertAlmostEqual(float(gap.min()) * R, 0.128, delta=0.01)
            # bord à X constant x = 20 : contact exact (V 90° : 1 mm de demi-largeur à 1 mm de profondeur)
            side = segs[(np.abs(segs[:, 2]) < 1e-6) & (np.abs(segs[:, 3]) > 1.0) & (segs[:, 0] > 20.0)]
            self.assertTrue(len(side))
            self.assertAlmostEqual(float((side[:, 0] - 20.0).min()), 1.0, delta=0.01)
        finally:
            proj.close()
