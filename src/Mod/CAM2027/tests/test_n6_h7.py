# SPDX-License-Identifier: LGPL-2.1-or-later
"""[H7] Matin nuit 6, constats Astra : le type de projet (PRÉPARER > Brut) doit commander tout ce qui parle de
l'axe A. Machine à axe A, projet simple face : « Montage et mise en place » n'affichait pas « axe A » à tort
(C064), « Gravure enroulée » et « Usinage rotatif » sont grisés avec la raison en infobulle (C066). Le type
proposé pour un nouveau projet est celui du dernier nouveau projet, simple face sinon (C063)."""

import os
import unittest
import unittest.mock

import FreeCAD

from cam2027 import i18n
from cam2027.project import jobsetup
from cam2027.project.machine import MachineProfile, RotaryAxis
from cam2027.project.project import Project
from cam2027.tools.library import starter_library


def _app():
    """QApplication hors écran, ou None si FreeCADCmd ne peut pas en ouvrir une."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from cam2027.gui.qt import QtWidgets

        return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    except Exception:
        return None


def _machine():
    m = MachineProfile("h7", controller="grbl", post_processor="grbl",
                       post_processor_args="--no-show-editor --precision=3")
    m.rotary = RotaryAxis(present=True, center_offset_mm=(0.0, 0.0))
    return m


def _project(name, rotary):
    proj = Project.create(name, starter_library(), _machine())
    setup = dict(jobsetup.defaults())
    if rotary:
        setup.update(project_type="rotary", kind="cylinder_x", length=100.0, radius=20.0)
    else:
        setup.update(length=200.0, width=300.0, height=60.0)
    jobsetup.create_job(proj, setup, (0.0, 0.0) if rotary else None)
    return proj


class _Projects(unittest.TestCase):
    def setUp(self):
        previous = i18n.language()
        i18n.set_language("fr")
        self.addCleanup(i18n.set_language, previous)
        self.single = _project("H7Single", False)
        self.addCleanup(FreeCAD.closeDocument, self.single.doc.Name)
        self.rotary = _project("H7Rotary", True)
        self.addCleanup(FreeCAD.closeDocument, self.rotary.doc.Name)

    def activate(self, proj):
        FreeCAD.setActiveDocument(proj.doc.Name)


class TestProjectTypeNotion(_Projects):
    def test_is_rotary_follows_the_project_type(self):
        self.assertTrue(self.single.machine.rotary.present)
        self.assertFalse(jobsetup.is_rotary(self.single))
        self.assertTrue(jobsetup.is_rotary(self.rotary))

    def test_no_job_is_not_rotary(self):
        proj = Project.create("H7NoJob", starter_library(), _machine())
        self.addCleanup(FreeCAD.closeDocument, proj.doc.Name)
        self.assertFalse(jobsetup.is_rotary(proj))


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestNavigatorFixtureRow(_Projects):
    def _fixture_text(self, proj):
        from cam2027.gui.navigator import Navigator

        self.activate(proj)
        nav = Navigator()
        try:
            nav.refresh()
            return nav.rows["fixture"].detail._text
        finally:
            nav.close()
            nav.deleteLater()

    def test_single_sided_project_does_not_mention_the_a_axis(self):
        """C064 : « Montage et mise en place — axe A » juste après la création d'un projet simple face."""
        self.assertNotIn("axe A", self._fixture_text(self.single))

    def test_rotary_project_mentions_the_a_axis(self):
        self.assertIn("axe A", self._fixture_text(self.rotary))


class TestFourAxisMenuEntries(_Projects):
    def test_disabled_in_a_single_sided_project(self):
        """C066 : Gravure enroulée (axe A) et Usinage rotatif (axe A) actifs dans le menu Usiner en simple face."""
        from cam2027.gui import commands

        self.activate(self.single)
        for cls in (commands.WrapEngrave, commands.RotaryMachining):
            self.assertFalse(cls().IsActive(), cls.__name__)
            self.assertIn("réservé aux projets rotatifs (axe A)", cls().GetResources()["ToolTip"].lower().replace("axe a", "axe A"))

    def test_enabled_in_a_rotary_project(self):
        from cam2027.gui import commands

        self.activate(self.rotary)
        for cls in (commands.WrapEngrave, commands.RotaryMachining):
            self.assertTrue(cls().IsActive(), cls.__name__)

    def test_enabled_without_a_job(self):
        """Pas encore de brut : la commande reste cliquable et dit de définir le brut d'abord (comme avant)."""
        from cam2027.gui import commands

        proj = Project.create("H7NoJobMenu", starter_library(), _machine())
        self.addCleanup(FreeCAD.closeDocument, proj.doc.Name)
        self.activate(proj)
        self.assertTrue(commands.WrapEngrave().IsActive())


class TestNewProjectDefaultType(unittest.TestCase):
    """C063 : « Rotatif » proposé parce que le dernier nouveau projet de ce poste de test était rotatif (barre
    200 x Ø50 retenue) ; sans projet précédent, simple face."""

    def _last(self, raw):
        from cam2027.gui import preparepages

        prefs = unittest.mock.Mock()
        prefs.GetString.return_value = raw
        with unittest.mock.patch.object(preparepages, "_prefs", return_value=prefs):
            return preparepages.last_setup()

    def test_first_project_is_single_sided(self):
        self.assertEqual(self._last("")["project_type"], "single")

    def test_last_choice_is_kept(self):
        import json

        raw = json.dumps(dict(jobsetup.defaults(), project_type="rotary", kind="cylinder_x"))
        self.assertEqual(self._last(raw)["project_type"], "rotary")


if __name__ == "__main__":
    unittest.main()
