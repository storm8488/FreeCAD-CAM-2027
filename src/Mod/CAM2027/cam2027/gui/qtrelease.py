# SPDX-License-Identifier: LGPL-2.1-or-later
"""Libération des enveloppeurs PySide d'une page de tâches FreeCAD fermée.

À la fermeture d'une page d'opération, FreeCAD détruit ses widgets côté C++ ; les objets Python de la page
(panneau, pages, éditeur du contrôleur d'outil) forment des cycles qui ne sont ramassés que plus tard, et avec
eux les enveloppeurs PySide des widgets (formulaires chargés par ``loadUi`` : un enveloppeur par enfant nommé,
créé par FreeCAD). De temps en temps (machine chargée) l'un d'eux restait enregistré après la destruction de son
widget : la page suivante, qui réutilisait la même adresse mémoire, recevait l'ancien enveloppeur
(``form.tc_layout`` ou ``self.controller.tcNumber`` vus comme ``QDialogButtonBox``, une liste déroulante comme
``QFrame``) : exception à l'ouverture de la page (scénario ``b3-reopen``), parfois violation d'accès.
Les enveloppeurs tenus par la page sont donc invalidés dès sa fermeture, avant toute réutilisation d'adresse.
"""

import gc

try:
    import shiboken6 as shiboken
except ImportError:  # pragma: no cover - FreeCAD 1.0
    try:
        import shiboken2 as shiboken
    except ImportError:
        shiboken = None

from .qt import QtCore, QtWidgets

#: modules dont les objets Python sont parcourus (pages FreeCAD et pages propres à CAM2027)
MODULES = ("Path", "cam2027")
DEPTH = 6


def widgets(top_level=False):
    """[N4] ``QApplication.allWidgets()`` (ou ``topLevelWidgets()``), ramasse-miettes suspendu le temps de la
    conversion : PySide reçoit la liste des pointeurs puis crée un enveloppeur par widget ; ces allocations peuvent
    lancer le ramasse-miettes, qui peut détruire côté C++ un widget appartenant à Python (sans parent, dans un cycle
    devenu inaccessible) dont le pointeur est encore dans la liste : l'enveloppeur suivant était créé sur de la
    mémoire libérée (tas corrompu, plantage T4-6 dans ``held_wrappers`` et la sonde de B3)."""
    enabled = gc.isenabled()
    gc.disable()
    try:
        app = QtWidgets.QApplication
        return list(app.topLevelWidgets() if top_level else app.allWidgets())
    finally:
        if enabled:
            gc.enable()


def held_wrappers(root, depth=DEPTH):
    """Enveloppeurs Qt de la page ``root`` : widgets atteints par les attributs des objets des pages (listes,
    tuples, dictionnaires compris), et ce que portent leurs attributs (enfants nommés des formulaires, mises en
    page comprises). Un widget encore vivant et visible (fenêtre principale, vue 3D) n'appartient pas à la page
    fermée : ni pris ni parcouru ; un objet Qt autre qu'un widget n'est pris que porté par un widget pris."""
    live = set()
    for w in widgets():
        live.add(shiboken.getCppPointer(w)[0])
    seen, found, todo = set(), [], [(root, 0, False)]
    while todo:
        o, d, in_form = todo.pop()
        if id(o) in seen:
            continue
        seen.add(id(o))
        is_qt = isinstance(o, QtCore.QObject)
        if is_qt:
            if not shiboken.isValid(o):
                continue
            if isinstance(o, QtWidgets.QWidget):
                if shiboken.getCppPointer(o)[0] in live and o.isVisible():
                    continue
            elif not in_form:
                continue
            found.append(o)
        if d >= depth:
            continue
        if isinstance(o, (list, tuple)):
            items = o
        elif isinstance(o, dict):
            items = o.values()
        elif is_qt or type(o).__module__.startswith(MODULES):
            items = getattr(o, "__dict__", {}).values()
        else:
            continue
        for v in items:
            if isinstance(v, (QtCore.QObject, list, tuple, dict)) or type(v).__module__.startswith(MODULES):
                todo.append((v, d + 1, in_form or is_qt))
    return found


def release_task_panel(panel):
    """Après la fermeture de la page ``panel`` : dialogue orphelin de l'éditeur du contrôleur d'outil détruit
    (FreeCAD charge un dialogue entier pour n'en garder que le cadre central : un dialogue sans parent restait en
    mémoire à chaque ouverture de page), puis tous les enveloppeurs tenus invalidés. Retourne leur nombre."""
    if shiboken is None:
        return 0
    wrappers = held_wrappers(panel)
    tops = set(shiboken.getCppPointer(w)[0] for w in widgets(top_level=True))
    for page in getattr(panel, "featurePages", None) or []:
        form = getattr(getattr(page, "tcEditor", None), "form", None)
        if (isinstance(form, QtWidgets.QDialog) and shiboken.isValid(form) and shiboken.getCppPointer(form)[0] in tops
                and not form.isVisible()):
            try:
                shiboken.delete(form)
            except Exception:
                pass
    n = 0
    for w in wrappers:
        if shiboken.isValid(w):
            shiboken.invalidate(w)
            n += 1
    return n
