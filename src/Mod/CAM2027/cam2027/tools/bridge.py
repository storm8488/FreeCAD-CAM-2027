# SPDX-License-Identifier: LGPL-2.1-or-later
"""Pont entre la bibliothèque CAM2027 et les objets CAM de FreeCAD.

Produit, à partir d'un :class:`ToolAssembly` et d'un préréglage résolu :

- un objet ``ToolBit`` FreeCAD (forme paramétrique du module CAM) ;
- un ``ToolController`` portant les avances et la vitesse de broche.

Les correspondances de formes sont approximatives pour certains types (voir
``SHAPE_MAP``) : le ToolBit FreeCAD sert aux calculs de parcours 2D/2,5D qui
n'utilisent que le diamètre, l'angle de pointe et la longueur. Les
approximations sont signalées dans ``warnings``.
"""

import contextlib

import FreeCAD

from ..compat import tool_api
from .model import tapered_ball_cutter

# type CAM2027 -> (fichier de forme FreeCAD, avertissement éventuel)
SHAPE_MAP = {
    "endmill": ("endmill.fcstd", None),
    "facemill": ("endmill.fcstd", None),  # fond plat au diamètre de coupe : représentation exacte pour surfacer
    "ballend": ("ballend.fcstd", None),
    "bullnose": ("bullnose.fcstd", None),
    "taper": ("endmill.fcstd", "tapered flat end mill represented by its tip diameter as a flat end mill"),
    "taperedball": ("taperedballnose.fcstd", None),  # 1.1+ ; repli ballend sur 1.0
    "vbit": ("v-bit.fcstd", None),
    "engrave": ("v-bit.fcstd", None),
    "chamfer": ("chamfer.fcstd", None),
    "threadmill": ("thread-mill.fcstd", None),
    "drill": ("drill.fcstd", None),
    "form": ("endmill.fcstd", "form cutter represented as a flat end mill (profile ignored)"),
    "dovetail": ("dovetail.fcstd", None),
    "lollipop": ("ballend.fcstd", "lollipop mill represented as a ball end mill (undercut ignored)"),
    "radius": ("radius.fcstd", None),  # 1.1+ ; repli endmill sur 1.0
    "slot": ("endmill.fcstd", "slot mill represented as a flat end mill (undercut ignored)"),
    "barrel": ("endmill.fcstd", "barrel mill represented as a flat end mill: no toolpath strategy supports it yet"),
    "lens": ("endmill.fcstd", "lens mill represented as a flat end mill: no toolpath strategy supports it yet"),
    "ogive": ("endmill.fcstd", "ogive mill represented as a flat end mill: no toolpath strategy supports it yet"),
    "taperbarrel": ("endmill.fcstd", "taper barrel mill represented as a flat end mill: no toolpath strategy supports it yet"),
}


#: avertissements enregistrés par d'anciennes versions et retirés depuis (ignorés dans les projets existants)
OBSOLETE_WARNINGS = ("face mill represented as a flat end mill",)


def shape_parameters(tool):
    """Retourne (nom de forme, paramètres FreeCAD en chaînes avec unités, avertissements)."""
    g = tool.geometry
    shape, warn = SHAPE_MAP[tool.tool_type]
    warnings = [warn] if warn else []
    p = {
        "Diameter": _mm(g.diameter),
        "Length": _mm(g.overall_length),
        "ShankDiameter": _mm(g.shank_diameter),
        "CuttingEdgeHeight": _mm(g.flute_length),
    }
    if tool.tool_type in ("bullnose", "facemill"):
        p["FlatRadius"] = _mm(max(g.diameter / 2.0 - (g.corner_radius or 0.0), 0.0))
    if tool.tool_type in ("vbit", "engrave", "chamfer"):
        p["CuttingEdgeAngle"] = _deg(g.tip_included_angle_deg)
        p["TipDiameter"] = _mm(g.tip_diameter or 0.0)
    if tool.tool_type == "drill":
        p = {"Diameter": _mm(g.diameter), "Length": _mm(g.overall_length), "TipAngle": _deg(g.tip_included_angle_deg)}
    if tool.tool_type == "threadmill":
        p = {
            "Diameter": _mm(g.diameter),
            "Length": _mm(g.overall_length),
            "ShankDiameter": _mm(g.shank_diameter),
            "Crest": _mm(0.0),
            # l'esquisse FreeCAD exige un col plus étroit que le diamètre de coupe
            "NeckDiameter": _mm(min(g.shank_diameter, 0.8 * g.diameter)),
            "NeckLength": _mm(max((g.shoulder_length or g.flute_length) - g.flute_length, 0.0)),
        }
    if tool.tool_type == "dovetail":
        p["CuttingEdgeAngle"] = _deg(2.0 * g.taper_half_angle_deg)
        p["NeckDiameter"] = _mm(g.shank_diameter)
        p["NeckHeight"] = _mm(max((g.shoulder_length or g.flute_length) - g.flute_length, 0.0))
        p["TipDiameter"] = _mm(g.diameter)
    if tool.tool_type == "radius":
        if tool_api() == "legacy":
            shape = "endmill.fcstd"
            warnings.append("radius mill represented as a flat end mill on FreeCAD 1.0")
        else:
            p["FlatRadius"] = _mm(max(g.diameter / 2.0 - (g.corner_radius or 0.0), 0.0))
    if tool.tool_type == "taperedball":
        if tool_api() == "legacy":
            shape = "ballend.fcstd"
            warnings.append("tapered ball nose represented as a ball end mill on FreeCAD 1.0")
        else:
            # forme FreeCAD : angle inclus (l'esquisse en prend la moitié) et diamètre en haut du cône
            ball, top, half = tapered_ball_cutter(g)
            p["TaperAngle"] = _deg(2.0 * half)
            p["TaperDiameter"] = _mm(top)
            p["Diameter"] = _mm(ball)
    if tool.tool_type in ("ballend", "taperedball"):
        # l'esquisse FreeCAD de la boule exige une partie coupante plus haute que le rayon de la boule (boule Ø6,
        # 3 mm de coupe : esquisse invalide, document bloqué, parcours vide à l'export). Forme affichée seulement :
        # les calculs de Fraiz gardent la longueur de coupe de la bibliothèque.
        r = (g.corner_radius or g.diameter / 2.0) if tool.tool_type == "taperedball" else g.diameter / 2.0
        p["CuttingEdgeHeight"] = _mm(max(g.flute_length, min(1.05 * r + 0.01, g.overall_length)))
    return shape, p, warnings


def _mm(v):
    return "%.4f mm" % float(v)


def _deg(v):
    return "%.2f °" % float(v)


@contextlib.contextmanager
def plain_toolbit_factory():
    """FreeCAD 1.0 avec interface : la fabrique de ToolBit de l'interface ouvre et valide sa propre transaction
    (« Create ToolBit ») au milieu de celle de l'action CAM2027 (ajout d'opération, Brut et montage, qui crée un
    outil par défaut) : un Ctrl+Z n'en annulait qu'une partie et le brut restait. Fabrique de base pendant le
    bloc, puis le même fournisseur de vue que l'interface sur les ToolBit créés. Sans effet en 1.1."""
    if tool_api() == "assets":
        yield
        return
    import Path.Tool.Bit as PathToolBit

    if FreeCAD.GuiUp:
        import Path.Tool.Gui.Bit  # noqa: F401  (installe sa fabrique : au premier job, elle arrivait pendant le bloc)
    gui_factory = PathToolBit.Factory
    if type(gui_factory) is PathToolBit.ToolBitFactory:  # pas d'interface
        yield
        return
    created = []

    class Factory(PathToolBit.ToolBitFactory):
        def Create(self, name="ToolBit", shapeFile=None, path=None):
            tool = PathToolBit.ToolBitFactory.Create(self, name, shapeFile, path)
            created.append((tool, name))
            return tool

    PathToolBit.Factory = Factory()
    try:
        yield
    finally:
        PathToolBit.Factory = gui_factory
        import Path.Base.Gui.IconViewProvider as PathIconViewProvider

        for tool, name in created:
            try:
                if tool.ViewObject is not None:
                    PathIconViewProvider.Attach(tool.ViewObject, name)
            except Exception:
                pass  # supprimé entre-temps (outil par défaut du job)


def _quantity_value(v):
    try:
        return float(FreeCAD.Units.Quantity(v).Value)
    except Exception:
        return v


def _same_toolbit(bit, shape, params, attributes, label):
    """``bit`` (ToolBit FreeCAD 1.1) a ce nom, cette forme, ces cotes et ces attributs ?"""
    from ..project.docobjects import prop

    proxy = getattr(bit, "Proxy", None)
    if proxy is None or not type(proxy).__module__.startswith("Path.Tool") or bit.Label != label:
        return False
    if prop(bit, "BitBody") is None or prop(bit, "ShapeID") != shape.rsplit(".", 1)[0]:
        return False
    for key, value in params.items():
        have = prop(bit, key)
        if have is None:
            return False
        # cote en chaîne sur certaines formes (« FlatRadius » de la fraise à surfacer : '12.0000 mm') : float()
        # la refusait et le deuxième ajout d'opération avec cet outil échouait (surfaçage de la face B)
        a, b = _quantity_value(getattr(have, "Value", have)), _quantity_value(value)
        if not isinstance(a, float) or not isinstance(b, float):
            if str(a) != str(b):
                return False
        elif abs(a - b) > 1e-9:
            return False
    return all(prop(bit, key) == value for key, value in attributes.items())


def find_toolbit(doc, tool, label=None):
    """[N4] ToolBit du projet déjà créé pour cet outil (même nom affiché, même forme, mêmes cotes et attributs),
    ou None. Plusieurs contrôleurs d'outil peuvent partager un ToolBit (FreeCAD ne le retire qu'avec son dernier
    contrôleur)."""
    if tool_api() != "assets":
        return None
    shape, params, _warnings = shape_parameters(tool)
    attributes = {"Flutes": int(tool.flute_count), "Material": _freecad_material(tool.material),
                  "SpindleDirection": "Forward" if tool.rotation == "cw" else "Reverse"}
    label = label or tool.name
    for obj in doc.Objects:
        if obj.TypeId == "Part::FeaturePython" and obj.Label == label and _same_toolbit(obj, shape, params, attributes,
                                                                                     label):
            return obj
    return None


def create_toolbit(doc, tool, label=None, share=True):
    """ToolBit FreeCAD de ``tool`` dans ``doc`` ; retourne (objet, avertissements). ``share`` : [N4] le ToolBit
    déjà créé pour le même outil est réutilisé (FreeCAD 1.1) : chaque ToolBit copie dans le projet le corps de sa
    forme (corps, esquisses, origine, une douzaine d'objets et leurs fournisseurs de vue) et en garde la mémoire
    après sa suppression (0,4 Mo par opération ajoutée puis supprimée, mesuré par ``n4-memory-bisect``)."""
    shape, params, warnings = shape_parameters(tool)
    if share:
        existing = find_toolbit(doc, tool, label)
        if existing is not None:
            return existing, warnings
    attrs = {
        "version": 2,
        "name": label or tool.name,
        "shape": shape,
        "parameter": params,
        "attribute": {
            "Flutes": int(tool.flute_count),
            "Material": _freecad_material(tool.material),
            "SpindleDirection": "Forward" if tool.rotation == "cw" else "Reverse",
        },
    }
    previous = FreeCAD.ActiveDocument
    FreeCAD.setActiveDocument(doc.Name)
    try:
        if tool_api() == "assets":
            from Path.Tool.toolbit import ToolBit

            attrs = dict(attrs)
            attrs["attribute"] = dict(attrs["attribute"])
            bit = ToolBit.from_dict(attrs)
            obj = bit.attach_to_doc(doc=doc, label=attrs["name"])
        else:
            import Path.Tool.Bit as PathToolBit

            with plain_toolbit_factory():
                obj = PathToolBit.Factory.CreateFromAttrs(attrs, name=_safe_name(attrs["name"]))
    finally:
        if previous is not None and previous.Name != doc.Name:
            try:
                FreeCAD.setActiveDocument(previous.Name)
            except Exception:
                pass
    if obj.ViewObject:
        obj.ViewObject.Visibility = False
        hide_bit_body(obj)
    return obj, warnings


def hide_bit_body(bit):
    """Masque le corps de la forme d'outil (``BitBody``) et ce qu'il contient : seul le corps était masqué, sa
    fonction « Revolution » (fraise de 50 mm de haut) restait affichée à l'origine, au milieu de la pièce."""
    body = getattr(bit, "BitBody", None)
    if body is None:
        return
    for o in [body] + list(body.OutListRecursive):
        vo = getattr(o, "ViewObject", None)
        if vo is not None and vo.Visibility:
            vo.Visibility = False


def remove_toolbit(doc, bit):
    """Retire le ToolBit ``bit`` et le corps de sa forme d'outil (``BitBody`` : corps, esquisses, fonctions,
    origine, copiés dans le projet à sa création). ``doc.removeObject`` du seul ToolBit laissait ce corps orphelin
    (FreeCAD ne le retire que dans ``onDelete``, appelé par la suppression de l'interface) : une douzaine d'objets
    et leurs fournisseurs de vue de plus par opération supprimée, jusqu'à la fermeture, et enregistrés. Gardé tant
    qu'un autre contrôleur d'outil l'utilise."""
    if any(getattr(o, "Tool", None) == bit for o in bit.InList):  # [N4] partagé : un autre contrôleur s'en sert
        return
    body = getattr(bit, "BitBody", None)
    if body is not None and doc.getObject(body.Name) is not None:
        bit.BitBody = None
        body.removeObjectsFromDocument()
        doc.removeObject(body.Name)
    doc.removeObject(bit.Name)


def _freecad_material(material):
    m = (material or "").lower()
    if "hss" in m:
        return "HSS"
    if "carb" in m:
        return "Carbide"
    return "Carbide"


def _safe_name(name):
    out = "".join(ch if ch.isalnum() else "_" for ch in name)
    return out or "ToolBit"


def create_tool_controller(doc, assembly, tool, resolved_preset, toolbit=None, label=None):
    """Crée un ToolController FreeCAD à partir de l'assemblage et du préréglage résolu.

    Les valeurs copiées dans le contrôleur sont celles « utilisées dans
    l'opération » ; elles ne suivent plus le préréglage ensuite.
    """
    import Path.Tool.Controller as PathToolController

    warnings = []
    if toolbit is None:
        toolbit, warnings = create_toolbit(doc, tool)
    previous = FreeCAD.ActiveDocument
    FreeCAD.setActiveDocument(doc.Name)
    try:
        tc = PathToolController.Create(
            label or ("TC: %s" % assembly.name),
            tool=toolbit,
            toolNumber=assembly.output.tool_number,
            assignViewProvider=bool(FreeCAD.GuiUp),
        )
    finally:
        if previous is not None and previous.Name != doc.Name:
            try:
                FreeCAD.setActiveDocument(previous.Name)
            except Exception:
                pass
    tc.HorizFeed = "%.3f mm/min" % resolved_preset["feed_mm_min"]
    tc.VertFeed = "%.3f mm/min" % resolved_preset["plunge_feed_mm_min"]
    tc.SpindleSpeed = float(resolved_preset["spindle_rpm"])
    tc.SpindleDir = "Forward" if tool.rotation == "cw" else "Reverse"
    tc.HorizRapid = "0 mm/min"
    tc.VertRapid = "0 mm/min"
    return tc, warnings


def apply_preset_to_controller(tc, tool, resolved_preset):
    """Recopie les valeurs d'un préréglage résolu dans un ToolController existant (changement de préréglage)."""
    tc.HorizFeed = "%.3f mm/min" % resolved_preset["feed_mm_min"]
    tc.VertFeed = "%.3f mm/min" % resolved_preset["plunge_feed_mm_min"]
    tc.SpindleSpeed = float(resolved_preset["spindle_rpm"])
    tc.SpindleDir = "Forward" if tool.rotation == "cw" else "Reverse"
    return tc


def tool_controller_values(tc):
    """Valeurs effectivement portées par un ToolController (pour la fiche et les tests). [N4] Lues à chaque
    rafraîchissement du navigateur : ``prop`` (lecture sans fuite de FreeCAD 1.1.4)."""
    from ..project.docobjects import prop

    tool = prop(tc, "Tool")
    diameter = prop(tool, "Diameter") if tool is not None else None
    return {
        "tool_number": int(prop(tc, "ToolNumber")),
        "feed_mm_min": float(prop(tc, "HorizFeed").getValueAs("mm/min")),
        "plunge_feed_mm_min": float(prop(tc, "VertFeed").getValueAs("mm/min")),
        "spindle_rpm": float(prop(tc, "SpindleSpeed")),
        "spindle_dir": str(prop(tc, "SpindleDir")),
        "diameter_mm": float(diameter.getValueAs("mm")) if diameter is not None else None,
    }
