# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 6, FZ5 : scénario S3 d'Astra (plateau 90 x 60 x 12 à 6 alvéoles, poche, contour, export, dessin SVG gravé).

- C032 : export refusé avec [Errno 22], chemin « C:\\Users\\damoC:\\Users\\damou\\...\\astra-s3.ncu\\astra-s3.nc » (clic
  dans le champ puis frappe : le chemin tapé inséré au milieu de l'ancien). Le chemin saisi est vérifié avant le
  post-traitement : absolu gardé tel quel, nom relatif dans le dossier du projet, chemin impossible refusé en clair.
- C026 / C028 : poche créée avec la pièce sélectionnée entière : échec « choisir les faces à évider » (3 fois, en
  anglais) et profondeur finale restée à 0. La pièce entière vaut désormais « sans sélection » : fonds trouvés.
- C027 : l'erreur de la poche 2D affichée par FreeCAD pendant le recalcul est traduite.
- C035 : gravure du dessin choisi « entier » dans l'éditeur : Base vide, « aucun parcours valide ». Le dessin choisi
  dans l'éditeur est développé (arêtes / face) comme à la création."""

import contextlib
import os
import shutil
import tempfile
import unittest

import FreeCAD
import Part

from cam2027 import i18n
from cam2027.i18n import UserError, tr_msg
from cam2027.project import export as exportmod, jobsetup
from cam2027.project.machine import MachineProfile
from cam2027.project.project import Project
from cam2027.tools.library import starter_library

V = FreeCAD.Vector

SIGN = ('<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" width="120mm" height="80mm" viewBox="0 0 120 80">'
        '<rect x="10" y="10" width="60" height="30" fill="none" stroke="black"/>'
        '<circle cx="95" cy="25" r="14" fill="none" stroke="black"/>'
        '<path d="M 10 60 L 70 60 L 40 72 Z" fill="none" stroke="black"/></svg>')


def _machine():
    return MachineProfile("test", controller="grbl", post_processor="grbl",
                          post_processor_args="--no-show-editor --precision=3")


def _tray(tmp):
    """Le plateau d'Astra : 90 x 60 x 12, 6 alvéoles 24 x 22 x 8 (fonds à 8 mm sous le dessus)."""
    tray = Part.makeBox(90, 60, 12)
    for i in range(3):
        for j in range(2):
            tray = tray.cut(Part.makeBox(24, 22, 8, V(6 + i * 28, 6 + j * 26, 4)))
    path = os.path.join(tmp, "tray.step")
    tray.exportStep(path)
    return path


def _s3_project(tmp):
    """Comme Astra : brut 200 x 300 x 60, plateau importé, brut ajusté (marge 2 mm, dessus et dessous 0)."""
    lib = starter_library()
    proj = Project.create("astra-s3", lib, _machine())
    jobsetup.create_job(proj, dict(jobsetup.defaults(), length=200.0, width=300.0, height=60.0))
    res = proj.import_model(_tray(tmp))
    jobsetup.adopt_import(proj, res)
    proj.set_stock({"kind": "box_margins", "xy": 2.0, "z_top": 0.0, "z_bottom": 0.0})
    return proj, lib, res.objects[0]


@contextlib.contextmanager
def _french():
    saved = i18n.language()
    i18n.set_language("fr")
    try:
        yield
    finally:
        i18n.set_language(saved)


class TestExportPath(unittest.TestCase):
    """C032"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fz5-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_absolute_path_used_as_typed(self):
        path = os.path.join(self.tmp, "astra-s3.nc")
        self.assertEqual(exportmod.output_path(path, os.path.expanduser("~")), path)
        self.assertEqual(exportmod.output_path('  "%s" ' % path, "unused"), path)  # copié avec guillemets

    def test_relative_name_goes_to_the_default_folder(self):
        self.assertEqual(exportmod.output_path("astra-s3.nc", self.tmp), os.path.join(self.tmp, "astra-s3.nc"))

    @unittest.skipUnless(os.name == "nt", "chemins Windows")
    def test_two_glued_paths_refused_with_a_clear_message(self):
        home = os.path.expanduser("~")
        typed = os.path.join(self.tmp, "astra-s3.nc")
        glued = home[:-1] + typed + home[-1] + "\\astra-s3.nc"  # ce qu'Astra a obtenu (C032)
        with self.assertRaises(UserError) as cm:
            exportmod.output_path(glued, home)
        with _french():
            self.assertIn("fichier de sortie invalide", tr_msg(cm.exception))

    def test_missing_folder_and_folder_refused(self):
        with self.assertRaises(UserError):
            exportmod.output_path(os.path.join(self.tmp, "absent", "a.nc"), self.tmp)
        with self.assertRaises(UserError):
            exportmod.output_path(self.tmp, self.tmp)
        with self.assertRaises(UserError):
            exportmod.output_path("   ", self.tmp)


class TestS3Pocket(unittest.TestCase):
    """C026, C027, C028"""

    @classmethod
    def setUpClass(cls):
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fz5-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_whole_part_selected_pockets_every_floor_to_its_depth(self):
        from cam2027.gui import addop
        from test_rot_k3 import _gui_stubs

        proj, lib, tray = _s3_project(self.tmp)
        endmill = lib.search("6 mm flat end mill")[0]
        asm = lib.assemblies_for_tool(endmill.id)[0]
        msgs = []
        with _gui_stubs(msgs):
            addop.create_operation(proj, "offsetpocket", "", asm.id, endmill.presets[0].id, [(tray, [])])
        self.assertFalse([m for m in msgs if m[0] == "warn"], msgs)
        ops = [proj.doc.getObject(n) for n in proj.registry]
        self.assertEqual(len(ops), 1)
        op = ops[0]
        self.assertEqual(proj.operation_state(op), "computed")
        self.assertEqual(len(op.Base[0][1]), 6)  # les 6 fonds
        self.assertAlmostEqual(op.FinalDepth.Value, -8.0, places=3)
        cuts = [c for c in op.Path.Commands if c.Name in ("G1", "G01") and "Z" in c.Parameters]
        self.assertAlmostEqual(min(c.Parameters["Z"] for c in cuts), -8.0, places=3)
        bb = proj.job.Model.Group[0].Shape.BoundBox
        floors = set()
        for c in op.Path.Commands:
            p = c.Parameters
            if c.Name in ("G1", "G01") and abs(p.get("Z", 0.0) + 8.0) < 1e-3 and "X" in p and "Y" in p:
                floors.add((int((p["X"] - bb.XMin - 6) // 28), int((p["Y"] - bb.YMin - 6) // 26)))
        self.assertEqual(len(floors), 6, floors)  # chaque alvéole usinée à son fond
        proj.close()

    def test_pocket_refusal_shown_translated(self):
        from cam2027.project import offsetpocket

        with _french():
            err = offsetpocket.shown(UserError("2D pocket: select the faces to pocket (drawing faces or pocket floors)"))
            self.assertIn("choisir les faces", str(err))  # texte des notifications de FreeCAD
            self.assertEqual(tr_msg(err), str(err))
        self.assertEqual(err.template, "2D pocket: select the faces to pocket (drawing faces or pocket floors)")


class TestS3Engraving(unittest.TestCase):
    """C035"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fz5-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_drawing_chosen_whole_in_the_editor_is_engraved(self):
        proj, lib, _tray_obj = _s3_project(self.tmp)
        svg = os.path.join(self.tmp, "sign.svg")
        with open(svg, "w", encoding="utf-8") as fp:
            fp.write(SIGN)
        shapes = proj.import_model(svg).objects
        self.assertEqual(len(shapes), 3)
        vbit = lib.search("V-bit")[0]
        asm = lib.assemblies_for_tool(vbit.id)[0]
        clone = proj.job.Model.Group[0]
        floor = next("Face%d" % (i + 1) for i, f in enumerate(clone.Shape.Faces)
                     if f.BoundBox.ZLength < 1e-6 and abs(f.BoundBox.ZMin + 8.0) < 1e-3)
        op, _rec = proj.add_operation("engrave", "Gravure", asm.id, vbit.presets[0].id, base=[(clone, [floor])])
        proj.compute()
        proj.set_operation_base(op, [(o, []) for o in shapes])  # « entier » dans la liste de l'éditeur
        proj.update_operation(op, {"StartDepth": 0.0, "FinalDepth": -3.0})
        proj.compute()
        self.assertEqual(sorted(o.Name for o, _s in op.Base), sorted(o.Name for o in shapes))
        self.assertTrue(all(subs for _o, subs in op.Base))
        self.assertEqual(proj.operation_state(op), "computed")
        zs = [c.Parameters["Z"] for c in op.Path.Commands if c.Name in ("G1", "G01") and "Z" in c.Parameters]
        self.assertAlmostEqual(min(zs), -3.0, places=3)
        proj.close()


if __name__ == "__main__":
    unittest.main()
