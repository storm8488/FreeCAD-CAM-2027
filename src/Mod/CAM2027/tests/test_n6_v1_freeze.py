# SPDX-License-Identifier: LGPL-2.1-or-later
"""[N6 V1] Constat Astra C137 : interface figée 3 à 5 s à la fois pendant la finition 3D rotative de la figurine
(578 258 triangles).

Mesuré (``tests/gui_n6_v1_freeze.py``, minuterie de 10 ms et piles ``faulthandler``) : à chaque rendu de main du
calcul (``keep_gui_alive`` > ``FreeCADGui.updateGui``), FreeCAD redemande ``IsActive`` aux commandes 4 axes ;
``_flat_project_with_job`` > ``jobsetup.is_rotary`` > ``read`` > ``from_job`` (projet sans réglage enregistré, brut
créé par ``create_job``) calculait la boîte englobante de chaque modèle du job (marge de la barre en X) : une demi-
seconde par appel pour la surface de la figurine, plusieurs appels par rendu de main. Le type de projet ne dépend que
du brut : ``is_rotary`` ne lit plus les modèles."""

import types
import unittest

import FreeCAD

from cam2027.project import jobsetup
from cam2027.project.machine import MachineProfile, RotaryAxis
from cam2027.project.project import Project
from cam2027.tools.library import starter_library


class ModelRead(BaseException):
    """Lecture des modèles du job (pas une ``Exception`` : ``_flat_project_with_job`` les avale toutes)."""


class _NoModel(object):
    """Job vu à travers un garde : lire ``Model`` (les formes des modèles) est une erreur."""

    def __init__(self, job):
        object.__setattr__(self, "_job", job)

    def __getattr__(self, name):
        if name == "Model":
            raise ModelRead("the job models were read")
        return getattr(self._job, name)


def _rotary_project(name):
    import Part

    m = MachineProfile("v1", controller="grbl", post_processor="grbl")
    m.rotary = RotaryAxis(present=True, center_offset_mm=(0.0, 0.0))
    proj = Project.create(name, starter_library(), m)
    part = proj.doc.addObject("Part::Feature", "Part")
    part.Shape = Part.makeCylinder(10.0, 40.0, FreeCAD.Vector(-20, 0, 0), FreeCAD.Vector(1, 0, 0))
    # brut créé sans la page « Brut et montage » : aucun réglage enregistré, relu sur le brut du job
    proj.create_job([part], stock={"kind": "cylinder_x", "radius": 20.0, "length": 60.0, "x_start": -30.0,
                                   "center": (0.0, 0.0)})
    return proj


class TestProjectTypeWithoutModels(unittest.TestCase):
    def setUp(self):
        self.proj = _rotary_project("V1Rotary")
        self.addCleanup(FreeCAD.closeDocument, self.proj.doc.Name)

    def test_setup_read_from_the_job(self):
        self.assertFalse(jobsetup.SETUP_PROP in self.proj.info.PropertiesList and self.proj.info.JobSetup)
        setup = jobsetup.read(self.proj)
        self.assertEqual(setup["project_type"], "rotary")
        self.assertAlmostEqual(setup["xy"], 10.0, places=6)  # marge de la barre en X : toujours lue sur les modèles

    def test_is_rotary_does_not_read_the_models(self):
        guarded = types.SimpleNamespace(info=self.proj.info, has_job=True, job=_NoModel(self.proj.job))
        self.assertTrue(jobsetup.is_rotary(guarded))

    def test_menu_state_does_not_read_the_models(self):
        """``IsActive`` des commandes 4 axes (``_flat_project_with_job``) : projet rotatif, sans lire les modèles."""
        from cam2027.gui import commands

        FreeCAD.setActiveDocument(self.proj.doc.Name)
        real = jobsetup.from_job
        seen = []

        def spy(job, *a, **k):
            seen.append(job)
            return real(_NoModel(job), *a, **k)

        jobsetup.from_job = spy
        try:
            self.assertFalse(commands._flat_project_with_job())
        finally:
            jobsetup.from_job = real
        self.assertEqual(len(seen), 1)


if __name__ == "__main__":
    unittest.main()
