# SPDX-License-Identifier: LGPL-2.1-or-later
"""[T4] Nuit 3 : performance. Faces du panneau (``sheet.nested_faces``) : mêmes faces, même ordre que
``FaceMakerBullseye``, sans ses 20-35 s sur un dessin tracé de 186 contours."""

import os
import time
import unittest

import FreeCAD
import Part

from cam2027.project import sheet as sheetmod

V = FreeCAD.Vector
DRAGON_PNG = os.path.join(os.path.expanduser("~"), "Downloads", "Nano Banana-2026-10-10-21-02-54.png")


def square(x, y, size, z=0.0, ccw=True):
    pts = [V(x, y, z), V(x + size, y, z), V(x + size, y + size, z), V(x, y + size, z)]
    if not ccw:
        pts.reverse()
    return Part.makePolygon(pts + [pts[0]])


def circle(x, y, r, z=0.0):
    return Part.Wire(Part.makeCircle(r, V(x, y, z)))


def signature(shape):
    """Faces dans l'ordre : aire, nombre de contours, boîte, sens de la normale."""
    return [(round(f.Area, 6), len(f.Wires), tuple(round(v, 6) for v in (f.BoundBox.XMin, f.BoundBox.YMin,
                                                                          f.BoundBox.XMax, f.BoundBox.YMax)),
             round(f.normalAt(0, 0).z, 6)) for f in shape.Faces]


class TestNestedFaces(unittest.TestCase):
    def assertLikeBullseye(self, wires):
        ref = Part.makeFace(wires, "Part::FaceMakerBullseye")
        got = sheetmod.nested_faces(wires)
        self.assertIsNotNone(got)
        self.assertEqual(signature(got), signature(ref))
        return got

    def test_three_levels_and_islands(self):
        """Carré, trou, îlot dans le trou, trou dans l'îlot ; deux pièces séparées ; cercles ; sens mélangés."""
        wires = [square(0, 0, 100), square(10, 10, 80, ccw=False), square(20, 20, 60), square(30, 30, 10),
                 circle(70, 70, 5), square(200, 0, 30, ccw=False), circle(215, 15, 6), circle(300, 300, 20),
                 square(5, 90, 3), square(150, 150, 1)]
        got = self.assertLikeBullseye(wires)
        self.assertEqual(len(got.Faces), 5)  # carré à (5, 90) : un trou de l'extérieur

    def test_letters_offset_in_z(self):
        """Contours plans à Z = -3 (dessin posé plus bas) : faces au même Z, normale vers le haut."""
        wires = [square(0, 0, 20, z=-3.0), square(5, 5, 4, z=-3.0), square(11, 11, 4, z=-3.0, ccw=False),
                 square(30, 0, 20, z=-3.0)]
        got = self.assertLikeBullseye(wires)
        self.assertAlmostEqual(got.BoundBox.ZMin, -3.0, places=9)

    def test_not_flat_falls_back(self):
        """Contours à des Z différents ou contour seul : ``None``, ``make_faces`` garde Bullseye."""
        self.assertIsNone(sheetmod.nested_faces([square(0, 0, 10), square(2, 2, 3, z=1.0)]))
        self.assertIsNone(sheetmod.nested_faces([square(0, 0, 10)]))

    def test_make_faces_document(self):
        """``make_faces`` sur un vecteur importé : une face par îlot, trous respectés."""
        doc = FreeCAD.newDocument("T4Faces")
        try:
            o = doc.addObject("Part::Feature", "Drawing")
            o.Shape = Part.makeCompound([square(0, 0, 50), square(10, 10, 30), square(20, 20, 10)])
            faces = sheetmod.make_faces(doc, [o])
            self.assertEqual(len(faces), 1)
            self.assertEqual(len(faces[0].Shape.Faces), 2)
            self.assertAlmostEqual(faces[0].Shape.Area, 2500 - 900 + 100, places=6)
        finally:
            FreeCAD.closeDocument(doc.Name)

    @unittest.skipUnless(os.path.exists(DRAGON_PNG), "dragon image not found")
    def test_traced_dragon_fast(self):
        """Dragon tracé (186 contours, 10 119 arêtes) : mêmes 26 faces, même ordre que Bullseye, en moins de 3 s
        (Bullseye : 20-36 s, interface figée à la création du panneau)."""
        from cam2027.project import bitmap

        wires = list(bitmap.loops_shape(bitmap.trace(DRAGON_PNG, 94.8)).Wires)
        t = time.time()
        got = sheetmod.nested_faces(wires)
        took = time.time() - t
        self.assertLess(took, 3.0)
        self.assertEqual(len(got.Faces), 26)
        self.assertEqual(signature(got), signature(Part.makeFace(wires, "Part::FaceMakerBullseye")))


class TestStatsPassedOnce(unittest.TestCase):
    def test_summary_and_state_with_given_stats(self):
        """Le panneau Projet lit les statistiques d'un parcours une fois et les passe au résumé et à l'état :
        mêmes résultats que lus par chacun."""
        import Path

        from cam2027.project import operations as opsmod

        doc = FreeCAD.newDocument("T4Stats")
        try:
            o = doc.addObject("Path::Feature", "Toolpath")
            o.Path = Path.Path([Path.Command("G0", {"Z": 5.0}), Path.Command("G1", {"X": 10.0, "Y": 2.0, "Z": -1.0, "F": 5.0}),
                                Path.Command("G1", {"X": 20.0, "Y": -3.0}), Path.Command("G0", {"Z": 5.0})])
            doc.recompute()
            st = opsmod.path_stats(o.Path, o)
            self.assertEqual(opsmod.toolpath_summary(o, st), opsmod.toolpath_summary(o))
            self.assertEqual(opsmod.compute_state(o, o, None, st), opsmod.compute_state(o, o, None))
            self.assertEqual(opsmod.compute_state(o, o, None, st), "computed")
        finally:
            FreeCAD.closeDocument(doc.Name)


if __name__ == "__main__":
    unittest.main()
