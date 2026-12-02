# SPDX-License-Identifier: LGPL-2.1-or-later
"""F3: the tool library window closes as soon as a tool is chosen (button or double click)."""

import unittest

from tests.test_aspire_c import _ProjectCase, _app


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestToolWindowClosesOnChoose(_ProjectCase):
    def _open(self):
        from cam2027.gui.panels import ToolLibraryWindow
        from cam2027.gui.toolpicker import ToolField

        field = ToolField(self.proj, "profile")
        field.set_kind("profile")
        field.on_chosen = lambda preset_id: (True, "ok")
        win = ToolLibraryWindow(None)
        self.addCleanup(win.deleteLater)
        win.bind(field)
        win.show()
        other = next(t for t in self.user.tools.values() if field.fits(t) and t.presets)
        self.assertTrue(win.focus_tool(other.id))
        self.assertTrue(win.isVisible())
        return win

    def test_choose_button_closes(self):
        win = self._open()
        win.choose_button.click()
        self.assertFalse(win.isVisible())

    def test_double_click_closes(self):
        win = self._open()
        win.panel.tool_activated.emit()
        self.assertFalse(win.isVisible())

    def test_refused_choice_keeps_window(self):
        win = self._open()
        win.field.choose = lambda *a: (False, "refused")
        win.choose_button.click()
        self.assertTrue(win.isVisible())

    def test_library_alone_stays(self):
        win = self._open()
        win.bind(None)
        self.assertFalse(win.choose())
        self.assertTrue(win.isVisible())
