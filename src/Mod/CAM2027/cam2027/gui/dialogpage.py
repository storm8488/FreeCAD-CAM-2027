# SPDX-License-Identifier: LGPL-2.1-or-later
"""Dialogues secondaires (recto-verso, imbrication, incrustation, rotatif, motifs, relief, dessin, zones
interdites, perçages, palpage…) posés comme pages du panneau de tâche, sans les réécrire.

Le dialogue existant devient un simple widget dans le corps défilant de la page : ses champs, ses règles et sa
validation restent les siens. Ses boutons OK / Annuler sont masqués et remplacés par la barre de la page ;
« Appliquer » clique le OK masqué (donc la validation du dialogue, ``_check_and_accept`` compris) puis, si le
dialogue a accepté, lance ``work(dlg)`` dans une étape d'annulation. L'état « activé » du OK (champ manquant,
pas d'outil choisi…) est recopié sur le bouton principal.

Les formulaires sont repliés pour un panneau de 360 px : libellés longs au-dessus du champ, textes à la
ligne. Échap annule (question si des champs ont changé), Entrée applique.
"""

from .qt import QtCore, QtWidgets
from ..i18n import tr
from . import theme
from .inspector import Page


def fit_narrow(widget):
    """Formulaires repliés pour un panneau étroit : libellé au-dessus du champ quand la ligne est trop longue,
    libellés à la ligne, largeurs minimales imposées par les dialogues levées."""
    for form in widget.findChildren(QtWidgets.QFormLayout) + ([widget.layout()] if isinstance(widget.layout(), QtWidgets.QFormLayout) else []):
        form.setRowWrapPolicy(QtWidgets.QFormLayout.WrapLongRows)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.ExpandingFieldsGrow)
    for label in widget.findChildren(QtWidgets.QLabel):
        if len(label.text()) > 40:
            label.setWordWrap(True)
    for child in [widget] + widget.findChildren(QtWidgets.QWidget):
        if child.minimumWidth() > 320 and not isinstance(child, QtWidgets.QScrollBar):
            child.setMinimumWidth(0)
    for check in widget.findChildren(QtWidgets.QCheckBox):  # une case au libellé long ne force pas la largeur
        if len(check.text()) > 40:
            check.setSizePolicy(QtWidgets.QSizePolicy.Ignored, check.sizePolicy().verticalPolicy())
            check.setToolTip(check.toolTip() or check.text())
    for combo in widget.findChildren(QtWidgets.QComboBox):  # entrées longues : coupées dans le champ, entières dans la liste
        combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(min(combo.minimumContentsLength() or 18, 18))


def field_state(widget):
    """Valeurs des champs (pour « modifications non appliquées ») : spins, listes, cases, textes, tableaux."""
    out = []
    for w in widget.findChildren(QtWidgets.QWidget):
        if isinstance(w, QtWidgets.QAbstractSpinBox):
            out.append(w.text())
        elif isinstance(w, QtWidgets.QComboBox):
            out.append((w.currentIndex(), w.currentText()))
        elif isinstance(w, QtWidgets.QAbstractButton) and w.isCheckable():
            out.append(w.isChecked())
        elif isinstance(w, QtWidgets.QLineEdit) and not isinstance(w.parent(), (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox)):
            out.append(w.text())
        elif isinstance(w, (QtWidgets.QPlainTextEdit, QtWidgets.QTextEdit)):
            out.append(w.toPlainText())
        elif isinstance(w, QtWidgets.QTableWidget):
            out.append(w.rowCount())
        elif isinstance(w, QtWidgets.QListWidget):
            out.append(tuple(str(w.item(i).checkState()) for i in range(w.count())))
    return out


class DialogPage(Page):
    """Page qui porte un dialogue existant ; ``work(dlg)`` fait le travail après acceptation du dialogue."""

    def __init__(self, dlg, work, doc=None, primary=None):
        super(DialogPage, self).__init__(dlg.windowTitle())
        # feuille de style posée sur la page vide : le dialogue (déjà stylé) n'est restylé qu'une fois, à son
        # arrivée dans la page, au lieu d'une seconde passe sur tout le formulaire à la fin
        theme.apply(self)
        self.dialog = dlg
        dlg.windowTitleChanged.connect(self.setWindowTitle)  # le titre suit le dialogue (stratégie changée)
        self.work = work
        self.doc = doc
        self.value = None  # retour de ``work`` (scénarios : la page est traitée sur place, synchrone)
        self._applying = False
        dlg.setParent(None)
        dlg.setWindowFlags(QtCore.Qt.Widget)
        dlg.setSizeGripEnabled(False)
        body = self.scrolled_body()
        lay = QtWidgets.QVBoxLayout(body)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(dlg)
        lay.addStretch(1)
        self.ok_button = None
        for box in dlg.findChildren(QtWidgets.QDialogButtonBox):
            left = 0
            for b in box.buttons():
                role = box.buttonRole(b)
                if role == QtWidgets.QDialogButtonBox.AcceptRole and self.ok_button is None:
                    self.ok_button = b
                    b.hide()
                elif role == QtWidgets.QDialogButtonBox.RejectRole:
                    b.hide()
                else:
                    left += 1
            if not left:
                box.hide()
        fit_narrow(dlg)
        ok_text = self.ok_button.text().replace("&", "") if self.ok_button is not None else ""
        if not primary:
            primary = tr("Apply") if ok_text in ("", "OK", "Ok", tr("OK")) else ok_text
        self.add_buttons(primary, tr("Cancel"))
        if self.ok_button is not None:
            self.ok_button.installEventFilter(self)
            self.primary_button.setEnabled(self.ok_button.isEnabled())
        dlg.installEventFilter(self)
        dlg.finished.connect(self._dialog_finished)
        self._snapshot = field_state(dlg)

    def eventFilter(self, obj, event):
        if obj is self.ok_button and event.type() == QtCore.QEvent.EnabledChange:
            self.primary_button.setEnabled(obj.isEnabled())
        elif obj is self.dialog and event.type() == QtCore.QEvent.KeyPress:
            if self.handle_key(event):
                return True
        return False

    def showEvent(self, event):
        super(DialogPage, self).showEvent(event)
        if not self.dialog.isVisible() and not self.is_done():
            self.dialog.show()

    def has_unsaved_changes(self):
        if self.is_done():
            return False
        try:
            return field_state(self.dialog) != self._snapshot
        except RuntimeError:
            return False

    def _dialog_finished(self, code):
        # le dialogue s'est fermé lui-même (bouton propre, Échap capté plus bas) : la page suit
        if self._applying:
            return
        if code:
            self.accept()
        else:
            self.dialog.setResult(0)
            self.dialog.show()
            self.request_cancel()

    def apply(self):
        dlg = self.dialog
        if _refused_during_computation():  # [Z2] message clair, dialogue et projet non touchés (C152)
            return False
        self._applying = True
        try:
            dlg.setResult(0)
            if self.ok_button is not None:
                if not self.ok_button.isEnabled():
                    return False
                self.ok_button.click()
            else:
                dlg.accept()
            if dlg.result() != QtWidgets.QDialog.Accepted:
                dlg.show()  # validation refusée : message du dialogue, on reste
                return False
        finally:
            self._applying = False
        from ..project import undo
        import FreeCAD

        self._snapshot = field_state(dlg)
        # le OK a fermé (caché) le dialogue : remontré, sinon la page restait vide pendant le calcul (plusieurs
        # minutes pour une ébauche 4 axes, retour de l'utilisateur, nuit 6)
        dlg.show()
        # [Z2] pendant le calcul, le bouton le dit (un clic bloqué par la fenêtre de progression ne montrait rien, C152)
        button = self.primary_button
        text = button.text() if button is not None else None
        if button is not None:
            button.setEnabled(False)
            button.setText(tr("Computing the toolpaths..."))
        try:
            with undo.transaction(self.doc or FreeCAD.ActiveDocument, self.windowTitle()):
                self.value = self.work(dlg)
        finally:
            if button is not None:
                try:
                    button.setText(text)
                    button.setEnabled(self.ok_button is None or self.ok_button.isEnabled())
                except RuntimeError:  # page détruite pendant le travail
                    pass
        return True


#: [Z2] dernier message « calcul déjà en cours » (fenêtre non modale : gardée en vie ici)
_REFUSAL = []


def _show_refusal(text):
    """[Z2] Message clair dans une fenêtre NON modale (une fenêtre modale arrêterait le calcul en cours jusqu'à sa
    fermeture) et dans la barre d'état."""
    import FreeCAD

    parent = None
    if FreeCAD.GuiUp:
        try:
            import FreeCADGui

            parent = FreeCADGui.getMainWindow()
            parent.statusBar().showMessage(text, 8000)
        except Exception:  # noqa: BLE001 - jamais d'échec pour un indicateur
            parent = None
    box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Warning, "Fraiz", text, QtWidgets.QMessageBox.Ok, parent)
    box.setWindowModality(QtCore.Qt.NonModal)
    box.show()
    _REFUSAL[:] = [box]
    FreeCAD.Console.PrintWarning("Fraiz: %s\n" % text)


def _refused_during_computation():
    """[Z2] « Appliquer » livré pendant un rendu de main d'un calcul (attente des processus, Astra C152) : refusé
    avant de toucher au dialogue, message de S5 comme pour le navigateur. Vrai si refusé."""
    import sys

    from ..project import operations as opsmod

    if not opsmod.pumped_computation(sys._getframe(1)):
        return False
    _show_refusal(tr(opsmod.NESTED_COMPUTATION))
    return True


def run(dlg, work, doc=None, primary=None, space=None):
    """Pose ``dlg`` en page du panneau de tâche ; ``work(dlg)`` est lancé à l'application. Retourne la page
    (``page.value`` : résultat de ``work`` une fois appliquée) ou None si le panneau garde sa page courante."""
    from . import shell

    page = DialogPage(dlg, work, doc=doc, primary=primary)
    if space:
        shell.show_space(space)
    insp = shell.inspector()
    if insp is None:  # pas de coquille (console, essais) : page traitée seule
        page.accept()
        return page
    return insp.show_page(page)


def result(page):
    """Résultat de ``work`` si la page a été appliquée sur place (scénarios), sinon None."""
    return getattr(page, "value", None) if page is not None and page.result == 1 else None
