# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, H4 : scénario M2 d'Astra (plateau 90 x 60 x 12 en STEP, brut 94 x 64, puis dessin SVG gravé).

- C097 : le dessin SVG importé restait à l'écart du brut ; le message parlait seulement du panneau sous le dessin.
  Projet qui a déjà sa pièce : le dessin est posé au centre du dessus du brut, et le message le dit (avec la taille
  quand il déborde du brut).
- C099 / C100 : la page « Ajouter une opération » gardait la sélection du moment où elle s'ouvrait : le Rectangle
  choisi ensuite dans l'arbre était ignoré (« aucun parcours sur la pièce entière »). La page suit la sélection ;
  une gravure sans sélection prend tous les dessins 2D, et sans dessin elle le dit avant la création.
- C101 : une arête du rectangle cliquée dans la vue 3D : seule cette arête était gravée. La gravure prend le
  tracé entier (le contour fermé) de chaque arête de dessin choisie.
- C102 : « T5 Ø12.7 » dans la liste des opérations pour la fraise en V 60° : l'angle est affiché, pas le corps."""

import os
import shutil
import tempfile
import unittest
import unittest.mock

import FreeCAD
import Part

from test_n6_fz5 import SIGN, _s3_project
from test_nuit4_n3 import _app

V = FreeCAD.Vector


def _sign(proj, tmp, text=SIGN):
    svg = os.path.join(tmp, "sign.svg")
    with open(svg, "w", encoding="utf-8") as fp:
        fp.write(text)
    return proj.import_model(svg)


def _vbit(lib):
    vbit = lib.search("60° V-bit")[0]
    return vbit, lib.assemblies_for_tool(vbit.id)[0]


def _xy_cuts(op, z_max=-0.5):
    return [(c.Parameters["X"], c.Parameters["Y"]) for c in op.Path.Commands
            if c.Name in ("G1", "G01") and "X" in c.Parameters and "Y" in c.Parameters]


class _M2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="h4-")
        self.proj, self.lib, self.tray = _s3_project(self.tmp)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(lambda: FreeCAD.closeDocument(self.proj.doc.Name))

    def shapes(self):
        res = _sign(self.proj, self.tmp)
        return {o.Label: o for o in res.objects}, res


class TestEngraveWholeOutline(_M2):
    """C101"""

    def test_one_edge_of_the_rectangle_engraves_the_whole_rectangle(self):
        shapes, _res = self.shapes()
        rect = shapes["Rectangle"]
        self.assertEqual(len(rect.Shape.Edges), 4)
        vbit, asm = _vbit(self.lib)
        op, _rec = self.proj.add_operation("engrave", "Gravure", asm.id, vbit.presets[0].id, base=[(rect, ["Edge2"])],
                                           params={"StartDepth": 0.0, "FinalDepth": -1.0})
        self.proj.compute()
        self.assertEqual(self.proj.operation_state(op), "computed")
        self.assertEqual(sorted(op.Base[0][1]), ["Edge1", "Edge2", "Edge3", "Edge4"])
        bb = rect.Shape.BoundBox
        pts = _xy_cuts(op)
        for name, near in (("left", lambda x, y: abs(x - bb.XMin) < 1e-3), ("right", lambda x, y: abs(x - bb.XMax) < 1e-3),
                           ("bottom", lambda x, y: abs(y - bb.YMin) < 1e-3), ("top", lambda x, y: abs(y - bb.YMax) < 1e-3)):
            self.assertTrue(any(near(x, y) for x, y in pts), name)

    def test_edges_of_a_solid_part_untouched(self):
        from cam2027.project import sheet

        clone = self.proj.job.Model.Group[0]
        self.assertEqual(sheet.expand_drawing_base(self.proj.doc, "engrave", [(clone, ["Edge3"])]), [(clone, ["Edge3"])])

    def test_other_strategies_keep_the_picked_edge(self):
        from cam2027.project import sheet

        shapes, _res = self.shapes()
        rect = shapes["Rectangle"]
        self.assertEqual(sheet.expand_drawing_base(self.proj.doc, "profile", [(rect, ["Edge2"])]), [(rect, ["Edge2"])])

    def test_only_the_outline_of_the_picked_edge(self):
        from cam2027.project import sheet

        two = self.proj.doc.addObject("Part::Feature", "TwoSquares")
        sq = lambda x: Part.makePolygon([V(x, 0, 0), V(x + 5, 0, 0), V(x + 5, 5, 0), V(x, 5, 0), V(x, 0, 0)])
        two.Shape = Part.Compound([sq(0), sq(20)])
        self.proj.doc.recompute()
        (obj, subs), = sheet.expand_drawing_base(self.proj.doc, "engrave", [(two, ["Edge6"])])
        self.assertIs(obj, two)
        self.assertEqual(len(subs), 4)
        xs = {round(two.Shape.getElement(s).BoundBox.XMin) for s in subs}
        self.assertTrue(xs <= {20, 25}, xs)


class TestDrawingPlacedOnTheStock(_M2):
    """C097"""

    def test_svg_imported_beside_the_stock_is_placed_on_its_top(self):
        from cam2027.project import jobsetup

        _shapes, res = self.shapes()
        lines = jobsetup.place_drawing(self.proj, res)
        sb = self.proj.stock_bounds()
        bb = FreeCAD.BoundBox()
        for o in res.objects:
            bb.add(o.Shape.BoundBox)
        self.assertAlmostEqual(bb.Center.x, (sb["xmin"] + sb["xmax"]) / 2.0, places=3)
        self.assertAlmostEqual(bb.Center.y, (sb["ymin"] + sb["ymax"]) / 2.0, places=3)
        self.assertAlmostEqual(bb.ZMax, sb["zmax"], places=3)
        self.assertTrue(lines)
        self.assertIn("top of the stock", lines[0])
        # 99 x 62 mm sur un brut de 94 x 64 : il déborde en X, le message le dit
        self.assertTrue(any("larger than the stock" in m and "99" in m for m in lines), lines)

    def test_placed_once(self):
        from cam2027.project import jobsetup

        _shapes, res = self.shapes()
        jobsetup.place_drawing(self.proj, res)
        before = [V(o.Placement.Base) for o in res.objects]
        jobsetup.place_drawing(self.proj, res)
        for a, b in zip(before, [o.Placement.Base for o in res.objects]):
            self.assertLess((a - b).Length, 1e-6)

    def test_job_without_part_keeps_the_sheet_hint(self):
        from cam2027.project import jobsetup

        self.proj.job.Model.Group = []
        self.proj.doc.recompute()
        _shapes, res = self.shapes()
        self.assertIsNone(jobsetup.place_drawing(self.proj, res))

    def test_small_drawing_inside_untouched_and_no_message(self):
        from cam2027.project import jobsetup

        sb = self.proj.stock_bounds()
        x0, y0 = sb["xmin"] + 5, sb["ymin"] + 5
        circle = self.proj.doc.addObject("Part::Feature", "Circle")
        circle.Shape = Part.Wire(Part.makeCircle(4.0, V(x0 + 4, y0 + 4, sb["zmax"])))
        self.proj.doc.recompute()

        class _Res:
            kind = "vector"
            objects = [circle]

        self.assertEqual(jobsetup.place_drawing(self.proj, _Res()), [])
        self.assertAlmostEqual(circle.Shape.BoundBox.XMin, x0, places=6)


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestAddOperationFollowsTheSelection(_M2):
    """C099, C100"""

    def page(self, base=()):
        from cam2027.gui import state
        from cam2027.gui.addop import AddOperationPage

        saved = state._library
        state.set_library(self.lib)
        self.addCleanup(state.set_library, saved)
        page = AddOperationPage(self.proj, list(base))
        self.addCleanup(page.deleteLater)
        self.assertTrue(page.select_strategy("engrave"))
        return page

    def create(self, page):
        from test_rot_k3 import _gui_stubs

        msgs = []
        with _gui_stubs(msgs):
            page.apply()
        return msgs

    def test_rectangle_picked_after_the_page_opened_is_engraved(self):
        from cam2027.gui import addop

        shapes, _res = self.shapes()
        page = self.page()
        with unittest.mock.patch.object(addop, "current_selection", lambda proj: [(shapes["Rectangle"], [])]):
            page.selection_changed()
        self.assertIn("Rectangle", page.sel_label.text())
        msgs = self.create(page)
        self.assertFalse([m for m in msgs if m[0] == "warn"], msgs)
        ops = [self.proj.doc.getObject(n) for n in self.proj.registry]
        self.assertEqual(len(ops), 1)
        self.assertEqual(self.proj.operation_state(ops[0]), "computed")
        self.assertEqual([o.Name for o, _s in ops[0].Base], [shapes["Rectangle"].Name])

    def test_nothing_selected_engraves_every_drawing(self):
        shapes, _res = self.shapes()
        page = self.page()
        for name in shapes:
            self.assertIn(name, page.sel_label.text())
        self.assertTrue(page.primary_button.isEnabled())
        msgs = self.create(page)
        self.assertFalse([m for m in msgs if m[0] == "warn"], msgs)
        ops = [self.proj.doc.getObject(n) for n in self.proj.registry]
        self.assertEqual(len(ops), 1)
        self.assertEqual(sorted(o.Name for o, _s in ops[0].Base), sorted(o.Name for o in shapes.values()))
        self.assertEqual(self.proj.operation_state(ops[0]), "computed")

    def test_no_drawing_no_selection_says_so_before_creation(self):
        page = self.page()
        self.assertFalse(page.primary_button.isEnabled())
        self.assertFalse(page.selection_note.isHidden())
        self.assertIn("select", page.selection_note.text().lower())
        msgs = self.create(page)
        self.assertEqual(self.proj.registry, {})  # rien créé, rien calculé
        self.assertTrue(msgs and msgs[0][0] == "warn", msgs)

    def test_pocket_without_selection_still_allowed(self):
        page = self.page()
        self.assertTrue(page.select_strategy("pocket"))
        self.assertTrue(page.primary_button.isEnabled())
        self.assertTrue(page.selection_note.isHidden())


class TestVBitShownByItsAngle(unittest.TestCase):
    """C102"""

    def test_tool_column(self):
        from cam2027.gui.navigator import tool_column_text
        from cam2027.tools.library import starter_library

        lib = starter_library()
        vbit = lib.search("60° V-bit")[0]
        mill = lib.search("6 mm flat end mill")[0]
        self.assertEqual(tool_column_text(5, 12.7, vbit), "T5 V60°")
        self.assertEqual(tool_column_text(1, 6.0, mill), "T1 Ø6")
        self.assertEqual(tool_column_text(1, 6.0, None), "T1 Ø6")


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestVBitInTheEditor(_M2):
    """C102 : bandeau et résumé de l'éditeur de la gravure."""

    def test_editor_shows_the_angle(self):
        from cam2027.gui import opeditor

        shapes, _res = self.shapes()
        vbit, asm = _vbit(self.lib)
        op, _rec = self.proj.add_operation("engrave", "Gravure", asm.id, vbit.presets[0].id, base=[(shapes["Circle"], [])])
        ed = opeditor.OperationEditor(self.proj, op)
        self.addCleanup(ed.deleteLater)
        ed._refresh_key_values()
        self.assertIn("V <b>60</b>°", ed.key_strip.text())
        self.assertNotIn("Ø", ed.key_strip.text())


if __name__ == "__main__":
    unittest.main()
