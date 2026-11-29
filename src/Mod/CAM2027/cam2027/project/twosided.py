# SPDX-License-Identifier: LGPL-2.1-or-later
"""Usinage recto-verso (face A, puis la pièce retournée en face B), comme le « Double Sided » d'Aspire.

Principe :

- la face B est un **second job FreeCAD** du même document : sa pièce est une copie de la pièce de la face A
  tournée de 180° autour d'une droite parallèle à X (ou à Y) passant par le centre du brut. Le brut, boîte
  symétrique par rapport à cette droite, occupe donc la même place sur les deux faces : le repère G54 est le
  même (même coin du brut) ;
- le lien ``Job`` du projet désigne la face courante : bascule A / B = changement de ce lien. Tout ce qui
  travaille sur « le job du projet » (ajout et édition d'opérations, recalcul, aperçu, export) s'applique
  donc à la face affichée ;
- repérage : « même coin » (le brut est remis contre les mêmes butées, dimensions exactes) ou **goujons** :
  deux trous percés depuis la face A, à travers le brut et dans le martyr, **sur l'axe de retournement**
  (un point de l'axe reste à sa place quand la pièce tourne autour de lui) : la pièce retournée se repose
  sur les mêmes goujons ;
- contrôle matière enchaîné : la carte de hauteur de la face A, retournée, sert de brut à la face B
  (colonne de matière ``[zmin, hA]`` → ``[zmin + zmax − hA, zmax]`` après retournement).

La copie retournée est figée (comme les copies indexées du 4e axe) : ``resync`` la refait si la pièce change.
"""

import json

import FreeCAD

from ..i18n import Msg, UserError

PROPERTY = "TwoSided"
AXES = ("X", "Y")
FLIP_SUFFIX = "_FlipB"
REG_PREFIX = "CAM2027Registration"
REG_KIND = "registration"
REG_LABEL = "Registration holes (dowels)"


# -- état ------------------------------------------------------------------------------------------------


def config(project):
    raw = getattr(project.info, PROPERTY, "")
    return json.loads(raw) if raw else None


def _save(project, cfg):
    if PROPERTY not in project.info.PropertiesList:
        project.info.addProperty("App::PropertyString", PROPERTY, "CAM2027", "Two-sided machining (JSON)")
        project.info.setEditorMode(PROPERTY, 1)
    setattr(project.info, PROPERTY, json.dumps(cfg))


def is_two_sided(project):
    return config(project) is not None


def jobs(project):
    """``{"A": job, "B": job}`` (vide hors recto-verso)."""
    cfg = config(project)
    if not cfg:
        return {}
    return {side: project.doc.getObject(cfg[side]) for side in ("A", "B")}


def current_side(project):
    cfg = config(project)
    if not cfg:
        return None
    return "B" if project.info.Job is not None and project.info.Job.Name == cfg["B"] else "A"


def all_operations(project):
    """Opérations des deux faces (A puis B) ; celles du job courant hors recto-verso."""
    if not is_two_sided(project):
        return project.operations()
    return [o for side in ("A", "B") for o in jobs(project)[side].Operations.Group]


# -- géométrie -------------------------------------------------------------------------------------------


def flip_matrix(axis, center):
    """Rotation de 180° autour de la droite parallèle à ``axis`` passant par ``center`` = (cx, cy, cz)."""
    cx, cy, cz = center
    if axis == "X":  # (x, y, z) -> (x, 2cy - y, 2cz - z)
        return FreeCAD.Matrix(1, 0, 0, 0, 0, -1, 0, 2 * cy, 0, 0, -1, 2 * cz, 0, 0, 0, 1)
    if axis == "Y":  # (x, y, z) -> (2cx - x, y, 2cz - z)
        return FreeCAD.Matrix(-1, 0, 0, 2 * cx, 0, 1, 0, 0, 0, 0, -1, 2 * cz, 0, 0, 0, 1)
    raise ValueError("flip axis must be X or Y")


def flip_point(axis, center, p):
    x, y, z = p
    cx, cy, cz = center
    return (x, 2 * cy - y, 2 * cz - z) if axis == "X" else (2 * cx - x, y, 2 * cz - z)


def flip_grid(axis, array):
    """Colonnes de la carte de hauteur après retournement (grille de la face B : ``mirror_grid``)."""
    return array[:, ::-1].copy() if axis == "X" else array[::-1, :].copy()


def mirror_grid(zmap, axis, center, zmap_a):
    """Grille de ``zmap`` (face B, mêmes cotes que ``zmap_a``) posée en miroir exact de celle de la face A autour
    du centre du retournement : la colonne j de la face A tombe sur la colonne ny-1-j (``flip_grid``) même quand la
    largeur du brut n'est pas un multiple de la résolution (la grille déborde alors d'une fraction de cellule
    de l'autre côté du brut)."""
    from . import sim

    np = sim._np()
    zmap.x0, zmap.y0 = mirror_origin(axis, center, zmap_a)
    zmap.xs = zmap.x0 + (np.arange(zmap.nx) + 0.5) * zmap.res
    zmap.ys = zmap.y0 + (np.arange(zmap.ny) + 0.5) * zmap.res
    return zmap


def mirror_origin(axis, center, zmap_a):
    """Coin (x0, y0) de la grille de la face B, miroir de celle de ``zmap_a`` (voir ``mirror_grid``)."""
    if axis == "X":
        return zmap_a.x0, 2.0 * center[1] - zmap_a.y0 - zmap_a.ny * zmap_a.res
    return 2.0 * center[0] - zmap_a.x0 - zmap_a.nx * zmap_a.res, zmap_a.y0


def _flipped_copy(doc, source, axis, center):
    """Copie retournée (masquée) de ``source``. Surface 3D d'un gros maillage : la copie est aussi une surface
    (mêmes limites qu'en face A : finitions 3D seulement) et le maillage d'origine retourné est créé pour
    l'affichage de la face B (``_mesh_flip``)."""
    from . import importers

    name = source.Name + FLIP_SUFFIX
    copy = doc.getObject(name)
    if copy is None:
        copy = doc.addObject("Part::Feature", name)
    # masquée avant de recevoir la forme : sinon triangulée pour la vue (28 s pour 215 000 faces)
    if FreeCAD.GuiUp and copy.ViewObject is not None:
        copy.ViewObject.Visibility = False
    copy.Label = "%s (side B)" % source.Label
    # rotation sans recopie de la géométrie : seul le placement change (``copy()`` : 5 s sur 215 000 faces)
    copy.Shape = source.Shape.transformed(flip_matrix(axis, center))
    if importers.is_mesh_surface(source):
        if importers.MESH_SURFACE_PROPERTY not in copy.PropertiesList:
            copy.addProperty("App::PropertyBool", importers.MESH_SURFACE_PROPERTY, "CAM2027",
                             "3D surface from a mesh: not a solid")
        setattr(copy, importers.MESH_SURFACE_PROPERTY, True)
        _mesh_flip(doc, source, axis, center)
    return copy


def _surface_mesh(doc, surface):
    """Maillage d'origine d'une surface 3D (``<maillage>_surface``), ou None."""
    name = surface.Name[:-len(FLIP_SUFFIX)] if surface.Name.endswith(FLIP_SUFFIX) else surface.Name
    return doc.getObject(name[:-len("_surface")]) if name.endswith("_surface") else None


def _mesh_flip(doc, surface, axis, center):
    """Maillage d'origine de la surface 3D ``surface`` retourné, masqué : ce qui montre la pièce en face B (le
    clone de la surface, triangulé pour la vue, figeait la bascule 27 s sur 215 000 faces)."""
    mesh = _surface_mesh(doc, surface)
    if mesh is None:
        return None
    name = mesh.Name + FLIP_SUFFIX
    flip = doc.getObject(name)
    if flip is None:
        flip = doc.addObject("Mesh::Feature", name)
    if FreeCAD.GuiUp and flip.ViewObject is not None:
        flip.ViewObject.Visibility = False
    flip.Label = "%s (side B)" % mesh.Label
    m = mesh.Mesh.copy()
    m.transform(flip_matrix(axis, center))
    flip.Mesh = m
    return flip


def _sources(job):
    from .indexing import source_of

    return [source_of(c) for c in job.Model.Group]


# -- mise en place ---------------------------------------------------------------------------------------


def enable(project, axis="X"):
    """Crée la face B (job de la pièce retournée autour de ``axis``) ; la face A reste la face courante.

    Le brut de la face A doit être une boîte : il est repris tel quel (mêmes cotes) pour la face B."""
    if axis not in AXES:
        raise UserError("flip axis must be X or Y")
    if is_two_sided(project):
        raise UserError("the project is already two-sided")
    job_a = project.job
    if getattr(job_a.Stock, "Radius", None) is not None:
        raise UserError("two-sided machining needs box stock (round stock is for the 4th axis)")
    sb = project.stock_bounds()
    center = ((sb["xmin"] + sb["xmax"]) / 2.0, (sb["ymin"] + sb["ymax"]) / 2.0, (sb["zmin"] + sb["zmax"]) / 2.0)
    flipped = [_flipped_copy(project.doc, s, axis, center) for s in _sources(job_a)]
    project.doc.recompute()
    project.info.Job = None  # create_job refuse un projet qui a déjà un job
    try:
        job_b = project.create_job(flipped, stock={"kind": "box", "length": sb["length"], "width": sb["width"],
                                                   "height": sb["height"],
                                                   "origin": [sb["xmin"], sb["ymin"], sb["zmin"]]},
                                   fixtures=list(job_a.Fixtures), post_processor=job_a.PostProcessor,
                                   post_args=job_a.PostProcessorArgs)
    finally:
        project.info.Job = job_a
    job_b.Label = "Job (side B)"
    _save(project, {"axis": axis, "center": list(center), "A": job_a.Name, "B": job_b.Name,
                    "registration": {"kind": "corner"}})
    project.doc.recompute()
    apply_display(project)
    return job_b


def set_side(project, side):
    """Rend ``side`` ("A" ou "B") courant : opérations ajoutées, recalcul, export portent sur cette face."""
    if side not in ("A", "B"):
        raise ValueError("side must be A or B")
    js = jobs(project)
    if not js:
        raise UserError("the project is not two-sided")
    project.info.Job = js[side]
    apply_display(project)
    return js[side]


# -- affichage par face ----------------------------------------------------------------------------------
#
# Ce que l'on voit (et donc ce que l'on clique) dans la vue 3D est la pièce de la face courante, jamais celle
# de l'autre face : sur la face A, les objets importés (comme un projet simple face : les clones du job restent
# masqués) ; sur la face B, les clones du job de la face B (la pièce retournée ; pour une surface 3D issue d'un
# maillage, le maillage retourné). Le brut et les opérations de
# l'autre face sont masqués. Les propriétés de vue ne sont pas dans l'annulation du document : le panneau
# Projet rappelle ``sync_display`` après Ctrl+Z, l'ouverture d'un projet ou un import.

#: opérations masquées par une bascule de face (document -> noms), réaffichées au retour sur leur face ; une
#: opération masquée par l'utilisateur (ou la base d'un habillage) le reste
_hidden_by_switch = {}


def _part_display_a(project, job_a):
    """Objets qui montrent la pièce de la face A : la source de chaque clone (pour une surface 3D issue d'un
    maillage, le maillage d'origine, la surface restant masquée)."""
    from . import importers

    out = []
    for s in _sources(job_a):
        if importers.is_mesh_surface(s) and s.Name.endswith("_surface"):
            mesh = project.doc.getObject(s.Name[:-len("_surface")])
            if mesh is not None:
                out.append(mesh)
                continue
        out.append(s)
    return out


def _part_display_b(project, job_b):
    """Objets qui montrent la pièce de la face B : les clones du job B, sauf pour une surface 3D issue d'un
    maillage, montrée par le maillage retourné (``_mesh_flip``), la surface restant masquée."""
    from . import importers
    from .indexing import source_of

    out = []
    for clone in job_b.Model.Group:
        src = source_of(clone)
        mesh = _surface_mesh(project.doc, src) if importers.is_mesh_surface(src) else None
        flip = project.doc.getObject(mesh.Name + FLIP_SUFFIX) if mesh is not None else None
        out.append(flip if flip is not None else clone)
    return out


def display_plan(project, side=None):
    """``{"part": [...], "show": [...], "hide": [...]}`` pour la face ``side`` (la face courante par défaut) :
    ``part`` = ce qui montre la pièce de la face (visible et cliquable), ``show`` = brut et opérations de la
    face, ``hide`` = tout ce qui appartient à l'autre face (pièce, copies retournées, brut, opérations) et les
    clones de la face A (doublons des objets importés)."""
    js = jobs(project)
    if not js:
        return {"part": [], "show": [], "hide": []}
    side = side or current_side(project)
    job_a, job_b = js["A"], js["B"]
    display_a = _part_display_a(project, job_a)
    flips = [o for o in project.doc.Objects if o.Name.endswith(FLIP_SUFFIX)]
    clones_a, clones_b = list(job_a.Model.Group), list(job_b.Model.Group)

    def side_objs(job):
        return ([job.Stock] if job.Stock is not None else []) + list(job.Operations.Group)

    if side == "A":
        part, show, hide = display_a, side_objs(job_a), clones_a + clones_b + flips + side_objs(job_b)
    else:
        part, show = _part_display_b(project, job_b), side_objs(job_b)
        hide = display_a + clones_a + clones_b + flips + side_objs(job_a)
    keep = {o.Name for o in part + show}
    seen = set()
    hide = [o for o in hide if o.Name not in keep and not (o.Name in seen or seen.add(o.Name))]
    return {"part": part, "show": show, "hide": hide}


def _visible(o):
    vo = getattr(o, "ViewObject", None)
    return vo is not None and bool(vo.Visibility)


def _set_visible(o, on):
    vo = getattr(o, "ViewObject", None)
    if vo is not None and bool(vo.Visibility) != on:
        vo.Visibility = on


def apply_display(project):
    """Affiche la face courante seule (sans effet hors interface ou hors recto-verso)."""
    if not FreeCAD.GuiUp or not is_two_sided(project):
        return
    plan = display_plan(project)
    hidden = _hidden_by_switch.setdefault(project.doc.Name, set())
    for o in plan["part"]:
        _set_visible(o, True)
    ops = [o for o in plan["show"] if o is not project.job.Stock]
    # retour sur une face : ses opérations masquées par la bascule reviennent ; si aucune n'est connue
    # (projet rouvert, toutes masquées), elles sont toutes réaffichées
    back = [o for o in ops if o.Name in hidden]
    if not back and ops and not any(_visible(o) for o in ops):
        back = ops
    for o in back:
        _set_visible(o, True)
        hidden.discard(o.Name)
    if project.job.Stock is not None:
        _set_visible(project.job.Stock, True)
    for o in plan["hide"]:
        if _visible(o) and o.TypeId.startswith("Path::"):
            hidden.add(o.Name)
        _set_visible(o, False)


def display_mismatch(project):
    """Vrai si la vue ne montre pas la face courante seule (objet de l'autre face visible, pièce masquée)."""
    if not FreeCAD.GuiUp or not is_two_sided(project):
        return False
    plan = display_plan(project)
    return any(_visible(o) for o in plan["hide"]) or not all(_visible(o) for o in plan["part"])


def sync_display(project):
    """Remet l'affichage de la face courante s'il ne correspond plus (Ctrl+Z d'une bascule, réouverture)."""
    if FreeCAD.GuiUp and display_mismatch(project):
        apply_display(project)


# -- sélection gardée ------------------------------------------------------------------------------------


def owner_side(project, obj):
    """Face ("A" ou "B") dont ``obj`` montre la pièce, porte le brut ou les opérations ; None sinon."""
    js = jobs(project)
    if not js or obj is None:
        return None
    name = obj.Name
    for side, job in js.items():
        own = [job] + list(job.Model.Group) + list(job.Operations.Group) + ([job.Stock] if job.Stock is not None else [])
        if side == "A":
            own += _part_display_a(project, job) + _sources(job)
        if any(o.Name == name for o in own):
            return side
    if name.endswith(FLIP_SUFFIX):
        return "B"
    return None


def guard_base(project, base):
    """Géométrie d'une opération ramenée à la face courante : chaque objet devient le clone de la pièce de la
    face (la copie retournée ``_FlipB`` cliquée donne le clone de la face B), le brut de la face reste ; un
    objet de l'autre face (pièce A cliquée sur la face B, ou l'inverse) ou hors de la pièce est refusé
    (``UserError`` qui dit de changer de face). Sans effet hors recto-verso."""
    if not base or not is_two_sided(project):
        return base
    from .operations import model_clone

    job = project.job
    side = current_side(project)
    model = {o.Name for o in job.Model.Group}
    out = []
    for obj, subs in base:
        target = model_clone(job, obj)
        if target.Name in model or (job.Stock is not None and target.Name == job.Stock.Name):
            out.append((target, list(subs)))
            continue
        other = owner_side(project, obj)
        if other is not None and other != side:
            raise UserError("{name} belongs to side {other}, but side {side} is current: select the faces on the part shown in the 3D view, or switch to side {other} in the Project panel to machine it",
                            name=obj.Label, other=other, side=side)
        raise UserError("{name} is not the part of side {side}: select the faces on the part shown in the 3D view",
                        name=obj.Label, side=side)
    return out


def foreign_base_ops(project):
    """``[(opération du groupe Operations, face, [objets])]`` des deux faces dont la géométrie n'est ni la pièce
    ni le brut de leur job (projets faits avant ``guard_base`` : surfaçage de la face B sur la pièce A)."""
    from .dressups import base_operation

    out = []
    for side, job in jobs(project).items():
        allowed = {o.Name for o in job.Model.Group} | ({job.Stock.Name} if job.Stock is not None else set())
        for top in job.Operations.Group:
            entries = getattr(base_operation(top), "Base", None)
            if not isinstance(entries, list):
                continue
            bad = [obj for obj, _subs in entries if obj is not None and obj.Name not in allowed]
            if bad:
                out.append((top, side, bad))
    return out


def foreign_message(op, side, objs):
    return Msg("{op}: its geometry ({objects}) is not on the part of side {side}: select the faces again on the part shown on side {side}",
               op=op.Label, objects=", ".join(o.Label for o in objs), side=side)


def fail_foreign_ops(project):
    """Après le recalcul : parcours vidé (état « échec ») des opérations de ``foreign_base_ops``, habillages
    compris, pour que ni le contrôle matière ni l'export ne les usinent. Retourne ``foreign_base_ops``."""
    import Path
    from .dressups import is_dressup

    bad = foreign_base_ops(project)
    for top, side, objs in bad:
        obj = top
        while obj is not None:
            if getattr(obj, "Path", None) is not None and obj.Path.Commands:
                obj.Path = Path.Path()
            obj.purgeTouched()  # vidé ici, pas « à recalculer » : le recalcul refait le parcours étranger
            obj = obj.Base if is_dressup(obj) else None
        FreeCAD.Console.PrintWarning("Fraiz: %s\n" % foreign_message(top, side, objs))
    return bad


def resync(project):
    """Refait les copies retournées de la face B après une modification de la pièce de la face A ; une pièce
    ajoutée à la face A (import dans un projet déjà recto-verso) entre aussi dans la pièce de la face B. Brut de
    la face A changé (dialogue Brut et montage, pièce agrandie) : centre du retournement et brut de la face B
    refaits d'abord."""
    from . import stock as stockmod
    from .operations import model_clone

    cfg = config(project)
    js = jobs(project)
    project.doc.recompute()
    center = _center_of(js["A"])
    if max(abs(u - v) for u, v in zip(center, cfg["center"])) > 1e-9:
        cfg["center"] = center
        _save(project, cfg)
    a, b = js["A"].Stock.Shape.BoundBox, js["B"].Stock.Shape.BoundBox
    if max(abs(u - v) for u, v in zip((a.XMin, a.XMax, a.YMin, a.YMax, a.ZMin, a.ZMax),
                                      (b.XMin, b.XMax, b.YMin, b.YMax, b.ZMin, b.ZMax))) > 1e-9:
        stockmod.set_stock(js["B"], {"kind": "box", "length": a.XLength, "width": a.YLength, "height": a.ZLength,
                                     "origin": [a.XMin, a.YMin, a.ZMin]})
    copies = [_flipped_copy(project.doc, s, cfg["axis"], cfg["center"]) for s in _sources(js["A"])]
    project.doc.recompute()
    missing = [c for c in copies if model_clone(js["B"], c) is c]
    if missing:
        current = project.info.Job
        project.info.Job = js["B"]
        try:
            project.add_models_to_job(missing)
        finally:
            project.info.Job = current
    apply_display(project)


def _center_of(job):
    from . import stock as stockmod

    sb = stockmod.stock_bounds(job)
    return [(sb["xmin"] + sb["xmax"]) / 2.0, (sb["ymin"] + sb["ymax"]) / 2.0, (sb["zmin"] + sb["zmax"]) / 2.0]


def set_stock(project, spec):
    """Brut d'un projet recto-verso : posé sur la face A, puis la face B refaite dessus (centre du retournement,
    pièce retournée, même brut). Refusé sur la face B (son brut est celui de la face A) et pour un brut rond."""
    from . import stock as stockmod

    if current_side(project) != "A":
        raise UserError("two-sided: change the stock on side A (side B uses the same stock, turned over)")
    if spec.get("kind", "box_margins") not in ("box", "box_margins"):
        raise UserError("two-sided machining needs box stock (round stock is for the 4th axis)")
    out = stockmod.set_stock(jobs(project)["A"], spec)
    resync(project)
    return out


def disable_check(project):
    """Messages si la face B ne correspond plus à la face A (brut modifié depuis, goujons hors de l'axe)."""
    cfg = config(project)
    if not cfg:
        return []
    js = jobs(project)
    a, b = js["A"].Stock.Shape.BoundBox, js["B"].Stock.Shape.BoundBox
    issues = []
    if max(abs(a.XMin - b.XMin), abs(a.XMax - b.XMax), abs(a.YMin - b.YMin), abs(a.YMax - b.YMax),
           abs(a.ZMin - b.ZMin), abs(a.ZMax - b.ZMax)) > 1e-6:
        issues.append(("error", Msg("two-sided: the stock of side B differs from the stock of side A")))
    center = _center_of(js["A"])
    if max(abs(u - v) for u, v in zip(center, cfg["center"])) > 1e-6:
        issues.append(("error", Msg("two-sided: side B was turned over about the centre of an older stock")))
    reg = cfg.get("registration") or {}
    if reg.get("kind") == "dowels":
        k = 1 if cfg["axis"] == "X" else 0
        if any(abs(p[k] - center[k]) > 1e-6 for p in reg.get("positions") or []):
            issues.append(("error", Msg("two-sided: the dowel holes are no longer on the flip axis (stock changed): add the dowel pins again")))
    return issues


# -- repérage par goujons --------------------------------------------------------------------------------


def default_dowel_positions(project, diameter, clearance=3.0):
    """Deux positions sur l'axe de retournement, dans la marge du brut, de part et d'autre de la pièce."""
    cfg = config(project)
    js = jobs(project)
    sb = js["A"].Stock.Shape.BoundBox
    pb = None
    for s in _sources(js["A"]):
        pb = s.Shape.BoundBox if pb is None else pb.united(s.Shape.BoundBox)
    r = diameter / 2.0
    cx, cy, _cz = cfg["center"]
    if cfg["axis"] == "X":
        lo, hi, plo, phi = sb.XMin, sb.XMax, pb.XMin, pb.XMax
    else:
        lo, hi, plo, phi = sb.YMin, sb.YMax, pb.YMin, pb.YMax
    if plo - lo < diameter + 2 * clearance or hi - phi < diameter + 2 * clearance:
        raise UserError("not enough stock margin along the flip axis for {d:g} mm dowels: {n:g} mm needed on each side of the part",
                        d=diameter, n=diameter + 2 * clearance)
    a, b = (lo + plo) / 2.0, (phi + hi) / 2.0
    del r
    return [(a, cy), (b, cy)] if cfg["axis"] == "X" else [(cx, a), (cx, b)]


def _remove_dowel_ops(project, job_a):
    """Retire les opérations de goujons de la face A (et leurs contrôleur d'outil et ToolBit), sans toucher au
    reste (``remove_operation`` refait aussi les positionnements A des deux faces)."""
    from ..tools import bridge

    reg = project.registry
    names = [n for n, r in reg.items() if r.get("kind") == REG_KIND]
    if not names:
        return
    job_a.Operations.Group = [o for o in job_a.Operations.Group if o.Name not in names]
    for n in names:
        rec = reg.pop(n)
        if project.doc.getObject(n) is not None:
            project.doc.removeObject(n)
        tc = project.doc.getObject(rec.get("tool_controller") or "")
        if tc is not None:
            job_a.Tools.Group = [t for t in job_a.Tools.Group if t.Name != tc.Name]
            project.doc.removeObject(tc.Name)
        bit = project.doc.getObject(rec.get("toolbit") or "")
        if bit is not None:
            bridge.remove_toolbit(project.doc, bit)
    project._save_registry(reg)


def add_dowel_holes(project, assembly_id, preset_id, positions=None, depth_below=5.0, peck=3.0, name=None):
    """Trous de goujons percés depuis la face A, à travers le brut et ``depth_below`` mm dans le martyr.

    Les positions doivent être sur l'axe de retournement et hors de la pièce (refus sinon). Opération
    « Custom » (plongées avec débourrage, sans cycle G81 : GRBL n'a pas de cycles de perçage), placée en
    tête de la face A. Retourne l'opération."""
    import Part
    import Path.Op.Custom as Custom
    from ..tools import bridge

    cfg = config(project)
    if not cfg:
        raise UserError("the project is not two-sided")
    js = jobs(project)
    job_a = js["A"]
    asm, tool, _holder = project.library.resolve_assembly(assembly_id)
    preset = tool.preset(preset_id)
    values = preset.resolve(tool)
    d = float(tool.geometry.diameter)
    positions = [tuple(p) for p in (positions or default_dowel_positions(project, d))]
    if len(positions) < 2:
        raise UserError("two dowel holes are needed")
    cx, cy, _cz = cfg["center"]
    sb = job_a.Stock.Shape.BoundBox
    parts = [s.Shape for s in _sources(job_a)]
    for (x, y) in positions:
        off = abs(y - cy) if cfg["axis"] == "X" else abs(x - cx)
        if off > 1e-6:
            raise UserError("dowel hole at X {x:.2f} Y {y:.2f} is not on the flip axis: it would move when the part is flipped",
                            x=x, y=y)
        if not (sb.XMin + d / 2 <= x <= sb.XMax - d / 2 and sb.YMin + d / 2 <= y <= sb.YMax - d / 2):
            raise UserError("dowel hole at X {x:.2f} Y {y:.2f} is outside the stock", x=x, y=y)
        cyl = Part.makeCylinder(d / 2.0 + 0.5, sb.ZLength + 2, FreeCAD.Vector(x, y, sb.ZMin - 1))
        for p in parts:
            if p.common(cyl).Volume > 1e-6:
                raise UserError("dowel hole at X {x:.2f} Y {y:.2f} cuts into the part", x=x, y=y)
    top, bottom = sb.ZMax, sb.ZMin - float(depth_below)
    clearance = top + 5.0
    plunge = values["plunge_feed_mm_min"] / 60.0
    lines = []
    for (x, y) in positions:
        lines += ["G0 Z%.4f" % clearance, "G0 X%.4f Y%.4f" % (x, y), "G0 Z%.4f" % (top + 1.0)]
        z = top
        while z > bottom + 1e-9:
            z = max(bottom, z - float(peck))
            lines.append("G1 Z%.4f F%.6f" % (z, plunge))
            if z > bottom + 1e-9:  # débourrage : remontée hors du trou puis retour 0,5 mm au-dessus du fond
                lines += ["G0 Z%.4f" % (top + 1.0), "G0 Z%.4f" % (z + 0.5)]
        lines.append("G0 Z%.4f" % clearance)
    label = name or Msg(REG_LABEL)
    previous_job = project.info.Job
    project.info.Job = job_a
    previous = FreeCAD.ActiveDocument
    FreeCAD.setActiveDocument(project.doc.Name)
    try:
        _remove_dowel_ops(project, job_a)  # un seul jeu de goujons : le nouveau remplace les anciens
        toolbit, warnings = bridge.create_toolbit(project.doc, tool, label="%s (T%d)" % (tool.name, asm.output.tool_number))
        tc, _ = bridge.create_tool_controller(project.doc, asm, tool, values, toolbit=toolbit, label="TC: %s" % label)
        job_a.Proxy.addToolController(tc)
        op = Custom.Create(REG_PREFIX, parentJob=job_a)
        op.Label = str(label)
        op.ToolController = tc
        op.Source = "Text"
        op.Gcode = lines
        job_a.Operations.Group = [op] + [o for o in job_a.Operations.Group if o.Name != op.Name]
        reg = project.registry
        reg[op.Name] = {"kind": REG_KIND, "label": str(label), "order": -1, "assembly_id": asm.id, "tool_id": tool.id,
                        "holder_id": asm.holder_id, "preset_id": preset.id, "values": values,
                        "tool_controller": tc.Name, "toolbit": toolbit.Name,
                        "params": {"positions": [list(p) for p in positions], "depth_below": float(depth_below),
                                   "peck": float(peck)},
                        "ignored_params": [], "warnings": list(warnings), "index_deg": None}
        project._save_registry(reg)
        cfg["registration"] = {"kind": "dowels", "diameter": d, "positions": [list(p) for p in positions],
                               "depth_below": float(depth_below), "operation": op.Name}
        _save(project, cfg)
        project.doc.recompute()
    finally:
        project.info.Job = previous_job
        if previous is not None and previous.Name != project.doc.Name:
            FreeCAD.setActiveDocument(previous.Name)
    return op


# -- contrôle matière enchaîné ---------------------------------------------------------------------------


def material_check(project, resolution=None, tolerance=0.02):
    """Face A sur le brut, puis face B sur la carte de la face A retournée. Retourne le rapport de la face
    courante complété par ``two_sided`` : rapport de chaque face, volume total, épaisseur finale."""
    from . import sim

    np = sim._np()
    cfg = config(project)
    js = jobs(project)
    current = project.info.Job
    reports = {}
    try:
        project.info.Job = js["A"]
        rep_a = project.material_check(resolution, tolerance, start_zmap=False)
        zmap_a, heights_a = project.last_zmap, project.last_heights
        reports["A"] = rep_a
        project.info.Job = js["B"]
        zmap_b = mirror_grid(sim.ZMap.from_bounds(project.stock_bounds(), zmap_a.res), cfg["axis"], cfg["center"],
                             zmap_a)
        flipped = flip_grid(cfg["axis"], zmap_a.top)
        zmin, zmax = js["B"].Stock.Shape.BoundBox.ZMin, js["B"].Stock.Shape.BoundBox.ZMax
        through = flipped <= zmin + 1e-6  # face A usinée jusqu'en bas : plus rien dans la colonne
        bottom_b = np.where(through, np.inf, zmin + zmax - flipped)
        zmap_b.top = np.where(through, zmin, zmax).astype(float)
        zmap_b.initial = zmap_b.top.copy()
        rep_b = project.material_check(resolution, tolerance, start_zmap=zmap_b)
        reports["B"] = rep_b
        heights_b = project.last_heights
    finally:
        project.info.Job = current
    # volume de la face B : seulement la matière réellement présente (au-dessus du fond laissé par la face A)
    gone = np.clip(zmap_b.initial - np.maximum(zmap_b.top, np.where(np.isfinite(bottom_b), bottom_b, zmap_b.top)), 0, None)
    vol_b = float(gone.sum() * zmap_b.res ** 2)
    final_top_a = zmap_a.top
    final_bottom_a = flip_grid(cfg["axis"], np.where(np.isfinite(bottom_b), zmin + zmax - zmap_b.top, np.nan))
    combined = dict(reports[current_side(project)])
    combined["gouge_max"] = max(rep_a["gouge_max"], rep_b["gouge_max"])
    combined["two_sided"] = {
        "axis": cfg["axis"], "A": rep_a, "B": rep_b,
        "removed_volume": rep_a["removed_volume"] + vol_b, "removed_volume_B": vol_b,
        "registration": cfg.get("registration"),
    }
    project.last_two_sided = {"zmap_A": zmap_a, "zmap_B": zmap_b, "top_A": final_top_a, "bottom_A": final_bottom_a,
                              "heights_A": heights_a, "heights_B": heights_b}
    # contrôle stocké : empreinte des deux faces (``_paths_fingerprint`` les parcourt toutes les deux)
    if combined["gouge_max"] > tolerance:
        worst = rep_a if rep_a["gouge_max"] >= rep_b["gouge_max"] else rep_b
        combined["gouge_at"] = worst["gouge_at"]
    combined["collisions"] = _merge_collisions(rep_a["collisions"], rep_b["collisions"])
    project._store_check(combined)
    return combined


def _merge_collisions(a, b):
    order = {"collision": 2, "not_checked": 1, "ok": 0}
    out = {"events": list(a["events"]) + list(b["events"])}
    for key in ("flute_length", "holder", "clamps", "rapids"):
        out[key] = a[key] if order[a[key]] >= order[b[key]] else b[key]
    for key in ("no_holder", "clamps_defined", "not_run"):
        out[key] = list(a[key]) + [x for x in b[key] if x not in a[key]]
    return out


def final_part_maps(project, shapes_a=None):
    """Après ``material_check`` : (dessus, dessous) de la matière restante et de la pièce, en repère A
    (NaN / -inf hors matière). Sert à comparer la carte finale à la pièce."""
    from . import sim

    np = sim._np()
    data = project.last_two_sided
    zmap_a = data["zmap_A"]
    cfg = config(project)
    js = jobs(project)
    shapes_a = shapes_a or [o.Shape for o in js["A"].Model.Group]
    part_top = sim.model_heights(zmap_a, shapes_a)
    shapes_b = [o.Shape for o in js["B"].Model.Group]
    sb = js["A"].Stock.Shape.BoundBox
    top_b = sim.model_heights(data["zmap_B"], shapes_b)
    part_bottom = np.where(np.isfinite(top_b), sb.ZMin + sb.ZMax - top_b, np.nan)
    part_bottom = flip_grid(cfg["axis"], part_bottom)
    return data["top_A"], data["bottom_A"], part_top, part_bottom


# -- brut de départ de la face B dans le simulateur de FreeCAD ---------------------------------------------
#
# Le simulateur de FreeCAD (CAM_SimulatorGL) part de la forme du brut du job : il triangule chaque face à part
# et numérote les sommets sur 16 bits (65 535 sommets au plus, 3 par face triangulaire). Pour la face B, cette
# forme est le brut laissé par la face A, retourné : carte de hauteur des parcours de la face A (sans contrôle),
# réduite par blocs de colonnes jusqu'à tenir dans ce budget, puis solide en colonnes (dessus plat, dessous en
# marches, colonnes traversées par la face A absentes) fait de triangles.

#: sommets que le simulateur de FreeCAD peut numéroter (indices GLushort)
SIM_MAX_VERTICES = 65535


def side_a_tops(project):
    """Opérations de la face A qui enlèvent de la matière (actives, 3 axes à A0, outil connu, pas de palpage)."""
    from . import dressups as dressupmod, indexing, wrap as wrapmod

    out = []
    for obj in jobs(project)["A"].Operations.Group:
        base = dressupmod.base_operation(obj)
        if indexing.is_index_op(obj) or wrapmod.is_wrap_op(obj) or getattr(base, "Active", True) is False:
            continue
        rec = project.registry.get(base.Name) or {}
        if rec.get("index_deg") not in (None, 0, 0.0) or not rec.get("tool_id") or rec.get("kind") == "probe":
            continue
        out.append(obj)
    return out


def side_a_zmap(project, resolution=None):
    """Carte de hauteur du brut après les parcours de la face A (repère A)."""
    from . import sim, holes as holesmod, jobsetup, stock as stockmod
    from .dressups import base_operation

    res = resolution or jobsetup.project_resolution(project) or sim.DEFAULT_RESOLUTION
    zmap = sim.ZMap.from_bounds(stockmod.stock_bounds(jobs(project)["A"]), res)
    items = []
    for obj in side_a_tops(project):
        rec = project.registry[base_operation(obj).Name]
        _asm, tool, _holder = project.library.resolve_assembly(rec["assembly_id"])
        profile, _note = sim.ToolProfile.from_library_tool(tool)
        commands = obj.Path.Commands
        if holesmod.has_cycles(commands):  # cycles de perçage : mouvements équivalents, comme le contrôle matière
            commands = holesmod.expand_cycles(commands)
        items.append((commands, profile))
    sim.simulate_paths(zmap, items)
    return zmap


def side_b_bottom(project, zmap_a):
    """Bas de la matière de chaque colonne au début de la face B (repère B, grille de ``zmap_a``) : la colonne
    ``[zmin, hA]`` devient ``[zmin + zmax - hA, zmax]`` ; ``zmax`` pour une colonne traversée par la face A."""
    from . import sim

    np = sim._np()
    sb = jobs(project)["B"].Stock.Shape.BoundBox
    flipped = flip_grid(config(project)["axis"], zmap_a.top)
    return np.where(flipped <= sb.ZMin + 1e-6, sb.ZMax, sb.ZMin + sb.ZMax - flipped)


def _runs(valid, key):
    """Suites de cases consécutives le long du 2e axe, valides et de même clé (``key`` : ``(lignes, n, m)``) :
    tableaux (ligne, début, fin exclue)."""
    from . import sim

    np = sim._np()
    rows, n = valid.shape
    change = np.ones(valid.shape, dtype=bool)
    change[:, 1:] = ~valid[:, :-1] | np.any(key[:, 1:] != key[:, :-1], axis=2)
    r, s = np.nonzero(valid & change)
    stop = np.ones((rows, n + 1), dtype=bool)  # dernière colonne : fin de ligne
    stop[:, :n] = ~valid | change
    ends = np.flatnonzero(stop)
    first = r * (n + 1) + s
    e = ends[np.searchsorted(ends, first, side="right")] - r * (n + 1)
    return r, s, e


def _quads(a, b, c, d):
    from . import sim

    np = sim._np()
    return np.concatenate([np.stack([a, b, c], axis=1), np.stack([a, c, d], axis=1)])


def column_triangles(bottom, xe, ye, zmax):
    """Triangles ``(n, 3, 3)`` du solide en colonnes ``[bottom[i, j], zmax]`` sur les cases ``[xe[i], xe[i+1]] x
    [ye[j], ye[j+1]]`` (``bottom >= zmax`` : case vide), normales vers l'extérieur. Cases voisines de même
    dessous fusionnées en bandes (dessus, dessous, parois)."""
    from . import sim

    np = sim._np()
    xe, ye = np.asarray(xe, dtype=float), np.asarray(ye, dtype=float)
    b = np.minimum(np.round(bottom, 4), zmax)
    solid = b < zmax
    out = []

    def pts(x, y, z):
        return np.stack([np.broadcast_to(x, np.shape(z)), np.broadcast_to(y, np.shape(z)), z], axis=1).astype(float)

    # dessus (z = zmax, normale +Z) et dessous (z = b, normale -Z) : bandes le long de X, ligne par ligne en Y
    for key, up in ((np.zeros(solid.T.shape + (1,)), True), (b.T[..., None], False)):
        j, s, e = _runs(solid.T, key)
        z = np.full(len(j), zmax) if up else b[s, j]
        a, bb, c, d = pts(xe[s], ye[j], z), pts(xe[e], ye[j], z), pts(xe[e], ye[j + 1], z), pts(xe[s], ye[j + 1], z)
        out.append(_quads(a, bb, c, d) if up else _quads(a, d, c, bb))
    # parois entre deux colonnes de dessous différents (une case vide a son dessous à zmax)
    ext = np.pad(b, ((1, 1), (0, 0)), constant_values=zmax)
    lo, hi = ext[:-1], ext[1:]  # côté -X, côté +X de la ligne x = xe[i]
    i, s, e = _runs(lo != hi, np.stack([lo, hi], axis=2))
    l, h = lo[i, s], hi[i, s]
    z0, z1 = np.minimum(l, h), np.maximum(l, h)
    a, bb, c, d = pts(xe[i], ye[s], z0), pts(xe[i], ye[e], z0), pts(xe[i], ye[e], z1), pts(xe[i], ye[s], z1)
    plus = (l < h)[:, None, None]  # matière en plus du côté -X : paroi tournée vers +X
    out.append(np.where(np.concatenate([plus, plus]), _quads(a, bb, c, d), _quads(a, d, c, bb)))
    ext = np.pad(b, ((0, 0), (1, 1)), constant_values=zmax)
    lo, hi = ext[:, :-1].T, ext[:, 1:].T  # (lignes y = ye[j], le long de X)
    j, s, e = _runs(lo != hi, np.stack([lo, hi], axis=2))
    l, h = lo[j, s], hi[j, s]
    z0, z1 = np.minimum(l, h), np.maximum(l, h)
    a, bb, c, d = pts(xe[s], ye[j], z0), pts(xe[s], ye[j], z1), pts(xe[e], ye[j], z1), pts(xe[e], ye[j], z0)
    plus = (l < h)[:, None, None]  # matière en plus du côté -Y : paroi tournée vers +Y
    out.append(np.where(np.concatenate([plus, plus]), _quads(a, bb, c, d), _quads(a, d, c, bb)))
    return np.concatenate(out) if out else np.zeros((0, 3, 3))


def coarse_bottom(bottom, k):
    """Blocs de ``k`` x ``k`` colonnes : le plus bas des dessous (la matière laissée la plus épaisse ; une
    nervure fine reste visible, un trou ne s'ouvre que si tout le bloc est traversé)."""
    from . import sim

    np = sim._np()
    nx, ny = bottom.shape
    pad = np.pad(bottom, ((0, -nx % k), (0, -ny % k)), constant_values=np.inf)
    return pad.reshape(pad.shape[0] // k, k, pad.shape[1] // k, k).min(axis=(1, 3))


def side_b_sim_stock(project, resolution=None, max_vertices=SIM_MAX_VERTICES):
    """Brut de départ de la face B pour le simulateur de FreeCAD : le brut laissé par la face A, retourné.

    Retourne ``{"shape": Part.Shape, "cell": côté des colonnes (mm), "triangles": n, "bottom": dessous à la
    grille fine, "zmap_A": carte de la face A}``. ``shape`` est la boîte du brut de la face B si la face A
    n'enlève rien."""
    import Mesh
    import Part
    from . import sim

    np = sim._np()
    zmap_a = side_a_zmap(project, resolution)
    bottom = side_b_bottom(project, zmap_a)
    sb = jobs(project)["B"].Stock.Shape.BoundBox
    cfg = config(project)
    if not np.any(bottom > sb.ZMin + 1e-6):  # rien d'enlevé : le brut plein est le bon
        return {"shape": jobs(project)["B"].Stock.Shape.copy(), "cell": zmap_a.res, "triangles": 12,
                "bottom": bottom, "zmap_A": zmap_a}
    budget = max_vertices // 3
    nx, ny = bottom.shape
    k = max(1, int((nx * ny / float(budget)) ** 0.5))
    while True:
        coarse = coarse_bottom(bottom, k)
        step = k * zmap_a.res
        # colonnes de la face B : grille de la face A en miroir (``mirror_grid``), bornée au brut des deux côtés
        x0, y0 = mirror_origin(cfg["axis"], cfg["center"], zmap_a)
        xe = np.clip(x0 + np.arange(coarse.shape[0] + 1) * step, sb.XMin, sb.XMax)
        ye = np.clip(y0 + np.arange(coarse.shape[1] + 1) * step, sb.YMin, sb.YMax)
        tris = column_triangles(coarse, xe, ye, sb.ZMax)
        if len(tris) <= budget:
            break
        k += max(1, k // 8)
    if not len(tris):  # tout traversé : plus rien à usiner
        raise UserError("side A leaves no stock for side B")
    mesh = Mesh.Mesh([tuple(p) for p in tris.reshape(-1, 3).tolist()])
    shape = Part.Shape()
    shape.makeShapeFromMesh(mesh.Topology, 1e-4, False)
    return {"shape": shape, "cell": step, "triangles": len(tris), "bottom": bottom, "zmap_A": zmap_a}


# -- export ----------------------------------------------------------------------------------------------


def export(project, path, **kwargs):
    """Un fichier G-code par face (``<nom>-A.nc``, ``<nom>-B.nc``) et une fiche par face, complétée par la
    section « Recto-verso » (retournement, repérage, ordre). Retourne ``{"A": résultat, "B": résultat}``."""
    import os

    base, ext = os.path.splitext(path)
    current = project.info.Job
    out = {}
    js = jobs(project)
    # [N5] une face sans opération (face B pas encore préparée) n'est pas exportée : l'export de l'autre face
    # n'est plus refusé (« aucune opération à exporter » sans dire laquelle)
    sides = [side for side in ("A", "B") if list(js[side].Operations.Group)]
    if not sides:
        raise UserError("no operation to export")
    for level, msg in disable_check(project):  # face B qui ne correspond plus à la face A : jamais exportée
        if level == "error":
            raise UserError(msg.template, **msg.params)
    from . import export as exportmod

    sides = [side for side in sides if exportmod.has_active_machining(js[side].Operations.Group)]
    if not sides:  # toutes désactivées : refusé avant d'écrire un fichier (sinon A écrit, puis refus en B)
        raise UserError("no active operation to export: the G-code would contain no machining")
    bad = foreign_base_ops(project)
    if bad:  # jamais exportée : son parcours usine la pièce de l'autre face
        msg = foreign_message(*bad[0])
        raise UserError(msg.template, **msg.params)
    try:
        for side in sides:
            set_side(project, side)
            out[side] = project.export_gcode("%s-%s%s" % (base, side, ext or ".nc"), **kwargs)
            if out[side].get("sheet"):
                with open(out[side]["sheet"], "a", encoding="utf-8") as fp:
                    fp.write("\n" + setup_text(project, side) + "\n")
                out[side]["sheet_text"] += "\n" + setup_text(project, side) + "\n"
    finally:
        project.info.Job = current
        if FreeCAD.GuiUp:
            set_side(project, "B" if current.Name == config(project)["B"] else "A")
    return out


def setup_text(project, side):
    """Section « Two-sided » de la fiche (Markdown, anglais comme le reste de la fiche)."""
    cfg = config(project)
    js = jobs(project)
    sb = js["A"].Stock.Shape.BoundBox
    lines = ["## Two-sided machining - side %s" % side, ""]
    lines.append("- Flip axis: %s (the stock turns 180 deg about the line %s through the stock centre X %.2f Y %.2f)"
                 % (cfg["axis"], cfg["axis"], cfg["center"][0], cfg["center"][1]))
    lines.append("- Stock on both sides: X %.2f..%.2f, Y %.2f..%.2f, Z %.2f..%.2f (same work offset %s)"
                 % (sb.XMin, sb.XMax, sb.YMin, sb.YMax, sb.ZMin, sb.ZMax, " ".join(js["A"].Fixtures)))
    reg = cfg.get("registration") or {"kind": "corner"}
    if reg["kind"] == "dowels":
        pos = ", ".join("X %.2f Y %.2f" % tuple(p) for p in reg["positions"])
        lines.append("- Registration: %d dowel pins D %.2f mm at %s, drilled from side A through the stock and %.1f mm into the spoilboard"
                     % (len(reg["positions"]), reg["diameter"], pos, reg["depth_below"]))
        if side == "B":
            lines.append("- Before side B: put the dowel pins in the spoilboard holes, flip the stock about %s and push it onto the pins; do not change X Y of the work offset" % cfg["axis"])
    else:
        lines.append("- Registration: same corner (the stock goes back against the same stops; its dimensions must be exact)")
        if side == "B":
            lines.append("- Before side B: flip the stock about %s, put it against the same stops, set the work offset at the same stock corner as for side A" % cfg["axis"])
    if side == "B":
        lines.append("- Z: probe the top of the flipped stock again if its thickness is not exactly %.2f mm" % sb.ZLength)
    ops = [o.Label for o in js[side].Operations.Group]
    lines.append("- Operations of side %s: %s" % (side, ", ".join(ops) if ops else "-"))
    return "\n".join(lines)


def exporter(project):
    """Fonction d'export ``(chemin, post, arguments)`` : celle du projet, ou les deux faces en recto-verso
    (résultat fusionné : fichiers, fiches, contrôles et G-code des deux faces)."""
    if not is_two_sided(project):
        return project.export_gcode

    def run(path, post_processor=None, post_args=None):
        res = export(project, path, post_processor=post_processor, post_args=post_args)
        done = [res[side] for side in ("A", "B") if side in res]
        skipped = [("warning", Msg("two-sided: side {side} has no operation, not exported", side=side))
                   for side in ("A", "B") if side not in res]
        return {"files": sum((r["files"] for r in done), []), "sheet": ", ".join(str(r["sheet"]) for r in done),
                "sheet_text": "\n\n".join(r["sheet_text"] for r in done), "analysis": done[-1]["analysis"],
                "issues": sum((r["issues"] for r in done), []) + skipped,
                "gcode": "\n".join(r["gcode"] for r in done), "sides": res}
    return run
