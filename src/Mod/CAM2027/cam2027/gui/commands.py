# SPDX-License-Identifier: LGPL-2.1-or-later
"""Commandes de l'atelier (barre d'outils et menu)."""

import os

import FreeCAD
import FreeCADGui

from .qt import QtCore, QtGui, QtWidgets, exec_dialog
from ..i18n import tr, tr_msg
from .labels import import_message, preset_label
from .. import compat
from ..version import __version__, FREECAD_PINNED_TAG, SUPPORT_URL
from ..project.project import Project, ExportBlocked
from ..project.operations import STRATEGIES, DEFAULT_THREAD_TYPE, thread_names
from ..project.importers import SUPPORTED_EXTENSIONS
from ..project import export as exportmod
from ..project import jobsetup, undo
from ..project import operations as opsmod
from ..project.machine import MachineProfile
from . import state, panels, standalone, theme, welcome

_ICON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "Resources", "icons")


def _icon(name):
    return os.path.join(_ICON_DIR, name)


def _warn(text):
    QtWidgets.QMessageBox.warning(FreeCADGui.getMainWindow(), "Fraiz", text)


def _warn_failed(proj, exc):
    """« Échec de l'opération » ; brut rond trop petit pour le 4 axes : bouton qui l'agrandit au diamètre proposé
    (le recalcul reste à l'utilisateur). Retourne True si le brut a été agrandi [N6 K3, C106]."""
    text = tr("Operation failed: {error}", error=tr_msg(exc))
    d = jobsetup.stock_fix_diameter(exc)
    if d is None or proj is None or not proj.has_job:
        _warn(text)
        return False
    box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Warning, "Fraiz", text, QtWidgets.QMessageBox.Ok,
                                FreeCADGui.getMainWindow())
    enlarge = box.addButton(tr("Enlarge the stock to Ø{d} mm", d="%.1f" % d), QtWidgets.QMessageBox.AcceptRole)
    # [N6 M1] « Centrer au mieux » : la pièce sur le cercle minimal de ses sommets autour de l'axe A (seulement au clic)
    centre = box.addButton(tr("Centre at best on the A axis"), QtWidgets.QMessageBox.ActionRole)
    centre.setToolTip(tr("Move the part so that the smallest circle around its vertices is centred on the A axis"))
    exec_dialog(box)
    if box.clickedButton() is centre:
        return center_on_axis(proj)
    if box.clickedButton() is not enlarge:
        return False
    with undo.transaction(proj.doc, tr("Stock and fixture")):
        jobsetup.set_round_diameter(proj, d)
    return True


def center_on_axis(proj):
    """[N6 M1] « Centrer au mieux » (projet rotatif) : une étape d'annulation, puis le rayon obtenu et le brut qui
    tient. Retourne True si la pièce a bougé."""
    from ..project import modelplace

    try:
        with undo.transaction(proj.doc, tr("Centre at best on the A axis")):
            r = modelplace.center_on_axis(proj)
    except Exception as exc:
        _warn(tr_msg(exc))
        return False
    s = modelplace.round_stock(proj.job.Stock)["radius"]
    if r > s + 1e-6:
        _info(tr("Part centred at best on the A axis: radius {r} mm, still larger than the stock (radius {s} mm); a round stock of at least Ø{d} mm fits.", r="%.2f" % r, s="%.2f" % s, d="%.1f" % modelplace.fitting_diameter(r)))
    else:
        _info(tr("Part centred at best on the A axis: radius {r} mm, it fits in the stock (radius {s} mm). Compute the operations again.", r="%.2f" % r, s="%.2f" % s))
    return True


def _info(text):
    box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Information, "Fraiz", text,
                                QtWidgets.QMessageBox.Ok, FreeCADGui.getMainWindow())
    label = box.findChild(QtWidgets.QLabel, "qt_msgbox_label")
    if label is not None:
        label.setWordWrap(True)
    exec_dialog(box)


def warnings_box(texts, parent=None):
    """Fenêtre d'avertissement (icône de mise en garde, C086) des avertissements d'un calcul, en liste (``labels.warnings_html``), assez large pour
    qu'un avertissement tienne sur peu de lignes (C042). L'appelant l'affiche (``exec``)."""
    from .labels import warnings_html

    box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Warning, "Fraiz", "",
                                QtWidgets.QMessageBox.Ok, parent or FreeCADGui.getMainWindow())
    box.setTextFormat(QtCore.Qt.RichText)
    box.setText(warnings_html(texts))
    box.setStyleSheet("QLabel#qt_msgbox_label{min-width: 620px;}")
    return box


_PLAIN_INFO = _info


def _info_warnings(texts):
    """Avertissements d'un calcul : la fenêtre en liste (``warnings_box``) ; ``_info`` remplacé par un pilote
    (scénarios, matrice des stratégies) : il reçoit le même texte qu'avant, un avertissement par ligne."""
    if _info is not _PLAIN_INFO:
        _info("\n".join(texts))
        return
    exec_dialog(warnings_box(texts))


def _need_project():
    proj = state.active_project()
    if proj is None:
        _warn(tr("The active document is not a Fraiz project. Use 'New project' first."))
    return proj


class busy(object):
    """Curseur d'attente + fenêtre de progression avec « Arrêter le calcul » pendant une action longue (import,
    calcul...). L'interface garde la main toutes les 0,1 s (``opsmod.GuiTicker``) ; la fenêtre est modale :
    seuls son bouton et le rafraîchissement passent.

    « Arrêter » lève ``ComputationStopped`` dans le calcul, retenue à la sortie du bloc (``stopped`` vrai, le
    code qui suit le bloc ne doit pas utiliser un résultat incomplet). ``stoppable`` (projet) : l'adaptative de
    FreeCAD s'arrête aussi quand ``StopProcessing`` passe à vrai."""

    def __init__(self, message, stoppable=None):
        self.message = message
        self.project = stoppable
        self.dialog = None
        self.stopped = False
        self.ticker = None

    def __enter__(self):
        import sys

        # [S5] action livrée pendant un rendu de main d'un calcul (sans fenêtre modale : palpage, projection) :
        # refusée avant de toucher à ses processus (``stop_all`` les tuait)
        self.computation = opsmod.computation(sys._getframe(1))
        self.computation.__enter__()
        try:
            return self._enter()
        except BaseException:
            self.computation.__exit__()
            raise

    def _enter(self):
        if not opsmod.GuiTicker._depth:  # nouveau calcul : les processus d'un calcul précédent sont arrêtés
            from ..project import workers

            workers.stop_all()
            workers.full_speed()  # Fraiz en arrière-plan : jamais bridé par Windows pendant le calcul
            if self.project is not None:  # calcul du projet : copie de secours d'abord (``recovery``)
                from ..project import recovery

                try:
                    bar = FreeCADGui.getMainWindow().statusBar()
                    bar.showMessage(tr("Saving a recovery copy of the project..."))
                    bar.repaint()
                except Exception:
                    pass
                recovery.save_before_computation(self.project.doc)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            FreeCADGui.getMainWindow().statusBar().showMessage(self.message)
        except Exception:
            pass
        parent = QtWidgets.QApplication.activeModalWidget() or FreeCADGui.getMainWindow()
        self.dialog = QtWidgets.QProgressDialog(self.message, tr("Stop the computation"), 0, 0, parent)
        self.dialog.setWindowTitle("Fraiz")
        self.dialog.setMinimumWidth(520)  # titre et message d'étape entiers, barre dans la fenêtre (C071)
        self.dialog.setMinimumDuration(0)
        self.dialog.setWindowModality(QtCore.Qt.WindowModal)
        self.dialog.canceled.connect(self.stop)
        self.dialog.show()
        self.ticker = opsmod.GuiTicker()
        self.ticker.__enter__()  # avant de traiter les événements : un rafraîchissement en attente est différé
        # avancement réel (``project.progress``, lot F6 : pourcentage, temps restant) lu par une minuterie du fil
        # de l'interface pendant les rendus de main : jamais d'appel Qt depuis le calcul
        self.progress_timer = QtCore.QTimer()
        self.progress_timer.timeout.connect(self.show_progress)
        self.progress_timer.start(500)
        # étape nouvelle (maillage allégé, carte de la matière restante : longues, sans rendre la main) : texte
        # affiché tout de suite, repeint sans traiter les événements [N6 FZ8 C038]
        self.phase_seen = None
        try:
            from ..project import progress

            progress.add_listener(self.on_phase)
        except ImportError:
            pass
        QtWidgets.QApplication.processEvents()
        return self

    def show_progress(self):
        """Pourcentage et temps restant du calcul en cours dans la fenêtre de progression et la barre d'état."""
        try:
            from ..project import progress
        except ImportError:  # avancement pas encore disponible (lot F6)
            return
        state = progress.current()
        if not state or self.dialog is None:
            return
        text = progress.text(state)
        # barre déterminée quand le pourcentage est connu (``setValue`` du dialogue traiterait les événements : la
        # barre interne est réglée directement) ; étape sans unités (``busy``) : animation d'attente
        bar = self.dialog.findChild(QtWidgets.QProgressBar)
        if bar is not None:
            if state.get("busy"):
                bar.setRange(0, 0)
            else:
                bar.setRange(0, 100)
                bar.setValue(int(100.0 * state.get("shown", state.get("fraction", 0.0))))
        # texte seulement : ``setValue`` d'une fenêtre modale traite les événements (calcul relancé dedans)
        self.dialog.setLabelText("%s\n%s" % (self.message, text))
        try:
            FreeCADGui.getMainWindow().statusBar().showMessage("%s %s" % (self.message, text))
        except Exception:
            pass

    def on_phase(self, state):
        """Écouteur de l'avancement : à chaque nouvelle étape, texte de la fenêtre et de la barre d'état repeints
        (fil de l'interface seulement ; ``repaint`` ne traite aucun événement, pas de calcul relancé dedans)."""
        import threading

        key = (state or {}).get("phase"), (state or {}).get("busy")
        if not state or key == self.phase_seen or threading.current_thread() is not threading.main_thread():
            return
        self.phase_seen = key
        self.show_progress()
        try:
            self.dialog.repaint()
            FreeCADGui.getMainWindow().statusBar().repaint()
        except Exception:
            pass

    def stop(self):
        self.stopped = True
        opsmod.GuiTicker.stop()
        try:
            for op in self.project.operations() if self.project is not None else ():
                base = self.project.base_operation(op)
                if "StopProcessing" in base.PropertiesList:
                    base.StopProcessing = True
        except Exception:
            pass

    def __exit__(self, exc_type, *_exc):
        if getattr(self, "progress_timer", None) is not None:
            self.progress_timer.stop()
            try:
                from ..project import progress

                progress.remove_listener(self.on_phase)
            except ImportError:
                pass
        if self.ticker is not None:
            self.ticker.__exit__()
        if self.dialog is not None:
            self.dialog.canceled.disconnect(self.stop)
            self.dialog.close()
            self.dialog.deleteLater()
        QtWidgets.QApplication.restoreOverrideCursor()
        try:
            FreeCADGui.getMainWindow().statusBar().clearMessage()
        except Exception:
            pass
        self.computation.__exit__()
        stopped_here = exc_type is not None and issubclass(exc_type, opsmod.ComputationStopped)
        self.stopped = self.stopped or stopped_here
        if self.stopped:  # « Arrêter le calcul » : aucun processus de calcul ne lui survit
            from ..project import autorecompute, workers

            workers.stop_all()
            autorecompute.hold(self.project)  # ni relancé seul par le recalcul automatique
        if self.stopped and self.project is not None:
            opsmod.hold_stopped(self.project.doc)
        if self.stopped:
            _warn(tr("Computation stopped: the operations concerned have an incomplete toolpath (recompute them later).")
                  if self.project is not None else tr("Computation stopped."))
        return stopped_here


#: au-delà, le brut simulé affiché est simplifié (erreur 0,01 mm, ``sim.display_mesh``) : 700 000 triangles
#: alourdissaient la vue 3D
DISPLAY_MESH_MAX_FACETS = 100000


def _after_change():
    if FreeCAD.ActiveDocument:
        FreeCAD.ActiveDocument.recompute()
    panels.refresh_project_panel()


#: stratégie -> icône « Atelier »
STRATEGY_ICONS = {
    "profile": "contour", "contour2027": "contour", "pocket": "pocket", "pocket2d": "pocket", "offsetpocket": "pocket", "adaptive": "pocket", "drilling": "drill",
    "millface": "surface", "engrave": "engrave", "vcarve": "engrave", "chamfer": "engrave", "helix": "drill",
    "slot": "contour", "threadmill": "drill", "surface3d": "surface", "waterline": "surface", "rough3d": "pocket",
    "scallop": "surface",
}


def _undoable(activated):
    """Commande qui modifie le projet : une étape d'annulation (Ctrl+Z), nommée comme la commande."""
    def run(self, *args):
        with undo.transaction(FreeCAD.ActiveDocument, tr(self.text)):
            return activated(self, *args)
    return run


class _Base(object):
    icon = "CAM2027.svg"
    text = ""
    tooltip = ""

    accel = ""

    atelier = ""  # icône de la direction artistique « Atelier » (Resources/icons/atelier)

    def GetResources(self):
        pixmap = _icon(self.icon)
        if self.atelier:
            try:
                pixmap = theme.icon_path(self.atelier)
            except FileNotFoundError:
                pass
        res = {"Pixmap": pixmap, "MenuText": tr(self.text), "ToolTip": tr(self.tooltip)}
        if self.accel:
            res["Accel"] = self.accel
        return res

    def IsActive(self):
        return True


class NewProject(_Base):
    icon = "cam2027-new-project.svg"
    atelier = "cmd-new-project"
    accel = "Ctrl+Shift+N"
    text = "New project"
    tooltip = "Create a Fraiz project document with a frozen copy of the tool library"

    def Activated(self):
        name, ok = QtWidgets.QInputDialog.getText(FreeCADGui.getMainWindow(), tr("New project"), tr("Project name"),
                                                  text=tr("Project"))
        if not ok or not name.strip():
            return
        lib = state.library()
        proj = Project.create(name.strip(), lib)
        FreeCADGui.ActiveDocument = FreeCADGui.getDocument(proj.doc.Name)
        panels.ensure_project_panel()
        _after_change()
        from . import preparepages

        # le brut d'abord (Annuler : projet sans job, la pièce peut être importée avant le brut comme avant)
        preparepages.open_stock(proj, new_project=True)


class ImportModel(_Base):
    icon = "cam2027-import.svg"
    atelier = "cmd-import-model"
    accel = "Ctrl+Shift+I"
    text = "Import model / drawing"
    tooltip = "Import STEP, STL, OBJ, SVG or DXF into the project"

    @_undoable
    def Activated(self):
        from ..project import relief

        exts = SUPPORTED_EXTENSIONS + relief.IMAGE_EXTENSIONS
        filt = tr("Models and drawings") + " (" + " ".join("*" + e for e in exts) + ")"
        path, _f = QtWidgets.QFileDialog.getOpenFileName(FreeCADGui.getMainWindow(), tr("Import a file"), "", filt)
        if not path:
            return
        proj = state.active_project()
        if proj is None:  # pas encore de projet : il est créé au nom du fichier (un clic de moins)
            proj = Project.create(os.path.splitext(os.path.basename(path))[0], state.library())
            FreeCADGui.ActiveDocument = FreeCADGui.getDocument(proj.doc.Name)
            panels.ensure_project_panel()
        if os.path.splitext(path)[1].lower() in relief.IMAGE_EXTENSIONS:
            import_relief_dialog(proj, path)  # une image devient un relief 3D
            return
        from ..project import modelplace

        if modelplace.is_model_file(path) and proj.has_stock():
            from . import importpage

            importpage.open_import(proj, path)  # [B] brut d'abord : Transformer puis Position, dans le brut
            return
        try:
            with busy(tr("Importing {file}...", file=os.path.basename(path))) as b:
                res = proj.import_model(path)
        except Exception as exc:  # erreurs OCC / lecteurs
            _warn(tr("Import failed: {error}", error=tr_msg(exc)))
            return
        if b.stopped:
            panels.refresh_project_panel()  # pas de recalcul : il referait ce qui vient d'être arrêté
            return
        try:
            adopted = jobsetup.adopt_import(proj, res)  # brut créé d'abord : la pièce est posée dedans
        except Exception as exc:
            _warn(tr_msg(exc))
            adopted = []
        round_stock = res.kind == "vector" and not adopted and _round_stock(proj)
        # C097 : pièce déjà dans le job (plateau puis SVG) : dessin posé sur le dessus du brut s'il en était sorti
        placed = jobsetup.place_drawing(proj, res) if res.kind == "vector" and not adopted and not round_stock else None
        FreeCADGui.SendMsgToActiveView("ViewFit")
        _after_change()
        shown = [o.Label for o in res.objects if o.TypeId.startswith(("Part::", "Mesh::"))]  # pas les repères du STEP
        lines = [import_message(shown)]
        if res.kind == "vector" and not adopted:
            if round_stock:  # brut rond déjà posé : le dessin sert à une opération enroulée, pas de panneau
                lines.append(tr("2D drawing: the stock is round, use it as the unrolled drawing of a wrapped operation (Rotary machining or Wrapped engraving)."))  # noqa: E501
            elif placed is not None:
                lines += placed or [tr("2D drawing: on the top of the stock, ready for an engraving or a contour.")]
            else:
                lines.append(tr("2D drawing: next, Prepare > Stock and origin > Set..., then Stock shape: Sheet under the 2D drawing."))
        lines += [tr_msg(w) for w in res.warnings]
        if res.warnings or res.kind == "vector":
            _info("\n".join(lines))


def _round_stock(proj):
    """Le job du projet a un brut rond (barre sur l'axe A)."""
    from ..project import wrap

    try:
        return proj.has_job and wrap.radius_of_stock(proj.job) > 0
    except Exception:
        return False


def import_relief_dialog(proj, path=""):
    """Dialogue relief puis création ; retourne l'objet créé ou None."""
    from .reliefdlg import ReliefDialog

    from . import dialogpage

    def work(dlg):
        opts = dlg.options()
        try:
            res = proj.import_relief(opts.pop("path"), opts.pop("width"), opts.pop("relief_height"), **opts)
        except Exception as exc:
            _warn(tr("Import failed: {error}", error=tr_msg(exc)))
            return None
        if res.warnings:
            _info("\n".join(tr_msg(w) for w in res.warnings))
        FreeCADGui.SendMsgToActiveView("ViewFit")
        _after_change()
        return res.objects[0]

    return dialogpage.result(dialogpage.run(ReliefDialog(None, path), work, doc=proj.doc))


class ImportRelief(_Base):
    atelier = "cmd-import-relief"
    text = "Relief from image"
    tooltip = "Build a 3D relief from a grey-level image (PNG, JPG, BMP): light = high"

    @_undoable
    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        import_relief_dialog(proj)


class ToolLibrary(_Base):
    icon = "cam2027-tool-library.svg"
    atelier = "cmd-tool-library"
    accel = "Ctrl+Shift+T"
    text = "Tool library"
    tooltip = "Tools, holders, assemblies and cutting presets"

    def Activated(self):
        panels.show_tool_library()


#: au-delà, la fusion des corps d'un assemblage est trop lente (STEP de 37 000 faces : environ 1 min)
MERGE_MAX_FACES = 20000


class StockFixture(_Base):
    icon = "cam2027-stock.svg"
    atelier = "cmd-stock"
    accel = "Ctrl+Shift+B"
    text = "Stock and fixture"
    tooltip = "Create the job (if needed), define the stock and the work coordinate system"

    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        from . import preparepages

        preparepages.open_stock(proj)


class AddOperation(_Base):
    icon = "cam2027-add-operation.svg"
    atelier = "cmd-add-operation"
    accel = "Ctrl+Shift+O"
    text = "Add operation"
    tooltip = "Add a machining operation: family, strategy, tool and cutting preset, then the editor"

    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        if not proj.has_job:
            _warn(tr("Define the stock and fixture first (this creates the job)."))
            return
        if not proj.job.Model.Group:
            _warn(tr("Import the part or the drawing first: it is placed in the stock."))
            return
        # outils créés dans la bibliothèque depuis la création du projet : ajoutés à son instantané
        user = state.library()
        if any(user.ensure_usable(tid, tr("New preset")) for tid in list(user.tools)):
            try:
                user.save()
            except (ValueError, OSError):
                pass
        proj.merge_library(user)
        from . import addop

        addop.open_page(proj)


def _flat_project_with_job():
    """Document actif : projet Fraiz avec un brut, simple face ou recto-verso (C066). Lu sur l'objet d'information
    du document sans ouvrir le projet (``IsActive`` est appelé souvent)."""
    import types

    from ..project import docobjects

    doc = FreeCAD.ActiveDocument
    info = docobjects.find_info(doc) if doc is not None else None
    if info is None or getattr(info, "Job", None) is None:
        return False
    try:
        return not jobsetup.is_rotary(types.SimpleNamespace(info=info, has_job=True, job=info.Job))
    except Exception:
        return False


class _RotaryOnly(_Base):
    """Commande 4 axes : grisée dans un projet simple face ou recto-verso (C066), la raison dans l'infobulle."""

    def GetResources(self):
        res = super(_RotaryOnly, self).GetResources()
        res["ToolTip"] = res["ToolTip"] + "\n" + tr("Reserved for rotary projects (A axis): Prepare > Stock and origin > Set..., project type Rotary (A axis).")
        return res

    def IsActive(self):
        return not _flat_project_with_job()


class WrapEngrave(_RotaryOnly):
    atelier = "cmd-wrap-engrave"
    text = "Wrapped engraving (A axis)"
    tooltip = "Engrave an unrolled drawing around the round stock: X, Z and A move together (continuous 4th axis, G93)"

    @_undoable
    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        if not proj.has_job:
            _warn(tr("Define the stock and fixture first (this creates the job)."))
            return
        open_wrap_dialog(proj)


class RotaryMachining(_RotaryOnly):
    atelier = "cmd-rotary"
    text = "Rotary machining (A axis)"
    tooltip = "Wrapped contour or pocket of an unrolled drawing, rotary 3D finishing, or 4-axis roughing and finishing of the part (X, Y, Z and A move together): continuous 4th axis, G93"

    @_undoable
    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        if not proj.has_job:
            _warn(tr("Define the stock and fixture first (this creates the job)."))
            return
        open_wrap_dialog(proj, rotary=True)


class ProjectOnPart(_Base):
    atelier = "cmd-project-on-part"
    text = "Project on the part"
    tooltip = "Carry an engraving, contour or V-carving computed flat onto the 3D part surface, at the same depth below it"

    @_undoable
    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        if not proj.has_job:
            _warn(tr("Define the stock and fixture first (this creates the job)."))
            return
        from .projectiondlg import ProjectionDialog

        from . import dialogpage

        def work(dlg):
            try:
                dlg.apply()
                proj.compute()
            except Exception as exc:
                _warn(tr("Operation failed: {error}", error=tr_msg(exc)))
            _after_change()

        dialogpage.run(ProjectionDialog(proj, None), work, doc=proj.doc)


def open_wrap_dialog(proj, op=None, rotary=False, kind=None):
    """Création ou modification d'une gravure enroulée (``rotary`` : contour, poche ou finition 3D rotatifs) ;
    retourne l'opération ou None."""
    from .wrapdlg import WrapDialog
    from ..project import rotary as rotarymod

    selected = [s.Object for s in FreeCADGui.Selection.getSelectionEx() if s.Object.Document.Name == proj.doc.Name]
    op_kind = proj.registry.get(op.Name, {}).get("kind") if op is not None else None
    if rotary or op_kind in rotarymod.KINDS or op_kind in rotarymod.KINDS4:
        from .rotarydlg import RotaryDialog

        dlg = RotaryDialog(proj, None, selected=selected, op=op, kind=kind)
    else:
        dlg = WrapDialog(proj, None, selected=selected, op=op)
    from . import dialogpage

    def work(dlg):
        result = None
        try:
            with busy(tr("Computing the toolpaths..."), stoppable=proj) as b:
                result = dlg.apply()
                proj.compute()
        except Exception as exc:
            _warn(tr("Operation failed: {error}", error=tr_msg(exc)))
            _after_change()
            return None
        if b.stopped:
            panels.refresh_project_panel()  # pas de recalcul : il referait ce qui vient d'être arrêté
            return result
        if result is None:
            _after_change()
            return result
        rec = proj.registry.get(result.Name, {})
        if rec.get("warnings"):
            from ..project import wrap

            _info_warnings([wrap.warning_text(rec, w) for w in rec["warnings"]])  # en liste [C042]
        _after_change()
        return result

    return dialogpage.result(dialogpage.run(dlg, work, doc=proj.doc))


def _sheet_dialog(proj, dlg_cls, then=None, **kw):
    """Dialogue du flux 2D en page du panneau ; ``then(result)`` suit l'application réussie (messages, mâle de
    l'incrustation…). Retourne le résultat quand la page est traitée sur place (scénarios), sinon None."""
    from . import dialogpage, sheetdlgs

    def work(dlg):
        try:
            with busy(tr("Computing the toolpaths..."), stoppable=proj if proj.has_job else None) as b:
                result = dlg.apply()
                if proj.has_job:
                    proj.compute()
        except Exception as exc:
            _warn(tr("Operation failed: {error}", error=tr_msg(exc)))
            return None
        if b.stopped:
            panels.refresh_project_panel()  # pas de recalcul : il referait ce qui vient d'être arrêté
            return None
        _after_change()
        if then is not None and result:
            then(result)
        return result

    return dialogpage.result(dialogpage.run(getattr(sheetdlgs, dlg_cls)(proj, None, **kw), work, doc=proj.doc))


class FlatDepth(_Base):
    atelier = "cmd-flat-depth"
    text = "Flat depth clearing (V-carve)"
    tooltip = "Clear the wide areas of a limited-depth V-carve with a flat end mill, with V-bit outline and sharp corners"

    @_undoable
    def Activated(self):
        proj = _need_project()
        if proj is None or not proj.has_job:
            return
        sel = [s.Object for s in FreeCADGui.Selection.getSelectionEx() if s.Object.Document.Name == proj.doc.Name]
        _sheet_dialog(proj, "FlatDepthDialog", selected_op=sel[0] if sel else None)


class Inlay(_Base):
    atelier = "cmd-inlay"
    text = "V inlay (male / female)"
    tooltip = "Female V pocket in this project and mirrored male plug in a new project, with glue gap"

    @_undoable
    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        if not proj.has_job:
            _warn(tr("Define the stock and fixture first (this creates the job)."))
            return
        sel = [s.Object for s in FreeCADGui.Selection.getSelectionEx() if s.Object.Document.Name == proj.doc.Name]
        _sheet_dialog(proj, "InlayDialog", then=lambda res: self.finish(proj, res), selected=sel)

    @staticmethod
    def finish(proj, res):
        if res:
            male = res["male_project"]
            with busy(tr("Computing the toolpaths...")):
                male.compute()
                proj.compute()
            # la femelle reste le document de travail ; le mâle est ouvert à côté (onglet)
            FreeCAD.setActiveDocument(proj.doc.Name)
            FreeCADGui.ActiveDocument = FreeCADGui.getDocument(proj.doc.Name)
            _after_change()
            failed = [o.Label for p in (proj, male) for o in p.operations() if p.operation_state(o) == "failed"]
            lines = [tr("Male plug created in the new project {name}: save it, it is machined on another board.",
                        name=male.doc.Label),
                     tr("Glue gap at the bottom: {b} mm; gap between the boards: {s} mm.",
                        b="%.2f" % res["bottom_gap"], s="%.2f" % res["surface_gap"])] + [tr_msg(n) for n in res["notes"]]
            if failed:
                lines.append(tr("Operations without a valid toolpath: {names}", names=", ".join(failed)))
                _warn("\n".join(lines))
            else:
                _info("\n".join(lines))


class Nest(_Base):
    atelier = "cmd-nest"
    text = "Nest parts on a sheet"
    tooltip = "Place the 2D drawings on sheets of a given size (true shape or bounding rectangles, rotations, copies)"

    @_undoable
    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        if proj.has_job:
            _warn(tr("Nesting is done before Stock and fixture (the job is already created)."))
            return
        _sheet_dialog(proj, "NestDialog", then=self.finish)

    @staticmethod
    def finish(rep):
        if rep:
            lines = [tr("Placed: {n} part(s), sheet use {u} %.", n=len(rep["placed"]), u="%.0f" % (100 * rep["utilization"]))]
            if rep.get("sheets", 1) > 1:
                lines.append(tr("Sheets used: {n} (laid to the right of the first one).", n=rep["sheets"]))
            for group in rep.get("groups", []):  # [C4]
                lines.append(tr("Kept together: {parts}", parts=" + ".join(group)))
            if rep["unplaced"]:
                lines.append(tr("Not placed (no room): {parts}", parts=", ".join(rep["unplaced"])))
            lines.append(tr("Next: Prepare > Stock and origin > Set..., then Stock shape: Sheet under the 2D drawing (the sheet keeps the nesting size)."))
            _info("\n".join(lines))
            FreeCADGui.SendMsgToActiveView("ViewFit")


def helix_refusal(base, diameter):
    """Pourquoi l'hélice n'a rien donné sur la pièce entière (message traduit), ``None`` si ce n'est pas la taille
    des trous. FreeCAD n'y garde que les trous ronds verticaux plus larges que la fraise (``Drillable``) : disque
    WobbleRing, Ø6 → trous de 4,5 mm ; plateau STL → aucun trou rond (un maillage n'a pas de cylindres)."""
    import FreeCAD
    import Part
    import Path.Base.Drillable as Drillable

    sizes = []
    for obj, _subs in base or []:
        for _o, sub in Drillable.getDrillableTargets(obj, 0, vector=FreeCAD.Vector(0, 0, 1)):  # diamètre en position (26)
            face = obj.Shape.getElement(sub)
            if isinstance(face.Surface, Part.Cylinder):
                sizes.append(2.0 * face.Surface.Radius)
    if not sizes:
        return tr("The helix found no round vertical hole on the part (a mesh imported from STL has none): use a pocket or the adaptive clearing.")
    if max(sizes) <= diameter + 1e-6:
        return tr("The holes of the part are smaller than the {d} mm tool (largest: {fit} mm): choose a smaller tool.",
                  d="%g" % diameter, fit="%g" % round(max(sizes), 2))
    return None


def default_params(kind, tool, values):
    """Paramètres initiaux d'une opération dérivés du préréglage (passe axiale, recouvrement, etc.)."""
    params = {"StepDown": values["axial_engagement_mm"]}
    stepover = max(1, min(100, int(round(100.0 * (values["radial_engagement_mm"] or tool.geometry.diameter * 0.4)
                                         / tool.geometry.diameter))))
    if kind in ("pocket", "millface", "adaptive", "helix", "rough3d", "stockrough", "offsetpocket"):
        params["StepOver"] = stepover
    if kind in ("adaptive", "rough3d"):
        # liaisons de l'adaptative « en zone dégagée » remontées d'une passe : à 0 (défaut FreeCAD) elles se font
        # à la profondeur de coupe, et l'adaptative en voit parfois une à travers de la matière (G0 dans 3 mm de
        # matière sur le chauffage Vz330)
        params["LiftDistance"] = values["axial_engagement_mm"]
        # hélice d'entrée comme Fusion : 0,95 x le diamètre, réduite région par région quand elle ne tient pas
        # (parallel_adaptive) ; une hélice fixe trop grande laissait 36 alvéoles pleines sur le plateau
        params["HelixDiameterLimit"] = round(0.95 * tool.geometry.diameter, 3)
    if kind == "millface":
        params["ClearEdges"] = True
    if kind == "surface3d":
        params.update({"StepOver": stepover, "CutPattern": "ZigZag", "SampleInterval": 0.05})
        params.pop("StepDown", None)  # passe unique de finition par défaut
    if kind == "waterline":
        params.update({"LayerMode": "Multi-pass", "SampleInterval": 0.5})
    if kind == "scallop":
        params.pop("StepDown", None)  # finition : crête maximale, pas de passe axiale
    if kind == "chamfer":
        params["Width"] = 1.0
    if kind == "stockrough":
        params["StockToLeave"] = 0.5
    if kind == "flat3d":
        params = {"StepOver": stepover}  # une seule passe, à la hauteur de chaque plat
    if kind == "pencil":
        params = {}  # passes le long des angles : pas de passe axiale
    if kind in ("drilling", "threadmill"):
        params.pop("StepDown", None)  # pas de passe axiale (sinon « paramètres ignorés » sur l'opération neuve)
    if kind == "threadmill":
        names = thread_names(DEFAULT_THREAD_TYPE)
        params["ThreadType"] = DEFAULT_THREAD_TYPE
        params["ThreadName"] = "M6 x 1" if "M6 x 1" in names else names[0]
    return params


class TwoSided(_Base):
    atelier = "cmd-two-sided"
    text = "Two-sided machining"
    tooltip = "Machine the part on both sides: side B is the part turned over (flip about X or Y), with dowel pins or the same corner"

    @_undoable
    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        if not proj.has_job:
            _warn(tr("Define the stock and fixture first (this creates the job)."))
            return
        from . import twosided as tsgui

        from . import dialogpage

        def work(dlg):
            try:
                dlg.apply()
            except Exception as exc:
                _warn(tsgui.describe_error(exc))
                return
            _after_change()
            outcome = getattr(dlg, "outcome", "created")
            if outcome == "dowels":
                _info(tr("Dowel holes drilled from side A (they replace the previous ones)."))
            elif outcome == "unchanged":
                _info(tr("Two-sided machining unchanged."))
            else:
                _info(tr("Side B created. Switch between side A and side B in the Project panel."))

        dialogpage.run(tsgui.TwoSidedDialog(proj, None), work, doc=proj.doc)


class KeepOut(_Base):
    atelier = "cmd-keep-out"
    text = "Keep-out zones"
    tooltip = "Boxes the rapid moves go over (clamps, drawn zones); a cut entering a zone blocks the export"

    @_undoable
    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        if not proj.has_job:
            _warn(tr("Define the stock and fixture first (this creates the job)."))
            return
        from . import keepout as kogui

        from . import dialogpage
        from ..project import keepout

        def work(dlg):
            with busy(tr("Computing the toolpaths...")):
                dlg.apply()
                proj.compute()
            _after_change()
            errors = keepout.issues(proj)
            if errors:
                _warn("\n".join(tr_msg(m) for _lvl, m in errors))

        dialogpage.run(kogui.KeepOutDialog(proj, None), work, doc=proj.doc)


class BulkEdit(_Base):
    atelier = "cmd-bulk-edit"
    text = "Compare and edit operations"
    tooltip = "Table of the parameters shared by several operations: show the differences, change a value on all of them at once"

    @_undoable
    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        from ..project import bulkedit
        from . import bulkedit as bulkgui

        if len(bulkedit.editable_operations(proj) if proj.has_job else []) < 2:
            _warn(tr("At least two operations are needed to compare them."))
            return
        selected = [s.Object for s in FreeCADGui.Selection.getSelectionEx() if s.Object.Document.Name == proj.doc.Name]
        dlg = bulkgui.BulkEditDialog(proj, selected if len(selected) > 1 else None, FreeCADGui.getMainWindow())
        if exec_dialog(dlg) != QtWidgets.QDialog.Accepted:
            return
        try:
            changes = dlg.changes()
            ops = dlg.operations()
            ignored = {}
            with busy(tr("Computing the toolpaths...")):
                ignored = dlg.apply()
                proj.compute()
        except ValueError as exc:
            _warn(tr_msg(exc))
            return
        _after_change()
        if changes:
            lines = [tr("{n} parameter(s) written to {m} operation(s), toolpaths recomputed.", n=len(changes), m=len(ops))]
            for label, names in ignored.items():
                lines.append(tr("{op}: not changed: {names}", op=label, names=", ".join(names)))
            _info("\n".join(lines))


class Compute(_Base):
    icon = "cam2027-compute.svg"
    atelier = "cmd-compute"
    accel = "Ctrl+Shift+R"
    text = "Recompute toolpaths"
    tooltip = "Recompute every operation and refresh the summary"

    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        if not proj.has_job:
            _warn(tr("Define the stock and fixture first (this creates the job)."))
            return
        with busy(tr("Computing the toolpaths..."), stoppable=proj) as b:
            results = proj.compute()
        if b.stopped:
            panels.refresh_project_panel()  # pas de recalcul : il referait ce qui vient d'être arrêté
            return
        from ..project import twosided

        foreign = twosided.foreign_base_ops(proj) if twosided.is_two_sided(proj) else []
        skip = {top.Label for top, _side, _objs in foreign}
        bad = [r["name"] for r in results if (not r["valid"] or r["commands"] == 0) and r["name"] not in skip]
        lines = [tr_msg(twosided.foreign_message(*f)) for f in foreign]
        if bad:
            lines.append(tr("Operations without a valid toolpath: {names}", names=", ".join(bad)))
        if lines:
            _warn("\n".join(lines))
        _after_change()


class Export(_Base):
    icon = "cam2027-export.svg"
    atelier = "cmd-export"
    accel = "Ctrl+Shift+E"
    text = "Export G-code"
    tooltip = "Post-process, check and write the G-code and the setup sheet"

    def Activated(self):
        proj = _need_project()
        if proj is None or not proj.has_job:
            if proj is not None:
                _warn(tr("No job to export."))
            return
        from . import exportpage

        exportpage.open_page(proj)


def _format_summary(rows):
    """Récapitulatif en HTML : un tableau libellé / valeur / niveau (texte + couleur)."""
    import html

    cells = []
    for label, value, level, params in rows:
        if label.startswith("Operation: "):
            label = tr("Operation: {name}", name=label[len("Operation: "):])
        else:
            label = tr(label)
        cells.append("<tr><td style='padding:2px 12px 2px 0'>%s</td><td><b>%s</b></td>"
                     "<td style='padding-left:12px;color:%s'>[%s]</td></tr>" % (
                         html.escape(label), html.escape(tr(value, **params)), theme.status_color(level),
                         html.escape(tr(level).upper())))
    return "<html><body><table>%s</table><p>%s</p></body></html>" % (
        "".join(cells), html.escape(tr("Exporting writes a file only. Nothing is sent to the machine.")))


def _format_checks(analysis, issues):
    """Contrôles en HTML : niveau en texte ET en couleur sémantique du thème (jamais la couleur seule)."""
    import html

    lines = [html.escape(tr("Lines: {n}, units: {u}, axes: {a}", n=analysis["lines"], u=analysis["units"],
                            a=" ".join(analysis["axes"]))),
             html.escape(tr("Codes: {c}", c=" ".join(analysis["codes"])))]
    for axis, (lo, hi) in sorted(analysis["bbox"].items()):
        lines.append("%s: %.3f .. %.3f mm" % (axis, lo, hi) if axis in "XYZ" else "%s: %.3f .. %.3f" % (axis, lo, hi))
    lines.append("")
    if not issues:
        lines.append("<span style='color:%s'>%s</span>" % (
            theme.status_color("ok"), html.escape(tr("No issue found among the checks performed (see the documentation for what is checked)."))))
    for level, msg in issues:
        lines.append("<span style='color:%s'><b>[%s]</b> %s</span>" % (
            theme.status_color(level), html.escape(tr(level).upper()), html.escape(tr_msg(msg))))
    return "<html><body style='font-family: Consolas, monospace'>" + "<br>".join(lines) + "</body></html>"


class Simulate(_Base):
    icon = "cam2027-simulate.svg"
    atelier = "cmd-simulate"
    accel = "Ctrl+Shift+S"
    text = "Simulate"
    tooltip = "Animated simulation: the tool follows the program and removes the material, as the material check does (3 axes, two-sided, round stock and A axis)"

    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        from ..project import twosided

        if not proj.has_job or not twosided.all_operations(proj):  # recto-verso : les deux faces
            _warn(tr("No operation to simulate."))
            return
        # simulation animée de Fraiz pour tous les jobs (le simulateur de FreeCAD ignore A, part d'un brut plein en
        # face B et se figeait sur les gros parcours)
        from . import rotarysim

        return rotarysim.open_simulation(proj)


class RotarySimulation(_RotaryOnly):
    atelier = "cmd-simulate"
    text = "4-axis simulation"
    tooltip = "Animated simulation on round stock: the stock turns with A while the tool follows the program and removes the material"

    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        from .rotarysim import open_rotary_simulation

        open_rotary_simulation(proj)


def a_axis_operations(proj):
    """Libellés des opérations du job qui utilisent l'axe A (4e axe continu, positionnement, opération indexée)."""
    from ..project import indexing, wrap

    reg = proj.registry
    out = []
    for op in proj.operations():
        rec = reg.get(proj.base_operation(op).Name, {})
        if wrap.is_wrap_op(op) or indexing.is_index_op(op) or rec.get("index_deg") not in (None, 0, 0.0):
            out.append(op.Label)
    return out


class MaterialCheck(_Base):
    atelier = "cmd-material-check"
    text = "Material and collision check"
    tooltip = "Simulate material removal on a height map: gouges, stock left, flute length, tool holder and clamp collisions, rapids in the material"

    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        if not proj.has_job or not proj.operations():
            _warn(tr("No operation to simulate."))
            return
        try:
            with busy(tr("Material and collision check...")) as b:
                rep = proj.material_check()
                show_material_result(proj, rep)
        except Exception as exc:
            _warn(tr("Material check failed: {error}", error=tr_msg(exc)))
            return
        if b.stopped:
            return
        from . import shell
        from .verification import VerificationPage

        shell.show_space("verify")
        shell.inspector().show_page(VerificationPage(rep, material_report_text(rep)))


def smooth_mesh_view(vo):
    """Affichage lissé (normales par sommet, mode « Shaded ») du brut simulé : les facettes de la grille ne se
    voient plus comme des marches (C113). Sans effet si le mode n'existe pas."""
    try:
        if "Shaded" in vo.listDisplayModes():
            vo.DisplayMode = "Shaded"
    except Exception:
        pass


def show_material_result(proj, rep):
    """Brut simulé (gris) et entailles (rouge) dans la vue 3D ; objets hors job, remplacés à chaque contrôle."""
    import Mesh  # noqa: F401
    from ..project import sim

    doc = proj.doc
    objs = []
    if rep.get("rotary"):  # [C4] brut rond : carte de rayon enroulée autour de l'axe A
        st = proj.last_rotary
        stock = st.display_mesh(rep["center"], DISPLAY_MESH_MAX_FACETS)  # affichage seulement (C082)
        meshes = (stock, st.surface_mesh(rep["center"], st.gouge_mask(rep["tolerance"]), lift=0.02))
    else:
        meshes = (sim.display_mesh(proj.last_zmap, DISPLAY_MESH_MAX_FACETS),
                  sim.surface_mesh(proj.last_zmap, sim.gouge_mask(proj.last_zmap, proj.last_heights, rep["tolerance"]),
                                   lift=0.02))
    for name, mesh, colour in (
            ("CAM2027SimStock", meshes[0], (0.62, 0.66, 0.72)),
            ("CAM2027SimGouges", meshes[1], (0.9, 0.15, 0.15))):
        obj = doc.getObject(name) or doc.addObject("Mesh::Feature", name)
        obj.Mesh = mesh
        obj.Label = tr("Simulated stock") if name == "CAM2027SimStock" else tr("Gouges")
        if FreeCAD.GuiUp and obj.ViewObject is not None:
            obj.ViewObject.ShapeColor = colour
            obj.ViewObject.Visibility = mesh.CountFacets > 0
            smooth_mesh_view(obj.ViewObject)
        objs.append(obj)
    import Part

    events = [e for e in rep.get("collisions", {}).get("events", []) if e[3]]
    marker = doc.getObject("CAM2027SimCollisions") or doc.addObject("Part::Feature", "CAM2027SimCollisions")
    marker.Label = tr("Collisions")
    marker.Shape = Part.Compound([Part.makeSphere(2.0, FreeCAD.Vector(*e[3])) for e in events]) if events \
        else Part.Shape()
    if FreeCAD.GuiUp and marker.ViewObject is not None:
        marker.ViewObject.ShapeColor = (1.0, 0.1, 0.1)
        marker.ViewObject.Visibility = bool(events)
    objs.append(marker)
    doc.recompute()
    _hide_for_check(doc, [o.Name for o in objs])
    return objs


#: objets masqués pour montrer le résultat du contrôle matière, par document (rendus à la sortie de l'espace
#: Vérifier et exporter) ; le brut simulé dessiné sur la pièce et les parcours rendait la vue illisible
_check_hidden = {}


def _hide_for_check(doc, keep):
    if not FreeCAD.GuiUp:
        return
    hidden = _check_hidden.setdefault(doc.Name, [])
    for obj in doc.Objects:
        vo = getattr(obj, "ViewObject", None)
        if obj.Name in keep or vo is None or not getattr(vo, "Visibility", False):
            continue
        vo.Visibility = False
        hidden.append(obj.Name)


def restore_check_view(doc):
    """Rend la pièce et les parcours masqués par le contrôle matière, masque son résultat."""
    names = _check_hidden.pop(getattr(doc, "Name", None), None)
    if not names or not FreeCAD.GuiUp:
        return
    for name in names:
        obj = doc.getObject(name)
        if obj is not None and obj.ViewObject is not None:
            obj.ViewObject.Visibility = True
    for name in ("CAM2027SimStock", "CAM2027SimGouges", "CAM2027SimCollisions"):
        obj = doc.getObject(name)
        if obj is not None and obj.ViewObject is not None:
            obj.ViewObject.Visibility = False


def material_report_text(rep):
    lines = [tr("Material check (radius map around the A axis, {res} mm grid)", res="%g" % rep["resolution"])
             if rep.get("rotary") else tr("Material check (height map, {res} mm grid, 3 axes)", res="%g" % rep["resolution"]),
             tr("Removed: {v} cm3", v="%.1f" % (rep["removed_volume"] / 1000.0))]
    if not rep.get("simulated"):  # tout sauté (axe A, palpage, outil inconnu) : rien n'a été contrôlé
        lines.append(tr("No operation simulated: gouges not checked"))
    elif rep.get("drawing"):  # [C159] dessin 2D : le panneau est le brut, seules les coupes hors du dessin comptent
        if rep["gouge_max"] > rep["tolerance"]:
            x, y, _z = rep["gouge_at"]
            lines.append(tr("CUT OUTSIDE THE DRAWING: the tool cuts {d} mm into the panel outside its drawing (worst at X {x} Y {y}, {n} cells)",
                            d="%.2f" % rep["gouge_max"], x="%.1f" % x, y="%.1f" % y, n=rep["gouge_cells"]))
        else:
            lines.append(tr("No cut outside the drawing: every cut stays on its drawing (tolerance {t} mm)", t="%g" % rep["tolerance"]))
    elif rep["gouge_max"] > rep["tolerance"]:
        x, y, _z = rep["gouge_at"]
        lines.append(tr("GOUGE: the tool cuts {d} mm into the part (worst at X {x} Y {y}, {n} cells)",
                        d="%.2f" % rep["gouge_max"], x="%.1f" % x, y="%.1f" % y, n=rep["gouge_cells"]))
    else:
        lines.append(tr("No gouge found on the top of the part (tolerance {t} mm)", t="%g" % rep["tolerance"]))
    bone = rep.get("dogbone_overcut") or {}
    if bone.get("max", 0.0) > rep["tolerance"]:
        lines.append(tr("Intended dogbone overcut (not counted as a gouge): up to {d} mm, {n} bone(s)",
                        d="%.2f" % bone["max"], n=bone["bones"]))
    if rep["part_cells"]:
        x, y, _z = rep["leftover_at"]
        lines.append(tr("Stock left on the part: max {m} mm (at X {x} Y {y}), mean {a} mm",
                        m="%.2f" % rep["leftover_max"], x="%.1f" % x, y="%.1f" % y, a="%.2f" % rep["leftover_mean"]))
    corner = rep.get("unreachable_left") or {}
    if corner.get("max", 0.0) > rep["tolerance"]:
        x, y, _z = corner["at"]
        lines.append(tr("Inside corners out of reach of the cutter (not counted as stock left): max {m} mm (at X {x} Y {y}), {n} cells",
                        m="%.2f" % corner["max"], x="%.1f" % x, y="%.1f" % y, n=corner["cells"]))
    if rep.get("hidden_leftover_max", 0.0) > rep["tolerance"]:
        x, y, _z = rep["hidden_leftover_at"]
        lines.append(tr("Stock left under overhangs: max {m} mm (at X {x} Y {y}), {n} cells",
                        m="%.2f" % rep["hidden_leftover_max"], x="%.1f" % x, y="%.1f" % y, n=rep["hidden_leftover_cells"]))
    if rep["rapid_hits"]:
        lines.append(tr("RAPID MOVES IN THE MATERIAL: {n}", n=rep["rapid_hits"]))
    for label, reason in rep["skipped"]:
        lines.append(tr("Not simulated: {op} ({reason})", op=label, reason=tr_msg(reason)))
    for label, note in rep["approximations"]:
        lines.append(tr("Approximation: {op}: {note}", op=label, note=tr_msg(note)))
    col = rep.get("collisions")
    if col:
        words = {"ok": tr("OK"), "collision": tr("COLLISION"), "not_checked": tr("NOT CHECKED"),
                 "warning": tr("WARNING")}
        for key, label in (("flute_length", tr("Flute length (shank rubbing)")), ("holder", tr("Tool holder")),
                           ("clamps", tr("Clamps")), ("rapids", tr("Rapid moves"))):
            lines.append("%s : %s" % (label, words[col[key]]))
        if col["no_holder"]:
            lines.append(tr("No holder in the assembly: {ops}", ops=", ".join(col["no_holder"])))
        if not col["clamps_defined"]:
            lines.append(tr("No clamp defined: clamps not checked (Stock and fixture)."))
        kinds = {"flute_length": tr("material above the flute length"), "holder": tr("tool holder in the material"),
                 "clamp": tr("clamp"), "rapid": tr("rapid into the material"),
                 "undrilled": tr("thread milling in a hole that is not drilled (drill it first)")}
        from ..project.sim_rotary import is_warning

        for e in col["events"]:
            x, y, z = e[3] if e[3] else (0.0, 0.0, 0.0)
            what = kinds[e[0]] + (" %s (%s)" % (e[5], e[6]) if e[0] == "clamp" else "")
            if e[0] in ("flute_length", "holder") and e[4] > 0:
                what += " (%.2f mm)" % e[4]
            at = dict(what=what, op=e[1], n=e[2], x="%.2f" % x, y="%.2f" % y, z="%.2f" % z)
            lines.append(tr("WARNING: {what} - {op}, command {n}, tip at X {x} Y {y} Z {z}", **at) if is_warning(e)
                         else tr("COLLISION: {what} - {op}, command {n}, tip at X {x} Y {y} Z {z}", **at))
    from . import twosided as tsgui

    lines += tsgui.report_lines(rep)
    lines.append(tr("Not checked: undercuts seen from the A axis and clamps (round stock).") if rep.get("rotary")
                 else tr("Not checked: vertical walls and undercuts (height map), A axis operations."))
    return "\n".join(lines)


class Theme(_Base):
    icon = "CAM2027.svg"
    atelier = "cmd-theme"
    text = "Theme: system / dark / light"
    tooltip = "Cycle the Fraiz panel theme (follows FreeCAD by default)"

    def Activated(self):
        order = list(theme.THEMES)
        nxt = order[(order.index(theme.preference()) + 1) % len(order)]
        theme.set_preference(nxt)
        panels.restyle_all()
        welcome.restyle()
        from . import prefs

        prefs.apply_scene_colors(nxt, force=prefs.launched_by_cam2027())  # nouveaux parcours
        refresh_icons()
        FreeCAD.Console.PrintMessage(tr("Fraiz theme: {name}", name=tr(nxt)) + "\n")


class Language(_Base):
    atelier = "cmd-language"
    text = "Language: English / Français"
    tooltip = "Language of the interface, applied at the next start"

    def Activated(self):
        from .. import i18n

        codes = list(i18n.INTERFACE_LANGUAGES)
        labels = {"en": "English", "fr": "Français"}
        current = codes.index(i18n.language()) if i18n.language() in codes else 0
        label, ok = QtWidgets.QInputDialog.getItem(FreeCADGui.getMainWindow(), "Fraiz", tr("Interface language:"),
                                                   [labels[c] for c in codes], current, False)
        if not ok:
            return
        code = codes[[labels[c] for c in codes].index(label)]
        i18n.save_interface_language(code)
        if code != i18n.language():
            # message dans la langue choisie : elle ne s'applique qu'au redémarrage
            _info({"en": "Restart Fraiz to switch the interface to English.",
                   "fr": "Redémarrez Fraiz pour passer l'interface en français."}[code])


class Machine(_Base):
    icon = "cam2027-machine.svg"
    atelier = "cmd-machine"
    accel = "Ctrl+Shift+M"
    text = "Machine profile"
    tooltip = "Travels, feeds, spindle, controller, rotary axis (unknown values stay empty)"

    def Activated(self):
        proj = _need_project()
        if proj is None:
            return
        from . import preparepages

        preparepages.open_machine(proj)


class About(_Base):
    icon = "cam2027-about.svg"
    text = "About Fraiz"
    atelier = "cmd-about"
    tooltip = "Version, environment and limits"

    def Activated(self):
        env = compat.environment_report()
        text = "\n".join([
            "Fraiz %s (pinned FreeCAD base: %s)" % (__version__, FREECAD_PINNED_TAG),
            tr("Independent fork based on FreeCAD and its CAM workbench (LGPL-2.1-or-later). Not an official FreeCAD release."),
            tr("Running on FreeCAD {v} ({build})", v=env["freecad_version"], build=env["freecad_build"]),
            tr("Tool API: {api}, OpenCamLib: {ocl}", api=env["tool_api"], ocl=env["opencamlib"]),
            tr("User config: {dir}", dir=env["user_config_dir"]),
            tr("Logs: FreeCAD.log in the user config directory (launcher starts FreeCAD with -l)."),
            "",
            tr("Alpha version: check every toolpath (simulation, material check, dry run above the part) before cutting."),
            tr("Found a bug or have an idea? Help > Report a bug / Suggest a feature, or the links in the status bar."),
            tr("Support the project: {url}", url=SUPPORT_URL),
        ])
        _info(text)


def open_feedback(kind):
    """Ouvre dans le navigateur le formulaire GitHub de bug ou d'idée (environnement prérempli)."""
    from .. import feedback

    QtGui.QDesktopServices.openUrl(QtCore.QUrl(feedback.issue_url(kind)))


class ReportBug(_Base):
    atelier = "cmd-report-bug"
    text = "Report a bug"
    tooltip = "Open the bug form of the Fraiz GitHub repository (versions filled in)"

    def Activated(self):
        open_feedback("bug")


class SuggestFeature(_Base):
    atelier = "cmd-suggest-feature"
    text = "Suggest a feature"
    tooltip = "Open the idea form of the Fraiz GitHub repository"

    def Activated(self):
        open_feedback("idea")


class SupportProject(_Base):
    atelier = "cmd-support"
    text = "Support the project"
    tooltip = "Buy the developer a coffee (Buy Me a Coffee page)"

    def Activated(self):
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(SUPPORT_URL))


class AdvancedMode(_Base):
    atelier = "cmd-advanced"
    text = "Advanced mode (property editor)"
    tooltip = "Show the FreeCAD property editor under the model tree"

    def GetResources(self):
        res = _Base.GetResources(self)
        res["Checkable"] = standalone.advanced_mode()
        return res

    def Activated(self, checked=None):
        on = not standalone.advanced_mode() if checked is None else bool(checked)
        standalone.apply_advanced_mode(on)


class UseGpu(_Base):
    atelier = "cmd-gpu"
    text = "Use the graphics card"
    tooltip = "Compute the 3D rotary finishing on the graphics card when it is usable (the processor is used otherwise)"

    def GetResources(self):
        from ..gpu import runner

        if os.environ.get(runner.ENV_SWITCH) != "0":  # « 0 » imposé (tests) : aucune sonde
            runner.start_detection()  # sans attendre : sonde dans un processus à part, résultat gardé pour la session
        res = _Base.GetResources(self)
        res["Checkable"] = runner.enabled()
        return res

    def Activated(self, checked=None):
        from ..gpu import runner

        on = not runner.enabled() if checked is None else bool(checked)
        runner.set_preference(on)
        _info(runner.status_text())


class ResetLayout(_Base):
    atelier = "cmd-reset-layout"
    text = "Default layout"
    tooltip = "Put the Fraiz panels and toolbars back in their default places"

    def Activated(self):
        standalone.reset_layout()


COMMANDS = [
    ("CAM2027_NewProject", NewProject),
    ("CAM2027_ImportModel", ImportModel),
    ("CAM2027_ImportRelief", ImportRelief),
    ("CAM2027_ToolLibrary", ToolLibrary),
    ("CAM2027_StockFixture", StockFixture),
    ("CAM2027_AddOperation", AddOperation),
    ("CAM2027_WrapEngrave", WrapEngrave),
    ("CAM2027_RotaryMachining", RotaryMachining),
    ("CAM2027_ProjectOnPart", ProjectOnPart),
    ("CAM2027_FlatDepth", FlatDepth),
    ("CAM2027_Inlay", Inlay),
    ("CAM2027_Nest", Nest),
    ("CAM2027_Pattern", __import__("cam2027.gui.patterns", fromlist=["PatternCommand"]).PatternCommand),
    ("CAM2027_Holes", __import__("cam2027.gui.holes", fromlist=["HoleCommand"]).HoleCommand),
    ("CAM2027_Probe", __import__("cam2027.gui.probe", fromlist=["ProbeCommand"]).ProbeCommand),
    ("CAM2027_TwoSided", TwoSided),
    ("CAM2027_KeepOut", KeepOut),
    ("CAM2027_BulkEdit", BulkEdit),
    ("CAM2027_Compute", Compute),
    ("CAM2027_Export", Export),
    ("CAM2027_Simulate", Simulate),
    ("CAM2027_RotarySimulation", RotarySimulation),
    ("CAM2027_MaterialCheck", MaterialCheck),
    ("CAM2027_Machine", Machine),
    ("CAM2027_Theme", Theme),
    ("CAM2027_Language", Language),
    ("CAM2027_AdvancedMode", AdvancedMode),
    ("CAM2027_UseGpu", UseGpu),
    ("CAM2027_ResetLayout", ResetLayout),
    ("CAM2027_About", About),
    ("CAM2027_ReportBug", ReportBug),
    ("CAM2027_SuggestFeature", SuggestFeature),
    ("CAM2027_SupportProject", SupportProject),
]
from . import aspirecmds  # noqa: E402  (S5 : modèles de parcours, dessin, images, décors)
COMMANDS += aspirecmds.COMMANDS
#: barre d'outils groupée par étape (séparateurs) ; À propos et thème restent dans les menus
TOOLBAR = ["CAM2027_NewProject", "CAM2027_ImportModel", "CAM2027_ImportRelief", "Separator",
           "CAM2027_StockFixture", "CAM2027_ToolLibrary", "CAM2027_Machine", "Separator",
           "CAM2027_AddOperation", "CAM2027_Compute", "Separator", "CAM2027_Simulate", "CAM2027_MaterialCheck", "Separator",
           "CAM2027_Export"]
MENU = [name for name, _cls in COMMANDS]
#: menu « CAM2027 » en atelier dans FreeCAD complet (dans le logiciel, ces commandes vont dans Affichage / Aide)
WORKBENCH_MENU = ["CAM2027_Theme", "CAM2027_Language", "CAM2027_AdvancedMode", "CAM2027_UseGpu", "CAM2027_ResetLayout", "Separator", "CAM2027_ReportBug",
                  "CAM2027_SuggestFeature", "CAM2027_SupportProject", "CAM2027_About"]
#: menus par étape du métier (titres anglais traduits par tr())
#: un menu par espace : Préparer / Dessiner / Usiner / Vérifier et exporter (mêmes noms que la barre)
STAGE_MENUS = (
    ("Prepare", ["CAM2027_ImportModel", "CAM2027_ImportRelief", "CAM2027_Nest", "CAM2027_StockFixture", "CAM2027_TwoSided", "CAM2027_KeepOut",
                 "CAM2027_Probe", "Separator", "CAM2027_ToolLibrary", "CAM2027_Machine"]),
    ("Draw", aspirecmds.DRAWING_MENU),
    ("Machining", ["CAM2027_AddOperation", "CAM2027_BulkEdit", "Separator", "CAM2027_FlatDepth", "CAM2027_Inlay", "CAM2027_WrapEngrave",
                 "CAM2027_RotaryMachining", "CAM2027_ProjectOnPart", "CAM2027_Pattern", "CAM2027_Holes", "Separator", "CAM2027_Compute"] + aspirecmds.MACHINING_MENU),
    ("Check and export", ["CAM2027_Simulate", "CAM2027_RotarySimulation", "CAM2027_MaterialCheck", "Separator", "CAM2027_Export"] + aspirecmds.EXPORT_MENU),
)

#: commandes FreeCAD gardées dans les barres du logiciel -> icône « Atelier » (même style que CAM2027)
STD_ICONS = {
    "Std_Open": "std-open", "Std_Save": "std-save", "Std_Undo": "std-undo", "Std_Redo": "std-redo",
    "Std_Refresh": "std-refresh", "Std_ViewFitAll": "std-fit-all", "Std_ViewFitSelection": "std-fit-selection",
    "Std_ViewGroup": "std-views", "Std_AlignToSelection": "std-align",
}


def refresh_icons():
    """Icônes accordées au fond réel des barres d'outils sur les commandes CAM2027 (et, dans le logiciel, sur les
    commandes FreeCAD de ses barres) : au démarrage et quand le thème change (le chemin donné par ``GetResources`` est
    figé à l'enregistrement)."""
    items = [(name, getattr(cls, "atelier", "")) for name, cls in COMMANDS]
    if standalone.is_standalone():
        items += list(STD_ICONS.items())
    window = theme.chrome()  # fond réel des barres, pas le thème des panneaux
    for name, atelier in items:
        if not atelier:
            continue
        try:
            command = FreeCADGui.Command.get(name)
            actions = command.getAction() if command is not None else []
            icon = theme.icon(atelier, window)
        except Exception:  # commande absente de cette version de FreeCAD, icône manquante
            continue
        for action in actions or []:
            action.setIcon(icon)


_registered = False


def register_task_pages():
    """Pages de tâches FreeCAD des stratégies propres à CAM2027 (crête constante, plats, angles), posées dans
    leur module : le fournisseur de vue d'une opération rouverte les y cherche au double-clic. Elles n'étaient
    créées qu'à l'ajout d'une opération : projet rouvert dans une nouvelle session, double-clic sans effet
    (AttributeError ``TaskPanelOpPage``). Leur filtre de sélection est celui de la finition 3D de FreeCAD
    (``Selection.select`` ne connaît que ses opérations : KeyError, aucune page, même dans la session)."""
    import importlib
    import Path.Op.Gui.Selection as PathSelection
    from ..project import operations as opsmod

    if not getattr(PathSelection.select, "cam2027", False):
        known = PathSelection.select

        def select(op_name):
            try:
                return known(op_name)
            except KeyError:
                return PathSelection.surfaceselect

        select.cam2027 = True
        PathSelection.select = select
    for kind, meta in STRATEGIES.items():
        if meta["module"].startswith("cam2027."):
            try:
                opsmod._own_strategy_resources(importlib.import_module(meta["module"]), kind)
            except Exception as exc:
                FreeCAD.Console.PrintWarning("CAM2027: task page of %s not registered: %s\n" % (kind, exc))


def patch_task_panel_cancel():
    """Annuler sur la page de tâches FreeCAD d'une opération : l'annulation de la transaction a déjà tout remis en
    l'état, mais l'ouverture de la page avait marqué l'opération « à recalculer » : FreeCAD recalculait tout le
    parcours, interface figée (45 s pour une reprise des angles). L'opération qui était à jour avant l'ouverture
    le redevient."""
    import Path.Op.Gui.Base as PathOpGui

    panel = PathOpGui.TaskPanel
    if getattr(panel, "cam2027", False):
        return
    init, reject, cleanup = panel.__init__, panel.reject, panel.cleanup

    def __init__(self, obj, *args, **kw):
        self.cam2027_was_touched = "Touched" in (obj.State or [])
        init(self, obj, *args, **kw)

    def reject_(self, *args, **kw):
        self.cam2027_cancel = True
        return reject(self, *args, **kw)

    def cleanup_(self, resetEdit):
        if getattr(self, "cam2027_cancel", False) and not getattr(self, "cam2027_was_touched", True):
            try:
                self.obj.purgeTouched()
            except Exception:
                pass  # opération supprimée (création annulée)
        try:
            return cleanup(self, resetEdit)
        finally:
            from .qtrelease import release_task_panel

            release_task_panel(self)  # enveloppeurs PySide de la page fermée (b3-reopen intermittent)

    panel.__init__, panel.reject, panel.cleanup = __init__, reject_, cleanup_
    panel.cam2027 = True


def register():
    global _registered
    if _registered:
        return
    for name, cls in COMMANDS:
        FreeCADGui.addCommand(name, cls())
    register_task_pages()
    patch_task_panel_cancel()
    _registered = True
