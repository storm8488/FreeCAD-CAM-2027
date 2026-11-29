# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux T6 de la nuit 3 : distribution Fraiz (identité, installation, désinstallation, mise à jour depuis CAM2027).

Les scripts d'installation sont lancés pour de vrai, mais sur des dossiers temporaires (paramètres ``-ShortcutDirs``,
``-Profiles``, ``-Backup``, ``-App``) : ni les raccourcis ni les profils de l'utilisateur ne sont touchés. Ils ne
sont lancés que depuis le dépôt (``scripts/`` n'est pas copié dans la distribution) et sous Windows.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

import FreeCAD

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)
SCRIPTS = os.path.normpath(os.path.join(MOD, os.pardir, os.pardir, os.pardir, "scripts"))
BRANDING = os.path.join(MOD, "Resources", "branding")
HAS_SCRIPTS = sys.platform == "win32" and os.path.isfile(os.path.join(SCRIPTS, "install-shortcut.ps1"))


def _powershell(script, *args):
    """Lance ``script`` ; refuse un script qui ignorerait en silence les paramètres de dossiers (sans
    ``[CmdletBinding()]``, PowerShell range les paramètres inconnus dans ``$args`` et le script agirait alors sur le
    vrai Bureau et les vrais profils)."""
    with open(os.path.join(SCRIPTS, script), encoding="utf-8-sig") as fp:
        text = fp.read()
    if "[CmdletBinding()]" not in text or "$ShortcutDirs" not in text:
        raise AssertionError("%s: no folder parameters, not run (would touch the real shortcuts)" % script)
    if "$OldApp" in text and "-OldApp" not in args:
        raise AssertionError("%s: no -OldApp, not run (would move or remove the real %%USERPROFILE%%\\CAM2027)" % script)
    cmd =["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(SCRIPTS, script)]
    return subprocess.run(cmd + list(args), capture_output=True, timeout=120)


def _shortcut_target(lnk):
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "(New-Object -ComObject WScript.Shell).CreateShortcut('%s').TargetPath" % lnk],
                         capture_output=True, timeout=60)
    return out.stdout.decode("utf-8", "replace").strip()


def _make_shortcut(lnk, target):
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s'); $s.TargetPath='%s'; $s.Save()"
                    % (lnk, target)], capture_output=True, timeout=60, check=True)


class TestBranding(unittest.TestCase):
    def test_branding_names_and_files(self):
        """Nom affiché et identifiant interne Fraiz (dossier de réglages ``%APPDATA%\Fraiz``), images présentes."""
        root = ET.parse(os.path.join(BRANDING, "branding.xml")).getroot()
        values = {c.tag: (c.text or "").strip() for c in root}
        self.assertEqual(values["Application"], "Fraiz")
        self.assertEqual(values["WindowTitle"], "Fraiz")
        self.assertEqual(values["ExeName"], "Fraiz")
        self.assertEqual(values["ExeVendor"], "Fraiz")
        self.assertEqual(values["AppDataSkipVendor"], "true")
        self.assertEqual(values["StartWorkbench"], "CAM2027Workbench")
        for key in ("WindowIcon", "ProgramLogo", "AboutImage", "SplashScreen", "UserParameterTemplate"):
            rel = values[key]
            self.assertTrue(rel.startswith("branding/"), rel)
            self.assertTrue(os.path.isfile(os.path.join(BRANDING, rel[len("branding/"):])), rel)

    def test_feedback_environment_names_fraiz(self):
        from cam2027 import feedback

        env = feedback.environment()
        self.assertTrue(env.startswith("Fraiz "), env)
        self.assertIn("environment=Fraiz", feedback.issue_url("bug"))
        self.assertIn("template=1-cam2027-bug.yml", feedback.issue_url("bug"))


class TestBlasThreads(unittest.TestCase):
    """``import numpy`` engageait 3 Go par processus Fraiz (tampons OpenBLAS par cœur) : limite dans le logiciel
    autonome seulement, valeur de l'utilisateur respectée."""

    def _limit(self, exe_name, environ):
        from cam2027.gui import standalone

        real = FreeCAD.ConfigGet("ExeName")
        FreeCAD.ConfigSet("ExeName", exe_name)
        try:
            return standalone.limit_blas_threads(environ)
        finally:
            FreeCAD.ConfigSet("ExeName", real)

    def test_standalone_limits_blas_threads(self):
        env = {}
        self.assertEqual(self._limit("Fraiz", env), "4")
        self.assertEqual(env, {"OPENBLAS_NUM_THREADS": "4"})

    def test_user_value_kept(self):
        env = {"OPENBLAS_NUM_THREADS": "12"}
        self.assertEqual(self._limit("Fraiz", env), "12")

    def test_plain_freecad_untouched(self):
        env = {}
        self.assertIsNone(self._limit("FreeCAD", env))
        self.assertEqual(env, {})

    def test_init_calls_it(self):
        with open(os.path.join(MOD, "Init.py"), encoding="utf-8") as fp:
            self.assertIn("limit_blas_threads()", fp.read())


@unittest.skipUnless(HAS_SCRIPTS, "scripts d'installation absents (distribution) ou pas sous Windows")
class TestInstallScripts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fraiz-t6-")
        self.app = os.path.join(self.tmp, "app")
        os.makedirs(os.path.join(self.app, "bin"))
        os.makedirs(os.path.join(self.app, "branding"))
        for rel in ("bin/Fraiz.exe", "bin/FraizCmd.exe"):
            open(os.path.join(self.app, rel), "wb").close()
        shutil.copy(os.path.join(MOD, "Resources", "icons", "CAM2027.svg"), os.path.join(self.app, "branding"))
        self.desktop = os.path.join(self.tmp, "Desktop")
        self.menu = os.path.join(self.tmp, "Programs")
        os.makedirs(self.desktop)
        os.makedirs(self.menu)
        self.dirs = "%s;%s" % (self.desktop, self.menu)
        # dossiers de réglages temporaires : l'installation ne copie jamais les vrais réglages pendant les tests
        self.old_settings = os.path.join(self.tmp, "AppData", "CAM2027")
        self.new_settings = os.path.join(self.tmp, "AppData", "Fraiz")
        self.settings = ("-OldSettings", self.old_settings, "-Settings", self.new_settings)
        # ancien dossier du logiciel (%USERPROFILE%\CAM2027), temporaire ; absent sauf dans les tests de reprise
        self.old_app = os.path.join(self.tmp, "CAM2027")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_install_creates_fraiz_shortcuts_in_given_folders(self):
        r = _powershell("install-shortcut.ps1", "-App", self.app, "-OldApp", self.old_app, "-ShortcutDirs", self.dirs, *self.settings)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        for d in (self.desktop, self.menu):
            lnk = os.path.join(d, "Fraiz.lnk")
            self.assertTrue(os.path.isfile(lnk))
            self.assertEqual(os.path.normcase(_shortcut_target(lnk)),
                             os.path.normcase(os.path.join(self.app, "bin", "Fraiz.exe")))

    def test_upgrade_replaces_dead_cam2027_shortcut(self):
        """Mise à jour d'une distribution CAM2027 (bin\\CAM2027.exe disparu) : l'ancien raccourci, mort, est retiré ;
        un raccourci « CAM2027 » qui vise autre chose est laissé."""
        old = os.path.join(self.desktop, "CAM2027.lnk")
        _make_shortcut(old, os.path.join(self.app, "bin", "CAM2027.exe"))
        other = os.path.join(self.menu, "CAM2027.lnk")
        _make_shortcut(other, os.path.join(self.tmp, "elsewhere", "CAM2027.exe"))
        r = _powershell("install-shortcut.ps1", "-App", self.app, "-OldApp", self.old_app, "-ShortcutDirs", self.dirs, *self.settings)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(other))
        self.assertTrue(os.path.isfile(os.path.join(self.desktop, "Fraiz.lnk")))

    def test_upgrade_copies_cam2027_settings_to_fraiz(self):
        """Mise à jour depuis CAM2027 : réglages, profil machine et bibliothèque copiés dans le dossier Fraiz, ancien
        dossier gardé ; un dossier Fraiz déjà présent n'est jamais écrasé."""
        os.makedirs(os.path.join(self.old_settings, "v1-1", "CAM2027"))
        with open(os.path.join(self.old_settings, "v1-1", "user.cfg"), "w") as fp:
            fp.write("<FCParameters>lunyee</FCParameters>")
        with open(os.path.join(self.old_settings, "v1-1", "CAM2027", "library.cam2027tools"), "w") as fp:
            fp.write("{}")
        r = _powershell("install-shortcut.ps1", "-App", self.app, "-OldApp", self.old_app, "-ShortcutDirs", self.dirs, *self.settings)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        with open(os.path.join(self.new_settings, "v1-1", "user.cfg")) as fp:
            self.assertEqual(fp.read(), "<FCParameters>lunyee</FCParameters>")
        self.assertTrue(os.path.isfile(os.path.join(self.new_settings, "v1-1", "CAM2027", "library.cam2027tools")))
        self.assertTrue(os.path.isfile(os.path.join(self.old_settings, "v1-1", "user.cfg")))
        with open(os.path.join(self.new_settings, "v1-1", "user.cfg"), "w") as fp:
            fp.write("fraiz")
        r = _powershell("install-shortcut.ps1", "-App", self.app, "-OldApp", self.old_app, "-ShortcutDirs", self.dirs, *self.settings)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        with open(os.path.join(self.new_settings, "v1-1", "user.cfg")) as fp:
            self.assertEqual(fp.read(), "fraiz")

    def test_uninstall_backs_up_library_and_removes_only_given_paths(self):
        _powershell("install-shortcut.ps1", "-App", self.app, "-OldApp", self.old_app, "-ShortcutDirs", self.dirs, *self.settings)
        # deux profils (lanceur et logiciel), chacun avec sa library.cam2027tools : les deux sont sauvegardées
        profiles = [os.path.join(self.tmp, "home"), os.path.join(self.tmp, "CAM2027")]
        for i, profile in enumerate(profiles):
            os.makedirs(os.path.join(profile, "CAM2027"))
            with open(os.path.join(profile, "CAM2027", "library.cam2027tools"), "w") as fp:
                fp.write('{"profile": %d}' % i)
        backup = os.path.join(self.tmp, "backup")
        project = os.path.join(self.tmp, "my-project.FCStd")
        open(project, "wb").close()
        r = _powershell("uninstall.ps1", "-RemoveApp", "-App", self.app, "-OldApp", self.old_app, "-ShortcutDirs", self.dirs,
                        "-Profiles", ";".join(profiles), "-Backup", backup)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertFalse(os.path.exists(os.path.join(self.desktop, "Fraiz.lnk")))
        self.assertFalse(os.path.exists(os.path.join(self.menu, "Fraiz.lnk")))
        saved = []
        for dirpath, _dirs, files in os.walk(backup):
            for name in files:
                with open(os.path.join(dirpath, name)) as fp:
                    saved.append(fp.read())
        self.assertEqual(sorted(saved), ['{"profile": 0}', '{"profile": 1}'])
        for profile in profiles:
            self.assertFalse(os.path.exists(profile))
        self.assertFalse(os.path.exists(self.app))
        self.assertTrue(os.path.isfile(project))

    def test_uninstall_keep_profile_and_foreign_app_folder(self):
        """``-KeepProfile`` garde le profil ; ``-RemoveApp`` ne supprime pas un dossier qui n'est pas Fraiz."""
        profile = os.path.join(self.tmp, "profile")
        os.makedirs(profile)
        foreign = os.path.join(self.tmp, "not-fraiz")
        os.makedirs(os.path.join(foreign, "bin"))
        r = _powershell("uninstall.ps1", "-KeepProfile", "-RemoveApp", "-App", foreign, "-OldApp", self.old_app, "-ShortcutDirs", self.dirs,
                        "-Profiles", profile, "-Backup", os.path.join(self.tmp, "backup"))
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertTrue(os.path.isdir(profile))
        self.assertTrue(os.path.isdir(foreign))


@unittest.skipUnless(HAS_SCRIPTS, "scripts d'installation absents (distribution) ou pas sous Windows")
class TestFraizFolder(unittest.TestCase):
    """Nuit 5, F6 : dossier du logiciel ``%USERPROFILE%\\Fraiz`` ; l'ancien ``%USERPROFILE%\\CAM2027`` est repris
    (déplacé seulement si Fraiz ne tourne pas depuis lui, sinon message). Tout se passe dans des dossiers temporaires."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fraiz-n5f6-")
        self.new_app = os.path.join(self.tmp, "Fraiz")
        self.old_app = os.path.join(self.tmp, "CAM2027")
        self.desktop = os.path.join(self.tmp, "Desktop")
        os.makedirs(self.desktop)
        self.common = ("-App", self.new_app, "-OldApp", self.old_app, "-ShortcutDirs", self.desktop)
        self.settings = ("-OldSettings", os.path.join(self.tmp, "AppData", "CAM2027"),
                         "-Settings", os.path.join(self.tmp, "AppData", "Fraiz"))
        self.procs = []

    def tearDown(self):
        for p in self.procs:  # seulement nos propres processus, par PID
            p.kill()
            p.wait(timeout=30)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_app(self, folder, marker="old"):
        os.makedirs(os.path.join(folder, "bin"), exist_ok=True)
        open(os.path.join(folder, "bin", "Fraiz.exe"), "wb").close()
        with open(os.path.join(folder, "marker.txt"), "w") as fp:
            fp.write(marker)

    def _run_from(self, folder):
        """Un vrai processus lancé depuis ``folder\\bin\\Fraiz.exe`` (copie de ping.exe qui attend)."""
        exe = os.path.join(folder, "bin", "Fraiz.exe")
        shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "PING.EXE"), exe)
        p = subprocess.Popen([exe, "-n", "120", "127.0.0.1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs.append(p)
        return p

    def _target(self):
        return os.path.normcase(_shortcut_target(os.path.join(self.desktop, "Fraiz.lnk")))

    def test_defaults_name_fraiz_folder(self):
        for script in ("install-shortcut.ps1", "uninstall.ps1", "build-distribution.ps1"):
            with open(os.path.join(SCRIPTS, script), encoding="utf-8-sig") as fp:
                text = fp.read()
            self.assertRegex(text, r'\]\$(App|Dest) = "\$env:USERPROFILE\\Fraiz"', script)
            self.assertRegex(text, r'\]\$Old(App|Dest) = "\$env:USERPROFILE\\CAM2027"', script)
            self.assertIn("legacy-app.ps1", text, script)

    def test_install_moves_old_folder(self):
        self._make_app(self.old_app)
        old_lnk = os.path.join(self.desktop, "CAM2027.lnk")
        _make_shortcut(old_lnk, os.path.join(self.old_app, "bin", "CAM2027.exe"))
        r = _powershell("install-shortcut.ps1", *(self.common + self.settings))
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertFalse(os.path.exists(self.old_app))
        with open(os.path.join(self.new_app, "marker.txt")) as fp:
            self.assertEqual(fp.read(), "old")
        self.assertEqual(self._target(), os.path.normcase(os.path.join(self.new_app, "bin", "Fraiz.exe")))
        self.assertFalse(os.path.exists(old_lnk))  # ancien raccourci mort retiré

    def test_install_keeps_old_folder_while_fraiz_runs(self):
        self._make_app(self.old_app)
        p = self._run_from(self.old_app)
        r = _powershell("install-shortcut.ps1", *(self.common + self.settings))
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertIsNone(p.poll())  # le script n'arrête jamais Fraiz
        self.assertTrue(os.path.isfile(os.path.join(self.old_app, "marker.txt")))
        self.assertFalse(os.path.exists(self.new_app))
        self.assertIn(str(p.pid), r.stderr.decode("utf-8", "replace") + r.stdout.decode("utf-8", "replace"))
        # le raccourci vise l'ancien dossier, qui marche toujours
        self.assertEqual(self._target(), os.path.normcase(os.path.join(self.old_app, "bin", "Fraiz.exe")))

    def test_install_never_overwrites_existing_fraiz(self):
        self._make_app(self.old_app, "old")
        self._make_app(self.new_app, "new")
        r = _powershell("install-shortcut.ps1", *(self.common + self.settings))
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        with open(os.path.join(self.new_app, "marker.txt")) as fp:
            self.assertEqual(fp.read(), "new")
        self.assertTrue(os.path.isfile(os.path.join(self.old_app, "marker.txt")))
        self.assertEqual(self._target(), os.path.normcase(os.path.join(self.new_app, "bin", "Fraiz.exe")))

    def test_install_ignores_foreign_old_folder(self):
        """Un dossier « CAM2027 » sans le logiciel (pas de bin\\Fraiz.exe ni bin\\CAM2027.exe) n'est pas déplacé."""
        os.makedirs(os.path.join(self.old_app, "bin"))
        r = _powershell("install-shortcut.ps1", *(self.common + self.settings))
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertTrue(os.path.isdir(os.path.join(self.old_app, "bin")))
        self.assertFalse(os.path.exists(self.new_app))

    def test_build_refuses_a_dest_that_is_not_fraiz(self):
        """La construction supprime puis refait ``-Dest`` : un dossier « Fraiz » qui n'est pas le logiciel est refusé."""
        source = os.path.join(self.tmp, "freecad")
        os.makedirs(os.path.join(source, "bin"))
        open(os.path.join(source, "bin", "FreeCAD.exe"), "wb").close()
        os.makedirs(self.new_app)
        project = os.path.join(self.new_app, "my-project.FCStd")
        open(project, "wb").close()
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            os.path.join(SCRIPTS, "build-distribution.ps1"), "-Source", source,
                            "-Dest", self.new_app, "-OldDest", self.old_app], capture_output=True, timeout=120)
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue(os.path.isfile(project))

    def test_uninstall_removes_both_folders_but_not_a_running_one(self):
        self._make_app(self.new_app, "new")
        self._make_app(self.old_app, "old")
        args = ("-RemoveApp", "-KeepProfile") + self.common + ("-Profiles", os.path.join(self.tmp, "none"),
                                                               "-Backup", os.path.join(self.tmp, "backup"))
        p = self._run_from(self.old_app)
        r = _powershell("uninstall.ps1", *args)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertFalse(os.path.exists(self.new_app))
        self.assertTrue(os.path.isfile(os.path.join(self.old_app, "marker.txt")))
        self.assertIsNone(p.poll())
        p.kill()
        p.wait(timeout=30)
        self.procs.remove(p)
        r = _powershell("uninstall.ps1", *args)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertFalse(os.path.exists(self.old_app))


if __name__ == "__main__":
    unittest.main()
