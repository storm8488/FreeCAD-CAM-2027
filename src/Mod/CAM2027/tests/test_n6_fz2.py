# SPDX-License-Identifier: LGPL-2.1-or-later
"""[FZ2] Nuit 6, constats du testeur à la souris (projet rotatif, carpe koï) : textes anglais dans l'interface
française (copie de secours C012, préréglage de coupe C006), message d'import trompeur en projet rotatif (C004)."""

import os
import tempfile
import unittest
import unittest.mock

import FreeCAD
import Mesh
import Part

from cam2027 import i18n
from cam2027.i18n import tr_msg


class _French(unittest.TestCase):
    def setUp(self):
        previous = i18n.language()
        i18n.set_language("fr")
        self.addCleanup(i18n.set_language, previous)


def _open_mesh_stl(folder):
    """Demi-sphère ouverte : importée comme surface 3D (jamais convertie en solide)."""
    mesh = Mesh.createSphere(5.0, 20)
    mesh.removeFacets([i for i, f in enumerate(mesh.Facets) if f.Points[0][2] < 0])
    path = os.path.join(folder, "open.stl")
    mesh.write(path)
    return path


class TestRecoveryWarningTranslated(_French):
    def test_skipped_copy_warning_in_french(self):
        """C012 : « Fraiz: no recovery copy before the computation… » s'affichait en anglais dans Fraiz en français."""
        import Mesh as _Mesh

        from cam2027.project import importers, recovery

        doc = FreeCAD.newDocument("FZ2Huge")
        self.addCleanup(lambda: "FZ2Huge" in FreeCAD.listDocuments() and FreeCAD.closeDocument("FZ2Huge"))
        src = doc.addObject("Mesh::Feature", "Carp")
        src.Mesh = _Mesh.createSphere(10.0, 20)
        surf = doc.addObject("Part::Feature", "Carp_surface")
        surf.Shape = Part.makeSphere(10.0)
        surf.addProperty("App::PropertyBool", importers.MESH_SURFACE_PROPERTY, "CAM2027", "")
        setattr(surf, importers.MESH_SURFACE_PROPERTY, True)
        said = []
        with unittest.mock.patch.object(recovery, "MAX_SURFACE_FACES", src.Mesh.CountFacets - 1), \
                unittest.mock.patch.object(recovery, "_warn", said.append):
            self.assertIsNone(recovery.save_before_computation(doc))
        self.assertEqual(len(said), 1)
        self.assertIn("pas de copie de secours", said[0])
        self.assertNotIn("no recovery copy", said[0])
        self.assertIn(str(src.Mesh.CountFacets), said[0].replace(" ", "").replace(" ", ""))


class TestRecoveryOfLightSurfaces(unittest.TestCase):
    def test_light_surface_does_not_block_the_copy(self):
        """C012 / F8 : une surface allégée n'enregistre que ses triangles (carpe : copie 1,0-1,1 s, 33 Mo, mesurée) ;
        ses faces ne comptent plus dans le seuil, la copie de secours est écrite. Une surface dont les faces sont
        enregistrées compte toujours (test_n6_f1)."""
        from cam2027.project import importers, recovery

        doc = FreeCAD.newDocument("FZ2Light")
        self.addCleanup(lambda: "FZ2Light" in FreeCAD.listDocuments() and FreeCAD.closeDocument("FZ2Light"))
        src = doc.addObject("Mesh::Feature", "Carp")
        src.Mesh = Mesh.createSphere(10.0, 20)
        surf = doc.addObject("Part::Feature", "Carp_surface")
        surf.Shape = Part.makeSphere(10.0)
        surf.addProperty("App::PropertyBool", importers.MESH_SURFACE_PROPERTY, "CAM2027", "")
        setattr(surf, importers.MESH_SURFACE_PROPERTY, True)
        self.assertEqual(recovery.surface_faces(doc), src.Mesh.CountFacets)
        importers.make_light_surface(surf, mesh=src.Mesh)
        self.assertEqual(recovery.surface_faces(doc), 0)
        with unittest.mock.patch.object(recovery, "MAX_SURFACE_FACES", src.Mesh.CountFacets - 1):
            path = recovery.save_before_computation(doc)
        self.addCleanup(lambda: path and os.path.isfile(path) and os.remove(path))
        self.assertTrue(path and os.path.isfile(path))


class TestPresetNameTranslated(_French):
    def test_starter_preset_names_in_french(self):
        """C006 : « Wood roughing (ébauche, bois) » dans le panneau d'opération en français. Le nom enregistré ne
        change pas (identifiant stable, préréglages de l'utilisateur intacts)."""
        from cam2027.gui.labels import preset_label
        from cam2027.tools.library import starter_library

        lib = starter_library()
        names = [p.name for t in lib.tools.values() for p in t.presets]
        self.assertIn("Wood roughing", names)  # stocké en anglais
        catalog = i18n._load_catalog()
        for t in lib.tools.values():
            for p in t.presets:
                self.assertIn(p.name, catalog, p.name)
                self.assertTrue(preset_label(p).startswith(catalog[p.name]), preset_label(p))
        wood = next(p for t in lib.tools.values() for p in t.presets if p.name == "Wood roughing")
        self.assertNotIn("Wood", preset_label(wood))

    def test_user_preset_name_shown_as_typed(self):
        from cam2027.gui.labels import preset_label
        from cam2027.tools.model import CuttingPreset

        self.assertTrue(preset_label(CuttingPreset("Mon chêne", usage="roughing", material="wood")).startswith("Mon chêne ("))


class TestRotaryImportMessage(_French):
    def test_mesh_surface_message_names_the_four_axis_operations_in_a_rotary_project(self):
        """C004 : en projet rotatif, « seules les finitions 3D (surface, Z constant) peuvent l'usiner » était faux :
        l'ébauche et la finition 4 axes usinent la surface. En projet à plat, le message reste celui d'avant."""
        from cam2027.project.machine import MachineProfile
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        tmp = tempfile.mkdtemp()
        stl = _open_mesh_stl(tmp)
        machine = MachineProfile("test", controller="grbl", post_processor="grbl",
                                 post_processor_args="--no-show-editor --precision=3")

        rot = Project.create("FZ2Rot", starter_library(), machine)
        self.addCleanup(lambda: FreeCAD.closeDocument(rot.doc.Name))
        bar = rot.doc.addObject("Part::Feature", "Bar")
        bar.Shape = Part.makeCylinder(5.0, 40.0, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0))
        rot.create_job([bar], stock={"kind": "cylinder_x", "radius": 10.0, "length": 50.0, "x_start": -5.0,
                                     "center": (0.0, 0.0)})
        res = rot.import_model(stl)
        text = " ".join(tr_msg(w) for w in res.warnings)
        self.assertIn("surface 3D", text)
        self.assertIn("4 axes", text)
        self.assertNotIn("seules les finitions 3D", text)

        flat = Project.create("FZ2Flat", starter_library(), machine)
        self.addCleanup(lambda: FreeCAD.closeDocument(flat.doc.Name))
        res = flat.import_model(stl)
        text = " ".join(tr_msg(w) for w in res.warnings)
        self.assertIn("seules les finitions 3D", text)
        self.assertNotIn("4 axes", text)


if __name__ == "__main__":
    unittest.main()
