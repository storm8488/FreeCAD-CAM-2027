# SPDX-License-Identifier: LGPL-2.1-or-later
"""Classe :class:`Project` : parcours complet dans un document FreeCAD.

    Projet → Dessin/Modèle → Brut et bridage → Opérations → (Simulation) → Export

Un projet est un document ``.FCStd`` contenant :

- l'objet ``CAM2027Project`` (instantané de bibliothèque, machine, registre) ;
- un ``Job`` CAM FreeCAD (modèle cloné, brut, feuille de réglage, outils, opérations).

Les parcours calculés sont stockés dans le document par FreeCAD ; ils sont
recalculés à la réouverture si une dépendance a changé.
"""

import json
import os

import FreeCAD

from ..i18n import Msg, UserError, tr, tr_msg
import Path.Main.Job as PathJob

from ..version import __version__, DATA_VERSION
from ..tools.library import ToolLibrary
from ..tools import bridge
from . import docobjects, importers, stock as stockmod, operations as opsmod, export as exportmod
from . import dressups as dressupmod
from . import holes as holesmod
from . import sheet as sheetmod
from . import indexing
from . import jobsetup
from . import wrap as wrapmod
from . import rest as restmod
from .. import compat26
from . import twosided
from . import keepout  # zones interdites : complète le calcul de chaque opération (rapides relevés)
opsmod.patch_release_transients()  # [M1] données de travail des opérations libérées après chaque calcul
#: mouvements de coupe balayés d'un coup par le contrôle matière (paquets vectorisés)
PENDING_SEGMENTS = 4096
#: en dessous, un niveau de profondeur n'est pas balayé seul (fraise plate)
LEVEL_BATCH_MIN = 64
#: strategies qui acceptent une surface 3D issue d'un maillage (pas un solide)
SURFACE_STRATEGIES = ("surface3d", "waterline", "millface", "scallop", "stockrough")  # surfaçage : le dessus du brut (voir commands)
from .machine import MachineProfile, default_machine


def attach_job_view(job):
    """Fournisseur de vue FreeCAD du job, comme l'atelier CAM le pose (``Path.Main.Gui.Job.Create``). Sans lui,
    la page de tâches d'une opération ouverte par un double-clic dans l'arbre ne se fermait plus (Annuler et OK
    levaient une erreur, transaction laissée ouverte). Annuler sur la page du job ne le supprime pas.
    Retourne True s'il a été posé (job créé ici, ou projet enregistré avant ce correctif)."""
    if not FreeCAD.GuiUp or job is None or job.ViewObject is None:
        return False
    proxy = job.ViewObject.Proxy
    if hasattr(proxy, "setupEditVisibility"):
        if not hasattr(proxy, "obj"):
            # rouvert sans être attaché (vu sur le dôme des scénarios) : le double-clic levait
            # « 'ViewProvider' object has no attribute 'obj' »
            proxy.attach(job.ViewObject)
            return True
        return False
    import Path.Main.Gui.Job as PathJobGui

    job.ViewObject.Proxy = PathJobGui.ViewProvider(job.ViewObject)
    try:
        job.ViewObject.addExtension("Gui::ViewProviderGroupExtensionPython")
    except Exception:
        pass  # déjà là
    job.ViewObject.Proxy.deleteOnReject = False
    return True


#: stratégies dont les correctifs ont été posés dans cette session (``Project.install_patches``)
_PATCHED_KINDS = set()


class Project(object):
    def __init__(self, doc, info):
        self.doc = doc
        self.info = info
        self._library = None
        self._machine = None

    # -- création / ouverture -------------------------------------------------

    @classmethod
    def create(cls, name, library, machine=None):
        """Nouveau document avec instantané de ``library`` (ToolLibrary ou dict) et profil machine."""
        doc = FreeCAD.newDocument(_safe_doc_name(name))
        doc.Label = name
        info = docobjects.create_info(doc)
        snapshot = library.snapshot() if hasattr(library, "snapshot") else dict(library)
        docobjects.ProjectInfo.set_json(info, "LibrarySnapshot", snapshot)
        machine = machine or default_machine()
        docobjects.ProjectInfo.set_json(info, "Machine", machine.to_dict())
        docobjects.ProjectInfo.set_json(info, "OperationRegistry", {})
        doc.recompute()
        return cls(doc, info)

    @classmethod
    def open(cls, path):
        doc = FreeCAD.openDocument(path)
        return cls.from_document(doc)

    @classmethod
    def from_document(cls, doc):
        info = docobjects.find_info(doc)
        if info is None:
            raise UserError("{doc}: this document is not a Fraiz project", doc=doc.Label)
        if int(info.DataVersion) > DATA_VERSION:
            raise UserError("project written by a newer version (data_version {version})", version=info.DataVersion)
        proj = cls(doc, info)
        proj.install_patches()
        proj.light_surfaces()  # [F8] rouvert : faces des surfaces de gros maillages (non enregistrées) reconstruites
        proj.light_surface_clones()  # [C1] rouvert : forme des clones de surface (non enregistrée) remise
        indexing.light_rotated(doc, proj.machine)  # copies tournées des index (non enregistrées) remises
        from . import recovery

        recovery.restore_light_paths(doc)  # [Z2] gros parcours non enregistrés : reconstruits de leur G-code (C155)
        prestart_gpu(proj)
        return proj

    def light_surfaces(self):
        """[F8] Surfaces de gros maillages dont les faces ne sont pas enregistrées : reconstruites si elles manquent
        (``importers.restore_light_surface``)."""
        for o in self.doc.Objects:
            if importers.is_mesh_surface(o):
                importers.restore_light_surface(o)

    def light_surface_clones(self):
        """Clones de surfaces de maillage de tous les jobs (face B d'un projet double face comprise) : forme non
        enregistrée, remise si elle manque (``importers.light_surface_clone``)."""
        for o in self.doc.Objects:
            if getattr(o, "PathResource", None) == "Model" and any(
                    importers.is_mesh_surface(s) for s in getattr(o, "Objects", None) or []):
                importers.light_surface_clone(o)

    def install_patches(self):
        """Correctifs Fraiz des stratégies FreeCAD du projet (``operations.strategy_module``, chacun posé une fois).
        Ils ne l'étaient qu'à la création d'une opération : un projet rouvert dans une session neuve était recalculé
        par le code FreeCAD d'origine (V-carving 4 366 -> 1 098 commandes, morsure des coins revenue, T3)."""
        try:
            wrapmod.allow_job_without_model()  # opérations enroulées d'un job sans pièce (brut rond seul)
        except Exception as exc:
            FreeCAD.Console.PrintWarning("CAM2027: wrapped operations patch not installed: %s\n" % exc)
        try:
            kinds = {rec.get("kind") for rec in self.registry.values()} & set(opsmod.STRATEGIES)
        except Exception:  # registre illisible : rien à poser, le projet reste ouvrable
            return
        for kind in sorted(kinds - _PATCHED_KINDS):
            _PATCHED_KINDS.add(kind)  # une fois par session (``active_project`` passe ici à chaque rafraîchissement)
            try:
                opsmod.strategy_module(kind)
            except Exception as exc:
                FreeCAD.Console.PrintWarning("CAM2027: %s patches not installed: %s\n" % (kind, exc))

    # -- propriétés -----------------------------------------------------------

    @property
    def app_version(self):
        return self.info.AppVersion

    @property
    def library(self):
        if self._library is None:
            self._library = ToolLibrary.from_dict(docobjects.ProjectInfo.get_json(self.info, "LibrarySnapshot"))
        return self._library

    def merge_library(self, library):
        """Ajoute à l'instantané du projet les outils de ``library`` créés depuis (les outils déjà présents et
        les opérations existantes ne changent pas). Retourne le nombre d'assemblages ajoutés."""
        snap = self.library
        added = snap.merge_new_from(library)
        if added:
            docobjects.ProjectInfo.set_json(self.info, "LibrarySnapshot", snap.snapshot())
            self._library = None
        return added

    def update_library_snapshot(self, library):
        """Remplace volontairement l'instantané (action explicite de l'utilisateur)."""
        docobjects.ProjectInfo.set_json(self.info, "LibrarySnapshot", library.snapshot())
        self._library = None

    @property
    def machine(self):
        if self._machine is None:
            self._machine = MachineProfile.from_dict(docobjects.ProjectInfo.get_json(self.info, "Machine"))
        return self._machine

    def set_machine(self, machine):
        docobjects.ProjectInfo.set_json(self.info, "Machine", machine.to_dict())
        self._machine = machine
        indexing.refresh_rotated(self.doc, machine)  # centre de l'axe A changé : copies indexées refaites

    @property
    def registry(self):
        return docobjects.ProjectInfo.get_json(self.info, "OperationRegistry")

    def _save_registry(self, reg):
        docobjects.ProjectInfo.set_json(self.info, "OperationRegistry", reg)

    @property
    def job(self):
        job = self.info.Job
        if job is None:
            raise UserError("the project has no job yet (call create_job)")
        return job

    @property
    def has_job(self):
        return self.info.Job is not None

    # -- modèle ---------------------------------------------------------------

    def surface_models(self):
        """Modeles du job qui sont des surfaces 3D issues d'un maillage (clones -> objets d'origine)."""
        if not self.has_job:
            return []
        out = []
        for clone in self.job.Model.Group:
            for src in getattr(clone, "Objects", None) or []:
                if importers.is_mesh_surface(src):
                    out.append(clone)
                    break
        return out

    def model_candidates(self):
        """Ce que « Brut et montage » usine sans sélection : solides et maillages importés, hors objets techniques
        (brut, clones du job, brides, panneau, copies tournées, aperçus) ; un maillage converti en solide ne
        compte pas deux fois."""
        from . import stock as stockmod

        technical = {o.Name for o in stockmod.clamps(self.doc)}  # clones, copies tournées : par leur nom
        if self.has_job and getattr(self.job, "Stock", None) is not None:
            technical.add(self.job.Stock.Name)
        out = []
        for o in self.doc.Objects:
            if o.Name in technical or o.Name in ("Stock", sheetmod.SHEET_NAME) or o.Name.startswith(("Clone", "Job")):
                continue
            if o.Name.endswith(("_Preview", "_FlatArea", sheetmod.FACE_SUFFIX, twosided.FLIP_SUFFIX)) or "_A" in o.Name and o.Name.rsplit("_A", 1)[0] \
                    and self.doc.getObject(o.Name.rsplit("_A", 1)[0]) is not None:
                continue
            if o.TypeId.startswith("Mesh::"):
                if o.Mesh.CountFacets and self.doc.getObject(o.Name + "_solid") is None                         and self.doc.getObject(o.Name + "_surface") is None:
                    out.append(o)
            elif (o.TypeId.startswith("Part::") and getattr(o, "Shape", None) is not None and not o.Shape.isNull()
                  and (o.Shape.Solids or importers.is_mesh_surface(o) and o.Shape.countElement("Face"))):
                out.append(o)
        return out

    def import_model(self, path, label=None, matrix=None, keep_above_z=None, source_mesh=None):
        key = os.path.normcase(os.path.abspath(path))
        done = json.loads(getattr(self.info, "ImportedFiles", "") or "[]")
        setup = jobsetup.read(self) if self.has_job else None
        res = importers.import_file(self.doc, path, label, matrix=matrix, keep_above_z=keep_above_z,
                                    source_mesh=source_mesh,
                                    rotary=bool(setup and setup.get("project_type") == "rotary"))
        if res.kind == "vector":
            from . import templates

            templates.tag_layers(path, res.objects)  # calques : correspondance des modèles de parcours
        if key in done:
            res.warnings.insert(0, Msg("{file} was already imported: the project now contains it twice",
                                       file=os.path.basename(path)))
        else:
            done.append(key)
            if "ImportedFiles" not in self.info.PropertiesList:
                self.info.addProperty("App::PropertyString", "ImportedFiles", "CAM2027", "Imported files (JSON)")
                self.info.setEditorMode("ImportedFiles", 1)
            self.info.ImportedFiles = json.dumps(done)
        return res

    # -- [B] modèle placé dans le brut existant ---------------------------------------------------------------

    def has_stock(self):
        """Le projet a un job avec un brut à forme valide : l'import passe par « Transformer » et « Position »."""
        if not self.has_job:
            return False
        stock = getattr(self.job, "Stock", None)
        shape = getattr(stock, "Shape", None)
        return shape is not None and not shape.isNull() and shape.BoundBox.isValid() and shape.Volume > 0

    def freeze_stock(self):
        """Un brut « boîte autour du modèle » suivrait le modèle ajouté : il devient une boîte explicite de mêmes
        dimensions et même position (le brut ne change pas). Retourne True s'il a été converti."""
        import Path.Main.Stock as PathStock

        if not isinstance(getattr(self.job.Stock, "Proxy", None), PathStock.StockFromBase):
            return False
        b = self.stock_bounds()
        self.set_stock({"kind": "box", "length": b["length"], "width": b["width"], "height": b["height"],
                        "origin": [b["xmin"], b["ymin"], b["zmin"]]})
        return True

    def place_model(self, path, spec, discard_below=False, label=None, source_mesh=None):
        """Importe ``path`` placé dans le brut du job (``modelplace.placement_matrix``) et l'ajoute à la pièce
        du job, sans changer le brut. ``spec`` doit contenir la boîte du fichier (``source_box``, FreeCAD.BoundBox).
        Retourne ``(ImportResult, clones ajoutés au job, info)``."""
        from . import modelplace

        if not self.has_stock():
            raise UserError("the project has no stock yet: define the stock first")
        self.freeze_stock()
        matrix, info = modelplace.placement_matrix(spec["source_box"], spec, self.stock_bounds())
        res = self.import_model(path, label, matrix=matrix, keep_above_z=info["zero_z"] if discard_below else None,
                                source_mesh=source_mesh)
        # [A+B] comme une pièce posée par « Dimensions du brut » : corps empilés fusionnés, brut transparent
        models = jobsetup.merge_parts(self, [o for o in res.objects if self._is_model(o)])
        clones = self.add_models_to_job(models)
        if clones and FreeCAD.GuiUp and getattr(self.job.Stock, "ViewObject", None) is not None:
            self.job.Stock.ViewObject.Transparency = 80
        if not clones:
            res.warnings.append(Msg("nothing from {file} can be machined (no solid or surface)",
                                    file=os.path.basename(path)))
        return res, clones, info

    @staticmethod
    def _is_model(o):
        shape = getattr(o, "Shape", None)
        return (o.TypeId.startswith("Part::") and shape is not None and not shape.isNull()
                # compté sans lister les faces : 3,7 s pour la surface de 215 000 faces d'un gros maillage
                and (bool(shape.Solids) or importers.is_mesh_surface(o) and shape.countElement("Face") > 0))

    def add_models_to_job(self, objects):
        """Ajoute des objets à la pièce du job (clones dans ``Model``), comme ``Job.Create`` ; le brut reste."""
        job = self.job
        self.freeze_stock()
        previous = FreeCAD.ActiveDocument
        FreeCAD.setActiveDocument(self.doc.Name)
        clones = []
        try:
            for o in objects:
                if opsmod.model_clone(job, o) is not o:
                    continue  # déjà dans le job
                if importers.is_mesh_surface(o):
                    clone = importers.surface_clone(o)  # sans recopier ses faces
                else:
                    clone = PathJob.createModelResourceClone(job, o)
                job.Model.addObject(clone)
                clones.append(clone)
                if FreeCAD.GuiUp and importers.is_mesh_surface(o) and clone.ViewObject is not None:
                    clone.ViewObject.Visibility = False  # comme create_job : le maillage d'origine s'affiche
        finally:
            if previous is not None and previous.Name != self.doc.Name:
                try:
                    FreeCAD.setActiveDocument(previous.Name)
                except Exception:
                    pass
        self.doc.recompute()
        return clones

    def import_relief(self, path, width, relief_height, **options):
        """Relief 3D depuis une image (carte de hauteur), voir ``relief.make_relief``."""
        from . import relief

        obj, warnings = relief.make_relief(self.doc, path, width, relief_height, **options)
        return importers.ImportResult("solid", [obj], warnings)

    # -- job, brut, montage ---------------------------------------------------

    def create_job(self, models, stock=None, fixtures=("G54",), post_processor=None, post_args=None):
        """Job FreeCAD du projet. Sans ``models`` (« Dimensions du brut » au début du projet), le brut doit être
        donné par ses dimensions : la pièce est ajoutée ensuite (``jobsetup.adopt_import``)."""
        if self.info.Job is not None:
            raise UserError("the project already has a job")
        if not models and (stock or {}).get("kind", "box_margins") not in ("box", "cylinder", "cylinder_x"):
            raise UserError("Import a part (STEP, STL, OBJ) or a drawing (SVG, DXF) first.")
        for m in models:  # une boîte invalide fait boucler le brut de FreeCAD (Stock.execute) jusqu'au plantage
            if m.TypeId.startswith("Mesh::"):
                # le clone du job n'a pas de forme pour un maillage : brut sans boite (plantage du 2026-10-20)
                raise UserError("{name}: mesh not converted to a solid ({n} triangles), it cannot be the part of a job: import it again (closed meshes are converted, large or open ones become a 3D surface)",
                                name=m.Label, n=m.Mesh.CountFacets)
            geom = getattr(m, "Shape", None)
            bb = geom.BoundBox if geom is not None else None
            if geom is None or geom.isNull() or bb is None or not bb.isValid() or (bb.XLength <= 0 and bb.YLength <= 0):
                raise UserError("{name}: empty shape, it cannot be machined", name=m.Label)
        previous = FreeCAD.ActiveDocument
        FreeCAD.setActiveDocument(self.doc.Name)
        try:
            from ..tools.bridge import plain_toolbit_factory

            with plain_toolbit_factory():  # 1.0 : outil par défaut du job dans l'étape d'annulation de l'action
                if models:
                    job = PathJob.Create("Job", list(models), None)
                else:
                    # ``Job.Create`` lit ``base[0]`` : même construction, modèle vide (brut provisoire sans forme,
                    # remplacé ci-dessous par le brut aux dimensions données)
                    job = self.doc.addObject("Path::FeaturePython", "Job")
                    job.addExtension("App::GroupExtensionPython")
                    job.Proxy = PathJob.ObjectJob(job, [], None)
        finally:
            if previous is not None and previous.Name != self.doc.Name:
                try:
                    FreeCAD.setActiveDocument(previous.Name)
                except Exception:
                    pass
        job.Label = "Job"
        attach_job_view(job)
        self.info.Job = job
        if FreeCAD.GuiUp:
            # surface 3D issue d'un gros maillage : le clone du job reste masqué (avant le recalcul : sinon il
            # est triangulé pour la vue), le maillage d'origine s'affiche
            for clone in self.surface_models():
                if clone.ViewObject is not None:
                    clone.ViewObject.Visibility = False
                for src in getattr(clone, "Objects", None) or []:
                    mesh = self.doc.getObject(src.Name[:-len("_surface")]) if src.Name.endswith("_surface") else None
                    if mesh is not None and mesh.ViewObject is not None:
                        mesh.ViewObject.Visibility = True
        # Job.Create ajoute un « TC: Default Tool » (fraise 5 mm) sans rapport avec la
        # bibliothèque : les contrôleurs sont créés par add_operation uniquement.
        for tc in list(job.Tools.Group):
            tool = getattr(tc, "Tool", None)
            job.Tools.Group = [t for t in job.Tools.Group if t.Name != tc.Name]
            self.doc.removeObject(tc.Name)
            if tool is not None:
                bridge.remove_toolbit(self.doc, tool)
        self.doc.recompute()
        stockmod.set_stock(job, stock or {"kind": "box_margins", "xy": 0.0, "z_top": 0.0, "z_bottom": 0.0})
        stockmod.set_fixtures(job, list(fixtures))
        post = post_processor or self.machine.post_processor
        if post:
            if post not in job.getEnumerationsOfProperty("PostProcessor"):
                raise UserError("post-processor {post} not available (enable it in the CAM preferences)",
                                post=repr(post))
            job.PostProcessor = post
        job.PostProcessorArgs = post_args if post_args is not None else (self.machine.post_processor_args or "")
        self.light_surface_clones()
        self.doc.recompute()
        return job

    def create_sheet_job(self, vectors=None, thickness=18.0, margin=10.0, fixtures=("G54",), sheet_rect=None):
        """Job « dessin 2D dans un panneau » : panneau sous le dessin (dessus à Z = 0), une face par
        vecteur fermé, brut = panneau. ``vectors`` par défaut : tous les vecteurs du document."""
        vectors = list(vectors) if vectors else sheetmod.vector_objects(self.doc)
        if not vectors:
            raise UserError("no 2D drawing in the project (import an SVG or a DXF)")
        if sheet_rect is None and getattr(self.info, "NestedSheet", ""):
            sheet_rect = json.loads(self.info.NestedSheet)  # panneau choisi à l'imbrication
        sheet = sheetmod.make_sheet(self.doc, vectors, float(thickness), float(margin), rect=sheet_rect)
        faces = sheetmod.make_faces(self.doc, vectors)
        self.doc.recompute()
        return self.create_job([sheet] + vectors + faces,
                               stock={"kind": "box_margins", "xy": 0.0, "z_top": 0.0, "z_bottom": 0.0},
                               fixtures=fixtures)

    def drawing_clone(self, source, face=False):
        """Clone du job d'un vecteur source (``face=True`` : clone de sa face générée)."""
        name = source.Name + (sheetmod.FACE_SUFFIX if face else "")
        target = self.doc.getObject(name)
        if target is None:
            raise UserError("no {what} for {source}", what=Msg("face" if face else "vector"), source=source.Label)
        return opsmod.model_clone(self.job, target)

    def set_stock(self, spec):
        if twosided.is_two_sided(self):  # face B refaite sur le nouveau brut (centre du retournement compris)
            return twosided.set_stock(self, spec)
        return stockmod.set_stock(self.job, spec)

    def stock_bounds(self):
        return stockmod.stock_bounds(self.job)

    def add_clamp(self, name, length, width, height, origin):
        return stockmod.add_clamp(self.job, name, length, width, height, origin)

    # -- opérations -----------------------------------------------------------

    def add_operation(self, kind, name, assembly_id, preset_id, base=None, params=None, index_deg=None):
        """Crée une opération avec un ToolController dédié issu de (assemblage, préréglage).

        ``index_deg`` : angle A de l'index (4e axe 3+1) ; ``None`` = projet 3 axes / A0 implicite.
        Retourne ``(op, record)`` où ``record`` contient les valeurs copiées et
        les avertissements (approximations de forme, paramètres ignorés).
        """
        job = self.job
        if kind not in SURFACE_STRATEGIES and self.surface_models():
            raise UserError("{op}: the part is a 3D surface from a mesh (not a solid): only 3D surface finishing (surface, waterline) can machine it",
                            op=Msg(opsmod.STRATEGIES[kind]["label"]))
        if self.surface_models():
            # BaseBoundBox : FreeCAD calcule l'enveloppe (booleen) de la forme, 18 Go et des heures sur 215 000 faces
            params = dict(params or {})
            params.setdefault("BoundBox", "Stock")
        asm, tool, holder = self.library.resolve_assembly(assembly_id)
        preset = tool.preset(preset_id)
        values = preset.resolve(tool)
        params = opsmod.resolve_params(kind, tool, params)
        # avant de créer quoi que ce soit : rien à défaire
        opsmod.check_params(kind, params, bounds=self.stock_bounds(), tool_diameter=tool.geometry.diameter)
        base = twosided.guard_base(self, base)  # recto-verso : jamais la pièce de l'autre face
        base = sheetmod.expand_drawing_base(self.doc, kind, base)
        if kind in ("chamfer", "engrave") and any(not subs and getattr(getattr(o, "Shape", None), "Solids", None)
                                                  for o, subs in (base or [])):
            # C160 : sur un solide entier, FreeCAD ne sait pas quelles arêtes suivre (parcours vide, sans raison)
            raise UserError("{op}: on a whole 3D part, select the edges to follow in the 3D view (click, Ctrl+click), then add the operation again",
                            op=Msg(opsmod.STRATEGIES[kind]["label"]))
        if kind == "flat3d" and not index_deg:  # C161 : fraise plus large que toutes les zones planes
            from . import flatfinish

            models = list(job.Model.Group)
            leave = (params or {}).get("StockToLeave") or 0.0
            try:
                leave = float(getattr(leave, "Value", leave))
            except (TypeError, ValueError):
                leave = 0.0  # texte avec unité : vérifié sans surépaisseur (le calcul dira le reste)
            flatfinish.check_tool_fits(base or [(m, []) for m in models], models, tool.geometry.diameter, leave)
        if index_deg is not None:
            index_deg = float(index_deg)
            indexing.check_machine(self.machine)
            indexing.check_angle(self.machine, index_deg)
            if abs(index_deg) > 1e-9:
                base = indexing.index_base(self, kind, base, index_deg, tool.geometry.diameter)
        toolbit, bit_warnings = bridge.create_toolbit(self.doc, tool, label="%s (T%d)" % (tool.name, asm.output.tool_number))
        tc, _ = bridge.create_tool_controller(self.doc, asm, tool, values, toolbit=toolbit, label="TC: %s" % name)
        job.Proxy.addToolController(tc)
        op, ignored = opsmod.create_operation(job, kind, name, tc, base=base, params=params)
        job.Proxy.addOperation(op)
        if kind == "threadmill" and not any(subs for _o, subs in (base or [])):
            try:
                params, kept, others = opsmod.fit_thread_to_holes(op, tool, params)
            except Exception:  # aucun trou à fileter : ne rien laisser dans le job
                job.Operations.Group = [o for o in job.Operations.Group if o.Name != op.Name]
                job.Tools.Group = [t for t in job.Tools.Group if t.Name != tc.Name]
                for obj in (op, tc, toolbit):
                    self.doc.removeObject(obj.Name)
                raise
            if kept:
                bit_warnings = list(bit_warnings) + [Msg("Thread {name} on the {n} hole(s) drilled for it", name=params["ThreadName"], n=kept)]
                if others:
                    bit_warnings.append(Msg("Holes of other diameters left out of the thread milling: {d} mm",
                                            d=", ".join("%.2f" % d for d in others)))
        reg = self.registry
        record = {
            "kind": kind,
            "label": name,
            "order": len(reg),
            "assembly_id": asm.id,
            "tool_id": tool.id,
            "holder_id": holder.id if holder else None,
            "preset_id": preset.id,
            "values": values,
            "tool_controller": tc.Name,
            "toolbit": toolbit.Name,
            "params": _jsonable(params),
            "ignored_params": ignored,
            "warnings": bit_warnings,
            "index_deg": index_deg,
        }
        reg[op.Name] = record
        self._save_registry(reg)
        if index_deg is not None or self.index_angles():
            indexing.sync(self)
            self._renumber()
        return op, record

    def add_wrapped_engraving(self, name, assembly_id, preset_id, base, depth, step_down, safe_margin=5.0):
        """4e axe continu : gravure des contours d'un dessin déroulé, enroulée sur le brut rond (G93).

        ``base`` : ``[(objet, sous-éléments)]`` du dessin dans le repère déroulé (X le long de l'axe,
        Y = longueur d'arc, Y 0 à A 0) ; ``depth`` < 0 sous la surface. Retourne ``(op, record)``.
        """
        import Path.Op.Custom as Custom

        indexing.check_machine(self.machine)
        wrapmod.check_drawing(base)  # modèle 3D ou dessin démesuré : refusé avant de créer quoi que ce soit
        wrapmod.allow_job_without_model()
        job = self.job
        asm, tool, holder = self.library.resolve_assembly(assembly_id)
        preset = tool.preset(preset_id)
        values = preset.resolve(tool)
        toolbit, bit_warnings = bridge.create_toolbit(self.doc, tool, label="%s (T%d)" % (tool.name, asm.output.tool_number))
        tc, _ = bridge.create_tool_controller(self.doc, asm, tool, values, toolbit=toolbit, label="TC: %s" % name)
        job.Proxy.addToolController(tc)
        previous = FreeCAD.ActiveDocument
        FreeCAD.setActiveDocument(self.doc.Name)
        try:
            op = Custom.Create(wrapmod.WRAP_PREFIX, parentJob=job)
        finally:
            if previous is not None and previous.Name != self.doc.Name:
                FreeCAD.setActiveDocument(previous.Name)
        op.Label = name
        op.ToolController = tc
        op.Source = "Text"
        if FreeCAD.GuiUp and op.ViewObject is not None:
            op.ViewObject.Visibility = False  # la vue des parcours ignore A : l'aperçu « (preview) » le remplace
        reg = self.registry
        record = {
            "kind": wrapmod.KIND,
            "label": name,
            "order": len(reg),
            "assembly_id": asm.id,
            "tool_id": tool.id,
            "holder_id": holder.id if holder else None,
            "preset_id": preset.id,
            "values": values,
            "tool_controller": tc.Name,
            "toolbit": toolbit.Name,
            "params": {"depth": float(depth), "step_down": float(step_down), "safe_margin": float(safe_margin)},
            "wrap_base": [[obj.Name, list(subs)] for obj, subs in base],
            "ignored_params": [],
            "warnings": bit_warnings,
            "index_deg": None,
        }
        reg[op.Name] = record
        self._save_registry(reg)
        try:
            self._generate_wrap(op)
        except Exception:
            self.remove_operation(op)
            raise
        indexing.sync(self)
        self._renumber()
        return op, self.registry[op.Name]

    def update_wrapped_engraving(self, op, depth=None, step_down=None, safe_margin=None, assembly_id=None,
                                 preset_id=None, base=None):
        """Nouveaux réglages, outil (``assembly_id``, ``preset_id``) ou dessin (``base``) puis calcul ; s'il échoue,
        l'opération d'avant est remise (le parcours n'a pas changé)."""
        if base is not None:
            wrapmod.check_drawing(base)

        def change(rec):
            for key, value in (("depth", depth), ("step_down", step_down), ("safe_margin", safe_margin)):
                if value is not None:
                    rec["params"][key] = float(value)
            if base is not None:
                rec["wrap_base"] = [[obj.Name, list(subs)] for obj, subs in base]

        self.edit_wrap_operation(op, assembly_id, preset_id, change, lambda: self._generate_wrap(op))

    def edit_wrap_operation(self, op, assembly_id, preset_id, change, compute):
        """Modifie une opération enroulée ou 4 axes déjà calculée : outil et préréglage (s'ils changent), puis
        ``change(record)`` et ``compute()`` ; si l'un échoue, l'outil, le contrôleur d'outil (surcharges d'avance
        comprises) et l'enregistrement d'avant sont remis, et l'erreur repart. Retourne ce que rend ``compute``."""
        import copy

        old = copy.deepcopy(self.registry[op.Name])
        retool = bool(assembly_id and preset_id) and (assembly_id, preset_id) != (old["assembly_id"],
                                                                                  old["preset_id"])
        try:
            if retool:
                self.change_operation_tool(op, assembly_id, preset_id)
            reg = self.registry
            change(reg[op.Name])
            self._save_registry(reg)
            return compute()
        except Exception:
            if retool:
                new = self.change_operation_tool(op, old["assembly_id"], old["preset_id"])
                old["tool_controller"], old["toolbit"] = new["tool_controller"], new["toolbit"]
            reg = self.registry
            reg[op.Name] = old
            self._save_registry(reg)
            if retool and old.get("overrides"):
                self.set_operation_feeds(op, {})  # remet les surcharges d'avant dans le contrôleur d'outil
            raise

    def _generate_wrap(self, op):
        """(Re)calcule le G-code enroulé depuis le dessin, le brut rond et le profil machine."""
        reg = self.registry
        rec = reg[op.Name]
        if rec["kind"] != wrapmod.KIND:  # contour, poche et finition 3D enroulés
            from . import rotary
            return rotary.generate(self, op)[0]
        p = rec["params"]
        cy, cz, sign = indexing.check_machine(self.machine)
        radius = wrapmod.radius_of_stock(self.job)
        wrapmod.check_stock_axis(self.job, (cy, cz))
        wrapmod.check_depth(p["depth"], radius)
        wrapmod.allow_job_without_model()
        base = []
        for name, subs in rec["wrap_base"]:
            obj = self.doc.getObject(name)
            if obj is None:
                raise UserError("wrapped engraving {op}: drawing object {name} not found", op=op.Label, name=name)
            base.append((obj, subs))
        wires = wrapmod.drawing_wires(base)
        # largeur réellement coupée à la profondeur finale (une V de 12,7 mm ne coupe que 0,3 mm à 0,5 mm)
        reach = wrapmod.engrave_reach(self.library.tool(rec["tool_id"]), p["depth"])
        warnings = wrapmod.check_layout(wires, radius, wrapmod.stock_x_range(self.job), reach)
        rec["drawing_fp"] = wrapmod.drawing_fingerprint(self, rec)
        moves = wrapmod.flat_engrave_moves(wires, p["depth"], p["step_down"], p["safe_margin"])
        rotary = _rotary()
        zones, _notes = rotary.keepout_zones(self.machine, wrapmod.stock_x_range(self.job), radius)
        moves = rotary._clear_entry(moves, zones, radius, p["safe_margin"])
        values = rec["values"]
        lines = wrapmod.wrap_moves(moves, radius, (cy, cz), sign, values["feed_mm_min"], values["plunge_feed_mm_min"],
                                   self.machine.rotary.max_feed_deg_min)
        op.Gcode = wrapmod.path_gcode(lines)
        self._wrap_preview(op, wrapmod.preview_polylines(moves, radius, (cy, cz)))
        wrapmod.store_layout_warnings(rec, warnings)
        self._save_registry(reg)
        self.doc.recompute()
        return lines

    def _wrap_failed(self, op, exc):
        """Opération enroulée dont le dessin est refusé (``wrap.DrawingRefused``) : parcours vidé (état « en
        échec »), aperçu retiré, raison traduite dans ses avertissements ; les autres opérations sont calculées."""
        op.Gcode = []
        if self.doc.getObject(op.Name + "_Preview") is not None:
            self.doc.removeObject(op.Name + "_Preview")
        reg = self.registry
        if op.Name in reg:
            reg[op.Name]["warnings"] = [tr_msg(exc)]
            reg[op.Name]["failure_warning"] = reg[op.Name]["warnings"][0]  # retiré au prochain calcul réussi
            reg[op.Name].pop("layout_msgs", None)
            reg[op.Name].pop("drawing_fp", None)  # sans empreinte : recalculé à l'export
            self._save_registry(reg)
        FreeCAD.Console.PrintWarning("CAM2027: %s: %s\n" % (op.Label, tr_msg(exc)))
        from . import autorecompute

        autorecompute.hold(self, [op])  # jamais relancée seule aussitôt (processus de calcul tué, refus...)

    def _wrap_preview(self, op, polylines):
        """Objet d'aperçu (hors job) : trajet réel de la fraise autour de la pièce."""
        import Part

        name = op.Name + "_Preview"
        obj = self.doc.getObject(name) or self.doc.addObject("Part::Feature", name)
        obj.Label = tr("{name} (preview)", name=op.Label)
        obj.Shape = Part.Compound([Part.makePolygon(pts) for pts in polylines]) if polylines else Part.Shape()
        if FreeCAD.GuiUp and obj.ViewObject is not None:
            obj.ViewObject.LineColor = (0.2, 0.55, 1.0)
            obj.ViewObject.LineWidth = 2.0
            if "OnTopWhenSelected" in obj.ViewObject.PropertiesList:  # le trajet est sous la surface
                obj.ViewObject.OnTopWhenSelected = "Enabled"
        return obj

    def add_flat_clearing(self, vcarve_op, assembly_id, preset_id, name=None, params=None):
        """Fond plat d'un V-carving limité en profondeur (« flat depth » d'Aspire), deux opérations placées
        juste avant le V-carving :

        1. poche 2D à la profondeur finale avec la fraise plate ``assembly_id`` dans la zone plate
           (face décalée vers l'intérieur de la portée du V-bit) ;
        2. contour de la zone plate suivi par le V-bit du V-carving à cette profondeur : ses flancs
           taillent les parois jusqu'au bord (le V-carving limité ne suit que l'axe médian).

        Retourne ``(poche, contour)``."""
        from . import inlay

        vcarve_op = dressupmod.base_operation(vcarve_op)
        reg = self.registry
        vrec = reg.get(vcarve_op.Name)
        if not vrec or vrec["kind"] != "vcarve":
            raise UserError("flat depth clearing applies to a V-carve operation")
        start = float(vcarve_op.StartDepth.getValueAs("mm"))
        final = float(vcarve_op.FinalDepth.getValueAs("mm"))
        depth = start - final
        if depth <= 1e-6:
            raise UserError("the V-carve has no depth limit (final depth = start depth)")
        reach = inlay.vbit_reach(self.library.tool(vrec["tool_id"]), depth)
        faces = inlay.flat_area(inlay.operation_faces(vcarve_op), reach)
        if not faces:
            raise UserError("no flat area: the V-bit reaches {d:.2f} mm everywhere in this shape", d=depth)
        import Part

        area = self.doc.getObject(vcarve_op.Name + inlay.FLAT_SUFFIX)             or self.doc.addObject("Part::Feature", vcarve_op.Name + inlay.FLAT_SUFFIX)
        area.Label = tr("{name} (flat area)", name=vcarve_op.Label)
        area.Shape = Part.Compound(faces) if len(faces) > 1 else faces[0]
        if FreeCAD.GuiUp and area.ViewObject is not None:
            area.ViewObject.Visibility = False
        label = name or vcarve_op.Label
        values = {"StartDepth": start, "FinalDepth": final, "StepOver": 40, "StepDown": depth}
        values.update(params or {})
        pocket, _r1 = self.add_operation("offsetpocket", tr("{name} - flat", name=label), assembly_id, preset_id,
                                         base=[(area, ["Face%d" % (i + 1) for i in range(len(area.Shape.Faces))])],
                                         params=values)
        outline, _r2 = self.add_operation("engrave", tr("{name} - flat outline", name=label), vrec["assembly_id"],
                                          vrec["preset_id"],
                                          base=[(area, ["Edge%d" % (i + 1) for i in range(len(area.Shape.Edges))])],
                                          params={"StartDepth": start, "FinalDepth": final, "StepDown": depth})
        corners = self._vcarve_corners(vcarve_op, vrec, tr("{name} - sharp corners", name=label), start, depth)
        reg = self.registry
        for op in (pocket, outline, corners):
            if op is not None:
                reg[op.Name]["flat_for"] = vcarve_op.Name
                reg[op.Name]["flat_reach"] = reach
        self._save_registry(reg)
        for op in (pocket, outline, corners):  # avant le V-carving, dans cet ordre
            if op is None:
                continue
            group = [o for o in self.job.Operations.Group if not indexing.is_index_op(o)]
            self.move_operation(op, group.index(dressupmod.top_of(self.job, vcarve_op)) - group.index(op))
        return pocket, outline, corners

    def _vcarve_corners(self, vcarve_op, vrec, label, z_top, depth):
        """Angles vifs d'un V-carving limité (le V-carving de FreeCAD les laisse trop peu profonds) :
        opération « Custom » avec le V-bit du V-carving ; None s'il n'y a aucun angle saillant."""
        import Path.Op.Custom as Custom
        from . import inlay

        tool = self.library.tool(vrec["tool_id"])
        spurs = [s for f in inlay.operation_faces(vcarve_op) for s in inlay.corner_spurs(f, tool, depth)]
        if not spurs:
            return None
        safe = float(vcarve_op.SafeHeight.getValueAs("mm"))
        values = vrec["values"]
        previous = FreeCAD.ActiveDocument
        FreeCAD.setActiveDocument(self.doc.Name)
        try:
            op = Custom.Create(inlay.CORNERS_PREFIX, parentJob=self.job)
        finally:
            if previous is not None and previous.Name != self.doc.Name:
                FreeCAD.setActiveDocument(previous.Name)
        op.Label = label
        op.ToolController = vcarve_op.ToolController  # même outil : pas de changement d'outil
        op.Source = "Text"
        op.Gcode = inlay.spur_gcode(spurs, z_top, depth, safe, values["feed_mm_min"], values["plunge_feed_mm_min"])
        reg = self.registry
        rec = dict(vrec)
        rec.update(kind=inlay.CORNERS_KIND, label=label, order=len(reg), params={"corners": len(spurs)},
                   ignored_params=[], warnings=[], tool_controller=None, toolbit=None, index_deg=None)
        reg[op.Name] = rec
        self._save_registry(reg)
        self.doc.recompute()
        return op

    def create_inlay(self, drawing, vbit_assembly_id, vbit_preset_id, flat_assembly_id, flat_preset_id,
                     female_depth, male_start_depth, male_flat_depth, margin=None, male_thickness=12.0,
                     name=None):
        """Incrustation en V (mâle / femelle) d'un dessin fermé du projet (flux 2D, panneau).

        Femelle (ce projet) : V-carving de la forme à ``female_depth`` + fond plat. Mâle : **nouveau
        projet** (autre planche) avec le dessin miroir réduit de la profondeur de départ, zone autour
        taillée en V à ``male_flat_depth`` + fond plat. Retourne un dict : opérations femelles, projet
        mâle et ses opérations, jeux attendus (colle au fond, écart entre planches), notes.
        """
        from . import inlay

        gaps = inlay.check_inlay_depths(female_depth, male_start_depth, male_flat_depth)
        _asm, vbit, _h = self.library.resolve_assembly(vbit_assembly_id)
        label = name or drawing.Label
        notes = []
        face_clone = self.drawing_clone(drawing, face=True)
        source_face = face_clone.Shape.Faces[0]
        if margin is None:
            # la bande autour du bouchon doit recevoir la fraise plate entre les deux flancs en V
            _fa, flat_tool, _fh = self.library.resolve_assembly(flat_assembly_id)
            margin = 2 * inlay.vbit_reach(vbit, male_flat_depth) + flat_tool.geometry.diameter + 3.0
        # [C2] avant toute opération femelle : un refus (forme qui disparaît) ne laisse rien derrière lui
        outline, mirror_x = inlay.male_outline(source_face, vbit, male_start_depth, margin)
        fv, _r = self.add_operation("vcarve", tr("{name} - female V-carve", name=label), vbit_assembly_id, vbit_preset_id,
                                    base=[(face_clone, ["Face1"])],
                                    params={"StartDepth": 0.0, "FinalDepth": -float(female_depth)})
        female = [fv]
        try:
            female[:0] = [o for o in self.add_flat_clearing(fv, flat_assembly_id, flat_preset_id) if o is not None]
        except ValueError as exc:
            notes.append(Msg("female: {why}", why=exc))
        male = Project.create(tr("{name} - male", name=label), self.library, self.machine)
        mobj = male.doc.addObject("Part::Feature", "InlayMale")
        mobj.Label = tr("{name} (male, mirrored)", name=label)
        mobj.Shape = outline
        male.doc.recompute()
        male.create_sheet_job([mobj], thickness=male_thickness, margin=5.0)
        mclone = male.drawing_clone(mobj, face=True)
        # [C2] toutes les faces : un dessin troué (anneau) donne la bande autour du bouchon et le disque du trou,
        # tous deux à tailler (seule la première laissait le centre du bouchon plein)
        mv, _r = male.add_operation("vcarve", tr("{name} - male V-carve", name=label), vbit_assembly_id, vbit_preset_id,
                                    base=[(mclone, ["Face%d" % (i + 1) for i in range(len(mclone.Shape.Faces))])],
                                    params={"StartDepth": 0.0, "FinalDepth": -float(male_flat_depth)})
        male_ops = [mv]
        try:
            male_ops[:0] = [o for o in male.add_flat_clearing(mv, flat_assembly_id, flat_preset_id) if o is not None]
        except ValueError as exc:
            notes.append(Msg("male: {why}", why=exc))
        return {"female_ops": female, "male_project": male, "male_ops": male_ops, "mirror_x": mirror_x,
                "notes": notes, **gaps}

    def nest_drawings(self, drawings, sheet_width, sheet_length, spacing=5.0, margin=10.0, rotate=True, copies=None,
                      true_shape=True, angle_step=15.0, max_sheets=1, grain=None, groups=None):
        """Imbrication des dessins 2D sur un panneau ``sheet_width × sheet_length`` (origine 0, 0), avant
        « Brut et montage > panneau ». ``copies`` : ``{objet: nombre}`` (copies créées). Les dessins placés
        sont déplacés ; ceux qui ne tiennent pas restent où ils sont et sont rapportés.

        ``true_shape`` : silhouettes réelles (rotations par pas de ``angle_step`` si ``rotate``), sinon rectangles
        englobants (rotation de 90°). ``max_sheets`` > 1 : les panneaux suivants sont posés à droite du premier,
        à ``nesting.SHEET_GAP`` mm ; le job reprend le premier.

        [C4] ``grain`` : ``{dessin: "x" / "y"}`` sens du fil (0 / 180° ou 90 / 270°) ; ``groups`` : listes de dessins
        placés ensemble comme une seule pièce. Par défaut, lus sur les dessins (``nesting.set_nest_options``) ; les
        copies gardent le sens du fil de leur dessin, chacune seule.

        Retourne un dict : placés ``[(libellé, x, y, angle)]``, non placés, taux d'utilisation, panneaux."""
        from . import nesting

        if self.has_job:
            raise UserError("nesting must be done before the sheet job is created")
        objs = []
        for obj in drawings:
            objs.append(obj)
            for k in range(2, int((copies or {}).get(obj, 1)) + 1):
                dup = self.doc.addObject("Part::Feature", obj.Name + "_Copy")
                dup.Shape = obj.Shape.copy()
                dup.Label = "%s (%d)" % (obj.Label, k)
                nesting.set_nest_options(dup, nesting.grain_of(obj, grain))  # [C4] même fil, sans le groupe
                objs.append(dup)
        self.doc.recompute()
        report = {"placed": [], "unplaced": [], "sheet": (sheet_width, sheet_length), "sheet_of": {}}
        used = 0.0
        width, length = sheet_width - 2 * margin, sheet_length - 2 * margin
        units = nesting.units(objs, grain, groups)  # [C4] sens du fil, pièces gardées ensemble
        members = dict((key, m) for key, m, _a in units)
        if true_shape:
            items = [(key, nesting.unit_face(m)) for key, m, _a in units]
            allowed = dict((key, a) for key, _m, a in units if a is not None)
            placed, unplaced, res = nesting.shape_pack(items, width, length, spacing,
                                                       angle_step if rotate else 0.0, max_sheets, allowed=allowed)
            report["resolution"] = res
        else:
            items = []
            for key, m, a in units:
                bb = m[0].Shape.BoundBox
                for o in m[1:]:
                    bb.add(o.Shape.BoundBox)
                rots = None if a is None else tuple(sorted({angle % 180.0 > 45.0 for angle in a}))
                items.append((key, bb.XLength, bb.YLength, rots))
            placed, unplaced = nesting.skyline_pack(items, width, length, spacing, rotate)
        sheets = 1
        placed_names = set()
        for key, m, _a in units:
            if key not in placed:
                report["unplaced"].extend(o.Label for o in m)
                continue
            placed_names.update(o.Name for o in m)
            if true_shape:
                sheet, angle, dx, dy = placed[key]
                shift = sheet * (sheet_width + nesting.SHEET_GAP)
                for o in m:
                    nesting.place_shape(o, angle, margin + dx + shift, margin + dy)
                    report["sheet_of"][o.Label] = sheet
                sheets = max(sheets, sheet + 1)
            else:
                x, y, rot = placed[key]
                nesting.move_group_to(m, margin + x, margin + y, rot)
                angle = 90.0 if rot else 0.0
            for o in m:
                bb = o.Shape.BoundBox
                report["placed"].append((o.Label, bb.XMin, bb.YMin, angle))
                used += nesting.outline_area(o)
        if "NestedSheet" not in self.info.PropertiesList:
            self.info.addProperty("App::PropertyString", "NestedSheet", "CAM2027", "Sheet chosen when nesting (JSON)")
        self.info.NestedSheet = json.dumps([0.0, 0.0, float(sheet_width), float(sheet_length)])
        self.doc.recompute()
        report["sheets"] = sheets
        report["utilization"] = used / (sheets * sheet_width * sheet_length)
        report["objects"] = [o for o in objs if o.Name in placed_names]
        report["groups"] = [[o.Label for o in m] for m in members.values() if len(m) > 1]
        return report

    def material_check(self, resolution=None, tolerance=0.02, start_zmap=None):
        """Simulation d'enlèvement de matière (Z-map, 3 axes) et comparaison avec la pièce.

        Retourne un dict : volume enlevé, entaille maximale (et position), reste maximal / moyen,
        rapides dans la matière, opérations simulées / non simulées (avec la raison), approximations.
        La carte calculée reste dans ``self.last_zmap`` (affichage). ``start_zmap`` : carte de départ (face B
        d'un recto-verso) ; ``False`` = brut neuf même en recto-verso.
        """
        from . import sim
        from . import twosided

        resolution = resolution or jobsetup.project_resolution(self)  # « Dimensions du brut »
        if start_zmap is None and twosided.is_two_sided(self):
            return twosided.material_check(self, resolution, tolerance)

        if getattr(self.job.Stock, "Radius", None) is not None:  # [C4] brut rond : carte de rayon (4e axe)
            from . import sim_rotary
            return sim_rotary.material_check(self, resolution, tolerance)
        resolution = resolution or jobsetup.project_resolution(self) or sim.DEFAULT_RESOLUTION
        self.compute()
        zmap = start_zmap or sim.ZMap.from_bounds(self.stock_bounds(), resolution)
        simulated, skipped, approximations = [], [], []
        from . import stock as stockmod

        boxes = [(c.Label, c.Shape.BoundBox) for c in stockmod.clamps(self.doc) if getattr(c, "Shape", None)] \
            + keepout.zone_boxes(self.doc)
        events = []  # (type, opération, n° de commande, position, valeur)
        no_holder = []
        bones = []  # os des dogbones : ((x0, y0), (x1, y1), rayon de la fraise)
        cutters = []  # formes de fraise simulées : coins intérieurs hors de leur portée comptés à part
        # [C159] job dessin 2D : le panneau est le brut, pas la pièce ; seule une coupe hors de la région du dessin
        # de son opération est une entaille
        panel = sheetmod.job_panel(self.job)
        intended = None if panel is None else sim._np().zeros((zmap.nx, zmap.ny), dtype=bool)
        for obj, base, rec, asm, tool, holder, profile, segments in self.cut_operations(skipped, approximations):
            before = None if panel is None else zmap.top.copy()
            envelope = sim.Envelope.from_assembly(asm, tool, holder)
            shape = (profile.kind, profile.radius, profile.corner_radius, profile.tip_radius, profile.included_angle_deg)
            if shape not in [s for s, _p in cutters]:
                cutters.append((shape, profile))
            if holder is None:
                no_holder.append(obj.Label)
            seen = set()
            # filetage dans la matière (trou pas encore percé) : un seul message qui dit quoi faire
            threading = rec.get("kind") == "threadmill"
            if getattr(base, "Dogbones", False) is True or any(dressupmod.dressup_kind(d) == "dogbone" for d in dressupmod.dressup_chain(obj)):
                bones += [(a, b, profile.radius) for a, b in sim.bone_moves(segments, profile.radius)]
            top_max = float(zmap.top.max())  # la matière ne fait que baisser pendant l'opération
            clamp_top = max([bb.ZMax for _n, bb in boxes] or [-float("inf")])
            def excess_events(p0, p1, index, z_low):
                # avant d'enlever la matière de ce mouvement : ce qui est devant la fraise est encore là
                for lo, _hi, r, role in envelope.parts:
                    if role == "cutter" or (role, "material") in seen or z_low + lo >= top_max:
                        continue
                    excess, at = sim.material_excess(zmap, p0, p1, r, lo)
                    if excess > tolerance + 0.03:
                        seen.add((role, "material"))
                        if not threading:
                            events.append(("holder" if role == "holder" else "flute_length", obj.Label, index, at, excess))
                        elif "undrilled" not in seen:
                            events.append(("undrilled", obj.Label, index, at, excess))
                            seen.add("undrilled")

            def sweep_one(rapid, p0, p1, index):
                before = zmap.rapid_hits
                zmap.sweep(p0, p1, profile, rapid=rapid)
                if zmap.rapid_hits > before and "rapid" not in seen and not (threading and "undrilled" in seen):
                    events.append(("undrilled" if threading else "rapid", obj.Label, index, tuple(p1), 0.0))
                    seen.add("undrilled" if threading else "rapid")

            pending = []  # mouvements en attente : balayés par paquets vectorisés

            def flush():
                if not pending:
                    return
                np = sim._np()
                P0 = np.array([q[0] for q in pending], dtype=float)
                P1 = np.array([q[1] for q in pending], dtype=float)
                rapids = np.array([q[3] for q in pending], dtype=bool)
                # pré-contrôles sur l'état avant le paquet (queue / porte-outil dans la matière, rapides dans
                # la matière) : la matière ne fait que baisser, donc rien ici = rien en séquentiel ; sinon
                # le paquet est repris en séquentiel (queue / porte-outil, rare) ou jusqu'au rapide signalé
                parts = [(lo, r, role) for lo, _hi, r, role in envelope.parts
                         if role != "cutter" and (role, "material") not in seen
                         and float(np.minimum(P0[:, 2], P1[:, 2]).min()) + lo < top_max]
                for lo, r, _role in parts:
                    # queue et porte-outil : disques plats quel que soit le profil de la fraise
                    if zmap.excess_any(P0, P1, r, lo, tolerance + 0.03, True):
                        for q0, q1, idx, rapid in pending:
                            excess_events(q0, q1, idx, min(q0[2], q1[2]))
                            sweep_one(rapid, q0, q1, idx)
                        del pending[:]
                        return
                sel = np.nonzero(rapids)[0]
                flagged = []  # rapides à vérifier sur l'état réel, dans l'ordre
                if len(sel):
                    R0, R1 = P0[sel], P1[sel]
                    for start, stop in sim.chunk_bounds(R0, R1, zmap.res, profile.radius):
                        hits = zmap.rapid_hits_many(R0[start:stop], R1[start:stop], profile)
                        flagged.extend(sel[start:stop][hits].tolist())
                cursor = 0
                for m in flagged:
                    zmap.sweep_arrays(P0[cursor:m], P1[cursor:m], profile)  # ce qui le précède, d'un coup
                    q0, q1, idx, _rapid = pending[m]
                    sweep_one(True, q0, q1, idx)  # lui seul, sur l'état réel
                    cursor = m + 1
                zmap.sweep_arrays(P0[cursor:], P1[cursor:], profile)
                del pending[:]

            level = None  # Z des mouvements de coupe horizontaux en attente (fraise plate)
            level_end = 0  # fin, dans ``pending``, de la dernière coupe horizontale du niveau en attente
            for rapid, p0, p1, index in segments:
                z_low = min(p0[2], p1[2])
                for name, role, depth, at in (sim.clamp_contacts(p0, p1, envelope, boxes) if z_low < clamp_top else ()):
                    if ("clamp", name) not in seen:
                        events.append(("clamp", obj.Label, index, at, depth, name, role))
                        seen.add(("clamp", name))
                if not rapid and profile.kind == "flat" and p0[2] == p1[2]:
                    # un paquet par niveau de profondeur : les liaisons rapides et la queue du niveau suivant
                    # trouvent alors le niveau précédent déjà usiné dans l'état d'avant le paquet (sinon le
                    # pré-contrôle renvoie le paquet au séquentiel). Les plongées et pentes entre deux niveaux
                    # ne comptent pas ; un niveau minuscule rejoint le suivant.
                    if level is not None and p0[2] != level and len(pending) >= LEVEL_BATCH_MIN:
                        # pentes et plongées après la dernière coupe du niveau (rampe d'hélice vers le suivant) :
                        # dans le paquet du niveau suivant, avec le tour plat du fond qui les couvre
                        # (``sim.drop_dominated``)
                        tail = pending[level_end:]
                        del pending[level_end:]
                        flush()
                        pending.extend(tail)
                    level = p0[2]
                    level_end = len(pending) + 1
                pending.append((p0, p1, index, rapid))
                if len(pending) >= PENDING_SEGMENTS:
                    flush()
            flush()
            simulated.append(obj.Label)
            if panel is not None:
                # portée : la fraise suit le tracé à un rayon, entrée / sortie en arc comprises (rayon ``LeadRadius``,
                # celui de la fraise par défaut) : 2 r + 2 R du tracé (+ marge)
                lead = getattr(base, "LeadRadius", 0.0)
                lead = max(profile.radius, float(getattr(lead, "Value", lead) or 0.0))
                zone = None
                if not any(dressupmod.dressup_kind(d) in ("pattern", "leads") for d in dressupmod.dressup_chain(obj)):
                    zone = sheetmod.cut_zone(zmap, base, 2.0 * profile.radius + 2.0 * lead + max(1.0, 2.0 * zmap.res))
                # pas sur un dessin (surfaçage du panneau, pièce 3D) ou recopiée / prolongée ailleurs par un habillage
                # (motif, entrées-sorties) : ce qu'elle coupe est voulu
                intended |= (zmap.top < before - tolerance) if zone is None else zone
        if panel is not None:
            np = sim._np()
            bb = panel.Shape.BoundBox
            on_panel = ((zmap.xs >= bb.XMin)[:, None] & (zmap.xs <= bb.XMax)[:, None]
                        & (zmap.ys >= bb.YMin)[None, :] & (zmap.ys <= bb.YMax)[None, :])
            low = np.where(on_panel & ~intended, bb.ZMax, -np.inf)
            report = sim.compare(zmap, low, tolerance)
            # pas de surface de pièce : ni reste ni coins à mesurer
            report.update(part_cells=0, leftover_max=0.0, leftover_mean=0.0, leftover_at=None, drawing=True,
                          dogbone_overcut={"bones": len(bones), "max": 0.0, "cells": 0, "at": None})
        else:
            heights, low = sim.model_heights(zmap, [o.Shape for o in self.job.Model.Group if getattr(o, "Shape", None)],
                                             lateral=sim.WALL_TOLERANCE)
            self._thread_the_holes(zmap, heights)
            self._thread_the_holes(zmap, low)
            # entailles vérifiées en 3D : vraie pénétration au lieu de la hauteur de paroi (trous filetés déjà
            # écartés : ils ne sont plus candidats)
            low = sim.refine_gouges(zmap, [o.Shape for o in self.job.Model.Group if getattr(o, "Shape", None)], low, tolerance)
            # dépassement voulu des dogbones (r·(1 - 1/√2) dans un angle droit) : zone des os hors des entailles,
            # signalé à part
            overcut = {"gouge_max": 0.0, "gouge_cells": 0, "gouge_at": None}
            if bones:
                np = sim._np()
                bone_zone = sim.bone_mask(zmap, bones)
                overcut = sim.compare(zmap, heights, tolerance, gouge_heights=np.where(bone_zone, low, -np.inf))
                low = np.where(bone_zone, -np.inf, low)
            # [C090] coins intérieurs plus serrés que la fraise : matière impossible à enlever, signalée à part
            reachable = sim.reachable_heights(zmap, heights, [p for _s, p in cutters]) if cutters else None
            report = sim.compare(zmap, heights, tolerance, gouge_heights=low, reachable=reachable)
            report["dogbone_overcut"] = {"bones": len(bones), "max": overcut["gouge_max"], "cells": overcut["gouge_cells"],
                                         "at": overcut["gouge_at"]}
        checked = bool(simulated)
        not_run = [label for label, _r in skipped]

        def status(kind, extra_unchecked=()):
            if any(e[0] == kind or (e[0] == "undrilled" and kind in ("rapid", "flute_length")) for e in events):
                return "collision"
            if not checked or extra_unchecked or not_run:
                return "not_checked"
            return "ok"

        report["collisions"] = {
            "events": events,
            "flute_length": status("flute_length"),
            "holder": status("holder", no_holder),
            "clamps": status("clamp", () if boxes else ("no clamp",)),
            "rapids": status("rapid"),
            "no_holder": no_holder,
            "clamps_defined": [name for name, _bb in boxes],
            "not_run": not_run,
        }
        report.update(removed_volume=zmap.removed_volume(), rapid_hits=zmap.rapid_hits,
                      rapid_hit_at=zmap.rapid_hit_at, simulated=simulated, skipped=skipped,
                      approximations=approximations, resolution=resolution, tolerance=tolerance,
                      cells=(zmap.nx, zmap.ny))
        self.last_zmap = zmap
        self.last_heights = low  # affichage des entailles (gouge_mask)
        self._store_check(report)
        return report

    def cut_operations(self, skipped, approximations):
        """Opérations que le contrôle matière 3 axes balaye, dans l'ordre du job (aussi la simulation animée) :
        ``(obj, base, rec, asm, tool, holder, profile, segments)``, ``segments`` = ``sim.path_segments`` (numéro de
        commande compris ; cycles de perçage développés), enchaînés d'une opération à la suivante (position perdue
        après une opération sur A ou un palpage). Les opérations sautées vont dans ``skipped`` (libellé, raison),
        les fraises approchées dans ``approximations`` ; les opérations désactivées et les index sont ignorés."""
        from . import sim

        pos = None
        for obj in self.operations():
            if indexing.is_index_op(obj):
                continue
            base = dressupmod.base_operation(obj)
            if getattr(base, "Active", True) is False:
                continue
            rec = self.registry.get(base.Name) or {}
            if wrapmod.is_wrap_op(obj):
                skipped.append((obj.Label, Msg("uses the A axis (wrapped)")))
                pos = None
                continue
            if rec.get("index_deg") not in (None, 0, 0.0):
                skipped.append((obj.Label, Msg("indexed at A{a:g}", a=rec["index_deg"])))
                pos = None
                continue
            if rec.get("kind") == "probe":  # palpage : aucune coupe, position inconnue ensuite
                skipped.append((obj.Label, Msg("probing (no cut)")))
                pos = None
                continue
            if not rec.get("tool_id"):
                skipped.append((obj.Label, Msg("unknown tool")))
                continue
            asm, tool, holder = self.library.resolve_assembly(rec["assembly_id"])
            profile, note = sim.ToolProfile.from_library_tool(tool)
            if note:
                approximations.append((obj.Label, note))
            commands = obj.Path.Commands
            if rec.get("kind") == "drilling" and holesmod.has_cycles(commands):  # cycles : mouvements équivalents
                commands = holesmod.expand_cycles(commands)
            segments, pos = sim.path_segments(commands, pos, with_index=True)
            yield obj, base, rec, asm, tool, holder, profile, segments

    def _thread_the_holes(self, zmap, heights):
        """La pièce montre l'avant-trou lisse : un filetage enlève forcément la matière jusqu'à son diamètre
        majeur. Les trous filetés sont creusés à ce diamètre dans la hauteur de référence (sinon chaque
        filet compte comme une entaille)."""
        import numpy as np

        for obj in self.operations():
            base = dressupmod.base_operation(obj)
            if (self.registry.get(base.Name) or {}).get("kind") != "threadmill" or not base.Active:
                continue
            r = float(base.MajorDiameter.Value) / 2.0 + zmap.res
            bottom = float(base.FinalDepth.Value)
            for b, subs in base.Base:
                for sub in subs:
                    c = compat26.hole_position(base, b, sub)  # (obj, base, sub), ou (base, sub) en 26
                    win = zmap._window(c.x - r, c.x + r, c.y - r, c.y + r)
                    if win is None:
                        continue
                    i0, i1, j0, j1, (X, Y) = win
                    inside = np.hypot(X - c.x, Y - c.y) <= r
                    block = heights[i0:i1, j0:j1]
                    block[inside] = np.minimum(block[inside], bottom)

    def _store_check(self, report):
        """Dernier contrôle matière / collisions, enregistré dans le document (chaque commande de l'interface
        relit le projet depuis le document : un attribut Python serait perdu)."""
        col = report["collisions"]
        data = {"fingerprint": self._paths_fingerprint(),
                "events": [[e[0], e[1], e[2], list(e[3]) if e[3] else None, e[4]] + list(e[5:]) for e in col["events"]],
                "status": {k: col[k] for k in ("flute_length", "holder", "clamps", "rapids")},
                "no_holder": col["no_holder"], "clamps_defined": col["clamps_defined"],
                "not_run": [str(x) for x in col["not_run"]],
                "gouge_max": report["gouge_max"], "gouge_at": list(report["gouge_at"]) if report["gouge_at"] else None,
                "tolerance": report["tolerance"], "rotary": bool(report.get("rotary")), "drawing": bool(report.get("drawing"))}
        if "MaterialCheck" not in self.info.PropertiesList:
            self.info.addProperty("App::PropertyString", "MaterialCheck", "CAM2027", "Last material / collision check (JSON)")
            self.info.setEditorMode("MaterialCheck", 1)
        self.info.MaterialCheck = json.dumps(data)

    def last_check(self):
        raw = getattr(self.info, "MaterialCheck", "")
        return json.loads(raw) if raw else None

    @staticmethod
    def unique_bodies(objects):
        """Corps sans doublon (même volume, même boîte, même centre : fichier importé deux fois)."""
        out = []
        for o in objects:
            s = o.Shape
            key = (s.Volume, s.BoundBox, s.CenterOfMass if s.Solids else None)
            dup = False
            for u in out:
                t = u.Shape
                if abs(t.Volume - key[0]) <= 1e-6 * max(1.0, abs(key[0])) and t.BoundBox.isValid() and \
                        key[1].isValid() and (t.BoundBox.Center - key[1].Center).Length < 1e-6 and \
                        abs(t.BoundBox.DiagonalLength - key[1].DiagonalLength) < 1e-6 and \
                        (key[2] is None or (t.CenterOfMass - key[2]).Length < 1e-6):
                    dup = True
                    break
            if not dup:
                out.append(o)
        return out

    def merge_models(self, objects, label=None):
        """Fusionne plusieurs corps en une seule pièce à usiner (assemblage empilé : sans cela, chaque corps
        est contourné jusqu'au fond du modèle, à travers les autres). Les corps d'origine sont masqués.

        Retourne None si la fusion ne donne pas un solide plausible (forme vide, volume perdu) : les corps
        restent alors séparés (une forme vide fait boucler le brut de FreeCAD jusqu'au plantage)."""
        shapes = [o.Shape for o in objects]
        try:
            fused = shapes[0].fuse(shapes[1:])
        except Exception:
            return None
        try:
            refined = fused.removeSplitter()
            if refined.isValid():
                fused = refined
        except Exception:
            pass
        biggest = max(s.Volume for s in shapes)
        if fused.isNull() or not fused.Solids or not fused.BoundBox.isValid() or fused.Volume < 0.5 * biggest:
            return None
        obj = self.doc.addObject("Part::Feature", "MergedPart")
        obj.Shape = fused
        obj.Label = label or Msg("{n} bodies merged", n=len(objects))
        if FreeCAD.GuiUp:
            for o in objects:
                if o.ViewObject is not None:
                    o.ViewObject.Visibility = False
        self.doc.recompute()
        return obj

    def _paths_fingerprint(self):
        """Empreinte des parcours actifs (un contrôle de collisions ne vaut que pour ces parcours-là)."""
        import hashlib

        from . import twosided

        h = hashlib.sha1()
        for obj in twosided.all_operations(self):  # recto-verso : le contrôle enchaîné vaut pour les deux faces
            base = dressupmod.base_operation(obj)
            h.update(obj.Name.encode())
            h.update(b"1" if getattr(base, "Active", True) else b"0")
            h.update(opsmod.path_digest(obj))
        return h.hexdigest()

    def collision_issues(self):
        """Contrôles d'export issus du dernier contrôle de collisions : erreur si collision ; « non vérifiable »
        si le contrôle n'a pas été lancé, si les parcours ont changé depuis, ou pour ce qu'il n'a pas pu contrôler."""
        last = self.last_check()
        if last is None or last["fingerprint"] != self._paths_fingerprint():
            return [("unverifiable", Msg("collisions not checked for these toolpaths: run Simulate > Material and collision check"))]
        col = dict(last["status"], events=last["events"], no_holder=last["no_holder"],
                   clamps_defined=last["clamps_defined"], not_run=last["not_run"])
        issues = []
        if last["gouge_max"] > last["tolerance"] and last["gouge_at"]:
            rep = last
            x, y, _z = rep["gouge_at"]
            if rep.get("drawing"):  # [C159] dessin 2D : coupe hors de la région de son dessin
                issues.append(("error", Msg("material check: the tool cuts {d:.2f} mm into the panel outside its drawing (worst at X {x:.1f} Y {y:.1f})",
                                            d=rep["gouge_max"], x=x, y=y)))
            else:
                issues.append(("error", Msg("material check: the tool cuts {d:.2f} mm into the part (worst at X {x:.1f} Y {y:.1f})",
                                            d=rep["gouge_max"], x=x, y=y)))
        for event in col["events"]:
            kind, label, index, at = event[0], event[1], event[2], event[3]
            where = "X%.2f Y%.2f Z%.2f" % tuple(at) if at else "?"
            what = {"flute_length": Msg("material above the flute length (shank rubbing)"),
                    "holder": Msg("tool holder touches the material"),
                    "clamp": Msg("collision with clamp {name} ({part})", name=event[5], part=Msg(event[6]))
                    if kind == "clamp" else "",
                    "rapid": Msg("rapid move into the material"),
                    "undrilled": Msg("thread milling in a hole that is not drilled: add a drilling operation at the tap drill size before it")}[kind]
            from .sim_rotary import is_warning

            issues.append(("warning" if is_warning(event) else "error",
                           Msg("{op}: {what}, command {n}, tip at {where}", op=label, what=what, n=index,
                               where=where)))
        for key, label in (("flute_length", Msg("flute length")), ("holder", Msg("tool holder")),
                           ("clamps", Msg("clamps")), ("rapids", Msg("rapid moves"))):
            if col[key] == "not_checked":
                reason = []
                if key == "holder" and col["no_holder"]:
                    reason.append(Msg("no holder in the assembly of {ops}", ops=", ".join(col["no_holder"])))
                if key == "clamps" and not col["clamps_defined"]:
                    reason.append(Msg("no clamp defined"))
                if col["not_run"]:
                    reason.append(Msg("not simulated: {ops}", ops=", ".join(col["not_run"])))
                issues.append(("unverifiable", Msg("{what} collisions not checked ({why})", what=label,
                                                   why=_JoinedMsg(reason) if reason else "-")))
        return issues

    def wrapped_operations(self):
        return [o for o in self.operations() if wrapmod.is_wrap_op(o)]

    def index_angles(self):
        """Angles A utilisés par les opérations (triés)."""
        return sorted({rec["index_deg"] for rec in self.registry.values() if rec.get("index_deg") is not None})

    def set_operation_index(self, op, index_deg):
        """Change l'angle d'index d'une opération existante dont la géométrie est sélectionnée."""
        op = dressupmod.base_operation(op)
        reg = self.registry
        rec = reg[op.Name]
        if index_deg is not None:
            index_deg = float(index_deg)
            indexing.check_machine(self.machine)
            indexing.check_angle(self.machine, index_deg)
        base = [(indexing.source_of_rotated(self.doc, o), list(subs)) for o, subs in (op.Base or [])]
        tool = self.library.tool(rec["tool_id"])
        if index_deg is not None and abs(index_deg) > 1e-9:
            base = indexing.index_base(self, rec["kind"], base, index_deg, tool.geometry.diameter)
        self.set_operation_base(op, base)
        indexing.purge_rotated(self.doc)  # copie de l'ancien angle qui ne sert plus
        rec["index_deg"] = index_deg
        self._save_registry(reg)
        indexing.sync(self)
        self._renumber()

    def operations(self):
        return list(self.job.Operations.Group)

    def operation_state(self, obj):
        """État de calcul normalisé de l'objet du groupe Operations (voir ``operations.compute_state``)."""
        if indexing.is_index_op(obj):
            return "computed" if obj.Path.Commands and "Touched" not in (obj.State or []) else "todo"
        base = dressupmod.base_operation(obj)
        rec = self.registry.get(base.Name)
        state = opsmod.compute_state(obj, base, rec)
        if rec and state in ("computed", "warning") and wrapmod.is_wrap_op(base) and (
                wrapmod.is_stale(self, rec) or _rotary().is_stale4(self, rec)):
            return "stale"  # dessin, brut, axe A ou ébauche changés depuis le calcul (pas des dépendances FreeCAD)
        return state

    def update_operation(self, op, params):
        """Modifie des propriétés d'une opération existante (registre mis à jour) ; retourne les noms ignorés.

        Filetage : un nouveau ``ThreadName`` est résolu en diamètres/pas comme à la création.
        """
        reg = self.registry
        rec, params = self._checked_params(reg, op, params)
        ignored = opsmod.set_params(op, params)
        if rec is not None:
            merged = dict(rec.get("params", {}))
            merged.update({k: v for k, v in params.items() if k not in ignored})
            rec["params"] = _jsonable(merged)
            rec["ignored_params"] = ignored
            rec["label"] = op.Label
            self._save_registry(reg)
        return ignored

    def check_operation(self, op, params):
        """ValueError si ``update_operation(op, params)`` refuserait une valeur ; rien n'est écrit."""
        self._checked_params(self.registry, op, params)

    def _checked_params(self, reg, op, params):
        rec = reg.get(op.Name)
        params = dict(params or {})
        if rec and rec.get("kind") == "threadmill":
            tool = self.library.tool(rec["tool_id"])
            if params.get("ThreadName") and params["ThreadName"] != rec.get("params", {}).get("ThreadName"):
                for key in ("MajorDiameter", "MinorDiameter", "Pitch", "TPI"):
                    params.pop(key, None)
            params = opsmod.resolve_params("threadmill", tool, params)
        if rec:
            # rien n'est appliqué si une valeur est refusée
            try:
                tool = self.library.tool(rec["tool_id"])
            except (KeyError, TypeError):  # outil absent de l'instantané (projet ancien) : pas d'estimation
                tool = None
            opsmod.check_params(rec.get("kind"), params, op, self.stock_bounds() if self.has_job else None,
                                tool.geometry.diameter if tool is not None else None)
        return rec, params

    def change_operation_tool(self, op, assembly_id, preset_id):
        """Change l'assemblage et/ou le préréglage d'une opération existante.

        Même outil : le ToolController reçoit les nouvelles valeurs. Autre outil : un nouveau
        ToolBit + ToolController remplacent les anciens (supprimés). Les réglages de stratégie
        sont conservés ; pour un filetage, le pas est revérifié contre le nouvel outil.
        """
        op = dressupmod.base_operation(op)
        reg = self.registry
        rec = reg.get(op.Name)
        if rec is None:
            raise UserError("operation {op} missing from the registry", op=op.Label)
        asm, tool, holder = self.library.resolve_assembly(assembly_id)
        preset = tool.preset(preset_id)
        values = preset.resolve(tool)
        if rec["kind"] == "threadmill":
            opsmod.resolve_params("threadmill", tool, rec.get("params", {}))
        warnings = list(rec.get("warnings", []))
        if tool.id != rec["tool_id"]:
            old_tc = self.doc.getObject(rec.get("tool_controller") or "")
            old_bit = self.doc.getObject(rec.get("toolbit") or "")
            toolbit, warnings = bridge.create_toolbit(self.doc, tool, label="%s (T%d)" % (tool.name, asm.output.tool_number))
            tc, _ = bridge.create_tool_controller(self.doc, asm, tool, values, toolbit=toolbit, label="TC: %s" % op.Label)
            self.job.Proxy.addToolController(tc)
            op.ToolController = tc
            if old_tc is not None:
                self.job.Tools.Group = [t for t in self.job.Tools.Group if t.Name != old_tc.Name]
                self.doc.removeObject(old_tc.Name)
            if old_bit is not None:
                bridge.remove_toolbit(self.doc, old_bit)
            rec["tool_controller"], rec["toolbit"] = tc.Name, toolbit.Name
        else:
            tc = self.doc.getObject(rec["tool_controller"])
            bridge.apply_preset_to_controller(tc, tool, values)
        rec.update({"assembly_id": asm.id, "tool_id": tool.id, "holder_id": holder.id if holder else None,
                    "preset_id": preset.id, "values": values, "warnings": warnings})
        rec.pop("overrides", None)  # nouveau préréglage : les surcharges de l'ancien ne valent plus
        self._save_registry(reg)
        self._forget_check()
        return rec

    def renumber_tool_clashes(self):
        """« Renuméroter » [C135] : deux fraises différentes sous le même numéro T dans les opérations exportées
        (``export.tool_number_issues``) : la plus ancienne dans l'instantané garde son numéro, chaque autre prend le
        premier numéro libre (assemblage et contrôleurs d'outil). Retourne ``[(opération, ancien, nouveau)]``."""
        lib = self.library
        order = list(lib.tools)  # ordre d'ajout à l'instantané
        by_number = {}
        for label, rec in exportmod.exported_records(self)[0]:
            asm = lib.assemblies.get(rec["assembly_id"])
            if asm is not None and asm.tool_id in lib.tools:
                by_number.setdefault(asm.output.tool_number, {}).setdefault(asm.tool_id, []).append(label)
        changed, moved = [], {}
        for n, tools in sorted(by_number.items()):
            for tid in sorted(tools, key=order.index)[1:]:
                free = max(a.output.tool_number for a in lib.assemblies.values()) + 1
                for a in lib.assemblies_for_tool(tid):
                    if a.output.tool_number == n:
                        a.output.tool_number = free
                        if a.name.startswith("T%d " % n):
                            a.name = "T%d %s" % (free, a.name[len("T%d " % n):])
                        moved[a.id] = free
                changed += [(label, n, free) for label in tools[tid]]
        if not moved:
            return changed
        self.update_library_snapshot(lib)
        for rec in self.registry.values():
            tc = self.doc.getObject(rec.get("tool_controller") or "") if rec.get("assembly_id") in moved else None
            if tc is not None:
                tc.ToolNumber = moved[rec["assembly_id"]]
        self.doc.recompute()
        self._forget_check()
        return changed

    def _forget_check(self):
        """Le dernier contrôle matière / collisions ne vaut plus (autre fraise ou porte-outil : son empreinte ne
        regarde que le G-code, qui peut rester le même)."""
        if getattr(self.info, "MaterialCheck", ""):
            self.info.MaterialCheck = ""

    #: valeurs de coupe qu'une opération peut surcharger (les autres viennent toujours du préréglage)
    FEED_KEYS = ("spindle_rpm", "feed_mm_min", "plunge_feed_mm_min")

    def effective_values(self, rec):
        """Valeurs de coupe de l'opération : préréglage copié, puis surcharges propres à l'opération."""
        values = dict(rec.get("values") or {})
        values.update({k: v for k, v in (rec.get("overrides") or {}).items() if k in self.FEED_KEYS})
        return values

    def set_operation_feeds(self, op, overrides):
        """Surcharge (ou retire, valeur ``None``) la broche / l'avance / la plongée d'une opération : le
        ToolController reçoit les valeurs effectives, le préréglage reste la source des autres valeurs."""
        op = dressupmod.base_operation(op)
        reg = self.registry
        rec = reg.get(op.Name)
        if rec is None:
            raise UserError("operation {op} missing from the registry", op=op.Label)
        current = dict(rec.get("overrides") or {})
        for key, value in (overrides or {}).items():
            if key not in self.FEED_KEYS:
                raise UserError("feed override: unknown value {key}", key=repr(key))
            if value is None or abs(float(value) - float(rec["values"][key])) < 1e-9:
                current.pop(key, None)
            else:
                if float(value) <= 0:
                    raise UserError("feed override: {key} must be above 0", key=key)
                current[key] = float(value)
        rec["overrides"] = current
        if not current:
            rec.pop("overrides", None)
        tool = self.library.tool(rec["tool_id"])
        tc = self.doc.getObject(rec["tool_controller"])
        if tc is not None:
            bridge.apply_preset_to_controller(tc, tool, self.effective_values(rec))
        self._save_registry(reg)
        return rec

    def set_operation_base(self, op, base):
        """Géométrie de l'opération : liste de ``(objet, [sous-éléments])`` ; vide = tout le modèle."""
        base = twosided.guard_base(self, base)
        kind = self.registry.get(op.Name, {}).get("kind")
        if kind:  # dessin choisi entier : ses arêtes ou sa face, comme à la création (Astra C035 : Base vide)
            base = sheetmod.expand_drawing_base(self.doc, kind, base)
        op.Base = [(opsmod.model_clone(self.job, obj), list(subs)) for obj, subs in (base or [])]

    def set_operation_active(self, op, active):
        dressupmod.base_operation(op).Active = bool(active)

    def move_operation(self, op, delta):
        """Déplace l'opération de ``delta`` rangs dans l'ordre d'usinage ; retourne son nouvel indice."""
        group = [o for o in self.job.Operations.Group if not indexing.is_index_op(o)]  # positionnements A recréés
        i = group.index(op)
        j = max(0, min(len(group) - 1, i + delta))
        if j != i:
            group.insert(j, group.pop(i))
            self.job.Operations.Group = group
            indexing.sync(self)
            self._renumber()
        return j

    def move_operation_to(self, op, index):
        """Place l'opération au rang ``index`` de l'ordre d'usinage (positionnements A non comptés) ; retourne
        son rang."""
        group = [o for o in self.job.Operations.Group if not indexing.is_index_op(o)]
        return self.move_operation(op, int(index) - group.index(op))

    def duplicate_operation(self, op):
        """Copie l'opération (mêmes outil, préréglage, géométrie et valeurs courantes ; habillages non copiés)
        juste après l'original."""
        top = dressupmod.top_of(self.job, op)
        op = dressupmod.base_operation(op)
        rec = self.registry.get(op.Name)
        if rec is None:
            raise UserError("operation {op} missing from the registry", op=op.Label)
        if rec["kind"] not in opsmod.STRATEGIES and rec["kind"] != wrapmod.KIND:
            raise UserError("{op} is generated (flat depth clearing): it cannot be duplicated", op=op.Label)
        if rec["kind"] == wrapmod.KIND:
            base = [(self.doc.getObject(n), subs) for n, subs in rec["wrap_base"]]
            return self.add_wrapped_engraving(tr("{name} (copy)", name=op.Label), rec["assembly_id"], rec["preset_id"], base,
                                              **rec["params"])
        params = opsmod.read_params(op, opsmod.STRATEGIES[rec["kind"]]["params"])
        new, record = self.add_operation(rec["kind"], tr("{name} (copy)", name=op.Label), rec["assembly_id"], rec["preset_id"],
                                         base=[(obj, list(subs)) for obj, subs in (op.Base or [])], params=params)
        new.Active = op.Active
        if rec.get("index_deg") is not None:  # la géométrie copiée est déjà celle de l'index
            reg = self.registry
            reg[new.Name]["index_deg"] = rec["index_deg"]
            self._save_registry(reg)
            record = reg[new.Name]
        group = [o for o in self.job.Operations.Group if not indexing.is_index_op(o)]
        group.remove(new)
        group.insert(group.index(top) + 1, new)
        self.job.Operations.Group = group
        indexing.sync(self)
        self._renumber()
        return new, record

    def remove_operation(self, op):
        """Supprime l'opération (et ses habillages), son ToolController et son ToolBit, et l'entrée de registre."""
        op = dressupmod.base_operation(op)
        if indexing.is_index_op(op):
            raise UserError("A positionings are managed automatically: delete or re-index the operations")
        self.job.Operations.Group = [o for o in self.job.Operations.Group if not indexing.is_index_op(o)]
        for idx in [o for o in self.doc.Objects if indexing.is_index_op(o)]:
            idx.Label = "CAM2027IndexRemoved"
            self.doc.removeObject(idx.Name)  # libère les contrôleurs d'outil référencés
        for d in self.dressups(op):
            dressupmod.remove_dressup(self.job, d)
        reg = self.registry
        rec = reg.pop(op.Name, None)
        self.job.Operations.Group = [o for o in self.job.Operations.Group if o.Name != op.Name]
        if self.doc.getObject(op.Name + "_Preview") is not None:
            self.doc.removeObject(op.Name + "_Preview")
        self.doc.removeObject(op.Name)
        if rec:
            tc = self.doc.getObject(rec.get("tool_controller") or "")
            if tc is not None:
                self.job.Tools.Group = [t for t in self.job.Tools.Group if t.Name != tc.Name]
                self.doc.removeObject(tc.Name)
            bit_name = rec.get("toolbit") or ""
            if bit_name and self.doc.getObject(bit_name) is not None:
                bridge.remove_toolbit(self.doc, self.doc.getObject(bit_name))
        indexing.purge_rotated(self.doc)  # copie tournée de sa dernière opération : 154 Mo de moins (figurine)
        self._save_registry(reg)
        indexing.sync(self)
        self._renumber()

    def _renumber(self):
        reg = self.registry
        for i, o in enumerate(self.job.Operations.Group):
            name = dressupmod.base_operation(o).Name
            if name in reg:
                reg[name]["order"] = i
        self._save_registry(reg)

    # -- habillages (attaches, rampe) ------------------------------------------

    def base_operation(self, obj):
        return dressupmod.base_operation(obj)

    def dressups(self, op):
        """Habillages (objets FreeCAD) empilés sur ``op``, du plus haut au plus proche."""
        return dressupmod.dressup_chain(dressupmod.top_of(self.job, op))

    def add_dressup(self, op, kind, params=None, count=None):
        """Ajoute un habillage (``tags`` ou ``ramp``) à l'opération ; retourne (objet, paramètres ignorés)."""
        base = dressupmod.base_operation(op)
        obj, ignored = dressupmod.add_dressup(self.job, base, kind, params=params, count=count)
        reg = self.registry
        rec = reg.get(base.Name)
        if rec is not None:
            rec.setdefault("dressups", [])
            rec["dressups"] = [d for d in rec["dressups"] if d["kind"] != kind]
            rec["dressups"].append({"kind": kind, "name": obj.Name, "params": _jsonable(params or {}),
                                    "count": count})
            self._save_registry(reg)
        self._renumber()
        return obj, ignored

    def remove_dressup(self, op, kind):
        """Retire l'habillage ``kind`` de l'opération (sans effet s'il n'existe pas)."""
        base = dressupmod.base_operation(op)
        for d in self.dressups(base):
            if dressupmod.dressup_kind(d) == kind:
                dressupmod.remove_dressup(self.job, d)
                break
        reg = self.registry
        rec = reg.get(base.Name)
        if rec is not None and rec.get("dressups"):
            rec["dressups"] = [d for d in rec["dressups"] if d["kind"] != kind]
            self._save_registry(reg)
        self._renumber()

    def compute(self, skip_failed=False, only_stale=False):
        """Recalcule le document et retourne un résumé par opération. ``skip_failed`` (contrôle matière) : une
        opération enroulée / 4 axes dont le dernier calcul a échoué n'est pas recalculée (elle n'a aucun parcours
        valide à contrôler, et son nouvel échec coûtait des minutes). ``only_stale`` (contrôle matière) : une
        opération 4 axes à jour (même empreinte, parcours enregistré) n'est pas recalculée : rouverte, la mémoire
        des calculs est vide et la figurine recalculait tout (4 588 s sur 4 764 s du contrôle, N7-REOPEN)."""
        with opsmod.computation():  # [S5] jamais lancé dans un rendu de main d'un autre calcul
            return self._compute(skip_failed, only_stale)

    def _up_to_date4(self, op, rec):
        """Opération 4 axes / finition 3D rotative dont le parcours enregistré est à jour : son empreinte (réglages,
        outil, axe A, brut, pièce, ébauche) n'a pas changé depuis le calcul, ni FreeCAD ne la marque à recalculer."""
        return bool(rec) and rec.get("kind") in (*_rotary().KINDS4, "rotary3d")             and self.operation_state(op) in ("computed", "warning", "inactive")

    def _compute(self, skip_failed=False, only_stale=False):
        wrapped = self.wrapped_operations()
        if skip_failed or only_stale:
            reg = self.registry
            if skip_failed:
                wrapped = [op for op in wrapped if not (reg.get(op.Name) or {}).get("failure_warning")]
            if only_stale:
                wrapped = [op for op in wrapped if not self._up_to_date4(op, reg.get(op.Name))]
        with _rotary().batch_progress(self, wrapped) as batch:  # un temps restant pour tout le lot [C047]
            for op in wrapped:
                batch.start(op)
                try:
                    self._generate_wrap(op)  # le dessin ou le brut ont pu changer
                except UserError as exc:  # dessin refusé, profondeur au-delà du rayon... : en échec, avec la raison
                    self._wrap_failed(op, exc)
                batch.done(op)
        opsmod.patch_adaptive_slicing()  # projet rouvert : l'adaptative n'est pas encore passée par strategy_module
        opsmod.patch_surface_keepalive()
        opsmod.patch_pocket()
        self.install_patches()  # V-carving, poche dans un dessin, Z constant... (T3)
        restmod.sync(self)  # reprise de matière : opérations précédentes à jour (ordre, activation)
        for o in self.doc.Objects:
            if "Invalid" in o.State and "Touched" not in o.State:
                o.touch()  # arrêtées par « Arrêter le calcul » (operations.hold_stopped)
        self.doc.recompute()
        if indexing.refresh(self):  # positionnements A : dégagements maintenant calculés, brut à jour
            self.doc.recompute()
        if twosided.is_two_sided(self):
            twosided.fail_foreign_ops(self)  # géométrie de l'autre face (projet ancien) : en échec, message
        results = []
        for op in self.operations():
            summary = opsmod.toolpath_summary(op)
            summary["valid"] = op.isValid()
            results.append(summary)
        return results

    # -- export ---------------------------------------------------------------

    def export_gcode(self, path, post_processor=None, post_args=None, write_sheet=True):
        """Postprocesse, analyse, vérifie, écrit le G-code et la fiche. Retourne un dict."""
        job = self.job
        if not self.operations():
            raise UserError("no operation to export")
        if not exportmod.has_active_machining(self.operations()):
            raise UserError("no active operation to export: the G-code would contain no machining")
        self._refresh_stale_wraps()
        self.doc.recompute()
        if indexing.refresh(self):
            self.doc.recompute()
        sections = exportmod.postprocess(job, post_processor, post_args)
        sections = exportmod.limit_rotary_sections(sections, self.machine)
        sections, capped = exportmod.limit_g93_plunges(sections, self.machine)
        sections, _null = exportmod.drop_null_moves(sections)  # night 7: zero-length feed moves
        sections, feed_issues = exportmod.adjust_spindle_and_plunges(sections, self.machine, job)
        sections = exportmod.shorten_sections(sections, self.machine, job)
        text = "\n".join(g for _n, g in sections)
        analysis = exportmod.analyze_gcode(text)
        issues = capped + feed_issues + exportmod.verify(analysis, self.machine, self.stock_bounds()) + indexing.order_issues(self) \
            + indexing.stock_axis_issues(self) + self.collision_issues() + keepout.issues(self) \
            + exportmod.tool_number_issues(self) + self.empty_wrap_issues() + rotary4_issues(self)
        if any(level == "error" for level, _m in issues):
            raise ExportBlocked(issues, sections, analysis)
        written = exportmod.write_gcode(sections, path)
        job.PostProcessorOutputFile = path
        sheet_path = None
        sheet = exportmod.prep_sheet(self, sections, analysis, issues, written)
        if write_sheet:
            sheet_path = os.path.splitext(path)[0] + "-setup.md"
            with open(sheet_path, "w", encoding="utf-8") as fp:
                fp.write(sheet)
        return {
            "files": written,
            "sheet": sheet_path,
            "sheet_text": sheet,
            "analysis": analysis,
            "issues": issues,
            "gcode": text,
        }

    def _refresh_stale_wraps(self):
        """Opérations enroulées dont le dessin ou le brut ont changé depuis le calcul : recalculées (en échec, avec la
        raison, si le calcul est refusé), comme ``doc.recompute`` recalcule les autres opérations périmées."""
        if not self.has_job:
            return
        self.doc.recompute()  # dessin paramétrique modifié : sa forme d'abord, l'empreinte ensuite
        reg = self.registry
        for op in self.wrapped_operations():
            rec = reg.get(op.Name)
            if rec and exportmod._is_active(op) and wrapmod.is_stale(self, rec):
                try:
                    self._generate_wrap(op)
                except Exception as exc:  # référence d'arête disparue... : en échec, nommée par l'export
                    self._wrap_failed(op, exc)
        from . import autorecompute

        autorecompute.flush(self)

    def empty_wrap_issues(self):
        """Erreur d'export pour chaque opération enroulée active sans aucun mouvement de coupe (calcul en échec,
        parcours vide) : le programme sortirait sans l'usinage attendu."""
        if not self.has_job:
            return []
        out = []
        for op in self.wrapped_operations():
            if exportmod._is_active(op) and not opsmod.op_path_stats(op)["cutting"]:
                out.append(("error", Msg("wrapped operation {op} has no cutting move (failed or empty toolpath): recompute it and read its warnings",  # noqa: E501
                                         op=op.Label)))
        return out

    def preview_gcode(self, post_processor=None, post_args=None):
        self._refresh_stale_wraps()
        self.doc.recompute()  # jamais d'aperçu construit sur des parcours périmés
        if indexing.refresh(self):
            self.doc.recompute()
        sections = exportmod.postprocess(self.job, post_processor, post_args)
        sections = exportmod.limit_rotary_sections(sections, self.machine)
        sections, capped = exportmod.limit_g93_plunges(sections, self.machine)
        sections, _null = exportmod.drop_null_moves(sections)  # night 7: zero-length feed moves
        sections, feed_issues = exportmod.adjust_spindle_and_plunges(sections, self.machine, self.job)
        sections = exportmod.shorten_sections(sections, self.machine, self.job)
        text = "\n".join(g for _n, g in sections)
        analysis = exportmod.analyze_gcode(text)
        issues = capped + feed_issues + exportmod.verify(analysis, self.machine, self.stock_bounds() if self.has_job else None) \
            + indexing.order_issues(self) + indexing.stock_axis_issues(self) \
            + (self.collision_issues() if self.has_job else []) + keepout.issues(self) \
            + exportmod.tool_number_issues(self) + self.empty_wrap_issues() + rotary4_issues(self)
        return text, analysis, issues

    # -- sauvegarde -----------------------------------------------------------

    def save(self, path=None):
        from . import recovery

        recovery.install_fast_save()  # compression rapide (C023), comme dans l'interface
        if path:
            self.doc.saveAs(path)
        else:
            if not self.doc.FileName:
                raise UserError("a path is required for the first save")
            self.doc.save()
        return self.doc.FileName

    def close(self):
        FreeCAD.closeDocument(self.doc.Name)


def _rotary():
    from . import rotary

    return rotary


#: opérations dont les hauteurs peuvent passer sur la carte graphique (``rotary._heights``)
GPU_KINDS = frozenset(("rotary3d", "rotary4_rough", "rotary4_finish", "rotary4_rest"))


def prestart_gpu(project):
    """Avec l'interface, projet qui a une opération rotative : processus GPU démarré à l'avance, dans un fil, si le
    GPU est voulu (``runner.prestart`` ; rien d'attendu, rien si déjà prêt). Jamais d'erreur."""
    try:
        if not FreeCAD.GuiUp or not any(rec.get("kind") in GPU_KINDS for rec in project.registry.values()):
            return
        from ..gpu import runner

        runner.prestart()
    except Exception as exc:
        FreeCAD.Console.PrintLog("CAM2027: GPU early start skipped: %s\n" % exc)


def rotary4_issues(project):
    """Erreurs d'export des opérations 4 axes (``rotary.export_issues``)."""
    from . import rotary

    return rotary.export_issues(project)


class _JoinedMsg(Msg):
    """Plusieurs messages joints par « ; », traduits chacun à l'affichage."""

    def __new__(cls, parts):
        obj = Msg.__new__(cls, "; ".join(str(p) for p in parts))
        obj.template = "{0}"
        obj.parts = list(parts)
        obj.params = {}
        return obj


class ExportBlocked(Exception):
    """Levée quand la vérification du G-code trouve une erreur bloquante."""

    def __init__(self, issues, sections, analysis):
        self.issues = issues
        self.sections = sections
        self.analysis = analysis
        Exception.__init__(self, "; ".join(m for level, m in issues if level == "error"))


def _safe_doc_name(name):
    out = "".join(ch if ch.isalnum() else "_" for ch in name)
    if not out or out[0].isdigit():
        out = "P" + out
    return out


def _jsonable(value):
    try:
        json.dumps(value)
        return value
    except TypeError:
        if isinstance(value, dict):
            return {k: _jsonable(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [_jsonable(v) for v in value]
        return str(value)

