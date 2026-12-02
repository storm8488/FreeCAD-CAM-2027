# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, P2 (C108) : cache sur disque des faces des surfaces allégées [F8] reconstruites à l'ouverture.

La carpe koï (1,15 M triangles) : ~20 s de reconstruction par les processus [F5] à chaque ouverture. Les fichiers
des blocs écrits par les processus sont gardés dans le dossier de cache de Fraiz (dossier des données de
l'utilisateur, ``cache``), jamais à côté du projet, avec l'empreinte du maillage, la tolérance et la version du
format ; 2 Go au plus, les entrées utilisées le moins récemment retirées d'abord."""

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


def _size(folder):
    return sum(os.path.getsize(os.path.join(r, f)) for r, _d, fs in os.walk(folder) for f in fs)


class _Base(object):
    N = 60  # 7 200 triangles : deux blocs

    def setUp(self):
        from cam2027.project import importers

        self.importers = importers
        self.tmp = tempfile.mkdtemp(prefix="p2-cache-")
        self.projects = os.path.join(self.tmp, "projects")
        self.cache = os.path.join(self.tmp, "cache")
        os.makedirs(self.projects)
        self.saved = {k: getattr(importers, k, None) for k in
                      ("MESH_SURFACE_TOLERANCE", "SURFACE_CACHE_ROOT", "SURFACE_CACHE_MAX_BYTES")}
        importers.SURFACE_CACHE_ROOT = self.cache  # jamais le vrai dossier de l'utilisateur
        self.saved_rebuild = importers._rebuild_shape
        self.rebuilds = []

        def counting(mesh, keep=None):
            self.rebuilds.append(mesh.CountFacets)
            return self.saved_rebuild(mesh, keep=keep)

        importers._rebuild_shape = counting

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(self.importers, k, v)
        self.importers._rebuild_shape = self.saved_rebuild
        for name in list(FreeCAD.listDocuments()):
            if name.startswith("P2Cache"):
                FreeCAD.closeDocument(name)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _save(self, name, mesh):
        doc = FreeCAD.newDocument(name)
        obj = doc.addObject("Part::Feature", "Bumps_surface")
        self.importers.make_light_surface(obj, mesh=mesh)
        path = os.path.join(self.projects, name + ".FCStd")
        doc.saveAs(path)
        FreeCAD.closeDocument(doc.Name)
        return path

    def _open(self, path):
        """Rouvert, surface remise : sa forme."""
        doc = FreeCAD.openDocument(path)
        surf = doc.getObject("Bumps_surface")
        self.assertTrue(self.importers.restore_light_surface(surf))
        shape = surf.Shape.copy()
        FreeCAD.closeDocument(doc.Name)
        return shape

    def _entries(self):
        return sorted(n for n in os.listdir(self.cache) if not n.startswith(".")) if os.path.isdir(self.cache) else []


class TestSurfaceCacheSmall(_Base, unittest.TestCase):

    def test_reopen_reads_the_cache_and_nothing_next_to_the_project(self):
        path = self._save("P2CacheA", _grid_mesh(self.N))
        fresh = self._open(path)
        self.assertEqual(len(self.rebuilds), 1)
        self.assertEqual(len(self._entries()), 1)
        cached = self._open(path)
        self.assertEqual(len(self.rebuilds), 1)  # relue du cache
        self.assertEqual(_signature(cached), _signature(fresh))
        self.assertEqual(os.listdir(self.projects), ["P2CacheA.FCStd"])  # rien à côté du projet

    def test_default_folder_is_local_not_next_to_the_data(self):
        # règle changée à la demande de l'utilisateur (relecture P2) : %LOCALAPPDATA%\Fraiz\cache\<profil>, pas le
        # profil itinérant ; détail dans TestSurfaceCacheDefaultFolder
        self.importers.SURFACE_CACHE_ROOT = None
        root = os.path.normcase(os.path.abspath(self.importers._surface_cache_root()))
        self.assertNotEqual(root, os.path.normcase(os.path.abspath(os.path.join(FreeCAD.getUserAppDataDir(), "cache"))))
        self.assertIn(os.path.normcase(os.path.join("Fraiz", "cache")), root)

    def test_changed_mesh_rebuilt(self):
        path = self._save("P2CacheB", _grid_mesh(self.N))
        first = self._open(path)
        doc = FreeCAD.openDocument(path)
        surf = doc.getObject("Bumps_surface")
        self.importers.make_light_surface(surf, mesh=_grid_mesh(self.N, lift=0.5))
        doc.save()
        FreeCAD.closeDocument(doc.Name)
        second = self._open(path)
        self.assertEqual(len(self.rebuilds), 2)
        self.assertAlmostEqual(second.BoundBox.ZMax, first.BoundBox.ZMax + 0.5, places=5)

    def test_corrupt_or_missing_cache_rebuilt(self):
        path = self._save("P2CacheC", _grid_mesh(self.N))
        fresh = self._open(path)
        entry = os.path.join(self.cache, self._entries()[0])
        data = os.path.join(entry, "b000000.bin")
        with open(data, "r+b") as fp:  # tronqué
            fp.truncate(os.path.getsize(data) // 2)
        again = self._open(path)
        self.assertEqual(len(self.rebuilds), 2)
        self.assertEqual(_signature(again), _signature(fresh))
        entry = os.path.join(self.cache, self._entries()[0])
        os.remove(os.path.join(entry, "b000000.bin"))  # fichier absent
        self._open(path)
        self.assertEqual(len(self.rebuilds), 3)
        entry = os.path.join(self.cache, self._entries()[0])
        with open(os.path.join(entry, "manifest.json"), "w") as fp:  # illisible
            fp.write("{not json")
        self._open(path)
        self.assertEqual(len(self.rebuilds), 4)
        shutil.rmtree(os.path.join(self.cache, self._entries()[0]))  # entrée absente
        self._open(path)
        self.assertEqual(len(self.rebuilds), 5)
        self._open(path)
        self.assertEqual(len(self.rebuilds), 5)  # cache réécrit

    def test_tolerance_change_rebuilt(self):
        path = self._save("P2CacheD", _grid_mesh(self.N))
        self._open(path)
        self.importers.MESH_SURFACE_TOLERANCE = self.saved["MESH_SURFACE_TOLERANCE"] * 1.5
        self._open(path)
        self.assertEqual(len(self.rebuilds), 2)

    def test_unwritable_cache_still_opens(self):
        path = self._save("P2CacheE", _grid_mesh(self.N))
        with open(self.cache, "w") as fp:  # un fichier à la place du dossier : cache impossible
            fp.write("x")
        shape = self._open(path)
        self.assertGreater(shape.countElement("Face"), 0)
        self._open(path)
        self.assertEqual(len(self.rebuilds), 2)
        self.assertEqual(os.listdir(self.projects), ["P2CacheE.FCStd"])

    def test_size_cap_and_least_recently_used_evicted(self):
        a = self._save("P2CacheLA", _grid_mesh(self.N, lift=0.0))
        b = self._save("P2CacheLB", _grid_mesh(self.N, lift=1.0))
        c = self._save("P2CacheLC", _grid_mesh(self.N, lift=2.0))
        self._open(a)
        one = _size(self.cache)
        other = os.path.join(self.cache, "other")  # dossier d'autre chose dans ``cache`` : jamais retiré
        os.makedirs(other)
        with open(os.path.join(other, "keep.txt"), "w") as fp:
            fp.write("x")
        self.importers.SURFACE_CACHE_MAX_BYTES = int(2.5 * one)  # deux entrées au plus
        time.sleep(0.05)
        self._open(b)
        time.sleep(0.05)
        self._open(a)  # A relue : plus récente que B
        self.assertEqual(len(self.rebuilds), 2)
        time.sleep(0.05)
        self._open(c)  # B, la moins récemment utilisée, retirée
        self.assertEqual(len([n for n in self._entries() if n.startswith("surface-")]), 2)
        self.assertLessEqual(_size(self.cache) - 1, self.importers.SURFACE_CACHE_MAX_BYTES)
        self.assertTrue(os.path.isfile(os.path.join(other, "keep.txt")))
        self._open(a)
        self._open(c)
        self.assertEqual(len(self.rebuilds), 3)  # A et C gardées
        self._open(b)
        self.assertEqual(len(self.rebuilds), 4)  # B reconstruite

    def test_entry_larger_than_the_cap_not_kept(self):
        self.importers.SURFACE_CACHE_MAX_BYTES = 1000
        path = self._save("P2CacheF", _grid_mesh(self.N))
        self._open(path)
        self._open(path)
        self.assertEqual(len(self.rebuilds), 2)
        self.assertLessEqual(_size(self.cache) if os.path.isdir(self.cache) else 0, 1000)


class TestSurfaceCacheParallel(_Base, unittest.TestCase):
    """Construit par les processus (seuil abaissé : test court) : leurs fichiers gardés dans le cache."""

    N = 100  # 20 000 triangles : cinq blocs, deux fichiers

    def setUp(self):
        _Base.setUp(self)
        from cam2027.project import parallel_surface

        self.ps = parallel_surface
        self.saved_min_facets = parallel_surface.MIN_FACETS
        parallel_surface.MIN_FACETS = 1000

    def tearDown(self):
        self.ps.MIN_FACETS = self.saved_min_facets
        _Base.tearDown(self)

    def test_workers_files_kept(self):
        if self.ps._python() is None or (os.cpu_count() or 2) < 3:
            self.skipTest("parallel workers unavailable")
        path = self._save("P2CacheP", _grid_mesh(self.N))
        fresh = self._open(path)
        entry = os.path.join(self.cache, self._entries()[0])
        self.assertGreater(len([n for n in os.listdir(entry) if n.endswith(".bin")]), 1)  # fichiers des processus
        cached = self._open(path)
        self.assertEqual(len(self.rebuilds), 1)
        self.assertEqual(_signature(cached), _signature(fresh))
        self.assertEqual(os.listdir(self.projects), ["P2CacheP.FCStd"])


class TestSurfaceCacheDefaultFolder(unittest.TestCase):
    """Dossier par défaut : %LOCALAPPDATA%\\Fraiz\\cache\\<empreinte courte du dossier des données> (jamais le profil
    itinérant %APPDATA%, 2 Go de cache n'y ont pas leur place) ; un sous-dossier par profil (homes de test isolés)."""

    def test_default_root_is_local_and_per_profile(self):
        import unittest.mock

        import FreeCAD

        from cam2027.project import importers

        local = tempfile.mkdtemp()
        with unittest.mock.patch.object(importers, "SURFACE_CACHE_ROOT", None), \
                unittest.mock.patch.dict(os.environ, {"LOCALAPPDATA": local}):
            root = importers._surface_cache_root()
            self.assertTrue(os.path.normcase(root).startswith(os.path.normcase(os.path.join(local, "Fraiz", "cache"))),
                            root)
            appdata = os.environ.get("APPDATA")
            if appdata:
                self.assertFalse(os.path.normcase(root).startswith(os.path.normcase(appdata)), root)
            with unittest.mock.patch.object(FreeCAD, "getUserAppDataDir", lambda: r"C:\autre\profil"):
                other = importers._surface_cache_root()
            self.assertNotEqual(root, other)  # un sous-dossier par profil
            self.assertEqual(os.path.dirname(root), os.path.dirname(other))


if __name__ == "__main__":
    unittest.main()
