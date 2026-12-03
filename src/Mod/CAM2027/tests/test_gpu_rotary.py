# SPDX-License-Identifier: LGPL-2.1-or-later
"""Hauteurs de la finition 3D rotative sur la carte graphique (``cam2027.gpu``) : mêmes hauteurs que le CPU
(OpenCamLib) à 0,001 mm près (résolution du G-code Grbl), mêmes points sans contact ; repli automatique sur le
CPU sans GPU, sans pyopencl, quand le processus GPU plante ou ne répond plus.

Les comparaisons sont sautées sans pyopencl (``CAM2027_GPU_SITE`` : dossier où il est installé) ou sans carte
OpenCL en double précision ; les tests de repli tournent partout."""

import os
import time
import unittest

TOL = 1e-3


def _bumpy_model(nx=120, na=100):
    """Cylindre bosselé le long de X (rayon 12 ± 4, 60 mm), ouvert aux deux bouts : ``RotaryModel``."""
    import numpy as np

    from cam2027.project import rotary

    x = np.linspace(0.0, 60.0, nx)
    t = np.linspace(0.0, 2 * np.pi, na, endpoint=False)
    X, T = np.meshgrid(x, t, indexing="ij")
    r = 12.0 + 3.0 * np.sin(X / 5.0) * np.cos(3 * T) + 1.0 * np.sin(X * 1.3 + 5 * T)
    v = np.stack([X.ravel(), (r * np.cos(T)).ravel(), (r * np.sin(T)).ravel()], axis=1)
    i, j = np.meshgrid(np.arange(nx - 1), np.arange(na), indexing="ij")
    a, b = (i * na + j).ravel(), (i * na + (j + 1) % na).ravel()
    c, d = ((i + 1) * na + j).ravel(), ((i + 1) * na + (j + 1) % na).ravel()
    m = rotary.RotaryModel.__new__(rotary.RotaryModel)
    m.v = v
    m.f = np.vstack([np.stack([a, b, c], 1), np.stack([b, d, c], 1)]).astype(np.int64)
    m.y, m.z = v[:, 1], v[:, 2]
    m.r = np.hypot(m.y, m.z)
    return m


def _jobs():
    import numpy as np

    xs = np.linspace(-5.0, 65.0, 701)
    return [(th, xs, dy) for th in (0.0, 0.3, 1.7, 3.14159, 5.0, 6.2) for dy in (0.0, 1.5)]


class _Env(object):
    """Variables d'environnement posées le temps d'un test (``None`` : retirée)."""

    def __init__(self, **values):
        self.values = values

    def __enter__(self):
        self.old = {k: os.environ.get(k) for k in self.values}
        for k, v in self.values.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        from cam2027.gpu import runner

        runner.reset()
        runner.reset_detection()
        return self

    def __exit__(self, *exc):
        from cam2027.gpu import runner

        runner.reset()
        runner.reset_detection()
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class _Pref(object):
    """Préférence « Utiliser la carte graphique » dans un groupe de test (jamais celui de l'utilisateur) :
    ``None`` = automatique, True / False = choix de l'utilisateur."""

    TEST_PARAM = "User parameter:BaseApp/Preferences/CAM2027Test"

    def __init__(self, value):
        self.value = value

    def __enter__(self):
        import FreeCAD

        from cam2027.gpu import runner

        self.old = runner.PARAM
        runner.PARAM = self.TEST_PARAM
        FreeCAD.ParamGet(self.TEST_PARAM).RemString(runner.PREF_KEY)
        if self.value is not None:
            runner.set_preference(self.value)
        return self

    def __exit__(self, *exc):
        import FreeCAD

        from cam2027.gpu import runner

        FreeCAD.ParamGet(self.TEST_PARAM).RemString(runner.PREF_KEY)
        runner.PARAM = self.old


def _site():
    return os.environ.get("CAM2027_GPU_SITE", "")


def _gpu_available():
    """pyopencl trouvable et une carte OpenCL double précision (essai dans un processus à part)."""
    import subprocess
    import sys

    site = _site()
    if not site or not os.path.isdir(os.path.join(site, "pyopencl")):
        return False
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import pyopencl as cl; "
            "sys.exit(0 if any(d.double_fp_config for p in cl.get_platforms() for d in p.get_devices()) else 1)")
    from cam2027.gpu import runner

    exe = runner._python()
    try:
        return subprocess.run([exe, "-I", "-c", code, site], timeout=120, capture_output=True).returncode == 0
    except Exception:
        return False


class TestGpuName(unittest.TestCase):
    """Nom affiché de la carte : nom commercial AMD (« AMD Radeon RX 7900 XTX ») plutôt que le nom de puce
    (« gfx1100 ») ; nom de puce si l'extension AMD manque. Sans carte : faux périphérique."""

    def _dev(self, board=None):
        class Dev(object):
            name = "gfx1100 "
            version = "OpenCL 2.0 AMD-APP (3686.0) "

            @property
            def board_name_amd(self):
                if board is None:
                    raise RuntimeError("clGetDeviceInfo failed: INVALID_VALUE")
                return board

        return Dev()

    def _name(self, dev):
        from cam2027.gpu import drop

        eng = drop.Engine.__new__(drop.Engine)
        eng.dev = dev
        return eng.name()

    def test_amd_board_name(self):
        self.assertEqual(self._name(self._dev("AMD Radeon RX 7900 XTX\x00")),
                         "AMD Radeon RX 7900 XTX (OpenCL 2.0 AMD-APP (3686.0))")

    def test_device_name_without_amd_extension(self):
        self.assertEqual(self._name(self._dev()), "gfx1100 (OpenCL 2.0 AMD-APP (3686.0))")


class TestGpuSettings(unittest.TestCase):
    """Dossier de pyopencl trouvé tout seul, préférence « Utiliser la carte graphique », variable d'environnement
    prioritaire, détection non bloquante et gardée, installation des wheels. Sans carte : la sonde est remplacée
    (aucun contexte OpenCL, aucun processus GPU)."""

    def setUp(self):
        import tempfile

        from cam2027.gpu import runner

        self.tmp = tempfile.mkdtemp(prefix="gpu-settings-")
        self.real_probe = runner._probe

    def tearDown(self):
        import shutil

        from cam2027.gpu import runner

        runner._probe = self.real_probe
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _wait(self):
        from cam2027.gpu import runner

        t = runner._DETECT["thread"]
        if t is not None:
            t.join(30)
            self.assertFalse(t.is_alive())

    def test_site_auto_discovery(self):
        from cam2027.gpu import install, runner

        with _Env(CAM2027_GPU_SITE=None, CAM2027_GPU_DIR=self.tmp):
            self.assertEqual(install.default_site(), os.path.join(self.tmp, "site"))
            self.assertEqual(runner.site_dir(), "")  # rien d'installé
            os.makedirs(os.path.join(self.tmp, "site", "pyopencl"))
            self.assertEqual(runner.site_dir(), os.path.join(self.tmp, "site"))  # trouvé sans variable
            os.environ["CAM2027_GPU_SITE"] = "elsewhere"
            self.assertEqual(runner.site_dir(), "elsewhere")  # la variable l'emporte
            os.environ["CAM2027_GPU_SITE"] = ""
            self.assertEqual(runner.site_dir(), "")  # vide : volontairement aucun dossier

    def test_site_in_the_install_folder_first(self):
        """Copie autonome de Fraiz (Fraiz-test, Fraiz-gpu) : pyopencl dans ``<dossier de Fraiz>/gpu/site`` est pris
        avant celui de l'utilisateur, sans variable ni lanceur."""
        from cam2027.gpu import install, runner

        home = os.path.join(self.tmp, "Fraiz-copy")
        real = install._home
        install._home = lambda: home + os.sep
        try:
            with _Env(CAM2027_GPU_SITE=None, CAM2027_GPU_DIR=os.path.join(self.tmp, "user")):
                os.makedirs(os.path.join(self.tmp, "user", "site", "pyopencl"))
                self.assertEqual(runner.site_dir(), os.path.join(self.tmp, "user", "site"))  # pas de copie : utilisateur
                os.makedirs(os.path.join(home, "gpu", "site", "pyopencl"))
                self.assertEqual(os.path.normpath(runner.site_dir()), os.path.join(home, "gpu", "site"))
                os.environ["CAM2027_GPU_SITE"] = "elsewhere"
                self.assertEqual(runner.site_dir(), "elsewhere")  # la variable l'emporte toujours
        finally:
            install._home = real

    def test_default_dir_is_per_user_and_outside_freecad(self):
        from cam2027.gpu import install

        with _Env(CAM2027_GPU_DIR=None, LOCALAPPDATA=self.tmp):
            self.assertEqual(install.default_dir(), os.path.join(self.tmp, "Fraiz", "gpu"))

    def test_preference_round_trip(self):
        from cam2027.gpu import runner

        with _Pref(None):
            self.assertIsNone(runner.preference())
            runner.set_preference(True)
            self.assertIs(runner.preference(), True)
            runner.set_preference(False)
            self.assertIs(runner.preference(), False)
            runner.set_preference(None)
            self.assertIsNone(runner.preference())

    def test_env_overrides_preference(self):
        from cam2027.gpu import runner

        runner._probe = lambda site: (False, "no_site", "")
        with _Pref(False), _Env(CAM2027_GPU="1"):
            self.assertTrue(runner.enabled())
        with _Pref(True), _Env(CAM2027_GPU="0"):
            self.assertFalse(runner.enabled())
        with _Pref(True), _Env(CAM2027_GPU=None):
            self.assertTrue(runner.enabled())  # variable absente : la préférence décide
        with _Pref(False), _Env(CAM2027_GPU=None):
            self.assertFalse(runner.enabled())
        with _Pref(True), _Env(CAM2027_GPU="oui"):  # valeur inconnue : ignorée
            self.assertTrue(runner.enabled())

    def test_detection_cached_and_default_on_when_usable(self):
        from cam2027.gpu import runner

        calls = []

        def probe(site):
            calls.append(site)
            return True, "Fake GPU 9000", ""

        runner._probe = probe
        with _Pref(None), _Env(CAM2027_GPU=None, CAM2027_GPU_SITE=self.tmp):
            self.assertEqual(runner.detection()["state"], "idle")
            runner.start_detection()
            self._wait()
            self.assertEqual(runner.detection()["state"], "ok")
            self.assertEqual(runner.detection()["name"], "Fake GPU 9000")
            self.assertTrue(runner.enabled())  # automatique + carte utilisable = activé
            for _ in range(3):
                runner.start_detection()
                runner.enabled()
            self.assertEqual(len(calls), 1)  # gardée en mémoire : une seule sonde
            self.assertIn("Fake GPU 9000", runner.status_text())
            runner.set_preference(False)  # l'utilisateur le coupe
            self.assertFalse(runner.enabled())
            self.assertEqual(len(calls), 1)
            os.environ["CAM2027_GPU_SITE"] = os.path.join(self.tmp, "other")  # autre dossier : nouvelle sonde
            runner.start_detection()
            self._wait()
            self.assertEqual(len(calls), 2)

    def test_default_off_without_usable_gpu(self):
        from cam2027.gpu import runner

        for code in ("no_site", "no_gpu", "failed"):
            runner._probe = lambda site, code=code: (False, code, "driver says no")
            with _Pref(None), _Env(CAM2027_GPU=None, CAM2027_GPU_SITE=self.tmp):
                runner.start_detection()
                self._wait()
                self.assertEqual(runner.detection()["state"], "none")
                self.assertEqual(runner.detection()["code"], code)
                self.assertFalse(runner.enabled(), code)
                self.assertIn("not usable" if os.environ.get("CAM2027_LANG") != "fr" else "inutilisable",
                              runner.status_text())

    def test_detection_does_not_block(self):
        import threading

        from cam2027.gpu import runner

        gate = threading.Event()
        runner._probe = lambda site: (gate.wait(30), "Slow GPU", "")
        with _Pref(None), _Env(CAM2027_GPU=None, CAM2027_GPU_SITE=self.tmp):
            t0 = time.time()
            self.assertFalse(runner.enabled())  # sonde en cours : CPU d'ici là
            self.assertLess(time.time() - t0, 1.0)
            self.assertEqual(runner.detection()["state"], "checking")
            gate.set()
            self._wait()
            self.assertTrue(runner.enabled())

    def test_real_probe_without_pyopencl_starts_nothing(self):
        from cam2027.gpu import runner

        ok, code, text = self.real_probe(os.path.join(self.tmp, "none"))
        self.assertFalse(ok)
        self.assertEqual(code, "no_site")
        self.assertIsNone(runner._STATE["proc"])

    def _fake_wheels(self, bad=None):
        """Faux wheels (zip) et manifeste correspondant ; ``bad`` : contenu d'une wheel qui ne correspond pas."""
        import hashlib
        import json
        import zipfile

        wheels = os.path.join(self.tmp, "wheels")
        os.makedirs(wheels)
        pkgs = []
        for name in ("pyopencl", "pytools"):
            path = os.path.join(wheels, "%s-1-py3-none-any.whl" % name)
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("%s/__init__.py" % name, "")
                z.writestr("%s-1.dist-info/licenses/LICENSE" % name, "MIT")
            digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
            pkgs.append({"name": name, "version": "1", "file": os.path.basename(path), "sha256": digest, "license": "MIT"})
        if bad:
            with open(os.path.join(wheels, pkgs[1]["file"]), "ab") as f:
                f.write(b"tampered")
        return wheels, {"python": "3.11", "platform": "win_amd64", "packages": pkgs}

    def test_install_unpacks_checked_wheels(self):
        from cam2027.gpu import install

        wheels, manifest = self._fake_wheels()
        orig = install.manifest
        install.manifest = lambda: manifest
        try:
            dest = os.path.join(self.tmp, "gpu")
            site = install.install(wheels, dest)
            self.assertEqual(site, os.path.join(dest, "site"))
            self.assertTrue(install.installed(site))
            self.assertTrue(os.path.isfile(os.path.join(site, "pytools", "__init__.py")))
            self.assertTrue(os.path.isfile(os.path.join(site, "THIRD-PARTY-LICENSES.md")))
            self.assertTrue(os.path.isfile(os.path.join(site, "pyopencl-1.dist-info", "licenses", "LICENSE")))
            install.install(wheels, dest)  # réinstallation : remplacée d'un bloc, rien de laissé
            self.assertEqual(sorted(os.listdir(dest)), ["installed.json", "site"])
        finally:
            install.manifest = orig

    def test_install_refuses_wrong_or_missing_wheel(self):
        from cam2027.gpu import install

        wheels, manifest = self._fake_wheels(bad=True)
        orig = install.manifest
        install.manifest = lambda: manifest
        try:
            dest = os.path.join(self.tmp, "gpu")
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                install.install(wheels, dest)
            self.assertFalse(os.path.exists(os.path.join(dest, "site")))  # rien installé
            with self.assertRaisesRegex(RuntimeError, "missing"):
                install.install(os.path.join(self.tmp, "empty"), dest)
        finally:
            install.manifest = orig

    def test_install_into_fraiz_folder(self):
        """``<Fraiz>/gpu/site`` + licences a cote, trouve ensuite par ``runner.site_dir`` ; SHA faux : refus, rien de laisse."""
        import shutil

        from cam2027.gpu import install, runner

        orig = install.manifest
        fraiz = os.path.join(self.tmp, "Fraiz")
        os.makedirs(fraiz)
        try:
            wheels, manifest = self._fake_wheels(bad=True)
            install.manifest = lambda: manifest
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                install.install_into_fraiz(wheels, fraiz)
            self.assertEqual(os.listdir(fraiz), [])  # ni gpu, ni dossier temporaire
            with self.assertRaisesRegex(RuntimeError, "not found"):
                install.install_into_fraiz(wheels, os.path.join(self.tmp, "nowhere"))
            self.assertFalse(os.path.exists(os.path.join(self.tmp, "nowhere")))
            shutil.rmtree(wheels)
            wheels, manifest = self._fake_wheels()
            install.manifest = lambda: manifest
            site = install.install_into_fraiz(wheels, fraiz)
            self.assertEqual(site, os.path.join(fraiz, "gpu", "site"))
            self.assertTrue(os.path.isfile(os.path.join(fraiz, "gpu", "THIRD-PARTY-LICENSES.md")))
            self.assertEqual(sorted(os.listdir(os.path.join(fraiz, "gpu"))),
                             ["THIRD-PARTY-LICENSES.md", "installed.json", "site"])
            real = install._home
            install._home = lambda: fraiz + os.sep
            try:
                with _Env(CAM2027_GPU_SITE=None, CAM2027_GPU_DIR=os.path.join(self.tmp, "user")):
                    self.assertEqual(os.path.normpath(runner.site_dir()), site)
            finally:
                install._home = real
        finally:
            install.manifest = orig

    def test_install_cli_into_fraiz_without_wheels_leaves_nothing(self):
        """Ligne de commande (celle de build-distribution) : wheels absentes => code 1, message, rien dans Fraiz."""
        import subprocess
        import sys

        from cam2027.gpu import install

        fraiz = os.path.join(self.tmp, "Fraiz")
        os.makedirs(fraiz)
        exe = sys.executable
        if not os.path.basename(exe).lower().startswith("python"):  # freecadcmd : le python est a cote
            exe = os.path.join(os.path.dirname(exe), "python.exe")
        if not os.path.isfile(exe):
            self.skipTest("no python.exe to run install.py")
        r = subprocess.run([exe, "-I", install.__file__, "--wheels", os.path.join(self.tmp, "none"), "--into-fraiz", fraiz],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("wheel missing", r.stderr)
        self.assertEqual(os.listdir(fraiz), [])

    def test_manifest_and_licenses_file_agree(self):
        """Les 5 paquets du manifeste, chacun avec sa licence, sont dans le fichier des licences."""
        from cam2027.gpu import install

        m = install.manifest()
        self.assertEqual([p["name"] for p in m["packages"]],
                         ["pyopencl", "pytools", "platformdirs", "typing_extensions", "siphash24"])
        with open(os.path.join(os.path.dirname(install.__file__), "THIRD-PARTY-LICENSES.md"), encoding="utf-8") as f:
            text = f.read()
        for p in m["packages"]:
            self.assertEqual(len(p["sha256"]), 64)
            self.assertRegex(text, r"\| %s \| %s \| %s" % (p["name"], p["version"], p["license"].split(" ")[0]))


class TestGpuFallback(unittest.TestCase):
    """Sans GPU utilisable : None (l'appelant calcule sur le CPU), aucune exception, GPU coupé pour la session."""

    def setUp(self):
        from cam2027.project.scallop import ocl_module

        self.model = _bumpy_model(40, 40)
        self.cutter = ocl_module().BallCutter(6.0, 50.0)

    def test_off_by_default(self):
        from cam2027.gpu import runner

        nowhere = os.path.join(os.path.dirname(__file__), "no-such-dir")
        # défaut (variable absente, préférence jamais choisie = automatique) : pas de carte utilisable -> CPU
        with _Env(CAM2027_GPU=None, CAM2027_GPU_SITE=nowhere, CAM2027_GPU_MIN="0"), _Pref(None):
            self.assertIsNone(runner.rotary_heights(self.model, _jobs(), self.cutter))
            runner._DETECT["thread"].join(30)
            self.assertEqual(runner.detection()["state"], "none")  # pyopencl absent : détecté sans lancer de processus
            self.assertFalse(runner.enabled())
            self.assertIsNone(runner.rotary_heights(self.model, _jobs(), self.cutter))
        # l'utilisateur l'a coupé : CPU, même avec une carte utilisable
        with _Env(CAM2027_GPU=None, CAM2027_GPU_SITE=nowhere, CAM2027_GPU_MIN="0"), _Pref(False):
            self.assertIsNone(runner.rotary_heights(self.model, _jobs(), self.cutter))
        # variable à 0 : CPU, même si l'utilisateur l'a activé
        with _Env(CAM2027_GPU="0", CAM2027_GPU_MIN="0"), _Pref(True):
            self.assertIsNone(runner.rotary_heights(self.model, _jobs(), self.cutter))

    def test_other_cutters_stay_on_cpu(self):
        from cam2027.gpu import runner
        from cam2027.project.scallop import ocl_module

        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):  # V pointu : pas encore sur le GPU (test_gpu_cutters)
            self.assertIsNone(runner.rotary_heights(self.model, _jobs(), ocl_module().ConeCutter(6.0, 0.5, 50.0)))
            self.assertEqual(runner.status(), (False, "not started"))  # ni processus lancé, ni GPU coupé

    def test_model_without_mesh_stays_on_cpu(self):
        """Modèle sans maillage (modèle factice des tests, autre modèle) : CPU, sans exception et sans couper le GPU
        pour la session (avant : AttributeError ``f`` dans ``wanted``, test_rot_k1 avec la carte)."""
        from cam2027.gpu import runner

        class Fake(object):
            def heights(self, *a, **k):
                return []

        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):
            self.assertFalse(runner.wanted(Fake(), _jobs(), self.cutter))
            self.assertIsNone(runner.rotary_heights(Fake(), _jobs(), self.cutter))
            self.assertIsNone(runner._STATE["disabled"])

    def test_time_given_to_the_gui_is_not_a_stall(self):
        """Un calcul relancé par l'interface pendant l'attente (``tick``) peut durer : ce temps ne compte pas dans le
        délai de blocage du processus GPU (sinon le GPU serait coupé à tort au retour)."""
        import queue

        from cam2027.gpu import runner

        q = queue.Queue()

        def tick():
            if q.empty():
                time.sleep(0.4)  # calcul imbriqué plus long que le délai
                q.put("D done")

        self.assertEqual(runner._next(q, 0.2, tick), "D done")
        with self.assertRaises(RuntimeError):  # sans réponse ni interface : délai dépassé
            runner._next(queue.Queue(), 0.2)

    def _falls_back(self, **env):
        """Le calcul par ``rotary._heights`` donne les hauteurs du CPU, le GPU est coupé avec une raison."""
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import rotary

        jobs = _jobs()[:3]
        cpu = [self.model.heights(j[0], j[1], self.cutter, 3.5, j[2]) for j in jobs]
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", **env):
            t0 = time.time()
            self.assertIsNone(runner.rotary_heights(self.model, jobs, self.cutter))
            took = time.time() - t0
            active, why = runner.status()
            self.assertFalse(active)
            self.assertTrue(why)
            self.assertIsNone(runner._STATE["proc"])
            out = rotary._heights(self.model, jobs, self.cutter, 3.5, None)  # GPU coupé : CPU directement
            for a, b in zip(cpu, out):
                np.testing.assert_array_equal(a, b)
        return took, why

    def test_missing_pyopencl(self):
        self._falls_back(CAM2027_GPU_SITE=os.path.join(os.path.dirname(__file__), "no-such-dir"))

    def test_no_pyopencl_in_python(self):
        self._falls_back(CAM2027_GPU_SITE="")

    def test_process_crash_at_start(self):
        self._falls_back(CAM2027_GPU_TEST_CRASH="start")

    def test_process_crash_during_task(self):
        self._falls_back(CAM2027_GPU_TEST_CRASH="task")

    def test_process_hang_times_out(self):
        took, why = self._falls_back(CAM2027_GPU_TEST_HANG="task", CAM2027_GPU_STALL_S="4")
        if "no answer" in why:  # processus GPU démarré, puis figé : arrêté au bout du délai
            self.assertLess(took, 4.0 + 60.0)

    def test_stall_delay_is_finite(self):
        """Délai NaN, infini, nul ou négatif : délai par défaut (un processus figé est toujours arrêté)."""
        from cam2027.gpu import runner

        for bad in ("nan", "inf", "-inf", "0", "-3", "abc"):
            with _Env(CAM2027_GPU_STALL_S=bad):
                self.assertEqual(runner._stall_s(), runner.STALL_S, bad)
        with _Env(CAM2027_GPU_STALL_S="4"):
            self.assertEqual(runner._stall_s(), 4.0)

    def test_failure_disables_for_session(self):
        from cam2027.gpu import runner

        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0", CAM2027_GPU_TEST_CRASH="start"):
            self.assertIsNone(runner.rotary_heights(self.model, _jobs()[:1], self.cutter))
            os.environ.pop("CAM2027_GPU_TEST_CRASH")
            t0 = time.time()
            self.assertIsNone(runner.rotary_heights(self.model, _jobs()[:1], self.cutter))  # pas de nouvel essai
            self.assertLess(time.time() - t0, 0.5)
            self.assertIsNone(runner._STATE["proc"])


@unittest.skipUnless(_gpu_available(), "pyopencl (CAM2027_GPU_SITE) or an OpenCL GPU with double precision missing")
class TestGpuMatchesCpu(unittest.TestCase):
    """Mêmes hauteurs que ``RotaryModel.heights`` (OpenCamLib) à 0,001 mm, mêmes NaN : boule, décalage ``dy``,
    corps plats au-dessus de la pointe, bouts de la pièce (contacts tangents)."""

    @classmethod
    def setUpClass(cls):
        from cam2027.project.scallop import ocl_module

        cls.model = _bumpy_model()
        cls.cutter = ocl_module().BallCutter(6.0, 50.0)

    def _compare(self, bodies):
        import numpy as np

        from cam2027.gpu import runner

        jobs = _jobs()
        cpu = [self.model.heights(j[0], j[1], self.cutter, 3.5, j[2], bodies) for j in jobs]
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):
            gpu = runner.rotary_heights(self.model, jobs, self.cutter, bodies)
            self.assertIsNotNone(gpu, runner.status())
            self.assertTrue(runner.status()[0])
        for (th, xs, dy), a, b in zip(jobs, cpu, gpu):
            np.testing.assert_array_equal(np.isnan(a), np.isnan(b), "theta %g dy %g" % (th, dy))
            ok = np.isfinite(a)
            self.assertTrue(ok.any())
            self.assertLessEqual(float(np.abs(a[ok] - b[ok]).max()), TOL, "theta %g dy %g" % (th, dy))

    def test_ball(self):
        self._compare(None)

    def test_nested_call_during_the_wait(self):
        """Dans Fraiz, l'attente du GPU garde l'interface vivante et le recalcul automatique peut y relancer un calcul
        de hauteurs : chacun doit recevoir ses propres hauteurs (avant : le second prenait la réponse du premier,
        tailles décalées, IndexError dans ``_refine``)."""
        import numpy as np

        from cam2027.gpu import runner

        jobs = _jobs()
        inner_jobs = [(j[0] + 0.3, j[1][::2], j[2]) for j in jobs[:5]]
        cpu = [self.model.heights(j[0], j[1], self.cutter, 3.5, j[2]) for j in jobs]
        cpu_in = [self.model.heights(j[0], j[1], self.cutter, 3.5, j[2]) for j in inner_jobs]
        inner, started, armed, at_start = [], [], [], []
        real = runner._keep_alive

        def keep_alive(gui):
            if not armed:  # démarrage du processus GPU : un calcul relancé ici passe sur le CPU
                if not at_start:
                    at_start.append(runner.rotary_heights(self.model, inner_jobs, self.cutter))
                return
            if not started:  # une fois, pendant l'attente de la requête (pas dans celle du calcul imbriqué)
                started.append(1)
                inner.append(runner.rotary_heights(self.model, inner_jobs, self.cutter))

        runner._keep_alive = keep_alive
        try:
            with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):
                runner.reset()
                runner.rotary_heights(self.model, jobs[:1], self.cutter)  # processus GPU démarré, pièce envoyée
                self.assertEqual(at_start, [None])
                self.assertTrue(runner.status()[0], runner.status())
                armed.append(1)
                # l'interface n'est appelée qu'après 50 ms sans ligne du processus GPU : machine chargée, ce temps
                # mort peut ne jamais venir ; la première attente de la requête (déjà envoyée) rend donc la main à
                # l'interface tout de suite, une fois, comme un rafraîchissement livré à ce moment-là
                real_next = runner._next

                def next_(q, stall, tick=None, done=None):
                    if tick is not None and not started:
                        tick()
                        if done is not None and done():
                            return None
                    return real_next(q, stall, tick, done)

                runner._next = next_
                try:
                    outer = runner.rotary_heights(self.model, jobs, self.cutter)
                finally:
                    runner._next = real_next
                self.assertIsNotNone(outer, runner.status())
                self.assertTrue(inner and inner[0] is not None, (started, runner.status()))
        finally:
            runner._keep_alive = real
        for ref, got in ((cpu, outer), (cpu_in, inner[0])):
            self.assertEqual([len(a) for a in ref], [len(b) for b in got])
            for a, b in zip(ref, got):
                np.testing.assert_array_equal(np.isnan(a), np.isnan(b))
                ok = np.isfinite(a)
                if ok.any():
                    self.assertLessEqual(float(np.abs(a[ok] - b[ok]).max()), TOL)

    def test_ball_with_bodies(self):
        self._compare([(4.0, 6.0), (8.0, 30.0), (20.0, 500.0)])

    def test_long_and_axis_facets(self):
        """Facettes longues en X (zones interdites : cylindres triangulés d'un bout à l'autre), facettes qui
        traversent l'axe ou passent tout près (gardées pour tous les angles, devant et derrière l'axe)."""
        import numpy as np

        from cam2027.project import rotary

        base = self.model
        na = 8  # 16 facettes longues : moins de 0,1 % du maillage, donc dans la liste des longues
        t = np.linspace(0.0, 2 * np.pi, na, endpoint=False)
        ring = np.stack([np.cos(t), np.sin(t)], axis=1)
        extra = [np.c_[np.full(na, 8.0), 14.0 * ring], np.c_[np.full(na, 52.0), 14.0 * ring]]  # long cylindre R14
        cross = np.array([[20.0, -6.0, -1.0], [24.0, 6.0, 0.5], [22.0, 0.3, 13.0],  # traverse l'axe
                          [30.0, -2.0, 2.5], [34.0, 2.0, 2.4], [32.0, 0.0, -15.0],
                          [40.0, -30.0, 3.0], [41.0, 30.0, 3.0], [40.5, 0.0, -2.0]])  # très large, près de l'axe
        v = np.vstack([base.v] + extra + [cross])
        n0 = len(base.v)
        i = np.arange(na)
        cyl = np.r_[np.c_[n0 + i, n0 + (i + 1) % na, n0 + na + i], np.c_[n0 + (i + 1) % na, n0 + na + (i + 1) % na,
                                                                         n0 + na + i]]
        k = n0 + 2 * na
        m = rotary.RotaryModel.__new__(rotary.RotaryModel)
        m.v = v
        m.f = np.vstack([base.f, cyl, [[k, k + 1, k + 2], [k + 3, k + 4, k + 5], [k + 6, k + 7, k + 8]]])
        m.y, m.z = v[:, 1], v[:, 2]
        m.r = np.hypot(m.y, m.z)
        old = type(self).model
        type(self).model = m
        try:
            self._compare([(4.0, 6.0)])
        finally:
            type(self).model = old

    def _single(self, pts, xs, theta=0.0, bodies=None, R=1.0):
        """Une ou plusieurs facettes (sommets ``pts``, par trois) : mêmes hauteurs et mêmes NaN que le CPU."""
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import rotary
        from cam2027.project.scallop import ocl_module

        v = np.array(pts, dtype=float)
        m = rotary.RotaryModel.__new__(rotary.RotaryModel)
        m.v, m.f = v, np.arange(len(v), dtype=np.int64).reshape(-1, 3)
        m.y, m.z = v[:, 1], v[:, 2]
        m.r = np.hypot(m.y, m.z)
        cutter = ocl_module().BallCutter(2.0 * R, 50.0)
        jobs = [(theta, np.asarray(xs, dtype=float), 0.0)]
        cpu = m.heights(theta, jobs[0][1], cutter, 3.5, 0.0, bodies)
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):
            gpu = runner.rotary_heights(m, jobs, cutter, bodies)
            self.assertIsNotNone(gpu, runner.status())
        np.testing.assert_array_equal(np.isnan(cpu), np.isnan(gpu[0]), "CPU %s GPU %s" % (cpu, gpu[0]))
        ok = np.isfinite(cpu)
        if ok.any():
            self.assertLessEqual(float(np.abs(cpu[ok] - gpu[0][ok]).max()), TOL, "CPU %s GPU %s" % (cpu, gpu[0]))
        return cpu

    def test_near_vertical_facet_skipped_like_opencamlib(self):
        """|nz| < 1e-7 : facette sautée comme OpenCamLib (sinon hauteur du plan amplifiée par 1/nz : ~25 mm)."""
        self._single([(1 - 5e-8, -10, 10), (1 + 5e-8, -10, 110), (1, 10, 60)], [0.0, 0.5])

    def test_edge_just_out_of_reach(self):
        """Arête à R + 5e-10 du point : pas de contact (OpenCamLib : d <= R), donc NaN des deux côtés."""
        import math

        d = 1.0 + 5e-10
        self._single([(0.0, math.sqrt(2) * d, 10.0), (math.sqrt(2) * d, 0.0, 10.0), (2.0, 2.0, 10.0)], [0.0])

    def test_body_radius_rounded_like_cpu(self):
        """Rayon de corps arrondi au millionième comme ``rotary._body_cutter``."""
        self._single([(4.0000002, 0.0, 10.0), (4.1, -0.1, 10.0), (4.1, 0.1, 10.0)], [0.0], bodies=[(4.0000004, 6.0)])

    def test_body_cutoff_keeps_facets_just_above(self):
        """Facette à peine au-dessus de la hauteur du corps : gardée (seuil de la grille arrondi vers le bas)."""
        h = 6.0000008
        self._single([(2.9, -0.0001, h), (3.1, -0.0001, h), (3.0, 0.0001, h)], [0.0], bodies=[(4.0, 6.0000006)])

    def test_huge_angle_sector(self):
        """Angle très grand (1e16 rad) : secteur pris sur l'angle réellement appliqué (atan2 des cos / sin)."""
        import math

        th = 1e16
        s, c = math.sin(th), math.cos(th)
        cy, cz = 10.0 * s, 10.0 * c  # tourné : (0, 10)
        py, pz = c, -s  # direction tournée vers +Y
        pts = [(-0.3, cy - 0.3 * py, cz - 0.3 * pz), (0.3, cy - 0.3 * py, cz - 0.3 * pz), (0.0, cy + 0.3 * py, cz + 0.3 * pz)]
        z = self._single(pts, [0.0], theta=th)
        self.assertTrue(math.isfinite(z[0]))

    def test_result_read_error_falls_back(self):
        """Erreur ordinaire côté Fraiz (fichier de résultat illisible) : None, GPU coupé, pas d'exception."""
        import numpy as np

        from cam2027.gpu import runner

        orig = np.load

        def broken(*a, **k):
            raise EOFError("truncated")

        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):
            np.load = broken
            try:
                self.assertIsNone(runner.rotary_heights(self.model, _jobs()[:2], self.cutter))
            finally:
                np.load = orig
            active, why = runner.status()
            self.assertFalse(active)
            self.assertIn("EOFError", why)

    def test_heights_entry_point(self):
        """``rotary._heights`` passe par le GPU (processus gardé d'un appel à l'autre) et rend les mêmes hauteurs."""
        import numpy as np

        from cam2027.gpu import runner
        from cam2027.project import rotary

        jobs = _jobs()
        cpu = rotary._heights(self.model, jobs, self.cutter, 3.5, None)
        with _Env(CAM2027_GPU="1", CAM2027_GPU_MIN="0"):
            g1 = rotary._heights(self.model, jobs, self.cutter, 3.5, None)
            p1 = runner._STATE["proc"]
            g2 = rotary._heights(self.model, jobs[:2], self.cutter, 3.5, None)
            self.assertIs(runner._STATE["proc"], p1)
        for a, b in zip(cpu, g1):
            np.testing.assert_array_equal(np.isnan(a), np.isnan(b))
            self.assertLessEqual(float(np.nanmax(np.abs(a - b))), TOL)
        for a, b in zip(g1[:2], g2):
            np.testing.assert_array_equal(a, b)


if __name__ == "__main__":
    unittest.main()
