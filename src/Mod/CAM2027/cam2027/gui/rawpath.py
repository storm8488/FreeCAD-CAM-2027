# SPDX-License-Identifier: LGPL-2.1-or-later
"""[G2] Parcours brut d'une opération enroulée (4 axes) gardé masqué à la réouverture (Astra C062).

L'opération enroulée (``CAM2027Wrap``) est masquée à sa création : la vue des parcours de FreeCAD ignore A, l'aperçu
« (aperçu) » la remplace. À la réouverture d'un projet enregistré ainsi, FreeCAD repassait son fournisseur de vue à
visible pendant la lecture (``Document.Restoring``, aucun code Python dans la pile, relevé avec interface) : des
dizaines de silhouettes orange/rouges autour du brut. Un changement de visibilité fait par l'utilisateur (hors
lecture) n'est pas touché."""

import FreeCAD

_pending = set()  # (document, opération) rendues visibles pendant la lecture


def _is_wrap(obj):
    from ..project import wrap

    # l'opération seule (contrôleur d'outil) : son aperçu « CAM2027Wrap…_Preview » doit rester affiché
    return wrap.is_wrap_op(obj) and hasattr(obj, "ToolController")


class RawPathGuard(object):
    """Observateur des fournisseurs de vue (``FreeCADGui.addDocumentObserver``)."""

    def slotChangedObject(self, vo, prop):
        # [W1] un observateur ne doit jamais lever (C138 « Unknown exception while reading attribute 'Object' ») :
        # fournisseur de vue d'un objet supprimé ou document en fermeture, lecture d'attribut qui ne lève pas
        # AttributeError (getattr(..., défaut) ne l'attrape pas)
        try:
            self._changed(vo, prop)
        except Exception:
            return

    def _changed(self, vo, prop):
        if prop != "Visibility":
            return
        obj = getattr(vo, "Object", None)
        doc = getattr(obj, "Document", None)
        if doc is None or not getattr(doc, "Restoring", False) or not vo.Visibility or not _is_wrap(obj):
            return
        first = not _pending
        _pending.add((doc.Name, obj.Name))
        if first and FreeCAD.GuiUp:
            from .qt import QtCore

            QtCore.QTimer.singleShot(0, hide_pending)


def _gui_document(doc):
    if not FreeCAD.GuiUp:
        return None
    import FreeCADGui

    return FreeCADGui.getDocument(doc.Name)


def hide_pending(documents=None, retry=True):
    """Remasque les parcours bruts rendus visibles pendant la lecture, une fois la lecture finie (la barre de
    progression de l'ouverture traite les événements : on peut être appelé en pleine lecture)."""
    documents = FreeCAD.listDocuments() if documents is None else documents
    for key in list(_pending):
        doc = documents.get(key[0])
        if doc is None:
            _pending.discard(key)
            continue
        if doc.Restoring:
            continue
        _pending.discard(key)
        obj = doc.getObject(key[1])
        vo = getattr(obj, "ViewObject", None)
        if vo is not None and vo.Visibility:
            # [H5] FreeCAD marque le document modifié pour tout changement de vue : un projet juste rouvert restait
            # « non enregistré » (Astra C095)
            gdoc = _gui_document(doc)
            modified = gdoc.Modified if gdoc is not None else None
            vo.Visibility = False
            if gdoc is not None:
                gdoc.Modified = modified
    if _pending and retry:
        from .qt import QtCore

        QtCore.QTimer.singleShot(50, hide_pending)


_guard = None


def install():
    global _guard
    if _guard is None and FreeCAD.GuiUp:
        import FreeCADGui

        _guard = RawPathGuard()
        FreeCADGui.addDocumentObserver(_guard)
