# SPDX-License-Identifier: LGPL-2.1-or-later
"""[M3] Décision du 2 décembre 15:00 : « Simulation 4 axes » (Vérifier et exporter) se comporte comme les autres entrées
4 axes (H7) : grisée avec la raison en infobulle dans un projet simple face ou recto-verso, active en rotatif, et active
tant qu'il n'y a pas de brut."""

import unittest

import FreeCAD

from cam2027.project.project import Project
from cam2027.tools.library import starter_library

try:
    from test_n6_h7 import _Projects, _machine
except ImportError:  # lancé comme paquet
    from tests.test_n6_h7 import _Projects, _machine


class TestRotarySimulationEntry(_Projects):
    def test_disabled_in_a_single_sided_project(self):
        from cam2027.gui import commands

        self.activate(self.single)
        self.assertFalse(commands.RotarySimulation().IsActive())
        self.assertIn("Réservé aux projets rotatifs (axe A)", commands.RotarySimulation().GetResources()["ToolTip"])

    def test_enabled_in_a_rotary_project(self):
        from cam2027.gui import commands

        self.activate(self.rotary)
        self.assertTrue(commands.RotarySimulation().IsActive())

    def test_enabled_without_a_job(self):
        from cam2027.gui import commands

        proj = Project.create("M3NoJob", starter_library(), _machine())
        self.addCleanup(FreeCAD.closeDocument, proj.doc.Name)
        self.activate(proj)
        self.assertTrue(commands.RotarySimulation().IsActive())
