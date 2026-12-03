# -*- coding: utf-8 -*-
"""Nuit 7 (N7-REOPEN) : projet 4 axes rouvert, le contrôle matière garde les parcours enregistrés et ne recalcule
que les opérations vraiment périmées (la figurine rouverte recalculait tout : 4 588 s sur 4 764 s du contrôle)."""

import os
import re
import tempfile
import unittest
from unittest import mock

import FreeCAD  # noqa: F401

from tests.test_v4_v1 import TestRotary4Operations, _project


def _body(text):
    """G-code sans les commentaires d'en-tête datés (« (Exported by FreeCAD ... heure) », « (Post Processor ...) »)."""
    return "\n".join(line for line in text.splitlines()
                     if not (line.startswith("(") and re.search(r"\d\d:\d\d:\d\d", line)))


class TestReopenedMaterialCheck(unittest.TestCase):
    def _reopened(self, cleanup=True):
        """Ébauche + finition 4 axes calculées, enregistrées, fermées, rouvertes dans une « nouvelle session »
        (mémoire des calculs vidée) : ``(projet rouvert, noms, G-code d'avant)``."""
        from cam2027.project import rotary
        from cam2027.project.project import Project

        proj, lib = _project("N7 reopen")
        rough, _r, finish, _f = TestRotary4Operations._ops(None, proj, lib)
        text = _body(proj.preview_gcode()[0])
        path = os.path.join(tempfile.mkdtemp(prefix="cam2027-n7reopen-"), "reopen.FCStd")
        proj.save(path)
        names = (rough.Name, finish.Name)
        proj.close()
        rotary._MEMO.clear()  # nouvelle session : rien en mémoire
        again = Project.open(path)
        if cleanup:
            self.addCleanup(again.close)
        return again, names, text

    def _check_counting(self, proj):
        """Contrôle matière ; retourne les noms des opérations recalculées pendant lui."""
        from cam2027.project.project import Project

        done = []
        real = Project._generate_wrap

        def counting(self_, op):
            done.append(op.Name)
            return real(self_, op)

        with mock.patch.object(Project, "_generate_wrap", counting):
            rep = proj.material_check()
        return rep, done

    def test_reopened_check_keeps_the_saved_toolpaths(self):
        """Rien de changé : aucune opération recalculée, les deux simulées, même G-code qu'avant l'enregistrement."""
        proj, names, text = self._reopened()
        rep, done = self._check_counting(proj)
        self.assertEqual(done, [])
        self.assertEqual(len(rep["simulated"]), 2)
        self.assertEqual(_body(proj.preview_gcode()[0]), text)

    def test_only_the_changed_operation_is_recomputed(self):
        """Réglage de la finition changé : seule la finition est recalculée ; réglage de l'ébauche changé :
        l'ébauche et la finition qui en part."""
        proj, (rough, finish), _text = self._reopened()
        reg = proj.registry
        reg[finish]["params"]["stepover"] = 1.5
        proj._save_registry(reg)
        _rep, done = self._check_counting(proj)
        self.assertEqual(done, [finish])
        reg = proj.registry
        reg[rough]["params"]["leave"] = 1.0
        proj._save_registry(reg)
        _rep, done = self._check_counting(proj)
        self.assertEqual(sorted(done), sorted([rough, finish]))
        _rep, done = self._check_counting(proj)
        self.assertEqual(done, [])

    def test_older_generation_recomputed_once(self):
        """Parcours enregistrés avec une révision de calcul 4 axes plus ancienne (``GEN4`` relevé) : recalculés une
        fois au contrôle ; enregistré puis rouvert, le contrôle ne recalcule plus rien."""
        from cam2027.project import rotary
        from cam2027.project.project import Project

        with mock.patch.object(rotary, "GEN4", rotary.GEN4 - 1):  # projet d'avant la révision actuelle
            proj, names, _text = self._reopened(cleanup=False)
            self.assertIn(proj.operation_state(proj.doc.getObject(names[1])), ("computed", "warning"))
        _rep, done = self._check_counting(proj)
        self.assertEqual(sorted(done), sorted(names))
        path = os.path.join(tempfile.mkdtemp(prefix="cam2027-n7reopen-"), "again.FCStd")
        proj.save(path)
        proj.close()
        rotary._MEMO.clear()
        again = Project.open(path)
        self.addCleanup(again.close)
        _rep, done = self._check_counting(again)
        self.assertEqual(done, [])

    def test_changed_part_recomputes_its_operations(self):
        """Pièce déplacée : les deux opérations 4 axes sont recalculées."""
        proj, names, _text = self._reopened()
        part = proj.job.Model.Group[0]
        pl = part.Placement
        pl.Base.x += 1.0
        part.Placement = pl
        proj.doc.recompute()
        _rep, done = self._check_counting(proj)
        self.assertEqual(sorted(done), sorted(names))


if __name__ == "__main__":
    unittest.main()
