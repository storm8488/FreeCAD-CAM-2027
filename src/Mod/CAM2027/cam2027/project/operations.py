# SPDX-License-Identifier: LGPL-2.1-or-later
"""Création d'opérations CAM à partir d'une spécification simple.

Chaque opération reçoit son propre ``ToolController`` portant les valeurs
copiées du préréglage au moment de la création (« valeurs utilisées dans
l'opération »). Le registre du projet mémorise l'assemblage, le préréglage et
les valeurs résolues.

Les stratégies disponibles sont celles de FreeCAD CAM 1.0/1.1. Les limites
connues (par type) sont dans ``STRATEGIES[kind]["limits"]`` et reprises dans la
documentation. La poche FreeCAD n'est pas une ébauche adaptative : l'ébauche
adaptative est l'opération ``adaptive`` (algorithme de Kalman/Adaptive de
FreeCAD, engagement contrôlé en 2D).
"""

from ..i18n import Msg, UserError
import csv
import importlib
import math
import os
import sys

STRATEGIES = {
    "profile": {
        "module": "Path.Op.Profile",
        "label": "2D contour (profile)",
        "params": ("Side", "Direction", "OffsetExtra", "UseComp", "processHoles", "processPerimeter",
                   "processCircles", "StepDown", "StartDepth", "FinalDepth", "FinishDepth",
                   "ClearanceHeight", "SafeHeight", "EnableRotation"),
        "limits": "Lead-in/out are provided by dressups (not inline); tabs via the Holding Tags dressup.",
    },
    "contour2027": {
        "module": "cam2027.project.contour",
        "label": "2D contour (exact offsets, ramp entry, lead arcs, tabs)",
        "params": ("Side", "Direction", "processHoles", "Dogbones", "StepDown", "StockToLeave", "FinishingPass",
                   "EntryStyle", "RampAngle", "LeadInOut", "LeadRadius", "TabCount", "TabWidth", "TabHeight",
                   "StartDepth", "FinalDepth", "ClearanceHeight", "SafeHeight"),
        "limits": "Closed contours (whole part seen from above without selection, flat faces, closed edges or drawings), "
                  "offset exactly and emitted as lines and arcs; ramp along the contour (or helix) from one level to "
                  "the next, tangent arcs on the free side, tabs placed on the longest straight segments; open "
                  "edges are ignored.",
    },
    "pocket": {
        "module": "Path.Op.Pocket",
        "label": "2.5D pocket (offset / zigzag)",
        "params": ("CutMode", "StepOver", "ZigZagAngle", "OffsetPattern", "ClearingPattern", "StartAt", "ExtraOffset",
                   "KeepToolDown", "MinTravel", "UseOutline", "StepDown", "StartDepth", "FinalDepth",
                   "FinishDepth", "ClearanceHeight", "SafeHeight", "HelixAngle", "HelixDiameterLimit"),
        "limits": "Offset/zigzag/spiral patterns are NOT adaptive (no engagement control); use 'adaptive'.",
    },
    "offsetpocket": {
        "module": "cam2027.project.offsetpocket",
        "label": "2D pocket (offset passes, every floor in one operation, helical entry)",
        "params": ("StepDown", "StepOver", "StockToLeave", "HelixAngle", "HelixDiameterLimit", "StartDepth", "FinalDepth",
                   "ClearanceHeight", "SafeHeight"),
        "limits": "Flat horizontal faces (drawing faces, pocket floors), vertical walls; offset passes from the inside "
                  "out, the last one along the walls; a pocket floor of a solid is cut down to its own height, a "
                  "drawing face down to the final depth; zones narrower than the tool are skipped and reported.",
    },
    "pocket2d": {
        "module": "Path.Op.PocketShape",
        "label": "2D pocket (inside a drawing contour)",
        "params": ("CutMode", "StepOver", "ZigZagAngle", "OffsetPattern", "ClearingPattern", "StartAt", "ExtraOffset",
                   "KeepToolDown", "MinTravel", "UseOutline", "StepDown", "StartDepth", "FinalDepth",
                   "FinishDepth", "ClearanceHeight", "SafeHeight"),
        "limits": "Works on flat faces (the faces generated from closed drawing contours); depth set by the "
                  "start / final depth, walls vertical.",
    },
    "adaptive": {
        "module": "Path.Op.Adaptive",
        "label": "2D adaptive roughing (controlled engagement)",
        "params": ("Side", "OperationType", "Tolerance", "StepOver", "LiftDistance", "KeepToolDownRatio",
                   "StockToLeave", "HelixAngle", "HelixConeAngle", "HelixDiameterLimit", "ForceInsideOut",
                   "FinishingProfile", "UseHelixArcs", "UseOutline", "StepDown", "StartDepth", "FinalDepth",
                   "FinishDepth", "ClearanceHeight", "SafeHeight"),
        "limits": "2D engagement control only (no 3D rest-aware adaptive). Computation is single-threaded C++.",
    },
    "drilling": {
        "module": "Path.Op.Drilling",
        "label": "Drilling (G81/G82/G83 cycles)",
        "params": ("PeckEnabled", "PeckDepth", "DwellEnabled", "DwellTime", "RetractHeight", "ExtraOffset",
                   "RetractMode", "StartDepth", "FinalDepth", "ClearanceHeight", "SafeHeight"),
        "limits": "Hole recognition is by selected circular edges/faces; no automatic hole feature recognition.",
    },
    "millface": {
        "module": "Path.Op.MillFace",
        "label": "Facing",
        "params": ("BoundaryShape", "StepOver", "CutMode", "ZigZagAngle", "OffsetPattern", "ClearingPattern", "StepDown",
                   "StartDepth", "FinalDepth", "ClearanceHeight", "SafeHeight", "ExcludeRaisedAreas",
                   "ClearEdges"),
        "limits": "Flat faces only; with 'ClearEdges' the tool centre passes just beyond the face edges.",
    },
    "engrave": {
        "module": "Path.Op.Engrave",
        "label": "Engrave (follow edges)",
        "params": ("StartVertex", "StepDown", "StartDepth", "FinalDepth", "ClearanceHeight", "SafeHeight"),
        "limits": "Constant depth along selected edges/wires.",
    },
    "vcarve": {
        "module": "Path.Op.Vcarve",
        "label": "V-carve (variable depth, Voronoi medial axis)",
        "params": ("Discretize", "Colinear", "Tolerance", "StartDepth", "FinalDepth", "ClearanceHeight",
                   "SafeHeight"),
        "limits": "Depth limited by the final depth; for wide areas use Machine > Flat depth clearing (flat end mill, V-bit outline, sharp corners).",
    },
    "helix": {
        "module": "Path.Op.Helix",
        "label": "Helical boring",
        "params": ("Direction", "StartSide", "StepOver", "StartRadius", "StepDown", "StartDepth",
                   "FinalDepth", "ClearanceHeight", "SafeHeight"),
        "limits": "",
    },
    "slot": {
        "module": "Path.Op.Slot",
        "label": "Slot",
        "params": ("CustomPoint1", "CustomPoint2", "Reference1", "Reference2", "ExtendRadius", "CutPattern",
                   "ExtendPathStart", "ExtendPathEnd", "LayerMode", "PathOrientation", "ReverseDirection",
                   "StepDown", "StartDepth", "FinalDepth", "ClearanceHeight", "SafeHeight"),
        "limits": "Without selected geometry the slot runs between the two custom points (XY at the start depth).",
    },
    "stockrough": {
        "module": "cam2027.project.stockrough",
        "label": "2.5D roughing on the stock model (all depths, every body protected)",
        "params": ("StepDown", "StepOver", "StockToLeave", "RestMachining", "Resolution", "HelixAngle", "HelixDiameterLimit",
                   "WallPass", "StepRest", "MaxStepHeight", "StartDepth", "FinalDepth", "ClearanceHeight", "SafeHeight"),
        "limits": "Flat, bull-nose or ball end mill; clears the whole stock above the part level by level on a height map shared with the "
                  "material check (pocket floors at every depth in one operation, other bodies never cut); helical "
                  "entries, raster passes then a wall pass; steps remain on slopes (intermediate levels with 'step rest', then a "
                  "3D finishing).",
    },
    "rough3d": {
        "module": "Path.Op.Adaptive",
        "label": "3D roughing (adaptive, stock to model)",
        "params": ("StepOver", "StepDown", "StockToLeave", "Tolerance", "LiftDistance", "KeepToolDownRatio",
                   "HelixAngle", "HelixConeAngle", "HelixDiameterLimit", "UseHelixArcs", "ForceInsideOut",
                   "FinishingProfile", "StartDepth", "FinalDepth", "ClearanceHeight", "SafeHeight"),
        "limits": "Clears the stock around the selected raised faces level by level (adaptive, flat end mill), leaving "
                  "'stock to leave' for a 3D finishing pass; steps remain between levels.",
    },
    "surface3d": {
        "module": "Path.Op.Surface",
        "label": "3D surface finishing (parallel / zigzag / offset, OpenCamLib)",
        "params": ("CutPattern", "CutPatternAngle", "CutMode", "StepOver", "SampleInterval", "BoundBox",
                   "BoundaryAdjustment", "DepthOffset", "LayerMode", "StepDown", "OptimizeLinearPaths",
                   "LinearDeflection", "AngularDeflection", "StartDepth", "FinalDepth", "ClearanceHeight", "SafeHeight"),
        "limits": "3-axis drop-cutter (OpenCamLib) following the surface; best with a ball or bull nose mill; "
                  "no rest machining from a previous roughing; rotational scan (4th axis) not exposed.",
    },
    "waterline": {
        "module": "Path.Op.Waterline",
        "label": "3D constant-Z finishing (waterline, OpenCamLib)",
        "params": ("Algorithm", "CutMode", "LayerMode", "StepDown", "SampleInterval", "BoundBox", "BoundaryAdjustment",
                   "DepthOffset", "ClearLastLayer", "OptimizeLinearPaths", "LinearDeflection", "AngularDeflection",
                   "StartDepth", "FinalDepth", "ClearanceHeight", "SafeHeight"),
        "limits": "Contours at constant Z, suited to steep walls (pair it with 3D surface finishing for flat areas); "
                  "multi-pass layers spaced by the step down.",
    },
    "threadmill": {
        "module": "Path.Op.ThreadMilling",
        "label": "Thread milling (helical, internal / external)",
        "params": ("ThreadOrientation", "ThreadType", "ThreadName", "ThreadFit", "MajorDiameter", "MinorDiameter",
                   "Pitch", "TPI", "Passes", "Direction", "LeadInOut", "StartDepth", "FinalDepth",
                   "ClearanceHeight", "SafeHeight"),
        "limits": "Needs a thread mill; the helix always runs over the whole thread length (tool teeth count "
                  "unused), tool crest taken as 0; the thread must be pre-drilled (no clearing op linked).",
    },
    "chamfer": {
        "module": "Path.Op.Deburr",
        "label": "Chamfer / deburr (edges)",
        "params": ("Width", "ExtraDepth", "Direction", "EntryPoint", "StepDown", "ClearanceHeight", "SafeHeight"),
        "limits": "Selected edges or a flat face outline; depth derives from the tool angle (chamfer / V-bit); "
                  "no collision check with adjacent walls.",
    },    "scallop": {
        "module": "cam2027.project.scallop",
        "label": "3D constant scallop finishing (steep and shallow, OpenCamLib)",
        "params": ("ScallopHeight", "SteepShallow", "ThresholdAngle", "SampleInterval", "DepthOffset", "BoundBox",
                   "LinearDeflection", "StartDepth", "FinalDepth", "ClearanceHeight", "SafeHeight"),
        "limits": "Ball or bull nose mill; passes offset along the surface from the boundary (constant 3D step); "
                  "steep-and-shallow mode cuts at constant Z above the threshold angle; no rest machining.",
    },
    "flat3d": {
        "module": "cam2027.project.flatfinish",
        "label": "3D flat areas finishing (offset passes at each flat height)",
        "params": ("StepOver", "StockToLeave", "DepthOffset", "ClearanceHeight", "SafeHeight"),
        "limits": "Horizontal flat faces reachable from above (part top, pocket floors), each at its exact height, "
                  "tool kept inside the flat area; run it after roughing (plunges straight down at the start of "
                  "each area).",
    },
    "pencil": {
        "module": "cam2027.project.pencil",
        "label": "3D corner rest finishing (pencil, ball end mill)",
        "params": ("ReferenceDiameter", "StepOver", "Threshold", "MaxSlope", "ClearanceHeight", "SafeHeight"),
        "limits": "Passes along the inner corners left by a larger reference ball (fillets smaller than its "
                  "radius), heights by OpenCamLib on the triangulated part; every pass starts from the safe height.",
    },
}

#: valeurs par défaut de FreeCAD pour un filet sans type explicite
DEFAULT_THREAD_TYPE = "MetricInternal6H"

#: stratégies qui travaillent sur des trous : sans sélection, FreeCAD détecte tous les trous
#: cylindriques plus grands que l'outil (``findAllHoles``)
HOLE_STRATEGIES = ("drilling", "helix", "threadmill")
#: ébauche 3D en mode classique (FreeCAD 1.0) : au-delà, le calcul fige l'interface plusieurs minutes
MAX_CLASSIC_ROUGH_FACES = 200

_MILLS = ("endmill", "bullnose", "ballend")
#: types d'outil de la bibliothèque proposés pour chaque stratégie, dans l'ordre de préférence (le premier
#: présent est présélectionné), d'après l'usage de chaque fraise dans Fusion, limités aux formes que FreeCAD
#: sait calculer et simuler :
#: - surfaçage : fraise à surfacer (son usage), puis fraise deux tailles ou torique ;
#: - contour 2D : fraises deux tailles / torique / boule, et queue d'aronde, à rainurer, lollipop pour les
#:   contre-dépouilles et rainures latérales ;
#: - poches, adaptative, hélice : fraises qui coupent au centre (pas de fraise à surfacer ni à rainurer) ;
#: - ébauche 3D : deux tailles, torique, boule (Fusion accepte la boule en ébauche adaptative) ;
#: - finitions 3D : boule d'abord, torique, conique à bout rond, deux tailles ;
#: - perçage : foret, ou fraise deux tailles en plongée ; filetage : fraise à fileter ;
#: - V-carving, chanfrein : outils à pointe en V ; gravure : en V, boule ou deux tailles.
TOOLS_FOR = {
    "profile": _MILLS + ("dovetail", "slot", "lollipop"), "pocket": _MILLS, "pocket2d": _MILLS,
    "adaptive": ("endmill", "bullnose"), "millface": ("facemill", "endmill", "bullnose"),
    "slot": _MILLS + ("slot",), "helix": ("endmill", "bullnose"),
    "rough3d": ("endmill", "bullnose", "ballend"), "surface3d": ("ballend", "bullnose", "taperedball", "endmill"),
    "waterline": ("ballend", "bullnose", "endmill"), "drilling": ("drill", "endmill"), "threadmill": ("threadmill",),
    "vcarve": ("vbit", "engrave", "chamfer"), "engrave": ("vbit", "engrave", "chamfer", "ballend", "endmill"),
    "chamfer": ("chamfer", "vbit", "engrave"),
    "flat3d": ("endmill", "bullnose", "facemill"),
    "stockrough": ("endmill", "bullnose", "ballend"),
    "offsetpocket": ("endmill", "bullnose"),
    "contour2027": ("endmill", "bullnose", "ballend"),
    "pencil": ("ballend",),
    "scallop": ("ballend", "bullnose"),
}


def tool_fits(kind, tool):
    """L'outil convient-il à la stratégie ? (V-carving : outil à pointe en V, etc.)"""
    allowed = TOOLS_FOR.get(kind)
    if allowed is None:
        return True
    if tool.tool_type not in allowed:
        return False
    if kind in ("vcarve", "chamfer") and not tool.geometry.tip_included_angle_deg:
        return False
    return True


def tool_rank(kind, tool):
    allowed = TOOLS_FOR.get(kind) or ()
    return allowed.index(tool.tool_type) if tool.tool_type in allowed else len(allowed)


def _horizontal_planes(shape, tol=1e-6):
    for i, f in enumerate(shape.Faces, 1):
        if f.Surface.__class__.__name__ == "Plane" and abs(f.BoundBox.ZMax - f.BoundBox.ZMin) < tol:
            yield i, f


def pocket_floor_faces(obj, tol=1e-6, others=()):
    """Fonds de poche d'un solide : faces planes horizontales strictement entre le dessous et le dessus, sans
    matière au-dessus d'elles. Un fond sous un surplomb n'est pas accessible par le dessus : la poche FreeCAD
    l'extrude vers le haut et usine à travers le surplomb. ``others`` : formes des autres corps du job, dont la
    matière compte aussi (cavité du socle du chauffage Vz330 fermée par le couvercle, un autre corps)."""
    import FreeCAD

    shape = obj.Shape
    bb = shape.BoundBox
    shapes = [shape] + [o for o in others if o is not None and not o.isNull() and o.Solids]
    top = max(s.BoundBox.ZMax for s in shapes)
    # Matière dans la colonne au-dessus du fond ⇔ une face non verticale de la pièce y entre (en montant depuis
    # un point de matière, on sort par une telle face, toujours dans la colonne). Le test face à face sur les
    # seules faces voisines (boîtes englobantes) écarte vite les fonds dégagés ; l'intersection complète avec
    # la pièce (lente : 1553 faces → 9 s pour 135 fonds) ne tranche plus que les fonds douteux.
    tilted = []
    for g in (g for s in shapes for g in s.Faces):
        try:
            vertical = g.Surface.__class__.__name__ == "Plane" and abs(g.normalAt(0, 0).z) < 1e-9
        except Exception:
            vertical = False
        if not vertical:
            tilted.append((g, g.BoundBox))
    out = []
    for i, f in _horizontal_planes(shape, tol):
        if not bb.ZMin + 1e-3 < f.BoundBox.ZMin < bb.ZMax - 1e-3:
            continue
        above = f.copy()
        above.translate(FreeCAD.Vector(0, 0, 1e-3))
        column = above.extrude(FreeCAD.Vector(0, 0, top - f.BoundBox.ZMin + 1.0))
        if _column_touched(column, tilted) and any(column.common(s).Volume > 1e-3 for s in shapes):
            continue
        out.append("Face%d" % i)
    return out


def _column_touched(column, faces, eps=1e-6):
    cb = column.BoundBox
    for g, gb in faces:
        if (gb.XMax <= cb.XMin + eps or gb.XMin >= cb.XMax - eps or gb.YMax <= cb.YMin + eps
                or gb.YMin >= cb.YMax - eps or gb.ZMax <= cb.ZMin + eps):
            continue
        if g.common(column).Area > eps:
            return True
    return False


def top_faces(obj, tol=1e-6):
    """Faces planes horizontales au sommet du solide (surfaçage)."""
    top = obj.Shape.BoundBox.ZMax
    return ["Face%d" % i for i, f in _horizontal_planes(obj.Shape, tol) if abs(f.BoundBox.ZMax - top) < 1e-3]


def stock_top_face(stock):
    """Nom de la face du dessus du brut (surfaçage sans face plane au sommet de la pièce)."""
    faces = stock.Shape.Faces
    k = max(range(len(faces)), key=lambda i: (faces[i].BoundBox.ZMin, faces[i].Area))
    return "Face%d" % (k + 1)


def auto_geometry(kind, models):
    """Géométrie choisie sans sélection : ``[(objet, sous-éléments)]``, ``[]`` si rien de pertinent, ``None``
    quand la stratégie travaille sur la pièce entière."""
    if kind in ("pocket", "pocket2d", "adaptive", "offsetpocket"):  # poche 2D : faces planes (fonds trouvés, comme la poche)
        finder = pocket_floor_faces
    elif kind == "millface":
        finder = top_faces
    elif kind == "flat3d":
        from .flatfinish import flat_faces as finder
    else:
        return None
    out = []
    for obj in models:
        shape = getattr(obj, "Shape", None)
        if shape is None or not shape.Solids:
            continue
        if finder is pocket_floor_faces:
            subs = finder(obj, others=[getattr(o, "Shape", None) for o in models if o is not obj])
        else:
            subs = finder(obj)
        if subs:
            out.append((obj, subs))
    return out


def whole_part_means_auto(kind, base):
    """True si ``base`` ne contient que des pièces entières (aucun sous-élément) pour une stratégie qui n'usine
    que des faces : comme sans sélection, la géométrie automatique s'applique. La poche 2D sur la pièce
    sélectionnée entière échouait (« choisir les faces à évider », profondeur finale restée à 0 : Astra C026, C028)."""
    return kind in ("millface", "offsetpocket") and bool(base) and all(not subs for _o, subs in base)


def drawing_faces(doc, base):
    """Dessin 2D sélectionné entier (sans sous-élément) : ses faces. Une face de dessin (« Cercle_Face », plate, sans
    solide) donne ses faces ; un vecteur fermé (« Cercle ») donne celles de sa face générée ``<nom>_Face``. Avant, la
    poche les prenait pour « toute la pièce » et cherchait seule des fonds : « rien à usiner trouvé » (C116)."""
    from . import sheet as sheetmod

    out = []
    for obj, subs in base or []:
        shape = getattr(obj, "Shape", None)
        flat = (not subs and shape is not None and not shape.isNull() and not shape.countElement("Solid")
                and shape.BoundBox.ZLength <= 1e-6)
        if flat and not shape.countElement("Face"):
            gen = doc.getObject(obj.Name + sheetmod.FACE_SUFFIX)
            if gen is not None and getattr(gen, "Shape", None) is not None and gen.Shape.countElement("Face"):
                obj, shape = gen, gen.Shape
        if flat and shape.countElement("Face"):
            out.append((obj, ["Face%d" % (i + 1) for i in range(shape.countElement("Face"))]))
        else:
            out.append((obj, subs))
    return out


def floor_groups(base, tol=1e-3):
    """Fonds de poche de ``base`` regroupés par hauteur, du plus haut au plus bas : ``[(z, base)]`` ; None si
    ``base`` contient autre chose que des faces planes horizontales. FreeCAD usine des fonds sélectionnés
    ensemble jusqu'au plus haut d'entre eux (disque WobbleRing : logements d'écrou à 141,57 laissés à 142,58)."""
    import Part

    groups = {}
    for obj, subs in base or []:
        for sub in subs:
            if not sub.startswith("Face"):
                return None
            face = obj.Shape.getElement(sub)
            if not isinstance(face.Surface, Part.Plane) or face.BoundBox.ZLength > 1e-6:
                return None
            z = face.BoundBox.ZMin
            key = next((k for k in groups if abs(k - z) <= tol), z)
            group = groups.setdefault(key, [])
            entry = next((e for e in group if e[0] is obj), None)
            if entry is None:
                group.append((obj, [sub]))
            else:
                entry[1].append(sub)
    return [(z, groups[z]) for z in sorted(groups, reverse=True)] if groups else None


def floors_have_islands(base):
    """True si un fond de ``base`` entoure de la matière (îlot, tube autour d'un trou...) ; False si ses trous
    sont vides sur toute la hauteur (trou débouchant d'un logement d'écrou du disque WobbleRing). Sans îlot, la
    poche 2D et l'adaptative peuvent usiner le contour extérieur seul (``UseOutline``), comme Fusion qui laisse
    ouvert un trou : le fond seul y est un anneau de 1,1 mm où une fraise de 3 mm ne passe pas. La colonne
    entière au-dessus du trou est testée (un îlot en anneau est vide en son centre : entaille de 1,6 mm sur le
    chauffage avec le seul centre)."""
    import FreeCAD
    import Part

    for obj, subs in base or []:
        shape = obj.Shape
        top = shape.BoundBox.ZMax
        for sub in subs:
            face = shape.getElement(sub)
            z = face.BoundBox.ZMax
            for w in face.Wires:
                if w.isSame(face.OuterWire):
                    continue
                inner = Part.Face(w)
                inner.translate(FreeCAD.Vector(0, 0, 1e-3))
                column = inner.extrude(FreeCAD.Vector(0, 0, top - z + 1.0))
                if column.common(shape).Volume > 1e-6:
                    return True
    return False


def largest_tool_for(base, precision=0.05):
    """Plus grand diamètre de fraise qui entre dans au moins une des faces de ``base`` (fonds de poche trouvés
    automatiquement), à ``precision`` près ; None sans face plane. Sert à dire pourquoi une poche ne donne
    aucun parcours (disque WobbleRing : logements de 26,5 mm², fraise de 6 mm proposée par défaut)."""
    best = None
    for obj, subs in base or []:
        for sub in subs:
            face = obj.Shape.getElement(sub)
            lo, hi = 0.0, max(face.BoundBox.XLength, face.BoundBox.YLength)

            def fits(d):
                try:
                    return bool(face.makeOffset2D(-d / 2.0).Faces)
                except Exception:
                    return False

            while hi - lo > precision:
                mid = (lo + hi) / 2.0
                if fits(mid):
                    lo = mid
                else:
                    hi = mid
            best = lo if best is None else max(best, lo)
    return best


def thread_table(thread_type):
    """Lignes (dict) de la table FreeCAD des filets standard ``Mod/CAM/Data/Threads``."""
    import FreeCAD

    mod = strategy_module("threadmill")
    filename = mod.ThreadTypeData.get(thread_type)
    if filename is None:
        raise UserError("thread type without a standard table: {thread_type}", thread_type=repr(thread_type))
    path = os.path.join(FreeCAD.getHomePath(), "Mod", "CAM", "Data", "Threads", filename)
    with open(path, "r", newline="", encoding="utf-8") as fp:
        return list(csv.DictReader(fp))


def thread_names(thread_type=DEFAULT_THREAD_TYPE):
    return [row["name"] for row in thread_table(thread_type)]


def thread_spec(thread_type, name, fit=50):
    """Propriétés ThreadMilling d'un filet standard (comme le panneau FreeCAD).

    ``fit`` (0-100) interpole entre les tolérances min et max des diamètres.
    """
    rows = [r for r in thread_table(thread_type) if r["name"] == name]
    if not rows:
        raise UserError("thread {name} not in the {table} table", name=repr(name), table=thread_type)
    row = rows[0]
    f = float(fit) / 100.0
    major = float(row["dMajorMin"]) + (float(row["dMajorMax"]) - float(row["dMajorMin"])) * f
    minor = float(row["dMinorMin"]) + (float(row["dMinorMax"]) - float(row["dMinorMin"])) * f
    spec = {"ThreadType": thread_type, "ThreadName": name, "ThreadFit": int(fit)}
    if thread_type in strategy_module("threadmill").ThreadTypesImperial:
        tpi = int(row["tpi"])
        spec.update({"TPI": tpi, "Pitch": 25.4 / tpi, "MajorDiameter": major * 25.4, "MinorDiameter": minor * 25.4})
    else:
        spec.update({"TPI": 0, "Pitch": float(row["pitch"]), "MajorDiameter": major, "MinorDiameter": minor})
    return spec


#: avant-trou d'un filet : diamètre mineur de la table, à cette marge près (mm)
TAP_DRILL_TOLERANCE = 0.15


def fit_thread_to_holes(op, tool, params):
    """Filetage sans sélection : FreeCAD retient tous les trous de la pièce, quel que soit leur diamètre (un
    filet M6 dans un trou de 4,1 mm entaille la pièce). Garde les trous percés pour un même filet (diamètre
    entre les diamètres mineurs de la table, à ``TAP_DRILL_TOLERANCE`` près) : le filet demandé s'il en a,
    sinon celui qui en a le plus, parmi les filets que l'outil peut fraiser (pas dans sa plage, diamètre
    majeur au-delà de son diamètre). Retourne ``(params, nombre de trous gardés, diamètres écartés)``."""
    from .. import compat26

    holes = [(b, sub, float(compat26.hole_diameter(op, b, sub))) for b, subs in op.Base for sub in subs]
    if not holes:
        return params, 0, []
    thread_type = params.get("ThreadType", DEFAULT_THREAD_TYPE)
    imperial = thread_type in strategy_module("threadmill").ThreadTypesImperial
    scale = 25.4 if imperial else 1.0
    g = tool.geometry
    groups = {}
    for row in thread_table(thread_type):
        pitch = 25.4 / int(row["tpi"]) if imperial else float(row["pitch"])
        if pitch < (g.pitch_min or 0.0) - 1e-6 or pitch > g.pitch + 1e-6 or float(row["dMajorMin"]) * scale <= g.diameter:
            continue
        lo = float(row["dMinorMin"]) * scale - TAP_DRILL_TOLERANCE
        hi = float(row["dMinorMax"]) * scale + TAP_DRILL_TOLERANCE
        hits = [h for h in holes if lo <= h[2] <= hi]
        if hits:
            groups[row["name"]] = (hits, pitch)
    if not groups:
        raise UserError("No hole of the part is drilled for a thread this tool can mill (hole diameters: {d} mm): select the holes, or drill them to the tap drill size first",
                        d=", ".join("%.2f" % d for d in sorted({round(h[2], 2) for h in holes})))
    name = params.get("ThreadName")
    if name not in groups:
        name = max(groups, key=lambda n: (len(groups[n][0]), groups[n][1]))  # le plus de trous, puis pas gros
    kept = groups[name][0]
    base = {}
    for b, sub, _d in kept:
        base.setdefault(b.Name, (b, []))[1].append(sub)
    op.Base = list(base.values())
    params = dict(params)
    for key in ("MajorDiameter", "MinorDiameter", "Pitch", "TPI"):
        params.pop(key, None)
    params.update(thread_spec(thread_type, name, params.get("ThreadFit", 50)))
    set_params(op, params)
    others = sorted({round(h[2], 2) for h in holes if h not in kept})
    return params, len(kept), others

def resolve_params(kind, tool, params):
    """Complète les paramètres d'une stratégie à partir de l'outil de la bibliothèque.

    Fraisage de filets : un ``ThreadName`` est résolu en diamètres/pas via la
    table FreeCAD ; sans pas ni TPI, le pas (maximal) de l'outil est utilisé ;
    le pas demandé doit rester dans la plage ``pitch_min``..``pitch`` de l'outil.
    """
    params = dict(params or {})
    if kind == "rough3d":
        defaults = {"Side": "Outside", "OperationType": "Clearing", "StockToLeave": 0.5}
        for key, value in defaults.items():
            params.setdefault(key, value)
        return params
    if kind != "threadmill":
        return params
    if tool.tool_type != "threadmill":
        raise UserError("thread milling needs a “threadmill” tool (tool: {tool_type})", tool_type=tool.tool_type)
    g = tool.geometry
    if "ThreadName" in params and "MajorDiameter" not in params:
        params.setdefault("ThreadType", DEFAULT_THREAD_TYPE)
        params.update(thread_spec(params["ThreadType"], params["ThreadName"], params.get("ThreadFit", 50)))
    if not params.get("TPI") and "Pitch" not in params:
        params["Pitch"] = g.pitch
    pitch = 25.4 / params["TPI"] if params.get("TPI") else float(params["Pitch"])
    if pitch < (g.pitch_min or 0.0) - 1e-6 or pitch > g.pitch + 1e-6:
        raise UserError("thread pitch {pitch:.3f} mm outside the range of tool {tool} ({low:.3f}-{high:.3f} mm)",
                        pitch=pitch, tool=tool.name, low=g.pitch_min or 0.0, high=g.pitch)
    return params


#: stratégies 3D dont les niveaux de passe ne servent qu'en mode « Multi-pass »
_LAYERED = ("surface3d", "waterline")
#: recouvrement 0 % refusé par FreeCAD avec une erreur brute (adaptative : « Caught an unknown exception! »,
#: hélice : « Invalid value for parameter 'step_over' »)
_STEP_OVER_REQUIRED = ("adaptive", "rough3d", "helix")
#: échantillonnage OpenCamLib : intervalle 0 = 6 Go en 30 s (surface 3D) ou plantage (Z constant) ; 0,001 mm sur
#: 86 x 66 mm = 6,4 Go (Z constant) ; 0,0001 mm = plus de 300 s et 4,4 Go (surface 3D) ; marge de contour de
#: 10 000 mm = plantage natif (Z constant). Au-delà de ce nombre de points estimé (grille du Z constant, points des
#: passes de la surface 3D), refus
_SAMPLED = ("surface3d", "waterline")
MAX_SAMPLES = 25000000
#: [N1] T3-15 : ébauche sur brut, travail des disques de fraise sur la grille (cellules x cellules du disque) ;
#: mesuré sur 86 x 66 mm, fraise 3 mm : 0,15 mm = 9e7 (8 s), 0,1 mm = 4,4e8 (27 s), 0,06 mm = 3,3e9 (219 s),
#: 0,01 mm (ramené à 0,056 par la grille de 2 millions de cellules) : plus de 25 min. Au-delà, refus
MAX_ROUGH_WORK = 1.0e9
#: [N1] T3-15 : finition des plats, passes de décalage estimées par zone (demi-largeur du brut / pas) ; 1 % d'une
#: fraise de 3 mm sur 86 x 66 mm = 1 100 passes, 144 s ; 2 % = 550 passes, 71 s
MAX_FLAT_PASSES = 600


def _rough_work(area, resolution, radius):
    """Travail estimé de l'ébauche sur brut (``stockrough.plan``) : cellules de la grille x cellules du disque."""
    from . import sim

    res = max(resolution, math.sqrt(area / (sim.MAX_CELLS * 0.9)))
    return (area / (res * res)) * math.pi * (radius / res + 0.75) ** 2


def finest_rough_resolution(area, radius):
    """Plus petite résolution (mm, arrondie au centième au-dessus) dont le travail reste sous ``MAX_ROUGH_WORK``."""
    lo, hi = 1e-3, 10.0
    for _i in range(60):
        mid = (lo + hi) / 2.0
        if _rough_work(area, mid, radius) > MAX_ROUGH_WORK:
            lo = mid
        else:
            hi = mid
    return math.ceil(hi * 100.0 - 1e-9) / 100.0


def check_params(kind, params, op=None, bounds=None, tool_diameter=None):
    """Refuse avant de les appliquer les valeurs qui figent le calcul ou que FreeCAD rejette par une erreur Python
    brute (« float division by zero » pour une passe axiale nulle, T3) : passe axiale nulle ou négative, nombre de
    passes de profondeur démesuré (profondeur finale à -100 000 mm : 4 Go et plus de 150 s pour la poche). Les
    valeurs absentes de ``params`` sont lues sur ``op`` (modification), sinon non contrôlées (création) ; ``bounds`` :
    brut (``stock_bounds``) et ``tool_diameter`` pour estimer l'échantillonnage des finitions 3D."""
    from .stockrough import depth_levels

    meta = STRATEGIES.get(kind)
    if meta is None:
        return

    def value(name):
        v = (params or {}).get(name)
        if v is None and op is not None and name in op.PropertiesList:
            v = getattr(op, name)
        if v is None:
            return None
        try:
            return float(getattr(v, "Value", v))
        except (TypeError, ValueError):
            pass
        try:  # [C2] « 30 mm » : texte avec unité, accepté par FreeCAD
            import FreeCAD

            return float(FreeCAD.Units.Quantity(str(v)).Value)
        except Exception:
            return None

    from . import families

    name = families.STRATEGY_INFO.get(kind, {}).get("short") or meta["label"]  # nom de la page « Ajouter »
    if kind in _STEP_OVER_REQUIRED and "StepOver" in (params or {}):
        over = value("StepOver")
        if over is not None and over <= 0:
            raise UserError("{what}: the step over must be above 0 %", what=Msg(name))
    if bounds:
        size = max(bounds["length"], bounds["width"], bounds["height"])
        for key in ("StockToLeave", "OffsetExtra", "ExtraOffset"):
            leave = value(key) if key in (params or {}) and key in meta["params"] else None
            if leave is not None and abs(leave) > size:  # 1 000 000 mm : ébauche 3D figée plus de 390 s (T3)
                raise UserError("{what}: the stock to leave ({v} mm) is larger than the stock ({s} mm)",
                                what=Msg(name), v="%g" % leave, s="%g" % size)
    if kind == "chamfer" and tool_diameter and "Width" in (params or {}):
        width = value("Width")
        if width is not None and width > tool_diameter / 2.0 + 1e-6:  # 10 000 mm : coupe à Z -17 301 (T3)
            raise UserError("{what}: the chamfer width ({w} mm) is larger than the tool radius ({r} mm)",
                            what=Msg(name), w="%g" % width, r="%g" % (tool_diameter / 2.0))
    if kind == "helix" and bounds and "StartRadius" in (params or {}):
        radius = value("StartRadius")
        size = max(bounds["length"], bounds["width"], bounds["height"])
        if radius is not None and radius > size:  # [N1] T3-14 : 1 000 000 mm accepté, parcours à X 1 000 006
            raise UserError("{what}: the start radius ({r} mm) is larger than the stock ({s} mm)",
                            what=Msg(name), r="%g" % radius, s="%g" % size)
    if kind == "stockrough" and "Resolution" in (params or {}):
        res = value("Resolution")
        if res is not None and res <= 0:  # 0 : la plus fine grille admise, plus de 150 s sur une petite pièce
            raise UserError("{what}: the resolution must be above 0 (now {s} mm)", what=Msg(name), s="%g" % res)
        if res is not None and res > 0 and bounds and tool_diameter:
            area = max(bounds["length"] * bounds["width"], 1e-6)
            if _rough_work(area, res, tool_diameter / 2.0) > MAX_ROUGH_WORK:
                raise UserError("{what}: a {s} mm resolution is too fine for this stock and a {d} mm tool (the computation would take many minutes): use at least {m} mm",
                                what=Msg(name), s="%g" % res, d="%g" % tool_diameter,
                                m="%g" % finest_rough_resolution(area, tool_diameter / 2.0))
    if kind == "flat3d" and "StepOver" in (params or {}) and bounds and tool_diameter:
        over = value("StepOver")
        if over is not None and over > 0:
            step = tool_diameter * min(over, 100.0) / 100.0
            passes = min(bounds["length"], bounds["width"]) / 2.0 / step
            if passes > MAX_FLAT_PASSES:
                least = math.ceil(100.0 * min(bounds["length"], bounds["width"]) / 2.0 / MAX_FLAT_PASSES / tool_diameter)
                raise UserError("{what}: a {o} % step over gives about {n} passes per flat area with a {d} mm tool (the computation would take minutes): use at least {m} %",
                                what=Msg(name), o="%g" % over, n="%d" % passes, d="%g" % tool_diameter, m="%d" % least)
    if kind in _SAMPLED and ("SampleInterval" in (params or {}) or "BoundaryAdjustment" in (params or {})):
        si = value("SampleInterval")
        if si is not None and si <= 0:
            raise UserError("{what}: the sample interval must be above 0 (now {s} mm)", what=Msg(name), s="%g" % si)
        if si is not None and bounds:
            grow = 2.0 * max(0.0, value("BoundaryAdjustment") or 0.0)  # zone usinée grossie de chaque côté
            length, width = bounds["length"] + grow, bounds["width"] + grow
            if kind == "waterline":
                n = (length / si + 1) * (width / si + 1)  # grille de balayage OpenCamLib
            else:  # passes parallèles espacées du recouvrement, un point tous les ``si`` le long de chacune
                over = (value("StepOver") or 100.0) / 100.0 * (tool_diameter or 1.0)
                n = (max(length, width) / si + 1) * (min(length, width) / max(over, 1e-3) + 1)
            if n > MAX_SAMPLES:
                raise UserError("{what}: {n} surface samples with a {s} mm sample interval, increase the sample interval",
                                what=Msg(name), n="%d" % n, s="%g" % si)
    if "StartDepth" in (params or {}) or "FinalDepth" in (params or {}):
        # [C2] profondeur finale saisie au-dessus du départ : remplacée en silence par une passe à pleine profondeur
        # (contour, ébauche sur brut) ou usinage dans le vide (FreeCAD) ; refusée pour toutes les stratégies
        top, bottom = value("StartDepth"), value("FinalDepth")
        if top is not None and bottom is not None and bottom > top + 1e-6:
            raise UserError("{what}: the final depth ({f} mm) is above the start depth ({s} mm)",
                            what=Msg(name), f="%g" % bottom, s="%g" % top)
    step = value("StepDown") if "StepDown" in meta["params"] else None
    if step is None:
        return
    start, final = value("StartDepth"), value("FinalDepth")
    single = kind in _LAYERED and (params or {}).get(
        "LayerMode", getattr(op, "LayerMode", None) if op is not None else None) != "Multi-pass"
    if single or start is None or final is None or start <= final:
        # passe unique (FreeCAD divise quand même par la passe : refusée à 0), profondeurs inconnues ou inversées
        # (signalées par la stratégie)
        start, final = 1.0, 0.0
    depth_levels(start, final, step, Msg(name))


def _own_strategy_resources(strategy, kind):
    """Ressources de vue d'une stratégie propre à CAM2027 : les siennes (``gui_resources()``, finition à crête
    constante) sinon une page FreeCAD vide, comme elle (l'éditeur CAM2027 porte les réglages). Sans cela,
    les finitions des plats et des angles échouaient à l'ajout (« gui_resources »)."""
    if hasattr(strategy, "gui_resources"):
        return strategy.gui_resources()
    import Path.Op.Gui.Base as PathOpGui

    page = getattr(strategy, "TaskPanelOpPage", None)
    if page is None:
        class TaskPanelOpPage(PathOpGui.TaskPanelPage):
            def getForm(self):
                from ..gui.qt import QtWidgets

                return QtWidgets.QWidget()

            def getFields(self, obj):
                pass

            def setFields(self, obj):
                pass

            def getSignalsForUpdate(self, obj):
                return []

        TaskPanelOpPage.__module__ = strategy.__name__  # retrouvée à la réouverture du document
        strategy.TaskPanelOpPage = page = TaskPanelOpPage
    label = STRATEGIES[kind]["label"]
    return PathOpGui.CommandResources(kind, strategy.Create, page, "CAM_3DSurface", label, None, label)


def strategy_module(kind):
    if kind not in STRATEGIES:
        raise UserError("unknown strategy: {kind} (available: {available})",
                        kind=repr(kind), available=", ".join(sorted(STRATEGIES)))
    mod = importlib.import_module(STRATEGIES[kind]["module"])
    if kind in ("adaptive", "rough3d"):
        patch_adaptive_slicing(mod)
    if kind == "surface3d":
        patch_surface_keepalive()
        patch_surface_tapered_ball()
    if kind in ("surface3d", "waterline"):
        patch_surface_models()
    if kind == "waterline":
        from . import parallel_waterline

        parallel_waterline.install(mod)
    if kind == "pocket":
        patch_pocket(mod)
    if kind in ("pocket2d", "adaptive"):
        patch_combine_faces()
    if kind == "pocket2d":
        patch_pocket2d(mod)
    if kind == "vcarve":
        patch_vcarve(mod)
    if kind == "profile":
        patch_profile_models(mod)
    return mod


#: [M1] données de travail que les opérations FreeCAD laissent sur leur proxy après le calcul : la liste des
#: commandes (doublon de ``obj.Path``, une commande Python et son tableau de paramètres C++ par ligne), les contours
#: de l'adaptative, les sections et formes d'enlèvement OpenCascade de la poche et du contour, les niveaux de la poche
#: 2D préparés par ``parallel_pocket``. Toutes sont refaites
#: au début du calcul suivant (``ObjectOp.execute`` / ``opExecute``) et lues nulle part ailleurs ; gardées, elles
#: suivaient chaque opération vivante et chaque opération supprimée encore dans la pile d'annulation.
TRANSIENT_ATTRIBUTES = ("commandlist", "pathArray", "insidePathArray", "outsidePathArray", "stockPathArray",
                        "sectionShapes", "removalshapes", "horiz", "vert", "horizontal", "vertical", "vWires",
                        "exts", "outlines", "bodies", "_cam2027_face_sections")
#: une longue liste est vidée par tranches : libérer d'un coup les commandes de l'ébauche 3D de ``rv-bittray``
#: figeait l'interface 2,5 s en passe complète (le ``GuiTicker`` ne rend la main qu'entre deux instructions Python)
RELEASE_CHUNK = 20000


def release_transients(proxy):
    """Libère les données de travail du dernier calcul (``TRANSIENT_ATTRIBUTES``) du proxy d'une opération."""
    state = getattr(proxy, "__dict__", None)
    if not state:
        return
    for name in TRANSIENT_ATTRIBUTES:
        value = state.get(name)
        if value is None:
            continue
        state[name] = None
        if type(value) is list:
            while len(value) > RELEASE_CHUNK:
                del value[-RELEASE_CHUNK:]


def patch_release_transients():
    """[M1] ``ObjectOp.execute`` de FreeCAD (toutes les opérations) suivi de ``release_transients`` : le parcours
    est déjà dans ``obj.Path``, rien d'autre ne change."""
    import Path.Op.Base as PathOp

    cls = PathOp.ObjectOp
    original = cls.execute
    if getattr(original, "cam2027_release", False):
        return

    def execute(self, obj):
        try:
            return original(self, obj)
        finally:
            release_transients(self)

    execute.cam2027_release = True
    execute.cam2027_keepout = getattr(original, "cam2027_keepout", False)  # correctif des zones déjà posé
    cls.execute = execute


def patch_surface_keepalive():
    """Finition 3D : FreeCAD simplifie chaque ligne du balayage (``PathUtils.simplify3dLine``) ; on y rend la
    main à l'interface (``keep_gui_alive``), sans rien changer au calcul."""
    import PathScripts.PathUtils as PathUtils

    original = getattr(PathUtils, "simplify3dLine", None)
    if original is None or getattr(original, "cam2027_patched", False):
        return

    def simplify(line, tolerance=1e-4):
        keep_gui_alive()
        if len(line) < SIMPLIFY_NUMPY_MIN:
            return original(line, tolerance=tolerance)
        return simplify_3d_line(line, tolerance)

    simplify.cam2027_patched = True
    PathUtils.simplify3dLine = simplify
    _patch_pattern_edges()


def patch_surface_tapered_ball():
    """Finition 3D avec une fraise conique à bout rond : FreeCAD (``OCL_Tool``) n'en garde que la boule, le cône
    entaillait les parois raides (8,5 mm à 0,6 mm d'une paroi de 10 mm avec R0,5 5,4°). Ici boule tangente au cône
    (``BallConeCutter``, angle inclus et diamètre en haut du cône du ToolBit) ; son diamètre annoncé reste celui de
    la boule : le recouvrement (% du diamètre) et les marges de FreeCAD restent ceux de la boule."""
    import Path.Op.SurfaceSupport as support

    original = support.OCL_Tool.getOclTool
    if getattr(original, "cam2027_patched", False):
        return

    def getOclTool(self):
        cutter = original(self)
        if not cutter or self.safe or self.toolType != "taperedballnose":
            return cutter
        try:
            angle = float(self.tool.TaperAngle.getValueAs("deg")) / 2.0
            top = float(self.tool.TaperDiameter.getValueAs("mm"))
        except AttributeError:
            return cutter
        ball = self.diameter
        if angle <= 1e-6 or top <= ball + 1e-6:
            return cutter
        self.oclTool = _ball_cone_cutter(self.ocl)(ball, top, math.radians(angle))
        return self.oclTool

    getOclTool.cam2027_patched = True
    support.OCL_Tool.getOclTool = getOclTool
    _patch_surface_composite_redrop()


def _patch_surface_composite_redrop():
    """Finition 3D avec une fraise composée (boule-cône, tore-cône, plate-cône) : ``dropCutter`` d'OpenCamLib ne
    regarde plus les sommets ni les arêtes d'une facette dès que son plan relève la fraise, or un contact de plan
    (bord du cône) peut être plus bas qu'une arête de la même facette : le cône entaillait l'arête (0,65 mm, même
    défaut qu'en 4 axes, ``rotary._drop``). Les points d'un balayage sont repris par une deuxième chute partie de
    leur première hauteur, au-dessus de tous les contacts de plan : plus haut de tous les contacts."""
    import Path.Op.Surface as surface

    cls = surface.ObjectSurface
    if getattr(cls._planarPerformOclScan, "cam2027_patched", False):
        return
    get_pdc, scan = cls._planarGetPDC, cls._planarPerformOclScan

    def _planarGetPDC(self, stl, finalDep, SampleInterval, cutter):
        pdc = get_pdc(self, stl, finalDep, SampleInterval, cutter)
        if not hasattr(self, "_cam2027_pdc_stl"):
            self._cam2027_pdc_stl = {}
        self._cam2027_pdc_stl[id(pdc)] = (pdc, stl, cutter)
        return pdc

    def _planarPerformOclScan(self, obj, pdc, pathGeom, offsetPoints=False):
        scans = scan(self, obj, pdc, pathGeom, offsetPoints)
        hit = getattr(self, "_cam2027_pdc_stl", {}).get(id(pdc))
        if hit is not None and hit[0] is pdc:
            redrop_composite(hit[1], hit[2], scans)
        return scans

    _planarGetPDC.cam2027_patched = True
    _planarPerformOclScan.cam2027_patched = True
    cls._planarGetPDC = _planarGetPDC
    cls._planarPerformOclScan = _planarPerformOclScan


def redrop_composite(stl, cutter, scans):
    """Deuxième chute OpenCamLib (un seul ``BatchDropCutter``) des points d'un balayage de la finition 3D, partie
    de leur première hauteur, pour les fraises composées seulement ; hauteurs mises à jour sur place. ``scans`` :
    listes imbriquées de points FreeCAD (``x``, ``y``, ``z``) et de marqueurs ``"BRK"``."""
    from .scallop_drop import ocl_module

    ocl = ocl_module()
    if not isinstance(cutter, (ocl.BallConeCutter, ocl.BullConeCutter, ocl.CylConeCutter)):
        return
    points = []
    stack = [scans]
    while stack:
        item = stack.pop()
        if isinstance(item, (list, tuple)):
            stack.extend(item)
        elif hasattr(item, "z"):
            points.append(item)
    if not points:
        return
    bdc = ocl.BatchDropCutter()
    bdc.setSTL(stl)
    bdc.setCutter(cutter)
    for p in points:
        bdc.appendPoint(ocl.CLPoint(p.x, p.y, p.z))
    bdc.run()
    for p, c in zip(points, bdc.getCLPoints()):
        if c.z > p.z:
            p.z = c.z


_BALL_CONE = {}


def _ball_cone_cutter(ocl):
    """``BallConeCutter`` dont ``getDiameter`` (lu par FreeCAD seulement, OpenCamLib garde la forme entière) donne
    le diamètre de la boule."""
    cls = _BALL_CONE.get(id(ocl))
    if cls is None:
        class TaperedBallCutter(ocl.BallConeCutter):
            def __init__(self, ball, top, angle):
                ocl.BallConeCutter.__init__(self, ball, top, angle)
                self.ball_diameter = ball

            def getDiameter(self):
                return self.ball_diameter

        cls = _BALL_CONE[id(ocl)] = TaperedBallCutter
    return cls


#: en dessous (points d'une ligne ou d'une plage), Douglas-Peucker en Python comme FreeCAD : numpy y coûte plus
SIMPLIFY_NUMPY_MIN = 64


def simplify_3d_line(line, tolerance=1e-4):
    """``PathUtils.simplify3dLine`` de FreeCAD (Douglas-Peucker, mêmes points gardés) avec les distances des
    longues plages calculées par numpy : 13 millions d'appels à ``distanceToLineSegment`` (7,5 s) sur la
    finition 3D du chauffage Vz330."""
    import numpy as np

    n = len(line)
    pts = np.array([(v.x, v.y, v.z) for v in line], dtype=float)
    keep = []
    stack = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        if end - start < 2:
            keep.extend(range(start, end))
            continue
        if end - start < SIMPLIFY_NUMPY_MIN:
            index, distance = 0, 0.0
            a, b = line[start], line[end]
            for i in range(start + 1, end):
                d = line[i].distanceToLineSegment(a, b).Length
                if d > distance:
                    index, distance = i, d
        else:
            a, b = pts[start], pts[end]
            seg = b - a
            q = pts[start + 1:end]
            l2 = float(seg.dot(seg))
            if l2 == 0.0:
                closest = a
            else:
                t = np.clip((q - a).dot(seg) / l2, 0.0, 1.0)
                closest = a + t[:, None] * seg
            d = np.sqrt(((closest - q) ** 2).sum(axis=1))
            k = int(np.argmax(d))
            index, distance = start + 1 + k, float(d[k])
        if distance > tolerance:
            stack.append((index, end))
            stack.append((start, index))
        else:
            keep.append(start)
    keep.append(n - 1)
    return [line[i] for i in keep]


class _CachedEdges(object):
    """Composé de passes vu par les fonctions de motif de FreeCAD : ``compGeoShp.Edges[i]`` dans leur boucle
    reconstruit à chaque fois la liste de toutes les arêtes (coût quadratique : 5,2 s sur le chauffage Vz330) ;
    la liste est lue une fois."""

    def __init__(self, shape):
        self._shape = shape
        self.Edges = shape.Edges

    def __getattr__(self, name):
        return getattr(self._shape, name)


def _patch_pattern_edges():
    import Path.Op.SurfaceSupport as support

    for name in ("pathGeomToLinesPointSet", "pathGeomToZigzagPointSet", "pathGeomToCircularPointSet",
                 "pathGeomToSpiralPointSet"):
        original = getattr(support, name, None)
        if original is None or getattr(original, "cam2027_patched", False):
            continue

        def wrapper(*args, _original=original):
            if args and hasattr(args[-1], "Edges") and not isinstance(args[-1], _CachedEdges):
                args = args[:-1] + (_CachedEdges(args[-1]),)
            return _original(*args)

        wrapper.cam2027_patched = True
        setattr(support, name, wrapper)


def _all_models_stl(group, types, obj, ocl):
    """Triangles de tous les corps du job dans un seul modèle OpenCamLib (même triangulation que FreeCAD,
    ``SurfaceSupport._makeSTL``)."""
    stl = ocl.STLSurf()
    n = 0
    from . import meshlod

    for model, model_type in zip(group, types):
        lod = None if model_type == "M" else meshlod.toolpath_mesh(model.Shape)  # gros maillage : allégé
        if lod is not None:
            facets = lod[0][lod[1]].tolist()
        elif model_type == "M":
            facets = model.Mesh.Facets.Points
        else:
            vertices, indices = model.Shape.tessellate(obj.LinearDeflection.Value)
            facets = ((vertices[f[0]], vertices[f[1]], vertices[f[2]]) for f in indices)
        for v1, v2, v3 in facets:
            stl.addTriangle(ocl.Triangle(ocl.Point(v1[0], v1[1], v1[2]), ocl.Point(v2[0], v2[1], v2[2]),
                                         ocl.Point(v3[0], v3[1], v3[2])))
            n += 1
    if n == 0:  # OpenCamLib sur une surface vide : plantage de FreeCAD (T3)
        raise UserError("3D finishing: the model gives no triangle to follow (empty or degenerate shape)")
    return stl


def _merge_whole_models(psf, faces, voids):
    """Zones des corps usinés entiers réunies dans celle du premier (les autres : rien à faire). Avec un seul
    modèle OpenCamLib pour tous les corps, chaque corps referait sinon la zone commune (couvercle du chauffage
    usiné deux fois)."""
    group = psf.JOB.Model.Group
    with_faces = {base.Name for base, subs in (psf.obj.Base or []) if any(subs)}
    whole = [m for m, model in enumerate(group)
             if isinstance(faces[m], list) and faces[m] and voids[m] is False and model.Name not in with_faces]
    if len(whole) < 2 or psf.profileEdges != "None":
        return
    shapes = [s for m in whole for s in faces[m]]
    try:
        merged = shapes[0].fuse(shapes[1:]).removeSplitter()
    except Exception:
        return
    if merged.isNull() or not merged.Faces:
        return
    faces[whole[0]] = [merged]
    for m in whole[1:]:
        faces[m] = False


def patch_surface_models():
    """Finition 3D et Z constant sur une pièce à plusieurs corps : FreeCAD calcule corps par corps avec un modèle
    OpenCamLib de ce seul corps. Sur le socle du chauffage Vz330, la boule descendait dans la cavité à travers
    le couvercle posé dessus (entaille de 41 mm). Chaque corps est ici calculé contre tous les corps du job, et
    les corps usinés entiers ne font qu'une zone."""
    import Path.Op.SurfaceSupport as support

    original = support._prepareModelSTLs
    if getattr(original, "cam2027_patched", False):
        return

    def prepare(self, JOB, obj, m, ocl):
        group = JOB.Model.Group
        if len(group) < 2 or self.modelSTLs[m] is not True:
            return original(self, JOB, obj, m, ocl)
        # un seul modèle pour tous les corps à calculer (FreeCAD libère la liste à la fin du calcul)
        stl = _all_models_stl(group, self.modelTypes, obj, ocl)
        for k, flag in enumerate(self.modelSTLs):
            if flag is True:
                self.modelSTLs[k] = stl

    prepare.cam2027_patched = True
    support._prepareModelSTLs = prepare

    pre_original = support.ProcessSelectedFaces.preProcessModel

    def pre_process(self, module):
        result = pre_original(self, module)
        if result:
            _merge_whole_models(self, result[0], result[1])
        return result

    support.ProcessSelectedFaces.preProcessModel = pre_process


#: écart de la triangulation d'une face dont FreeCAD ne sait pas projeter les fils (mm)
SHADOW_DEFLECTION = 0.01


def _face_shadow(face):
    """Ombre sur XY d'une face que FreeCAD ne sait pas projeter seule (disque WobbleRing : fonds plats,
    cylindres des rainures, « Wire is not closed ») : face plane -> polygone de son bord discrétisé (trous
    compris, exact) ; face courbe -> réunion des triangles de sa triangulation (le bord seul sous-estimait
    l'ombre d'un cylindre qui se replie vu de dessus : 2,0 mm² au lieu de 2,9, entaille de 1,5 mm).
    None si la face n'a pas d'ombre (face verticale)."""
    import FreeCAD
    import Part

    outer = _polygon(face.OuterWire, SHADOW_DEFLECTION) if isinstance(face.Surface, Part.Plane) else None
    if outer is not None:
        holes = [h for h in (_polygon(w, SHADOW_DEFLECTION) for w in face.Wires if not w.isSame(face.OuterWire))
                 if h is not None]
        try:
            shadow = Part.makeFace([outer] + holes, "Part::FaceMakerBullseye")
            if shadow.isValid() and shadow.Area > 1e-6:
                return shadow
        except Exception:
            pass
    points, triangles = face.tessellate(SHADOW_DEFLECTION)
    flat = [FreeCAD.Vector(p.x, p.y, 0.0) for p in points]
    faces = []
    for i, j, k in triangles:
        a, b, c = flat[i], flat[j], flat[k]
        if abs((b - a).cross(c - a).z) > 1e-9:
            faces.append(Part.Face(Part.makePolygon([a, b, c, a])))
    if not faces:
        return None
    return faces[0].fuse(faces[1:]).removeSplitter() if len(faces) > 1 else faces[0]


def _polygon(wire, deflection):
    import FreeCAD
    import Part

    pts = []
    for p in wire.discretize(Deflection=deflection):
        p = FreeCAD.Vector(p.x, p.y, 0.0)
        if not pts or (p - pts[-1]).Length > 1e-5:
            pts.append(p)
    if len(pts) > 1 and (pts[0] - pts[-1]).Length <= 1e-5:
        pts.pop()
    return Part.makePolygon(pts + [pts[0]]) if len(pts) >= 3 else None


def _patch_discretize(mod):
    """Discrétisation des régions de l'adaptative : sur le disque WobbleRing une région garde une lamelle
    ouverte (une ligne de 6,4 mm et une courbe de 0,03 mm, aire nulle) et ``Wire.discretize`` plante
    (« Access violation »), toute l'ébauche 3D échoue. Chaque arête se discrétise pourtant seule : ses points
    sont alors mis bout à bout (polygone d'aire nulle, sans effet sur le parcours)."""
    original = getattr(mod, "discretize", None)
    if original is None or getattr(original, "cam2027_patched", False):
        return

    def discretize(edge, flipDirection=False):
        try:
            return original(edge, flipDirection)
        except Exception:
            pts = []
            for e in getattr(edge, "OrderedEdges", None) or edge.Edges:
                for p in e.discretize(Deflection=0.002):
                    if not pts or (p - pts[-1]).Length > 1e-9:
                        pts.append(p)
            if flipDirection:
                pts.reverse()
            return pts

    discretize.cam2027_patched = True
    mod.discretize = discretize


def patch_adaptive_slicing(mod=None):
    """Mode « modèle » de l'adaptative (FreeCAD 1.1) : à chaque niveau, les faces de la pièce au-dessus de la
    tranche sont projetées sur XY puis réunies en une face par ``DraftGeomUtils.concatenate``. Sur certaines
    pièces (chauffage Vz330 : tranches 6,5-9,5 et 28,5-36,5 mm) cette dernière étape lève « Wire is not
    closed » et toute l'opération échoue, sans parcours. Chaque face se projette pourtant seule : en cas
    d'échec, la réunion des projections est gardée telle quelle (faces coplanaires à Z 0)."""
    if mod is None:
        mod = importlib.import_module("Path.Op.Adaptive")
    original = getattr(mod, "projectFacesToXY", None)
    if original is None or getattr(original, "cam2027_patched", False):
        return

    def projection(faces, *args, **kwargs):
        try:
            return original(faces, *args, **kwargs)
        except Exception:
            parts = []
            for f in faces:
                try:
                    parts.append(original([f], *args, **kwargs))
                except Exception:
                    parts.append(_face_shadow(f))
            parts = [p for p in parts if p is not None and not p.isNull() and p.Faces]
            if not parts:
                raise
            return parts[0].fuse(parts[1:]).removeSplitter() if len(parts) > 1 else parts[0]

    projection.cam2027_patched = True
    mod.projectFacesToXY = projection
    _patch_discretize(mod)
    _patch_roughing_regions(mod)
    from . import parallel_adaptive

    parallel_adaptive.install(mod)


#: intervalle de l'horloge qui rend la main à l'interface pendant un calcul (``GuiTicker``)
TICK_S = 0.1


#: rendus de main à l'interface : nombre et durée totale (mesure de leur coût, scénarios C2)
GUI_STATS = {"calls": 0, "seconds": 0.0, "stops": []}


#: dernier rendu de main et garde de réentrance de ``keep_gui_alive`` (levée par ``GuiTicker`` pour une action lancée
#: d'un événement traité pendant un rendu de main, S1 C133)
_PUMP = {"t": 0.0, "inside": False}


def keep_gui_alive(_state=_PUMP):
    """Rend la main à l'interface (au plus toutes les ``TICK_S``) pendant un calcul long en Python : sans cela
    Windows marque CAM2027 « Ne répond pas » et « Arrêter le calcul » reste sans effet. La fenêtre de
    progression est modale : seuls son bouton et le rafraîchissement passent."""
    import time

    now = time.time()
    if now - _state["t"] < TICK_S or _state["inside"]:
        return
    _state["t"] = now
    _state["inside"] = True  # appel venu d'un événement traité ici : pas de traitement imbriqué
    try:
        import FreeCAD

        if FreeCAD.GuiUp:
            import FreeCADGui

            FreeCADGui.updateGui()
    except Exception:
        pass
    finally:
        _state["inside"] = False
        GUI_STATS["calls"] += 1
        GUI_STATS["seconds"] += time.time() - now


#: [S5] refus d'un calcul demandé pendant un autre (texte anglais, traduit par ``UserError``)
NESTED_COMPUTATION = ("A computation is already in progress: wait for it to finish (or stop it), then start this one "
                      "again.")

#: [S5] cadres des calculs en cours (``computation``), le plus récent en dernier
_COMPUTING = []


def pumped_computation(frame=None):
    """Vrai si un calcul est en cours et que l'appelant tourne dans un de ses rendus de main (``keep_gui_alive``,
    événement livré pendant l'attente des processus) : un calcul lancé là serait imbriqué dans le premier (mêmes
    processus, même avancement, mêmes mémoires de ``rotary`` ; session GPU, nuit 6). Un calcul appelé directement
    par un autre (sans rendu de main entre eux) ne compte pas."""
    import threading

    if not _COMPUTING or threading.current_thread() is not threading.main_thread():
        return False
    f, bound = frame or sys._getframe(1), _COMPUTING[-1]
    while f is not None and f is not bound:
        if f.f_code is keep_gui_alive.__code__:
            return True
        f = f.f_back
    return False


class computation(object):
    """Bloc d'un calcul (``Project.compute``, ``rotary.generate``, recalcul automatique, ``commands.busy``) : refusé
    par ``UserError`` (``NESTED_COMPUTATION``) s'il est demandé pendant un rendu de main d'un autre calcul. Jamais de
    calcul imbriqué ; le recalcul automatique attend la fin du calcul en cours (``autorecompute.drain``). ``frame`` :
    cadre de l'appelant qui reste actif pendant le calcul (par défaut celui du ``with``)."""

    def __init__(self, frame=None):
        self._frame = frame

    def __enter__(self):
        import threading

        frame = self._frame or sys._getframe(1)
        if pumped_computation(frame):
            raise UserError(NESTED_COMPUTATION)
        self._frame = frame if threading.current_thread() is threading.main_thread() else None
        if self._frame is not None:
            _COMPUTING.append(frame)
        return self

    def __exit__(self, *_exc):
        for i in range(len(_COMPUTING) - 1, -1, -1):
            if _COMPUTING[i] is self._frame:
                del _COMPUTING[i]
                break
        self._frame = None
        return False


def computing():
    """Vrai pendant un calcul (``computation``) du fil de l'interface."""
    return bool(_COMPUTING)


class ComputationStopped(BaseException):
    """« Arrêter le calcul » : levée dans le calcul en cours, comme Ctrl+C. Dérive de ``BaseException`` : les
    ``except Exception`` de FreeCAD et de CAM2027 ne la retiennent pas."""


class GuiTicker(object):
    """Pendant un calcul lancé de l'interface (``busy``), rend la main à l'interface toutes les ``TICK_S``,
    quel que soit le code Python qui calcule (FreeCAD ou CAM2027) : un fil d'horloge simule un signal
    (``PyErr_SetInterruptEx``) dont le gestionnaire Python tourne dans le fil principal entre deux
    instructions Python et appelle ``keep_gui_alive``. Un appel C++ long (OpenCascade, libarea) n'est pas
    interrompu : la main revient à sa fin.

    ``stop()`` (bouton « Arrêter le calcul ») : le gestionnaire lève ``ComputationStopped`` dans le calcul en
    cours, comme Ctrl+C, jamais pendant le rendu de la main ni la fermeture du bloc (``PROTECTED``) ; de
    nouveau toutes les ``RESTOP_S`` tant que le calcul continue (une opération FreeCAD qui échoue n'arrête pas
    le recalcul du document : la suivante est arrêtée à son tour). Rien hors de l'interface ; les blocs
    imbriqués partagent la même horloge."""

    SIGNAL = "SIGBREAK"  # Windows ; SIGUSR1 ailleurs
    RESTOP_S = 0.3
    #: fonctions (noms de code) dans lesquelles l'arrêt n'est jamais levé (``workers`` : arrêt des processus de
    #: calcul, à finir en entier)
    PROTECTED = {"keep_gui_alive", "__exit__", "kill_workers", "stop_all"}

    _depth = 0
    _deferred = []
    _flushing = False
    _thread = None
    _halt = None
    _stop = False
    _stopped_at = 0.0
    _old = None
    _signum = None
    _bound = None  # [S1] rendu de main qui a livré l'action en cours (``__enter__``)

    def __enter__(self):
        import signal
        import threading

        cls = GuiTicker
        cls._depth += 1
        # [S1 C133] bloc ouvert par un événement traité PENDANT un rendu de main (« Importer » cliqué pendant le rouge
        # des dépassements de la page d'import, qui rend la main sans fenêtre modale) : la garde de ``keep_gui_alive``
        # faisait taire tous les rendus de main de l'action (import de la carpe : « Ne répond pas » jusqu'à la fin).
        # Levée pour la durée du bloc ; arrêt propre à lui (ni hérité du calcul extérieur, ni transmis à lui), et pas
        # protégé par le rendu de main qui l'a livré (``_bound``).
        self._pumped = None
        if _PUMP["inside"] and threading.current_thread() is threading.main_thread():
            import sys

            f = sys._getframe(1)
            while f is not None and f.f_code.co_name != "keep_gui_alive":
                f = f.f_back
            self._pumped = (cls._stop, cls._stopped_at, cls._bound)
            _PUMP["inside"] = False
            cls._stop, cls._bound = False, f
        if cls._depth > 1 or not _gui_up() or threading.current_thread() is not threading.main_thread():
            return self
        signum = getattr(signal, cls.SIGNAL, None) or getattr(signal, "SIGUSR1", None)
        if signum is None:
            return self
        try:
            cls._old = signal.signal(signum, cls._handler)
        except (ValueError, OSError):
            return self
        cls._signum = signum
        cls._stop = False
        cls._stopped_at = 0.0
        cls._halt = threading.Event()
        cls._thread = threading.Thread(target=cls._run, args=(cls._halt, signum), name="CAM2027-gui-ticker",
                                       daemon=True)
        cls._thread.start()
        from . import recovery

        recovery.suspend_autosave()  # [FZ9] pas d'enregistrement automatique de FreeCAD pendant le calcul
        return self

    def __exit__(self, *_exc):
        try:
            return self._leave()
        finally:
            if getattr(self, "_pumped", None) is not None:  # [S1] retour dans le rendu de main qui a livré l'action
                GuiTicker._stop, GuiTicker._stopped_at, GuiTicker._bound = self._pumped
                _PUMP["inside"] = True
                self._pumped = None

    def _leave(self):
        import signal

        cls = GuiTicker
        cls._depth -= 1
        if cls._depth > 0 or cls._thread is None:
            return False
        # rafraîchissements différés : maintenant, horloge encore active (panneau Projet : lecture des parcours
        # neufs, 0,5 s pour 21 000 commandes)
        deferred, cls._deferred = cls._deferred, []
        cls._flushing = True
        try:
            for fn in deferred:
                try:
                    fn()
                except Exception:
                    pass
        finally:
            cls._flushing = False
        cls._halt.set()
        cls._thread.join(2.0)
        cls._thread = None
        cls._stop = False
        from . import recovery

        recovery.resume_autosave()
        try:
            signal.signal(cls._signum, cls._old if cls._old is not None else signal.SIG_DFL)
        except (ValueError, OSError, TypeError):
            pass
        return False

    @classmethod
    def stop(cls):
        cls._stop = True

    @classmethod
    def active(cls):
        return cls._thread is not None

    @classmethod
    def defer(cls, fn):
        """Pendant le calcul, ``fn`` (rafraîchissement d'un panneau : 0,5 s pour 21 000 commandes) est appelée
        une seule fois, à la fin, au lieu de chaque rendu de main. Vrai si différée."""
        if cls._thread is None or cls._flushing:
            return False
        if fn not in cls._deferred:
            cls._deferred.append(fn)
        return True

    @classmethod
    def _handler(cls, _signum, frame):
        import time

        if cls._thread is None:
            return
        if cls.importing(frame):  # [C016] module à moitié chargé : ni boucle Qt ni arrêt, au tick suivant
            return
        if cls._stop:
            f, protected = frame, False
            while f is not None and f is not cls._bound:  # [S1] pas au-delà du rendu de main qui a livré l'action
                if f.f_code.co_name in cls.PROTECTED:
                    protected = True
                    break
                f = f.f_back
            now = time.time()
            if not protected and now - cls._stopped_at >= cls.RESTOP_S:
                cls._stopped_at = now
                GUI_STATS["stops"].append("%s:%d" % (frame.f_code.co_name, frame.f_lineno))
                raise ComputationStopped()
            return
        keep_gui_alive()  # jamais imbriqué (garde de keep_gui_alive)

    @staticmethod
    def importing(frame):
        """Vrai si ``frame`` est le corps d'un module en cours de chargement (``__spec__._initializing``), ou la
        mécanique d'import appelée de ce corps : faire tourner la boucle Qt là, c'est rafraîchir l'interface avec un
        module à moitié chargé (constat Astra C016). Une fonction appelée par un module en chargement (scripts lancés
        par FreeCAD, qui les importe) ne compte pas."""
        f = frame
        while f is not None and f.f_code.co_filename.startswith("<frozen importlib"):
            f = f.f_back
        if f is not None and f.f_code.co_name == "<module>" and \
                bool(getattr(f.f_globals.get("__spec__"), "_initializing", False)):
            return True
        # [C103] l'horloge peut aussi tomber dans un corps de classe ou une fonction appelée au chargement : tant qu'un
        # module Fraiz est à moitié chargé, l'interface (qui le lit) attend.
        return any(bool(getattr(getattr(m, "__spec__", None), "_initializing", False))
                   for name, m in list(sys.modules.items()) if name.startswith("cam2027"))

    @classmethod
    def _run(cls, halt, signum):
        import ctypes

        trip = ctypes.pythonapi.PyErr_SetInterruptEx
        trip.argtypes = [ctypes.c_int]
        trip.restype = ctypes.c_int
        while not halt.wait(TICK_S):
            trip(signum)


def hold_stopped(doc):
    """Après « Arrêter le calcul » : les objets en échec restent « à recalculer » pour FreeCAD, et le premier
    recalcul venu (même hors calcul, sans fenêtre de progression) referait tout ce qui vient d'être arrêté
    (7 s figées sur le plateau). Leur état « à recalculer » est retiré ; ``Project.compute`` les reprend."""
    for o in doc.Objects:
        if "Invalid" in o.State and "Touched" in o.State:
            o.purgeTouched()


def _gui_up():
    try:
        import FreeCAD

        return bool(FreeCAD.GuiUp)
    except Exception:
        return False


#: empreinte SHA-1 de ``_workingEdgeHelperRoughing`` de FreeCAD 1.1.4 (le remplacement n'est installé que sur
#: cette version exacte du code)
ROUGHING_HELPER_SHA1 = "dba8a4f537de339e8a419ff74a3291e9e5447226"


def _clean_region(face):
    """Poche d'un niveau de l'ébauche 3D, débarrassée de ce que la découpe booléenne laisse sur une pièce aux
    nombreuses petites faces (disque WobbleRing) : fils ouverts ou d'aire nulle (lamelles), et faces aux fils
    mal orientés. Une poche d'aire -32,55 mm² (= -(1,98 + 30,58)) avait pour second fil le bossage voisin :
    l'adaptative vidait le bossage, entaille de 1,5 mm. Une face saine a pour aire son contour moins ses trous ;
    sinon seul son plus petit contour est gardé (au pire de la matière reste pour la finition, jamais
    d'entaille). None si rien ne reste."""
    import Part

    def area(w):
        try:
            return abs(Part.Face(w).Area)
        except Exception:
            return 0.0

    wires = [(w, area(w)) for w in face.Wires if w.isClosed()]
    wires = [(w, a) for w, a in wires if a > 1e-6]
    if not wires:
        return None
    outer = face.OuterWire
    outer_area = area(outer)
    holes = [(w, a) for w, a in wires if not w.isSame(outer)]
    expected = outer_area - sum(a for _w, a in holes)
    consistent = (face.Area > 0 and abs(face.Area - expected) <= 1e-3 * max(1.0, outer_area)
                  and all(a < outer_area and outer.BoundBox.isInside(w.BoundBox) for w, a in holes))
    if consistent and len(wires) == len(face.Wires):
        return face
    if consistent:
        return Part.makeFace([outer] + [w for w, _a in holes], "Part::FaceMakerBullseye")
    smallest = min(wires, key=lambda wa: wa[1])[0]
    return Part.makeFace([smallest], "Part::FaceMakerBullseye")


def _patch_roughing_regions(mod):
    """Ébauche 3D en mode « modèle » : à chaque niveau, FreeCAD compare chaque nouvelle face aux régions déjà
    connues par une découpe booléenne complète (``region.cut(f)``), soit 73 000 découpes et 37 s des 97 s de
    calcul sur un plateau à 135 alvéoles. Une région incluse dans ``f`` a forcément sa boîte dans celle de
    ``f`` et une aire au plus égale : ces deux tests évitent presque toutes les découpes, sans changer le
    résultat. Copie de la fonction FreeCAD avec ce filtre, installée seulement si le code d'origine est
    exactement celui attendu."""
    import hashlib
    import inspect

    original = getattr(mod, "_workingEdgeHelperRoughing", None)
    if original is None or getattr(original, "cam2027_patched", False):
        return
    try:
        from .. import compat26

        # 1.1.4, ou génération 26 (même calcul, variable morte en moins)
        if hashlib.sha1(inspect.getsource(original).encode()).hexdigest() not in (ROUGHING_HELPER_SHA1,
                                                                                 compat26.ROUGHING_HELPER_SHA1_26):
            return
    except Exception:
        return
    import Part
    import TechDraw
    import DraftGeomUtils
    import FreeCAD

    def _included(region, f, tol=1e-4):
        rb, fb = region.BoundBox, f.BoundBox
        return (rb.XMin >= fb.XMin - tol and rb.XMax <= fb.XMax + tol and rb.YMin >= fb.YMin - tol
                and rb.YMax <= fb.YMax + tol and region.Area <= f.Area + tol)

    def helper(op, obj, depths):
        from . import parallel_levels

        insideRegions = list()
        outsideRegions = list()
        shps = op.model[0].Shape.fuse([k.Shape for k in op.model[1:]])
        projdir = FreeCAD.Vector(0, 0, 1)
        modelOutlineFaces = [Part.makeFace(TechDraw.findShapeOutline(s, 1, projdir)) for s in shps.Solids]
        stock_top = op.stock.Shape.BoundBox.ZMax
        work = [d for d in depths if d < stock_top]
        # CAM2027 : régions de chaque niveau préparées en parallèle (parallel_levels), sinon une par une ici ;
        # la fusion des niveaux en régions reste dans l'ordre
        stop = lambda: bool(getattr(obj, "StopProcessing", False))  # noqa: E731
        pre = parallel_levels.compute(shps, op.stock.Shape, [d - obj.ZStockToLeave.Value for d in work], stop)
        pre = dict(zip(work, pre)) if pre is not None else {}
        for depth in depths:
            keep_gui_alive()
            if stop():  # « Arrêter le calcul » pendant la préparation
                break
            if depth >= stock_top:
                continue
            if depth in pre:
                aboveModelFaces, finalCut, stockface, aboveRefined = pre[depth]
            else:
                aboveModelFaces, finalCut, stockface, aboveRefined = parallel_levels.level_regions(
                    mod, shps, op.stock.Shape, modelOutlineFaces, depth - obj.ZStockToLeave.Value)
            if (outsideRegions and outsideRegions[-1]["region"].Wires and aboveModelFaces.Wires
                    and not aboveModelFaces.cut(outsideRegions[-1]["region"]).Wires):
                outsideRegions[-1]["depths"].append(depth)
                prev = outsideRegions[-1]["region"]
                if aboveModelFaces.Wires and abs(prev.Area - aboveModelFaces.Area) > 1e-6 * max(prev.Area, 1.0):
                    # silhouette plus petite que celle de la région gardée : poches recalculées avec celle-ci,
                    # comme FreeCAD (outsideRegions[-1])
                    finalCut = parallel_levels.final_cut_for(prev, aboveRefined, stockface, modelOutlineFaces)
            else:
                outsideRegions.append({"region": aboveModelFaces, "depths": [depth]})
            if aboveModelFaces.Wires and finalCut is not None:
                for f in finalCut.Faces:
                    f = _clean_region(f)  # CAM2027 : poche retournée ou lamelle (disque WobbleRing)
                    if f is None:
                        continue
                    addNew = True
                    for rdict in insideRegions:
                        if not _included(rdict["region"], f):  # CAM2027 : filtre avant la découpe
                            continue
                        if not rdict["region"].cut(f).Wires:
                            rdict["depths"].append(depth)
                            addNew = False
                            break
                    if addNew:
                        insideRegions.append({"region": f, "depths": [depth]})
        return insideRegions, outsideRegions

    helper.cam2027_patched = True
    mod._workingEdgeHelperRoughing = helper


#: empreintes SHA-1 du code FreeCAD remplacé par ``patch_pocket`` (même code en 1.0.2 et 1.1.4, sauf
#: ``_buildPathArea`` : une empreinte par version, la partie utilisée est identique)
POCKET_SHAPES_SHA1 = "a9c3e2225a919f4b0d9dff1524197fe101612391"
POCKET_REMOVAL_SHA1 = "b57fc89eee79edc8a647e0d70f066236ff25c6b7"
AREA_BUILD_SHA1 = ("c947d9bb22a0e7b54043af311f1572c5fcb30703",  # 1.1.4
                   "af27b6f0ede71f0493e55f8aeaf05ae1dd1660c1")  # 1.0.2


#: empreinte SHA-1 de ``Path.Geom.combineHorizontalFaces`` (même code en 1.0.2 et 1.1.4)
COMBINE_FACES_SHA1 = "429f00578adaff3be8ec5abb57e8048345d1fbdd"


def patch_combine_faces():
    """Poche 2D et adaptative sur des fonds choisis automatiquement : FreeCAD (``combineHorizontalFaces``) réunit
    les fonds en fusionnant leurs extrusions une à une, chaque fusion reprenant tout le résultat précédent
    (5,4 s pour les 135 alvéoles du plateau). Copie de la fonction de FreeCAD où la boîte est découpée par toutes
    les extrusions d'un coup (même région), installée seulement si le code d'origine est exactement celui
    attendu."""
    import Path.Geom as geom

    original = getattr(geom, "combineHorizontalFaces", None)
    if original is None or getattr(original, "cam2027_patched", False) or _sha1(original) != COMBINE_FACES_SHA1:
        return
    import FreeCAD
    import Part

    def combine(faces):
        if len(faces) < 3:
            return original(faces)
        horizontal = list()
        offset = 10.0
        topFace = None
        innerFaces = list()
        for f in faces:
            if f.BoundBox.ZMin != 0.0:
                f.translate(FreeCAD.Vector(0.0, 0.0, 0.0 - f.BoundBox.ZMin))
        allFaces = Part.makeCompound(faces)
        if hasattr(allFaces, "Area") and geom.isRoughly(allFaces.Area, 0.0):
            geom.Path.Log.info(geom.translate("PathGeom", "Zero working area to process. Check your selection and settings."))
            return horizontal
        afbb = allFaces.BoundBox
        bboxFace = geom.makeBoundBoxFace(afbb, offset, -5.0)
        bboxSolid = bboxFace.extrude(FreeCAD.Vector(0.0, 0.0, 10.0))
        extrudedFaces = [f.extrude(FreeCAD.Vector(0.0, 0.0, 6.0)) for f in faces]
        cut = bboxSolid.cut(extrudedFaces)  # CAM2027 : une découpe, au lieu de fusionner les extrusions une à une
        for f in cut.Faces:
            fbb = f.BoundBox
            if geom.isRoughly(fbb.ZMin, 5.0) and geom.isRoughly(fbb.ZMax, 5.0):
                if (geom.isRoughly(afbb.XMin - offset, fbb.XMin) and geom.isRoughly(afbb.XMax + offset, fbb.XMax)
                        and geom.isRoughly(afbb.YMin - offset, fbb.YMin) and geom.isRoughly(afbb.YMax + offset, fbb.YMax)):
                    topFace = f
                else:
                    innerFaces.append(f)
        if not topFace:
            return horizontal
        outer = [Part.Face(w) for w in topFace.Wires[1:]]
        if outer:
            for f in outer:
                f.translate(FreeCAD.Vector(0.0, 0.0, 0.0 - f.BoundBox.ZMin))
            if innerFaces:
                inner = innerFaces
                for f in inner:
                    f.translate(FreeCAD.Vector(0.0, 0.0, 0.0 - f.BoundBox.ZMin))
                cut = Part.makeCompound(outer).cut(Part.makeCompound(inner))
                for f in cut.Faces:
                    horizontal.append(f)
            else:
                horizontal = outer
        return horizontal

    combine.cam2027_patched = True
    geom.combineHorizontalFaces = combine


#: empreinte SHA-1 de ``ObjectProfile._processEachModel`` (FreeCAD 1.1.4)
PROFILE_EACH_MODEL_SHA1 = "73daf6a61e7ef8c498834ff1c7a6d6462724ba65"


def patch_profile_models(mod=None):
    """[N1] Contour FreeCAD sans sélection sur une pièce de plusieurs corps (ou un corps composé de plusieurs
    solides) : FreeCAD (``_processEachModel``) contourne chaque solide seul, de la profondeur de départ à la
    profondeur finale de l'opération ; le contour d'un corps posé sur un autre descend à travers celui du dessous
    (chauffage Vz330 : fraise à 10,9 mm dans le socle, 30,8 mm d'entaille au contrôle matière, en 0.1.6 aussi).
    Les enveloppes des solides sont réunies en une seule : contour de la silhouette de la pièce entière, comme
    ``contour2027`` depuis T1. Un corps seul : code et parcours inchangés. Installé seulement sur le code FreeCAD
    attendu (1.1.4) ; sinon signalé dans la console."""
    import FreeCAD

    if mod is None:
        mod = importlib.import_module("Path.Op.Profile")
    cls = getattr(mod, "ObjectProfile", None)
    original = getattr(cls, "_processEachModel", None)
    if original is None or getattr(original, "cam2027_patched", False):
        return
    if _sha1(original) != PROFILE_EACH_MODEL_SHA1:
        FreeCAD.Console.PrintWarning("CAM2027: Profile._processEachModel differs from FreeCAD 1.1.4: the whole-part "
                                     "outline of stacked bodies is not merged (each body is contoured alone)\n")
        return

    def each_model(self, obj):
        tups = original(self, obj)
        if len(tups) < 2:
            return tups
        envelopes = [env for env, _hole in tups]
        try:
            merged = envelopes[0].fuse(envelopes[1:]).removeSplitter()
        except Exception as exc:
            raise UserError("Profile of the whole part: the outlines of the {n} bodies could not be merged ({error}): select the faces or edges to contour",
                            n=len(envelopes), error=exc)
        if merged.isNull() or not merged.Solids:
            raise UserError("Profile of the whole part: the outlines of the {n} bodies could not be merged: select the faces or edges to contour",
                            n=len(envelopes))
        if len(merged.Solids) > 1:  # corps disjoints vus de dessus : chacun son contour, sans matière entre eux
            return [(s, False) for s in merged.Solids]
        return [(merged, False)]

    each_model.cam2027_patched = True
    each_model.cam2027_original = original  # tests : comportement FreeCAD d'origine
    cls._processEachModel = each_model


#: empreinte SHA-1 de ``ObjectVcarve.buildMedialWires`` (FreeCAD 1.1.4)
VCARVE_MEDIAL_SHA1 = "683dd0b61d57a4f77e67c38515bec448c2c30180"
#: empreinte SHA-1 de ``Path.Op.Vcarve._getPartEdges`` (FreeCAD 1.1.4)
VCARVE_EDGES_SHA1 = "268676f93eb4a95dda49d9cfa232a22393a3348d"
#: pas (mm) des points où la profondeur du V-carving est recalculée le long d'une arête qui touche un coin
VCARVE_EXACT_STEP = 0.2


def _site_distance(cell, p):
    """Distance de ``p`` à la source d'une cellule de Voronoï (point ou segment du dessin)."""
    src = cell.getSource(0.0)
    if cell.containsPoint():
        return math.hypot(p.x - src.x, p.y - src.y)
    (a, b) = src
    dx, dy = b.x - a.x, b.y - a.y
    n = dx * dx + dy * dy
    t = 0.0 if n < 1e-24 else min(max(((p.x - a.x) * dx + (p.y - a.y) * dy) / n, 0.0), 1.0)
    return math.hypot(a.x + t * dx - p.x, a.y + t * dy - p.y)


class _FaceDomain:
    """Point dans une face plane horizontale, d'après les segments donnés au diagramme de Voronoï (pair-impair,
    trous compris) ; un point sur un bord (à 1e-7 près) est dans la face, comme pour ``isPartOfDomain``."""

    def __init__(self, loops):
        import numpy as np

        seg = np.array([(a.x, a.y, b.x, b.y) for ptv in loops for a, b in zip(ptv[:-1], ptv[1:])], dtype=float)
        self.x0, self.y0, self.x1, self.y1 = seg.T if len(seg) else (np.zeros(0),) * 4
        self.dx, self.dy = self.x1 - self.x0, self.y1 - self.y0
        self.len2 = np.maximum(self.dx * self.dx + self.dy * self.dy, 1e-300)

    def exterior(self, x, y):
        import numpy as np

        t = np.clip(((x - self.x0) * self.dx + (y - self.y0) * self.dy) / self.len2, 0.0, 1.0)
        d2 = (self.x0 + t * self.dx - x) ** 2 + (self.y0 + t * self.dy - y) ** 2
        if len(d2) and d2.min() <= 1e-14:
            return False
        span = (self.y0 > y) != (self.y1 > y)
        xs = self.x0[span] + (y - self.y0[span]) * self.dx[span] / self.dy[span]
        return int(np.count_nonzero(xs > x)) % 2 == 0


def patch_vcarve(mod):
    """V-carving : FreeCAD classe chaque sommet du diagramme de Voronoï (dedans / dehors) avec
    ``Face.isPartOfDomain``, qui reconstruit son classificateur à chaque appel : 56 ms par sommet sur une face de
    milliers d'arêtes, 25 min pour un dessin vectorisé (dragon : 20 000 sommets). Copie de ``buildMedialWires``
    où les faces planes horizontales sont classées sur les segments mêmes du diagramme (numpy) ; les autres
    gardent le test de FreeCAD.

    Profondeur : FreeCAD la calcule aux deux bouts de chaque arête du diagramme et l'interpole en ligne droite.
    Le long d'une arête qui touche un coin du dessin (arc de parabole, ou médiatrice de deux coins), la distance
    au bord est plus petite au milieu qu'aux bouts : le V-bit descendait trop et mordait le bord (0,83 mm sur le
    dragon vectorisé, fait de milliers de coins). Ces arêtes sont découpées tous les ``VCARVE_EXACT_STEP`` mm,
    profondeur calculée à chaque point d'après la distance au coin ; les arêtes entre deux segments (distance
    linéaire) restent celles de FreeCAD. Installée seulement si le code d'origine est exactement celui attendu."""
    _patch_vcarve_depth(mod)
    cls = getattr(mod, "ObjectVcarve", None)
    original = getattr(cls, "buildMedialWires", None)
    from .. import compat26

    if original is None or getattr(original, "cam2027_patched", False):
        return
    sha = _sha1(original)
    if sha not in (VCARVE_MEDIAL_SHA1, compat26.VCARVE_MEDIAL_SHA1_26):
        return
    next_gen = sha == compat26.VCARVE_MEDIAL_SHA1_26  # caches de débogage renommés en génération 26
    import FreeCAD
    import Path

    def buildMedialWires(self, obj, faces):
        wires_by_face = dict()
        edges_by_face = dict()
        if next_gen:
            self.voronoiDebugMedialCache = dict()
            self.voronoiDebugEdgeCache = dict()
        else:
            self.voronoiDebugCache = dict()

        def is_exterior(vertex, face):
            vector = FreeCAD.Vector(vertex.toPoint(face.BoundBox.ZMin))
            (u, v) = face.Surface.parameter(vector)
            return not face.isPartOfDomain(u, v)

        def insert_many_wires(vd, wires):
            loops = []
            for wire in wires:
                pts = wire.discretize(QuasiDeflection=obj.Discretize)
                ptv = [FreeCAD.Vector(p.x, p.y) for p in pts]
                if len(ptv) > 0:
                    dist = ptv[-1].distanceToPoint(ptv[0])
                    if dist < FreeCAD.Base.Precision.confusion():
                        del ptv[-1]
                ptv.append(ptv[0])
                for i in range(len(ptv) - 1):
                    vd.addSegment(ptv[i], ptv[i + 1])
                loops.append(ptv)
            return loops

        for f in faces:
            voronoiWires = []
            vd = Path.Voronoi.Diagram()
            loops = insert_many_wires(vd, f.Wires)
            vd.construct()
            if next_gen:
                edges_by_face[f] = vd.Edges
            for e in vd.Edges:
                if e.isPrimary():
                    e.Color = mod.BORDERLINE if e.isBorderline() else mod.PRIMARY
                else:
                    e.Color = mod.SECONDARY
            vd.colorColinear(mod.COLINEAR, obj.Colinear)
            vd.colorExterior(mod.EXTERIOR1)
            normal = getattr(f.Surface, "Axis", None)
            if normal is not None and abs(abs(normal.z) - 1.0) < 1e-9:  # CAM2027 : face plane horizontale
                domain = _FaceDomain(loops)
                vd.colorExterior(mod.EXTERIOR2, lambda v: domain.exterior(v.toPoint(0.0).x, v.toPoint(0.0).y))
            else:
                vd.colorExterior(mod.EXTERIOR2, lambda v: is_exterior(v, f))
            vd.colorTwins(mod.TWIN)
            wires = mod._collectVoronoiWires(vd)
            wires = mod._sortVoronoiWires(wires)
            voronoiWires.extend(wires)
            wires_by_face[f] = voronoiWires
            if not next_gen:
                self.voronoiDebugCache = wires_by_face
        if next_gen:
            self.voronoiDebugMedialCache = wires_by_face
            self.voronoiDebugEdgeCache = edges_by_face
        return wires_by_face

    buildMedialWires.cam2027_patched = True
    buildMedialWires.cam2027_original = original
    cls.buildMedialWires = buildMedialWires


def _patch_vcarve_depth(mod):
    original = getattr(mod, "_getPartEdges", None)
    if original is None or getattr(original, "cam2027_patched", False) or _sha1(original) != VCARVE_EDGES_SHA1:
        return
    import FreeCAD
    import Part

    def exact_edges(e, geom):
        flat = e.toShape(0.0, 0.0)
        cell = e.Cell if e.Cell.containsPoint() else e.Twin.Cell
        n = max(2, int(math.ceil(flat.Length / VCARVE_EXACT_STEP)))
        params = [flat.FirstParameter + k * (flat.LastParameter - flat.FirstParameter) / n for k in range(n + 1)]
        d0, d1 = e.getDistances()
        pts = []
        for k, u in enumerate(params):
            p = flat.valueAt(u)
            d = d0 if k == 0 else d1 if k == n else _site_distance(cell, p)
            pts.append(FreeCAD.Vector(p.x, p.y, mod._calculate_depth(d, geom)))
        return [Part.Edge(Part.LineSegment(a, b)) for a, b in zip(pts[:-1], pts[1:]) if (b - a).Length > 1e-9]

    def _getPartEdges(obj, vWire, geom):
        edges = []
        for e in vWire:
            if e.Cell.containsSegment() and e.Twin.Cell.containsSegment():
                edges.append(mod._getPartEdge(e, geom))  # entre deux segments : distance linéaire, exacte
            else:
                edges.extend(exact_edges(e, geom) or [mod._getPartEdge(e, geom)])
        return edges

    _getPartEdges.cam2027_patched = True
    _getPartEdges.cam2027_original = original
    mod._getPartEdges = _getPartEdges


def _sha1(fn):
    import hashlib
    import inspect

    try:
        return hashlib.sha1(inspect.getsource(fn).encode()).hexdigest()
    except Exception:
        return None


def patch_pocket(mod=None):
    """Poche 3D sur des faces traitées « collectivement » (fonds d'alvéoles choisis automatiquement) : les
    booléens d'OpenCascade de ``areaOpShapes`` (découpe de l'enveloppe, intersections avec les fonds) et la
    découpe en niveaux de ``_buildPathArea`` sont faits dans des processus (``parallel_pocket``), l'interface
    restant vivante : 26 s -> moins de 10 s sur un plateau à 135 alvéoles, mêmes volumes. Installé seulement
    si le code FreeCAD est exactement celui attendu ; les autres cas passent par le code d'origine."""
    if mod is None:
        mod = importlib.import_module("Path.Op.Pocket")
    cls = getattr(mod, "ObjectPocket", None)
    original = getattr(cls, "areaOpShapes", None)
    if original is None or getattr(original, "cam2027_patched", False):
        return
    import Path.Op.Area as area_mod

    build = area_mod.ObjectOp._buildPathArea
    if (_sha1(original) != POCKET_SHAPES_SHA1 or _sha1(getattr(mod, "_identifyRemovalSolids", None)) != POCKET_REMOVAL_SHA1
            or _sha1(build) not in AREA_BUILD_SHA1):
        return
    from . import parallel_pocket

    def collective(obj):
        if obj.HandleMultipleFeatures != "Collectively" or obj.AdaptivePocketStart or obj.AdaptivePocketFinish:
            return False
        return all(base[1] and all("Face" in sub for sub in base[1]) for base in obj.Base)

    def area_op_shapes(self, obj):
        if not obj.Base or not collective(obj):
            return original(self, obj)
        # branche « faces, collectivement » de FreeCAD, la découpe et les intersections en parallèle
        import FreeCAD
        import Part

        removalshapes = []
        for base in obj.Base:
            Faces = [getattr(base[0].Shape, sub) for sub in base[1]]
            (fzmin, fzmax) = self.getMinMaxOfFaces(Faces)
            if obj.FinalDepth.Value < fzmin:
                mod.Path.Log.warning(mod.translate("CAM", "Final depth set below ZMin of face(s) selected."))
            shape = Part.makeCompound(Faces)
            env = mod.PathUtils.getEnvelope(base[0].Shape, subshape=shape, depthparams=self.depthparams)
            faceExtrusions = [f.extrude(FreeCAD.Vector(0.0, 0.0, 1.0)) for f in Faces]
            removal = parallel_pocket.removal_solids(env, base[0].Shape, faceExtrusions)
            if removal is None:
                removal = mod._identifyRemovalSolids(env.cut(base[0].Shape), faceExtrusions)
            obj.removalshape = removal
            removalshapes.append((obj.removalshape, False, "3DPocket"))
        return removalshapes

    def build_path_area(self, obj, baseobject, isHole, start, getsim):
        return parallel_pocket.build_path_area(area_mod, build, self, obj, baseobject, isHole, start, getsim)

    area_op_shapes.cam2027_patched = True
    cls.areaOpShapes = area_op_shapes
    cls._buildPathArea = build_path_area


def patch_pocket2d(mod=None):
    """Poche 2D sur de nombreux fonds (alvéoles d'un plateau) : les niveaux de chaque fond sont découpés dans des
    processus avant que FreeCAD ne les demande un par un (``parallel_pocket.precompute_face_sections``), repris
    seulement si la zone est exactement celle préparée. Installé seulement si ``_buildPathArea`` est le code
    attendu."""
    if mod is None:
        mod = importlib.import_module("Path.Op.PocketShape")
    cls = getattr(mod, "ObjectPocket", None)
    original = getattr(cls, "areaOpShapes", None)
    if original is None or getattr(original, "cam2027_patched", False):
        return
    import Path.Op.Area as area_mod

    build = area_mod.ObjectOp._buildPathArea
    if _sha1(build) not in AREA_BUILD_SHA1:
        return
    from . import parallel_pocket

    def area_op_shapes(self, obj):
        shapes = original(self, obj)
        try:
            self._cam2027_face_sections = parallel_pocket.precompute_face_sections(self, obj, shapes)
        except Exception:
            self._cam2027_face_sections = {}
        return shapes

    def build_path_area(self, obj, baseobject, isHole, start, getsim):
        import Path

        shipped = Path.fromShapes

        def from_shapes(**kw):  # [N1] T3-4 : contours à égalité dans un ordre stable
            kw["shapes"] = [stable_wire_order(sh) for sh in kw.get("shapes") or []]
            return shipped(**kw)

        Path.fromShapes = from_shapes
        try:
            return parallel_pocket.build_face_path_area(area_mod, build, self, obj, baseobject, isHole, start, getsim)
        finally:
            Path.fromShapes = shipped

    area_op_shapes.cam2027_patched = True
    cls.areaOpShapes = area_op_shapes
    cls._buildPathArea = build_path_area


def stable_wire_order(shape):
    """[N1] T3-4 : la découpe en niveaux de FreeCAD (``Path.Area``) rend les contours de même forme (restes des
    quatre angles d'une poche, contours symétriques autour d'un îlot) dans un ordre qui change d'un calcul à
    l'autre ; avec le tri des chemins désactivé (motif « Offset »), la poche démarrait à un autre angle à chaque
    recalcul (X32 Y21, X14 Y14, X14 Y21). Les contours consécutifs d'un même niveau (même nombre d'arêtes, boîtes
    disjointes : les restes des angles n'ont pas exactement la même aire) sont rangés par position ; deux niveaux
    d'une même poche sont emboîtés et gardent leur ordre. Une forme qui n'est pas un composé de contours est rendue
    telle quelle."""
    if shape.isNull() or shape.Faces or len(shape.Wires) < 2 or len(shape.Edges) != sum(len(w.Edges) for w in shape.Wires):
        return shape
    import Part

    def apart(a, b, eps=1e-6):
        return (a.XMax < b.XMin - eps or b.XMax < a.XMin - eps or a.YMax < b.YMin - eps or b.YMax < a.YMin - eps)

    def place(w):
        bb = w.BoundBox
        return (round(bb.XMin, 4), round(bb.YMin, 4), round(bb.XMax, 4), round(bb.YMax, 4))

    wires, out = list(shape.Wires), []
    i = 0
    while i < len(wires):
        group = [wires[i]]
        j = i + 1
        while (j < len(wires) and len(wires[j].Edges) == len(wires[i].Edges)
               and all(apart(wires[j].BoundBox, g.BoundBox) for g in group)):
            group.append(wires[j])
            j += 1
        out.extend(sorted(group, key=place) if len(group) > 1 else group)
        i = j
    if all(a.isSame(b) for a, b in zip(out, wires)):
        return shape
    return Part.makeCompound(out)


def create_operation(job, kind, name, tool_controller, base=None, params=None):
    """Crée l'opération dans le job ; retourne (objet, liste de paramètres ignorés).

    ``base`` : liste de tuples ``(objet, ["Face6", "Edge3"])``. Les objets
    doivent être les clones du modèle du job (``job.Model.Group``) ; un objet
    source est remplacé automatiquement par son clone.
    ``params`` : propriétés FreeCAD de l'opération ; les noms inconnus pour la
    stratégie sont retournés dans la liste « ignorés » (et signalés).
    """
    import FreeCAD

    import PathScripts.PathUtils as PathUtils

    doc = job.Document
    previous = FreeCAD.ActiveDocument
    FreeCAD.setActiveDocument(doc.Name)
    # FreeCAD choisit le ToolController par défaut via PathUtils.UserInput (dialogue
    # en mode graphique, variable non liée en mode console quand le job a plusieurs
    # contrôleurs). On impose le nôtre le temps de la création.
    saved_input = PathUtils.UserInput
    PathUtils.UserInput = _ForcedToolController(tool_controller)
    # FreeCAD 1.0 : Create() des opérations sur trous (perçage, hélice, filetage) cherche
    # les trous avant que le modèle du job soit résolu (self.model = None) ; on le fournit.
    import Path.Op.CircularHoleBase as CircularHoleBase

    saved_find = CircularHoleBase.ObjectOp.findAllHoles

    def _find_all_holes(proxy, obj, *args):  # FreeCAD 26 : (obj, selection)
        if proxy.model is None:
            proxy.model = job.Model.Group
        return saved_find(proxy, obj, *args)

    CircularHoleBase.ObjectOp.findAllHoles = _find_all_holes
    try:
        mod = strategy_module(kind)
        op = mod.Create(name, parentJob=job)
    finally:
        PathUtils.UserInput = saved_input
        CircularHoleBase.ObjectOp.findAllHoles = saved_find
        if previous is not None and previous.Name != doc.Name:
            try:
                FreeCAD.setActiveDocument(previous.Name)
            except Exception:
                pass
    op.Label = name
    op.ToolController = tool_controller
    if FreeCAD.GuiUp and op.ViewObject is not None:
        # même fournisseur de vue que l'atelier CAM (icône, panneau de tâches, affichage du parcours)
        import Path.Op.Gui.Base as PathOpGui

        module = STRATEGIES[kind]["module"]
        if module.startswith("cam2027."):  # stratégie propre à CAM2027
            res = _own_strategy_resources(importlib.import_module(module), kind)
        else:
            res = importlib.import_module(module.replace("Path.Op.", "Path.Op.Gui.")).Command.res
        op.ViewObject.Proxy = PathOpGui.ViewProvider(op.ViewObject, res)
        op.ViewObject.Proxy.deleteOnReject = False  # opération déjà créée : Annuler sur sa page ne la supprime pas
        op.ViewObject.Visibility = True
    model_aware_objects = None
    if kind == "rough3d":
        whole = all(not subs for _o, subs in (base or []))
        if whole and "ModelAwareExperiment" in op.PropertiesList:
            # pièce entière : mode « modèle » de l'adaptative (FreeCAD 1.1) : pièce et brut tranchés à chaque
            # niveau. Le mode classique avec toutes les faces en relief comme base (1152 faces pour un plateau
            # à alvéoles) calculait plus de 15 min, interface figée.
            op.ModelAwareExperiment = True
            model_aware_objects = [model_clone(job, obj) for obj, _s in (base or [])] or list(job.Model.Group)
            base = []
        else:
            base = [(obj, list(subs) or raised_faces(model_clone(job, obj))) for obj, subs in (base or [])]
            faces = sum(len(subs) for _o, subs in base)
            if whole and faces > MAX_CLASSIC_ROUGH_FACES:
                raise UserError("3D roughing of the whole part ({n} faces in relief) is too slow without the model-aware mode of FreeCAD 1.1: select the faces to rough",
                                n=faces)
    explicit = [(model_clone(job, obj), list(subs)) for obj, subs in (base or []) if subs]
    if explicit:
        op.Base = explicit
    elif base and kind not in HOLE_STRATEGIES:
        op.Base = [(model_clone(job, obj), []) for obj, _subs in base]
    elif kind in HOLE_STRATEGIES:
        from .. import compat26

        compat26.find_all_holes(op, job)  # FreeCAD 26 : trous cherchés ici (1.1.4 : déjà par Create)
    # stratégies sur trous sans sous-élément : garder les trous détectés par FreeCAD (findAllHoles)
    ignored = set_params(op, params)
    if model_aware_objects is not None:
        extra = {"ZStockToLeave": params.get("StockToLeave", 0.5)}
        if "FinalDepth" not in params:  # sinon : dessus de la pièce, un seul niveau
            extra["FinalDepth"] = min(o.Shape.BoundBox.ZMin for o in model_aware_objects)
        set_params(op, extra)
    if getattr(op, "Active", None) is False:
        op.Active = True
    return op, ignored


def set_params(op, params):
    """Applique des propriétés à une opération ; retourne la liste des noms inconnus (ignorés)."""
    from .. import compat26

    ignored = []
    items = list((params or {}).items())
    if "StartDepth" in (params or {}) and "FinalDepth" in params and "FinalDepth" in op.PropertiesList:
        # [C2] chaque profondeur posée relance opUpdateDepths : un départ posé sous l'ancienne finale passait un
        # instant pour la valeur de repli de FreeCAD (départ 1) et les deux saisies étaient remplacées
        try:
            first = "FinalDepth" if float(getattr(params["StartDepth"], "Value", params["StartDepth"])) <= op.FinalDepth.Value else "StartDepth"
            items.sort(key=lambda kv: kv[0] != first)
        except (TypeError, ValueError):
            pass
    for key, value in items:
        if key not in op.PropertiesList:
            alias = compat26.param_alias(op, key)  # propriété renommée (FreeCAD 26) ; jamais sous 1.1.4
            if alias is None:
                ignored.append(key)
                continue
            key, write, _read = alias
            if write is not None:
                value = write(op, value)
        type_id = op.getTypeIdOfProperty(key)
        if type_id in _QUANTITY_TYPES:
            # couper l'expression héritée de la feuille de réglage avant d'imposer une valeur
            op.setExpression(key, None)
        if _KINDS.get(type_id) == "vector" and isinstance(value, (tuple, list)):
            import FreeCAD

            value = FreeCAD.Vector(*[float(v) for v in value])
        extra = {}
        if type_id == "App::PropertyEnumeration" and isinstance(value, str):
            value, extra = compat26.enum_value(op, key, value)  # valeur renommée (FreeCAD 26) ; jamais sous 1.1.4
        setattr(op, key, value)
        for name, v in extra.items():
            setattr(op, name, v)
    return ignored


_QUANTITY_TYPES = ("App::PropertyLength", "App::PropertyDistance", "App::PropertyAngle", "App::PropertyQuantity",
                   "App::PropertySpeed", "App::PropertyTime")

#: type de propriété FreeCAD -> genre simple pour l'éditeur
_KINDS = {
    "App::PropertyLength": "length",
    "App::PropertyDistance": "length",
    "App::PropertyAngle": "angle",
    "App::PropertyPercent": "percent",
    "App::PropertyInteger": "int",
    "App::PropertyIntegerConstraint": "int",
    "App::PropertyBool": "bool",
    "App::PropertyEnumeration": "enum",
    "App::PropertyFloat": "float",
    "App::PropertyFloatConstraint": "float",
    "App::PropertyQuantity": "float",
    "App::PropertyTime": "float",
    "App::PropertyString": "string",
    "App::PropertyVector": "vector",
    "App::PropertyVectorDistance": "vector",
    "App::PropertyPosition": "vector",
}


def param_kind(op, name):
    """Retourne (genre, choix) d'une propriété : genre parmi length/angle/percent/int/bool/enum/float/string/other."""
    type_id = op.getTypeIdOfProperty(name)
    kind = _KINDS.get(type_id, "other")
    choices = tuple(op.getEnumerationsOfProperty(name)) if kind == "enum" else ()
    return kind, choices


def read_params(op, names):
    """Valeurs courantes (nombres en mm / degrés, chaînes, booléens) des propriétés existantes."""
    from .. import compat26

    values = {}
    for name in names:
        read = None
        prop = name
        if name not in op.PropertiesList:
            alias = compat26.param_alias(op, name)  # propriété renommée (FreeCAD 26) ; jamais sous 1.1.4
            if alias is None:
                continue
            prop, _write, read = alias
        kind, _choices = param_kind(op, prop)
        value = getattr(op, prop)
        if read is not None:
            values[name] = read(op, value)
            continue
        if kind in ("length", "angle"):
            value = float(value.getValueAs("mm" if kind == "length" else "deg")) if hasattr(value, "getValueAs") else float(value)
        elif kind == "float" and hasattr(value, "Value"):
            value = float(value.Value)
        elif kind == "vector":
            value = (float(value.x), float(value.y), float(value.z))
        elif kind == "other":
            continue
        values[name] = value
    return values


class _ForcedToolController(object):
    def __init__(self, tc):
        self.tc = tc

    def selectedToolController(self):
        return self.tc

    def chooseToolController(self, controllers):
        return self.tc


def raised_faces(obj, tol=1e-6):
    """Faces « en relief » d'un solide pour l'ébauche 3D : faces non planes et faces planes non horizontales
    situées au-dessus du plus bas plancher horizontal supérieur (le dessus de la plaque d'appui)."""
    shape = obj.Shape
    source = (getattr(obj, "Objects", None) or [obj])[0]
    if hasattr(source, "ReliefBase") or hasattr(obj, "ReliefBase"):
        # relief depuis une image : la surface du dessus seule (ses parois descendent jusqu'au fond)
        curved = [(f.Area, i) for i, f in enumerate(shape.Faces, 1) if f.Surface.__class__.__name__ != "Plane"]
        return ["Face%d" % max(curved)[1]] if curved else []
    floors = []
    for f in shape.Faces:
        if f.Surface.__class__.__name__ == "Plane" and abs(f.BoundBox.ZMax - f.BoundBox.ZMin) < tol \
                and f.BoundBox.ZMax > shape.BoundBox.ZMin + tol:
            floors.append(f.BoundBox.ZMax)
    floor = min(floors) if floors else shape.BoundBox.ZMin
    names = []
    for i, f in enumerate(shape.Faces, 1):
        bb = f.BoundBox
        horizontal = f.Surface.__class__.__name__ == "Plane" and abs(bb.ZMax - bb.ZMin) < tol
        if not horizontal and bb.ZMax > floor + tol:
            names.append("Face%d" % i)
    return names


def model_clone(job, obj):
    """Clone du job correspondant a un objet source (ou l'objet lui-meme s'il est deja un clone)."""
    if obj in job.Model.Group:
        return obj
    for clone in job.Model.Group:
        if getattr(clone, "Objects", None) and obj in clone.Objects:
            return clone
        if getattr(clone, "Base", None) is obj:
            return clone
    return obj


#: états de calcul normalisés (charte « Atelier ») -> (libellé anglais, niveau d'état pour la couleur)
COMPUTE_STATES = {
    "inactive": ("Inactive", "muted"),
    "todo": ("To compute", "todo"),
    "stale": ("To recompute", "stale"),
    "failed": ("Failed", "error"),
    "warning": ("Warning", "warning"),
    "computed": ("Computed", "ok"),
}


_CUTTING_CODES = ("G1", "G01", "G2", "G02", "G3", "G03", "G73", "G81", "G82", "G83", "G84", "G85")


def compute_state(obj, base=None, record=None, stats=None):
    """État de calcul d'une opération (ou de son habillage ``obj``) d'après l'objet FreeCAD.

    Lu sur l'état réel du document (``State`` / ``isValid`` / commandes), jamais maintenu à part :
    ``todo`` = jamais calculée, ``stale`` = dépendance modifiée depuis le dernier calcul,
    ``failed`` = calcul en erreur ou parcours vide, ``warning`` = calculée avec avertissements
    (approximation d'outil, paramètres ignorés), ``computed`` = calculée. « computed » ne veut pas
    dire « vérifiée » ni « sûre pour la machine ».
    """
    base = base or obj
    if getattr(base, "Active", True) is False:
        return "inactive"
    states = set(getattr(obj, "State", []) or []) | set(getattr(base, "State", []) or [])
    if stats is None:  # [T4] ``stats`` : déjà lues par l'appelant (``path_stats(obj.Path, obj)``)
        stats = op_path_stats(obj) if "Path" in obj.PropertiesList else None
    cutting = stats["cutting"] if stats else 0
    if "Invalid" in states or not obj.isValid():
        return "failed"
    if "Touched" in states:
        return "todo" if not (stats and stats["commands"]) else "stale"
    if cutting == 0:
        return "failed"  # aucun mouvement de coupe : rien ne sera usiné
    if record:
        from ..tools.bridge import OBSOLETE_WARNINGS

        warnings = [w for w in record.get("warnings") or [] if w not in OBSOLETE_WARNINGS]
        if warnings or record.get("ignored_params"):
            return "warning"
    return "computed"


#: statistiques de parcours déjà lues : empreinte -> statistiques (le panneau Projet les relit à chaque
#: rafraîchissement ; relire 350 000 commandes en Python prend environ une seconde)
_PATH_STATS = {}
_PATH_STATS_MAX = 256  # le navigateur relit chaque opération à chaque rafraîchissement : au-delà de 64, le cache tournait


def _feed_key(obj):
    """Avances et vitesse du contrôleur d'outil de l'opération (ou de l'opération habillée) : elles changent
    les F du parcours sans changer sa géométrie."""
    from .docobjects import prop  # [N4] lu à chaque rafraîchissement du navigateur : lecture sans fuite

    seen = 0
    while obj is not None and seen < 8:
        tc = prop(obj, "ToolController")
        if tc is not None:
            out = []
            for k in ("HorizFeed", "VertFeed", "SpindleSpeed"):
                v = prop(tc, k, 0)
                out.append(round(float(getattr(v, "Value", v or 0)), 6))
            return tuple(out)
        obj = prop(obj, "Base")
        seen += 1
    return ()


def _path_key(path, owner):
    """Empreinte d'un parcours sans relire ses commandes : nombre, longueur, boîte englobante, avances du
    contrôleur d'outil de ``owner``."""
    bb = path.BoundBox
    return (path.Size, round(float(path.Length), 9),
            tuple(round(v, 9) for v in (bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax)),
            getattr(owner, "Name", None), _feed_key(owner))


_STATS_AXES = ("X", "Y", "Z", "A", "B", "C")
#: commandes lues entre deux retours à l'interface (``warm_op_path_stats``) : 10 000 = environ 30 ms
STATS_CHUNK = 10000


def _read_stats(path, key, chunk=STATS_CHUNK):
    """Lit les commandes de ``path`` par tranches de ``chunk`` : ``None`` après chaque tranche sauf la
    dernière, puis les statistiques (mémorisées sous ``key``)."""
    cmds = path.Commands
    n = len(cmds)
    cutting_codes = frozenset(_CUTTING_CODES)
    names = set()
    raw_feeds = set()
    bbox = {}
    order = []
    cutting = 0
    for start in range(0, n, chunk):
        vals = {k: [] for k in _STATS_AXES}
        for c in cmds[start:start + chunk]:
            name = c.Name
            names.add(name)
            if name in cutting_codes:
                cutting += 1
            for k, v in c.Parameters.items():
                lst = vals.get(k)
                if lst is not None:
                    if not lst and k not in bbox and k not in order:
                        order.append(k)  # ordre d'apparition des axes, comme l'ancienne lecture
                    lst.append(v)
                elif k == "F":
                    raw_feeds.add(v)
        for k, lst in vals.items():
            if lst:
                lo, hi = min(lst), max(lst)
                if k in bbox:
                    lo, hi = min(bbox[k][0], lo), max(bbox[k][1], hi)
                bbox[k] = (lo, hi)
        if start + chunk < n:
            yield None
    bbox = {k: bbox[k] for k in order}
    stats = {"commands": n, "cutting": cutting, "feeds": sorted(set(round(float(f) * 60.0, 3) for f in raw_feeds)),
             "axes": sorted(bbox), "gcodes": sorted(names), "bbox": bbox, "length_mm": float(path.Length)}
    if len(_PATH_STATS) >= _PATH_STATS_MAX:
        # la plus ancienne seulement : tout vider faisait relire tous les parcours au rafraîchissement suivant du
        # panneau (0,5 s pour 21 000 commandes, hors de toute fenêtre de progression)
        _PATH_STATS.pop(next(iter(_PATH_STATS)))
    _PATH_STATS[key] = stats
    yield stats


def path_stats(path, owner=None):
    """Commandes, mouvements de coupe, avances (mm/min), axes, codes et enveloppe d'un ``Path`` ; lus une fois
    par parcours (empreinte sans relire les commandes : nombre, longueur, boîte englobante, avances du
    contrôleur d'outil de ``owner``)."""
    key = _path_key(path, owner)
    hit = _PATH_STATS.pop(key, None)
    if hit is not None:
        _PATH_STATS[key] = hit  # la plus récemment lue : gardée le plus longtemps
        return hit
    for stats in _read_stats(path, key):
        pass
    return stats


#: valeurs tirées du parcours de chaque objet, (document, objet) -> {nom: valeur} : statistiques (``op_path_stats``)
#: et empreinte du G-code (``path_digest``). Oubliées dès que la propriété ``Path`` de l'objet change (observateur du
#: document : calcul, Ctrl+Z, habillage, suppression, document fermé) ; tant qu'elle ne change pas, le parcours
#: n'est plus relu (copier ``obj.Path`` puis lire sa boîte coûte 0,3 s sur 370 000 commandes, plusieurs secondes en
#: fin de longue session, à chaque rafraîchissement du panneau Projet et pour chaque opération)
_PATH_CACHE = {}
_path_observer = None


class _PathCacheObserver(object):
    def slotChangedObject(self, obj, prop):
        if prop == "Path":
            _forget_path(obj)

    def slotDeletedObject(self, obj):
        _forget_path(obj)

    def slotDeletedDocument(self, doc):
        for key in [k for k in _PATH_CACHE if k[0] == doc.Name]:
            _PATH_CACHE.pop(key, None)


def _forget_path(obj):
    try:
        _PATH_CACHE.pop((obj.Document.Name, obj.Name), None)
    except Exception:  # objet en cours de suppression
        pass


def path_cache(obj):
    """Valeurs mémorisées pour le parcours actuel de ``obj`` (dictionnaire vidé quand ``Path`` change)."""
    import FreeCAD

    global _path_observer
    if _path_observer is None:
        _path_observer = _PathCacheObserver()
        FreeCAD.addDocumentObserver(_path_observer)
    return _PATH_CACHE.setdefault((obj.Document.Name, obj.Name), {})


def op_path_stats(obj):
    """``path_stats(obj.Path, obj)`` sans relire le parcours tant qu'il n'a pas changé (avances du contrôleur
    d'outil comparées à chaque lecture)."""
    from .docobjects import prop

    feeds = _feed_key(obj)
    entry = path_cache(obj)
    hit = entry.get("stats")
    if hit is not None and hit[0] == feeds:
        return hit[1]
    stats = path_stats(prop(obj, "Path"), obj)
    entry["stats"] = (feeds, stats)
    return stats


def has_op_path_stats(obj):
    """Vrai si ``op_path_stats(obj)`` est déjà connu (sans relire ni copier le parcours)."""
    hit = path_cache(obj).get("stats")
    return hit is not None and hit[0] == _feed_key(obj)


def warm_op_path_stats(obj, chunk=STATS_CHUNK):
    """``op_path_stats(obj)`` par tranches : générateur qui rend la main après chaque tranche de ``chunk``
    commandes (le panneau Projet lit ainsi pendant que l'interface est libre les parcours de l'autre face d'un
    recto-verso : la bascule de face n'en relit plus 300 000 d'un coup). Rien n'est gardé si le parcours change
    entre deux tranches."""
    from .docobjects import prop

    feeds = _feed_key(obj)
    entry = path_cache(obj)
    hit = entry.get("stats")
    if hit is not None and hit[0] == feeds:
        return
    path = prop(obj, "Path")
    key = _path_key(path, obj)
    stats = _PATH_STATS.get(key)
    if stats is None:
        yield  # copie du parcours et empreinte : une tranche à elles seules sur 600 000 commandes
        for stats in _read_stats(path, key, chunk):
            if stats is None:
                yield
    if path_cache(obj) is entry:
        entry["stats"] = (feeds, stats)


def path_digest(obj, commands=None):
    """SHA-1 du G-code du parcours de ``obj``, relu seulement quand ``Path`` a changé (``toGCode`` : 0,6 s sur
    370 000 commandes, 5 s en fin de longue session). ``commands`` : ``obj.Path.Commands`` déjà lues, même
    empreinte calculée commande par commande (un seul appel ``toGCode`` figeait l'interface 4,7 s sur le
    million de commandes de la figurine ; ainsi l'horloge de l'interface passe entre deux)."""
    import hashlib

    entry = path_cache(obj)
    digest = entry.get("digest")
    if digest is None:
        if commands is None:
            digest = hashlib.sha1(obj.Path.toGCode().encode()).digest()
        else:
            h = hashlib.sha1()
            for c in commands:
                h.update(c.toGCode().encode())
                h.update(b"\n")
            digest = h.digest()
        entry["digest"] = digest
    return digest


def toolpath_summary(op, stats=None):
    """Résumé du parcours calculé (pour l'examen et les tests).

    Les avances des commandes Path sont en mm/s (unité interne FreeCAD) ; elles
    sont converties en mm/min. L'enveloppe est calculée sur les points
    programmés (``Path.BoundBox`` inclut l'origine et n'est pas utilisable).
    """
    st = stats if stats is not None else op_path_stats(op)
    bbox = st["bbox"]
    return {
        "name": op.Label,
        "commands": st["commands"],
        "length_mm": st["length_mm"],
        "feeds": st["feeds"],
        "axes": st["axes"],
        "gcodes": st["gcodes"],
        "bbox": dict(bbox),
        "zmin": bbox["Z"][0] if "Z" in bbox else None,
        "zmax": bbox["Z"][1] if "Z" in bbox else None,
        "cycle_time": getattr(op, "CycleTime", None),
    }
