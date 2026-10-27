# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 3, flux T5 : G-code et machine (sans la machine).

- arguments de postprocesseur refusés par argparse : message, plus de ``SystemExit`` qui fermait Fraiz ;
- matrice réduite stratégie × postprocesseur (``machine_trials/t5_matrix.py`` + ``t5_check.py``) : G-code relu,
  positions = parcours à ± 0,01 mm, arcs, avances, broche, courses, hauteurs, en-tête ; posts GRBL passés dans le
  simulateur GRBL 1.1 de cncjs (ignoré sans Node ou sans simulateur).

La matrice complète (toutes les stratégies × tous les posts, ~10 min) : ``FreeCADCmd -M <CAM2027>
tests/machine_trials/t5_matrix.py`` puis ``python tests/machine_trials/t5_check.py <sortie>``.
"""

import os
import shutil
import tempfile
import unittest

import FreeCAD

from cam2027.i18n import UserError
from cam2027.project import export as exportmod
from cam2027.project.project import Project
from cam2027.tools.library import starter_library
from tests.machine_trials import validate as valmod

NODE = valmod.node_executable()
SIM_OK = NODE is not None and os.path.isfile(valmod.simulator_path())


def _plate_project(tmp):
    from tests.test_pipeline import make_part

    path = os.path.join(tmp, "plate.step")
    make_part(path)
    proj = Project.create("T5 post args", starter_library())
    part = proj.import_model(path).objects[0]
    proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
    lib = proj.library
    tool = [t for t in lib.tools.values() if t.name == "6 mm flat end mill 2F"][0]
    proj.add_operation("profile", "Contour", lib.assemblies_for_tool(tool.id)[0].id, tool.presets[0].id,
                       base=[(proj.job.Model.Group[0], [])], params={"StepDown": 5.0})
    proj.compute()
    return proj


class TestPostArguments(unittest.TestCase):
    """Problème T5-1 (BLOQUANT) : argparse appelle ``sys.exit(2)`` sur un argument de post mal tapé ou manquant ;
    ``SystemExit`` n'est pas une ``Exception`` et traversait la page d'export : Fraiz se fermait (code 2) sans
    enregistrer, à l'Aperçu comme à l'Export."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="fraiz-t5-")
        cls.proj = _plate_project(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        cls.proj.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _refused(self, post, args):
        try:
            exportmod.postprocess(self.proj.job, post, args)
        except SystemExit as exc:  # pragma: no cover - le défaut
            self.fail("SystemExit(%r) escaped from post-processing %s %r" % (exc.code, post, args))
        except UserError as exc:
            return exc
        self.fail("%s %r accepted" % (post, args))

    def test_mistyped_argument(self):
        exc = self._refused("grbl", "--no-show-editor --precison=3")
        self.assertEqual(exc.template, "post-processor {post}: unknown argument {detail}")
        self.assertEqual(exc.params["detail"], "--precison=3")

    def test_required_argument(self):
        exc = self._refused("snapmaker", "--no-show-editor")
        self.assertIn("--machine", exc.params["detail"])

    def test_help_argument(self):
        self._refused("linuxcnc", "--help")

    def test_preview_and_export_refuse(self):
        self.proj.job.PostProcessorArgs = "--no-show-editor --precison=3"
        with self.assertRaises(UserError):
            self.proj.preview_gcode("grbl", "--no-show-editor --precison=3")
        out = os.path.join(self.tmp, "x.nc")
        with self.assertRaises(UserError):
            self.proj.export_gcode(out, "grbl", "--no-show-editor --precison=3")
        self.assertFalse(os.path.exists(out))

    def test_good_arguments_still_work(self):
        text, analysis, issues = self.proj.preview_gcode("grbl", "--no-show-editor --precision=3")
        self.assertIn("G21", text)
        self.assertFalse([m for lvl, m in issues if lvl == "error"], issues)


class TestPostAfterClosedProject(unittest.TestCase):
    """Problème T5-2 (MAJEUR) : ``Path.Post.Processor._TempObject.InList`` est une liste de classe, partagée par tous
    les exports de la session (chaque export y ajoute son job). Après la fermeture d'un projet, son job supprimé reste
    en tête : les posts qui cherchent le job par ``findParentJob(objectslist[0])`` (fanuc, fangling,
    KineticNCBeamicon2, wedm) levaient ``ReferenceError`` jusqu'au redémarrage de Fraiz."""

    def test_fanuc_after_closing_a_project(self):
        tmp = tempfile.mkdtemp(prefix="fraiz-t5-")
        try:
            first = _plate_project(tmp)
            exportmod.postprocess(first.job, "fanuc", "--no-show-editor")
            first.close()
            second = _plate_project(tmp)
            try:
                for post in ("fanuc", "fangling", "KineticNCBeamicon2"):
                    sections = exportmod.postprocess(second.job, post, "--no-show-editor")
                    self.assertIn("G1", "".join(g for _n, g in sections), post)
                from Path.Post import Processor

                self.assertLessEqual(len(getattr(Processor, "_TempObject").InList), 1)
            finally:
                second.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestPlungeFeedChecked(unittest.TestCase):
    """Problème T5-3 (MINEUR) : l'avance maximale Z du profil machine (« Avance max Z ») n'était lue nulle part ;
    une plongée plus rapide que l'axe Z passait l'export sans remarque (seule l'avance XY était comparée)."""

    GCODE = "G21\nG90\nG54\nM3 S12000\nG0 Z5\nG0 X0 Y0\nG1 Z-2 F800\nG1 X10 F1200\nG0 Z5\nM5\nM2\n"

    def _machine(self, z_max):
        from cam2027.project.machine import lunyee_4040_nova

        m = lunyee_4040_nova()
        m.max_feed_xy_mm_min = 5000.0
        m.max_feed_z_mm_min = z_max
        return m

    def test_plunge_above_z_maximum(self):
        an = exportmod.analyze_gcode(self.GCODE)
        self.assertEqual(an["max_feed_z"], 800.0)  # la plongée, pas l'avance XY
        issues = exportmod.verify(an, self._machine(500.0))
        errors = [str(m) for lvl, m in issues if lvl == "error"]
        self.assertTrue(any("F800" in e and "500" in e for e in errors), issues)

    def test_plunge_within_z_maximum(self):
        issues = exportmod.verify(exportmod.analyze_gcode(self.GCODE), self._machine(1000.0))
        self.assertFalse([m for lvl, m in issues if lvl == "error"], issues)

    def test_ramp_is_not_a_plunge(self):
        an = exportmod.analyze_gcode("G21\nG90\nM3 S12000\nG0 X0 Y0 Z5\nG1 X10 Z-1 F1500\nM5\nM2\n")
        self.assertEqual(an["max_feed_z"], 0.0)


class TestDefaultParamsNotIgnored(unittest.TestCase):
    """Problème T5-4 (MINEUR) : les réglages initiaux de « Ajouter une opération » (``default_params``) donnaient
    une passe axiale ``StepDown`` au perçage et au fraisage de filet, qui n'en ont pas : l'opération neuve
    s'affichait « Avertissement — paramètres ignorés : StepDown » sans que l'utilisateur ait rien réglé."""

    def test_new_operations_have_no_ignored_parameter(self):
        from tests.machine_trials import t5_matrix as m

        tmp = tempfile.mkdtemp(prefix="fraiz-t5-")
        try:
            m.prepare(os.path.join(tmp, "out"))
            for kind in ("drilling", "threadmill", "helix", "profile", "chamfer"):
                proj, op, _t, _p = m.setup(kind)
                try:
                    rec = proj.registry[proj.base_operation(op).Name]
                    self.assertEqual(rec.get("ignored_params"), [], kind)
                finally:
                    proj.close()
        finally:
            m.cleanup()
            shutil.rmtree(tmp, ignore_errors=True)
