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
        self.assertEqual(_dead_soon(rec.procs, 10.0), [])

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
        self.assertEqual(_dead_soon(old, 10.0), [])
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



class TestNoSerialFallbackInTheInterface(unittest.TestCase):
    """BLOQUANT (point 9) : l'utilisateur a arrêté les 8 processus de la finition 4 axes ; Fraiz a refait tout le
    calcul EN SÉRIE dans le fil de l'interface (4 cœurs, « Ne répond pas », mémoire qui monte), il a dû le tuer et a
    perdu son projet. Dans l'interface, un processus tué ou figé annule le calcul avec un message clair."""

    def _jobs(self):
        import numpy as np

        return [(float(a), np.linspace(-20.0, 20.0, 400)) for a in range(0, 360, 2)]

    def test_killed_worker_cancels_with_a_clear_message_never_in_series(self):
        from cam2027.i18n import UserError, tr_msg
        from cam2027.project import rotary
        from tests.test_v4_v1 import BALL, _model, _mushroom

        rec = _Record(self)
        serial = []
        real_heights = rotary.RotaryModel.heights

        def counted(model, *a, **k):
            serial.append(1)
            return real_heights(model, *a, **k)

        rotary.RotaryModel.heights = counted
        self.addCleanup(setattr, rotary.RotaryModel, "heights", real_heights)

        def kill_one():
            end = time.time() + 20
            while not rec.procs and time.time() < end:
                time.sleep(0.05)
            time.sleep(0.5)
            rec.procs[0].kill()  # comme l'utilisateur, par PID

        threading.Thread(target=kill_one, daemon=True).start()
        model = _model(_mushroom())
        with _FakeGui():
            with unittest.mock.patch.dict(os.environ, {"CAM2027_PARALLEL_ROTARY": "1"}):
                with self.assertRaises(UserError) as ctx:
                    rotary._heights(model, self._jobs(), rotary.cutter_from_spec(BALL), 3.5, BALL)
        self.assertIsInstance(ctx.exception, workers.WorkerFailed)
        self.assertEqual(serial, [])  # rien refait en série dans le fil de l'interface
        self.assertIn("stopped unexpectedly", str(ctx.exception))
        self.assertIn("arrêté de façon inattendue", tr_msg(ctx.exception)) if __import__(
            "cam2027.i18n", fromlist=["language"]).language() == "fr" else None
        self.assertEqual(_dead_soon(rec.procs, 10.0), [])

    def test_console_keeps_the_serial_reference(self):
        """Hors interface (tests, scripts) : même repli en série qu'avant (chemin de référence)."""
        p = workers.start([EXE, "-I", "-c", "import sys; sys.exit(3)"])
        p.wait(300)  # machine chargée : un processus de priorité basse démarre lentement
        self.assertIsNone(workers.failed(p))

    def test_stalled_worker_cancels_in_the_interface(self):
        saved = workers.STALL_MIN_S
        workers.STALL_MIN_S = 2.0
        self.addCleanup(setattr, workers, "STALL_MIN_S", saved)
        procs = [workers.start([EXE, "-I", "-c", "pass"]), workers.start(SLEEP)]
        self.addCleanup(lambda: [p.kill() for p in procs if p.poll() is None])
        with _FakeGui():
            with self.assertRaises(workers.WorkerFailed):
                workers.wait(procs)
        self.assertEqual(_dead_soon(procs, 10.0), [])


class TestRecoveryCopy(unittest.TestCase):
    """MAJEUR (point 9) : projet jamais enregistré perdu avec Fraiz. Copie de secours avant chaque long calcul."""

    def _doc(self, name):
        import Part

        doc = FreeCAD.newDocument(name)
        self.addCleanup(lambda: name in FreeCAD.listDocuments() and FreeCAD.closeDocument(name))
        doc.addObject("Part::Feature", "Box").Shape = Part.makeBox(10, 20, 30)
        doc.recompute()
        return doc

    def test_never_saved_project_copied_to_the_recovery_folder(self):
        from cam2027.project import recovery

        doc = self._doc("F1Unsaved")
        folder = os.path.join(FreeCAD.getUserAppDataDir(), "Fraiz-recovery")
        existed = os.path.isdir(folder)
        self.addCleanup(lambda: existed or not os.path.isdir(folder) or os.listdir(folder) or os.rmdir(folder))
        path = recovery.save_before_computation(doc)
        self.addCleanup(lambda: path and os.path.isfile(path) and os.remove(path))
        self.assertEqual(os.path.dirname(path), os.path.join(FreeCAD.getUserAppDataDir(), "Fraiz-recovery"))
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(doc.FileName, "")  # le document n'est pas devenu la copie
        self.assertEqual(recovery.LAST["path"], path)
        copy = FreeCAD.openDocument(path, hidden=True)
        try:
            self.assertAlmostEqual(copy.getObject("Box").Shape.Volume, 6000.0, 6)
        finally:
            FreeCAD.closeDocument(copy.Name)

    def test_saved_project_copy_next_to_it_project_untouched(self):
        from cam2027.project import recovery

        tmp = tempfile.mkdtemp(prefix="cam2027-f1-rec-")
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        doc = self._doc("F1Saved")
        project = os.path.join(tmp, "Carpe.FCStd")
        doc.saveAs(project)
        before = open(project, "rb").read()
        doc.addObject("Part::Feature", "Later").Shape = __import__("Part").makeSphere(3)
        path = recovery.save_before_computation(doc)  # console : tenu pour modifié
        self.assertEqual(path, os.path.join(tmp, "Carpe.recovery.FCStd"))
        self.assertEqual(open(project, "rb").read(), before)  # jamais le projet lui-même
        self.assertEqual(os.path.normcase(doc.FileName), os.path.normcase(project))
        first = os.path.getmtime(path)
        time.sleep(1.1)
        self.assertEqual(recovery.save_before_computation(doc), path)  # copie récente : pas réécrite (~25 s figé)
        self.assertEqual(os.path.getmtime(path), first)
        with unittest.mock.patch.object(recovery, "MIN_INTERVAL_S", 0.0):
            self.assertEqual(recovery.save_before_computation(doc), path)  # remplace sa propre copie
        self.assertGreater(os.path.getmtime(path), first)
        self.assertEqual(sorted(os.listdir(tmp)), ["Carpe.FCStd", "Carpe.recovery.FCStd"])  # aucun reste


class TestWorkersYieldToTheInterface(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "classes de priorité Windows")
    def test_workers_normal_priority_unless_the_setting_lowers_it(self):
        """MAJEUR (point 6, mesure de l'utilisateur) : en priorité « inférieure à la normale », toute charge normale
        (un jeu, d'autres calculs) affamait les processus de calcul (3 s de processeur en 2,5 min). Priorité de Fraiz
        (normale) par défaut ; le réglage « Processus de calcul en priorité basse » la baisse. Les drapeaux donnés par
        l'appelant (sans fenêtre) restent."""
        import ctypes

        k32 = ctypes.WinDLL("kernel32")
        k32.GetPriorityClass.restype = ctypes.c_uint32
        k32.GetPriorityClass.argtypes = (ctypes.c_void_p,)
        g = FreeCAD.ParamGet(workers.PARAMS)
        saved = g.GetBool("LowPriorityWorkers", False) if g.GetBool("LowPriorityWorkers", False) ==             g.GetBool("LowPriorityWorkers", True) else None
        self.addCleanup(lambda: g.RemBool("LowPriorityWorkers") if saved is None else g.SetBool("LowPriorityWorkers",
                                                                                                 saved))
        g.RemBool("LowPriorityWorkers")
        self.assertFalse(workers.low_priority())
        normal = [workers.start(SLEEP), workers.start(SLEEP, creationflags=subprocess.CREATE_NO_WINDOW)]
        self.addCleanup(workers.kill_workers, normal)
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        mine = k32.GetPriorityClass(k32.GetCurrentProcess())  # Fraiz : normale (la suite peut tourner plus bas)
        for p in normal:
            self.assertEqual(k32.GetPriorityClass(int(p._handle)), mine)  # celle de Fraiz, jamais baissée
        workers.set_low_priority(True)
        low = [workers.start(SLEEP), workers.start(SLEEP, creationflags=subprocess.CREATE_NO_WINDOW)]
        self.addCleanup(workers.kill_workers, low)
        for p in low:
            self.assertEqual(k32.GetPriorityClass(int(p._handle)), 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS

    @unittest.skipUnless(os.name == "nt", "mode efficacité de Windows 11")
    def test_workers_and_fraiz_not_throttled_by_windows(self):
        """MAJEUR (point 6) : Fraiz en arrière-plan pendant le calcul (l'utilisateur dans une autre fenêtre), Windows
        le bridait (EcoQoS) avec ses processus : fil de l'interface prêt mais à 2 % d'un cœur, « Ne répond pas ».
        Les processus de calcul et Fraiz lui-même (``full_speed``, au début de chaque calcul) ne sont pas bridés."""
        import ctypes
        from ctypes import wintypes

        class State(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

        k32 = ctypes.WinDLL("kernel32")
        k32.GetProcessInformation.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        k32.GetCurrentProcess.restype = wintypes.HANDLE

        def state(handle):
            s = State(1, 0, 0)
            self.assertTrue(k32.GetProcessInformation(handle, 4, ctypes.byref(s), ctypes.sizeof(s)))
            return s.ControlMask & 1, s.StateMask & 1

        p = workers.start(SLEEP)
        self.addCleanup(workers.kill_workers, [p])
        self.assertEqual(state(wintypes.HANDLE(int(p._handle))), (1, 0))
        self.assertTrue(workers.full_speed())
        self.assertEqual(state(k32.GetCurrentProcess()), (1, 0))


class TestRecoveryCopyFast(unittest.TestCase):
    def test_fast_copy_restores_the_user_preferences(self):
        """La copie de la carpe prenait 152 s (BREP texte, compression 7) : Fraiz figé avant chaque calcul. Copie en
        BREP binaire, compression 1 (comme la récupération automatique de FreeCAD), préférences rétablies, copie
        relue à l'identique."""
        import Part

        from cam2027.project import recovery

        g = FreeCAD.ParamGet(recovery._FastSave.PARAMS)
        before = (g.GetBool("SaveBinaryBrep", False), g.GetBool("SaveBinaryBrep", True),
                  g.GetInt("CompressionLevel", 7), g.GetInt("CompressionLevel", 3))
        doc = FreeCAD.newDocument("F1Fast")
        self.addCleanup(lambda: "F1Fast" in FreeCAD.listDocuments() and FreeCAD.closeDocument("F1Fast"))
        doc.addObject("Part::Feature", "S").Shape = Part.makeSphere(5).fuse(Part.makeBox(3, 3, 12))
        path = recovery.save_before_computation(doc)
        self.addCleanup(lambda: path and os.path.isfile(path) and os.remove(path))
        after = (g.GetBool("SaveBinaryBrep", False), g.GetBool("SaveBinaryBrep", True),
                 g.GetInt("CompressionLevel", 7), g.GetInt("CompressionLevel", 3))
        self.assertEqual(after, before)
        copy = FreeCAD.openDocument(path, hidden=True)
        try:
            self.assertAlmostEqual(copy.getObject("S").Shape.Volume, doc.getObject("S").Shape.Volume, 6)
        finally:
            FreeCAD.closeDocument(copy.Name)


class TestNoAutomaticRestartAfterStop(unittest.TestCase):
    """BLOQUANT (points 4 et 6) : « Arrêter le calcul » d'une ébauche 4 axes sur la carpe, et 250 ms plus tard le
    recalcul automatique (E7) relançait la même opération, périmée puisque arrêtée : 8 nouveaux processus, Fraiz
    de nouveau occupé (vu dans le scénario ``f1-carp-stop``). Idem après un processus de calcul tué (point 9)."""

    def setUp(self):
        from cam2027.project import autorecompute
        from tests.test_n6_post4 import project
        from tests.test_nuit5_c4 import _app

        self.auto = autorecompute
        self.app = _app()
        self.pref = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/CAM2027")
        self.previous = self.pref.GetBool("AutoRecomputeRotary", True)
        self.pref.RemBool("AutoRecomputeRotary")
        self.auto.install()
        self.proj, self.source = project("F1 hold")

    def tearDown(self):
        self.auto.uninstall()
        self.proj.close()
        self.pref.SetBool("AutoRecomputeRotary", self.previous)

    def edit(self, z=5.0):
        import Part

        self.source.Shape = self.source.Shape.cut(Part.makeBox(8., 10., 4., FreeCAD.Vector(2., -5., z)))
        self.proj.doc.recompute()

    def settle(self):
        from PySide import QtCore

        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(800, loop.quit)
        loop.exec_()

    def _count(self):
        from cam2027.project.project import Project

        real = Project._generate_wrap
        calls = []

        def spy(proj, op):
            calls.append(op.Name)
            return real(proj, op)

        patcher = unittest.mock.patch.object(Project, "_generate_wrap", spy)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    def test_stopped_operation_is_not_restarted_until_the_model_changes(self):
        from tests.test_n6_post4 import operation

        operation(self.proj, "rotary4_rough")
        self.edit()
        self.auto.hold(self.proj)  # comme busy.__exit__ après « Arrêter le calcul »
        calls = self._count()
        self.settle()
        self.auto.flush(self.proj)
        self.assertEqual(calls, [])
        self.edit(z=6.0)  # nouveau changement du modèle : recalcul automatique de nouveau
        self.settle()
        self.assertEqual(len(calls), 1)

    def test_failed_operation_is_not_retried_at_once(self):
        from cam2027.i18n import UserError
        from tests.test_n6_post4 import operation

        op = operation(self.proj, "rotary4_rough")
        self.edit()
        self.proj._wrap_failed(op, UserError("A computation process stopped unexpectedly (exit code {code}): the "
                                             "computation was cancelled so that Fraiz stays responsive. Run the "
                                             "computation again; if this happens again, close other programs to "
                                             "free memory.", code=1))
        calls = self._count()
        self.settle()
        self.assertEqual(calls, [])


class TestProgressShown(unittest.TestCase):
    def test_busy_window_shows_percentage_and_time_left(self):
        """Point 8 (interface du lot F6, ``project.progress``) : la fenêtre « Calcul des parcours » montre le
        pourcentage et le temps restant, lus par une minuterie du fil de l'interface (jamais d'appel Qt depuis le
        calcul) ; sans le module d'avancement, rien ne change."""
        import sys
        import types

        from PySide import QtWidgets

        from cam2027.gui import commands
        from tests.test_nuit5_c4 import _app

        _app()
        fake = types.ModuleType("cam2027.project.progress")
        fake.current = lambda: {"label": "rotary", "done": 42, "total": 100, "fraction": 0.42, "elapsed": 60.0,
                                "remaining": 180.0, "estimate": None}
        fake.text = lambda state=None: "42 % fait, environ 3 min restantes"
        b = commands.busy("Calcul des parcours...")
        b.dialog = QtWidgets.QProgressDialog()
        self.addCleanup(b.dialog.deleteLater)
        with unittest.mock.patch.dict(sys.modules, {"cam2027.project.progress": fake}):
            import cam2027.project as pkg

            with unittest.mock.patch.object(pkg, "progress", fake, create=True):
                b.show_progress()
        self.assertIn("42 % fait, environ 3 min restantes", b.dialog.labelText())
        self.assertIn("Calcul des parcours...", b.dialog.labelText())
        fake.current = lambda: None
        b.dialog.setLabelText("x")
        with unittest.mock.patch.dict(sys.modules, {"cam2027.project.progress": fake}):
            with unittest.mock.patch.object(pkg, "progress", fake, create=True):
                b.show_progress()  # hors calcul : inchangé
        self.assertEqual(b.dialog.labelText(), "x")


class TestRecoveryNeverFreezes(unittest.TestCase):
    def test_no_copy_of_a_document_with_huge_imported_surfaces(self):
        """F8 / point 9 : la copie de la carpe (surface importée de 1,15 M faces, 648 Mo de BREP) figeait Fraiz 24 s
        d'un seul appel ; chez l'utilisateur, un projet de 356 Mo. Au-delà de ``MAX_SURFACE_FACES`` faces de surfaces
        importées (comptées par leur maillage, sans parcourir la forme), pas de copie : avertissement, rien écrit."""
        import Mesh
        import Part

        from cam2027.project import importers, recovery

        doc = FreeCAD.newDocument("F1Huge")
        self.addCleanup(lambda: "F1Huge" in FreeCAD.listDocuments() and FreeCAD.closeDocument("F1Huge"))
        src = doc.addObject("Mesh::Feature", "Carp")
        src.Mesh = Mesh.createSphere(10.0, 50)
        surf = doc.addObject("Part::Feature", "Carp_surface")
        surf.Shape = Part.makeSphere(10.0)
        surf.addProperty("App::PropertyBool", importers.MESH_SURFACE_PROPERTY, "CAM2027", "")
        setattr(surf, importers.MESH_SURFACE_PROPERTY, True)
        self.assertEqual(recovery.surface_faces(doc), src.Mesh.CountFacets)
        with unittest.mock.patch.object(recovery, "MAX_SURFACE_FACES", src.Mesh.CountFacets - 1):
            t0 = time.time()
            self.assertIsNone(recovery.save_before_computation(doc))
            self.assertLess(time.time() - t0, 1.0)
        self.assertEqual(recovery.LAST.get("skipped"), src.Mesh.CountFacets)
        path = recovery.path_for(doc)
        self.assertFalse(os.path.exists(path) or os.path.exists(path[:-len(".FCStd")] + ".part.FCStd"))
        path = recovery.save_before_computation(doc)  # sous le seuil : copie
        self.addCleanup(lambda: path and os.path.isfile(path) and os.remove(path))
        self.assertTrue(path and os.path.isfile(path))
