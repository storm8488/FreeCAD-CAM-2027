# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 5, correction C1 : import et placement.

- rouge d'un brut rond : seuls les triangles qui traversent la paroi sont découpés (constat 0) ;
- aperçu de la page d'import : indices des triangles sans fuite de pivy (constat 2) ;
- modèle entièrement sous le plan zéro, rejeté : aucun objet vide, message juste (constat 3) ;
- filtre du dialogue « Importer » : tous les formats importés (constat 4) ;
- projet enregistré : faces d'une surface de maillage une seule fois (constat 33) ;
- « est-ce un dessin ? » sans lister les arêtes d'une surface de maillage (constat 44).
"""

import ctypes
import ctypes.wintypes as W
import gc
import os
import shutil
import tempfile
import time
import unittest
import zipfile

import FreeCAD
import Part

V = FreeCAD.Vector


def _private_mb():
    class PMC(ctypes.Structure):
        _fields_ = [("cb", W.DWORD), ("PageFaultCount", W.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("a", ctypes.c_size_t), ("b", ctypes.c_size_t),
                    ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]

    c = PMC()
    c.cb = ctypes.sizeof(c)
    k, p = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
    k.GetCurrentProcess.restype = W.HANDLE
    p.GetProcessMemoryInfo.argtypes = [W.HANDLE, ctypes.c_void_p, W.DWORD]
    p.GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return c.PagefileUsage / 1e6


def _grid(size, cell, z=0.0):
    """Plaque carrée ``size`` centrée sur l'origine, au plan ``z``, en mailles de ``cell`` (2 triangles)."""
    import Mesh

    n = int(round(size / cell))
    lo = -size / 2.0
    tris = []
    for i in range(n):
        for j in range(n):
            x0, y0 = lo + i * cell, lo + j * cell
            a, b, c, d = V(x0, y0, z), V(x0 + cell, y0, z), V(x0 + cell, y0 + cell, z), V(x0, y0 + cell, z)
            tris += [[a, b, c], [a, c, d]]
    return Mesh.Mesh(tris)


class TestRoundOverflowRed(unittest.TestCase):
    """Constat 0 : plaque de 120 mm (288 triangles), brut rond d'axe X r=15 L=100 : 933 888 triangles rouges en
    31 à 40 s avant (les triangles entièrement dehors étaient redécoupés 6 fois)."""

    def setUp(self):
        from cam2027.project import modelplace

        self.mp = modelplace
        self.cyl = {"base": V(-50, 0, 0), "axis": V(1, 0, 0), "radius": 15.0, "length": 100.0}

    def test_plate_red_is_small_fast_and_exact(self):
        mesh = _grid(120.0, 10.0)
        self.assertEqual(mesh.CountFacets, 288)
        t = time.time()
        red = self.mp.overflow_mesh_round(mesh, self.cyl)
        elapsed = time.time() - t
        # dedans : |y| < 15 et -50 < x < 50, soit 100 × 30 ; le reste (14 400 - 3 000) est rouge
        self.assertAlmostEqual(red.Area, 14400.0 - 3000.0, delta=0.01 * 11400.0)
        self.assertLess(red.CountFacets, 20000)
        self.assertLess(elapsed, 5.0)

    def test_far_triangle_kept_whole_and_chord_cut(self):
        import Mesh

        far = Mesh.Mesh([[V(-40, 20, -5), V(40, 20, -5), V(0, 60, 5)]])  # tout au-delà du rayon : entier
        self.assertEqual(self.mp.overflow_mesh_round(far, self.cyl).CountFacets, 1)
        beyond = Mesh.Mesh([[V(60, -40, 0), V(90, 40, 0), V(70, 0, 30)]])  # au-delà d'un bout : entier
        self.assertEqual(self.mp.overflow_mesh_round(beyond, self.cyl).CountFacets, 1)
        # sommets dehors mais corde qui traverse le cylindre : découpé, la partie dedans n'est pas rouge
        chord = Mesh.Mesh([[V(0, -30, 0), V(0, 30, 0), V(10, 0, 40)]])
        red = self.mp.overflow_mesh_round(chord, self.cyl)
        self.assertGreater(red.CountFacets, 1)
        self.assertLess(red.Area, chord.Area - 10.0)

    def test_cap_stops_the_cutting(self):
        mesh = _grid(120.0, 10.0)
        red = self.mp.overflow_mesh_round(mesh, self.cyl, cap=2000)
        self.assertLess(red.CountFacets, 2000 * 4)
        # ceux qui traversent la paroi restent rouges entiers : un peu trop de rouge, jamais du rouge caché
        self.assertGreaterEqual(red.Area, 11400.0 - 1e-6)
        self.assertLess(red.Area, 11400.0 * 1.15)

    def test_cap_hides_nothing(self):
        """Relecture Astra : au plafond, de fines bandes à cheval sur la paroi dont le centre est dedans
        disparaissaient du rouge."""
        import Mesh

        cyl = {"base": V(0, 0, 0), "axis": V(0, 0, 1), "radius": 10.0, "length": 100.0}
        strips = []
        for k in range(200):
            z0, z1 = k * 0.5, k * 0.5 + 0.5
            strips.append([V(8, 0, z0), V(10.8, 0, z0), V(10.8, 0, z1)])
        red = self.mp.overflow_mesh_round(Mesh.Mesh(strips), cyl, cap=10)
        self.assertGreater(red.CountFacets, 0)


class TestPreviewIndices(unittest.TestCase):
    """Constat 2 : ``SoMFInt32.setValues`` de pivy ne rend pas le tableau converti (4 octets par indice : 12 Mo
    à chaque ouverture de la page d'import de la figurine)."""

    def test_faces_node_has_the_indices_and_does_not_leak(self):
        import Mesh
        from pivy import coin
        from cam2027.gui import importpage

        mesh = Mesh.createSphere(10.0, 30)
        p = object.__new__(importpage._Preview)
        p.coin = coin
        sep = p._faces(mesh, (0.3, 0.6, 0.9), 0.0)
        faces = [sep.getChild(i) for i in range(sep.getNumChildren()) if isinstance(sep.getChild(i), coin.SoIndexedFaceSet)][0]
        expected = []
        for a, b, c in mesh.Topology[1]:
            expected += [a, b, c, -1]
        self.assertEqual(faces.coordIndex.getNum(), len(expected))
        self.assertEqual([faces.coordIndex[i] for i in range(len(expected))], expected)

        class Big(object):  # 600 000 triangles : 2,4 millions d'indices (9,6 Mo perdus par appel avant)
            Topology = ([V(0, 0, 0), V(1, 0, 0), V(0, 1, 0)], [(0, 1, 2)] * 600000)

        p._faces(Big(), (0.3, 0.6, 0.9), 0.0)
        gc.collect()
        before = _private_mb()
        for _ in range(5):
            p._faces(Big(), (0.3, 0.6, 0.9), 0.0)
        gc.collect()
        self.assertLess((_private_mb() - before) / 5, 2.0)


class TestEverythingBelowZero(unittest.TestCase):
    """Constat 3 : modèle de Z -10 à 0, « rejeter ce qui est sous le plan zéro » au plan Z 0 (son dessus)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="c1-below-")
        self.doc = FreeCAD.newDocument("C1Below")

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _import(self, path):
        from cam2027.project import importers

        return importers.import_file(self.doc, path, matrix=FreeCAD.Matrix(), keep_above_z=0.0)

    def _check_nothing_left(self, res):
        texts = [str(w) for w in res.warnings]
        self.assertEqual(res.objects, [])
        self.assertTrue(any("below the zero plane" in t for t in texts), texts)
        self.assertFalse(any("no solid in" in t for t in texts), texts)
        left = [o.Name for o in self.doc.Objects
                if (hasattr(o, "Mesh") and o.TypeId.startswith("Mesh"))
                or (o.isDerivedFrom("Part::Feature") and o.Shape.isNull())]
        self.assertEqual(left, [])

    def test_closed_stl(self):
        import Mesh

        box = Part.makeBox(20, 20, 10, V(0, 0, -10))
        path = os.path.join(self.tmp, "cube_below.stl")
        Mesh.Mesh(box.tessellate(0.1)).write(path)
        self._check_nothing_left(self._import(path))

    def test_step(self):
        path = os.path.join(self.tmp, "box_below.step")
        Part.makeBox(20, 20, 10, V(0, 0, -10)).exportStep(path)
        self._check_nothing_left(self._import(path))

    def test_open_stl_top_face_on_the_plane(self):
        """Maillage ouvert de Z -10 à 0 : la coupe garde le dessus (dans le plan), rien au-dessus."""
        import Mesh

        pts, tris = Part.makeBox(20, 20, 10, V(0, 0, -10)).tessellate(0.1)
        path = os.path.join(self.tmp, "open_below.stl")
        Mesh.Mesh([[pts[a], pts[b], pts[c]] for a, b, c in tris][2:]).write(path)
        self._check_nothing_left(self._import(path))

    def test_unrelated_mesh_kept(self):
        """Relecture Astra : un maillage « Panel » du projet était supprimé avec « Panel_solid » vidé."""
        import Mesh

        panel = self.doc.addObject("Mesh::Feature", "Panel")
        panel.Mesh = Mesh.createBox(5, 5, 5)
        pts, tris = Part.makeBox(20, 20, 10, V(0, 0, -10)).tessellate(0.1)
        path = os.path.join(self.tmp, "Panel_solid.stl")
        Mesh.Mesh([[pts[a], pts[b], pts[c]] for a, b, c in tris][2:]).write(path)
        self._import(path)
        self.assertIsNotNone(self.doc.getObject("Panel"))

    def test_part_of_an_assembly_below(self):
        """Relecture Astra : une pièce sous le plan, une autre au-dessus : pas « tout le modèle »."""
        path = os.path.join(self.tmp, "two.step")
        Part.makeCompound([Part.makeBox(10, 10, 10, V(0, 0, -10)), Part.makeBox(10, 10, 10, V(20, 0, 0))]).exportStep(path)
        res = self._import(path)
        self.assertFalse(any("below the zero plane" in str(w) for w in res.warnings), [str(w) for w in res.warnings])
        self.assertTrue(any(not o.Shape.isNull() for o in res.objects if o.isDerivedFrom("Part::Feature")))

    def test_half_above_is_kept(self):
        path = os.path.join(self.tmp, "box_half.step")
        Part.makeBox(20, 20, 10, V(0, 0, -5)).exportStep(path)
        res = self._import(path)
        self.assertEqual(len(res.objects), 1)
        self.assertAlmostEqual(res.objects[0].Shape.Volume, 2000.0, places=3)
        self.assertFalse(any("below the zero plane" in str(w) for w in res.warnings))


class TestImportFilter(unittest.TestCase):
    """Constat 4 : .ply, .off et .ast s'importent, mais le dialogue « Importer » ne les proposait pas."""

    def test_every_imported_format_is_in_the_filter(self):
        from cam2027.project import importers, modelplace

        for ext in modelplace.MODEL_EXTENSIONS + (".svg", ".dxf"):
            self.assertIn(ext, importers.SUPPORTED_EXTENSIONS)
        self.assertNotIn("FCStd", importers.__doc__)


class _NoListShape(object):
    """Forme d'une surface de maillage dont les listes d'éléments ne doivent pas être construites."""

    def __getattr__(self, name):
        if name in ("Edges", "Faces", "Solids", "Vertexes", "Wires", "Shells"):
            raise AssertionError("Shape.%s listed" % name)
        raise AttributeError(name)

    def countElement(self, kind):
        return {"Face": 578258, "Edge": 1072005}.get(kind, 0)


class _FakeSurface(object):
    TypeId = "Part::Feature"
    Name = "figurine_surface"
    Label = "figurine"
    CAM2027MeshSurface = True
    Shape = _NoListShape()


class TestIsDrawingCheap(unittest.TestCase):
    """Constat 44 : ``Shape.Edges`` d'une surface de maillage (1 million d'arêtes, 28 s, 4 Go) à chaque
    opération ajoutée sur toute la pièce."""

    def test_mesh_surface_not_listed(self):
        from cam2027.project import sheet

        src = _FakeSurface()
        self.assertEqual(sheet.expand_drawing_base(None, "surface3d", [(src, [])]), [(src, [])])

    def test_vector_still_expanded(self):
        from cam2027.project import sheet

        doc = FreeCAD.newDocument("C1Vector")
        try:
            obj = doc.addObject("Part::Feature", "Drawing")
            obj.Shape = Part.Wire(Part.makePolygon([V(0, 0, 0), V(10, 0, 0), V(10, 10, 0)]))
            self.assertEqual(sheet.expand_drawing_base(doc, "profile", [(obj, [])]), [(obj, ["Edge1", "Edge2"])])
        finally:
            FreeCAD.closeDocument(doc.Name)


class TestSurfaceSavedOnce(unittest.TestCase):
    """Constat 33 : ``<nom>_surface.Shape.brp`` et ``Clone.Shape.brp`` (491 Mo chacun pour la figurine)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="c1-save-")

    def tearDown(self):
        for name in list(FreeCAD.listDocuments()):
            if name.startswith("C1Save"):
                FreeCAD.closeDocument(name)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_clone_shape_not_saved_and_back_on_open(self):
        import Mesh
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        sphere = os.path.join(self.tmp, "tray.stl")
        pts, tris = Part.makeBox(20, 20, 10, V(-10, -10, 0)).tessellate(0.1)
        Mesh.Mesh([[pts[a], pts[b], pts[c]] for a, b, c in tris][:-2]).write(sphere)  # ouvert : surface 3D
        proj = Project.create("C1Save", starter_library())
        res = proj.import_model(sphere, label="Tray")
        self.assertEqual(res.kind, "surface")
        surface = res.objects[0]
        proj.create_job([surface], stock={"kind": "box", "length": 30.0, "width": 30.0, "height": 15.0,
                                          "origin": [-15.0, -15.0, -1.0]})
        clone = proj.surface_models()[0]
        clone.Placement = FreeCAD.Placement(V(5, 0, 0), FreeCAD.Rotation())  # clone déplacé (relecture Astra)
        proj.doc.recompute()
        placement = clone.Placement
        faces, area = clone.Shape.countElement("Face"), clone.Shape.Area
        self.assertGreater(faces, 0)
        from cam2027.project import importers

        side_b = importers.surface_clone(surface).Name  # clone d'un autre job, comme la face B
        path = os.path.join(self.tmp, "c1save.FCStd")
        proj.save(path)
        names = [i.filename for i in zipfile.ZipFile(path).infolist()]
        self.assertTrue({"%s.Shape.brp" % surface.Name, "%s.Shape.bin" % surface.Name} & set(names), names)  # [G3] binaire
        self.assertFalse([n for n in names if n.startswith(clone.Name + ".")], names)
        proj.close()

        again = Project.open(path)
        clone = again.surface_models()[0]
        self.assertEqual(clone.Shape.countElement("Face"), faces)
        self.assertAlmostEqual(clone.Shape.Area, area, places=6)
        self.assertNotIn("Touched", clone.State)
        self.assertTrue(clone.Placement.isSame(placement, 1e-9), (clone.Placement, placement))
        other = again.doc.getObject(side_b)
        self.assertEqual(other.Shape.countElement("Face"), faces)  # autre job (face B) : remis aussi
        again.save()  # toujours une seule copie après un nouvel enregistrement
        names = [i.filename for i in zipfile.ZipFile(path).infolist()]
        self.assertFalse([n for n in names if n.startswith(clone.Name + ".")], names)
        again.close()

    def test_added_to_a_job_later(self):
        """Clone fait par ``add_models_to_job`` (``surface_clone``) : forme non enregistrée non plus."""
        import Mesh
        from cam2027.project import importers

        doc = FreeCAD.newDocument("C1SaveB")
        mesh = doc.addObject("Mesh::Feature", "dome")
        m = Mesh.createSphere(10.0, 20)
        m.trimByPlane(V(0, 0, 0), V(0, 0, -1))
        mesh.Mesh = m
        surface = importers.mesh_to_surface(doc, mesh)
        clone = importers.surface_clone(surface)
        self.assertIn("Transient", clone.getPropertyStatus("Shape"))
        self.assertFalse(clone.Shape.isNull())


if __name__ == "__main__":
    unittest.main()
