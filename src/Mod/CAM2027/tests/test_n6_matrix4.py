# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, lot A : matrice des parcours 4 axes x fraises x pièces.

Chaque cas : calcul sans exception non gérée (un refus est une ``UserError`` traduite en français), mots A présents,
finis et continus, aucun NaN dans le G-code, simulation et contrôle matière 4 axes sans exception, alertes cohérentes
(longueur de coupe, brut trop court). Version rapide dans la suite normale ; matrice complète (toutes les fraises,
la figurine de l'utilisateur) avec ``CAM2027_N6_LONG=1`` (nuit)."""

import json
import math
import os
import re
import tempfile
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector
LONG = os.environ.get("CAM2027_N6_LONG") == "1"
TRACE = os.environ.get("CAM2027_N6_TRACE")
NOTES = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Claude-Data", "claude_pzs8sxrjxfjjc", "side-session-notes",
                     "local_1b6a2a22-0ca4-416f-bece-1ed370ba0168")
FIGURINE = os.environ.get("CAM2027_FIGURINE", os.path.join(NOTES, "figurine.stl"))
R = 25.0
A_RE = re.compile(r"\bA(-?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?)")
AXIS_RE = re.compile(r"(?i)([XYZABCIJKRF])([-+]?(?:nan|inf|\d*\.?\d+(?:e[-+]?\d+)?|\d+\.)?)")

#: fraises ajoutées à la bibliothèque de démarrage : (nom, type, géométrie)
TOOLS = [
    ("N6 ball 6", "ballend", dict(diameter=6, shank_diameter=6, overall_length=50, flute_length=15)),
    ("N6 flat 6", "endmill", dict(diameter=6, shank_diameter=6, overall_length=50, flute_length=18)),
    ("N6 bull 6 r1", "bullnose", dict(diameter=6, shank_diameter=6, overall_length=50, flute_length=18,
                                      corner_radius=1.0)),
    ("N6 V 60", "vbit", dict(diameter=12.7, shank_diameter=6.35, overall_length=50, flute_length=11,
                             tip_included_angle_deg=60, tip_diameter=0.1)),
    ("N6 V 90", "vbit", dict(diameter=6.35, shank_diameter=6.35, overall_length=50, flute_length=6,
                             tip_included_angle_deg=90, tip_diameter=0.0)),
    ("N6 engrave 30", "engrave", dict(diameter=3.175, shank_diameter=3.175, overall_length=38, flute_length=8,
                                      tip_included_angle_deg=30, tip_diameter=0.2)),
    ("N6 tapered ball r0.5", "taperedball", dict(diameter=1.0, shank_diameter=3.175, overall_length=38,
                                                 flute_length=15, corner_radius=0.5, taper_half_angle_deg=5.4)),
    ("N6 tapered ball r0.25", "taperedball", dict(diameter=0.5, shank_diameter=3.175, overall_length=38,
                                                  flute_length=12, corner_radius=0.25, taper_half_angle_deg=3.0)),
    ("N6 ball 1", "ballend", dict(diameter=1.0, shank_diameter=3.175, overall_length=38, flute_length=4)),
    ("N6 ball 0.5", "ballend", dict(diameter=0.5, shank_diameter=3.175, overall_length=38, flute_length=2)),
    ("N6 flat 1", "endmill", dict(diameter=1.0, shank_diameter=3.175, overall_length=38, flute_length=4)),
    # trop courte : longueur de coupe 3 mm pour une pièce qui demande ~7 mm de profondeur
    ("N6 short ball 6", "ballend", dict(diameter=6, shank_diameter=6, overall_length=50, flute_length=3)),
]

ROUGH = ("endmill", "ballend", "bullnose")
FINISH = ("ballend", "vbit", "engrave", "taperedball")
WRAP = ("endmill", "ballend", "bullnose")


def _library():
    from cam2027.tools.library import starter_library
    from cam2027.tools.model import CuttingPreset, ToolAssembly, ToolDefinition

    lib = starter_library()
    holder = next(iter(lib.holders.values()))
    number = 100
    for name, ttype, geom in TOOLS:
        tool = lib.add_tool(ToolDefinition(name, ttype, dict(geom), flute_count=2))
        tool.add_preset(CuttingPreset("N6", usage="general", material="wood", spindle_rpm=18000, feed_mm_min=1200,
                                      plunge_feed_mm_min=400, axial_engagement_mm=1.0, radial_engagement_mm=1.0))
        lib.add_assembly(ToolAssembly("T%d %s" % (number, name), tool.id, holder.id, stickout=geom["overall_length"] * 0.7,
                                      output={"tool_number": number, "manual_tool_change": True}))
        number += 1
    return lib


def _machine():
    from cam2027.project.machine import MachineProfile, RotaryAxis

    m = MachineProfile("n6", controller="grbl", post_processor="grbl",
                       post_processor_args="--no-show-editor --precision=4", travel_x_mm=400.0, travel_y_mm=400.0,
                       travel_z_mm=130.0, max_feed_xy_mm_min=5000.0, max_feed_z_mm_min=3000.0)
    m.rotary = RotaryAxis(present=True, about="X", center_offset_mm=(0.0, 0.0), positive_direction="right_hand",
                          min_deg=-100000.0, max_deg=100000.0, max_feed_deg_min=3600.0, chuck_diameter_mm=80.0)
    return m


def _twisted():
    """Pièce tordue et excentrée : barre 40 x 16 x 12 décalée de 4 mm en Y, tournée de 25° autour de X, sur un noyau
    R6 (X 0..40)."""
    bar = Part.makeBox(40.0, 16.0, 12.0, V(0.0, -4.0, -6.0))
    bar.rotate(V(0, 0, 0), V(1, 0, 0), 25.0)
    return Part.makeCylinder(6.0, 40.0, V(0, 0, 0), V(1, 0, 0)).fuse(bar).removeSplitter()


def _cylinder():
    """Cylindre R18 avec une gorge (X 0..40) : enlèvement uniforme puis une marche."""
    body = Part.makeCylinder(18.0, 40.0, V(0, 0, 0), V(1, 0, 0))
    return body.cut(Part.makeCylinder(30.0, 8.0, V(16.0, 0, 0), V(1, 0, 0)).cut(
        Part.makeCylinder(12.0, 8.0, V(16.0, 0, 0), V(1, 0, 0))))


def _figurine_matrix(path, length):
    """Figurine debout dans le fichier : couchée le long de X, réduite pour tenir dans le brut R25, centrée sur
    l'axe, de X ``-length / 2`` à ``length / 2``."""
    import Mesh

    bb = Mesh.Mesh(path).BoundBox
    s = min(length / bb.ZLength, 2.0 * (R - 2.0) / math.hypot(bb.XLength, bb.YLength))
    cx, cy, cz = bb.Center.x, bb.Center.y, bb.Center.z
    # (x, y, z) -> (s (z - cz), s (y - cy), -s (x - cx))
    return FreeCAD.Matrix(0, 0, s, -s * cz, 0, s, 0, -s * cy, -s, 0, 0, s * cx, 0, 0, 0, 1)


def _project(name, part="twisted", stock_len=60.0, x_start=-10.0):
    from cam2027.project.project import Project

    FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
    lib = _library()
    proj = Project.create(name, lib, _machine())
    tmp = tempfile.mkdtemp(prefix="cam2027-n6a-")
    if part == "figurine":
        obj = proj.import_model(FIGURINE, label="Figurine", matrix=_figurine_matrix(FIGURINE, 70.0)).objects[0]
        stock = {"kind": "cylinder_x", "radius": R, "length": 100.0, "x_start": -50.0, "center": (0.0, 0.0)}
    else:
        step = os.path.join(tmp, part + ".step")
        (_twisted() if part == "twisted" else _cylinder()).exportStep(step)
        obj = proj.import_model(step, label=part).objects[0]
        stock = {"kind": "cylinder_x", "radius": R, "length": stock_len, "x_start": x_start, "center": (0.0, 0.0)}
    proj.create_job([obj], stock=stock)
    return proj


def _drawing(proj, name, shape):
    obj = proj.doc.addObject("Part::Feature", name)
    obj.Shape = shape
    proj.doc.recompute()
    return obj


def _fr_catalog():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cam2027", "i18n", "fr.json")
    with open(path, "r", encoding="utf-8") as fp:
        return json.load(fp)


class _Matrix(unittest.TestCase):
    """Calcul, G-code et contrôle d'un cas ; ``self.cases`` : (cas, résultat) pour le bilan."""

    resolution = 1.0

    @classmethod
    def setUpClass(cls):
        cls.fr = _fr_catalog()

    def tool(self, proj, name):
        t = [t for t in proj.library.tools.values() if t.name == name][0]
        return t, proj.library.assemblies_for_tool(t.id)[0].id, t.presets[0].id

    def refused(self, exc, case):
        """Refus : ``UserError`` dont le gabarit est traduit en français (pas une exception brute)."""
        from cam2027.i18n import UserError

        self.assertIsInstance(exc, UserError, "%s: %s: %s" % (case, type(exc).__name__, exc))
        self.assertIn(exc.template, self.fr, "%s: message not translated: %s" % (case, exc.template))

    def a_words(self, text, case):
        """Mots A du G-code : présents, finis, continus (pas plus d'un tour par mouvement d'avance)."""
        self.assertIsNone(re.search(r"(?i)\b(nan|inf)\b", text), "%s: NaN / inf in the G-code" % case)
        prev, jumps, count = None, 0, 0
        for line in text.splitlines():
            line = line.split("(")[0].split(";")[0]
            for w in AXIS_RE.finditer(line):  # chaque mot d'axe : un nombre fini (« Xnan » passait)
                self.assertTrue(w.group(2) and math.isfinite(float(w.group(2))), "%s: bad word %s" % (case, w.group()))
            m = A_RE.search(line)
            if not m:
                continue
            a = float(m.group(1))
            self.assertTrue(math.isfinite(a), case)
            count += 1
            if prev is not None and re.match(r"\s*G0?1\b", line) and abs(a - prev) > 360.0 + 1e-6:
                jumps += 1
            prev = a
        self.assertGreater(count, 0, "%s: no A word" % case)
        self.assertEqual(jumps, 0, "%s: feed move of more than one turn of A" % case)
        return count

    def run_case(self, proj, kind, tool_name, params=None, base=None, check=True, expect_warning=None):
        """Un cas ; retourne ``(op ou None, record ou exception)``. L'opération est retirée à la fin."""
        from cam2027.project import rotary

        case = "%s / %s / %s" % (kind, tool_name, params)
        if TRACE:  # nuit : dernier cas commencé, si le processus s'arrête
            with open(TRACE, "a", encoding="utf-8") as fp:
                fp.write("%s %s\n" % (proj.doc.Name, case))
        tool, asm, pre = self.tool(proj, tool_name)
        try:
            op, rec = rotary.add_operation(proj, kind, "N6", asm, pre, base=base, params=params)
        except Exception as exc:  # noqa: BLE001 - toute exception est examinée
            self.refused(exc, case)
            return None, exc
        try:
            self.assertNotEqual(proj.operation_state(op), "failed", case)
            self.a_words("\n".join(op.Gcode), case)
            if expect_warning:
                self.assertTrue(any(expect_warning in str(w) for w in rec.get("warnings", [])),
                                "%s: expected warning %r in %s" % (case, expect_warning, rec.get("warnings")))
            if check:
                text, analysis, _issues = proj.preview_gcode()
                self.a_words(text, case + " (program)")
                self.assertEqual(analysis.get("g93_missing_f", 0), 0, case)
                rep = proj.material_check(resolution=self.resolution)
                self.assertTrue(rep["rotary"], case)
                self.assertIn(op.Label, rep["simulated"], case)
                for key in ("gouge_max", "removed_volume"):
                    v = rep.get(key)
                    self.assertTrue(v is None or math.isfinite(v), "%s: %s = %r" % (case, key, v))
            return op, rec
        finally:
            proj.remove_operation(op)


class TestMatrixQuick(_Matrix):
    """Version rapide : un cas par parcours et les cas limites, sur la pièce tordue (brut R25 x 60)."""

    @classmethod
    def setUpClass(cls):
        super(TestMatrixQuick, cls).setUpClass()
        cls.proj = _project("N6 quick")

    @classmethod
    def tearDownClass(cls):
        cls.proj.close()

    def test_rough_flat(self):
        self.run_case(self.proj, "rotary4_rough", "N6 flat 6", {"stepover": 3.0, "sample": 1.0, "step_down": 4.0})

    def test_finish_tapered_ball(self):
        self.run_case(self.proj, "rotary4_finish", "N6 tapered ball r0.5", {"stepover": 2.0, "sample": 1.0})

    def test_rotary3d_vbit(self):
        self.run_case(self.proj, "rotary3d", "N6 V 60", {"stepover": 2.0, "sample": 1.0})

    def test_rotary3d_small_ball_big_step(self):
        """Petite boule (Ø0,5) et gros pas : aucune exception."""
        self.run_case(self.proj, "rotary3d", "N6 ball 0.5", {"stepover": 4.0, "sample": 2.0}, check=False)

    def test_tool_too_short_warned(self):
        """Longueur de coupe 3 mm, la pièce en demande plus : alerte (pas d'exception)."""
        self.run_case(self.proj, "rotary3d", "N6 short ball 6", {"stepover": 3.0, "sample": 1.0}, check=False,
                      expect_warning="cutting length")

    def test_wrap_contour_full_turn(self):
        """Contour enroulé sur tout le tour (0 à 360°) : A continu, raccord sans saut."""
        circ = 2.0 * math.pi * R
        rect = Part.makePolygon([V(5, 0, 0), V(35, 0, 0), V(35, circ, 0), V(5, circ, 0), V(5, 0, 0)])
        dr = _drawing(self.proj, "N6Full", rect)
        try:
            self.run_case(self.proj, "wrap_contour", "N6 flat 6", {"depth": -1.0, "step_down": 1.0},
                          base=[(dr, [])], check=False)
        finally:
            self.proj.doc.removeObject(dr.Name)

    def test_stock_too_short(self):
        """Brut plus court que la pièce (X 10..30, pièce 0..40) : refus clair ou parcours, jamais d'exception brute."""
        proj = _project("N6 short stock", stock_len=20.0, x_start=10.0)
        self.addCleanup(proj.close)
        for kind, name in (("rotary4_rough", "N6 flat 6"), ("rotary3d", "N6 ball 6")):
            self.run_case(proj, kind, name, {"stepover": 3.0, "sample": 1.0, "step_down": 4.0}
                          if kind == "rotary4_rough" else {"stepover": 3.0, "sample": 1.0})


@unittest.skipUnless(LONG, "full 4-axis matrix: set CAM2027_N6_LONG=1")
class TestMatrixLong(_Matrix):
    """Matrice complète : chaque parcours avec chaque fraise compatible, sur le cylindre à gorge, la pièce tordue et la
    figurine de l'utilisateur (si présente)."""

    resolution = 0.5

    def _all(self, part):
        from cam2027.project import rotary

        proj = _project("N6 long " + part, part=part)
        self.addCleanup(proj.close)
        circ = 2.0 * math.pi * R
        dr = _drawing(proj, "N6Rect", Part.makePolygon([V(5, 10, 0), V(30, 10, 0), V(30, circ - 10, 0),
                                                         V(5, circ - 10, 0), V(5, 10, 0)]))
        step = 3.0 if part == "figurine" else 1.5
        for name, ttype, _g in TOOLS:
            for kind in ("rotary4_rough", "rotary4_finish", "rotary3d", "wrap_contour", "wrap_pocket"):
                ok = {"rotary4_rough": ROUGH, "rotary4_finish": FINISH, "wrap_contour": WRAP,
                      "wrap_pocket": WRAP}.get(kind)
                if ok is not None and ttype not in ok:
                    continue
                if kind == "rotary3d" and ttype not in rotary.WRAP_TOOLS + rotary.CONE_TOOLS:
                    continue
                if kind.startswith("wrap"):
                    params, base = {"depth": -1.0, "step_down": 0.5}, [(dr, [])]
                else:
                    params, base = {"stepover": step, "sample": 1.0}, None
                    if kind == "rotary4_rough":
                        params["step_down"] = 3.0
                with self.subTest(part=part, kind=kind, tool=name):
                    # ébauche : passes de 3 mm = la longueur de coupe, pas d'alerte attendue
                    warn = "cutting length" if name == "N6 short ball 6" and kind in ("rotary4_finish",
                                                                                      "rotary3d") else None
                    self.run_case(proj, kind, name, params, base=base, expect_warning=warn)

    def test_cylinder(self):
        self._all("cylinder")

    def test_twisted(self):
        self._all("twisted")

    @unittest.skipUnless(os.path.isfile(FIGURINE), "user's figurine not found")
    def test_figurine(self):
        self._all("figurine")


if __name__ == "__main__":
    unittest.main()
