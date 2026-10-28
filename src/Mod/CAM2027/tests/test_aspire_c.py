# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flux Aspire C : bibliothèque d'outils en fenêtre libre, choisie depuis le bloc Outil d'une opération.

Logique sans interface (outil et préréglage retrouvés dans l'instantané du projet) et, si Qt peut ouvrir une
application hors écran dans FreeCADCmd : arbre des outils par type, filtres, outils du projet seul en lecture,
bloc Outil (« Choisir… » / « Modifier… »), fenêtre non modale, « Choisir » qui passe outil et préréglage à la
page, place de la fenêtre gardée. Le parcours complet (éditeur, recalcul, Ctrl+Z) est le scénario
``aspire-c-choose-tool`` (``tests/gui_scenarios_c.py``)."""

import os
import unittest
import uuid

import FreeCAD

from cam2027.project.machine import MachineProfile
from cam2027.project.project import Project
from cam2027.tools.library import starter_library
from cam2027.tools.model import ToolDefinition, TOOL_TYPES

GUI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cam2027", "gui")


def _source(name):
    with open(os.path.join(GUI, name + ".py"), "r", encoding="utf-8") as fp:
        return fp.read()


def _app():
    """QApplication hors écran, ou None si FreeCADCmd ne peut pas en ouvrir une."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from cam2027.gui.qt import QtWidgets

        return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    except Exception:
        return None


def _same_tool_other_id(tool):
    data = tool.to_dict()
    data["id"] = str(uuid.uuid4())
    for p in data.get("presets", []):
        p["id"] = str(uuid.uuid4())
    return ToolDefinition.from_dict(data)


class _ProjectCase(unittest.TestCase):
    def setUp(self):
        FreeCAD.ConfigSet("SuppressRecomputeRequiredDialog", "True")
        from cam2027.gui import state

        self._saved_lib = state._library
        self.user = starter_library()  # sans chemin : jamais enregistrée (la vraie bibliothèque n'est pas touchée)
        state.set_library(self.user)
        self.proj = Project.create("Aspire C %s" % self.id().split(".")[-1], starter_library(),
                                   MachineProfile("test", controller="grbl", post_processor="grbl"))

    def tearDown(self):
        from cam2027.gui import state

        state.set_library(self._saved_lib)
        FreeCAD.closeDocument(self.proj.doc.Name)


class TestSnapshotMatch(_ProjectCase):
    def test_same_id(self):
        from cam2027.gui.toolpicker import snapshot_tool_id

        tool = next(iter(self.proj.library.tools.values()))
        self.assertEqual(snapshot_tool_id(self.proj.library, tool), tool.id)
        # bibliothèque de démarrage refaite (autres identifiants) : le même outil est retrouvé
        twin = next(t for t in self.user.tools.values() if t.name == tool.name)
        self.assertNotEqual(twin.id, tool.id)
        self.assertEqual(snapshot_tool_id(self.proj.library, twin), tool.id)
        self.assertIsNone(snapshot_tool_id(self.proj.library, None))

    def test_same_tool_under_another_id(self):
        """Même nom, type et cotes sous un autre identifiant (autre bibliothèque de démarrage) : l'instantané
        ne reprend pas ce doublon, l'outil du projet est retrouvé."""
        from cam2027.gui.toolpicker import snapshot_tool_id

        snap = self.proj.library
        original = next(t for t in snap.tools.values() if t.tool_type == "endmill")
        twin = _same_tool_other_id(original)
        self.assertEqual(snapshot_tool_id(snap, twin), original.id)
        twin.geometry.diameter = original.geometry.diameter + 1.0
        self.assertIsNone(snapshot_tool_id(snap, twin))

    def test_preset_by_id_then_name_then_first(self):
        from cam2027.gui.toolpicker import snapshot_preset_id

        tool = next(t for t in self.proj.library.tools.values() if len(t.presets) >= 1)
        last = tool.presets[-1]
        self.assertEqual(snapshot_preset_id(tool, last.id), last.id)
        self.assertEqual(snapshot_preset_id(tool, "unknown", last.name), last.id)
        self.assertEqual(snapshot_preset_id(tool, "unknown", "no such name"), tool.presets[0].id)
        empty = ToolDefinition("No preset", "endmill", dict(diameter=4, overall_length=40, flute_length=10))
        self.assertIsNone(snapshot_preset_id(empty, "x"))

    def test_assembly_for_twin_tool(self):
        """Outil choisi dans la bibliothèque de l'utilisateur, présent dans le projet sous un autre
        identifiant : son assemblage dans le projet est rendu (avant : rien, le choix était ignoré)."""
        from cam2027.gui.toolpicker import assembly_for

        snap_tool = next(t for t in self.proj.library.tools.values() if t.tool_type == "endmill")
        twin = _same_tool_other_id(snap_tool)
        self.user.add_tool(twin)
        asm_id = assembly_for(self.proj, twin.id)
        self.assertIsNotNone(asm_id)
        self.assertEqual(self.proj.library.assembly(asm_id).tool_id, snap_tool.id)

    def test_assembly_for_new_tool(self):
        from cam2027.gui.toolpicker import assembly_for

        tool = ToolDefinition("Aspire C 5 mm", "endmill", dict(diameter=5, overall_length=45, flute_length=15))
        self.user.add_tool(tool)
        asm_id = assembly_for(self.proj, tool.id)
        self.assertIsNotNone(asm_id)
        self.assertIn(tool.id, self.proj.library.tools)
        self.assertTrue(self.proj.library.tool(tool.id).presets, "a usable preset is created")


class TestNonModalSource(unittest.TestCase):
    def test_no_modal_picker_left(self):
        """Le choix de l'outil ne passe plus par un dialogue modal : la bibliothèque est une fenêtre libre."""
        src = _source("toolpicker")
        self.assertNotIn("exec_dialog", src)
        self.assertNotIn("class ToolPickerDialog", src)
        self.assertIn("show_tool_library(self", src)
        panels = _source("panels")
        self.assertIn("class ToolLibraryWindow(QtWidgets.QDialog)", panels)
        self.assertIn("self.setModal(False)", panels)
        self.assertNotIn('_dock("ToolLibrary"', panels)


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestLibraryTree(_ProjectCase):
    def _panel(self):
        from cam2027.gui.panels import ToolLibraryPanel

        return ToolLibraryPanel()

    def test_tree_groups_by_type(self):
        from cam2027.gui.qt import QtCore

        p = self._panel()
        groups = [p.tree.topLevelItem(i) for i in range(p.tree.topLevelItemCount())]
        types = [k for k in TOOL_TYPES if any(t.tool_type == k for t in self.user.tools.values())]
        self.assertEqual(len(groups), len(types))
        ids = [p._tool_id(it) for it in p.tool_items()]
        self.assertEqual(sorted(ids), sorted(self.user.tools))
        for g in groups:
            self.assertFalse(bool(g.flags() & QtCore.Qt.ItemIsSelectable), "a type folder is not selectable")
            self.assertTrue(g.isExpanded())
            kinds = {self.user.tool(p._tool_id(g.child(j))).tool_type for j in range(g.childCount())}
            self.assertEqual(len(kinds), 1)

    def test_search_and_select(self):
        p = self._panel()
        tool = next(t for t in self.user.tools.values() if t.geometry.diameter == 3)
        p.search.setText("3")
        listed = [p._tool_id(it) for it in p.tool_items()]
        self.assertIn(tool.id, listed)
        self.assertTrue(all(self.user.tool(tid).geometry.diameter == 3 or "3" in self.user.tool(tid).name
                            for tid in listed))
        self.assertTrue(p.select_tool(tool.id))
        self.assertEqual(p.current.id, tool.id)
        self.assertEqual(p.f_name.text(), tool.name)
        self.assertFalse(p.select_tool("not-a-tool"))

    def test_pick_filter_and_project_only_tools(self):
        p = self._panel()
        only = ToolDefinition("Project only 7 mm", "endmill", dict(diameter=7, overall_length=50, flute_length=20))
        snap = self.proj.library
        snap.add_tool(only)
        p.set_pick(lambda t: t.tool_type == "endmill", snap)
        # les outils du projet qui sont aussi dans la bibliothèque (autre identifiant) ne sont pas en double
        self.assertTrue(p.only_fitting.isVisibleTo(p))
        listed = {p._tool_id(it): it for it in p.tool_items()}
        self.assertIn(only.id, listed)
        self.assertTrue(listed[only.id].font(0).italic())
        self.assertTrue(all((self.user.tools.get(tid) or snap.tool(tid)).tool_type == "endmill" for tid in listed))
        p.select_tool(only.id)
        self.assertFalse(p.is_editable())
        self.assertFalse(p.tabs.widget(0).widget().isEnabled(), "a project-only tool is read only")
        p.only_fitting.setChecked(False)
        self.assertEqual(len(p.tool_items()), len(self.user.tools) + 1)
        p.set_pick(None, None)
        self.assertFalse(p.only_fitting.isVisibleTo(p))
        self.assertNotIn(only.id, [p._tool_id(it) for it in p.tool_items()])


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestToolWindow(_ProjectCase):
    def setUp(self):
        super(TestToolWindow, self).setUp()
        from cam2027.gui import panels

        self.param = FreeCAD.ParamGet(panels._LIBRARY_PARAM)
        self._saved_geo = self.param.GetString(panels._LIBRARY_GEOMETRY, "")

    def tearDown(self):
        from cam2027.gui import panels

        self.param.SetString(panels._LIBRARY_GEOMETRY, self._saved_geo)
        super(TestToolWindow, self).tearDown()

    def _field(self):
        from cam2027.gui.toolpicker import ToolField

        field = ToolField(self.proj, "profile")
        field.set_kind("profile")
        return field

    def test_tool_block(self):
        from cam2027.i18n import tr

        field = self._field()
        self.assertEqual(field.select_button.text(), tr("Choose..."))
        self.assertEqual(field.edit_button.text(), tr("Modify..."))
        self.assertIn(field.tool().name, field.name_label.text())
        self.assertFalse(field.combo.isVisibleTo(field), "no other tool used yet: the list is hidden")

    def test_window_is_free_and_choose_applies(self):
        from cam2027.gui.panels import ToolLibraryWindow

        field = self._field()
        got = []
        field.on_chosen = lambda preset_id: (got.append(preset_id), (True, "ok"))[1]
        win = ToolLibraryWindow(None)
        self.assertFalse(win.isModal())
        win.bind(field)
        self.assertTrue(win.is_picking())
        self.assertTrue(win.choose_button.isVisibleTo(win))
        current = field.tool()
        other = next(t for t in self.user.tools.values() if field.fits(t) and t.id != current.id
                     and t.geometry.diameter != current.geometry.diameter)
        win.panel.search.setText("no such tool")  # recherche restée d'une ouverture précédente
        self.assertTrue(win.focus_tool(other.id))
        self.assertEqual(win.panel.search.text(), "")
        self.assertEqual(win.preset_combo.count(), len(other.presets))
        win.preset_combo.setCurrentIndex(win.preset_combo.count() - 1)
        wanted = win.preset_combo.currentData()
        self.assertTrue(win.choose())
        self.assertEqual((field.tool().name, field.tool().geometry.diameter), (other.name, other.geometry.diameter))
        self.assertTrue(field.user_chose)
        # même préréglage, retrouvé dans l'outil du projet (ici sous d'autres identifiants : par son nom)
        self.assertEqual(len(got), 1)
        self.assertEqual(field.tool().preset(got[0]).name, other.preset(wanted).name)
        # bibliothèque seule : pas de « Choisir »
        win.bind(None)
        self.assertFalse(win.choose_button.isVisibleTo(win))
        self.assertFalse(win.choose())
        win.deleteLater()

    def test_unsuited_tool_cannot_be_chosen(self):
        from cam2027.gui.panels import ToolLibraryWindow

        field = self._field()
        win = ToolLibraryWindow(None)
        win.bind(field)
        win.panel.only_fitting.setChecked(False)
        bad = next(t for t in self.user.tools.values() if not field.fits(t))
        self.assertTrue(win.focus_tool(bad.id))
        self.assertFalse(win.choose_button.isEnabled())
        self.assertTrue(win.message.text())
        win.deleteLater()

    def test_field_gone_unbinds(self):
        from cam2027.gui.panels import ToolLibraryWindow
        from cam2027.gui.qt import QtCore, QtWidgets

        field = self._field()
        win = ToolLibraryWindow(None)
        win.bind(field)
        field.deleteLater()
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
        QtWidgets.QApplication.processEvents()
        self.assertFalse(win.is_picking())
        self.assertFalse(win.choose_button.isVisibleTo(win))
        win.deleteLater()

    def test_place_is_kept(self):
        from cam2027.gui.panels import ToolLibraryWindow

        from cam2027.gui.qt import QtWidgets

        win = ToolLibraryWindow(None)
        win.show()
        win.resize(912, 534)
        win.move(77, 66)
        QtWidgets.QApplication.processEvents()
        size = win.size()
        win.hide()  # la place est enregistrée en fermant
        win.deleteLater()
        again = ToolLibraryWindow(None)
        again.show()
        QtWidgets.QApplication.processEvents()
        self.assertEqual(again.size(), size)
        self.assertNotEqual(size.width(), 0)
        again.hide()
        again.deleteLater()


if __name__ == "__main__":
    unittest.main()
