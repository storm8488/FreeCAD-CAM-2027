# SPDX-License-Identifier: LGPL-2.1-or-later
"""[Z2] Astra C155 : enregistrer le projet 4 axes de la carpe (ébauche calculée, 202 387 lignes de G-code) figeait
l'interface 7,4 s. Décomposition (console, copie de ``astra-r2.FCStd``, 3,75 s au calme) : parcours ``Path`` écrit
en texte (``<op>.nc``, 9,6 Mo) 1,2 s ; triangles en double 0,8 s ; maillage 0,9 s ; aperçu 0,7 s ; G-code de
l'opération dans ``Document.xml`` 0,1 s ; empreintes L1, formes vides P1, miniature : négligeables.

Le parcours d'une opération Fraiz « Custom » à jour se déduit exactement de son G-code (``Gcode``, déjà enregistré) :
il n'est plus écrit pour une grosse opération, et il est reconstruit en C++ à la réouverture (``Project.from_document``),
identique, sans recalcul ni projet marqué modifié."""
import os
import tempfile
import time
import unittest
import zipfile

import FreeCAD

from tests.test_n6_post4 import project, operation


def _nc_entries(path, name):
    return [i.filename for i in zipfile.ZipFile(path).infolist() if i.filename == name + ".nc"]


class TestBigPathNotWritten(unittest.TestCase):
    def setUp(self):
        from cam2027.project import recovery

        recovery.install_fast_save()
        self.recovery = recovery
        self.threshold = recovery.LIGHT_PATH_MIN_LINES
        self.tmp = tempfile.TemporaryDirectory()
        self.proj = None

    def tearDown(self):
        self.recovery.LIGHT_PATH_MIN_LINES = self.threshold
        if self.proj is not None:
            self.proj.close()
        self.tmp.cleanup()

    def _reopen(self, path):
        from cam2027.project.project import Project

        self.proj.close()
        self.proj = Project.open(path)
        return self.proj

    def test_round_trip_identical_and_not_modified(self):
        self.recovery.LIGHT_PATH_MIN_LINES = 1
        self.proj, _src = project("Z2 light path")
        op = operation(self.proj, "rotary4_rough")
        name = op.Name
        ref = op.Path.toGCode()
        self.assertGreater(op.Path.Size, 10)
        state = self.proj.operation_state(op)
        path = os.path.join(self.tmp.name, "z2.FCStd")
        self.proj.save(path)
        self.assertEqual(_nc_entries(path, name), [])  # parcours non écrit
        # dans la session : rien de changé
        self.assertEqual(op.Path.toGCode(), ref)
        self.assertNotIn("Transient", op.getPropertyStatus("Path"))
        self.assertNotIn("Touched", op.State)
        for round_ in range(2):  # rouvert, enregistré de nouveau, rouvert
            proj = self._reopen(path)
            op = proj.doc.getObject(name)
            self.assertEqual(op.Path.toGCode(), ref, round_)
            self.assertNotIn("Touched", op.State)
            self.assertNotIn("Transient", op.getPropertyStatus("Path"))
            self.assertEqual(proj.operation_state(op), state)
            path = os.path.join(self.tmp.name, "z2-%d.FCStd" % round_)
            proj.save(path)
            self.assertEqual(_nc_entries(path, name), [])

    def test_stale_or_small_path_still_written(self):
        self.proj, _src = project("Z2 written path")
        op = operation(self.proj, "rotary4_rough")
        path = os.path.join(self.tmp.name, "small.FCStd")
        self.proj.save(path)  # petite opération (sous le seuil) : écrite comme avant
        self.assertEqual(_nc_entries(path, op.Name), [op.Name + ".nc"])
        self.recovery.LIGHT_PATH_MIN_LINES = 1
        op.Gcode = list(op.Gcode)[:-2]  # G-code changé sans recalcul : le parcours ne s'en déduit pas
        ref = op.Path.toGCode()
        path = os.path.join(self.tmp.name, "stale.FCStd")
        self.proj.save(path)
        name = op.Name
        self.assertEqual(_nc_entries(path, name), [name + ".nc"])
        op = self._reopen(path).doc.getObject(name)
        self.assertEqual(op.Path.toGCode(), ref)

    def test_save_time_budget_big_path(self):
        """200 000 lignes (taille de l'ébauche de la carpe) : enregistrement sous 0,8 s (1,3 s avant)."""
        self.proj, _src = project("Z2 budget")
        op = operation(self.proj, "rotary4_rough")
        name = op.Name
        op.Gcode = ["G1 X%.4f A%.4f Z%.4f F%.6f" % (i * 0.001, (i * 0.37) % 360, 5 + (i % 50) * 0.01, 25.0)
                    for i in range(200000)]
        self.proj.doc.recompute()
        self.assertGreater(op.Path.Size, 200000)
        ref = op.Path.toGCode()
        path = os.path.join(self.tmp.name, "big.FCStd")
        self.proj.save(path)  # premier enregistrement (chauffe)
        t = time.time()
        self.proj.save(path)
        dt = time.time() - t
        self.assertLess(dt, 0.8, "save took %.2f s" % dt)
        op = self._reopen(path).doc.getObject(name)
        self.assertEqual(op.Path.toGCode(), ref)


if __name__ == "__main__":
    unittest.main()
