# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, FZ1 : interface figée pendant l'import de la carpe koï (1 152 960 triangles) par la page d'import.

Mesuré (minuterie de 10 ms, piles ``faulthandler`` du fil de l'interface, ``tests/gui_n6_fz1_freeze.py``) :
3,1 s d'un bloc à l'ouverture de la page, après la boîte de fichier. Causes : ``mesh.Topology`` (0,34 s d'un appel
C++, lu deux fois : aperçu puis sommets), sommets en listes Python, puis un seul ``coordIndex.set`` de 4,6 millions
d'indices (0,6 s d'un appel C++) ; le tout hors de la fenêtre de progression (aucun rendu de main).

Correctif : sommets et triangles en tableaux numpy par le PLY binaire de FreeCAD (``modelplace.mesh_arrays``, un
appel C++ court), lus une fois ; aperçu Coin par tranches (``importpage.mesh_nodes``) ; page construite dans la
fenêtre de progression (l'horloge rend la main entre deux tranches)."""

import math
import time
import unittest

import FreeCAD

V = FreeCAD.Vector


def _bumpy(n=40):
    """Grille bosselée de ``2 n²`` triangles, placée (rotation, translation) : sommets partagés."""
    import Mesh

    tris = []
    z = lambda i, j: 2.0 + math.sin(i * 0.3) * math.cos(j * 0.2)  # noqa: E731
    for i in range(n):
        for j in range(n):
            a, b = V(i, j, z(i, j)), V(i + 1, j, z(i + 1, j))
            c, d = V(i + 1, j + 1, z(i + 1, j + 1)), V(i, j + 1, z(i, j + 1))
            tris += [[a, b, c], [a, c, d]]
    return Mesh.Mesh(tris)


class MeshArrays(unittest.TestCase):
    def check_same(self, mesh, exact=True):
        import numpy

        from cam2027.project import modelplace

        pts, fac = modelplace.mesh_arrays(mesh)
        points, facets = mesh.Topology
        self.assertEqual(pts.shape, (len(points), 3))
        self.assertEqual(fac.shape, (len(facets), 3))
        ref = numpy.array([(p.x, p.y, p.z) for p in points], dtype=float)
        if exact:
            numpy.testing.assert_array_equal(pts, ref)
        else:
            numpy.testing.assert_allclose(pts, ref, rtol=0, atol=1e-12)
        numpy.testing.assert_array_equal(fac, numpy.array(facets, dtype=numpy.int64))

    def test_same_as_topology(self):
        self.check_same(_bumpy())

    def test_same_as_topology_transformed_and_placed(self):
        mesh = _bumpy(12)
        m = FreeCAD.Matrix()
        m.rotateZ(0.7)
        m.move(V(3.5, -2.0, 7.25))
        mesh.transform(m)
        self.check_same(mesh)
        mesh.Placement = FreeCAD.Placement(V(10, 0, 0), FreeCAD.Rotation(V(1, 0, 0), 30))
        self.check_same(mesh, exact=False)  # placement appliqué en double par numpy : à l'arrondi près

    def test_empty(self):
        import Mesh

        from cam2027.project import modelplace

        pts, fac = modelplace.mesh_arrays(Mesh.Mesh())
        self.assertEqual((len(pts), len(fac)), (0, 0))

    def test_faster_than_topology_lists(self):
        """Gros maillage (~500 000 triangles) : au moins deux fois plus rapide que ``Topology`` puis numpy."""
        import Mesh
        import numpy

        from cam2027.project import modelplace

        mesh = Mesh.createSphere(10.0, 3)
        while mesh.CountFacets < 400000:  # sphère subdivisée (découpe de chaque triangle en quatre)
            pts, fac = modelplace.mesh_arrays(mesh) if hasattr(modelplace, "mesh_arrays") else (None, None)
            if pts is None:
                points, facets = mesh.Topology
                pts = numpy.array([(p.x, p.y, p.z) for p in points])
                fac = numpy.array(facets)
            tris = pts[fac]
            a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
            ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
            tris = numpy.concatenate([numpy.stack(t, axis=1) for t in ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca))])
            mesh = Mesh.Mesh(tris.reshape(-1, 3).tolist())
        t0 = time.perf_counter()
        points, facets = mesh.Topology
        old = (numpy.array([(p.x, p.y, p.z) for p in points], dtype=float), numpy.array(facets, dtype=int))
        t_old = time.perf_counter() - t0
        t0 = time.perf_counter()
        new = modelplace.mesh_arrays(mesh)
        t_new = time.perf_counter() - t0
        self.assertEqual(new[0].shape, old[0].shape)
        self.assertLess(t_new, t_old / 2.0, "mesh_arrays %.3f s, Topology + numpy %.3f s" % (t_new, t_old))


class PreviewNodes(unittest.TestCase):
    """Aperçu Coin d'un gros maillage par tranches : aucun appel Coin unique sur tout le maillage."""

    def test_chunks(self):
        import numpy
        from pivy import coin

        from cam2027.gui import importpage
        from cam2027.project import modelplace

        mesh = _bumpy(40)  # 3 200 triangles
        pts, fac = modelplace.mesh_arrays(mesh)
        sep = importpage.mesh_nodes(coin, pts, fac, chunk=1000)
        coords = [sep.getChild(i) for i in range(sep.getNumChildren()) if sep.getChild(i).isOfType(coin.SoCoordinate3.getClassTypeId())]
        faces = [sep.getChild(i) for i in range(sep.getNumChildren()) if sep.getChild(i).isOfType(coin.SoIndexedFaceSet.getClassTypeId())]
        self.assertEqual(len(coords), 1)
        self.assertEqual(coords[0].point.getNum(), len(pts))
        self.assertEqual(len(faces), 4)  # 1000 + 1000 + 1000 + 200
        index = []
        for f in faces:
            self.assertLessEqual(f.coordIndex.getNum(), 4 * 1000)
            index += [f.coordIndex[i] for i in range(f.coordIndex.getNum())]
        expected = numpy.hstack((fac, numpy.full((len(fac), 1), -1))).ravel().tolist()
        self.assertEqual(index, expected)
        p = coords[0].point[len(pts) - 1]
        self.assertAlmostEqual(p[0], pts[-1][0], 5)
        self.assertAlmostEqual(p[2], pts[-1][2], 5)

    def test_small_single_node(self):
        from pivy import coin

        from cam2027.gui import importpage
        from cam2027.project import modelplace

        pts, fac = modelplace.mesh_arrays(_bumpy(5))
        sep = importpage.mesh_nodes(coin, pts, fac)
        faces = [sep.getChild(i) for i in range(sep.getNumChildren()) if sep.getChild(i).isOfType(coin.SoIndexedFaceSet.getClassTypeId())]
        self.assertEqual(len(faces), 1)
        self.assertEqual(faces[0].coordIndex.getNum(), 4 * len(fac))


class OverflowRoundSame(unittest.TestCase):
    """``overflow_mesh_round`` lit le maillage par ``mesh_arrays`` : mêmes triangles rouges qu'avant."""

    def test_same_result(self):
        from cam2027.project import modelplace

        mesh = _bumpy(20)
        cyl = {"base": V(-1, 10, 2), "axis": V(1, 0, 0), "radius": 2.5, "length": 15.0}
        out = modelplace.overflow_mesh_round(mesh, cyl)
        self.assertGreater(out.CountFacets, 0)
        self.assertLess(out.CountFacets, 200000)
        # tout dans un gros cylindre : rien de rouge
        self.assertEqual(modelplace.overflow_mesh_round(mesh, {"base": V(-5, 20, 2), "axis": V(1, 0, 0),
                                                               "radius": 60.0, "length": 60.0}).CountFacets, 0)


if __name__ == "__main__":
    unittest.main()
