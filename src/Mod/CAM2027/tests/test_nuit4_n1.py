# SPDX-License-Identifier: LGPL-2.1-or-later
"""[N1] Parcours sûrs (nuit 4) : rien ne doit entailler une pièce.

- Contour FreeCAD (``profile``) sans sélection sur une pièce de plusieurs corps : FreeCAD contournait chaque
  solide seul, de la profondeur de départ à la profondeur finale, et le contour de la plaque posée sur le socle
  descendait à travers le socle (chauffage Vz330 : fraise à 10,9 mm dans le socle, 30,8 mm d'entaille au
  contrôle matière, en 0.1.6 aussi). ``operations.patch_profile_models`` réunit les enveloppes des solides.
- Valeurs limites (T3-14, T3-15) : rayon de départ de l'hélice hors du brut refusé ; résolution de l'ébauche sur
  brut et recouvrement de la finition des plats plafonnés ou refusés avec un message clair.
"""

import contextlib
import os
import unittest

import FreeCAD
import Part

from cam2027.gui.commands import default_params
from cam2027.project import operations as opsmod
from cam2027.project.project import Project
from cam2027.tools.library import starter_library
from tests.test_nuit3_t1 import _centres_inside, _stacked

V = FreeCAD.Vector


def close_all():
    for name in list(FreeCAD.listDocuments()):
        FreeCAD.closeDocument(name)


@contextlib.contextmanager
def original_profile():
    """Le contour FreeCAD tel qu'il est livré (``_processEachModel`` d'origine) le temps du bloc."""
    opsmod.strategy_module("profile")
    import Path.Op.Profile as P

    patched = P.ObjectProfile._processEachModel
    original = getattr(patched, "cam2027_original", None)
    if original is None:
        raise unittest.SkipTest("Profile._processEachModel is not the FreeCAD 1.1.4 code: patch not installed")
    def shipped(self, obj):
        return original(self, obj)

    shipped.cam2027_patched = True  # le recalcul (``install_patches``) ne repose pas le correctif
    P.ObjectProfile._processEachModel = shipped
    try:
        yield
    finally:
        P.ObjectProfile._processEachModel = patched


def add_profile(proj, bodies, kind="profile"):
    """Contour de toute la pièce (sans sélection), fraise plate 6 mm, comme « Ajouter une opération »."""
    lib = proj.library
    tool = lib.search("6 mm flat end mill")[0]
    asm = lib.assemblies_for_tool(tool.id)[0]
    preset = tool.presets[0]
    op, _rec = proj.add_operation(kind, "C", asm.id, preset.id, base=[(m, []) for m in proj.job.Model.Group],
                                  params=default_params(kind, tool, preset.resolve(tool)))
    results = {r["name"]: r for r in proj.compute()}
    return op, results["C"], [s for b in bodies for s in b.Shape.Solids]


class TestStackedBodiesProfile(unittest.TestCase):
    """[N1-1] Contour FreeCAD sans sélection sur des corps empilés."""

    def tearDown(self):
        close_all()

    def _stacked_project(self):
        proj = Project.create("N1", starter_library())
        return proj, _stacked(proj)

    def test_whole_part_profile_does_not_cut_lower_body(self):
        proj, bodies = self._stacked_project()
        op, res, solids = add_profile(proj, bodies)
        self.assertTrue(res["valid"] and res["commands"] > 5, res)
        self.assertEqual(_centres_inside(op, solids), [])
        report = proj.material_check()
        self.assertLessEqual(report["gouge_max"] or 0.0, 0.05, report["gouge_at"])
        self.assertEqual(report["rapid_hits"], 0, report["rapid_hit_at"])
        self.assertGreater(report["removed_volume"], 0.0)

    def test_freecad_original_code_cuts_the_lower_body(self):
        """Le défaut reproduit avec le code FreeCAD d'origine (vu en échec : 30 positions de fraise dans le socle,
        5 mm d'entaille) ; garde que le test ci-dessus prouve quelque chose."""
        proj, bodies = self._stacked_project()
        with original_profile():
            op, _res, solids = add_profile(proj, bodies)
        self.assertGreater(len(_centres_inside(op, solids)), 10)
        self.assertGreater(proj.material_check()["gouge_max"] or 0.0, 1.0)

    def test_one_object_made_of_two_solids(self):
        """Un seul objet dont la forme est un composé de deux solides (STEP à plusieurs corps importé d'un
        bloc) : FreeCAD traite chaque solide du composé séparément, même défaut."""
        proj = Project.create("N1", starter_library())
        part = proj.doc.addObject("Part::Feature", "Part")
        part.Shape = Part.makeCompound([Part.makeBox(60, 60, 10), Part.makeBox(40, 40, 5, V(10, 10, 10))])
        proj.doc.recompute()
        proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        op, res, solids = add_profile(proj, [part])
        self.assertTrue(res["valid"] and res["commands"] > 5, res)
        self.assertEqual(_centres_inside(op, solids), [])
        self.assertLessEqual(proj.material_check()["gouge_max"] or 0.0, 0.05)

    def test_plate_overhanging_the_base(self):
        """Plaque plus large que le socle (surplomb des deux côtés) : le contour suit la silhouette réunie, la
        fraise ne passe ni dans le socle ni sous le surplomb contre le socle."""
        proj = Project.create("N1", starter_library())
        base = proj.doc.addObject("Part::Feature", "Base")
        base.Shape = Part.makeBox(60, 60, 10)
        plate = proj.doc.addObject("Part::Feature", "Plate")
        plate.Shape = Part.makeBox(30, 70, 6, V(15, -5, 10))
        proj.doc.recompute()
        proj.create_job([base, plate], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        op, res, solids = add_profile(proj, [base, plate])
        self.assertTrue(res["valid"] and res["commands"] > 5, res)
        self.assertEqual(_centres_inside(op, solids), [])
        report = proj.material_check()
        self.assertLessEqual(report["gouge_max"] or 0.0, 0.05, report["gouge_at"])
        # la fraise (rayon 3) ne recouvre jamais l'empreinte de la plaque (X 15..45, Y -5..65) sous son dessous (Z 10)
        pos = V()
        for c in op.Path.Commands:
            p = c.Parameters
            pos = V(p.get("X", pos.x), p.get("Y", pos.y), p.get("Z", pos.z))
            if c.Name in ("G1", "G2", "G3") and pos.z < 10.0 - 1e-6:
                dx = max(15.0 - pos.x, 0.0, pos.x - 45.0)
                dy = max(-5.0 - pos.y, 0.0, pos.y - 65.0)
                self.assertGreater((dx * dx + dy * dy) ** 0.5, 3.0 - 0.01, (pos.x, pos.y, pos.z))

    def test_single_body_path_unchanged(self):
        """Un seul corps : le correctif ne change rien au parcours FreeCAD."""
        shape = Part.makeBox(80, 60, 12).cut(Part.makeBox(60, 40, 8, V(10, 10, 4))) \
            .fuse(Part.makeCylinder(5, 8, V(25, 30, 4))).removeSplitter()
        paths = []
        for original in (False, True):
            proj = Project.create("N1", starter_library())
            part = proj.doc.addObject("Part::Feature", "Part")
            part.Shape = shape
            proj.doc.recompute()
            proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
            with (original_profile() if original else contextlib.nullcontext()):
                op, res, _solids = add_profile(proj, [part])
            self.assertTrue(res["valid"] and res["commands"] > 5, res)
            paths.append([(c.Name, tuple(sorted(c.Parameters.items()))) for c in op.Path.Commands])
            close_all()
        self.assertEqual(paths[0], paths[1])



class TestLimitValues(unittest.TestCase):
    """[N1] T3-14 et T3-15 : valeurs démesurées ou très fines refusées avant toute création, par un message qui
    donne la valeur admise ; les valeurs ordinaires passent (bloc du flux T3, 86 x 66 mm, outil 3 mm)."""

    def tearDown(self):
        close_all()

    def _project(self):
        from tests import test_nuit3_t3 as T3

        return T3.TestEngineLimits._project(self, "N1 limits"), T3

    def test_refused_before_creation(self):
        from cam2027.i18n import UserError

        proj, T3 = self._project()
        models = list(proj.job.Model.Group)
        cases = (("helix", {"StartRadius": 1e6}, "start radius"),  # T3-14 : parcours à X 1 000 006
                 ("stockrough", {"Resolution": 0.01}, "use at least"),  # T3-15 : plus de 25 min
                 ("stockrough", {"Resolution": 0.04}, "use at least"),
                 ("flat3d", {"StepOver": 1}, "use at least"))  # T3-15 : 144 s, 87 280 commandes
        for kind, params, text in cases:
            base, extra = T3.base_for(kind, models)
            n = len(proj.doc.Objects)
            with self.assertRaises(UserError, msg=(kind, params)) as cm:
                T3.add_and_compute(proj, kind, base, dict(extra, **params))
            self.assertIn(text, str(cm.exception))
            self.assertEqual(len(proj.doc.Objects), n, kind)

    def test_suggested_value_is_accepted_and_ordinary_values_pass(self):
        from cam2027.i18n import UserError

        proj, _T3 = self._project()
        b = proj.stock_bounds()
        area = b["length"] * b["width"]
        least = opsmod.finest_rough_resolution(area, 1.5)
        self.assertTrue(0.06 < least < 0.1, least)  # 0,1 mm (27 s) admis, 0,06 (219 s) refusé
        opsmod.check_params("stockrough", {"Resolution": least}, bounds=b, tool_diameter=3.0)
        for kind, params in (("stockrough", {"Resolution": 0.1}), ("stockrough", {"Resolution": 0.5}),
                             ("flat3d", {"StepOver": 40}), ("flat3d", {"StepOver": 2}),
                             ("helix", {"StartRadius": 5.0})):
            opsmod.check_params(kind, params, bounds=b, tool_diameter=3.0)
        with self.assertRaises(UserError):
            opsmod.check_params("stockrough", {"Resolution": 0.06}, bounds=b, tool_diameter=3.0)
        with self.assertRaises(UserError) as cm:
            opsmod.check_params("flat3d", {"StepOver": 1}, bounds=b, tool_diameter=3.0)
        self.assertIn("at least 2 %", str(cm.exception))

    def test_editor_change_refused_and_value_kept(self):
        from cam2027.i18n import UserError

        proj, T3 = self._project()
        models = list(proj.job.Model.Group)
        base, extra = T3.base_for("stockrough", models)
        op, state = T3.add_and_compute(proj, "stockrough", base, dict(extra, Resolution=0.5))
        self.assertNotEqual(state, "failed")
        with self.assertRaises(UserError):
            proj.update_operation(op, {"Resolution": 0.01})
        self.assertAlmostEqual(op.Resolution.Value, 0.5)



HEATER = os.path.join(os.path.expanduser("~"), "Downloads", "Vz330 Concept Chamber Heater v1.step")


class TestOffsetPocketLinks(unittest.TestCase):
    """[N1-2] Poche 2D par décalages (``offsetpocket``) : une liaison entre deux passes restait en coupe quand son
    milieu et sa fin étaient dans la zone permise, sans regarder le reste du trajet. Chauffage Vz330 : liaison de
    207 mm à Z 45 à travers un îlot de la plaque du dessus, 1,62 mm d'entaille (en 0.1.6 aussi)."""

    def tearDown(self):
        close_all()

    def test_link_through_an_island_is_not_inside(self):
        from cam2027.project import flatfinish, offsetpocket

        zone = Part.Face(Part.makePolygon([V(0, 0, 0), V(60, 0, 0), V(60, 40, 0), V(0, 40, 0), V(0, 0, 0)]))
        zone = zone.cut(Part.Face(Part.makePolygon([V(15, 15, 0), V(25, 15, 0), V(25, 25, 0), V(15, 25, 0), V(15, 15, 0)])))
        a, b = (2.0, 20.0), (58.0, 20.0)  # milieu (30, 20) et fin hors de l'îlot, le trajet le traverse
        self.assertTrue(flatfinish._inside(zone, [((a[0] + b[0]) / 2.0, 20.0, 0.0), (b[0], b[1], 0.0)]))
        self.assertFalse(offsetpocket.segment_inside(zone, a, b, 0.0, 1.5))
        self.assertTrue(offsetpocket.segment_inside(zone, (2.0, 5.0), (58.0, 5.0), 0.0, 1.5))

    def test_pocket_cuts_never_cross_an_island(self):
        """Fond de poche avec un îlot haut : aucun mouvement de coupe au fond ne passe à moins d'un rayon de
        l'îlot (positions échantillonnées le long de chaque segment)."""
        from cam2027.project import offsetpocket

        zone = Part.Face(Part.makePolygon([V(0, 0, 5), V(80, 0, 5), V(80, 50, 5), V(0, 50, 5), V(0, 0, 5)]))
        island = Part.Face(Part.makePolygon([V(30, 20, 5), V(45, 20, 5), V(45, 32, 5), V(30, 32, 5), V(30, 20, 5)]))
        moves, _st = offsetpocket.pocket_moves(zone.cut(island), 5.0, 10.0, 5.0, 5.0, 3.0, 2.4, 0.0, 3.0, 0.0)
        pos = None
        for m in moves:
            if m[0] == "cut" and pos is not None and abs(m[3] - 5.0) < 1e-9:
                for k in range(21):
                    x = pos[0] + (m[1] - pos[0]) * k / 20.0
                    y = pos[1] + (m[2] - pos[1]) * k / 20.0
                    dx, dy = max(30.0 - x, 0.0, x - 45.0), max(20.0 - y, 0.0, y - 32.0)
                    # 0,02 mm : tolérance du contrôle matière (cordes des arcs d'angle des passes)
                    self.assertGreater((dx * dx + dy * dy) ** 0.5, 3.0 - 0.02, (pos, m))
            if m[0] != "arc":
                pos = (m[1], m[2])

    @unittest.skipUnless(os.path.isfile(HEATER), "Vz330 heater STEP not present")
    def test_heater_offset_pocket_does_not_gouge(self):
        import shutil
        import tempfile

        from cam2027.gui.commands import default_params

        copy = os.path.join(tempfile.mkdtemp(prefix="n1-"), "heater.step")
        shutil.copyfile(HEATER, copy)  # jamais le fichier de l'utilisateur lui-même
        lib = starter_library()
        proj = Project.create("N1", lib)
        proj.import_model(copy)
        proj.create_job(proj.model_candidates(), stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        tool = lib.search("6 mm flat end mill")[0]
        asm = lib.assemblies_for_tool(tool.id)[0]
        preset = tool.presets[0]
        models = list(proj.job.Model.Group)
        op, _rec = proj.add_operation("offsetpocket", "P", asm.id, preset.id, base=opsmod.auto_geometry("offsetpocket", models),
                                      params=default_params("offsetpocket", tool, preset.resolve(tool)))
        proj.compute()
        self.assertGreater(len(op.Path.Commands), 1000)
        report = proj.material_check()
        self.assertLessEqual(report["gouge_max"] or 0.0, 0.05, report["gouge_at"])  # 1,62 mm avant
        self.assertEqual(report["rapid_hits"], 0)



class TestStableWireOrder(unittest.TestCase):
    """[N1] T3-4 : ordre des contours d'une section de poche de dessin indépendant de l'ordre rendu par FreeCAD."""

    @staticmethod
    def square(x, y, d):
        return Part.makePolygon([V(x, y, 0), V(x + d, y, 0), V(x + d, y + d, 0), V(x, y + d, 0), V(x, y, 0)])

    def test_same_level_contours_sorted_nested_levels_kept(self):
        def tri(x, y, d):  # restes d'angle : triangles d'aires voisines mais pas égales
            return Part.makePolygon([V(x, y, 0), V(x + d, y, 0), V(x, y + d, 0), V(x, y, 0)])

        corners = [tri(x, y, 0.2 + 0.01 * k) for k, (x, y) in enumerate(((30, 0), (0, 30), (30, 30), (0, 0)))]
        rings = [self.square(5, 5, 20), self.square(2, 2, 26)]  # deux niveaux emboîtés : ordre gardé
        orders = []
        for perm in ((0, 1, 2, 3), (3, 2, 1, 0), (2, 0, 3, 1)):
            shape = Part.makeCompound([corners[k] for k in perm] + rings)
            out = opsmod.stable_wire_order(shape)
            orders.append([(round(w.BoundBox.XMin, 3), round(w.BoundBox.YMin, 3), round(w.BoundBox.XLength, 3))
                           for w in out.Wires])
        self.assertEqual(orders[0], orders[1])
        self.assertEqual(orders[0], orders[2])
        self.assertEqual([o[:2] for o in orders[0][:4]], [(0, 0), (0, 30), (30, 0), (30, 30)])
        self.assertEqual([o[2] for o in orders[0][4:]], [20.0, 26.0])

    def test_already_ordered_or_not_wires_unchanged(self):
        shape = Part.makeCompound([self.square(0, 0, 1), self.square(5, 0, 1)])
        self.assertTrue(opsmod.stable_wire_order(shape).isSame(shape))
        box = Part.makeBox(1, 1, 1)
        self.assertTrue(opsmod.stable_wire_order(box).isSame(box))


if __name__ == "__main__":
    unittest.main()
