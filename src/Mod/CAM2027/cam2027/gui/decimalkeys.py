# SPDX-License-Identifier: LGPL-2.1-or-later
"""Point ou virgule au clavier dans les cases de nombre.

En français, un QDoubleSpinBox n'accepte que la virgule : « 24.5 » tapé au clavier donnait 245. Un filtre
d'événements unique sur la QApplication remplace, dans les cases de nombre seulement (QAbstractSpinBox, dates
exclues), la touche « . » ou « , » (pavé numérique compris) par le séparateur décimal de la case. Les champs
texte (noms, chemins, arguments du post) ne sont pas touchés.
"""

from .qt import QtCore, QtGui, QtWidgets

_filter = None


def _spin_box(obj):
    """La case de nombre visée par la touche (la case ou son champ intérieur), sinon None."""
    for w in (obj, obj.parent() if isinstance(obj, QtWidgets.QLineEdit) else None):
        if isinstance(w, QtWidgets.QAbstractSpinBox) and not isinstance(w, QtWidgets.QDateTimeEdit):
            return w
    return None


class DecimalKeyFilter(QtCore.QObject):
    def eventFilter(self, obj, event):
        if event.type() != QtCore.QEvent.KeyPress or event.text() not in (".", ","):
            return False
        if not isinstance(obj, QtWidgets.QWidget):
            return False
        spin = _spin_box(obj)
        if spin is None:
            return False
        point = spin.locale().decimalPoint()
        if event.text() == point:
            return False
        key = QtCore.Qt.Key_Comma if point == "," else QtCore.Qt.Key_Period
        QtWidgets.QApplication.sendEvent(obj, QtGui.QKeyEvent(event.type(), key, event.modifiers(), point,
                                                              event.isAutoRepeat(), event.count()))
        return True


def install(app=None):
    """Installe le filtre une fois (appels suivants sans effet)."""
    global _filter
    app = app or QtWidgets.QApplication.instance()
    if _filter is not None or app is None:
        return _filter
    _filter = DecimalKeyFilter(app)
    app.installEventFilter(_filter)
    return _filter
