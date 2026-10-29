# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux N3 (nuit 4) : page de réglage du parcours en blocs à pictogramme, façon Aspire.

Logique sans interface (bloc de chaque propriété, pictogrammes, traductions des titres) et, si Qt peut ouvrir une
application hors écran dans FreeCADCmd : bloc « Limite d'usinage » (modèle / brut / géométrie choisie), éditeur
d'une opération réelle (blocs dans l'ordre, seulement ceux qui ont un sens, réglages avancés repliés, aucune
modification en attente à l'ouverture, valeurs relues sans perte), « Ajouter une opération » en blocs. Le parcours
complet (panneau réel, calcul, Ctrl+Z, clavier) est le scénario ``n3-editor-blocks`` (``tests/gui_scenarios_n3.py``).
"""

import json
import os
import unittest

import FreeCAD

from cam2027.project.operations import STRATEGIES

HERE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.dirname(HERE)


def _app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from cam2027.gui.qt import QtWidgets

        return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    except Exception:
        return None


class TestBlockPlacement(unittest.TestCase):
    def test_every_parameter_has_a_block(self):
        from cam2027.gui import opblocks

        keys = set(opblocks.ORDER) | {"entry"}
        for kind, meta in STRATEGIES.items():
            for name in meta["params"]:
                self.assertIn(opblocks.block_of(kind, name), keys, (kind, name))

    def test_capture_blocks(self):
        from cam2027.gui.opblocks import block_of

        self.assertEqual(block_of("contour2027", "StockToLeave", "length"), "allowance")
        self.assertEqual(block_of("surface3d", "DepthOffset", "length"), "allowance")
        self.assertEqual(block_of("surface3d", "BoundBox", "enum"), "limit")
        self.assertEqual(block_of("surface3d", "BoundaryAdjustment", "length"), "limit")
        self.assertEqual(block_of("surface3d", "CutPatternAngle", "angle"), "strategy")
        self.assertEqual(block_of("offsetpocket", "HelixAngle", "angle"), "ramp")
        self.assertEqual(block_of("contour2027", "EntryStyle", "enum"), "ramp")
        self.assertEqual(block_of("contour2027", "ClearanceHeight", "length"), "clearance")
        self.assertEqual(block_of("contour2027", "StepDown", "length"), "tool")
        self.assertEqual(block_of("contour2027", "TabCount", "int"), "entry")
        self.assertEqual(block_of("threadmill", "LeadInOut", "bool"), "thread")
        # perçage : ExtraOffset est la pointe du foret (énumération), pas une surcote
        self.assertEqual(block_of("drilling", "ExtraOffset", "enum"), "strategy")
        self.assertEqual(block_of("pocket", "ExtraOffset", "length"), "allowance")
        # réglages de calcul : section repliée
        self.assertEqual(block_of("surface3d", "LinearDeflection", "length"), "advanced")
        self.assertEqual(block_of("adaptive", "Tolerance", "float"), "advanced")

    def test_pictograms_exist_in_both_themes(self):
        from cam2027.gui import opblocks, theme

        names = set(opblocks.ICONS.values()) | set(opblocks.STRATEGY_ICONS.values())
        for kind in STRATEGIES:
            names.add(opblocks.strategy_icon(kind))
        for name in names:
            for th in ("dark", "light"):
                self.assertTrue(os.path.isfile(theme.icon_path(name, th)), (name, th))

    def test_titles_translated(self):
        from cam2027.gui import opblocks

        with open(os.path.join(MOD, "cam2027", "i18n", "fr.json"), "r", encoding="utf-8") as fp:
            cat = json.load(fp)
        for key, title in opblocks.TITLES.items():
            self.assertIn(title, cat, key)
            self.assertNotEqual(cat[title], title, key)

    def test_field_decimals_keep_the_value(self):
        """Une valeur relue avec assez de décimales (0,0025 mm s'arrondissait à 0,003 et était réécrite)."""
        from cam2027.gui.opeditor import _decimals

        self.assertEqual(_decimals(3.0), 3)
        self.assertEqual(_decimals(0.0025), 4)
        self.assertEqual(_decimals(0.000125), 6)
        self.assertEqual(_decimals(1e-9), 3)
        self.assertEqual(_decimals(None), 3)
        self.assertEqual(_decimals(0.5, 4), 4)

    def test_no_vectric_branding(self):
        """Aucun élément de marque de l'éditeur de référence dans le code ou les textes de la page."""
        for name in ("opblocks.py", "opeditor.py", "addop.py", "toolpicker.py"):
            with open(os.path.join(MOD, "cam2027", "gui", name), "r", encoding="utf-8") as fp:
                text = fp.read().lower()
            self.assertNotIn("vectric", text, name)
            self.assertNotIn("3d raster", text, name)


class _ProjectCase(unittest.TestCase):
    def setUp(self):
        import Part
        from cam2027.gui import state
        from cam2027.project.machine import MachineProfile
        from cam2027.project.project import Project
        from cam2027.tools.library import starter_library

        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
        self._saved_lib = state._library
        self.user = starter_library()
        state.set_library(self.user)
        self.proj = Project.create("N3 %s" % self.id().split(".")[-1], starter_library(),
                                   MachineProfile("test", controller="grbl", post_processor="grbl"))
        part = self.proj.doc.addObject("Part::Feature", "Part")
        part.Shape = Part.makeBox(60, 40, 10).cut(Part.makeBox(20, 16, 4, FreeCAD.Vector(10, 10, 6)))
        self.proj.doc.recompute()
        self.job = self.proj.create_job([part], stock={"kind": "box_margins", "xy": 4.0, "z_top": 1.0, "z_bottom": 0.0})
        self.model = self.job.Model.Group[0]

    def tearDown(self):
        from cam2027.gui import state

        state.set_library(self._saved_lib)
        FreeCAD.closeDocument(self.proj.doc.Name)

    def add(self, kind, tool_type="endmill", params=None, base=None):
        from cam2027.project.operations import tool_fits

        lib = self.proj.library
        tool = next(t for t in lib.tools.values() if tool_fits(kind, t))
        asm = lib.assemblies_for_tool(tool.id)[0]
        op, _rec = self.proj.add_operation(kind, kind, asm.id, tool.presets[0].id,
                                           base=base if base is not None else [(self.model, [])], params=params or {})
        return op

    def editor(self, op):
        from cam2027.gui import opeditor

        ed = opeditor.OperationEditor(self.proj, op)
        ed.resize(400, 800)
        self.addCleanup(lambda: (ed.done(0), ed.deleteLater()))
        return ed


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestLimitChoice(_ProjectCase):
    def test_model_stock_selected(self):
        from cam2027.gui.opblocks import LimitChoice

        lim = LimitChoice(self.proj.doc.Name, True, [], "BoundBox", "BaseBoundBox", ("BaseBoundBox", "Stock"))
        self.assertEqual(lim.current(), "model")
        self.assertEqual(lim.base(), [])
        seen = []
        lim.changed.connect(lambda: seen.append(1))
        lim.select("stock")
        self.assertEqual(lim.bound_value(), "Stock")
        self.assertEqual(lim.base(), [])
        self.assertTrue(seen)
        lim.select("model")
        self.assertEqual(lim.bound_value(), "BaseBoundBox")
        self.assertTrue(lim.take_selection(selection=[(self.model, ["Face6"])]))
        self.assertEqual(lim.current(), "selected")
        self.assertEqual(lim.base(), [(self.model, ["Face6"])])
        self.assertEqual(lim.summary(), "1 face(s)")
        state = lim.state()
        lim.clear_base()
        self.assertEqual(lim.current(), "model")
        self.assertNotEqual(lim.state(), state)
        self.assertFalse(lim.take_selection(selection=[]))  # rien de sélectionné : message, rien changé
        self.assertTrue(lim.status.text())

    def test_selected_at_opening_and_no_stock_choice(self):
        from cam2027.gui.opblocks import LimitChoice

        lim = LimitChoice(self.proj.doc.Name, True, [(self.model, ["Face1"])])
        self.assertEqual(lim.current(), "selected")
        self.assertNotIn("stock", lim.radios)  # stratégie sans limite au brut
        self.assertIsNone(lim.bound_value())
        gen = LimitChoice(self.proj.doc.Name, False, None)
        self.assertIsNone(gen.base())  # opération générée : aucune géométrie écrite


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestEditorBlocks(_ProjectCase):
    def _visible_keys(self, ed):
        return [k for k, b in ed.blocks.items() if not b.isHidden()]

    def test_contour_blocks_in_capture_order(self):
        from cam2027.gui import opblocks

        ed = self.editor(self.add("contour2027"))
        keys = list(ed.blocks)
        self.assertEqual(keys, [k for k in opblocks.ORDER if k in keys])
        for k in ("tool", "depths", "limit", "allowance", "strategy", "ramp", "clearance", "name", "advanced"):
            self.assertIn(k, keys)
        self.assertNotIn("thread", keys)
        self.assertFalse(ed.blocks["advanced"].expanded())
        for k, b in ed.blocks.items():
            self.assertFalse(b.pictogram.pixmap().isNull(), k)
        self.assertIs(ed.widgets["StockToLeave"][1].parent().parent(), ed.blocks["allowance"])
        self.assertFalse(ed.has_unsaved_changes())

    def test_finishing_has_no_ramp_and_shows_stock_limit(self):
        ed = self.editor(self.add("surface3d", params={"SampleInterval": 0.5}))
        self.assertNotIn("ramp", ed.blocks)
        self.assertIn("stock", ed.limit.radios)
        self.assertEqual(ed.limit.current(), "model")
        self.assertFalse(ed.has_unsaved_changes())
        ed.limit.select("stock")
        self.assertTrue(ed.has_unsaved_changes())
        self.assertEqual(ed.params()["BoundBox"], "Stock")

    def test_every_parameter_has_a_field_and_reopens_unchanged(self):
        from cam2027.project.operations import read_params

        for kind in ("contour2027", "offsetpocket", "millface", "surface3d", "drilling", "adaptive"):
            op = self.add(kind)
            ed = self.editor(op)
            names = [n for n in STRATEGIES[kind]["params"] if n in op.PropertiesList]
            missing = [n for n in names if n not in ed.widgets]
            self.assertEqual(missing, [], kind)
            self.assertFalse(ed.has_unsaved_changes(), kind)
            before = read_params(op, names)
            # ce que « Calculer » écrit sans changement : mêmes valeurs, même géométrie
            self.proj.update_operation(op, ed.params())
            base = ed.limit.base()
            if base is not None:
                self.proj.set_operation_base(op, base)
            self.assertEqual(read_params(op, names), before, kind)

    def test_selected_face_limit_written(self):
        op = self.add("contour2027")
        ed = self.editor(op)
        ed.limit.take_selection(selection=[(self.model, ["Face6"])])
        self.assertTrue(ed.has_unsaved_changes())
        self.proj.set_operation_base(op, ed.limit.base())
        self.assertEqual([list(s) for _o, s in op.Base], [["Face6"]])
        ed2 = self.editor(op)
        self.assertEqual(ed2.limit.current(), "selected")
        self.assertFalse(ed2.has_unsaved_changes())

    def test_sections_facade(self):
        ed = self.editor(self.add("adaptive"))
        titles = [ed.tabs.tabText(i) for i in range(ed.tabs.count())]
        for wanted in ("Tool", "Machining limit", "Feeds and speeds", "Strategy settings", "Rest and area"):
            self.assertIn(wanted, titles)
        i = titles.index("Feeds and speeds")
        ed.show()
        ed.tabs.setCurrentIndex(i)
        self.assertTrue(ed.blocks["advanced"].expanded())
        self.assertTrue(ed.tabs.widget(i).isVisible())
        # rest machining : réglé dans le bloc Stratégie (« éviter les zones déjà usinées »)
        self.assertIs(ed.rest_limit.rest_box.parent(), ed.blocks["strategy"].body)
        ed.hide()

    def test_undo_goes_to_the_document_when_nothing_is_pending(self):
        """Ctrl+Z dans le champ Nom après Ctrl+Entrée (rien en attente) : laissé à la commande Annuler du document ;
        avec une saisie en attente, le champ annule sa frappe (fusion de la nuit 4 : t2-keyboard « Ctrl+Z did
        nothing », focus rendu au champ Nom par N5)."""
        from cam2027.gui.qt import QtCore, QtGui, QtWidgets

        ed = self.editor(self.add("contour2027"))

        def override(widget, key=QtCore.Qt.Key_Z):
            ev = QtGui.QKeyEvent(QtCore.QEvent.ShortcutOverride, key, QtCore.Qt.ControlModifier)
            ev.ignore()
            QtWidgets.QApplication.sendEvent(widget, ev)
            return ev.isAccepted()

        ed.name.setText(ed.name.text() + " x")
        ed._snapshot = ed._current_state()  # comme après « Appliquer »
        self.assertFalse(ed.has_unsaved_changes())
        self.assertFalse(override(ed.name))  # Ctrl+Z : pour FreeCAD
        self.assertFalse(override(ed.name, QtCore.Qt.Key_Y))  # Ctrl+Y : pour FreeCAD
        spin = ed.widgets["StepDown"][1]
        self.assertFalse(override(spin))
        ed.name.setText(ed.name.text() + "y")  # saisie en attente : l'annulation du champ
        self.assertTrue(ed.has_unsaved_changes())
        self.assertTrue(override(ed.name))

    def test_primary_button_is_compute(self):
        ed = self.editor(self.add("contour2027"))
        self.assertEqual(ed.primary_button.text(), "Compute")
        self.assertIs(ed.first_field(), ed.name)


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestAddPageBlocks(_ProjectCase):
    def test_blocks(self):
        from cam2027.gui.addop import AddOperationPage

        page = AddOperationPage(self.proj, [])
        self.addCleanup(page.deleteLater)
        self.assertEqual(list(page.blocks), ["result", "strategy", "tool", "name"])
        for k, b in page.blocks.items():
            self.assertFalse(b.pictogram.pixmap().isNull(), k)
        self.assertTrue(page.select_strategy("surface3d"))
        self.assertEqual(page.blocks["strategy"].icon_name, "surface")
        self.assertTrue(page.select_strategy("drilling"))
        self.assertEqual(page.blocks["strategy"].icon_name, "drill")
        self.assertTrue(page.name.text())


if __name__ == "__main__":
    unittest.main()
