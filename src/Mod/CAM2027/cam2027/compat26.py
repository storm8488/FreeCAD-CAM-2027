# SPDX-License-Identifier: LGPL-2.1-or-later
"""Compatibilité avec la génération suivante de FreeCAD (26.x, build hebdomadaire 2026.10.21).

FreeCAD 1.1.4 reste la cible : rien ici ne change le comportement sous 1.1.x. Chaque écart est détecté sur
l'objet ou le code FreeCAD lui-même (nom de propriété, attribut, empreinte SHA-1), pas seulement sur le numéro de
version ; ``generation()`` sert au rapport d'environnement et aux tests.

Écarts gérés :

- propriétés d'opération renommées ou converties (``ZigZagAngle`` -> ``Angle``, ``HelixDiameterLimit`` en mm ->
  ``HelixMaxDiameterPercent`` en % du diamètre de l'outil, ...). CAM2027 garde les noms de 1.1.4 dans ses tables
  (``STRATEGIES``, gabarits, projets) ; ``param_alias`` donne le nom réel quand l'opération n'a pas le nom 1.1.4.
  Le nom 1.1.4, s'il existe sur l'opération, est toujours pris tel quel ;
- ``area.Adaptive2d`` : ``Execute(stock, path, clearedArea, progress)`` et hélice cible / minimale
  (``adaptive2d_next_api``) : le calcul parallèle de CAM2027 (``parallel_adaptive``) n'est pas installé, FreeCAD
  calcule seul (il réduit lui-même l'hélice qui ne tient pas) ;
- empreintes SHA-1 du code FreeCAD de la génération 26 pour les patchs dont le code d'origine n'a changé qu'à la
  marge (``*_SHA1_26``, voir ``operations``).
"""

from . import compat

#: première version de la nouvelle génération (le build hebdomadaire se déclare au-delà de 1.1)
NEXT_GENERATION = (1, 2, 0)

#: ``Path.Op.Adaptive._workingEdgeHelperRoughing`` du build 2026.10.21 : seule la variable morte ``lastdepth``
#: a disparu, le remplacement de CAM2027 fait le même calcul
ROUGHING_HELPER_SHA1_26 = "0aefd31f9a4d1afdb91bfafd1958428d4dcfaf7f"
#: ``Path.Op.Vcarve.ObjectVcarve.buildMedialWires`` du build 2026.10.21 : même calcul, caches de débogage
#: renommés (``voronoiDebugMedialCache``) et arêtes brutes gardées (``voronoiDebugEdgeCache``)
VCARVE_MEDIAL_SHA1_26 = "7d1c07f90fc033f4a29d2a0ebd6af1ce954febee"


#: optimisations CAM2027 non portées sur la génération 26 : le code FreeCAD qu'elles remplacent y est réécrit, la
#: garde SHA-1 les laisse de côté et FreeCAD calcule seul (même résultat qu'avant la garde, plus lent)
NOT_PORTED = {
    "combine_faces": "Path.Geom.combineHorizontalFaces rewritten upstream (keepOrder, z, tol): patch not installed",
    "pocket3d": "Path.Op.Pocket.areaOpShapes / Area._buildPathArea rewritten upstream (linkingArgs): parallel 3D "
                "pocket not installed",
    "pocket2d": "Path.Op.Area._buildPathArea rewritten upstream (finishing passes, linking): parallel 2D pocket "
                "not installed",
    "adaptive": "area.Adaptive2d: Execute(stock, path, clearedArea, progress), helixRampTargetDiameter / "
                "helixRampMinDiameter (FreeCAD shrinks the helix itself): parallel adaptive not installed",
    "waterline": "Waterline layers now chain through SafeHeight and OCL Adaptive (layerEndPnt): parallel layers "
                 "fall back to FreeCAD's serial computation",
}


def generation():
    """``"1.1"`` (FreeCAD 1.0 / 1.1, la cible) ou ``"26"`` (génération suivante)."""
    return "26" if compat.freecad_version() >= NEXT_GENERATION else "1.1"


def is_next_generation():
    return generation() == "26"


def adaptive2d_next_api(area):
    """Vrai si ``area.Adaptive2d`` est celle de la génération 26 (hélice cible / minimale, ``clearedArea``)."""
    try:
        return hasattr(area.Adaptive2d(), "helixRampMinDiameter")
    except Exception:
        return False


def _takes(fn, name):
    import inspect

    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def make_dressup(mod, obj, base):
    """Proxy ``mod.ObjectDressup`` d'un habillage posé sur ``base`` : ``ObjectDressup(obj)`` puis ``obj.Base``
    (1.1.4), ou ``ObjectDressup(obj, base)`` qui pose lui-même ``Base`` (génération 26)."""
    cls = mod.ObjectDressup
    if _takes(cls.__init__, "base"):
        return cls(obj, base)
    proxy = cls(obj)
    obj.Base = base
    return proxy


def generate_tags(proxy, obj, count):
    """Attaches au nombre demandé : ``generateTags(obj, count)`` (1.1.4) ; en génération 26 ``generateTags(obj)``
    lit le nombre dans ``minCount`` / ``maxCount`` du proxy (le plus long contour en reçoit ``maxCount``)."""
    if _takes(proxy.generateTags, "count"):
        return proxy.generateTags(obj, count)
    proxy.minCount = proxy.maxCount = count
    return proxy.generateTags(obj)


def hole_diameter(op, base, sub):
    """``holeDiameter(obj, base, sub)`` (1.1.4) ou ``holeDiameter(base, sub)`` (génération 26)."""
    fn = op.Proxy.holeDiameter
    return fn(op, base, sub) if _takes(fn, "obj") else fn(base, sub)


def hole_position(op, base, sub):
    """``holePosition(obj, base, sub)`` (1.1.4) ou ``holePosition(base, sub)`` (génération 26)."""
    fn = op.Proxy.holePosition
    return fn(op, base, sub) if _takes(fn, "obj") else fn(base, sub)


def find_all_holes(op, job):
    """Opération sur trous sans sous-élément : en 1.1.4 FreeCAD cherche les trous dès ``Create`` ; en génération
    26 seulement sur le bouton de sa page (``findAllHoles(obj, selection)``, outil requis). Appelée une fois le
    contrôleur d'outil posé ; sans effet sous 1.1.4 (``findAllHoles(obj)`` sans ``selection``)."""
    proxy = getattr(op, "Proxy", None)
    find = getattr(proxy, "findAllHoles", None)
    if find is None or op.Base or not _takes(find, "selection"):
        return False
    if getattr(proxy, "model", None) is None:
        proxy.model = job.Model.Group
    find(op)
    return True


def _tool_diameter(op):
    try:
        return float(op.ToolController.Tool.Diameter.Value)
    except Exception:
        return 0.0


def _helix_mm_to_percent(op, value):
    # même conversion que la migration de FreeCAD (Adaptive.opOnDocumentRestored) : 0 = automatique -> 75 %
    d = _tool_diameter(op)
    mm = float(getattr(value, "Value", value))
    if mm == 0 or d <= 0:
        return 75
    return max(1, min(100, int(round(100.0 * mm / d))))


def _helix_percent_to_mm(op, value):
    return round(float(value) / 100.0 * _tool_diameter(op), 3)


#: nom FreeCAD 1.1.4 -> [(nom génération 26, conversion écriture, conversion lecture)] ; conversions ``None`` =
#: valeur reprise telle quelle. Relevé sur les migrations ``opOnDocumentRestored`` du build 2026.10.21.
PROPERTY_ALIASES = {
    "ZigZagAngle": [("Angle", None, None)],  # PocketBase
    "StepOver": [("StepOverPercent", None, None)],  # Adaptive (% du diamètre dans les deux versions)
    "HelixAngle": [("HelixMaxRampAngle", None, None)],  # Adaptive, Helix
    "HelixDiameterLimit": [("HelixMaxDiameterPercent", _helix_mm_to_percent, _helix_percent_to_mm)],  # Adaptive
    "HelixMaxStepdown": [("HelixMaxPitch", None, None)],  # Adaptive
    "HelixPitch": [("HelixMaxPitch", None, None)],  # Helix
    "StartSide": [("StartAt", None, None)],  # Helix
    "StartRadius": [("RadialStockToLeaveInner", None, None)],  # Helix
    "OffsetExtra": [("RadialStockToLeaveOuter", None, None)],  # Helix
    "RetractHeight": [("PeckRetract", None, None)],  # Drilling
    "chipBreakEnabled": [("ChipBreakEnabled", None, None)],  # Drilling
    "feedRetractEnabled": [("FeedRetractEnabled", None, None)],  # Drilling
}

#: propriétés de 1.1.4 supprimées sans équivalent direct dans la génération 26 (ignorées, comme toute propriété
#: inconnue)
REMOVED = ("MinTravel", "PocketLastStepOver", "RetractMode", "UseHelixArcs", "JoinType", "MiterLimit",
           "SegmentationFactor")


#: (propriété, valeur 1.1.4) -> (valeur génération 26, propriétés à poser en plus), d'après les migrations du
#: build 2026.10.21 : « Drill Tip » devenu « Tool Tip » (perçage et taraudage) ; « ZigZagOffset » remplacé par
#: « ZigZag » suivi d'une passe de finition
ENUM_ALIASES = {
    ("ExtraOffset", "Drill Tip"): ("Tool Tip", {}),
    ("ExtraOffset", "2x Drill Tip"): ("2x Tool Tip", {}),
    ("ClearingPattern", "ZigZagOffset"): ("ZigZag", {"FinishingPasses": 1}),
}


def enum_value(op, name, value):
    """Valeur d'énumération à poser : ``value`` si l'opération la connaît (toujours sous 1.1.4), sinon son
    équivalent de la génération 26 ; retourne ``(valeur, propriétés en plus)``."""
    try:
        choices = op.getEnumerationsOfProperty(name) or ()
    except Exception:
        return value, {}
    if value in choices:
        return value, {}
    alias, extra = ENUM_ALIASES.get((name, value), (None, {}))
    if alias is None or alias not in choices:
        return value, {}
    return alias, {k: v for k, v in extra.items() if k in op.PropertiesList}


def param_alias(op, name):
    """Nom réel de la propriété ``name`` (nom 1.1.4) sur ``op`` : ``name`` lui-même s'il existe, sinon le nom
    renommé de la génération 26 avec ses conversions ``(nom, écriture, lecture)`` ; ``None`` si aucun."""
    props = op.PropertiesList
    if name in props:
        return name, None, None
    for alias, write, read in PROPERTY_ALIASES.get(name, ()):
        if alias in props:
            return alias, write, read
    return None
