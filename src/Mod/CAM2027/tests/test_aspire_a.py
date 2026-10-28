# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux A (façon Aspire) : « Dimensions du brut » au début du projet. Le job est créé sans pièce avec un brut
boîte posé autour de l'origine (9 positions, zéro Z dessus / lit, décalage), la pièce importée ensuite est
placée dans le brut et devient le modèle du job ; la résolution choisie sert au contrôle matière ; un projet
d'avant (sans réglage enregistré) relit son brut sans changement."""

import os
import tempfile
import unittest

import FreeCAD
import Part

from cam2027.i18n import UserError
from cam2027.project import jobsetup, sim
from cam2027.project.importers import ImportResult
from cam2027.project.machine import MachineProfile
from cam2027.project.project import Project
from cam2027.tools.library import starter_library

V = FreeCAD.Vector


def machine():
    return MachineProfile("test", controller="grbl", post_processor="grbl",
                          post_processor_args="--no-show-editor --precision=3")


def tray_step(tmp):
    tray = Part.makeBox(90, 60, 12)
    for i in range(3):
        tray = tray.cut(Part.makeBox(24, 22, 8, V(6 + i * 28, 6, 4)))
    path = os.path.join(tmp, "a-tray.step")
    tray.exportStep(path)
    return path


class TestGeometry(unittest.TestCase):
    def test_nine_origins_and_z_zero(self):
        s = jobsetup.defaults()
        expect = {"front_left": (0, 0), "front_center": (-50, 0), "front_right": (-100, 0),
                  "middle_left": (0, -30), "center": (-50, -30), "middle_right": (-100, -30),
                  "back_left": (0, -60), "back_center": (-50, -60), "back_right": (-100, -60)}
        self.assertEqual(set(expect), set(jobsetup.DATUMS))
        self.assertEqual({d for row in jobsetup.DATUM_GRID for d in row}, set(jobsetup.DATUMS))
        for datum, (x, y) in expect.items():
            s.update(datum=datum, z_zero="top")
            self.assertEqual(jobsetup.box_origin(s, 100, 60, 15), [x, y, -15], datum)
            s["z_zero"] = "bed"
            self.assertEqual(jobsetup.box_origin(s, 100, 60, 15), [x, y, 0], datum)

    def test_offset_moves_the_origin_from_the_chosen_point(self):
        s = dict(jobsetup.defaults(), datum="center", use_offset=True, offset=[10, -5])
        self.assertEqual(jobsetup.box_origin(s, 100, 60, 15), [-60, -25, -15])
        s["use_offset"] = False  # décalage saisi mais pas coché : ignoré
        self.assertEqual(jobsetup.box_origin(s, 100, 60, 15), [-50, -30, -15])

    def test_stock_specs(self):
        s = dict(jobsetup.defaults(), length=100, width=60, height=15, datum="center")
        self.assertEqual(jobsetup.stock_spec(s), {"kind": "box", "length": 100, "width": 60, "height": 15,
                                                  "origin": [-50, -30, -15]})
        cyl = jobsetup.stock_spec(dict(s, kind="cylinder", radius=20, height=30, datum="front_left"))
        self.assertEqual(cyl["origin"], [20, 20, -30])  # coin avant gauche de la boîte du cylindre à l'origine
        rot = jobsetup.stock_spec(dict(s, kind="cylinder_x", radius=20, length=120, datum="middle_left"), (0, 0))
        self.assertEqual((rot["x_start"], rot["length"], rot["center"]), (0, 120, (0.0, 0.0)))
        with self.assertRaises(UserError):  # barre du 4e axe sans centre de l'axe A : refus, rien n'est supposé
            jobsetup.stock_spec(dict(s, kind="cylinder_x"))
        with self.assertRaises(UserError):
            jobsetup.normalized(dict(s, datum="top"))

    def test_resolution_points(self):
        self.assertEqual([k for k, _r in jobsetup.RESOLUTIONS], ["standard", "fine", "very_fine"])
        self.assertEqual(jobsetup.points(300, 200, 0.5), 240000)
        self.assertEqual(jobsetup.points(300, 200, 0.25), 960000)
        self.assertGreater(jobsetup.points(300, 200, 0.1), sim.MAX_CELLS)  # la page l'annonce
        self.assertEqual(jobsetup.points(0, 200, 0.5), 0)


class TestJobBeforeThePart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="cam2027-a-")
        cls.step = tray_step(cls.tmp)
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")

    def _setup(self, **kw):
        s = dict(jobsetup.defaults(), length=100.0, width=70.0, height=15.0)
        s.update(kw)
        return s

    def test_job_without_part_then_part_placed_in_the_stock(self):
        lib = starter_library()
        proj = Project.create("A job first", lib, machine())
        job = jobsetup.create_job(proj, self._setup(datum="center", resolution="fine", fixture="G55"))
        self.assertTrue(proj.has_job)
        self.assertEqual(list(job.Model.Group), [])
        sb = proj.stock_bounds()
        self.assertEqual([round(sb[k], 6) for k in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")],
                         [-50, 50, -35, 35, -15, 0])
        self.assertEqual(list(job.Fixtures), ["G55"])
        self.assertEqual(jobsetup.read(proj)["datum"], "center")
        self.assertEqual(proj.model_candidates(), [])  # le brut n'est pas pris pour une pièce
        res = proj.import_model(self.step, label="Tray")
        clones = jobsetup.adopt_import(proj, res)
        self.assertEqual(len(clones), 1)
        self.assertEqual(list(job.Model.Group), clones)
        bb = clones[0].Shape.BoundBox
        self.assertAlmostEqual(bb.Center.x, 0.0, 4)
        self.assertAlmostEqual(bb.Center.y, 0.0, 4)
        self.assertAlmostEqual(bb.ZMax, 0.0, 4)  # dessus de la pièce au dessus du brut
        self.assertAlmostEqual(bb.ZMin, -12.0, 4)
        self.assertEqual(jobsetup.adopt_import(proj, res), [])  # une seule fois
        endmill = lib.search("6 mm flat end mill")[0]
        asm = lib.assemblies_for_tool(endmill.id)[0]
        op, _rec = proj.add_operation("profile", "Contour", asm.id, endmill.presets[0].id, base=[(clones[0], [])])
        proj.compute()
        self.assertIn(proj.operation_state(op), ("computed", "warning"))
        self.assertGreater(len(op.Path.Commands), 10)
        rep = proj.material_check()
        self.assertEqual(rep["resolution"], 0.25)  # résolution du réglage
        self.assertLess(rep["gouge_max"], 0.05)
        path = os.path.join(self.tmp, "a-job-first.FCStd")
        proj.save(path)
        proj.close()
        again = Project.open(path)
        try:
            self.assertEqual(jobsetup.read(again)["resolution"], "fine")
            self.assertEqual(len(again.job.Model.Group), 1)
        finally:
            again.close()

    def test_empty_job_saved_and_reopened(self):
        proj = Project.create("A empty", starter_library(), machine())
        jobsetup.create_job(proj, self._setup(z_zero="bed"))
        path = os.path.join(self.tmp, "a-empty.FCStd")
        proj.save(path)
        proj.close()
        again = Project.open(path)
        try:
            self.assertTrue(again.has_job)
            self.assertEqual(list(again.job.Model.Group), [])
            self.assertAlmostEqual(again.stock_bounds()["zmin"], 0.0, 6)
            self.assertEqual(again.material_check()["resolution"], 0.5)  # aucun parcours : contrôle sans erreur
        finally:
            again.close()

    def test_margins_refused_without_a_part(self):
        proj = Project.create("A margins", starter_library(), machine())
        with self.assertRaises(UserError):
            jobsetup.create_job(proj, self._setup(kind="box_margins"))
        with self.assertRaises(UserError):
            proj.create_job([], stock={"kind": "box_margins"})
        self.assertFalse(proj.has_job)
        proj.close()

    def test_drawing_imported_into_the_stock(self):
        proj = Project.create("A drawing", starter_library(), machine())
        jobsetup.create_job(proj, self._setup(length=150.0, width=100.0, height=18.0))
        svg = os.path.join(self.tmp, "a-sign.svg")
        with open(svg, "w", encoding="utf-8") as fp:
            fp.write('<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" width="120mm" height="80mm" '
                     'viewBox="0 0 120 80"><rect x="10" y="10" width="60" height="30" fill="none" stroke="black"/>'
                     '</svg>')
        res = proj.import_model(svg)
        self.assertEqual(res.kind, "vector")
        clones = jobsetup.adopt_import(proj, res)
        self.assertGreaterEqual(len(clones), 2)  # le vecteur et sa face
        bb = clones[0].Shape.BoundBox
        self.assertAlmostEqual(bb.Center.x, 75.0, 3)
        self.assertAlmostEqual(bb.Center.y, 50.0, 3)
        self.assertAlmostEqual(bb.ZMax, 0.0, 4)
        self.assertIsNotNone(proj.drawing_clone(res.objects[0]))
        proj.close()

    def test_old_flow_unchanged(self):
        """Projet sans réglage (import puis « Brut et montage ») : rien n'est déplacé ni ajouté."""
        proj = Project.create("A old", starter_library(), machine())
        part = proj.import_model(self.step).objects[0]
        before = V(part.Placement.Base)
        proj.create_job([part], stock={"kind": "box_margins", "xy": 2.0, "z_top": 1.0, "z_bottom": 0.0})
        res2 = proj.import_model(self.step, label="Second")
        self.assertEqual(jobsetup.adopt_import(proj, res2), [])
        self.assertEqual(len(proj.job.Model.Group), 1)
        self.assertEqual(part.Placement.Base, before)
        self.assertIsNone(jobsetup.project_resolution(proj))
        self.assertNotIn(jobsetup.SETUP_PROP, proj.info.PropertiesList)  # la lecture n'écrit rien
        s = jobsetup.read(proj)
        self.assertEqual((s["kind"], s["xy"], s["z_top"], s["z_bottom"]), ("box_margins", 2.0, 1.0, 0.0))
        self.assertNotIn(jobsetup.SETUP_PROP, proj.info.PropertiesList)
        proj.close()

    def test_setup_read_back_from_an_old_stock(self):
        """Brut boîte d'un projet d'avant (origine quelconque) : le réglage relu redonne exactement le même brut."""
        proj = Project.create("A read back", starter_library(), machine())
        part = proj.import_model(self.step).objects[0]
        proj.create_job([part], stock={"kind": "box", "length": 94, "width": 64, "height": 14, "origin": [-2, -2, -1.5]})
        s = jobsetup.read(proj)
        self.assertEqual(s["kind"], "box")
        self.assertTrue(s["use_offset"])
        self.assertEqual(jobsetup.stock_spec(s)["origin"], [-2, -2, -1.5])
        proj.set_stock({"kind": "box", "length": 94, "width": 64, "height": 14, "origin": [-47, -32, -14]})
        s = jobsetup.read(proj)
        self.assertEqual((s["datum"], s["z_zero"], s["use_offset"]), ("center", "top", False))
        proj.close()

    def test_round_bar_read_back(self):
        """Barre du 4e axe d'un projet d'avant : rotatif, rayon, longueur et marge en X relus."""
        proj = Project.create("A bar", starter_library(), machine())
        part = proj.import_model(self.step).objects[0]
        proj.create_job([part], stock={"kind": "cylinder_x", "radius": 40.0, "length": 96.0, "x_start": -3.0,
                                       "center": (30.0, 6.0)})
        s = jobsetup.read(proj)
        self.assertEqual((s["project_type"], s["kind"], s["radius"], s["length"]), ("rotary", "cylinder_x", 40.0, 96.0))
        self.assertAlmostEqual(s["xy"], 3.0, 6)
        self.assertEqual(s["axis_center"], [30.0, 6.0])
        proj.close()

    def test_adopt_ignores_unrelated_results(self):
        proj = Project.create("A nothing", starter_library(), machine())
        jobsetup.create_job(proj, self._setup())
        self.assertEqual(jobsetup.adopt_import(proj, ImportResult("solid", [])), [])
        proj.close()


if __name__ == "__main__":
    unittest.main()
