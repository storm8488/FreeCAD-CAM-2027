# SPDX-License-Identifier: LGPL-2.1-or-later
"""[Z2] Astra C152 : pendant un calcul 4 axes lancé par « Appliquer » d'une page (fenêtre de l'opération rotative),
cliquer de nouveau « Appliquer » ne donnait aucune explication (fenêtre de progression inchangée).

- pendant le travail de la page, son bouton principal est désactivé et dit « Calcul des parcours... » (un clic
  bloqué par la fenêtre de progression modale ne laissait rien voir) ; il revient après ;
- un « Appliquer » livré pendant un rendu de main d'un calcul (attente des processus) est refusé avant de toucher
  au dialogue ou au projet, avec le message clair de S5 (fenêtre non modale + barre d'état), comme le navigateur."""
import unittest
import unittest.mock

from tests.test_jour5_d4 import _app


@unittest.skipIf(_app() is None, "no offscreen Qt application in FreeCADCmd")
class TestApplyDuringComputation(unittest.TestCase):
    def _page(self, work):
        from cam2027.gui import dialogpage
        from cam2027.gui.qt import QtWidgets

        dlg = QtWidgets.QDialog(None)
        dlg.setWindowTitle("Z2 page")
        lay = QtWidgets.QVBoxLayout(dlg)
        dlg.accepted_count = 0

        def ok():
            dlg.accepted_count += 1
            dlg.accept()

        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(ok)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        return dialogpage.DialogPage(dlg, work)

    def test_primary_button_says_computing_during_work(self):
        from cam2027.i18n import tr

        seen = []
        page = None

        def work(_dlg):
            b = page.primary_button
            seen.append((b.text(), b.isEnabled()))
            return "done"

        page = self._page(work)
        before = page.primary_button.text()
        page.accept()
        self.assertEqual(seen, [(tr("Computing the toolpaths..."), False)])
        self.assertEqual(page.primary_button.text(), before)
        self.assertTrue(page.primary_button.isEnabled())

    def test_apply_refused_with_clear_message_while_computation_pumped(self):
        from cam2027.gui import dialogpage
        from cam2027.i18n import tr
        from cam2027.project import operations as opsmod

        done = []
        page = self._page(lambda d: done.append(1))
        shown = []
        with unittest.mock.patch.object(opsmod, "pumped_computation", lambda *_a: True), \
                unittest.mock.patch.object(dialogpage, "_show_refusal", lambda text: shown.append(text)):
            page.accept()
        self.assertEqual(done, [])
        self.assertEqual(page.dialog.accepted_count, 0)  # dialogue non validé : rien de touché
        self.assertFalse(page.is_done())
        self.assertEqual(shown, [tr(opsmod.NESTED_COMPUTATION)])
        page.accept()  # calcul fini : l'application passe
        self.assertEqual(done, [1])

    def test_refusal_box_is_non_modal(self):
        from cam2027.gui import dialogpage
        from cam2027.gui.qt import QtCore

        dialogpage._show_refusal("calcul en cours")
        box = dialogpage._REFUSAL[0]
        self.assertEqual(box.windowModality(), QtCore.Qt.NonModal)
        self.assertEqual(box.text(), "calcul en cours")
        box.close()


if __name__ == "__main__":
    unittest.main()
