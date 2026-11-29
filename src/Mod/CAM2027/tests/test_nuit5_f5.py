# SPDX-License-Identifier: LGPL-2.1-or-later
"""[F5, nuit 5] Finition à crête constante : hauteurs OpenCamLib dans un processus à part (l'interface garde la
main pendant les longs appels C++), mêmes résultats qu'en direct, processus arrêté et triangles libérés à la fin
ou sur « Arrêter le calcul »."""

import os
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector


def _dome():
    dome = Part.makeSphere(25.0, V(30, 20, -15)).common(Part.makeBox(60, 40, 30, V(0, 0, 5)))
    return Part.makeBox(60, 40, 5).fuse(dome).removeSplitter()


class _Env(object):
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        from cam2027.project import scallop

        self.saved = os.environ.get(scallop.ENV_WORKER)
        os.environ[scallop.ENV_WORKER] = self.value
        return self

    def __exit__(self, *_exc):
        from cam2027.project import scallop

        if self.saved is None:
            os.environ.pop(scallop.ENV_WORKER, None)
        else:
            os.environ[scallop.ENV_WORKER] = self.saved
        return False


class TestTessellateByPieces(unittest.TestCase):
    def test_pieces_give_the_same_triangles(self):
        """Triangulation par morceaux de ``TESSELLATE_FACES`` faces (la main revient à l'interface entre deux) :
        mêmes triangles, même ordre, qu'en un appel ; surface de maillage (composé de blocs) et solide percé."""
        import numpy as np
        from cam2027.project import importers, scallop

        def whole(shape):
            v, f = shape.tessellate(0.01)
            return np.array([(p.x, p.y, p.z) for p in v])[np.array(f, dtype=np.int64)]

        sphere = Part.makeSphere(20.0)
        pts, tris = sphere.tessellate(0.05)
        saved = importers.MESH_SURFACE_CHUNK
        importers.MESH_SURFACE_CHUNK = 700
        try:
            mesh_surface = importers._surface_from_topology(pts, tris, 0.05)
        finally:
            importers.MESH_SURFACE_CHUNK = saved
        solid = Part.makeBox(100, 100, 20)
        holes = [Part.makeCylinder(1.5 + 0.05 * j, 30, V(4 + 6 * i, 4 + 6 * j, -5)) for i in range(16) for j in range(16)]
        solid = solid.cut(Part.makeCompound(holes))
        self.assertGreater(len(mesh_surface.childShapes()), 2)
        self.assertGreater(len(solid.Faces), scallop.TESSELLATE_FACES)
        for shape in (mesh_surface, solid):
            ref = whole(shape.copy())
            got = scallop.triangles([shape.copy()], 0.01)
            np.testing.assert_array_equal(ref, got)

    def test_curved_faces_stay_whole(self):
        """Relecture Astra : sphère creusée (deux faces courbes voisines) coupée en morceaux d'une face, les
        triangles ne se raccordaient plus (pointe 28 mm trop haute) : triangulée d'un bloc, comme avant."""
        import numpy as np
        from cam2027.project import scallop

        shape = Part.makeSphere(20).cut(Part.makeSphere(19, V(5, 7, 5)))
        ref = shape.copy().tessellate(0.05)
        ref = np.array([(p.x, p.y, p.z) for p in ref[0]])[np.array(ref[1], dtype=np.int64)]
        saved = scallop.TESSELLATE_FACES
        scallop.TESSELLATE_FACES = 1
        try:
            got = scallop.triangles([shape.copy()], 0.05)
        finally:
            scallop.TESSELLATE_FACES = saved
        np.testing.assert_array_equal(ref, got)


class TestScallopDropWorker(unittest.TestCase):
    def test_worker_heights_equal_direct_ones(self):
        """Boule et torique, avec surépaisseur : hauteurs du processus identiques bit à bit à l'appel direct."""
        import numpy as np
        from cam2027.project import scallop

        shape = _dome()
        rng = np.random.default_rng(5)
        xs, ys = rng.uniform(-5, 65, 3000), rng.uniform(-5, 45, 3000)
        for d, r, leave in ((6.0, 3.0, 0.0), (6.0, 1.0, 0.3)):
            with _Env("0"):
                direct = scallop.Surface([shape], d, r, leave=leave, deflection=0.01)
            with _Env("1"):
                worker = scallop.Surface([shape], d, r, leave=leave, deflection=0.01)
            self.assertIsNone(direct._worker)
            self.assertIsNotNone(worker._worker)
            try:
                a, b = direct.drop(xs, ys), worker.drop(xs, ys)
                b2 = worker.drop(xs[:10], ys[:10])  # deuxième lot, même processus
            finally:
                proc = worker._worker.proc
                worker.close()
                direct.close()
            np.testing.assert_array_equal(a, b)
            np.testing.assert_array_equal(a[:10], b2)
            self.assertTrue(np.isnan(a).any() and np.isfinite(a).any())
            self.assertIsNotNone(proc.poll(), "drop process still running after close")
            self.assertIsNone(worker.tris)

    def test_same_toolpath_with_and_without_worker(self):
        """Passes, liaisons et marches du dôme : mêmes mouvements qu'avec l'appel direct."""
        from cam2027.project import scallop

        shape = _dome()
        out = []
        for mode in ("0", "1"):
            with _Env(mode):
                s = scallop.Surface([shape], 6.0, 3.0, deflection=0.01)
            try:
                res = scallop.compute_passes(s, (0.0, 0.0, 60.0, 40.0), 6.0, 3.0, 0.05, sample=0.2)
                lines = scallop.order_passes(res["steep"]) + scallop.order_passes(res["shallow"])
                out.append(scallop.moves_for(s, lines, res["sample"], 40.0, 2.0 * res["stepover"]))
            finally:
                s.close()
        self.assertGreater(len(out[0]), 1000)
        self.assertEqual(out[0], out[1])

    def test_stop_while_waiting_kills_the_process(self):
        """« Arrêter le calcul » pendant l'attente du processus (levé par le rendu de main) : processus arrêté,
        dossier de travail supprimé."""
        import numpy as np
        from cam2027.project import operations, scallop

        with _Env("1"):
            s = scallop.Surface([_dome()], 6.0, 3.0, deflection=0.01)
        worker = s._worker
        proc = worker.proc
        saved = scallop.keep_gui_alive

        def stop():
            raise operations.ComputationStopped()

        scallop.keep_gui_alive = stop
        try:
            with self.assertRaises(operations.ComputationStopped):
                s.drop(np.linspace(0, 60, 200000), np.linspace(0, 40, 200000))
        finally:
            scallop.keep_gui_alive = saved
            s.close()
        self.assertIsNotNone(proc.poll(), "drop process still running after a stop")
        self.assertFalse(os.path.isdir(worker.tmp))

    def test_lost_process_falls_back_to_direct(self):
        """Processus disparu : le lot est refait en direct, même résultat."""
        import numpy as np
        from cam2027.project import scallop

        with _Env("1"):
            s = scallop.Surface([Part.makeBox(10, 10, 5)], 6.0, 3.0, deflection=0.01)
        try:
            s._worker.proc.kill()
            s._worker.proc.wait(5)
            z = s.drop(np.array([5.0]), np.array([5.0]))
            self.assertIsNone(s._worker)
            self.assertAlmostEqual(float(z[0]), 5.0, places=3)
        finally:
            s.close()


if __name__ == "__main__":
    unittest.main()
