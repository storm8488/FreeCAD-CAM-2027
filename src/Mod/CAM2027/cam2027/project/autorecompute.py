# SPDX-License-Identifier: LGPL-2.1-or-later
"""Debounced rotary refresh on the document thread, using the existing compute workers.

Installed by the Fraiz GUI only. Console callers keep explicit control of compute().
FreeCAD objects must never be written from a Python worker thread: rotary.generate
already dispatches expensive height queries to parallel_rotary's child processes.
"""

from contextlib import nullcontext

import FreeCAD
import Path

from ..i18n import tr, UserError
from . import docobjects, operations, rotary, undo

_observer = None


def enabled():
    return FreeCAD.ParamGet("User parameter:BaseApp/Preferences/CAM2027").GetBool("AutoRecomputeRotary", True)


def set_enabled(value):
    FreeCAD.ParamGet("User parameter:BaseApp/Preferences/CAM2027").SetBool("AutoRecomputeRotary", bool(value))
    if _observer is not None:
        for doc in FreeCAD.listDocuments().values():
            _observer.slotRecomputedDocument(doc)


class Observer:
    def __init__(self):
        from ..gui.qt import QtCore

        self.pending = {}
        self.failed = {}
        self.running = False
        self.timer = QtCore.QTimer()
        self.timer.setSingleShot(True)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.drain)

    def slotRecomputedDocument(self, doc):
        # [FZ10] pas pendant l'ouverture : les formes relues programmaient un recalcul que la barre de progression
        # exécutait en pleine lecture, contrôleur d'outil recalculé avant que sa fraise ait son ``obj`` (C060-C062)
        if not self.running and not doc.Restoring and enabled() and docobjects.find_info(doc) is not None:
            self.pending[doc.Name] = doc
            self.timer.start()

    def slotChangedObject(self, obj, prop):
        # A shape or placement may be assigned without an explicit doc.recompute().
        # Wait until the editing command/transaction is finished before reading it.
        if prop in ("Shape", "Mesh", "Placement"):
            self.slotRecomputedDocument(obj.Document)

    def slotDeletedDocument(self, doc):
        self.pending.pop(doc.Name, None)
        self.failed.pop(doc.Name, None)

    def slotUndoDocument(self, doc):
        self.failed.pop(doc.Name, None)
        self.slotRecomputedDocument(doc)

    slotRedoDocument = slotUndoDocument

    def drain(self):
        if self.running:
            return
        from ..gui.qt import QtWidgets

        # [S5] minuterie livrée pendant un rendu de main d'un calcul (attente des processus) : jamais de calcul
        # imbriqué, repasse après lui
        if operations.GuiTicker._depth or operations.computing() or undo._open or \
                QtWidgets.QApplication.activeModalWidget():
            self.timer.start()
            return
        pending, self.pending = self.pending, {}
        if not enabled():
            return
        from .project import Project

        for name, doc in pending.items():
            if FreeCAD.listDocuments().get(name) is doc:
                if doc.HasPendingTransaction:
                    self.pending[name] = doc
                    self.timer.start()
                    continue
                try:
                    self.refresh(Project.from_document(doc))
                except Exception as exc:
                    FreeCAD.Console.PrintWarning("Fraiz: %s\n" % exc)

    def refresh(self, project):
        if self.running:
            raise UserError("Rotary recalculation is in progress. Wait before exporting.")
        if not enabled() or not project.has_job:
            return
        self.pending.pop(project.doc.Name, None)
        self.running = True
        try:
            project.doc.recompute()
            failed = self.failed.setdefault(project.doc.Name, {})
            # Preserve job order: roughing must be refreshed before its finishing pass.
            candidates = []
            for op in project.wrapped_operations():
                rec = project.registry.get(op.Name, {})
                if rotary.is_stale4(project, rec):
                    fingerprint = rotary._fingerprint4(project, rec)
                    if failed.get(op.Name) is HELD:  # arrêtée ou en échec : retenue jusqu'au prochain changement
                        failed[op.Name] = fingerprint
                    elif failed.get(op.Name) != fingerprint:
                        candidates.append((op, fingerprint))
                else:
                    failed.pop(op.Name, None)
            if not candidates:
                return
            if FreeCAD.GuiUp:
                from ..gui.commands import busy

                context = busy(tr("Recalculating rotary toolpaths after a model change..."), stoppable=project)
            else:
                context = nullcontext()
            # A stop applies to the whole batch, including operations not started yet.
            failed.update((op.Name, fingerprint) for op, fingerprint in candidates)
            with context:
                for op, fingerprint in candidates:
                    try:
                        project._generate_wrap(op)
                    except operations.ComputationStopped as exc:
                        project._wrap_failed(op, exc)
                        op.Path = Path.Path()
                        raise
                    except Exception as exc:
                        project._wrap_failed(op, exc)
                        op.Path = Path.Path()
                    else:
                        failed.pop(op.Name, None)
            # [S5] relief modifié PENDANT ce recalcul (ignoré par ``running``) : l'empreinte prise avant le calcul
            # laisse l'opération périmée, refaite au passage suivant
            if any(rotary.is_stale4(project, project.registry.get(op.Name, {})) for op, _f in candidates
                   if op.Name not in failed):
                self.pending[project.doc.Name] = project.doc
                self.timer.start()
        finally:
            self.running = False
            if FreeCAD.GuiUp:
                from ..gui.panels import refresh_project_panel

                refresh_project_panel()


#: opération retenue par ``hold`` dont l'empreinte n'est pas encore calculée
HELD = object()


def hold(project, ops=None):
    """Calcul arrêté par l'utilisateur ou en échec (processus de calcul tué) : les opérations rotatives périmées
    (``ops``, sinon toutes) ne sont pas relancées seules 250 ms plus tard (avant : « Arrêter le calcul » sur la
    carpe, le recalcul automatique relançait aussitôt les 8 processus, nuit 6) ; elles le seront au prochain
    changement du modèle, ou par l'utilisateur."""
    if _observer is None or project is None:
        return
    _observer.pending.pop(project.doc.Name, None)
    failed = _observer.failed.setdefault(project.doc.Name, {})
    for op in project.wrapped_operations() if ops is None else ops:
        # empreinte calculée au prochain passage (``refresh`` la calcule de toute façon) : sur la carpe, celle du
        # maillage (1,15 M triangles) figeait Fraiz 8 s juste après « Arrêter le calcul »
        failed[op.Name] = HELD


def flush(project):
    """Export barrier: finish a queued model edit before building the G-code or its preview."""
    if _observer is not None:
        _observer.refresh(project)


def install():
    global _observer
    if _observer is None:
        _observer = Observer()
        FreeCAD.addDocumentObserver(_observer)
    return _observer


def uninstall():
    global _observer
    if _observer is not None:
        _observer.timer.stop()
        FreeCAD.removeDocumentObserver(_observer)
        _observer = None
