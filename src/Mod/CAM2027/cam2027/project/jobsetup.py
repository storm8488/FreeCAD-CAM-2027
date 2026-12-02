# SPDX-License-Identifier: LGPL-2.1-or-later
"""Réglage du travail (« Dimensions du brut ») : type de projet, taille du brut, zéro Z, origine XY, résolution
du contrôle matière, couleur du brut.

Ordre de travail : le brut d'abord (job créé **sans modèle**, brut boîte de dimensions données), la pièce
importée ensuite est placée dans le brut et devient le modèle du job. Les valeurs sont gardées en mm dans la
propriété JSON ``JobSetup`` de l'objet projet ; un projet d'avant (0.1.6) n'en a pas : le réglage est relu sur
le brut du job (:func:`from_job`), sans rien écrire.

Repère : l'origine du programme est l'origine du document. Le brut est posé autour d'elle selon le point
choisi (9 positions, plus un décalage) et le zéro Z (dessus du brut ou lit de la machine)."""

import json
import math

import FreeCAD

from ..i18n import UserError, tr

SETUP_PROP = "JobSetup"
PROJECT_TYPES = ("single", "double", "rotary")
Z_ZERO = ("top", "bed")
#: origine XY : fraction de la longueur (X) et de la largeur (Y) du brut ; « front » = Y mini (côté opérateur)
DATUMS = {
    "back_left": (0.0, 1.0), "back_center": (0.5, 1.0), "back_right": (1.0, 1.0),
    "middle_left": (0.0, 0.5), "center": (0.5, 0.5), "middle_right": (1.0, 0.5),
    "front_left": (0.0, 0.0), "front_center": (0.5, 0.0), "front_right": (1.0, 0.0),
}
#: grille 3 x 3 de la page, rangée du haut = arrière (vue de dessus)
DATUM_GRID = (("back_left", "back_center", "back_right"),
              ("middle_left", "center", "middle_right"),
              ("front_left", "front_center", "front_right"))
#: résolution de la carte de hauteur du contrôle matière (pas de la grille, mm)
RESOLUTIONS = (("standard", 0.5), ("fine", 0.25), ("very_fine", 0.1))
INCH = 25.4
#: formes de brut posées autour de l'origine (les autres suivent la pièce : marges, panneau, barre ajustée)
POSITIONED_KINDS = ("box", "cylinder", "cylinder_x")
DEFAULT_COLOR = "#c8a46e"  # bois clair
EPS = 1e-6


def defaults():
    return {"project_type": "single", "kind": "box", "length": 300.0, "width": 200.0, "height": 20.0,
            "radius": 25.0, "units": "mm", "z_zero": "top", "datum": "front_left", "use_offset": False,
            "offset": [0.0, 0.0], "z_shift": 0.0, "resolution": "standard", "color": DEFAULT_COLOR,
            "fixture": "G54"}


def normalized(setup):
    """Réglage complet (clés manquantes prises dans :func:`defaults`, valeurs contrôlées)."""
    out = defaults()
    out.update({k: v for k, v in (setup or {}).items() if v is not None})
    if out["project_type"] not in PROJECT_TYPES:
        raise UserError("unknown project type: {kind}", kind=repr(out["project_type"]))
    if out["z_zero"] not in Z_ZERO:
        raise UserError("unknown Z zero: {kind}", kind=repr(out["z_zero"]))
    if out["datum"] not in DATUMS:
        raise UserError("unknown XY origin: {kind}", kind=repr(out["datum"]))
    if out["resolution"] not in dict(RESOLUTIONS):
        raise UserError("unknown resolution: {kind}", kind=repr(out["resolution"]))
    if out["units"] not in ("mm", "in"):
        raise UserError("unknown unit: {kind}", kind=repr(out["units"]))
    for key in ("length", "width", "height", "radius"):
        out[key] = float(out[key])
    out["offset"] = [float(v) for v in out["offset"]][:2]
    return out


def resolution_mm(key):
    return dict(RESOLUTIONS)[key]


def points(length, width, resolution):
    """Nombre de points de la carte de hauteur (colonnes de ``resolution`` mm sur ``length`` x ``width``)."""
    if length <= 0 or width <= 0:
        return 0
    return int(math.ceil(length / resolution)) * int(math.ceil(width / resolution))


def _offset(setup):
    return setup["offset"] if setup.get("use_offset") else [0.0, 0.0]


def datum_point(setup, length, width):
    """Position de l'origine dans le repère du brut (coin avant gauche = 0, 0)."""
    fx, fy = DATUMS[setup["datum"]]
    ox, oy = _offset(setup)
    return fx * length + ox, fy * width + oy


def box_origin(setup, length, width, height):
    """Coin mini (x, y, z) d'un brut ``length`` x ``width`` x ``height`` posé autour de l'origine."""
    dx, dy = datum_point(setup, length, width)
    z = (-height if setup["z_zero"] == "top" else 0.0) + float(setup.get("z_shift", 0.0))
    return [-dx, -dy, z]


def stock_spec(setup, axis_center=None):
    """Brut de ``stock.set_stock`` pour une forme posée autour de l'origine (``box``, ``cylinder``,
    ``cylinder_x`` à longueur donnée ; ``axis_center`` : centre (Y, Z) de l'axe A du profil machine)."""
    s = normalized(setup)
    kind = s["kind"]
    if kind == "box":
        return {"kind": "box", "length": s["length"], "width": s["width"], "height": s["height"],
                "origin": box_origin(s, s["length"], s["width"], s["height"])}
    if kind == "cylinder":
        d = 2.0 * s["radius"]
        x, y, z = box_origin(s, d, d, s["height"])
        return {"kind": "cylinder", "radius": s["radius"], "height": s["height"],
                "origin": [x + s["radius"], y + s["radius"], z]}
    if kind == "cylinder_x":
        if axis_center is None:
            raise UserError("Fill in the A axis centre in the machine profile first.")
        fx = DATUMS[s["datum"]][0]
        return {"kind": "cylinder_x", "radius": s["radius"], "length": s["length"],
                "x_start": -(fx * s["length"] + _offset(s)[0]), "center": tuple(float(c) for c in axis_center)}
    raise UserError("unknown stock type: {kind}", kind=repr(kind))


# -- lecture / écriture ---------------------------------------------------------------------------------------


def read(proj, models=True):
    """Réglage enregistré, ou relu sur le brut du job (projet d'avant), ou None (pas encore de job). ``models``
    faux : sans la marge de la barre en X (``from_job``), sans lire les modèles."""
    raw = getattr(proj.info, SETUP_PROP, "") if SETUP_PROP in proj.info.PropertiesList else ""
    if raw:
        try:
            return normalized(json.loads(raw))
        except (ValueError, UserError):
            pass
    if proj.has_job:
        return from_job(proj.job, models)
    return None


def is_rotary(proj):
    """Vrai si le type de projet choisi dans PRÉPARER est « Rotatif (axe A) » (C025, C064, C066) : une machine à axe
    A ne rend pas rotatif un projet simple face ou recto-verso.

    Appelé à chaque rendu de main d'un calcul (``IsActive`` des commandes 4 axes) : le type ne dépend que du brut,
    les modèles ne sont pas lus (boîte englobante de la figurine, 578 258 triangles : 0,5 s par appel, C137)."""
    setup = read(proj, models=False) if proj.has_job else None
    return bool(setup and setup.get("project_type") == "rotary")


def write(proj, setup):
    s = normalized(setup)
    if SETUP_PROP not in proj.info.PropertiesList:
        proj.info.addProperty("App::PropertyString", SETUP_PROP, "CAM2027", "Job setup: stock, origin, resolution (JSON)")
        proj.info.setEditorMode(SETUP_PROP, 1)
    setattr(proj.info, SETUP_PROP, json.dumps(s, sort_keys=True))
    return s


def set_round_diameter(proj, diameter):
    """Brut rond du job porté au diamètre ``diameter`` (mm), même axe, même longueur ; réglage enregistré suivi
    (la page « Brut et montage » le relit) [N6 K3, C106]."""
    proj.job.Stock.Radius = diameter / 2.0
    proj.doc.recompute()
    setup = read(proj)
    if setup:
        write(proj, dict(setup, radius=diameter / 2.0))


def stock_fix_diameter(exc):
    """Diamètre de brut rond proposé par le refus « pièce plus grosse que le brut rond » du contrôle 4 axes, ou
    None pour une autre erreur [N6 K3, C106]."""
    from .rotary import PART_OUT_OF_STOCK

    if getattr(exc, "template", None) == PART_OUT_OF_STOCK:
        return exc.params["d"]
    return None


def project_resolution(proj):
    """Pas du contrôle matière choisi pour le projet (mm), None s'il n'a pas été réglé (défaut du module sim)."""
    if SETUP_PROP not in proj.info.PropertiesList or not proj.info.JobSetup:
        return None
    try:
        return resolution_mm(normalized(json.loads(proj.info.JobSetup))["resolution"])
    except (ValueError, UserError):
        return None


def from_job(job, models=True):
    """Réglage équivalent au brut d'un job existant (rien n'est modifié) : rouvert puis validé sans changement, il
    redonne le même brut. ``models`` faux : marge de la barre en X non lue (boîtes englobantes des modèles)."""
    import Path.Main.Stock as PathStock

    s = defaults()
    stock = getattr(job, "Stock", None)
    s["fixture"] = (list(job.Fixtures) or ["G54"])[0]
    color = _stock_color(stock)
    if color:
        s["color"] = color
    proxy = getattr(stock, "Proxy", None)
    if isinstance(proxy, PathStock.StockFromBase):
        s.update(kind="box_margins", xy=float(stock.ExtXneg.Value), z_top=float(stock.ExtZpos.Value),
                 z_bottom=float(stock.ExtZneg.Value))
        return s
    if isinstance(proxy, PathStock.StockCreateBox):
        s.update(kind="box", length=float(stock.Length.Value), width=float(stock.Width.Value),
                 height=float(stock.Height.Value))
        _match_origin(s, stock.Placement.Base, s["length"], s["width"], s["height"])
        return s
    if isinstance(proxy, PathStock.StockCreateCylinder):
        r, h = float(stock.Radius.Value), float(stock.Height.Value)
        base = stock.Placement.Base
        if abs(stock.Placement.Rotation.Angle) > EPS:  # cylindre couché sur X : barre du 4e axe
            s.update(project_type="rotary", kind="cylinder_x", radius=r, length=h, axis_center=[base.y, base.z])
            s["use_offset"] = abs(base.x) > EPS
            s["offset"] = [-base.x, 0.0]
            boxes = [m.Shape.BoundBox for m in job.Model.Group if getattr(m, "Shape", None) is not None
                     and not m.Shape.isNull()] if models else []
            if boxes:  # barre ajustée à la pièce : marge de chaque côté en X
                s["xy"] = max(0.0, min(b.XMin for b in boxes) - base.x)
            return s
        s.update(kind="cylinder", radius=r, height=h)
        _match_origin(s, FreeCAD.Vector(base.x - r, base.y - r, base.z), 2 * r, 2 * r, h)
        return s
    s["kind"] = "box_margins"  # brut inconnu (modèle de brut FreeCAD) : marges nulles
    s.update(xy=0.0, z_top=0.0, z_bottom=0.0)
    return s


def _match_origin(s, corner, length, width, height):
    """Point d'origine et zéro Z qui redonnent ``corner`` ; sinon coin avant gauche + décalage (exact)."""
    for z_zero in Z_ZERO:
        for datum in DATUMS:
            trial = dict(s, datum=datum, z_zero=z_zero, use_offset=False, z_shift=0.0)
            x, y, z = box_origin(trial, length, width, height)
            if abs(x - corner.x) < 1e-4 and abs(y - corner.y) < 1e-4 and abs(z - corner.z) < 1e-4:
                s.update(datum=datum, z_zero=z_zero, use_offset=False, z_shift=0.0)
                return
    z_zero = "top" if abs(corner.z + height) < abs(corner.z) else "bed"
    s.update(datum="front_left", use_offset=True, offset=[-corner.x, -corner.y], z_zero=z_zero,
             z_shift=corner.z - (-height if z_zero == "top" else 0.0))


def _stock_color(stock):
    vo = getattr(stock, "ViewObject", None) if FreeCAD.GuiUp else None
    if vo is None or not hasattr(vo, "ShapeColor"):
        return None
    r, g, b = vo.ShapeColor[:3]
    return "#%02x%02x%02x" % tuple(int(round(c * 255)) for c in (r, g, b))


STOCK_EDGE_COLOR = (0.8, 0.8, 0.8)  # arêtes du brut : gris clair, fines, discrètes (décision C111)
STOCK_EDGE_WIDTH = 1.0
STOCK_TRANSPARENCY = 80


def style_stock_view(vo, color=None):
    """Style d'affichage du brut sur son ViewObject ``vo`` : face de la couleur choisie (``#rrggbb``, facultative),
    arêtes fines, gris clair, brut semi-transparent. Même style pour un pavé et un brut rond."""
    if color:
        c = color.lstrip("#")
        vo.ShapeColor = tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    vo.LineColor = STOCK_EDGE_COLOR
    vo.LineWidth = STOCK_EDGE_WIDTH
    vo.Transparency = STOCK_TRANSPARENCY


def apply_color(job, color):
    """Couleur d'affichage du brut (``#rrggbb``) ; arêtes discrètes (``style_stock_view``)."""
    vo = getattr(job.Stock, "ViewObject", None) if FreeCAD.GuiUp else None
    if vo is None:
        return
    style_stock_view(vo, color)


# -- job sans modèle, pièce ajoutée ensuite -------------------------------------------------------------------


def create_job(proj, setup, axis_center=None):
    """Job sans pièce, brut posé autour de l'origine ; retourne le job. ``setup`` est enregistré."""
    s = normalized(setup)
    if s["kind"] not in POSITIONED_KINDS:
        raise UserError("Import a part (STEP, STL, OBJ) or a drawing (SVG, DXF) first.")
    spec = stock_spec(s, axis_center)
    job = proj.create_job([], stock=spec, fixtures=[s["fixture"]])
    write(proj, s)
    apply_color(job, s["color"])
    return job


def _spec_bounds(spec):
    """Boîte (xmin, ymin, zmin, xmax, ymax, zmax) d'un brut posé ``box`` ou ``cylinder`` (d'axe Z), sans le créer."""
    x, y, z = (float(v) for v in spec["origin"])
    if spec["kind"] == "box":
        return x, y, z, x + float(spec["length"]), y + float(spec["width"]), z + float(spec["height"])
    r = float(spec["radius"])
    return x - r, y - r, z, x + r, y + r, z + float(spec["height"])


def apply_stock(proj, spec):
    """« Brut et montage » appliqué à un job qui existe : brut remplacé par ``spec``. Brut posé autour de l'origine
    (boîte ou cylindre donnés) et pièce déjà dans le job : la pièce suit le brut, même place relative (centre en XY,
    dessus en Z). Avant, elle restait au centre de l'ancien brut, à côté du nouveau (C126). Retourne le brut."""
    move = None
    parts = list(proj.job.Model.Group)
    if spec.get("kind") in ("box", "cylinder") and spec.get("origin") and parts and proj.has_stock():
        old = proj.stock_bounds()
        x0, y0, z0, x1, y1, z1 = _spec_bounds(spec)
        move = FreeCAD.Vector((x0 + x1 - old["xmin"] - old["xmax"]) / 2.0, (y0 + y1 - old["ymin"] - old["ymax"]) / 2.0,
                              z1 - old["zmax"])
    if move is not None and move.Length > EPS:  # avant le brut : un recto-verso refait la face B avec la pièce posée
        from .modelplace import _moved_objects

        shift = FreeCAD.Placement(move, FreeCAD.Rotation())
        done = set()
        for clone in parts:
            for o in _moved_objects(clone) + list(getattr(clone, "Objects", None) or []):
                if o.Name not in done and hasattr(o, "Placement"):
                    done.add(o.Name)
                    o.Placement = shift.multiply(o.Placement)
        proj.doc.recompute()
    return proj.set_stock(spec)


def stock_is_positioned(proj):
    """Le brut du job a été posé par « Dimensions du brut » (et ne suit pas la pièce)."""
    s = read(proj) if proj.has_job else None
    return bool(s) and s["kind"] in POSITIONED_KINDS and SETUP_PROP in proj.info.PropertiesList and bool(proj.info.JobSetup)


def place_in_stock(proj, objects):
    """Déplace ``objects`` (ensemble) : centrés en XY dans le brut, dessus au dessus du brut (barre du 4e axe :
    centrés sur l'axe). Placement simple en attendant la page d'import ; retourne le déplacement."""
    shapes = [o for o in objects if getattr(o, "Shape", None) is not None and not o.Shape.isNull()]
    if not shapes:
        return FreeCAD.Vector()
    bb = FreeCAD.BoundBox()
    for o in shapes:
        bb.add(o.Shape.BoundBox)
    sb = proj.stock_bounds()
    cx, cy = (sb["xmin"] + sb["xmax"]) / 2.0, (sb["ymin"] + sb["ymax"]) / 2.0
    s = read(proj) or {}
    if s.get("kind") == "cylinder_x":
        cz = (sb["zmin"] + sb["zmax"]) / 2.0
        move = FreeCAD.Vector(cx - bb.Center.x, cy - bb.Center.y, cz - bb.Center.z)
    else:
        move = FreeCAD.Vector(cx - bb.Center.x, cy - bb.Center.y, sb["zmax"] - bb.ZMax)
    if move.Length < EPS:
        return move
    for o in objects:
        if hasattr(o, "Placement"):
            p = o.Placement
            o.Placement = FreeCAD.Placement(p.Base + move, p.Rotation)
    proj.doc.recompute()
    return move


def add_models(proj, models):
    """Ajoute ``models`` au modèle du job (clones de l'atelier CAM) ; retourne les clones."""
    import Path.Main.Job as PathJob

    job = proj.job
    clones = [PathJob.createModelResourceClone(job, m) for m in models]
    job.Model.addObjects(clones)
    proj.light_surface_clones()  # [C1] forme du clone d'une surface de maillage non enregistrée
    proj.doc.recompute()
    if FreeCAD.GuiUp:
        if getattr(job.Stock, "ViewObject", None) is not None:
            job.Stock.ViewObject.Transparency = 80  # la pièce se voit dans le brut (comme « Brut et montage »)
        for clone in proj.surface_models():  # surface 3D d'un gros maillage : le maillage d'origine s'affiche
            if clone in clones and clone.ViewObject is not None:
                clone.ViewObject.Visibility = False
    return clones


#: au-delà, la fusion des corps d'un assemblage est trop lente (même seuil que « Brut et montage »)
MERGE_MAX_FACES = 20000


def adopt_import(proj, res):
    """Pièce importée dans un projet dont le job n'a pas encore de modèle (brut créé d'abord) : placée dans le
    brut et ajoutée au job. Retourne les clones ajoutés ([] si rien à faire : ancien parcours inchangé)."""
    if not proj.has_job or proj.job.Model.Group or not stock_is_positioned(proj):
        return []
    from . import sheet as sheetmod

    names = {o.Name for o in res.objects}
    names |= {n + suffix for n in list(names) for suffix in ("_solid", "_surface")}
    if res.kind == "vector":
        vectors = [o for o in sheetmod.vector_objects(proj.doc) if o.Name in names]
        if not vectors:
            return []
        place_in_stock(proj, vectors)
        faces = sheetmod.make_faces(proj.doc, vectors)
        proj.doc.recompute()
        return add_models(proj, vectors + faces)
    models = [o for o in proj.model_candidates() if o.Name in names]
    if not models:
        return []
    for m in models:
        if m.TypeId.startswith("Mesh::"):
            raise UserError("{name}: mesh not converted to a solid ({n} triangles), it cannot be the part of a job: import it again (closed meshes are converted, large or open ones become a 3D surface)",
                            name=m.Label, n=m.Mesh.CountFacets)
    models = merge_parts(proj, models)
    place_in_stock(proj, models)
    return add_models(proj, models)


def place_drawing(proj, res):
    """Astra C097 : dessin 2D importé dans un projet qui a déjà sa pièce (plateau puis SVG) : il restait où le
    fichier le mettait, à l'écart du brut. Hors du dessus du brut, il est posé au centre de ce dessus. Retourne les
    lignes du message (``[]`` : déjà dans le brut, rien bougé) ; ``None`` sans pièce dans le job (indication du
    panneau sous le dessin, inchangée). Brut rond : à l'appelant de ne pas appeler (dessin déroulé)."""
    if res.kind != "vector" or not proj.has_job or not list(proj.job.Model.Group):
        return None
    from . import sheet as sheetmod

    names = {o.Name for o in res.objects}
    vectors = [o for o in sheetmod.vector_objects(proj.doc) if o.Name in names]
    if not vectors:
        return None
    sb = proj.stock_bounds()
    bb = FreeCAD.BoundBox()
    for o in vectors:
        bb.add(o.Shape.BoundBox)
    inside = (bb.XMin >= sb["xmin"] - EPS and bb.XMax <= sb["xmax"] + EPS and bb.YMin >= sb["ymin"] - EPS
              and bb.YMax <= sb["ymax"] + EPS and sb["zmin"] - EPS <= bb.ZMax <= sb["zmax"] + EPS)
    if inside:
        return []
    faces = [f for f in (proj.doc.getObject(o.Name + sheetmod.FACE_SUFFIX) for o in vectors) if f is not None]
    place_in_stock(proj, vectors + faces)
    lines = [tr("2D drawing placed on the top of the stock, centered (it was outside the stock): move it if needed.")]
    sx, sy = sb["xmax"] - sb["xmin"], sb["ymax"] - sb["ymin"]
    if bb.XLength > sx + EPS or bb.YLength > sy + EPS:
        lines.append(tr("The drawing ({w} x {h} mm) is larger than the stock ({sw} x {sh} mm): scale it or enlarge the stock.",
                        w="%.4g" % bb.XLength, h="%.4g" % bb.YLength, sw="%.4g" % sx, sh="%.4g" % sy))
    return lines


def merge_parts(proj, models):
    """Corps d'un même import (assemblage empilé) : sans doublon et fusionnés en une pièce quand ce sont tous des
    solides et que la fusion reste rapide ; sinon ``models`` inchangés."""
    parts = [m for m in models if m.TypeId.startswith("Part::")]
    if len(parts) > 1 and len(parts) == len(models):
        parts = proj.unique_bodies(parts)
        if sum(len(o.Shape.Faces) for o in parts) <= MERGE_MAX_FACES:
            merged = proj.merge_models(parts, proj.doc.Label) if len(parts) > 1 else parts[0]
            return [merged] if merged is not None else parts
        return parts
    return models
