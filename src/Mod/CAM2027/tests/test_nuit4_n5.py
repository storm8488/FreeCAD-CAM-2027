# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux N5 (nuit 4) : finitions d'interface et import.

- import DXF : une seule étape d'annulation même quand le post-traitement de Draft ouvre sa propre
  transaction (T2-9) ; ce qui est fait après (traits réunis, calques) reste dans la même étape ;
- navigateur Usiner à 320 px : colonnes État / Outil / Temps lisibles, noms complets en info-bulle (T2-10) ;
- import dans le brut : dépassements exacts pour un brut rond, aperçu rapide d'un gros maillage.

Les parcours dans l'interface sont dans ``gui_scenarios_n5.py``.
"""

import os
import sys
import tempfile
import types
import unittest

import FreeCAD

from cam2027.project import importers, undo


def _fake_import_dxf(nested):
    """Module ``importDXF`` factice : comme celui de FreeCAD 1.1, ``insert`` lit le fichier puis lance
    ``DxfDraftPostProcessor(doc, objets, mode).run()`` qui ouvre et ferme sa propre transaction."""
    import Part

    mod = types.ModuleType("importDXF")

    class DxfDraftPostProcessor(object):
        def __init__(self, doc, new_objects, import_mode):
            self.doc, self.all_imported_objects, self.import_mode = doc, new_objects, import_mode

        def run(self):
            if nested:
                self.doc.openTransaction("DXF Post-processing")
            try:
                for o in list(self.all_imported_objects):
                    new = self.doc.addObject("Part::Feature", o.Name + "_draft")
                    new.Shape = o.Shape
                    self.doc.removeObject(o.Name)
            finally:
                if nested:
                    self.doc.commitTransaction()

    def insert(path, docname):
        doc = FreeCAD.getDocument(docname)
        before = set(doc.Objects)
        for i, (a, b) in enumerate((((0, 0, 0), (10, 0, 0)), ((10, 0, 0), (10, 5, 0)))):
            doc.addObject("Part::Feature", "Line%d" % i).Shape = Part.makeLine(a, b)
        mod.DxfDraftPostProcessor(doc, set(doc.Objects) - before, 2).run()

    mod.DxfDraftPostProcessor = DxfDraftPostProcessor
    mod.insert = insert
    return mod


class TestDxfOneUndoStep(unittest.TestCase):
    """T2-9 : « Importer » (une transaction CAM2027) puis Ctrl+Z : tout l'import disparaît en une étape, y
    compris ce qui est fait après le post-traitement de Draft (traits réunis)."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("N5DxfUndo")
        self.doc.UndoMode = 1  # en console, l'annulation est coupée par défaut
        self.grp = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Draft")
        self.saved = self.grp.GetBool("dxfShowDialog", True)
        self.real = sys.modules.get("importDXF")
        self.gui = FreeCAD.GuiUp
        FreeCAD.GuiUp = True
        fd, self.path = tempfile.mkstemp(suffix=".dxf")
        os.close(fd)

    def tearDown(self):
        FreeCAD.GuiUp = self.gui
        if self.real is not None:
            sys.modules["importDXF"] = self.real
        else:
            sys.modules.pop("importDXF", None)
        self.grp.SetBool("dxfShowDialog", self.saved)
        FreeCAD.closeDocument(self.doc.Name)
        os.remove(self.path)

    def _import(self, nested):
        sys.modules["importDXF"] = _fake_import_dxf(nested)
        doc = self.doc
        with undo.transaction(doc, "Import model / drawing"):
            res = importers.import_file(doc, self.path)
            doc.addObject("Part::Feature", "AfterImport")  # comme les calques notés après l'import
        return res

    def test_one_step_with_nested_draft_transaction(self):
        res = self._import(nested=True)
        self.assertEqual(res.kind, "vector")
        names = [o.Name for o in self.doc.Objects]
        self.assertIn("AfterImport", names)
        self.assertEqual(self.doc.UndoCount, 1, list(self.doc.UndoNames))
        self.doc.undo()
        self.assertEqual([o.Name for o in self.doc.Objects], [])
        self.doc.redo()
        self.assertEqual(sorted(o.Name for o in self.doc.Objects), sorted(names))

    def test_one_step_without_nested_transaction(self):
        self._import(nested=False)
        self.assertEqual(self.doc.UndoCount, 1, list(self.doc.UndoNames))
        self.doc.undo()
        self.assertEqual([o.Name for o in self.doc.Objects], [])


def _cyl(base, axis_rotation, radius, height):
    """Brut « cylindre » de FreeCAD vu par ``modelplace.round_stock`` (mêmes propriétés)."""
    return types.SimpleNamespace(Radius=radius, Height=height, Placement=FreeCAD.Placement(base, axis_rotation))


class TestRoundStockOverflow(unittest.TestCase):
    """Import dans un brut rond : la boîte englobante ne dit rien des coins hors du cylindre (vu en échec dans
    ``n5-import-round-stock`` : « le modèle tient dans le brut » pour une plaque de 50 × 50 dans un Ø 60)."""

    def setUp(self):
        from cam2027.project import modelplace

        self.mp = modelplace
        V = FreeCAD.Vector
        self.cyl = modelplace.round_stock(_cyl(V(0, 0, -30), FreeCAD.Rotation(), 30.0, 30.0))
        # brut du 4e axe : cylindre d'axe X (Z du cylindre tourné vers +X), centre de l'axe A en (Y 0, Z 0)
        self.cyl_x = modelplace.round_stock(_cyl(V(-50, 0, 0), FreeCAD.Rotation(V(0, 1, 0), 90), 20.0, 100.0))

    def test_exact_bounds(self):
        b = self.mp.round_stock_bounds(self.cyl)
        self.assertEqual(tuple(round(b[k], 9) for k in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")),
                         (-30, 30, -30, 30, -30, 0))
        b = self.mp.round_stock_bounds(self.cyl_x)
        self.assertEqual(tuple(round(b[k], 9) for k in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")),
                         (-50, 50, -20, 20, -20, 20))

    def test_square_plate_corners(self):
        import Part

        V = FreeCAD.Vector
        plate = Part.makeBox(50, 50, 10, V(-25, -25, -10))
        pts = [v.Point for v in plate.Vertexes]
        over = self.mp.overflow_round(plate.BoundBox, pts, self.cyl)
        self.assertAlmostEqual(over["r"], 25 * 2 ** 0.5 - 30, places=9)  # 5,355 mm dans chaque coin
        self.assertEqual([k for k, v in over.items() if v], ["r"])
        small = Part.makeBox(40, 40, 10, V(-20, -20, -10))  # coins à 28,28 mm : dedans
        self.assertEqual(self.mp.overflow_round(small.BoundBox, [v.Point for v in small.Vertexes], self.cyl)["r"], 0.0)
        high = Part.makeBox(10, 10, 10, V(-5, -5, -7))  # 3 mm au-dessus du dessus
        over = self.mp.overflow_round(high.BoundBox, [v.Point for v in high.Vertexes], self.cyl)
        self.assertAlmostEqual(over["z+"], 3.0, places=9)
        self.assertEqual(over["r"], 0.0)

    def test_rotary_bar(self):
        import Part

        V = FreeCAD.Vector
        bar = Part.makeBox(120, 30, 30, V(-60, -15, -15))  # 10 mm de trop à chaque bout, coins à 21,2 mm de l'axe
        over = self.mp.overflow_round(bar.BoundBox, [v.Point for v in bar.Vertexes], self.cyl_x)
        self.assertAlmostEqual(over["x-"], 10.0, places=9)
        self.assertAlmostEqual(over["x+"], 10.0, places=9)
        self.assertAlmostEqual(over["r"], 15 * 2 ** 0.5 - 20, places=9)

    def test_red_triangles(self):
        import Mesh
        import Part

        V = FreeCAD.Vector
        plate = Part.makeBox(50, 50, 10, V(-25, -25, -10))
        mesh = Mesh.Mesh([[V(*p) for p in tri] for tri in
                          [[pts[a], pts[b], pts[c]] for pts, tris in [plate.tessellate(0.1)] for a, b, c in tris]])
        red = self.mp.overflow_mesh_round(mesh, self.cyl)
        self.assertGreater(red.CountFacets, 0)
        # seulement les coins : aire du dessus hors du disque = 2500 - aire de (carré ∩ disque R30), ~ 140 mm² ;
        # vu en échec : tout le dessus (2 triangles à cheval) était rouge, 2500 mm²
        top = sum(f.Area for f in red.Facets if abs(f.Normal.z) > 0.99 and f.Points[0][2] > -1e-6)
        import math

        segment = 900 * math.acos(25 / 30.0) - 25 * math.sqrt(900 - 625)  # disque au-delà de x = 25
        inside = math.pi * 900 - 4 * segment  # carré ∩ disque (les 4 segments ne se recouvrent pas)
        self.assertAlmostEqual(top, 2500 - inside, delta=0.05 * (2500 - inside))
        inside = Mesh.Mesh([[V(-1, -1, -5), V(1, -1, -5), V(0, 1, -5)]])
        self.assertEqual(self.mp.overflow_mesh_round(inside, self.cyl).CountFacets, 0)

    def test_placement_centred_on_the_axis(self):
        """Centrage sur l'axe exact, pas sur la boîte d'OpenCascade (décalée de 0,05 mm, vu dans le scénario)."""
        import Part

        V = FreeCAD.Vector
        box = Part.makeBox(20, 20, 5).BoundBox
        loose = {"xmin": 0.05, "xmax": 60.0, "ymin": 0.01, "ymax": 59.99, "zmin": -30.0, "zmax": 0.0}
        cyl = self.mp.round_stock(_cyl(V(30, 30, -30), FreeCAD.Rotation(), 30.0, 30.0))
        spec = {"center": True, "stock_bounds": self.mp.round_stock_bounds(cyl)}
        _m, info = self.mp.placement_matrix(box, spec, loose)
        self.assertAlmostEqual((info["box"].XMin + info["box"].XMax) / 2, 30.0, places=9)
        self.assertAlmostEqual((info["box"].YMin + info["box"].YMax) / 2, 30.0, places=9)

    def test_not_round(self):
        self.assertIsNone(self.mp.round_stock(types.SimpleNamespace(Placement=FreeCAD.Placement())))


if __name__ == "__main__":
    unittest.main()
