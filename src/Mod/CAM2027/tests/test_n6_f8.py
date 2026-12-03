# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, F8 : Fraiz figé après la suppression d'une finition 4 axes générée (carpe koï, 1,15 M triangles).

Cause mesurée : pas la suppression, la copie de secours (``Projet.FCStd`` de 356 Mo, ~1 min 40 d'interface figée).
Son contenu : ``Carpes_Koi_V3_D29_L200_surface.Shape.brp`` = 1 365 Mo (333 Mo compressés), les faces de la surface
3D du maillage. Le reste : aperçu du parcours 33 Mo, ``Document.xml`` 17 Mo, triangles du maillage 35 Mo.

Correctif : au-delà de ``importers.LIGHT_SURFACE_MIN_FACETS`` triangles, les faces de la surface ne sont plus
enregistrées ; ses triangles le sont (binaire, 30 fois moins) et les faces sont reconstruites à l'ouverture."""

import os
import shutil
import tempfile
import time
import unittest
import zipfile

import FreeCAD
import Part

V = FreeCAD.Vector


def _open_stl(path, n=30, cell=1.0):
    """Grille ouverte (surface 3D) de ``2 n²`` triangles, bosselée."""
    import math

    import Mesh

    tris = []
    z = lambda i, j: 2.0 + math.sin(i * 0.3) * math.cos(j * 0.2)  # noqa: E731
    for i in range(n):
        for j in range(n):
            a, b = V(i * cell, j * cell, z(i, j)), V((i + 1) * cell, j * cell, z(i + 1, j))
            c, d = V((i + 1) * cell, (j + 1) * cell, z(i + 1, j + 1)), V(i * cell, (j + 1) * cell, z(i, j + 1))
            tris += [[a, b, c], [a, c, d]]
    Mesh.Mesh(tris).write(path)
    return 2 * n * n


class TestLightSurface(unittest.TestCase):
    """Faces de la surface d'un gros maillage absentes du fichier, reconstruites à l'ouverture."""

    def setUp(self):
        from cam2027.project import importers

        self.tmp = tempfile.mkdtemp(prefix="f8-light-")
        self.importers = importers
        self.saved_min = getattr(importers, "LIGHT_SURFACE_MIN_FACETS", None)
        importers.LIGHT_SURFACE_MIN_FACETS = 500  # « gros maillage » à l'échelle du test

    def tearDown(self):
        if self.saved_min is None:
            del self.importers.LIGHT_SURFACE_MIN_FACETS
        else:
            self.importers.LIGHT_SURFACE_MIN_FACETS = self.saved_min
        for name in list(FreeCAD.listDocuments()):
            if name.startswith("F8Light"):
                FreeCAD.closeDocument(name)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _project(self, name):
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        stl = os.path.join(self.tmp, "bumps.stl")
        count = _open_stl(stl)
        proj = Project.create(name, starter_library())
        res = proj.import_model(stl, label="Bumps")
        self.assertEqual(res.kind, "surface")
        surface = res.objects[0]
        proj.create_job([surface], stock={"kind": "box", "length": 40.0, "width": 40.0, "height": 6.0,
                                          "origin": [-5.0, -5.0, -1.0]})
        return proj, surface, count

    def test_faces_not_saved_and_rebuilt_on_open(self):
        from cam2027.project.project import Project

        proj, surface, count = self._project("F8Light")
        surface.Placement = FreeCAD.Placement(V(1.5, -2.0, 0.25), FreeCAD.Rotation(V(0, 0, 1), 3.0))
        proj.doc.recompute()
        placement = surface.Placement
        faces, area = surface.Shape.countElement("Face"), surface.Shape.Area
        bound = surface.Shape.BoundBox
        self.assertEqual(faces, count)
        clone = proj.surface_models()[0]
        clone_area = clone.Shape.Area
        path = os.path.join(self.tmp, "light.FCStd")
        proj.save(path)
        names = [i.filename for i in zipfile.ZipFile(path).infolist()]
        sname = surface.Name
        self.assertFalse([n for n in names if n.startswith(sname + ".Shape")], names)
        self.assertFalse([n for n in names if n.startswith(clone.Name + ".")], names)
        proj.close()

        again = Project.open(path)
        surf = again.doc.getObject(sname)
        self.assertEqual(surf.Shape.countElement("Face"), faces)
        self.assertAlmostEqual(surf.Shape.Area, area, places=6)
        self.assertTrue(surf.Placement.isSame(placement, 1e-9), (surf.Placement, placement))
        self.assertAlmostEqual(surf.Shape.BoundBox.XMin, bound.XMin, places=6)
        self.assertAlmostEqual(surf.Shape.BoundBox.ZMax, bound.ZMax, places=6)
        self.assertNotIn("Touched", surf.State)
        clone = again.surface_models()[0]
        self.assertAlmostEqual(clone.Shape.Area, clone_area, places=6)
        self.assertNotIn("Touched", clone.State)
        again.doc.recompute()
        self.assertEqual(surf.Shape.countElement("Face"), faces)
        again.save()  # enregistré de nouveau : toujours sans les faces, et rouvrable
        names = [i.filename for i in zipfile.ZipFile(path).infolist()]
        self.assertFalse([n for n in names if n.startswith(sname + ".Shape")], names)
        again.close()
        third = Project.open(path)
        self.assertEqual(third.doc.getObject(sname).Shape.countElement("Face"), faces)
        third.close()

    def test_small_mesh_still_saved(self):
        """Sous le seuil : la forme reste enregistrée (rien à reconstruire)."""
        self.importers.LIGHT_SURFACE_MIN_FACETS = 10 ** 6
        proj, surface, _count = self._project("F8LightSmall")
        path = os.path.join(self.tmp, "small.FCStd")
        proj.save(path)
        names = [i.filename for i in zipfile.ZipFile(path).infolist()]
        self.assertTrue({"%s.Shape.brp" % surface.Name, "%s.Shape.bin" % surface.Name} & set(names), names)  # [G3] binaire
        proj.close()

    def test_file_much_smaller(self):
        """Même projet : fichier allégé bien plus petit que celui qui garde les faces."""
        sizes = []
        for limit, name in ((10 ** 6, "F8LightFull"), (500, "F8LightLight")):
            self.importers.LIGHT_SURFACE_MIN_FACETS = limit
            proj, _surface, _count = self._project(name)
            path = os.path.join(self.tmp, name + ".FCStd")
            proj.save(path)
            sizes.append(sum(i.file_size for i in zipfile.ZipFile(path).infolist()))
            proj.close()
        self.assertLess(sizes[1], sizes[0] / 3.0, sizes)

    def test_flipped_copy_shares_the_faces(self):
        """Copie retournée du recto-verso : pas enregistrée une deuxième fois, remise à l'ouverture."""
        from cam2027.project import twosided

        proj, surface, count = self._project("F8LightFlip")
        bb = surface.Shape.BoundBox
        copy = twosided._flipped_copy(proj.doc, surface, "X", (bb.Center.x, bb.Center.y, bb.Center.z))
        proj.doc.recompute()
        placement, area = copy.Placement, copy.Shape.Area
        path = os.path.join(self.tmp, "flip.FCStd")
        proj.save(path)
        names = [i.filename for i in zipfile.ZipFile(path).infolist()]
        cname = copy.Name
        self.assertFalse([n for n in names if n.startswith(cname + ".Shape")], names)
        self.assertEqual(len([n for n in names if n.startswith("MeshKernel")]), 3, names)  # 2 maillages + 1 surface
        proj.close()
        from cam2027.project.project import Project

        again = Project.open(path)
        copy = again.doc.getObject(cname)
        self.assertEqual(copy.Shape.countElement("Face"), count)
        self.assertAlmostEqual(copy.Shape.Area, area, places=6)
        self.assertTrue(copy.Placement.isSame(placement, 1e-9), (copy.Placement, placement))
        again.close()


class TestRebuildWorkers(unittest.TestCase):
    """Reconstruction à l'ouverture par les processus de calcul de l'import (``parallel_surface``, F5) s'ils sont
    là ; leur échec n'est jamais repris en série ni relancé seul (retours nuit 6, point 9)."""

    def setUp(self):
        import sys
        import types

        from cam2027.project import importers

        self.importers = importers
        self.saved_min = importers.LIGHT_SURFACE_MIN_FACETS
        importers.LIGHT_SURFACE_MIN_FACETS = 500
        self.tmp = tempfile.mkdtemp(prefix="f8-workers-")
        # cache des surfaces (P2) propre à ce test, vide : sinon une entrée laissée par une suite précédente dans le
        # cache du profil sert la surface sans les processus de calcul et ce test ne vérifie plus rien
        self.saved_cache = importers.SURFACE_CACHE_ROOT
        importers.SURFACE_CACHE_ROOT = os.path.join(self.tmp, "surface-cache")
        self.name = "cam2027.project.parallel_surface"
        self.saved_mod = sys.modules.get(self.name)
        fake = types.ModuleType(self.name)
        fake.calls = []
        self.fake = fake
        sys.modules[self.name] = fake
        import cam2027.project as pkg

        self.saved_attr = getattr(pkg, "parallel_surface", None)
        pkg.parallel_surface = fake

    def tearDown(self):
        import sys

        import cam2027.project as pkg

        self.importers.LIGHT_SURFACE_MIN_FACETS = self.saved_min
        self.importers.SURFACE_CACHE_ROOT = self.saved_cache
        if self.saved_mod is None:
            sys.modules.pop(self.name, None)
        else:
            sys.modules[self.name] = self.saved_mod
        if self.saved_attr is None:
            if hasattr(pkg, "parallel_surface"):
                del pkg.parallel_surface
        else:
            pkg.parallel_surface = self.saved_attr
        for name in list(FreeCAD.listDocuments()):
            if name.startswith("F8Work"):
                FreeCAD.closeDocument(name)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _saved(self, name):
        import Mesh

        stl = os.path.join(self.tmp, "bumps.stl")
        _open_stl(stl)
        doc = FreeCAD.newDocument(name)
        mesh = doc.addObject("Mesh::Feature", "bumps")
        mesh.Mesh = Mesh.Mesh(stl)
        self.fake.surface = lambda m, tol: None  # import : en série
        surface = self.importers.mesh_to_surface(doc, mesh)
        faces = surface.Shape.countElement("Face")
        path = os.path.join(self.tmp, name + ".FCStd")
        doc.saveAs(path)
        sname = surface.Name
        FreeCAD.closeDocument(doc.Name)
        return path, sname, faces

    def test_rebuilt_by_the_workers(self):
        path, sname, faces = self._saved("F8WorkA")
        importers = self.importers

        def workers(mesh, tol):
            self.fake.calls.append((mesh.CountFacets, tol))
            points, facets = mesh.Topology
            return importers._surface_from_topology(points, facets, tol)

        self.fake.surface = workers
        doc = FreeCAD.openDocument(path)
        surf = doc.getObject(sname)
        self.assertTrue(importers.restore_light_surface(surf))
        self.assertEqual(self.fake.calls, [(faces, importers.MESH_SURFACE_TOLERANCE)])
        self.assertEqual(surf.Shape.countElement("Face"), faces)

    def test_worker_failure_not_rebuilt_in_series_nor_retried(self):
        path, sname, _faces = self._saved("F8WorkB")

        class WorkerFailure(Exception):
            pass

        def failing(mesh, tol):
            self.fake.calls.append(1)
            raise WorkerFailure("a worker process stopped with exit code 1")

        self.fake.surface = failing
        doc = FreeCAD.openDocument(path)
        surf = doc.getObject(sname)
        self.assertFalse(self.importers.restore_light_surface(surf))
        self.assertTrue(surf.Shape.isNull())
        self.assertFalse(self.importers.restore_light_surface(surf))  # pas relancé à chaque rafraîchissement
        self.assertEqual(self.fake.calls, [1])


class TestDeleteGenerated4Axis(unittest.TestCase):
    """Supprimer une finition 4 axes générée (gros parcours) : immédiat."""

    def test_delete_is_fast(self):
        from cam2027.project import rotary
        from tests.test_rot_k1 import box_project

        proj, asm, ball = box_project("F8 delete", size=(60.0, 10.0, 10.0))
        self.addCleanup(proj.close)
        op, _rec = rotary.add_operation(proj, "rotary4_finish", "Finish", asm.id, ball.presets[0].id,
                                        params={"stepover": 0.25, "sample": 0.25, "tilt": False})
        rotary.generate(proj, op)
        lines = len(op.Gcode)
        self.assertGreater(lines, 20000)
        name = op.Name
        t = time.process_time()  # temps de calcul : indépendant des autres processus de la machine
        proj.remove_operation(op)
        proj.doc.recompute()
        took = time.process_time() - t
        self.assertIsNone(proj.doc.getObject(name))
        self.assertIsNone(proj.doc.getObject(name + "_Preview"))
        FreeCAD.Console.PrintMessage("F8 delete: %d G-code lines removed in %.3f s\n" % (lines, took))
        self.assertLess(took, 1.0)
