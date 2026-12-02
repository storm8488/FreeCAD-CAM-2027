# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, P2 (C108) : cache sur disque des faces des surfaces allégées [F8] reconstruites à l'ouverture.

La carpe koï (1,15 M triangles) : ~20 s de reconstruction par les processus [F5] à chaque ouverture. Les fichiers
des blocs écrits par les processus sont gardés dans ``<projet>.fraiz-cache`` à côté du projet, avec l'empreinte du
maillage, la tolérance et la version du format ; rouvert, la surface est relue de là."""

import os
import shutil
import tempfile
import time
import unittest

import FreeCAD

V = FreeCAD.Vector


def _grid_mesh(n, lift=0.0):
    """Grille bosselée de ``2 n²`` triangles."""
    import math

    import Mesh

    tris = []
    z = lambda i, j: 2.0 + lift + math.sin(i * 0.3) * math.cos(j * 0.2)  # noqa: E731
    for i in range(n):
        for j in range(n):
            a, b = V(i, j, z(i, j)), V(i + 1, j, z(i + 1, j))
            c, d = V(i + 1, j + 1, z(i + 1, j + 1)), V(i, j + 1, z(i, j + 1))
            tris += [[a, b, c], [a, c, d]]
    return Mesh.Mesh(tris)


def _signature(shape):
    import numpy

    pts = numpy.array([(v.X, v.Y, v.Z) for v in shape.Vertexes]).round(9)
    pts = numpy.unique(pts, axis=0)
    return shape.countElement("Face"), round(shape.Area, 6), pts.tobytes()


class _Base(object):
    N = 60  # 7 200 triangles : deux blocs, construits en série

    def setUp(self):
        from cam2027.project import importers

        self.importers = importers
        self.tmp = tempfile.mkdtemp(prefix="p2-cache-")
        self.saved_tol = importers.MESH_SURFACE_TOLERANCE
        self.saved_rebuild = importers._rebuild_shape
        self.rebuilds = []

        def counting(mesh, keep=None):
            self.rebuilds.append(mesh.CountFacets)
            return self.saved_rebuild(mesh, keep=keep)

        importers._rebuild_shape = counting

    def tearDown(self):
        self.importers.MESH_SURFACE_TOLERANCE = self.saved_tol
        self.importers._rebuild_shape = self.saved_rebuild
        for name in list(FreeCAD.listDocuments()):
            if name.startswith("P2Cache"):
                FreeCAD.closeDocument(name)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _save(self, name, mesh):
        doc = FreeCAD.newDocument(name)
        obj = doc.addObject("Part::Feature", "Bumps_surface")
        self.importers.make_light_surface(obj, mesh=mesh)
        path = os.path.join(self.tmp, name + ".FCStd")
        doc.saveAs(path)
        FreeCAD.closeDocument(doc.Name)
        return path

    def _open(self, path):
        """Rouvert, surface remise : (forme, secondes)."""
        doc = FreeCAD.openDocument(path)
        surf = doc.getObject("Bumps_surface")
        start = time.perf_counter()
        self.assertTrue(self.importers.restore_light_surface(surf))
        took = time.perf_counter() - start
        shape = surf.Shape.copy()
        FreeCAD.closeDocument(doc.Name)
        return shape, took

    def _cache(self, path):
        return os.path.splitext(path)[0] + ".fraiz-cache"


class TestSurfaceCacheSmall(_Base, unittest.TestCase):

    def test_reopen_reads_the_cache(self):
        path = self._save("P2CacheA", _grid_mesh(self.N))
        fresh, _ = self._open(path)
        self.assertEqual(len(self.rebuilds), 1)
        self.assertTrue(os.path.isdir(self._cache(path)))
        cached, _ = self._open(path)
        self.assertEqual(len(self.rebuilds), 1)  # relue du cache
        self.assertEqual(_signature(cached), _signature(fresh))
        self.assertEqual(os.listdir(self.tmp).count("P2CacheA.FCStd"), 1)

    def test_changed_mesh_rebuilt(self):
        path = self._save("P2CacheB", _grid_mesh(self.N))
        first, _ = self._open(path)
        doc = FreeCAD.openDocument(path)
        surf = doc.getObject("Bumps_surface")
        self.importers.make_light_surface(surf, mesh=_grid_mesh(self.N, lift=0.5))
        doc.save()
        FreeCAD.closeDocument(doc.Name)
        before = len(self.rebuilds)
        second, _ = self._open(path)
        self.assertEqual(len(self.rebuilds), before + 1)
        self.assertAlmostEqual(second.BoundBox.ZMax, first.BoundBox.ZMax + 0.5, places=5)
        self.assertEqual(len(os.listdir(self._cache(path))), 1)  # ancien cache remplacé

    def test_corrupt_or_missing_cache_rebuilt(self):
        path = self._save("P2CacheC", _grid_mesh(self.N))
        fresh, _ = self._open(path)
        entry = os.path.join(self._cache(path), os.listdir(self._cache(path))[0])
        data = os.path.join(entry, "b000000.bin")
        with open(data, "r+b") as fp:  # tronqué
            fp.truncate(os.path.getsize(data) // 2)
        again, _ = self._open(path)
        self.assertEqual(len(self.rebuilds), 2)
        self.assertEqual(_signature(again), _signature(fresh))
        entry = os.path.join(self._cache(path), os.listdir(self._cache(path))[0])
        os.remove(os.path.join(entry, "b000000.bin"))  # absent
        self._open(path)
        self.assertEqual(len(self.rebuilds), 3)
        entry = os.path.join(self._cache(path), os.listdir(self._cache(path))[0])
        with open(os.path.join(entry, "manifest.json"), "w") as fp:  # illisible
            fp.write("{not json")
        self._open(path)
        self.assertEqual(len(self.rebuilds), 4)
        self._open(path)
        self.assertEqual(len(self.rebuilds), 4)  # cache réécrit

    def test_tolerance_change_rebuilt(self):
        path = self._save("P2CacheD", _grid_mesh(self.N))
        self._open(path)
        self.importers.MESH_SURFACE_TOLERANCE = self.saved_tol * 1.5
        self._open(path)
        self.assertEqual(len(self.rebuilds), 2)

    def test_unwritable_folder_still_opens(self):
        path = self._save("P2CacheE", _grid_mesh(self.N))
        with open(self._cache(path), "w") as fp:  # un fichier à la place du dossier : cache impossible
            fp.write("x")
        shape, _ = self._open(path)
        self.assertGreater(shape.countElement("Face"), 0)
        self._open(path)
        self.assertEqual(len(self.rebuilds), 2)


class TestSurfaceCacheParallel(_Base, unittest.TestCase):
    """Maillage moyen (105 800 triangles) : construit par les processus, leurs fichiers gardés."""

    N = 230

    def test_workers_files_kept_and_reopen_faster(self):
        from cam2027.project import parallel_surface

        if parallel_surface._python() is None or (os.cpu_count() or 2) < 3:
            self.skipTest("parallel workers unavailable")
        path = self._save("P2CacheP", _grid_mesh(self.N))
        fresh, t_build = self._open(path)
        entry = os.path.join(self._cache(path), os.listdir(self._cache(path))[0])
        self.assertGreater(len([n for n in os.listdir(entry) if n.endswith(".bin")]), 1)  # fichiers des processus
        cached, t_cache = self._open(path)
        self.assertEqual(len(self.rebuilds), 1)
        self.assertEqual(_signature(cached), _signature(fresh))
        FreeCAD.Console.PrintMessage("P2 cache: rebuild %.2f s, cache %.2f s\n" % (t_build, t_cache))
        self.assertLess(t_cache, t_build)


if __name__ == "__main__":
    unittest.main()
