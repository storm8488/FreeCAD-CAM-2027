# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, K2 : projet 4 axes, brut cylindrique, « Ébauche 4 axes » calculée, enregistré, rouvert (Astra C110-C111).

C110 : l'ébauche est « À recalculer » à la réouverture alors qu'elle a été enregistrée calculée.
C111 : contours orange autour du brut cylindrique à la réouverture."""

import json
import os
import shutil
import tempfile
import unittest

import FreeCAD

from tests.test_n6_f7_retool import _asm
from tests.test_rotary_dialog import _round_project


class TestReopenRoughRoundStock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cam2027-k2-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(self._close)

    def _close(self):
        for name in list(FreeCAD.listDocuments()):
            if name.lower().startswith("k2"):
                FreeCAD.closeDocument(name)

    def _saved(self, **kw):
        from cam2027.project import rotary

        proj, lib = kw.pop("project", None) or _round_project("K2 reopen", **kw)
        asm, preset, _t = _asm(lib, "6 mm flat end mill")
        op, _rec = rotary.add_operation(proj, "rotary4_rough", "Ébauche 4 axes", asm, preset,
                                        params={"stepover": 3.0, "sample": 1.0, "step_down": 3.0})
        proj.doc.recompute()
        before = proj.operation_state(op)
        fp = rotary._fingerprint4(proj, proj.registry[op.Name])
        path = os.path.join(self.tmp, "k2.FCStd")
        proj.doc.saveAs(path)
        name = op.Name
        FreeCAD.closeDocument(proj.doc.Name)
        return path, name, before, fp

    def _check(self, **kw):
        from cam2027.project import rotary
        from cam2027.project.project import Project

        path, name, before, fp = self._saved(**kw)
        self.assertIn(before, ("computed", "warning"))
        doc = FreeCAD.openDocument(path)
        proj = Project.from_document(doc)
        op = doc.getObject(name)
        after_fp = rotary._fingerprint4(proj, proj.registry[name])
        if after_fp != fp:
            a, b = json.loads(fp), json.loads(after_fp)
            diff = [(i, x, y) for i, (x, y) in enumerate(zip(a, b)) if x != y]
            self.fail("empreinte 4 axes changée à la réouverture : %r" % (diff,))
        self.assertEqual(proj.operation_state(op), before)

    def test_reopen_keeps_rough_computed(self):
        self._check()

    def test_reopen_keeps_rough_computed_odd_radius(self):
        self._check(part_radius=17.3, stock_radius=24.5)

    def test_reopen_keeps_rough_computed_mesh_model(self):
        """Pièce maillée (STL, comme la carpe de l'utilisateur) sur brut cylindrique."""
        import Mesh
        import Part
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library
        from tests.test_rotary_dialog import rotary_machine

        cyl = Part.makeCylinder(12.0, 40.0, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0))
        pts, facets = cyl.tessellate(0.5)
        stl = os.path.join(self.tmp, "fig.stl")
        Mesh.Mesh([tuple(pts[i] for i in f) for f in facets][:-2]).write(stl)
        lib = starter_library()
        proj = Project.create("K2 mesh", lib, rotary_machine())
        res = proj.import_model(stl, label="Fig")
        proj.create_job([res.objects[0]], stock={"kind": "cylinder_x", "radius": 20.0, "length": 44.0,
                                                 "x_start": -2.0, "center": (0.0, 0.0)})
        self._check(project=(proj, lib))


if __name__ == "__main__":
    unittest.main()
