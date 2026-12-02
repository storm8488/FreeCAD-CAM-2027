# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, J2 (Astra V3) : dessin dans un projet 4 axes et poche sur la face d'un dessin.

C115 : projet rotatif avec ébauche 4 axes calculée ; dessiner un rectangle puis un cercle (onglet DESSINER) mettait
les opérations 4 axes en échec (« aucun parcours valide ») : les clones du dessin entrent dans le groupe Modèle du
job, l'empreinte 4 axes les comptait comme pièce (opération périmée, recalcul automatique) et le calcul les prenait
comme relief."""

import unittest

import FreeCAD

from tests.test_n6_f7_retool import _asm
from tests.test_rotary_dialog import _round_project


class TestDrawingKeepsRotaryOps(unittest.TestCase):
    def tearDown(self):
        for name in list(FreeCAD.listDocuments()):
            if name.lower().startswith("j2"):
                FreeCAD.closeDocument(name)

    def test_drawing_does_not_stale_rotary_rough(self):
        from cam2027.project import rotary, vectors

        proj, lib = _round_project("J2 draw")
        asm, preset, _t = _asm(lib, "6 mm flat end mill")
        op, _rec = rotary.add_operation(proj, "rotary4_rough", "Ébauche 4 axes", asm, preset,
                                        params={"stepover": 3.0, "sample": 1.0, "step_down": 3.0})
        proj.doc.recompute()
        before = proj.operation_state(op)
        self.assertIn(before, ("computed", "warning"))
        rec = proj.registry[op.Name]
        vectors.add_parametric(proj, "rectangle", "Rectangle", X=0.0, Y=0.0, Width=50.0, Height=30.0)
        vectors.add_parametric(proj, "circle", "Cercle", X=0.0, Y=0.0, Radius=20.0)
        proj.doc.recompute()
        self.assertFalse(rotary.is_stale4(proj, proj.registry[op.Name]),
                         "un dessin 2D rend l'ébauche 4 axes « à recalculer »")
        self.assertEqual(proj.operation_state(op), before)
        # recalcul après le dessin : même parcours, le dessin n'est pas un relief
        moves = len(op.Path.Commands)
        proj._generate_wrap(op)
        self.assertIn(proj.operation_state(op), ("computed", "warning"))
        self.assertEqual(len(op.Path.Commands), moves)
        self.assertEqual(rec.get("fp4"), proj.registry[op.Name].get("fp4"))


class TestPocketOnDrawingFace(unittest.TestCase):
    """C116 : poche avec « Cercle_Face » (ou le vecteur « Cercle ») sélectionné entier dans l'arbre : « rien à usiner
    trouvé automatiquement » ; la sélection entière était prise pour « toute la pièce » (géométrie automatique)."""

    def tearDown(self):
        for name in list(FreeCAD.listDocuments()):
            if name.lower().startswith("j2"):
                FreeCAD.closeDocument(name)

    def test_whole_drawing_face_is_the_pocket(self):
        from cam2027.project import operations, vectors

        proj, _lib = _round_project("J2 pocket")
        circle = vectors.add_parametric(proj, "circle", "Cercle", X=0.0, Y=0.0, Radius=20.0)
        face = proj.doc.getObject(circle.Name + "_Face")
        for picked in (face, circle):
            base = operations.drawing_faces(proj.doc, [(picked, [])])
            self.assertEqual([(o.Name, s) for o, s in base], [(face.Name, ["Face1"])])
            self.assertFalse(operations.whole_part_means_auto("offsetpocket", base))
        part = proj.job.Model.Group[0]
        self.assertEqual(operations.drawing_faces(proj.doc, [(part, [])]), [(part, [])])  # pièce 3D : inchangée


class TestBigDrawingStaysADrawing(unittest.TestCase):
    """Un dessin de plus de 5000 faces planes (texte détaillé, logo vectorisé) reste un dessin : hors du relief 4 axes
    et utilisable entier pour une poche ou une gravure (le critère ne dépend pas du nombre de faces)."""

    def tearDown(self):
        for name in list(FreeCAD.listDocuments()):
            if name.lower().startswith("j2"):
                FreeCAD.closeDocument(name)

    def test_drawing_with_many_faces(self):
        import Part

        from cam2027.project import operations, rotary

        proj, _lib = _round_project("J2 big drawing")
        faces = [Part.makePlane(0.5, 0.5, FreeCAD.Vector(i % 80, (i // 80) * 1.0, 0)) for i in range(5200)]
        logo = proj.doc.addObject("Part::Feature", "Logo")
        logo.Shape = Part.makeCompound(faces)
        proj.job.Model.addObject(logo)
        proj.doc.recompute()
        self.assertGreater(logo.Shape.countElement("Face"), 5000)
        names = [o.Name for o in rotary.part_objects(proj)]
        self.assertNotIn(logo.Name, names)  # pas du relief
        self.assertTrue(names)  # la pièce, elle, reste
        base = operations.drawing_faces(proj.doc, [(logo, [])])
        self.assertEqual(len(base[0][1]), logo.Shape.countElement("Face"))  # poche / gravure : toutes ses faces


if __name__ == "__main__":
    unittest.main()
