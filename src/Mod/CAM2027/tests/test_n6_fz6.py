# SPDX-License-Identifier: LGPL-2.1-or-later
"""[FZ6] Nuit 6, constats du testeur à la souris (S3, plateau à 6 poches puis dessin SVG) : sélection 3D périmée
(C031, C034), profondeur d'un contour de dessin (C036), noms d'outils de démarrage en français (C029), bouton
coupé de l'éditeur de poche (C030), indication du panneau sous le dessin 2D (C033)."""

import unittest
import unittest.mock

import FreeCAD
import Part

from cam2027 import i18n
from test_nuit4_n3 import _ProjectCase, _app


class _French(unittest.TestCase):
    def setUp(self):
        previous = i18n.language()
        i18n.set_language("fr")
        self.addCleanup(i18n.set_language, previous)


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestStaleSelection(_ProjectCase):
    """C031 / C034 : les faces prises pour une opération ne passent pas à la suivante."""

    def _open(self):
        from cam2027.gui import opeditor

        ed = opeditor.OperationEditor(self.proj, self.add("pocket"))
        ed.resize(400, 800)
        self.addCleanup(ed.deleteLater)
        return ed

    def test_closing_the_editor_clears_the_3d_selection(self):
        from cam2027.gui import opeditor

        ed = self._open()
        with unittest.mock.patch.object(opeditor, "FreeCADGui") as gui:
            ed.done(0)
        gui.Selection.clearSelection.assert_called_once()

    def test_accept_path_also_clears(self):
        from cam2027.gui import opeditor

        ed = self._open()
        with unittest.mock.patch.object(opeditor, "FreeCADGui") as gui:
            ed.done(1)
        gui.Selection.clearSelection.assert_called_once()

    def test_revert_keeps_the_selection(self):
        from cam2027.gui import opeditor

        ed = self._open()
        ed.name.setText("autre nom")  # modification en attente : le retour à l'état de l'opération rouvre la page
        with unittest.mock.patch.object(opeditor, "FreeCADGui") as gui, \
                unittest.mock.patch.object(opeditor, "open_editor") as reopen:
            ed.revert()
        gui.Selection.clearSelection.assert_not_called()
        reopen.assert_called_once()

    def test_clear_is_harmless_without_a_view(self):
        from cam2027.gui import opeditor

        with unittest.mock.patch.object(opeditor, "FreeCADGui") as gui:
            gui.Selection.clearSelection.side_effect = RuntimeError("no view")
            opeditor.clear_3d_selection()


class TestDrawingDepth(_ProjectCase):
    """C036 : un contour / une gravure sur un dessin 2D seul ne descend pas jusqu'au fond du brut."""

    def _drawing(self, z=0.0):
        obj = self.proj.doc.addObject("Part::Feature", "Path_w")
        obj.Shape = Part.Wire(Part.makeCircle(5.0, FreeCAD.Vector(20, 20, z)))
        return obj

    def test_drawing_contour_is_shallow(self):
        from cam2027.gui.addop import DRAWING_DEPTH, drawing_depth_params

        for kind in ("contour2027", "profile", "pocket2d", "engrave"):
            got = drawing_depth_params(self.proj, kind, [(self._drawing(), [])])
            self.assertAlmostEqual(got["FinalDepth"], -DRAWING_DEPTH, msg=kind)

    def test_follows_the_drawing_height(self):
        from cam2027.gui.addop import drawing_depth_params

        self.assertAlmostEqual(drawing_depth_params(self.proj, "engrave", [(self._drawing(2.0), [])])["FinalDepth"], 1.0)

    def test_untouched_cases(self):
        from cam2027.gui.addop import drawing_depth_params

        drawing = self._drawing()
        self.assertEqual(drawing_depth_params(self.proj, "contour2027", [(self.model, [])]), {})  # pièce 3D
        self.assertEqual(drawing_depth_params(self.proj, "contour2027", [(drawing, []), (self.model, [])]), {})
        self.assertEqual(drawing_depth_params(self.proj, "contour2027", []), {})  # rien de choisi
        self.assertEqual(drawing_depth_params(self.proj, "contour2027", [(drawing, [])], {"FinalDepth": -3}), {})
        self.assertEqual(drawing_depth_params(self.proj, "pocket", [(drawing, [])]), {})  # autre stratégie
        self.assertEqual(drawing_depth_params(self.proj, "vcarve", [(drawing, [])]), {})  # profondeur dictée par le V

    def test_sheet_under_the_drawing_keeps_the_through_cut(self):
        from cam2027.gui.addop import drawing_depth_params
        from cam2027.project import jobsetup

        setup = jobsetup.read(self.proj)
        setup["kind"] = "sheet"
        jobsetup.write(self.proj, setup)
        self.assertEqual(drawing_depth_params(self.proj, "contour2027", [(self._drawing(), [])]), {})


class TestStarterNamesInFrench(_French):
    """C029 : « 6 mm flat end mill 2F » dans l'interface française ; le nom enregistré ne change pas."""

    def test_every_starter_tool_has_a_french_name(self):
        from cam2027.tools.library import starter_library

        lib = starter_library()
        for tool in lib.tools.values():
            self.assertNotEqual(i18n.tr(tool.name), tool.name, tool.name)
        for asm in lib.assemblies.values():
            self.assertNotIn("end mill", i18n.tr(asm.name.split(" ", 1)[1]))

    def test_labels_and_stored_names(self):
        from cam2027.gui.labels import asm_label
        from cam2027.gui.toolpicker import tool_label
        from cam2027.tools.library import starter_library

        lib = starter_library()
        tool = next(t for t in lib.tools.values() if t.name == "6 mm flat end mill 2F")
        self.assertEqual(tool.name, "6 mm flat end mill 2F")  # stocké : inchangé
        self.assertNotIn("flat end mill", tool_label(tool, 1))
        self.assertIn("Fraise", tool_label(tool, 1))
        asm = lib.assemblies_for_tool(tool.id)[0]
        self.assertEqual(asm.name, "T1 6 mm flat end mill 2F")
        self.assertEqual(asm_label(asm), "T1 - Fraise 2 tailles 6 mm, 2 dents")

    def test_user_names_untouched(self):
        from cam2027.gui.toolpicker import tool_label
        from cam2027.tools.library import ToolDefinition

        tool = ToolDefinition("Ma fraise perso", "endmill", dict(diameter=5, shank_diameter=5, overall_length=40, flute_length=12), flute_count=2)
        self.assertIn("(Ma fraise perso)", tool_label(tool))


class TestDrawingHint(_French):
    """C033 : l'indication de l'import d'un dessin 2D désigne le vrai chemin (Préparer > Brut et repère)."""

    def test_path_names_real_controls(self):
        text = i18n.tr("2D drawing: next, Prepare > Stock and origin > Set..., then Stock shape: Sheet under the 2D drawing.")
        self.assertIn("Brut et repère", text)
        self.assertIn("Forme du brut", text)
        self.assertNotIn("Brut et montage", text)
        self.assertEqual(i18n.tr("Stock and origin"), "Brut et repère")  # titre de la rangée du navigateur


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestClippedButton(_ProjectCase):
    """C030 : après « Prendre la sélection 3D », le dernier bouton est atteignable dans la zone défilante."""

    def test_last_button_scrolled_into_view(self):
        from cam2027.gui.opblocks import LimitChoice
        from cam2027.gui.qt import QtCore

        ed = self.editor(self.add("pocket"))
        ed.resize(400, 420)
        ed.show()
        lim = ed.findChild(LimitChoice)
        for _ in range(5):
            _app().processEvents()
        lim.take_selection(selection=[(self.model, ["Face1", "Face2"])])
        for _ in range(8):
            _app().processEvents()
        area = ed.scroll_area
        bottom = lim.clear_button.mapTo(area.viewport(), QtCore.QPoint(0, lim.clear_button.height())).y()
        self.assertTrue(0 < bottom <= area.viewport().height(), bottom)

    def test_no_scroll_jump_when_the_page_opens(self):
        from cam2027.gui.opblocks import LimitChoice

        op = self.add("pocket", base=[(self.model, ["Face1"])])
        ed = self.editor(op)
        ed.resize(400, 420)
        ed.show()
        for _ in range(8):
            _app().processEvents()
        self.assertEqual(ed.scroll_area.verticalScrollBar().value(), 0)
        self.assertIsNotNone(ed.findChild(LimitChoice))


if __name__ == "__main__":
    unittest.main()
