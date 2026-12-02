# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, FZ10 : projet 4 axes dont la fraise a été changée (F7), enregistré, fermé, rouvert (Astra C060-C062).

À la réouverture dans Fraiz : « TC: Ébauche 4 axes001: 'ToolBitBallend' object has no attribute 'obj' » (3 fois),
silhouettes d'outil orange autour de la pièce, projet marqué modifié et opération « À calculer ».

Cause (relevée dans un FreeCAD à interface, pile du ``execute`` du contrôleur d'outil) : pendant la lecture du
fichier, les formes et placements relus passaient par ``autorecompute.Observer.slotChangedObject``, qui programmait
le recalcul automatique 4 axes (minuteur 250 ms) ; la barre de progression de l'ouverture traite les événements,
le minuteur partait en pleine lecture : ``doc.recompute()`` recalculait le contrôleur d'outil avant que FreeCAD ait
appelé ``onDocumentRestored`` de sa fraise (``obj`` posé là). Le changement d'outil (F7) crée la fraise après le
contrôleur, elle est relue plus loin.

Correctif : le recalcul automatique ne se programme pas sur un document en cours de lecture
(``Document.Restoring``)."""

import os
import shutil
import tempfile
import unittest

import FreeCAD

from tests.test_n6_f7_retool import _asm
from tests.test_nuit5_c4 import _app
from tests.test_rotary_dialog import _round_project


class TestReopenRetooledRotary(unittest.TestCase):
    def setUp(self):
        if _app() is None:
            self.skipTest("Qt indisponible")
        self.proj, self.lib = _round_project("FZ10 reopen")
        self.addCleanup(self._close)
        self.tmp = tempfile.mkdtemp(prefix="cam2027-fz10-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _close(self):
        for name in list(FreeCAD.listDocuments()):
            if name.startswith("FZ10") or name.startswith("fz10"):
                FreeCAD.closeDocument(name)

    def _retooled(self):
        from cam2027.project import rotary

        asm, preset, _t = _asm(self.lib, "6 mm flat end mill")
        op, _rec = rotary.add_operation(self.proj, "rotary4_rough", "Rough", asm, preset,
                                        params={"stepover": 3.0, "sample": 1.0, "step_down": 3.0})
        asm, preset, _t = _asm(self.lib, "3 mm flat end mill")
        rotary.update_operation(self.proj, op, assembly_id=asm, preset_id=preset)
        path = os.path.join(self.tmp, "fz10.FCStd")
        self.proj.doc.saveAs(path)
        name = op.Name
        FreeCAD.closeDocument(self.proj.doc.Name)
        return path, name

    def test_reopen_does_not_queue_a_recompute_while_reading(self):
        """Réouverture avec le recalcul automatique 4 axes posé (comme dans Fraiz) : rien n'est programmé pendant
        la lecture ; après, la fraise a son ``obj``, le contrôleur se recalcule sans erreur, rien n'est à recalculer
        ni marqué modifié."""
        from cam2027.project import autorecompute, rotary
        from cam2027.project.project import Project

        path, name = self._retooled()
        obs = autorecompute.Observer()
        queued = []

        class _Spy(object):
            def slotChangedObject(self, obj, prop):
                if obj.Document.Restoring and obj.Document.Name in obs.pending and not queued:
                    queued.append(prop)

        spy = _Spy()
        FreeCAD.addDocumentObserver(obs)
        FreeCAD.addDocumentObserver(spy)
        try:
            doc = FreeCAD.openDocument(path)
        finally:
            FreeCAD.removeDocumentObserver(spy)
            FreeCAD.removeDocumentObserver(obs)
            obs.timer.stop()
        self.assertEqual(queued, [])
        self.assertNotIn(doc.Name, obs.pending)
        op = doc.getObject(name)
        tool = op.ToolController.Tool
        self.assertTrue(hasattr(tool.Proxy, "obj"))
        self.assertAlmostEqual(float(tool.Diameter), 3.0)
        proj = Project.from_document(doc)
        self.assertFalse(rotary.is_stale4(proj, proj.registry[name]))
        touched = [o.Name for o in doc.Objects if "Touched" in o.State or "Invalid" in o.State]
        self.assertEqual(touched, [])
        op.ToolController.Proxy.execute(op.ToolController)  # recalcul du contrôleur : plus d'erreur

    def test_changes_after_reading_still_queue_a_recompute(self):
        """Le recalcul automatique suit toujours un changement du modèle une fois le projet ouvert."""
        from cam2027.project import autorecompute

        path, _name = self._retooled()
        doc = FreeCAD.openDocument(path)
        obs = autorecompute.Observer()
        self.addCleanup(obs.timer.stop)
        obs.slotRecomputedDocument(doc)
        self.assertIs(obs.pending.get(doc.Name), doc)


if __name__ == "__main__":
    unittest.main()
