# SPDX-License-Identifier: LGPL-2.1-or-later
"""Recto-verso utilisable de bout en bout : sur la face B, ce que l'on voit, clique, calcule et exporte est la
pièce retournée, jamais celle de la face A (surfaçage de la face B parti à -30 mm sur le bitTray)."""

import os
import tempfile
import unittest

import FreeCAD
import Part

from cam2027.tools.library import starter_library
from cam2027.project.project import Project
from cam2027.project.machine import MachineProfile
from cam2027.project import twosided


def make_tray(path):
    """Plateau 200 x 210 x 30 (dessus Z 0, dessous Z -30) avec une alvéole de 40 x 40 x 20 au centre : dans un
    brut 240 x 250 x 32 dessus Z 0, il reste 2 mm de brut sous la pièce (comme le bitTray de l'utilisateur)."""
    V = FreeCAD.Vector
    tray = Part.makeBox(200, 210, 30, V(-100, -105, -30)).cut(Part.makeBox(40, 40, 20, V(-20, -20, -20)))
    tray.exportStep(path)
    return tray


def machine():
    return MachineProfile("test", controller="grbl", post_processor="grbl",
                          post_processor_args="--no-show-editor --precision=3")


def close(doc_name):
    if doc_name in FreeCAD.listDocuments():
        FreeCAD.closeDocument(doc_name)


def names(objs):
    return sorted(o.Name for o in objs)


class TestRectoVerso(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cam2027-rv-")
        cls.step = os.path.join(cls.tmp, "tray.step")
        make_tray(cls.step)
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")

    def _project(self, name):
        lib = starter_library()
        proj = Project.create(name, lib, machine())
        part = proj.import_model(self.step, label="Tray").objects[0]
        proj.create_job([part], stock={"kind": "box", "length": 240.0, "width": 250.0, "height": 32.0,
                                       "origin": [-120.0, -125.0, -32.0]})
        twosided.enable(proj, "X")
        self.addCleanup(close, proj.doc.Name)
        return proj, lib, part

    def _tool(self, lib):
        endmill = lib.search("6 mm flat end mill")[0]
        return lib.assemblies_for_tool(endmill.id)[0], endmill.presets[0].id

    # -- 1. affichage par face ---------------------------------------------------------------------------

    def test_display_plan_per_side(self):
        """Face A : objets importés visibles, clones et pièce retournée masqués ; face B : clone de la pièce
        retournée visible, pièce A (objet importé et clone), son brut et ses opérations masqués."""
        proj, lib, part = self._project("RV display")
        js = twosided.jobs(proj)
        clone_a, clone_b = js["A"].Model.Group[0], js["B"].Model.Group[0]
        flip = proj.doc.getObject(part.Name + twosided.FLIP_SUFFIX)
        asm, preset = self._tool(lib)
        op_a, _r = proj.add_operation("millface", "Facing A", asm.id, preset)
        plan = twosided.display_plan(proj)
        self.assertEqual(names(plan["part"]), [part.Name])
        self.assertIn(op_a.Name, names(plan["show"]))
        for o in (clone_a, clone_b, flip, js["B"].Stock):
            self.assertIn(o.Name, names(plan["hide"]))
        twosided.set_side(proj, "B")
        plan = twosided.display_plan(proj)
        self.assertEqual(names(plan["part"]), [clone_b.Name])
        for o in (part, clone_a, flip, js["A"].Stock, op_a):
            self.assertIn(o.Name, names(plan["hide"]))
        self.assertNotIn(js["B"].Stock.Name, names(plan["hide"]))
        # la face explicitement demandée, quelle que soit la face courante
        self.assertEqual(names(twosided.display_plan(proj, "A")["part"]), [part.Name])

    def test_display_follows_reopen_and_undo(self):
        """Le plan suit la face courante du document : après réouverture d'un projet enregistré sur la face B,
        et après Ctrl+Z de la bascule (le panneau rappelle ``sync_display``)."""
        proj, _lib, part = self._project("RV reopen")
        part, clone_b = part.Name, twosided.jobs(proj)["B"].Model.Group[0].Name  # objets détruits à la fermeture
        twosided.set_side(proj, "B")
        path = os.path.join(self.tmp, "rv-reopen.FCStd")
        proj.save(path)
        proj.close()
        proj = Project.open(path)
        self.addCleanup(close, proj.doc.Name)
        self.assertEqual(twosided.current_side(proj), "B")
        self.assertEqual(names(twosided.display_plan(proj)["part"]), [clone_b])
        self.assertIn(part, names(twosided.display_plan(proj)["hide"]))
        from cam2027.project import undo

        doc = proj.doc
        doc.UndoMode = 1  # FreeCADCmd : annulation désactivée par défaut
        with undo.transaction(doc, "Side A"):
            twosided.set_side(proj, "A")
        self.assertEqual(names(twosided.display_plan(proj)["part"]), [part])
        doc.undo()
        self.assertEqual(twosided.current_side(proj), "B")
        self.assertEqual(names(twosided.display_plan(proj)["part"]), [clone_b])
        self.assertFalse(twosided.display_mismatch(proj))  # sans interface : rien d'affiché à comparer

    # -- 2. sélection gardée -----------------------------------------------------------------------------

    def _top_face(self, obj):
        from cam2027.project.operations import top_faces

        return top_faces(obj)[0]

    def _zmin(self, op):
        zs = [c.Parameters["Z"] for c in op.Path.Commands if "Z" in c.Parameters]
        return min(zs)

    def test_side_b_auto_facing_depth(self):
        """Surfaçage sans sélection sur la face B (comme « Ajouter une opération ») : dessus de la pièce
        retournée, à -2 mm (les 2 mm de brut sous la pièce A), jamais plus bas."""
        from cam2027.project import operations as opsmod

        proj, lib, _part = self._project("RV facing B")
        asm, preset = self._tool(lib)
        twosided.set_side(proj, "B")
        auto = opsmod.auto_geometry("millface", list(proj.job.Model.Group))
        clone_b = twosided.jobs(proj)["B"].Model.Group[0]
        self.assertEqual([o.Name for o, _s in auto], [clone_b.Name])
        op, _r = proj.add_operation("millface", "Facing B", asm.id, preset, base=auto)
        proj.compute()
        self.assertAlmostEqual(op.FinalDepth.Value, -2.0, places=6)
        self.assertGreaterEqual(self._zmin(op), -2.0 - 1e-6)

    def test_foreign_face_refused_flip_copy_mapped(self):
        """Face B : une face de la pièce A (objet importé ou clone A) est refusée avec un message qui dit de
        changer de face ; la copie retournée ``_FlipB`` cliquée devient le clone de la face B. Face A : la pièce
        retournée est refusée."""
        from cam2027.i18n import UserError

        proj, lib, part = self._project("RV guard")
        asm, preset = self._tool(lib)
        js = twosided.jobs(proj)
        clone_a, clone_b = js["A"].Model.Group[0], js["B"].Model.Group[0]
        flip = proj.doc.getObject(part.Name + twosided.FLIP_SUFFIX)
        with self.assertRaises(UserError) as ctx:
            proj.add_operation("millface", "Facing on B part", asm.id, preset, base=[(clone_b, [self._top_face(clone_b)])])
        self.assertIn("side B", str(ctx.exception))
        self.assertEqual(list(js["A"].Operations.Group), [])  # refusé avant toute création
        twosided.set_side(proj, "B")
        for foreign in (part, clone_a, js["A"].Stock):
            with self.assertRaises(UserError) as ctx:
                proj.add_operation("millface", "Facing on A part", asm.id, preset, base=[(foreign, ["Face1"])])
            self.assertIn("switch to side A", str(ctx.exception))
        self.assertEqual(list(js["B"].Operations.Group), [])
        op, _r = proj.add_operation("millface", "Facing B", asm.id, preset, base=[(flip, [self._top_face(flip)])])
        self.assertEqual(op.Base[0][0].Name, clone_b.Name)
        with self.assertRaises(UserError):
            proj.set_operation_base(op, [(part, [self._top_face(part)])])
        self.assertEqual(op.Base[0][0].Name, clone_b.Name)
        # le brut de la face courante reste permis (surfaçage du dessus du brut)
        self.assertEqual(twosided.guard_base(proj, [(js["B"].Stock, ["Face6"])])[0][0].Name, js["B"].Stock.Name)

    # -- 3. projets existants ----------------------------------------------------------------------------

    def test_foreign_base_operation_fails(self):
        """Projet fait avant le correctif : surfaçage de la face B sur la face du dessus de la pièce A (Z 0 au
        lieu de -2 sur la pièce retournée). Au recalcul : état « échec », parcours vide, message qui dit de
        refaire la sélection sur la face B ; l'export est refusé. Refaite sur la pièce B, l'opération repart."""
        from cam2027.i18n import UserError

        proj, lib, part = self._project("RV foreign")
        asm, preset = self._tool(lib)
        twosided.set_side(proj, "B")
        clone_b = proj.job.Model.Group[0]
        op, _r = proj.add_operation("millface", "Facing 2", asm.id, preset, base=[(clone_b, [self._top_face(clone_b)])])
        op.Base = [(part, [self._top_face(part)])]  # comme l'ancien « Ajouter une opération » (pièce A cliquée)
        proj.compute()
        self.assertEqual(proj.operation_state(op), "failed")
        self.assertEqual(len(op.Path.Commands), 0)
        bad = twosided.foreign_base_ops(proj)
        self.assertEqual([(t.Name, side, [o.Name for o in objs]) for t, side, objs in bad], [(op.Name, "B", [part.Name])])
        msg = twosided.foreign_message(*bad[0])
        self.assertIn("select the faces again on the part shown on side B", msg)
        with self.assertRaises(UserError):
            twosided.export(proj, os.path.join(self.tmp, "foreign.nc"))
        proj.set_operation_base(op, [(clone_b, [self._top_face(clone_b)])])
        proj.compute()
        self.assertEqual(twosided.foreign_base_ops(proj), [])
        self.assertIn(proj.operation_state(op), ("computed", "warning"))
        self.assertGreaterEqual(self._zmin(op), -2.0 - 1e-6)

    # -- 4. import dans un projet recto-verso ------------------------------------------------------------

    def test_resync_adds_new_part_to_side_b(self):
        """Pièce importée en plus sur la face A d'un projet déjà recto-verso (« Créer les deux faces » coché) :
        ``resync`` la retourne et l'ajoute à la pièce de la face B ; le plan d'affichage de la face B la montre."""
        proj, _lib, _part = self._project("RV resync")
        V = FreeCAD.Vector
        extra = proj.doc.addObject("Part::Feature", "Extra")
        extra.Shape = Part.makeBox(10, 10, 5, V(105, 110, -5))  # dans la marge du brut, dessus Z 0
        proj.doc.recompute()
        proj.add_models_to_job([extra])
        twosided.resync(proj)
        clones_b = twosided.jobs(proj)["B"].Model.Group
        self.assertEqual(len(clones_b), 2)
        flipped = [c for c in clones_b if abs(c.Shape.BoundBox.XMin - 105) < 1e-6][0]
        bb = flipped.Shape.BoundBox
        # retournement autour de X par le centre du brut (Y 0, Z -16) : Y 110..120 -> -120..-110, Z -5..0 -> -32..-27
        self.assertAlmostEqual(bb.YMin, -120.0, places=6)
        self.assertAlmostEqual(bb.ZMin, -32.0, places=6)
        self.assertAlmostEqual(bb.ZMax, -27.0, places=6)
        self.assertIn(flipped.Name, names(twosided.display_plan(proj, "B")["part"]))
        twosided.resync(proj)  # rien de plus au second passage
        self.assertEqual(len(twosided.jobs(proj)["B"].Model.Group), 2)

    def test_face_mill_shared_by_two_facings(self):
        """Surfaçage de la face A puis de la face B avec la même fraise à surfacer : le deuxième ajout réutilise
        le ToolBit (sa cote « FlatRadius » est une chaîne, '12.0000 mm' : « could not convert string to float »,
        opération refusée, vu dans la passe complète des scénarios)."""
        from cam2027.tools import bridge
        from cam2027.tools.library import ToolDefinition

        doc = FreeCAD.newDocument("RVFaceMill")
        self.addCleanup(close, doc.Name)
        face = ToolDefinition("Surfaceuse 24", "facemill", dict(diameter=24, shank_diameter=6.35, overall_length=50,
                                                               flute_length=8, taper_half_angle_deg=0, corner_radius=0))
        first, _w = bridge.create_toolbit(doc, face)
        second, _w = bridge.create_toolbit(doc, face)
        self.assertIs(second, first)
        other = ToolDefinition("Surfaceuse 24", "facemill", dict(diameter=30, shank_diameter=6.35, overall_length=50,
                                                                flute_length=8, taper_half_angle_deg=0, corner_radius=0))
        self.assertIsNot(bridge.create_toolbit(doc, other)[0], first)  # autre diamètre : son propre ToolBit

    def test_import_page_does_not_depend_on_visibility(self):
        """« Créer les deux faces » : proposé et coché suffit, quelle que soit l'étape affichée (la case n'est
        visible qu'à l'étape Position ; le rejeu de l'audit cochait la case depuis l'étape Taille)."""
        here = os.path.dirname(os.path.abspath(__file__))
        src = open(os.path.join(here, "..", "cam2027", "gui", "importpage.py"), encoding="utf-8").read()
        apply_src = src.split("    def apply(self):", 1)[1].split("\n    def ", 1)[0]
        self.assertNotIn("isVisible()", apply_src)
        self.assertIn("self._two_sided_offered() and self.both_sides.isChecked()", apply_src)

    def test_mesh_surface_side_b_shown_by_flipped_mesh(self):
        """Gros maillage (surface 3D, ici un maillage ouvert) : la face B est montrée par le maillage d'origine
        retourné, comme la face A par le maillage d'origine ; la surface retournée garde les limites d'une surface
        (finitions 3D seulement) et n'est jamais proposée comme pièce. Avant : la face B montrait le clone de la
        surface, triangulé pour la vue à la première bascule (27 s sur les 215 000 faces du casse-noix)."""
        import Mesh

        from cam2027.i18n import UserError
        from cam2027.project import importers

        box = Part.makeBox(200, 210, 30, FreeCAD.Vector(-100, -105, -30))
        pts, tris = box.tessellate(0.1)
        path = os.path.join(self.tmp, "open-tray.stl")
        Mesh.Mesh([[pts[a], pts[b], pts[c]] for a, b, c in tris][:-2]).write(path)  # sans deux triangles : ouvert
        proj = Project.create("RV surface", starter_library(), machine())
        self.addCleanup(close, proj.doc.Name)
        res = proj.import_model(path, label="Tray")
        if res.kind != "surface":
            self.skipTest("open mesh not imported as a 3D surface on this FreeCAD (%s)" % res.kind)
        surface = res.objects[0]
        mesh = proj.doc.getObject(surface.Name[:-len("_surface")])
        proj.create_job([surface], stock={"kind": "box", "length": 240.0, "width": 250.0, "height": 32.0,
                                          "origin": [-120.0, -125.0, -32.0]})
        twosided.enable(proj, "X")
        js = twosided.jobs(proj)
        flip = proj.doc.getObject(surface.Name + twosided.FLIP_SUFFIX)
        mesh_flip = proj.doc.getObject(mesh.Name + twosided.FLIP_SUFFIX)
        clone_b = js["B"].Model.Group[0]
        self.assertTrue(importers.is_mesh_surface(flip))
        self.assertIsNotNone(mesh_flip)
        # même pièce retournée : boîte du maillage retourné = boîte de la surface retournée (Z -2..-32 -> Z -2..28)
        bm, bs = mesh_flip.Mesh.BoundBox, flip.Shape.BoundBox
        for k in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
            self.assertAlmostEqual(getattr(bm, k), getattr(bs, k), places=3, msg=k)
        self.assertAlmostEqual(bs.ZMax, -2.0, places=3)
        self.assertAlmostEqual(bs.ZMin, -32.0, places=3)
        self.assertEqual(names(twosided.display_plan(proj, "A")["part"]), [mesh.Name])
        self.assertIn(mesh_flip.Name, names(twosided.display_plan(proj, "A")["hide"]))
        twosided.set_side(proj, "B")
        plan = twosided.display_plan(proj)
        self.assertEqual(names(plan["part"]), [mesh_flip.Name])
        for o in (clone_b, flip, mesh, js["A"].Stock):  # la surface A reste masquée depuis l'import
            self.assertIn(o.Name, names(plan["hide"]))
        self.assertEqual(twosided.owner_side(proj, mesh_flip), "B")
        self.assertEqual([c.Name for c in proj.surface_models()], [clone_b.Name])
        candidates = names(proj.model_candidates())
        self.assertNotIn(flip.Name, candidates)
        self.assertNotIn(mesh_flip.Name, candidates)
        asm, preset = self._tool(lib=proj.library)
        with self.assertRaises(UserError):  # face B d'une surface : pas de poche, comme en face A
            proj.add_operation("pocket", "Pocket B", asm.id, preset)
        # la surface de la face A n'est pas déplacée par la copie retournée (forme partagée, pas recopiée)
        self.assertAlmostEqual(surface.Shape.BoundBox.ZMin, -30.0, places=3)
        self.assertAlmostEqual(mesh.Mesh.BoundBox.ZMin, -30.0, places=3)


def tessellated_mesh(shape):
    """Maillage des triangles que le simulateur de FreeCAD tire de ``shape`` (chaque face à part, précision 1
    comme ``DlgCAMSimulator::GetMeshData``) et nombre de sommets qu'il lui donne."""
    import Mesh

    pts, count = [], 0
    for f in shape.Faces:
        p, facets = f.tessellate(1)
        count += len(p)
        for i, j, k in facets:
            pts += [p[i], p[j], p[k]]
    return Mesh.Mesh([tuple(v) for v in pts]), count


class TestSideBSimStock(unittest.TestCase):
    """Le simulateur de FreeCAD part, pour la face B, du brut laissé par la face A (retourné), plus d'un brut
    plein : plaque 80 x 60 x 10 avec une poche ronde R12 x 3 en face A à X 25 Y 30, retournée autour de Y."""

    @classmethod
    def setUpClass(cls):
        from tests.test_nuit_s3 import make_two_sided_part

        cls.tmp = tempfile.mkdtemp(prefix="cam2027-rvsim-")
        cls.step = os.path.join(cls.tmp, "plate.step")
        make_two_sided_part(cls.step)
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")

    def _project(self, name):
        lib = starter_library()
        proj = Project.create(name, lib, machine())
        part = proj.import_model(self.step, label="Plate").objects[0]
        proj.create_job([part], stock={"kind": "box_margins", "xy": 15.0, "z_top": 0.0, "z_bottom": 0.0})
        twosided.enable(proj, "Y")
        self.addCleanup(close, proj.doc.Name)
        return proj, lib

    def test_side_b_starts_from_side_a_stock(self):
        import math
        from tests.test_nuit_s3 import POCKET_A, planar_face_at

        proj, lib = self._project("RV sim stock")
        sb = proj.stock_bounds()
        box = sb["length"] * sb["width"] * sb["height"]
        # face A sans opération : le brut plein est le bon
        res = twosided.side_b_sim_stock(proj)
        self.assertAlmostEqual(res["shape"].Volume, box, delta=1e-6 * box)
        endmill = lib.search("6 mm flat end mill")[0]
        asm = lib.assemblies_for_tool(endmill.id)[0]
        clone_a = twosided.jobs(proj)["A"].Model.Group[0]
        face = planar_face_at(clone_a, 10 - POCKET_A[3], math.pi * POCKET_A[2] ** 2)
        proj.add_operation("pocket", "Pocket A", asm.id, endmill.presets[0].id, base=[(clone_a, [face])],
                           params={"StepDown": 1.5, "StepOver": 40, "OffsetPattern": "Offset",
                                   "ClearingPattern": "Offset"})
        proj.compute()
        twosided.set_side(proj, "B")
        res = twosided.side_b_sim_stock(proj)
        zmap_a = res["zmap_A"]
        removed = zmap_a.removed_volume()
        self.assertGreater(removed, 0.9 * math.pi * POCKET_A[2] ** 2 * POCKET_A[3])
        # repère B : la poche (fond Z 7 en face A) est dessous, en X 2 * 40 - 25 = 55, son fond à Z 10 - 7 = 3
        cx = (sb["xmin"] + sb["xmax"]) / 2.0
        bottom = res["bottom"]

        def at(x, y):
            return float(bottom[int((x - zmap_a.x0) / zmap_a.res), int((y - zmap_a.y0) / zmap_a.res)])

        self.assertAlmostEqual(at(2 * cx - POCKET_A[0], POCKET_A[1]), 3.0, places=3)
        self.assertAlmostEqual(at(POCKET_A[0], POCKET_A[1]), sb["zmin"], places=6)
        # forme donnée au simulateur : dans ses 65 535 sommets, fermée et tournée vers l'extérieur (volume du
        # maillage tiré face par face = brut - matière enlevée par la face A), dans le brut
        mesh, vertices = tessellated_mesh(res["shape"])
        self.assertLessEqual(vertices, twosided.SIM_MAX_VERTICES)
        self.assertEqual(vertices, 3 * res["triangles"])
        bb = res["shape"].BoundBox
        for k, v in (("XMin", "xmin"), ("XMax", "xmax"), ("YMin", "ymin"), ("YMax", "ymax"), ("ZMin", "zmin"),
                     ("ZMax", "zmax")):
            self.assertAlmostEqual(getattr(bb, k), sb[v], places=3)
        self.assertAlmostEqual(mesh.Volume, box - removed, delta=0.01 * removed)
        # sommets du dessous autour de la poche retournée : son fond à Z 3, et rien d'autre au-dessus du dessous plein
        near = [p.z for p in mesh.Points if math.hypot(p.x - (2 * cx - POCKET_A[0]), p.y - POCKET_A[1]) < POCKET_A[2] + 1
                and sb["zmin"] + 1e-6 < p.z < sb["zmax"] - 1e-6]
        self.assertTrue(near)
        self.assertAlmostEqual(min(near), 3.0, places=3)
        self.assertAlmostEqual(max(near), 3.0, places=3)
        # budget plus petit : colonnes regroupées, la matière gardée jamais moindre (le plus bas des dessous)
        small = twosided.side_b_sim_stock(proj, max_vertices=6000)
        mesh2, vertices2 = tessellated_mesh(small["shape"])
        self.assertLessEqual(vertices2, 6000)
        self.assertGreater(small["cell"], res["cell"])
        self.assertGreaterEqual(mesh2.Volume, box - removed - 1e-3)
        self.assertLess(mesh2.Volume, box - 0.3 * removed)
        print("side B sim stock: %d triangles, columns %.2f mm, volume %.0f (box %.0f, removed by A %.0f); "
              "budget 6000: %d triangles, columns %.2f mm, volume %.0f"
              % (res["triangles"], res["cell"], mesh.Volume, box, removed, small["triangles"], small["cell"],
                 mesh2.Volume))


if __name__ == "__main__":
    unittest.main()
