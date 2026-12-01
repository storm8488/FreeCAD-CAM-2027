# SPDX-License-Identifier: LGPL-2.1-or-later
"""[F1] Nuit 6, retours de l'utilisateur sur la carpe koï (1,15 M triangles) : « Arrêter le calcul » laissait les
8 processus de calcul tourner, un nouveau calcul ne les arrêtait pas, des documents temporaires « tmpXXXX »
apparaissaient dans l'arbre pendant le calcul, le dialogue « Usinage rotatif » restait vide pendant le calcul.
Scénarios d'interface : ``tests/gui_scenarios_f1.py`` (``f1-carp-stop``, ``f1-carp-again``)."""

import os
import subprocess
import tempfile
import threading
import time
import unittest
import unittest.mock

import FreeCAD

from cam2027.project import operations as opsmod
from cam2027.project import workers
from tests.test_jour4_c2 import _FakeGui, _python_work

EXE = os.path.join(FreeCAD.getHomePath(), "bin", "python.exe")
SLEEP = [EXE, "-I", "-c", "import time; time.sleep(600)"]


def _dead_soon(procs, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end and any(p.poll() is None for p in procs):
        time.sleep(0.05)
    return [p for p in procs if p.poll() is None]


class _Record(object):
    """``workers.start`` espionné : les processus lancés (arrêtés à la fin du test quoi qu'il arrive)."""

    def __init__(self, test):
        self.procs = []
        real = workers.start

        def start(*a, **k):
            p = real(*a, **k)
            self.procs.append(p)
            return p

        workers.start = start
        test.addCleanup(setattr, workers, "start", real)
        test.addCleanup(lambda: [p.kill() for p in self.procs if p.poll() is None])


class TestStopKillsWorkers(unittest.TestCase):
    def test_stop_kills_every_rotary_worker_even_when_they_end_slowly(self):
        """BLOQUANT (point 4 a) : « Arrêter le calcul » pendant une ébauche 4 axes, les 8 processus ont CONTINUÉ
        (l'utilisateur en a tué 7 à la main). L'arrêt est levé dans l'attente des processus ; leur nettoyage
        (``p.kill()`` puis ``p.wait(5)`` chacun : un processus de 1 Go met du temps à finir) était de nouveau
        interrompu par l'arrêt répété toutes les 0,3 s : un seul processus tué. Tous doivent l'être."""
        import numpy as np

        from cam2027.project import parallel_rotary
        from tests.test_v4_v1 import BALL, _model, _mushroom

        rec = _Record(self)
        real_wait = subprocess.Popen.wait

        def slow_wait(proc, timeout=None):
            if proc in rec.procs:
                _python_work(0.5)  # fin d'un gros processus : plus long que l'intervalle de l'arrêt répété
            return real_wait(proc, timeout)

        subprocess.Popen.wait = slow_wait
        self.addCleanup(setattr, subprocess.Popen, "wait", real_wait)
        jobs = [(float(a), np.linspace(-20.0, 20.0, 400)) for a in range(0, 360, 2)]
        with _FakeGui():
            with self.assertRaises(opsmod.ComputationStopped):
                with opsmod.GuiTicker():
                    threading.Timer(1.0, opsmod.GuiTicker.stop).start()
                    with unittest.mock.patch.dict(os.environ, {parallel_rotary.ENV_SWITCH: "1"}):
                        parallel_rotary.heights(_model(_mushroom()), jobs, BALL, 3.5)
        self.assertGreaterEqual(len(rec.procs), 2)
        self.assertEqual(_dead_soon(rec.procs, 2.0), [])

    def test_stop_all_kills_workers_left_by_a_previous_computation(self):
        """BLOQUANT (point 4 b) : un 2e calcul lancé, le pool du 1er tournait encore (16 processus à 100 %, 15 Go).
        ``workers.stop_all`` (appelé au début de chaque calcul lancé de l'interface et après « Arrêter ») arrête
        tous les processus de calcul encore vivants, même pendant un arrêt répété."""
        rec = _Record(self)
        old = [workers.start(SLEEP) for _k in range(3)]
        with _FakeGui():
            with opsmod.GuiTicker():
                opsmod.GuiTicker.stop()
                workers.stop_all()  # protégé de l'arrêt répété
                try:
                    _python_work(1.0)
                except opsmod.ComputationStopped:
                    pass
        self.assertEqual(_dead_soon(old, 2.0), [])
        self.assertEqual(len(rec.procs), 3)
        self.assertEqual(workers.live(), [])


class TestTemporaryDocuments(unittest.TestCase):
    def test_tool_shape_documents_stay_out_of_the_tree(self):
        """MAJEUR (points 4 et 6) : « tmp8vad_j02 », « tmp41oz3xbi » visibles dans l'arbre pendant le calcul. FreeCAD
        lit la forme d'une fraise dans un document ouvert caché depuis un fichier temporaire
        (``ShapeDocFromBytes``) ; pendant une action Fraiz (``undo.transaction``) sa fermeture attend la fin de
        l'action, calcul compris : le document restait listé dans l'arbre. Ouvert pendant une action, il est
        temporaire (hors de l'arbre)."""
        import Part

        from cam2027.project import undo

        src = FreeCAD.newDocument("F1Shape")
        src.addObject("Part::Feature", "Box").Shape = Part.makeBox(1, 1, 1)
        tmp = tempfile.NamedTemporaryFile(suffix=".FCStd", delete=False)
        tmp.close()
        src.saveAs(tmp.name)
        FreeCAD.closeDocument(src.Name)
        self.addCleanup(os.remove, tmp.name)
        doc = FreeCAD.newDocument("F1Main")
        doc.UndoMode = 1  # comme dans l'interface (0 en console)
        self.addCleanup(lambda: "F1Main" in FreeCAD.listDocuments() and FreeCAD.closeDocument("F1Main"))
        with undo.transaction(doc, "F1"):
            other = FreeCAD.openDocument(tmp.name, hidden=True)  # comme ShapeDocFromBytes
            name = other.Name
            self.assertTrue(other.Temporary)
            FreeCAD.closeDocument(name)  # différée jusqu'à la fin de l'action
            self.assertIn(name, FreeCAD.listDocuments())
            doc.addObject("Part::Feature", "After")
        self.assertNotIn(name, FreeCAD.listDocuments())
        # l'objet créé après la copie reste annulable (raison de la fermeture différée)
        self.assertIsNotNone(doc.getObject("After"))
        doc.undo()
        self.assertIsNone(doc.getObject("After"))

    def test_documents_opened_outside_an_action_unchanged(self):
        import Part

        src = FreeCAD.newDocument("F1Plain")
        src.addObject("Part::Feature", "Box").Shape = Part.makeBox(1, 1, 1)
        tmp = tempfile.NamedTemporaryFile(suffix=".FCStd", delete=False)
        tmp.close()
        src.saveAs(tmp.name)
        FreeCAD.closeDocument(src.Name)
        self.addCleanup(os.remove, tmp.name)
        doc = FreeCAD.openDocument(tmp.name, hidden=True)
        self.assertFalse(doc.Temporary)
        FreeCAD.closeDocument(doc.Name)

