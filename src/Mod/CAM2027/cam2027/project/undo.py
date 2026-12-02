# SPDX-License-Identifier: LGPL-2.1-or-later
"""Annulation (Ctrl+Z) des actions CAM2027.

FreeCAD n'enregistre une modification du document que dans une transaction ouverte : sans elle, « Annuler »
reste grisé. Chaque action (ajout d'une opération, brut, suppression, réordonnancement...) est donc une
transaction, une étape d'annulation.

Piège de FreeCAD : la forme d'un ToolBit est copiée depuis un document temporaire, fermé aussitôt
(``Path.Tool.shape.doc.ShapeDocFromBytes``). Une copie depuis un autre document puis la fermeture de ce
document, pendant la transaction, font que les objets créés ensuite ne sont plus enregistrés : l'opération et
son ToolController restaient après « Annuler » (mesuré dans l'interface, pas en console). Pendant une
transaction, la fermeture des autres documents attend donc la fin de la transaction. Ces documents ouverts
cachés le sont aussi en « temporaire » : sinon ils restaient listés dans l'arbre jusqu'à la fin de l'action, calcul
compris (« tmp8vad_j02 » pendant une ébauche 4 axes de plusieurs minutes, nuit 6).
"""

import contextlib

import FreeCAD

_open = []  # transaction CAM2027 en cours (une seule : une action imbriquée en fait partie)


@contextlib.contextmanager
def transaction(doc, name):
    """Les modifications de ``doc`` faites dans le bloc forment une étape d'annulation nommée ``name``."""
    if doc is None or _open:
        yield
        return
    doc_name = doc.Name
    real_close = FreeCAD.closeDocument
    real_open = FreeCAD.openDocument
    deferred = []
    unit_system = getattr(doc, "UnitSystem", None)

    def open_temporary(*args, **kw):
        if kw.get("hidden") and "temporary" not in kw:
            kw["temporary"] = True  # document de travail (forme d'une fraise) : hors de l'arbre
        try:
            return real_open(*args, **kw)
        finally:
            keep_units(doc, unit_system)

    def close_later(other):
        if other == doc_name:
            return real_close(other)
        deferred.append(other)
        keep_units(doc, unit_system)
        return None

    _open.append(doc_name)
    FreeCAD.closeDocument = close_later
    FreeCAD.openDocument = open_temporary
    doc.openTransaction(name)
    try:
        yield
    finally:
        FreeCAD.closeDocument = real_close
        FreeCAD.openDocument = real_open
        _open.pop()
        try:
            if doc_name in FreeCAD.listDocuments():
                doc.commitTransaction()
        finally:
            for other in deferred:
                if other in FreeCAD.listDocuments():
                    real_close(other)
            if doc_name in FreeCAD.listDocuments():
                keep_units(doc, unit_system)


def keep_units(doc, unit_system=None):
    """[G2] Système d'unités ``unit_system`` (relevé au début de la transaction) rendu au projet ``doc`` et à
    l'application (Astra C055). Un document de travail ouvert caché pendant une transaction (forme
    ``taperedballnose.fcstd`` de FreeCAD, enregistrée en « Imperial decimal ») devenait actif : FreeCAD avec interface
    appliquait ses unités partout et les écrivait dans le projet (relevé : 10 mm affichés « 0,39 in », projet passé
    en « Imperial »), sans les rendre au retour sur le projet (fermeture différée) : cotes en pouces pendant et après
    une ébauche 4 axes à la fraise boule conique."""
    try:
        if unit_system is not None and doc.UnitSystem != unit_system:
            doc.UnitSystem = unit_system
        units = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Units")
        if units.GetBool("IgnoreProjectSchema", False):
            target = units.GetInt("UserSchema", 0)
        else:
            target = doc.getEnumerationsOfProperty("UnitSystem").index(doc.UnitSystem)
        if FreeCAD.Units.getSchema() != target:
            FreeCAD.Units.setSchema(target)
    except Exception:  # document fermé entre-temps, propriété absente : rien à rendre
        pass
