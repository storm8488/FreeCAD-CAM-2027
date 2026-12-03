# SPDX-License-Identifier: LGPL-2.1-or-later
"""Usinage d'un dessin 2D dans un panneau (flux « à la Aspire »).

Le dessin (SVG, DXF) est posé sur le dessus du panneau, à **Z = 0** ; le panneau
va de ``-épaisseur`` à 0 (zéro pièce sur le dessus de la matière, usage courant
en défonceuse bois). Pour chaque vecteur fermé, une face plane ``<nom>_Face`` est
ajoutée au modèle : les stratégies qui travaillent sur des faces (poche 2D,
V-carving) l'utilisent, celles qui travaillent sur des arêtes (contour,
gravure, chanfrein) utilisent le vecteur lui-même.
"""

import FreeCAD

from ..i18n import UserError
import Part

SHEET_NAME = "CAM2027Sheet"
FACE_SUFFIX = "_Face"
#: objets vecteurs : importés (Part::Feature) et dessinés dans l'atelier, paramétriques [C4] (Part::FeaturePython)
VECTOR_TYPES = ("Part::Feature", "Part::FeaturePython")


def vector_objects(doc):
    """Objets du document portant des arêtes sans solide (vecteurs importés), hors faces générées."""
    from .importers import is_mesh_model

    out = []
    for o in doc.Objects:
        if o.Name.endswith(FACE_SUFFIX) or o.Name.startswith("Clone") or o.TypeId not in VECTOR_TYPES:
            continue
        if is_mesh_model(o):  # surface d'un maillage importé : une pièce, pas un dessin
            continue
        if o.Name.endswith(("_Preview", "_FlatArea")):  # aperçu d'enroulement, zone de fond plat : pas des dessins
            continue
        shape = getattr(o, "Shape", None)
        # [N4] compter sans créer les listes ``Edges`` / ``Solids`` : sur une pièce importée (des milliers
        # d'arêtes) c'était 0,6-0,7 s d'interface figée à l'ouverture des pages du flux 2D (incrustation…)
        if shape is None or shape.isNull() or not shape.countElement("Edge") or shape.countElement("Solid"):
            continue
        out.append(o)
    return out


def closed_wires(obj):
    shape = obj.Shape
    wires = list(shape.Wires)
    if not wires and shape.Edges:
        try:
            wires = [Part.Wire(e) for e in Part.sortEdges(shape.Edges)]
        except Part.OCCError:
            wires = []
    return [w for w in wires if w.isClosed()]


def _inside(poly, pts):
    """Points ``pts`` (m × 2) dans le polygone ``poly`` (n × 2), règle pair-impair."""
    import numpy as np

    x, y = pts[:, 0][:, None], pts[:, 1][:, None]
    x0, y0 = poly[:, 0][None, :], poly[:, 1][None, :]
    x1, y1 = np.roll(poly[:, 0], -1)[None, :], np.roll(poly[:, 1], -1)[None, :]
    cross = (y0 > y) != (y1 > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xi = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
    return np.count_nonzero(cross & (x < xi), axis=1) % 2 == 1


def nested_faces(wires):
    """[T4] Faces de contours fermés plans imbriqués (trous, îlots dans les trous...), comme
    ``FaceMakerBullseye`` mais avec l'imbrication calculée sur les polygones discrétisés et chaque face posée
    directement sur le plan, contours orientés (extérieur dans le sens trigonométrique, trous en sens horaire) :
    Bullseye et Cheese comparent chaque contour aux faces déjà faites par OpenCascade (dragon tracé,
    186 contours : 21 s d'interface figée). Retourne ``None`` (Bullseye prend la main) si les contours ne sont
    pas dans un plan horizontal ou si l'aire d'une face n'est pas celle attendue."""
    import numpy as np

    if len(wires) < 2:
        return None
    boxes = [w.BoundBox for w in wires]
    z = boxes[0].ZMin
    if any(b.ZLength > 1e-6 or abs(b.ZMin - z) > 1e-6 for b in boxes):
        return None
    polys = []
    for w in wires:
        pts = np.array([(p.x, p.y) for p in w.discretize(Deflection=0.005)], dtype=float)
        if len(pts) > 1 and np.allclose(pts[0], pts[-1]):
            pts = pts[:-1]
        if len(pts) < 3:
            return None
        polys.append(pts)
    signed = [0.5 * float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1])) for p in polys]
    area = [abs(a) for a in signed]
    lo = np.array([p.min(axis=0) for p in polys])
    hi = np.array([p.max(axis=0) for p in polys])
    n = len(polys)
    # trois sommets répartis de chaque contour : contenu dans un autre si la majorité y est (contacts ponctuels)
    samples = [p[[0, len(p) // 3, (2 * len(p)) // 3]] for p in polys]
    parent = [None] * n
    depth = [0] * n
    order = sorted(range(n), key=lambda i: -area[i])
    for k, i in enumerate(order):
        for j in reversed(order[:k]):  # plus petit contenant d'abord
            if area[j] <= area[i] or np.any(lo[i] < lo[j] - 1e-9) or np.any(hi[i] > hi[j] + 1e-9):
                continue
            if np.count_nonzero(_inside(polys[j], samples[i])) >= 2:
                parent[i] = j
                depth[i] = depth[j] + 1
                break
    plane = Part.Plane(FreeCAD.Vector(0, 0, z), FreeCAD.Vector(0, 0, 1))

    def oriented(i, ccw):
        return wires[i] if (signed[i] > 0) == ccw else wires[i].reversed()

    faces = []
    # comme Bullseye : faces dans l'ordre des diagonales de boîte décroissantes (même ordre d'usinage)
    for i in sorted(range(n), key=lambda i: -float(np.hypot(*(hi[i] - lo[i])))):
        if depth[i] % 2:
            continue
        holes = [h for h in range(n) if parent[h] == i]
        try:
            face = Part.Face(plane, [oriented(i, True)] + [oriented(h, False) for h in holes])
        except Part.OCCError:
            return None
        # aires exactes des contours (arcs compris) : un trou mal placé ou mal orienté change l'aire
        exact = [Part.Face(wires[k]).Area for k in [i] + holes]
        expected = exact[0] - sum(exact[1:])
        if face.isNull() or expected <= 0 or abs(face.Area - expected) > 1e-6 * max(1.0, exact[0]):
            return None
        faces.append(face)
    if not faces:
        return None
    return faces[0] if len(faces) == 1 else Part.makeCompound(faces)


def make_faces(doc, vectors):
    """Crée une face plane par vecteur fermé (trous intérieurs respectés) ; retourne les objets créés."""
    faces = []
    for o in vectors:
        existing = doc.getObject(o.Name + FACE_SUFFIX)
        if existing is not None:  # [C4] face déjà créée (job recréé) : gardée
            faces.append(existing)
            continue
        from . import vectors as vecmod

        if vecmod.is_parametric(o):  # [C4] vecteur dessiné : face paramétrique qui le suit
            face = vecmod.make_face(doc, o)
            faces.extend([face] if face is not None else [])
            continue
        wires = closed_wires(o)
        if not wires:
            continue
        face = nested_faces(wires)
        if face is None:
            try:
                face = Part.makeFace(wires, "Part::FaceMakerBullseye")
            except Exception:
                face = Part.Face(wires[0])
        f = doc.addObject("Part::Feature", o.Name + FACE_SUFFIX)
        f.Label = o.Label + FACE_SUFFIX
        if FreeCAD.GuiUp and f.ViewObject is not None:
            # [N4] cachée avant de recevoir sa forme : FreeCAD ne construit pas l'affichage d'un objet caché (il
            # le fera s'il est montré) ; affichée puis cachée, la face d'un dessin de 186 contours figeait
            # l'interface 0,6 s (« Brut et montage »)
            f.ViewObject.Visibility = False
        f.Shape = face
        faces.append(f)
    return faces


#: stratégies qui attendent une face (les autres prennent les arêtes du vecteur)
FACE_STRATEGIES = ("pocket2d", "offsetpocket", "vcarve", "pocket", "adaptive", "millface")
#: stratégies qui suivent le tracé entier d'une arête de dessin choisie (Astra C101 : une arête du rectangle cliquée
#: dans la vue 3D, seule cette arête était gravée)
OUTLINE_STRATEGIES = ("engrave",)


def outline_edges(obj, subs):
    """Arêtes ``EdgeN`` des tracés (contours) de ``obj`` qui contiennent les arêtes ``subs`` ; ``subs`` inchangé
    pour une arête hors de tout tracé."""
    shape = obj.Shape
    edges = shape.Edges
    picked = [shape.getElement(s) for s in subs]
    keep = set()
    for wire in shape.Wires:
        wire_edges = wire.Edges
        if any(p.isSame(e) for p in picked for e in wire_edges):
            keep |= {i for i, e in enumerate(edges) if any(e.isSame(w) for w in wire_edges)}
    names = {"Edge%d" % (i + 1) for i in keep} | set(subs)
    return sorted(names, key=lambda n: int(n[4:]))


def expand_drawing_base(doc, kind, base):
    """Remplace un vecteur sélectionné « entier » par ce que la stratégie attend.

    ``base`` : liste ``(objet, sous-éléments)``. Un vecteur sans sous-élément devient sa face
    générée (``Face1``) pour une stratégie à faces, ou toutes ses arêtes sinon. Une face générée
    sélectionnée entière devient ``Face1``. Le reste est inchangé.
    """
    from .importers import is_mesh_surface

    out = []
    for obj, subs in base or []:
        subs = list(subs)
        source = obj
        # clone du job -> objet source
        for attr in ("Objects", "Base"):
            inner = getattr(obj, attr, None)
            if isinstance(inner, list) and len(inner) == 1:
                inner = inner[0]
            if inner is not None and hasattr(inner, "Shape") and hasattr(inner, "Name"):
                source = inner
                break
        is_face_obj = source.Name.endswith(FACE_SUFFIX)
        # [C1] comptés, pas listés : ``Shape.Edges`` d'une surface de maillage (Part::Feature aussi) construisait
        # 1 million d'arêtes à chaque opération sur la figurine (28 s, 4 Go gardés jusqu'à la fermeture)
        is_vector = (not is_face_obj and source.TypeId in VECTOR_TYPES and not is_mesh_surface(source)
                     and source.Shape.countElement("Solid") == 0 and source.Shape.countElement("Face") == 0
                     and source.Shape.countElement("Edge") > 0)
        if subs and is_vector and kind in OUTLINE_STRATEGIES and all(s.startswith("Edge") for s in subs):
            out.append((obj, outline_edges(obj, subs)))
            continue
        if subs or not (is_vector or is_face_obj):
            out.append((obj, subs))
            continue
        if kind in FACE_STRATEGIES:
            face = source if is_face_obj else doc.getObject(source.Name + FACE_SUFFIX)
            if face is None:
                raise UserError("{source} is not a closed profile: no face for this strategy", source=source.Label)
            out.append((face, ["Face%d" % (i + 1) for i in range(len(face.Shape.Faces))]))  # texte : une face par lettre
        elif is_face_obj:
            vector = doc.getObject(source.Name[: -len(FACE_SUFFIX)])
            out.append((vector or source, ["Edge%d" % (i + 1) for i in range(len((vector or source).Shape.Edges))]))
        else:
            out.append((source, ["Edge%d" % (i + 1) for i in range(len(source.Shape.Edges))]))
    return out


def job_panel(job):
    """Panel or stock of a drawing-only job; None when the job contains a 3D part."""
    from .importers import is_mesh_model

    panel = None
    for clone in job.Model.Group:
        source = clone
        for attr in ("Objects", "Base"):
            inner = getattr(clone, attr, None)
            if isinstance(inner, list) and len(inner) == 1:
                inner = inner[0]
            if inner is not None and hasattr(inner, "Name"):
                source = inner
                break
        if source.Name == SHEET_NAME:
            panel = clone
            continue
        # C281: stock-first projects have drawing clones and generated faces, but no CAM2027Sheet.
        # A mesh surface (even flat) or a non-planar model must keep the part gouge check.
        shape = getattr(clone, "Shape", None)
        if (is_mesh_model(clone) or shape is None or shape.isNull() or shape.countElement("Solid")
                or not shape.countElement("Edge") or shape.BoundBox.ZLength > 1e-6):
            return None
    return panel if panel is not None else (job.Stock if job.Model.Group else None)


def cut_zone(zmap, base, reach):
    """[C159] Colonnes de ``zmap`` qu'une opération sur un dessin peut couper : à ``reach`` mm ou moins des arêtes des
    dessins de sa géométrie, ou dans leurs faces et contours fermés (poche, texture : l'intérieur ; le côté gardé d'un
    contour n'est pas distingué). ``None`` si sa géométrie n'est pas un dessin plan (pièce, brut, rien)."""
    import math

    from . import sim

    np = sim._np()
    items = list(getattr(base, "Base", None) or [])
    if not items:  # Engrave also accepts whole drawings through BaseShapes instead of selected edges.
        items = [(obj, []) for obj in getattr(base, "BaseShapes", None) or []]
    if not items:
        return None
    faces, pts = [], []
    step = max(zmap.res, 0.25)
    for obj, _subs in items:  # dessin entier : une arête choisie ne fait pas d'un autre trait du dessin une entaille
        shape = getattr(obj, "Shape", None)
        if shape is None or shape.isNull() or shape.Solids:
            return None
        faces += shape.Faces
        for wire in shape.Wires:
            if wire.isClosed():
                try:
                    faces.append(Part.Face(wire))
                except Exception:  # contour non plan ou croisé : sa bande autour des arêtes reste
                    pass
        for edge in shape.Edges:
            pts += [(p.x, p.y) for p in edge.discretize(Distance=step)]
    zone = np.zeros((zmap.nx, zmap.ny), dtype=bool)
    if faces:
        zone |= np.isfinite(sim.model_heights(zmap, faces))
    if pts:
        reach = reach + step / 2.0  # entre deux points de l'arête
        k = int(math.ceil(reach / zmap.res))
        d = (np.arange(-k, k + 1) * zmap.res)
        disc = (d[:, None] ** 2 + d[None, :] ** 2) <= reach * reach
        cells = np.unique(np.floor((np.array(pts) - (zmap.x0, zmap.y0)) / zmap.res).astype(int), axis=0)
        for i, j in cells:
            i0, i1, j0, j1 = max(0, i - k), min(zmap.nx, i + k + 1), max(0, j - k), min(zmap.ny, j + k + 1)
            if i0 < i1 and j0 < j1:
                zone[i0:i1, j0:j1] |= disc[i0 - i + k:i1 - i + k, j0 - j + k:j1 - j + k]
    return zone


def make_sheet(doc, vectors, thickness, margin=10.0, rect=None):
    """Panneau rectangulaire sous le dessin : englobe les vecteurs + ``margin``, dessus à Z = 0.

    ``rect`` = ``(x, y, largeur, longueur)`` : panneau de taille imposée (imbrication)."""
    if thickness <= 0:
        raise UserError("sheet thickness <= 0")
    bb = None
    for o in vectors:
        bb = o.Shape.BoundBox if bb is None else bb.united(o.Shape.BoundBox)
    if bb is None:
        raise UserError("no vector to machine")
    if abs(bb.ZMax - bb.ZMin) > 1e-6:
        raise UserError("the drawing is not flat (Z from {zmin:.3f} to {zmax:.3f})", zmin=bb.ZMin, zmax=bb.ZMax)
    for o in vectors:
        if abs(bb.ZMin) > 1e-9:
            o.Placement.move(FreeCAD.Vector(0, 0, -bb.ZMin))
    sheet = doc.addObject("Part::Feature", SHEET_NAME)
    sheet.Label = "Sheet %.3g mm" % thickness
    if rect is not None:
        x, y, w, h = (float(v) for v in rect)
        if bb.XMin < x - 1e-6 or bb.YMin < y - 1e-6 or bb.XMax > x + w + 1e-6 or bb.YMax > y + h + 1e-6:
            raise UserError("the drawing does not fit in the {w:.0f} x {h:.0f} mm sheet", w=w, h=h)
        sheet.Shape = Part.makeBox(w, h, thickness, FreeCAD.Vector(x, y, -thickness))
    else:
        sheet.Shape = Part.makeBox(bb.XLength + 2 * margin, bb.YLength + 2 * margin, thickness,
                                   FreeCAD.Vector(bb.XMin - margin, bb.YMin - margin, -thickness))
    if FreeCAD.GuiUp and sheet.ViewObject is not None:
        # parcours sous Z 0 visibles à travers le panneau
        sheet.ViewObject.Transparency = 70
        sheet.ViewObject.ShapeColor = (0.80, 0.66, 0.45)
    return sheet
