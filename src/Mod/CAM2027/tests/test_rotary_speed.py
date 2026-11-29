# SPDX-License-Identifier: LGPL-2.1-or-later
"""Finition 3D rotative sur une pièce maillée : triangles pris du maillage (pas de triangulation des faces par
OpenCascade, 50 s d'un seul appel sur la figurine), hauteurs calculées dans des processus à part ; parcours
identique."""

import os
import tempfile
import unittest

import FreeCAD

from tests.test_nuit5_c4 import rotary_machine


def _mesh_project(name):
    """Pièce maillée (STL ouvert : surface 3D) dans un brut rond d'axe X ; ``(projet, surface, maillage)``."""
    import Mesh
    import Part
    from cam2027.project.project import Project
    from cam2027.tools.library import starter_library

    tmp = tempfile.mkdtemp(prefix="cam2027-rsp-")
    shape = Part.makeCylinder(12.0, 40.0, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0)).fuse(
        Part.makeSphere(5.0, FreeCAD.Vector(20, 0, 11)))
    pts, facets = shape.tessellate(0.05)
    tris = [tuple(pts[i] for i in f) for f in facets]
    path = os.path.join(tmp, "part.stl")
    Mesh.Mesh(tris[:-2]).write(path)  # maillage ouvert : surface 3D, pas un solide
    machine = rotary_machine()
    machine.rotary.min_deg, machine.rotary.max_deg = -100000.0, 100000.0
    proj = Project.create(name, starter_library(), machine)
    res = proj.import_model(path, label="Part")
    surf = res.objects[0]
    proj.create_job([surf], stock={"kind": "cylinder_x", "radius": 20.0, "length": 44.0, "x_start": -2.0,
                                   "center": (0.0, 0.0)})
    mesh = proj.doc.getObject(surf.Name[:-len("_surface")])
    return proj, surf, mesh, res.kind


class TestRotaryMeshTriangles(unittest.TestCase):
    def test_model_uses_the_mesh_and_same_toolpath(self):
        """La pièce de la finition rotative prend les triangles du maillage (pas la triangulation des faces) ; parcours
        celui de la triangulation des faces (à 1e-9 mm), exactement le même en série et dans les processus à part
        (lignes et spirale)."""
        import numpy as np
        from cam2027.project import importers, rotary, sim

        proj, surf, mesh, kind = _mesh_project("Rotary mesh")
        self.addCleanup(proj.close)
        if kind != "surface":
            self.skipTest("FreeCAD sans surface de maillage")
        self.assertTrue(importers.is_mesh_surface(surf))
        shapes = [o.Shape for o in proj.job.Model.Group]
        real = sim._mesh_source
        used = []
        sim._mesh_source = lambda shape: used.append(real(shape)) or used[-1]
        try:
            model = rotary.RotaryModel(shapes, (0.0, 0.0))
        finally:
            sim._mesh_source = real
        self.assertEqual(len(used), 1)  # avant : ``shape.tessellate``, 50 s d'un seul appel sur la figurine
        self.assertIsNotNone(used[0])
        self.assertEqual(len(model.f), mesh.Mesh.CountFacets)
        self.assertEqual(len(model.v), mesh.Mesh.CountPoints)
        sim._mesh_source = lambda shape: None
        try:
            faces = rotary.RotaryModel(shapes, (0.0, 0.0))  # l'ancien chemin : triangulation des faces
        finally:
            sim._mesh_source = real
        ball = proj.library.search("6 mm ball end mill")[0]
        spec, tool_r = rotary.cutter_spec(ball)
        cutter = rotary.cutter_from_spec(spec)
        args = (20.0, cutter, tool_r, 1.0, 0.5, 5.0)
        ref, _i = rotary.rotary_moves(faces, *args)
        got, _i = rotary.rotary_moves(model, *args)
        # mêmes triangles, sommets donnés dans un autre ordre (OpenCascade suit l'orientation des faces) : au
        # dernier chiffre près (1e-15 mm), même parcours
        self.assertEqual([m[0] for m in got], [m[0] for m in ref])
        self.assertLess(float(np.abs(np.array([m[1:] for m in got]) - np.array([m[1:] for m in ref])).max()), 1e-9)
        ref = got
        old = os.environ.get("CAM2027_PARALLEL_ROTARY")
        os.environ["CAM2027_PARALLEL_ROTARY"] = "1"
        try:
            from cam2027.project import parallel_rotary

            calls = []
            real_heights = parallel_rotary.heights
            
            def spy(*a, **k):
                out = real_heights(*a, **k)
                calls.append(out is not None)  # None : processus en échec, calcul refait en série
                return out

            parallel_rotary.heights = spy
            try:
                par, _i = rotary.rotary_moves(model, *args, spec=spec)
                spiral, _i = rotary.rotary_moves(model, *args, spiral=True, spec=spec)
            finally:
                parallel_rotary.heights = real_heights
        finally:
            if old is None:
                os.environ.pop("CAM2027_PARALLEL_ROTARY", None)
            else:
                os.environ["CAM2027_PARALLEL_ROTARY"] = old
        self.assertEqual(calls, [True, True])
        self.assertEqual(par, ref)
        ref_spiral, _i = rotary.rotary_moves(model, *args, spiral=True)
        self.assertEqual(spiral, ref_spiral)
        self.assertGreater(len(np.array([m for m in ref if m[0] == "cut"])), 100)


    def test_dialog_computes_once(self):
        """Créer la finition (``add_operation``) puis « Calculer » comme le dialogue (``Project.compute``) : la pièce
        n'est triangulée et parcourue qu'une fois (deux avant) ; même G-code ; un réglage changé recalcule."""
        from cam2027.project import rotary

        proj, surf, mesh, kind = _mesh_project("Rotary once")
        self.addCleanup(proj.close)
        lib = proj.library
        ball = lib.search("6 mm ball end mill")[0]
        asm = lib.assemblies_for_tool(ball.id)[0]
        calls = []
        real = rotary.rotary_moves

        def spy(*a, **k):
            calls.append(1)
            return real(*a, **k)

        rotary.rotary_moves = spy
        try:
            op, _rec = rotary.add_operation(proj, "rotary3d", "Once", asm.id, ball.presets[0].id,
                                            params={"stepover": 1.0, "sample": 0.5})
            first = list(op.Gcode)
            proj.compute()
            self.assertEqual(len(calls), 1)
            self.assertEqual(list(op.Gcode), first)
            rotary.update_operation(proj, op, stepover=1.5)
            self.assertEqual(len(calls), 2)
            self.assertNotEqual(list(op.Gcode), first)
        finally:
            rotary.rotary_moves = real


if __name__ == "__main__":
    unittest.main()
