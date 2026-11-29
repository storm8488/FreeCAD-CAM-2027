# SPDX-License-Identifier: LGPL-2.1-or-later
"""Commandes du flux « à la Aspire » (nuit 2, S5) : modèles de parcours, dessin, images, fiche, décors.

Enregistrées par ``commands.COMMANDS`` (accroche en fin de liste) ; les aides de ``commands`` sont lues au
moment de l'appel (les scénarios d'interface les remplacent par leur pilote).
"""

import os

import FreeCAD
import FreeCADGui

from ..i18n import tr, tr_msg
from .qt import QtWidgets
from . import commands as base


def _templates_dir():
    from ..tools.library import default_library_path

    folder = os.path.join(os.path.dirname(default_library_path()), "templates")
    os.makedirs(folder, exist_ok=True)
    return folder


class SaveTemplate(base._Base):
    atelier = "cmd-save-template"
    text = "Save toolpath template"
    tooltip = "Save the operations of this project (strategy, tool, settings, target layer / vector) to apply them to another drawing"

    def Activated(self):
        from ..project import templates

        proj = base._need_project()
        if proj is None:
            return
        if not proj.has_job or not proj.operations():
            base._warn(tr("No operation to save: create the operations on the drawing first."))
            return
        path, _f = QtWidgets.QFileDialog.getSaveFileName(
            FreeCADGui.getMainWindow(), tr("Save toolpath template"), os.path.join(_templates_dir(), proj.doc.Label),
            tr("Toolpath templates") + " (*%s)" % templates.EXTENSION)
        if not path:
            return
        tpl = templates.capture(proj, os.path.splitext(os.path.basename(path))[0])
        if not tpl["operations"]:
            base._warn(tr("No operation on a 2D drawing vector: nothing to save in a template."))
            return
        path = templates.save(tpl, path)
        lines = [tr("Template saved: {n} operation(s) in {file}.", n=len(tpl["operations"]), file=os.path.basename(path))]
        if tpl["skipped"]:
            lines.append(tr("Not in the template (whole part or generated): {ops}", ops=", ".join(tpl["skipped"])))
        base._info("\n".join(lines))


class ApplyTemplate(base._Base):
    atelier = "cmd-apply-template"
    text = "Apply toolpath template"
    tooltip = "Create the operations of a template on this drawing: vectors matched by layer, then by name, then computed"

    @base._undoable
    def Activated(self):
        from ..project import templates

        proj = base._need_project()
        if proj is None:
            return
        if not proj.has_job:
            base._warn(tr("Define the stock and fixture first (this creates the job)."))
            return
        path, _f = QtWidgets.QFileDialog.getOpenFileName(
            FreeCADGui.getMainWindow(), tr("Apply toolpath template"), _templates_dir(),
            tr("Toolpath templates") + " (*%s)" % templates.EXTENSION)
        if not path:
            return
        try:
            rep = templates.apply(proj, templates.load(path))
            with base.busy(tr("Computing the toolpaths..."), stoppable=proj):
                proj.compute()
        except Exception as exc:
            base._warn(tr("Operation failed: {error}", error=tr_msg(exc)))
            return
        base._after_change()
        how = {"layer": tr("by layer"), "name": tr("by name")}
        lines = [tr("{n} operation(s) created:", n=len(rep["created"]))]
        lines += ["- %s (%s)" % (op.Label, how.get(h, h)) for op, h in rep["created"]]
        failed = [op.Label for op, _h in rep["created"] if proj.operation_state(op) == "failed"]
        if rep["missing"]:
            lines.append(tr("Not created:"))
            lines += ["- " + tr_msg(m) for m in rep["missing"]]
        if failed:
            lines.append(tr("Operations without a valid toolpath: {names}", names=", ".join(failed)))
        (base._warn if rep["missing"] or failed else base._info)("\n".join(lines))


def _image_path(title):
    from ..project import relief

    filt = tr("Images") + " (" + " ".join("*" + e for e in relief.IMAGE_EXTENSIONS) + ")"
    path, _f = QtWidgets.QFileDialog.getOpenFileName(FreeCADGui.getMainWindow(), title, "", filt)
    return path


class TraceBitmap(base._Base):
    atelier = "cmd-trace-bitmap"
    text = "Trace bitmap"
    tooltip = "Turn the dark (or light) areas of an image into closed drawing vectors"

    @base._undoable
    def Activated(self):
        proj = base._need_project()
        if proj is None:
            return
        path = _image_path(tr("Trace bitmap"))
        if not path:
            return
        base._sheet_dialog(proj, "TraceBitmapDialog", then=self.finish, path=path)

    @staticmethod
    def finish(res):
        obj, n = res
        base._info(tr("{n} closed outline(s) traced in {name}.", n=n, name=obj.Label))
        FreeCADGui.SendMsgToActiveView("ViewFit")


class PhotoVCarve(base._Base):
    atelier = "cmd-photo-vcarve"
    text = "Photo V-carve"
    tooltip = "Engrave a photo with a V-bit: parallel lines, deeper where the image is darker"

    @base._undoable
    def Activated(self):
        proj = base._need_project()
        if proj is None:
            return
        if not proj.has_job:
            base._warn(tr("Define the stock and fixture first (this creates the job)."))
            return
        path = _image_path(tr("Photo V-carve"))
        if not path:
            return
        base._sheet_dialog(proj, "PhotoVCarveDialog", then=self.finish, path=path)

    @staticmethod
    def finish(res):
        op, rec = res
        base._info(tr("{name}: {n} moves, lines every {s} mm.", name=op.Label, n=len(op.Path.Commands),
                      s="%.3f" % rec["params"]["spacing"]))


class SetupSheetPdf(base._Base):
    atelier = "cmd-setup-sheet"
    text = "Setup sheet (PDF)"
    tooltip = "Write the setup sheet (tools, operations, estimated time with acceleration, checks) as a PDF file"

    def Activated(self):
        from ..project import export as exportmod

        proj = base._need_project()
        if proj is None:
            return
        if not proj.has_job or not proj.operations():
            base._warn(tr("No operation to export: add an operation first."))
            return
        try:
            import PySide6  # noqa: F401
        except ImportError:  # FreeCAD 1.0 (Qt 5) : QTextDocument ne dessine rien dans QPdfWriter (page blanche)
            base._warn(tr("The PDF setup sheet needs FreeCAD 1.1: on FreeCAD 1.0, the setup sheet is written next to the G-code when exporting."))
            return
        path, _f = QtWidgets.QFileDialog.getSaveFileName(FreeCADGui.getMainWindow(), tr("Setup sheet (PDF)"),
                                                         proj.doc.Label + "-setup.pdf", "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            with base.busy(tr("Computing the toolpaths...")) as b:
                _text, analysis, issues = proj.preview_gcode()
                sheet = exportmod.prep_sheet(proj, [], analysis, issues, exportmod.sheet_outputs(proj.job))
                exportmod.write_pdf(sheet, path, title=proj.doc.Label)
        except Exception as exc:
            base._warn(tr("Operation failed: {error}", error=tr_msg(exc)))
            return
        if b.stopped:
            return
        base._info(tr("Setup sheet written: {file}", file=path))


class _DecorCommand(base._Base):
    atelier = "surface"
    dialog = ""

    @base._undoable
    def Activated(self):
        proj = base._need_project()
        if proj is None:
            return
        if not proj.has_job:
            base._warn(tr("Define the stock and fixture first (this creates the job)."))
            return
        sel = [s.Object for s in FreeCADGui.Selection.getSelectionEx() if s.Object.Document.Name == proj.doc.Name]
        base._sheet_dialog(proj, self.dialog, then=self.finish, selected=sel)

    @staticmethod
    def finish(res):
        op, _rec = res
        base._info(tr("{name}: {n} moves.", name=op.Label, n=len(op.Path.Commands)))


class Moulding(_DecorCommand):
    dialog = "MouldingDialog"
    text = "Moulding"
    atelier = "cmd-moulding"
    tooltip = "Profile (quarter round, cove, chamfer, ogee) swept along a drawing vector with a ball end mill"


class Fluting(_DecorCommand):
    atelier = "cmd-fluting"
    dialog = "FlutingDialog"
    text = "Fluting"
    tooltip = "Grooves along drawing vectors with depth ramps at both ends (ball end mill or V-bit)"


class Texture(_DecorCommand):
    dialog = "TextureDialog"
    text = "Texture"
    atelier = "cmd-texture"
    tooltip = "Random short strokes in a closed vector (ball end mill or V-bit), same pattern number = same texture"


class Prism(_DecorCommand):
    atelier = "cmd-prism"
    dialog = "PrismDialog"
    text = "Prism"
    tooltip = "V-bit bevel from the outline of a closed vector: ridge or flat top"


from . import vectors  # noqa: E402

COMMANDS = [
    ("CAM2027_SaveTemplate", SaveTemplate),
    ("CAM2027_ApplyTemplate", ApplyTemplate),
    ("CAM2027_TraceBitmap", TraceBitmap),
    ("CAM2027_PhotoVCarve", PhotoVCarve),
    ("CAM2027_SetupSheetPdf", SetupSheetPdf),
    ("CAM2027_Moulding", Moulding),
    ("CAM2027_Fluting", Fluting),
    ("CAM2027_Texture", Texture),
    ("CAM2027_Prism", Prism),
] + vectors.COMMANDS
#: menu et barre d'outils Dessin
DRAWING_MENU = vectors.TOOLBAR + ["Separator", "CAM2027_TraceBitmap"]
#: entrées du menu Usiner
MACHINING_MENU = ["Separator", "CAM2027_PhotoVCarve", "CAM2027_Moulding", "CAM2027_Fluting", "CAM2027_Texture", "CAM2027_Prism", "Separator", "CAM2027_SaveTemplate", "CAM2027_ApplyTemplate"]
#: entrées du menu Exporter
EXPORT_MENU = ["CAM2027_SetupSheetPdf"]
