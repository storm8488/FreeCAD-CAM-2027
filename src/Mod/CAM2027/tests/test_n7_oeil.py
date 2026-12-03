# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 7, œil du navigateur (retour utilisateur, projet figurine 4 axes).

Cliquer l'œil d'« Ébauche 4 axes » (T1) ou de « Finition 4 axes » (T11) ne masquait rien : les parcours bleus
restaient affichés. L'œil basculait ``op.ViewObject.Visibility``, mais le parcours d'une opération 4 axes /
enroulée est dessiné par l'objet d'aperçu ``<op>_Preview`` (``Project._wrap_preview``) ; l'opération elle-même reste
masquée (la vue des parcours de FreeCAD ignore A). L'œil bascule maintenant l'aperçu, le parcours brut reste masqué.
"""

import os
import unittest
from unittest.mock import patch


class _View(object):
    def __init__(self, visible):
        self.Visibility = visible


class _Obj(object):
    def __init__(self, name, visible):
        self.Name = name
        self.ViewObject = _View(visible)


class _Doc(object):
    def __init__(self, *objs):
        self.objects = {o.Name: o for o in objs}

    def getObject(self, name):
        return self.objects.get(name)


class _Project(object):
    def __init__(self, doc):
        self.doc = doc


class _Nav(object):
    _updating = False


class TestEyeHides4AxisPreview(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from cam2027.gui.qt import QtWidgets

        self.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _row(self, op, shown):
        from cam2027.gui import navigator
        from cam2027.gui.qt import QtCore, QtWidgets

        item = QtWidgets.QTreeWidgetItem(["x", "", "", "", ""])
        item.setData(navigator.COL_NAME, QtCore.Qt.UserRole, op.Name)
        item.setData(navigator.COL_SHOW, QtCore.Qt.UserRole, shown)
        return item

    def _click(self, proj, item):
        from cam2027.gui import navigator, state

        with patch.object(state, "active_project", return_value=proj):
            navigator.Navigator.on_item_clicked(_Nav(), item, navigator.COL_SHOW)

    def test_eye_toggles_4axis_preview(self):
        from cam2027.gui import navigator
        from cam2027.gui.qt import QtCore

        for name in ("CAM2027Wrap", "CAM2027Wrap001"):  # ébauche T1, finition T11
            with self.subTest(op=name):
                op = _Obj(name, False)  # parcours brut masqué à la création (``rotary``)
                preview = _Obj(name + "_Preview", True)  # parcours bleu affiché
                proj = _Project(_Doc(op, preview))
                item = self._row(op, True)
                self._click(proj, item)
                self.assertFalse(preview.ViewObject.Visibility)  # parcours bleu masqué
                self.assertFalse(op.ViewObject.Visibility)  # parcours brut toujours masqué
                self.assertFalse(item.data(navigator.COL_SHOW, QtCore.Qt.UserRole))
                self.assertFalse(navigator._toolpath_shown(proj.doc, op))
                self._click(proj, item)
                self.assertTrue(preview.ViewObject.Visibility)  # réaffiché
                self.assertFalse(op.ViewObject.Visibility)
                self.assertTrue(item.data(navigator.COL_SHOW, QtCore.Qt.UserRole))
                self.assertTrue(navigator._toolpath_shown(proj.doc, op))  # œil de la liste ouvert : aperçu affiché

    def test_eye_toggles_plain_operation(self):
        from cam2027.gui import navigator

        op = _Obj("Pocket001", True)
        proj = _Project(_Doc(op))
        item = self._row(op, True)
        self._click(proj, item)
        self.assertFalse(op.ViewObject.Visibility)
        self._click(proj, item)
        self.assertTrue(op.ViewObject.Visibility)

    def test_click_follows_real_state_not_stale_icon(self):
        # le contrôle matière masque les aperçus sans rafraîchir la liste : l'œil restait ouvert, le 1er clic
        # « masquait » un parcours déjà masqué (rien ne changeait à l'écran)
        from cam2027.gui import navigator
        from cam2027.gui.qt import QtCore

        op = _Obj("CAM2027Wrap", False)
        preview = _Obj("CAM2027Wrap_Preview", False)
        proj = _Project(_Doc(op, preview))
        item = self._row(op, True)  # icône périmée : « affiché »
        self._click(proj, item)
        self.assertTrue(preview.ViewObject.Visibility)
        self.assertTrue(item.data(navigator.COL_SHOW, QtCore.Qt.UserRole))


if __name__ == "__main__":
    unittest.main()
