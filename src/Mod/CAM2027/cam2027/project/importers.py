# SPDX-License-Identifier: LGPL-2.1-or-later
"""Import de pièces et de dessins dans le document du projet.

Formats et état :

- STEP (``.step``/``.stp``) : solides via ``Part`` — testé automatiquement.
- STL / OBJ / 3MF / PLY / OFF / AST : maillage via ``Mesh`` — testé automatiquement (STL, 3MF écrit par FreeCAD). Un maillage
  n'est pas un solide : seules les opérations 3D sur maillage (Surface, OCL)
  peuvent l'utiliser ; la conversion en solide est proposée pour les petits
  maillages fermés.
- SVG : vecteurs via ``importSVG`` (module Draft) — testé automatiquement.
- DXF : vecteurs via ``importDXF`` (module Draft) — testé automatiquement.
- BRep : via ``Part``.
"""

import contextlib
import os
import re

import FreeCAD

from ..i18n import Msg, UserError, tr
from ..i18n import language as i18n_language


class ImportResult(object):
    def __init__(self, kind, objects, warnings=None):
        self.kind = kind  # "solid" | "mesh" | "vector"
        self.objects = list(objects)
        self.warnings = list(warnings or [])

    def __repr__(self):
        return "ImportResult(%s, %d objects)" % (self.kind, len(self.objects))


def _new_objects(doc, before):
    names = set(o.Name for o in before)
    return [o for o in doc.Objects if o.Name not in names]


#: écart toléré entre deux bouts de traits pour les joindre (mm)
JOIN_TOLERANCE = 1e-3


def _edge_key(edge):
    """Clé d'une arête indépendante de son sens (milieu, longueur) : retrouve l'objet d'origine après
    ``Part.sortEdges``, qui peut retourner des copies retournées."""
    a, b = edge.ParameterRange
    mid = edge.valueAt((a + b) / 2.0)
    return (round(mid.x, 4), round(mid.y, 4), round(mid.z, 4), round(edge.Length, 4))


def join_line_chains(doc, objects):
    """DXF : chaque entité LINE / ARC arrive en objet d'une seule arête ; un rectangle dessiné en 4 traits n'était
    donc pas un contour (contour en échec, sans message, T2). Les traits bout à bout sont réunis en un fil (fermé
    s'il se referme) ; les traits isolés et les autres objets restent tels quels. Retourne la liste des objets."""
    import Part

    singles = [o for o in objects if o.TypeId == "Part::Feature" and not o.Shape.isNull() and not o.Shape.Faces
               and len(o.Shape.Edges) == 1 and not o.Shape.Edges[0].isClosed()]
    if len(singles) < 2:
        return objects
    by_key = {}
    for o in singles:
        by_key.setdefault(_edge_key(o.Shape.Edges[0]), []).append(o)
    try:
        groups = Part.sortEdges([o.Shape.Edges[0] for o in singles], JOIN_TOLERANCE)
    except Exception:
        return objects
    out = [o for o in objects if o not in singles]
    for group in groups:
        sources = [by_key.get(_edge_key(e), [None]).pop(0) if by_key.get(_edge_key(e)) else None for e in group]
        if len(group) < 2 or None in sources:
            out.extend(o for o in sources if o is not None)
            continue
        try:
            wire = Part.Wire(group)
        except Exception:
            out.extend(sources)
            continue
        joined = doc.addObject("Part::Feature", sources[0].Name + "_joined")
        joined.Shape = wire
        joined.Label = sources[0].Label
        for parent in sources[0].InList:  # calque du DXF : le fil reste dans le même groupe
            if parent.isDerivedFrom("App::DocumentObjectGroup"):
                parent.addObject(joined)
        for o in sources:
            doc.removeObject(o.Name)
        out.append(joined)
    out.extend(o for left in by_key.values() for o in left)  # arête non retrouvée : objet gardé tel quel
    doc.recompute()
    return out


class _NoTransactionDocument(object):
    """Document vu par le post-traitement DXF de Draft : ses transactions sont ignorées (l'import est déjà une
    étape d'annulation de Fraiz), tout le reste est le vrai document."""

    def __init__(self, doc):
        self._doc = doc

    def openTransaction(self, *_args):
        return 0

    def commitTransaction(self):
        pass

    def abortTransaction(self):
        pass

    def __getattr__(self, name):
        return getattr(self._doc, name)


@contextlib.contextmanager
def _draft_without_transactions(import_dxf):
    """T2-9 : ``DxfDraftPostProcessor.run`` (FreeCAD 1.1) ouvre sa propre transaction « DXF Post-processing »,
    ce qui ferme celle de l'import : deux étapes d'annulation, et ce qui est fait ensuite (traits réunis,
    calques) hors de toute étape. Le temps de l'import, le post-traitement travaille sur un document dont
    les transactions sont neutres (version sans post-traitement : rien à faire)."""
    cls = getattr(import_dxf, "DxfDraftPostProcessor", None)
    if cls is None or not isinstance(cls, type):
        yield
        return

    class _Quiet(cls):
        def __init__(self, doc, *args, **kwargs):
            cls.__init__(self, _NoTransactionDocument(doc), *args, **kwargs)

    import_dxf.DxfDraftPostProcessor = _Quiet
    try:
        yield
    finally:
        import_dxf.DxfDraftPostProcessor = cls


def _plain_binary_stl(path, facets):
    """The preview mesh omits import metadata: only reuse a plain binary STL.

    ASCII STL may have named solids; binary STL may carry header/per-facet colours.
    Scan the attribute bytes without rebuilding the mesh or its topology.
    """
    import struct
    import numpy

    with open(path, "rb") as stream:
        header = stream.read(84)
        if (len(header) != 84 or b"COLOR=" in header[:80].upper()
                or struct.unpack("<I", header[80:])[0] != facets
                or os.fstat(stream.fileno()).st_size != 84 + 50 * facets):
            return False
        records = numpy.fromfile(stream, dtype=[("geometry", "V48"), ("attribute", "<u2")], count=facets)
        return len(records) == facets and not records["attribute"].any()


def import_file(doc, path, label=None, matrix=None, keep_above_z=None, source_mesh=None, rotary=False):
    """Importe ``path`` dans ``doc``. ``matrix`` (FreeCAD.Matrix) : placement du modèle dans le brut, appliqué
    aux maillages avant leur conversion et aux formes des solides ; ``keep_above_z`` : ce qui est sous ce plan
    est rejeté (voir ``modelplace``). ``source_mesh`` : STL déjà lu par la page de placement, jamais modifié ;
    les autres formats gardent leur lecteur (plusieurs objets possibles, notamment en 3MF). ``rotary`` : projet
    rotatif (message d'une surface 3D, voir ``meshes_to_solids``)."""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    ext = os.path.splitext(path)[1].lower()
    before = list(doc.Objects)
    previous = FreeCAD.ActiveDocument
    FreeCAD.setActiveDocument(doc.Name)
    try:
        if ext in (".step", ".stp", ".iges", ".igs"):
            # module Import (sans interface) : lecteur STEP/IGES commun aux deux versions,
            # Part.insert est déprécié pour STEP depuis 1.1
            import Import

            Import.insert(path, doc.Name)
            kind = "solid"
        elif ext in (".brep", ".brp"):
            import Part

            Part.insert(path, doc.Name)
            kind = "solid"
        elif ext in (".stl", ".obj", ".3mf", ".ast", ".ply", ".off"):
            import Mesh

            if ext == ".stl" and source_mesh is not None and _plain_binary_stl(path, source_mesh.CountFacets):
                # PropertyMesh takes its own copy; placement/clipping must not change the page's source.
                name = os.path.splitext(os.path.basename(path))[0]
                obj = doc.addObject("Mesh::Feature", name)
                obj.Label = name
                obj.Mesh = source_mesh
            else:
                Mesh.insert(path, doc.Name)
            kind = "mesh"
        elif ext == ".svg":
            import importSVG

            importSVG.insert(path, doc.Name)
            kind = "vector"
        elif ext == ".dxf":
            if FreeCAD.GuiUp:
                import importDXF

                # T2 : sans cela, FreeCAD ouvre sa boîte « Importation des fichiers DXF » (modale ; Annuler
                # n'importe rien, en silence). Le mode reste celui des préférences Draft (par défaut : formes
                # Part séparées, celui que la boîte recommande).
                grp = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Draft")
                shown = grp.GetBool("dxfShowDialog", True)
                grp.SetBool("dxfShowDialog", False)
                try:
                    with _draft_without_transactions(importDXF):
                        importDXF.insert(path, doc.Name)
                finally:
                    grp.SetBool("dxfShowDialog", shown)
            else:
                # importDXF.insert exige ImportGui ; en console, le lecteur C++ suffit.
                # Contournement (FreeCAD 1.0.2) : readDXF laisse une exception pendante
                # tant qu'aucun Part::Feature n'existe dans le document.
                import Import

                placeholder = None
                if not any(o.isDerivedFrom("Part::Feature") for o in doc.Objects):
                    placeholder = doc.addObject("Part::Feature", "CAM2027DxfPlaceholder")
                try:
                    Import.readDXF(path, doc.Name)
                finally:
                    if placeholder is not None:
                        doc.removeObject(placeholder.Name)
            kind = "vector"
        else:
            raise UserError("unsupported format: {ext}", ext=ext)
    except UserError:
        raise
    except Exception as exc:  # lecteur FreeCAD : XML invalide (SVG), STEP tronqué... (T3 : « syntax error: line 1 »)
        raise UserError("{file}: unreadable or damaged file ({error})", file=os.path.basename(path),
                        error=str(exc).strip() or type(exc).__name__)
    finally:
        if previous is not None and previous.Name != doc.Name:
            try:
                FreeCAD.setActiveDocument(previous.Name)
            except Exception:
                pass
    doc.recompute()
    objects = _new_objects(doc, before)
    if ext == ".dxf":
        objects = join_line_chains(doc, objects)
    warnings = []
    if not objects:
        warnings.append(Msg("no object created from {file}", file=os.path.basename(path)))
    if label and len(objects) == 1:
        objects[0].Label = label
    for o in objects:  # STEP écrit par OpenCascade sans nom de produit : le nom du fichier, pas celui du traducteur
        if o.Label.startswith("Open CASCADE STEP translator"):
            o.Label = os.path.splitext(os.path.basename(path))[0]
    if kind == "vector":
        if i18n_language() == "fr":
            for o in objects:  # étiquette seulement : le nom interne (Name) ne change jamais
                french = french_vector_label(o.Label)
                if french and french != o.Label:
                    o.Label = french
        for o in objects:  # texte SVG / DXF : objet sans arête, ignoré en silence par le panneau
            shape = getattr(o, "Shape", None)
            if not hasattr(o, "Group") and (shape is None or shape.isNull() or not shape.Edges):  # groupes, calques : non
                warnings.append(Msg("{name}: no geometry (text or unsupported element), not usable as a drawing: convert texts to paths in the drawing program",
                                    name=o.Label))
    emptied = []  # [C1] tout sous le plan zéro : objets vidés par la coupe, retirés
    if matrix is not None and kind != "vector":
        empty = {o.Name for o in objects if _is_empty(o)}  # vides dès le fichier : pas l'affaire de la coupe
        objects = _place(doc, objects, matrix, keep_above_z, kind)
        if keep_above_z is not None:
            objects, emptied = _drop_emptied(doc, objects, empty, keep_above_z, before)
    if kind == "mesh":
        objects, mesh_warnings = meshes_to_solids(doc, objects, rotary=rotary)
        if matrix is not None and keep_above_z is not None:
            from . import modelplace

            for o in objects:  # maillage fermé devenu solide : coupé après la conversion (il resterait ouvert)
                if getattr(o, "Shape", None) is not None and o.Shape.Solids:
                    o.Shape = modelplace.keep_above_shape(o.Shape, keep_above_z)
            doc.recompute()
            objects, more = _drop_emptied(doc, objects, set(), keep_above_z, before)
            emptied += more
        warnings.extend(mesh_warnings)
        if any(getattr(o, "Shape", None) is not None and o.Shape.Solids for o in objects):
            kind = "solid"
        elif any(is_mesh_surface(o) for o in objects):
            kind = "surface"
    if emptied and not [o for o in objects if not _is_empty(o)
                        and (hasattr(o, "Mesh") or o.isDerivedFrom("Part::Feature"))]:  # une partie gardée : rien à dire
        warnings.append(Msg("{file}: the whole model is below the zero plane, nothing was kept (uncheck “Discard what is below the zero plane”)",
                            file=os.path.basename(path)))
    if kind == "solid":
        # repères, axes, plans et groupes du fichier STEP : ce ne sont pas des pièces, ne rien en dire
        parts = [o for o in objects if o.TypeId.startswith("Part::")]
        solids = [o for o in parts if getattr(o, "Shape", None) is not None and not o.Shape.isNull() and o.Shape.Solids]
        for o in solids:
            if not o.Shape.isValid():
                warnings.append(Msg("{name}: invalid shape", name=o.Label))
        if not solids and not emptied:
            warnings.append(Msg("no solid in {file} (surfaces or wires only)", file=os.path.basename(path)))
    return ImportResult(kind, objects, warnings)


#: étiquettes que importSVG / importDXF donnent aux éléments d'un dessin (``Circle``, ``Path_w``, ``Rectangle001``...)
_VECTOR_LABEL = re.compile(r"^(Rectangle|Circle|Ellipse|Path|Line|Polyline|Polygon|Wire|Text)(?:[_ ](.+)|(\d+))?$")
_VECTOR_NAMES = {"Rectangle": "Rectangle", "Circle": "Cercle", "Ellipse": "Ellipse", "Path": "Tracé", "Line": "Ligne",
                 "Polyline": "Polyligne", "Polygon": "Polygone", "Wire": "Fil", "Text": "Texte"}


def french_vector_label(label):
    """Étiquette française d'un élément de dessin importé (``Path_w`` -> ``Tracé w``) ; ``None`` si ce n'est pas un
    nom généré par l'importeur (nom d'identifiant du fichier : conservé)."""
    m = _VECTOR_LABEL.match(label)
    if not m:
        return None
    rest = (m.group(2) or m.group(3) or "").replace("_", " ").strip()
    return ("%s %s" % (_VECTOR_NAMES[m.group(1)], rest)).strip()


def _is_empty(o):
    mesh = getattr(o, "Mesh", None)
    if mesh is not None:
        return not mesh.CountFacets
    shape = getattr(o, "Shape", None)
    return shape is not None and o.isDerivedFrom("Part::Feature") and shape.isNull()


def _drop_emptied(doc, objects, skip, z, before):
    """Objets vidés par « rejeter ce qui est sous le plan ``z`` » (forme nulle, maillage sans triangle ou dont il
    ne reste que des triangles dans le plan, comme la forme : rien au-dessus), sauf ceux de ``skip`` (noms) :
    retirés du document avec le maillage d'origine d'un solide créé par cet import (pas un objet de ``before``).
    Retourne ``(gardés, libellés des retirés)``."""
    old = {o.Name for o in before}
    kept, gone = [], []
    for o in objects:
        mesh = getattr(o, "Mesh", None)
        flat = mesh is not None and mesh.CountFacets and mesh.BoundBox.ZMax <= z + 1e-6
        if o.Name not in skip and (_is_empty(o) or flat):
            gone.append(o.Label)
            source = None
            if mesh is None and o.Name.endswith("_solid") and o.Name[:-len("_solid")] not in old:
                source = doc.getObject(o.Name[:-len("_solid")])
            doc.removeObject(o.Name)
            if source is not None and hasattr(source, "Mesh"):
                doc.removeObject(source.Name)
        else:
            kept.append(o)
    if gone:
        doc.recompute()
    return kept, gone


def _place(doc, objects, matrix, keep_above_z, kind):
    """[B] Modèle placé dans le brut : maillages transformés avant leur conversion (rien à recalculer), formes
    Part transformées en coordonnées globales. Un maillage qui sera un solide est coupé après la conversion."""
    from . import modelplace

    for o in objects:
        mesh = getattr(o, "Mesh", None)
        if kind == "mesh" and mesh is not None:
            to_solid = mesh.CountFacets <= MESH_SOLID_MAX_FACETS and mesh.isSolid()
            modelplace.bake_mesh(o, matrix, None if to_solid else keep_above_z)
        elif o.isDerivedFrom("Part::Feature") and not o.Shape.isNull():
            modelplace.bake_part(o, matrix, keep_above_z)
    doc.recompute()
    return objects


#: au-delà, la conversion maillage -> solide est trop lente : le maillage reste un maillage (usinage 3D)
MESH_SOLID_MAX_FACETS = 200000


def meshes_to_solids(doc, objects, rotary=False):
    """Maillages fermés -> solides affinés (faces coplanaires fusionnées : les fonds de poche redeviennent des
    faces planes) ; le maillage d'origine est masqué. Maillage ouvert ou trop gros pour la conversion ->
    **surface 3D** (faces du maillage, non cousues : rapide et exacte) : brut et finitions 3D seulement, plus les
    opérations 4 axes en projet rotatif (``rotary`` : le message le dit).
    Un maillage ne peut pas rester la pièce d'un job (son clone FreeCAD n'a pas de forme : le brut bouclait
    jusqu'au plantage, 2026-10-20). Retourne ``(objets, avertissements)``."""
    out, warnings = [], []
    for o in objects:
        mesh = getattr(o, "Mesh", None)
        if mesh is None:
            out.append(o)
            continue
        if not mesh.CountFacets:  # fichier vide ou abîmé ; « fermé » pour Mesh, la conversion en solide échouait
            warnings.append(Msg("{name}: no triangle in the file (empty or damaged)", name=o.Label))
            doc.removeObject(o.Name)
            continue
        closed = mesh.isSolid()
        if closed and mesh.CountFacets <= MESH_SOLID_MAX_FACETS:
            out.append(mesh_to_solid(doc, o))
            continue
        why = (Msg("open mesh") if not closed
               else Msg("{n} triangles, too large to convert to a solid", n=mesh.CountFacets))
        try:
            surface = mesh_to_surface(doc, o)
        except TypeError:  # FreeCAD 1.0 : pas de conversion sans couture (trop lente sur un gros maillage)
            warnings.append(Msg("{name}: {why}, kept as a mesh: it cannot be machined with this FreeCAD version",
                                name=o.Label, why=why))
            out.append(o)
            continue
        if rotary:  # C004 : l'ébauche et les finitions 4 axes usinent la surface
            warnings.append(Msg("{name}: {why}, imported as a 3D surface: the 4-axis operations (roughing, finishing, rest machining) and 3D surface finishing can machine it",
                                name=o.Label, why=why))
        else:
            warnings.append(Msg("{name}: {why}, imported as a 3D surface: only 3D surface finishing (surface, waterline) can machine it",
                                name=o.Label, why=why))
        out.append(surface)
    return out, warnings


#: propriété qui marque une surface issue d'un maillage (pas un solide : finitions 3D seulement)
MESH_SURFACE_PROPERTY = "CAM2027MeshSurface"


#: triangles convertis d'un seul appel (~0,25 s en console, ~0,5 s dans l'interface) : entre deux appels, l'interface reprend la main et « Arrêter »
#: répond. D'un bloc, 578 000 triangles figeaient Fraiz 35 s (« Ne répond pas », fermé par Windows si on cliquait)
MESH_SURFACE_CHUNK = 4000


def _surface_from_topology(points, facets, tolerance):
    """Faces non cousues de ``facets`` (indices dans ``points``) : par blocs de ``MESH_SURFACE_CHUNK`` triangles,
    réunis dans un composé (mêmes faces que d'un bloc : elles ne sont pas cousues entre elles)."""
    import Part

    if len(facets) <= MESH_SURFACE_CHUNK:
        shape = Part.Shape()
        shape.makeShapeFromMesh((points, facets), tolerance, False)
        return shape
    import numpy

    tri = numpy.asarray(facets, dtype=numpy.int64).reshape(-1, 3)
    parts = [_surface_chunk(points, tri[start:start + MESH_SURFACE_CHUNK], tolerance)
             for start in range(0, len(tri), MESH_SURFACE_CHUNK)]
    # ``Part.Compound`` : sans carte des éléments (``Part.makeCompound`` en construisait une (208 000 entrées
    # pour 60 000 faces), recopiée à chaque affectation de la forme : secondes d'interface figée)
    return Part.Compound(parts)


def _surface_chunk(points, block, tolerance):
    """Faces d'un bloc ``block`` (tableau (n, 3) d'indices dans ``points``) ; aussi appelée par les processus de
    ``parallel_surface`` (mêmes faces qu'en série)."""
    import numpy
    import Part

    used, local = numpy.unique(block, return_inverse=True)
    shape = Part.Shape()
    shape.makeShapeFromMesh(([points[i] for i in used.tolist()], [tuple(f) for f in local.reshape(-1, 3).tolist()]),
                            tolerance, False)
    return shape


#: tolérance de ``makeShapeFromMesh`` des surfaces de maillage (aussi à leur reconstruction, ``restore_light_surface``)
MESH_SURFACE_TOLERANCE = 0.05


def mesh_to_surface(doc, mesh_obj, tolerance=MESH_SURFACE_TOLERANCE):
    """Faces du maillage dans un ``Part::Feature`` sans couture (14 s pour 215 000 triangles, contre 10 min
    cousu et converti en solide) ; le maillage est masqué. ``TypeError`` sur FreeCAD 1.0 (pas de paramètre
    ``sewShape``)."""
    from . import parallel_surface

    mesh = mesh_obj.Mesh
    try:
        shape = parallel_surface.surface(mesh, tolerance)  # [F5] gros maillage : blocs construits par des processus
    except parallel_surface.WorkerFailure as exc:
        # jamais de reprise en série dans le fil de l'interface (retours nuit 6, point 9) : rien d'importé, message
        # clair ; la page d'import reste ouverte, « Importer » relance
        name = mesh_obj.Label
        FreeCAD.Console.PrintError("CAM2027 mesh surface of %s: %s\n" % (name, exc))
        doc.removeObject(mesh_obj.Name)
        raise UserError("{name}: the 3D surface could not be built (a calculation process failed: {why}). Nothing was imported. Close other heavy programs or calculations to free memory, then click Import again to retry.",
                        name=name, why=str(exc))
    if shape is None:
        points, facets = mesh.Topology
        shape = _surface_from_topology(points, facets, tolerance)
    obj = doc.addObject("Part::Feature", mesh_obj.Name + "_surface")
    if FreeCAD.GuiUp and obj.ViewObject is not None:
        # affichage : le maillage d'origine (léger) ; la surface, utilisée pour les calculs, reste masquée
        # (sa triangulation pour la vue 3D prenait 40 à 60 s sur 215 000 faces)
        obj.ViewObject.Visibility = False
    obj.Shape = shape
    obj.addProperty("App::PropertyBool", MESH_SURFACE_PROPERTY, "CAM2027", "3D surface from a mesh: not a solid")
    setattr(obj, MESH_SURFACE_PROPERTY, True)
    if mesh_obj.Mesh.CountFacets > LIGHT_SURFACE_MIN_FACETS:
        make_light_surface(obj, mesh=mesh_obj.Mesh)
    name = mesh_obj.Label
    mesh_obj.Label = tr("{name} (mesh)", name=name)
    obj.Label = name
    doc.recompute()
    return obj


#: [F8] surface d'un maillage de plus de triangles que cela : ses faces ne sont pas enregistrées dans le projet
#: (``make_light_surface``). Carpe koï (1,15 M triangles) : ``<nom>_surface.Shape.brp`` de 1 365 Mo, 333 Mo
#: compressés, Fraiz figé ~1 min 40 à chaque copie de secours ; ses triangles en ``MeshKernel.bms`` : 35 Mo.
#: En dessous, la forme reste enregistrée (rapide à écrire, rien à reconstruire à l'ouverture).
LIGHT_SURFACE_MIN_FACETS = 20000
#: triangles d'origine d'une surface allégée (repère de la forme, sans son placement)
SURFACE_MESH_PROPERTY = "CAM2027SurfaceMesh"
#: surface allégée dont celle-ci partage les faces (copie retournée du recto-verso : seul le placement change)
SURFACE_SOURCE_PROPERTY = "CAM2027SurfaceSource"


def make_light_surface(obj, mesh=None, source=None):
    """[F8] Forme de la surface ``obj`` non enregistrée (``Transient``) ; à l'ouverture, ``restore_light_surface``
    la reconstruit des triangles ``mesh`` (gardés dans l'objet, en binaire : 30 fois moins que les faces) ou la
    reprend de la surface allégée ``source`` (mêmes faces partagées). Le placement de l'objet est enregistré."""
    if mesh is not None:
        import Mesh  # noqa: F401  (type de la propriété)

        local = mesh.copy()
        placement = local.Placement  # points de la forme = ceux de ``Topology`` : placement du maillage compris
        local.Placement = FreeCAD.Placement()
        local.transform(placement.toMatrix())
        if SURFACE_MESH_PROPERTY not in obj.PropertiesList:
            obj.addProperty("Mesh::PropertyMeshKernel", SURFACE_MESH_PROPERTY, "CAM2027",
                            "Triangles of the 3D surface: its faces are rebuilt from them when the project is opened")
            obj.setEditorMode(SURFACE_MESH_PROPERTY, 2)
        setattr(obj, SURFACE_MESH_PROPERTY, local)
    else:
        if SURFACE_SOURCE_PROPERTY not in obj.PropertiesList:
            obj.addProperty("App::PropertyLink", SURFACE_SOURCE_PROPERTY, "CAM2027",
                            "3D surface whose faces this one shares (rebuilt when the project is opened)")
            obj.setEditorMode(SURFACE_SOURCE_PROPERTY, 2)
        setattr(obj, SURFACE_SOURCE_PROPERTY, source)
    if "Transient" not in obj.getPropertyStatus("Shape"):
        obj.setPropertyStatus("Shape", "Transient")


def is_light_surface(obj):
    return "Transient" in obj.getPropertyStatus("Shape") and (
        SURFACE_MESH_PROPERTY in obj.PropertiesList or SURFACE_SOURCE_PROPERTY in obj.PropertiesList)


_REBUILD_FAILED = set()  # (dossier temporaire du document ouvert, objet) : reconstruction en échec
# [H5] reconstruction en cours : l'interface rafraîchie pendant le calcul (``keep_gui_alive``) relit le projet et la
# relançait sur la même surface encore vide (deux calculs, ~30 s de plus à l'ouverture de la carpe)
_REBUILDING = set()


def _rebuild_shape(mesh, keep=None):
    """Faces de ``mesh`` comme à l'import : par les processus de calcul de ``parallel_surface`` s'il existe [F5]
    (carpe : ~30 s au lieu de ~100 s en série), sinon en série. [P2] ``keep`` : dossier où les processus laissent
    les fichiers des blocs (cache) ; rien n'y est écrit en série."""
    try:
        from . import parallel_surface
    except ImportError:
        parallel_surface = None
    shape = None
    if parallel_surface is not None:
        if keep is not None and getattr(parallel_surface, "KEEPS_BATCHES", False):
            shape = parallel_surface.surface(mesh, MESH_SURFACE_TOLERANCE, keep=keep)
        else:
            shape = parallel_surface.surface(mesh, MESH_SURFACE_TOLERANCE)
    if shape is None:  # petit maillage, processus indisponibles, ou module absent
        points, facets = mesh.Topology
        shape = _surface_from_topology(points, facets, MESH_SURFACE_TOLERANCE)
    return shape


#: [P2] version du format du cache des surfaces rouvertes (changée : anciens caches ignorés et remplacés)
SURFACE_CACHE_VERSION = 1
SURFACE_CACHE_MANIFEST = "manifest.json"
#: [P2] dossier du cache (None : ``cache`` du dossier des données de l'utilisateur, jamais à côté du projet)
SURFACE_CACHE_ROOT = None
#: [P2] taille totale du cache au plus : au-delà, les entrées utilisées le moins récemment sont retirées
SURFACE_CACHE_MAX_BYTES = 2 * 1024 ** 3
#: [P2] ``0`` : pas de cache (``scripts\cam2027-tests.cmd`` : chaque test reconstruit, rien dans le dossier de
#: l'utilisateur) ; un ``SURFACE_CACHE_ROOT`` donné l'emporte
SURFACE_CACHE_ENV = "CAM2027_SURFACE_CACHE"


def _surface_cache_root():
    """[P2] Dossier du cache des surfaces : ``%LOCALAPPDATA%\\Fraiz\\cache\\<empreinte courte du dossier des
    données>`` : disque local (jamais le profil itinérant %APPDATA% : jusqu'à 2 Go), un sous-dossier par profil
    (un profil de test isolé a le sien)."""
    if SURFACE_CACHE_ROOT:
        return SURFACE_CACHE_ROOT
    import hashlib

    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache")
    profile = os.path.normcase(os.path.abspath(FreeCAD.getUserAppDataDir()))
    return os.path.join(base, "Fraiz", "cache", hashlib.sha256(profile.encode("utf-8")).hexdigest()[:12])


def _dir_size(folder):
    return sum(os.path.getsize(os.path.join(r, f)) for r, _d, files in os.walk(folder) for f in files)


def _evict_surface_cache(root, keep):
    """[P2] Entrées retirées, de la moins récemment utilisée (date du manifeste, remise à chaque lecture) à la plus
    récente, tant que le cache dépasse ``SURFACE_CACHE_MAX_BYTES`` ; ``keep`` (la nouvelle) en dernier."""
    import shutil

    entries = []
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if not name.startswith("surface-") or not os.path.isdir(path) or path == keep:  # seulement les siennes
            continue
        try:
            used = os.path.getmtime(os.path.join(path, SURFACE_CACHE_MANIFEST))
        except OSError:
            used = 0.0  # incomplète : retirée d'abord
        entries.append((used, path, _dir_size(path)))
    total = sum(e[2] for e in entries) + _dir_size(keep)
    for _used, path, size in sorted(entries):
        if total <= SURFACE_CACHE_MAX_BYTES:
            break
        shutil.rmtree(path, ignore_errors=True)
        total -= size
    if total > SURFACE_CACHE_MAX_BYTES:  # la nouvelle seule dépasse : pas gardée
        shutil.rmtree(keep, ignore_errors=True)


def _surface_cache_key(mesh):
    """[P2] Empreinte du contenu du maillage (sommets et triangles), de la tolérance et du format du cache."""
    import hashlib

    import numpy

    from .modelplace import mesh_arrays

    points, facets = mesh_arrays(mesh)
    h = hashlib.sha256()
    h.update(("fraiz-surface-cache %d %r|" % (SURFACE_CACHE_VERSION, float(MESH_SURFACE_TOLERANCE))).encode())
    h.update(numpy.ascontiguousarray(points, dtype="<f8").tobytes())
    h.update(numpy.ascontiguousarray(facets, dtype="<i8").tobytes())
    return h.hexdigest()


def _load_surface_cache(entry, key):
    """[P2] Faces gardées dans ``entry`` (dossier du cache) si complètes et de cette empreinte, sinon None."""
    import json

    import Part

    with open(os.path.join(entry, SURFACE_CACHE_MANIFEST), encoding="utf-8") as fp:
        info = json.load(fp)
    if info.get("version") != SURFACE_CACHE_VERSION or info.get("key") != key or not info.get("files"):
        return None
    for name, size in info["files"]:  # fichier tronqué ou absent : rien relu
        if os.path.basename(name) != name or os.path.getsize(os.path.join(entry, name)) != size:
            return None
    from .operations import keep_gui_alive

    kids = []
    for name, _size in info["files"]:
        shape = Part.Shape()
        shape.importBinary(os.path.join(entry, name))
        kids += shape.childShapes()
        keep_gui_alive()
    if len(kids) != info.get("blocks"):
        return None
    os.utime(os.path.join(entry, SURFACE_CACHE_MANIFEST), None)  # dernière utilisation (retrait LRU)
    return Part.Compound(kids)


def _write_surface_cache(entry, key, shape):
    """[P2] Complète le dossier ``entry`` (fichiers des blocs déjà écrits par les processus, sinon la forme en un
    fichier) et son manifeste, écrit en dernier."""
    import json

    if shape.ShapeType != "Compound":
        return False
    names = sorted(n for n in os.listdir(entry) if n.endswith(".bin"))
    if not names:  # construit en série (petit maillage) : la forme, en un fichier
        shape.exportBinary(os.path.join(entry, "b000000.bin"))
        names = ["b000000.bin"]
    files = [[name, os.path.getsize(os.path.join(entry, name))] for name in names]
    with open(os.path.join(entry, SURFACE_CACHE_MANIFEST), "w", encoding="utf-8") as fp:
        json.dump({"version": SURFACE_CACHE_VERSION, "key": key, "files": files,
                   "blocks": len(shape.childShapes())}, fp)
    return True


def _cached_surface(obj, mesh):
    """[P2] Faces de la surface allégée ``obj`` : relues du cache de Fraiz (``_surface_cache_root``, jamais à côté
    du projet) s'il a ce maillage, cette tolérance et ce format, sinon reconstruites (``_rebuild_shape``, en
    parallèle) et gardées dans le cache (``SURFACE_CACHE_MAX_BYTES`` au plus, retrait LRU). Le cache ne fait jamais
    échouer l'ouverture ni n'affiche d'erreur : illisible, absent ou dossier non inscriptible, la reconstruction."""
    import shutil

    if SURFACE_CACHE_ROOT is None and os.environ.get(SURFACE_CACHE_ENV) == "0":  # tests : reconstruction seule
        return _rebuild_shape(mesh)
    try:
        root = _surface_cache_root()
        key = _surface_cache_key(mesh)
    except Exception as exc:
        FreeCAD.Console.PrintLog("Fraiz: surface cache key of %s: %s\n" % (obj.Label, exc))
        return _rebuild_shape(mesh)
    entry = os.path.join(root, "surface-%s" % key[:32])
    if os.path.isdir(entry):
        try:
            shape = _load_surface_cache(entry, key)
        except Exception as exc:
            shape = None
            FreeCAD.Console.PrintLog("Fraiz: surface cache of %s unreadable (%s): rebuilt\n" % (obj.Label, exc))
        if shape is not None:
            return shape
        shutil.rmtree(entry, ignore_errors=True)
    staging = os.path.join(root, ".%s.tmp%d" % (os.path.basename(entry), os.getpid()))
    try:
        shutil.rmtree(staging, ignore_errors=True)
        os.makedirs(staging)
    except OSError:  # dossier du cache impossible : sans cache
        staging = None
    try:
        shape = _rebuild_shape(mesh, keep=staging)
    except Exception:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        raise
    if staging is not None:
        try:
            if _write_surface_cache(staging, key, shape):
                os.replace(staging, entry)
                _evict_surface_cache(root, entry)
        except Exception as exc:
            FreeCAD.Console.PrintLog("Fraiz: surface cache of %s not written (%s)\n" % (obj.Label, exc))
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    return shape


def restore_light_surface(obj):
    """[F8] Surface allégée rouverte (forme vide) : faces reconstruites, placement gardé, document non modifié.
    Retourne True si la forme a été remise."""
    import Part

    if not is_light_surface(obj) or not obj.Shape.isNull():
        return False
    if SURFACE_MESH_PROPERTY in obj.PropertiesList:
        mesh = getattr(obj, SURFACE_MESH_PROPERTY)
        key = (obj.Document.TransientDir, obj.Name)  # ce document ouvert : rouvert, il est réessayé
        if not mesh.CountFacets or key in _REBUILD_FAILED or key in _REBUILDING:
            return False
        _REBUILDING.add(key)
        try:
            shape = _cached_surface(obj, mesh)  # [P2] cache à côté du projet, sinon reconstruction
        except Exception as exc:  # processus de calcul en échec : pas de reprise en série, ni de nouvel essai seul
            _REBUILD_FAILED.add(key)
            FreeCAD.Console.PrintError("Fraiz: the faces of the 3D surface %s could not be rebuilt (%s): reopen the project to retry\n"
                                       % (obj.Label, exc))
            return False
        finally:
            _REBUILDING.discard(key)
    else:
        src = getattr(obj, SURFACE_SOURCE_PROPERTY)
        if src is None:
            return False
        restore_light_surface(src)
        if src.Shape.isNull():
            return False
        shape = Part.getShape(src, noElementMap=True)
    gdoc = None
    if FreeCAD.GuiUp:
        import FreeCADGui

        gdoc = FreeCADGui.getDocument(obj.Document.Name)
    modified = gdoc.Modified if gdoc is not None else None
    placement = obj.Placement  # affecter la forme remet le placement à celui de la forme
    # [N1] forme placée avant d'être affectée : le placement remis après la mettait à jour une seconde fois
    # (~1,5 s d'interface figée par mise à jour pour la carpe, son fournisseur de vue relit la forme même masqué)
    shape.Placement = placement
    obj.Shape = shape
    if not obj.Placement.isSame(placement, 0.0):
        obj.Placement = placement
    obj.purgeTouched()
    if gdoc is not None:
        gdoc.Modified = modified
    open_docs = {getattr(d, "Uid", d.Name) for d in FreeCAD.listDocuments().values()}
    for key in [k for k in _RESTORED if k[0] not in open_docs]:  # documents fermés : leurs faces libérées
        del _RESTORED[key]
    _RESTORED[(getattr(obj.Document, "Uid", obj.Document.Name), obj.Name)] = obj.Shape
    return True


#: [L1] faces des surfaces allégées telles que reconstruites à l'ouverture (forme gardée : ``isSame`` sûr)
_RESTORED = {}


def restored_shape(obj):
    """[L1] Forme de la surface allégée ``obj`` reconstruite à l'ouverture de ce document (None si elle ne l'a pas
    été) : tant que ``obj`` a encore cette forme, son relief est celui de l'enregistrement."""
    return _RESTORED.get((getattr(obj.Document, "Uid", obj.Document.Name), obj.Name))


def surface_clone(src):
    """Clone de pièce du job pour une surface 3D (comme ``Job.createModelResourceClone``) sans recopier ses faces.
    Le clone Draft (même objet, même Proxy) est construit ici : ``Draft.clone`` différait une mise en forme qui
    listait deux fois les 578 000 faces (2,5 s d'interface figée) et son recalcul les recopiait en reconstruisant
    leur carte des éléments. Le clone reçoit la forme de la surface telle quelle (mêmes faces, partagées) et n'est
    pas à recalculer ; il suit ensuite la surface comme un clone Draft ordinaire."""
    import Part
    from draftobjects.clone import Clone

    clone = src.Document.addObject("Part::FeaturePython", "Clone")
    clone.addExtension("Part::AttachExtensionPython")
    Clone(clone)
    clone.Objects = [src]
    clone.Label = "Model-%s" % src.Label
    clone.addProperty("App::PropertyString", "PathResource")
    clone.PathResource = "Model"
    if clone.ViewObject:
        import Path.Base.Gui.IconViewProvider

        Path.Base.Gui.IconViewProvider.Attach(clone.ViewObject, "BaseGeometry")
        clone.ViewObject.Visibility = False  # avant la forme : sinon elle est triangulée pour la vue
        clone.ViewObject.Transparency = 80
    # comme le recalcul du clone (``Part.getShape``), sans carte des éléments : ``src.Shape`` en reconstruisait
    # une à l'affectation (forme marquée par la surface) ; place aussi le clone comme la surface
    clone.Shape = Part.getShape(src, noElementMap=True)
    clone.Proxy.props_changed_clear()
    clone.purgeTouched()
    light_surface_clone(clone)
    if FreeCAD.GuiUp:
        import FreeCADGui

        # ``Draft.clone`` sélectionnait le clone (« Ajouter une opération » part de la sélection) : la sélection
        # d'avant ne doit pas rester ; sélectionner les 578 000 faces figeait l'interface 2,4 s, sans sélection
        # l'opération prend toute la pièce
        FreeCADGui.Selection.clearSelection()
    return clone


def light_surface_clone(clone):
    """[C1] Forme du clone d'une surface de maillage non enregistrée (``Transient``) : le projet gardait deux fois
    les faces (``<nom>_surface.Shape.brp`` et ``Clone.Shape.brp``, 491 Mo chacune pour la figurine, plusieurs
    minutes par enregistrement). Rouvert, le clone reçoit de nouveau la forme de la surface (partagée, sans
    copie ni recalcul) ; le document ne passe pas pour modifié. Retourne True si la forme a été remise."""
    import Part

    if "Transient" not in clone.getPropertyStatus("Shape"):
        clone.setPropertyStatus("Shape", "Transient")
    objects = getattr(clone, "Objects", None) or []
    if len(objects) != 1 or not clone.Shape.isNull() or objects[0].Shape.isNull():
        return False
    src = objects[0]
    gdoc = None
    if FreeCAD.GuiUp:
        import FreeCADGui

        gdoc = FreeCADGui.getDocument(clone.Document.Name)
    modified = gdoc.Modified if gdoc is not None else None
    placement = clone.Placement  # le clone garde son placement, comme le recalcul du clone Draft
    shape = Part.getShape(src, noElementMap=True)
    scale = getattr(clone, "Scale", FreeCAD.Vector(1, 1, 1))
    if (scale - FreeCAD.Vector(1, 1, 1)).Length > 1e-12:  # clone Draft mis à l'échelle (jamais fait par Fraiz)
        shape = shape.copy()
        inner = shape.Placement
        shape.Placement = FreeCAD.Placement()
        m = FreeCAD.Matrix()
        m.scale(scale)
        shape.transformShape(m, False, True)
        shape.Placement = inner
    shape.Placement = placement  # [N1] une seule mise à jour de la forme (voir ``restore_light_surface``)
    clone.Shape = shape
    if not clone.Placement.isSame(placement, 0.0):
        clone.Placement = placement
    proxy = getattr(clone, "Proxy", None)
    if hasattr(proxy, "props_changed_clear"):
        proxy.props_changed_clear()
    clone.purgeTouched()
    if gdoc is not None:
        gdoc.Modified = modified
    return True


def is_mesh_surface(obj):
    return bool(getattr(obj, MESH_SURFACE_PROPERTY, False))


def is_mesh_model(obj):
    """Surface d'un maillage ou son clone dans le job : une pièce 3D, jamais un dessin (ses arêtes ne sont pas à
    compter : 578 000 faces de la figurine, 0,7 s à les compter, 23 s à les lister)."""
    return is_mesh_surface(obj) or any(is_mesh_surface(s) for s in getattr(obj, "Objects", None) or [])


def mesh_to_solid(doc, mesh_obj, tolerance=0.05):
    """Convertit un maillage fermé en solide Part affiné ; le maillage est masqué (lent sur gros maillages)."""
    import Part
    import Mesh  # noqa: F401

    mesh = mesh_obj.Mesh
    if not mesh.isSolid():
        raise UserError("{mesh}: open mesh, cannot convert", mesh=mesh_obj.Label)
    shape = Part.Shape()
    shape.makeShapeFromMesh(mesh.Topology, tolerance)
    solid = Part.makeSolid(shape)
    try:
        refined = solid.removeSplitter()
        if refined.isValid() and refined.Solids:
            solid = refined
    except Exception:
        pass
    obj = doc.addObject("Part::Feature", mesh_obj.Name + "_solid")
    obj.Shape = solid
    name = mesh_obj.Label
    mesh_obj.Label = tr("{name} (mesh)", name=name)  # d'abord : le solide reçoit alors le nom exact du fichier
    obj.Label = name
    if FreeCAD.GuiUp and mesh_obj.ViewObject is not None:
        mesh_obj.ViewObject.Visibility = False
    doc.recompute()
    return obj


SUPPORTED_EXTENSIONS = (".step", ".stp", ".brep", ".brp", ".iges", ".igs", ".stl", ".obj", ".3mf", ".ast", ".ply",
                        ".off", ".svg", ".dxf")
