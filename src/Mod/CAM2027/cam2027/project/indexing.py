# SPDX-License-Identifier: LGPL-2.1-or-later
"""4e axe indexé (3+1) : la pièce tourne d'un angle A autour de X, l'usinage reste en 3 axes.

Principe :

- pour un angle d'index θ, une **copie tournée** du modèle (rotation de θ autour de l'axe A,
  droite parallèle à X passant par ``machine.rotary.center_offset_mm`` = (y, z)) est créée hors du
  modèle du job ; les opérations de cet index la référencent et sont calculées en 3 axes, la
  fraise venant toujours de +Z ;
- avant chaque groupe d'opérations au même angle, une opération « Custom » FreeCAD
  ``CAM2027Index…`` monte au plan de dégagement puis positionne l'axe : ``G0 Z… / G0 A…`` ;
  A ne bouge jamais pendant une coupe (contrôlé à l'export) ;
- signe : ``positive_direction = "right_hand"`` (A positif = règle de la main droite autour de +X,
  convention RS274) écrit A = θ ; ``"left_hand"`` écrit A = −θ.

Aucune donnée machine n'est inventée : le centre de l'axe A et son sens positif doivent être
renseignés dans le profil machine, sinon l'index est refusé.
"""

import FreeCAD

from ..i18n import Msg, UserError

INDEX_PREFIX = "CAM2027Index"
ANGLE_PROPERTY = "IndexAngle"
POSITIVE_DIRECTIONS = ("right_hand", "left_hand")
# fonds plats : la face choisie doit regarder +Z une fois tournée (une face de côté ne donne aucun parcours)
FLAT_FLOOR_STRATEGIES = ("pocket2d", "offsetpocket", "millface", "flat3d")


def check_machine(machine):
    """Lève ValueError si le profil ne permet pas l'indexation ; retourne (cy, cz, signe)."""
    rot = machine.rotary
    if not rot.present:
        raise UserError("the machine profile has no rotary A axis (tick “A axis present”)")
    if rot.about != "X":
        raise UserError("rotary axis around {about}: only A around X is supported", about=rot.about)
    if rot.center_offset_mm is None:
        raise UserError("A axis centre unknown: enter its Y and Z in the machine profile")
    if rot.positive_direction not in POSITIVE_DIRECTIONS:
        raise UserError("A axis positive direction not set in the machine profile")
    cy, cz = (float(v) for v in rot.center_offset_mm)
    return cy, cz, (1.0 if rot.positive_direction == "right_hand" else -1.0)


def check_angle(machine, angle):
    rot = machine.rotary
    if rot.min_deg is not None and angle < rot.min_deg - 1e-9:
        raise UserError("A angle {angle:.3f} below the minimum {limit:.3f}", angle=angle, limit=rot.min_deg)
    if rot.max_deg is not None and angle > rot.max_deg + 1e-9:
        raise UserError("A angle {angle:.3f} above the maximum {limit:.3f}", angle=angle, limit=rot.max_deg)


def rotation_matrix(angle, cy, cz):
    """Rotation de ``angle`` degrés autour de la droite (y = cy, z = cz) parallèle à X.

    Cosinus et sinus arrondis aux valeurs exactes 0 / ±1 (multiples de 90°) : sinon une face
    tournée de 90° se retrouve à Z 10,000000000000004 et une profondeur finale « 10 » la manque.
    """
    import math

    def snap(v):
        for exact in (0.0, 1.0, -1.0, 0.5, -0.5):
            if abs(v - exact) < 1e-12:
                return exact
        return v

    rad = math.radians(float(angle))
    c, s = snap(math.cos(rad)), snap(math.sin(rad))
    return FreeCAD.Matrix(1, 0, 0, 0,
                          0, c, -s, cy - c * cy + s * cz,
                          0, s, c, cz - s * cy - c * cz,
                          0, 0, 0, 1)


def angle_tag(angle):
    return ("%g" % angle).replace("-", "m").replace(".", "p")


def _tag_angle(tag):
    """Angle d'un suffixe ``angle_tag`` (``90``, ``m90``, ``22p5``) ; None si ce n'en est pas un."""
    import re

    if not re.match(r"^m?\d+(p\d+)?(e[+m]?\d+)?$", tag):
        return None
    try:
        return float(tag.replace("m", "-").replace("p", "."))
    except ValueError:
        return None


def source_of(clone):
    """Objet source d'un clone du job (ou l'objet lui-même)."""
    for attr in ("Objects", "Base"):
        inner = getattr(clone, attr, None)
        if isinstance(inner, list) and len(inner) == 1:
            inner = inner[0]
        if inner is not None and hasattr(inner, "Shape") and hasattr(inner, "Name"):
            return inner
    return clone


def rotated_model(job, machine, source, angle):
    """Copie de ``source`` tournée de ``angle`` autour de l'axe A (créée au besoin).

    La copie reste **hors du modèle du job** : les opérations « toute la pièce » (géométrie vide)
    continuent de ne voir que la pièce réelle ; seules les opérations indexées la référencent.
    Une copie existante est refaite si la pièce ou le centre de l'axe A ont changé (réindexer suffit ;
    ``refresh_rotated`` le fait pour toutes les copies quand le profil machine change).
    """
    cy, cz, _sign = check_machine(machine)
    doc = job.Document
    name = "%s_A%s" % (source.Name, angle_tag(angle))
    copy = doc.getObject(name)
    if copy is None:
        copy = doc.addObject("Part::Feature", name)
        copy.Label = "%s @A%g" % (source.Label, angle)
        copy.setPropertyStatus("Shape", "Transient")  # refaite à l'ouverture (``light_rotated``) : 154 Mo par angle
        if FreeCAD.GuiUp and copy.ViewObject is not None:
            copy.ViewObject.Visibility = False
    _update_rotated(copy, source, angle, cy, cz)
    return copy


def _update_rotated(copy, source, angle, cy, cz):
    """Forme de la copie = ``source`` tournée autour du centre courant ; rien n'est réaffecté (ni les opérations
    qui la référencent marquées à recalculer) si elle l'est déjà."""
    # rotation sans recopie de la géométrie : seul le placement change (comme la copie retournée du recto-verso)
    want = source.Shape.transformed(rotation_matrix(angle, cy, cz))
    cur = copy.Shape
    if not cur.isNull() and cur.isPartner(want) and all(
            abs(a - b) < 1e-9 for a, b in zip(cur.Placement.toMatrix().A, want.Placement.toMatrix().A)):
        return False
    copy.Shape = want
    return True


def refresh_rotated(doc, machine):
    """Refait les copies tournées ``<source>_A<angle>`` du document (centre de l'axe A changé) ; nombre de
    copies refaites. Rien si le profil ne permet pas l'indexation."""
    try:
        cy, cz, _sign = check_machine(machine)
    except UserError:
        return 0
    done = 0
    for obj, source, angle in _rotated_copies(doc):
        done += _update_rotated(obj, source, angle, cy, cz)
    return done


def _rotated_copies(doc):
    """Copies tournées ``<source>_A<angle>`` du document : ``(copie, source, angle)``."""
    for obj in list(doc.Objects):
        if "_A" not in obj.Name or obj.TypeId != "Part::Feature":  # par le nom : le libellé peut être renommé
            continue
        source = source_of_rotated(doc, obj)
        if source is obj:
            continue
        yield obj, source, _tag_angle(obj.Name.rsplit("_A", 1)[1])


def light_rotated(doc, machine):
    """Projet rouvert : forme des copies tournées (non enregistrée, ``Transient``) remise depuis la source, sans
    marquer le document modifié ni les opérations à recalculer ; nombre de copies remises. Une copie dont la forme
    a été enregistrée (projet antérieur) est laissée telle quelle."""
    try:
        cy, cz, _sign = check_machine(machine)
    except UserError:
        return 0
    done = 0
    for obj, source, angle in _rotated_copies(doc):
        if not obj.Shape.isNull() or source.Shape.isNull():
            continue
        gdoc = None
        if FreeCAD.GuiUp:
            import FreeCADGui

            gdoc = FreeCADGui.getDocument(doc.Name)
        modified = gdoc.Modified if gdoc is not None else None
        if "Transient" not in obj.getPropertyStatus("Shape"):
            obj.setPropertyStatus("Shape", "Transient")
        _update_rotated(obj, source, angle, cy, cz)
        obj.purgeTouched()
        if gdoc is not None:
            gdoc.Modified = modified
        done += 1
    return done


def purge_rotated(doc):
    """Supprime les copies tournées qu'aucun objet ne référence plus (dernière opération de l'angle supprimée ou
    réindexée) ; seules les copies qui partagent encore la géométrie de leur source sont concernées. Nombre de
    copies supprimées."""
    gone = 0
    for obj, source, _angle in _rotated_copies(doc):
        if (obj.InList or obj.Shape.isNull() or not obj.Shape.isPartner(source.Shape)
                or not obj.Label.startswith("%s @A" % source.Label)):  # objet de l'utilisateur : jamais supprimé
            continue
        doc.removeObject(obj.Name)
        gone += 1
    return gone


def index_base(project, kind, base, angle, tool_diameter):
    """Géométrie d'une opération indexée : sous-éléments reportés sur la copie tournée.

    Sans sous-élément : trous détectés sur la copie (perçage, hélice, filetage), faces en relief
    (ébauche 3D), sinon refus avant toute copie (« toute la pièce » n'a pas de sens pour une face indexée ; une
    base ``[(copie, [])]`` serait vidée par FreeCAD, qui usinerait alors la pièce du job à A0 après le G0 A).
    ``base`` vide ou None : toute la pièce. Une face plane choisie qui ne regarde pas +Z une fois tournée est
    refusée (``check_faces_up``).
    """
    from . import operations as opsmod

    job = project.job
    if not base:  # None (API) ou [] (``expand_drawing_base`` de None) : toute la pièce
        base = [(c, []) for c in job.Model.Group]
    if kind == "stockrough":  # protège toujours le modèle du job à A0, jamais la copie tournée : entaille
        raise UserError("indexed operation A{angle:g}: stock roughing protects the part at A0 only: use 3D roughing or the adaptive at an index",
                        angle=angle)
    whole = kind in opsmod.HOLE_STRATEGIES or kind == "rough3d"
    if not whole and any(not list(subs) for _o, subs in base):  # refus immédiat : pas de copie de 11 s (figurine)
        raise UserError("indexed operation A{angle:g}: select the faces or edges to machine", angle=angle)
    out = []
    for obj, subs in base:
        source = source_of_rotated(job.Document, obj)  # une copie tournée donne sa source
        rotated = rotated_model(job, project.machine, source, angle)
        subs = list(subs)
        if not subs:
            if kind in opsmod.HOLE_STRATEGIES:
                from Path.Base import Drillable

                subs = [name for _o, name in Drillable.getDrillableTargets(
                    rotated, tool_diameter, vector=FreeCAD.Vector(0, 0, 1))]  # ToolDiameter / toolDiameter (26)
            elif kind == "rough3d":
                subs = opsmod.raised_faces(rotated)
        else:
            check_faces_up(kind, source, rotated, subs, angle, project.machine)
        if subs:
            out.append((rotated, subs))
    if not out:
        raise UserError("indexed operation A{angle:g}: nothing to machine at this angle", angle=angle)
    return out


def _face_normal(face):
    u0, u1, v0, v1 = face.ParameterRange
    return face.normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))


def up_angle(normal, tol=1e-6):
    """Angle A (degrés, dans ]-180, 180]) qui tourne ``normal`` (pièce à A0) vers +Z ; None si aucun (normale
    hors du plan YZ)."""
    import math

    if abs(normal.x) > tol:
        return None
    angle = round(math.degrees(math.atan2(normal.y, normal.z)), 3) + 0.0
    return 180.0 if angle <= -180.0 else angle


def _in_range(machine, angle):
    """``angle`` ou un équivalent à 360° près dans la course A du profil (le premier qui y entre)."""
    rot = machine.rotary
    for a in (angle, angle + 360.0, angle - 360.0):
        if (rot.min_deg is None or a >= rot.min_deg - 1e-9) and (rot.max_deg is None or a <= rot.max_deg + 1e-9):
            return a
    return angle


def check_faces_up(kind, source, rotated, subs, angle, machine=None, tol=1e-6):
    """Faces planes choisies : la fraise vient de +Z. Une face qui regarde vers le bas une fois tournée est atteinte
    à travers la pièce (poche à A-90 au lieu de A90 : 20 mm d'entaille) ; une face de côté ne donne aucun parcours
    pour un fond plat. Refus avec l'angle qui la tourne vers le haut."""
    import Part

    for sub in subs:
        if not sub.startswith("Face"):
            continue
        face = rotated.Shape.getElement(sub)
        if not isinstance(face.Surface, Part.Plane):
            continue
        nz = _face_normal(face).z
        if nz > 1.0 - tol or (nz >= -tol and kind not in FLAT_FLOOR_STRATEGIES):
            continue
        good = up_angle(_face_normal(source.Shape.getElement(sub)))
        if good is not None and machine is not None:
            good = _in_range(machine, good)
        if good is None:
            raise UserError("indexed operation A{angle:g}: face {face} does not face up (+Z) once turned and no A angle turns it up: select a face the tool reaches from above",
                            angle=angle, face=sub)
        raise UserError("indexed operation A{angle:g}: face {face} does not face up (+Z) once turned (the tool comes from above and would cut through the part): use A{good:g}",
                        angle=angle, face=sub, good=good)


def stock_axis_issues(project):
    """Opérations indexées sur un brut rond : son axe doit être l'axe A du profil (les copies tournent autour de
    l'axe A, pas de la barre dessinée), comme pour le contrôle matière et l'enroulé."""
    from . import wrap as wrapmod

    if not project.has_job or not any(abs(rec.get("index_deg") or 0.0) > 1e-9
                                      for rec in project.registry.values()):
        return []
    if getattr(project.job.Stock, "Radius", None) is None:
        return []
    try:
        cy, cz, _sign = check_machine(project.machine)
    except UserError as exc:  # centre effacé après calcul : les G0 A déjà calculés ne sont plus vérifiables
        return [("error", Msg("indexed operations: {error}", error=exc))]
    axis = project.job.Stock.Placement.Rotation.multVec(FreeCAD.Vector(0, 0, 1))
    if abs(abs(axis.x) - 1.0) > 1e-6:  # cylindre vertical (ou penché) : pas une barre sur l'axe A
        return [("error", Msg("indexed operations: the round stock is not along X (the A axis): use a round bar on the A axis in Stock and fixture"))]
    try:
        wrapmod.check_stock_axis(project.job, (cy, cz))
    except UserError as exc:
        return [("error", Msg("indexed operations: {error}: centre the round stock on the A axis (Stock and fixture) or correct the A axis centre in the machine profile",
                              error=exc))]
    return []


def source_of_rotated(doc, obj):
    """Objet source d'une copie tournée ``<source>_A<angle>`` (ou l'objet lui-même / la source d'un clone)."""
    name = obj.Name
    if "_A" in name and obj.TypeId == "Part::Feature" and _tag_angle(name.rsplit("_A", 1)[1]) is not None:
        head = name.rsplit("_A", 1)[0]  # « Bloc_Arriere » n'est pas une copie de « Bloc »
        src = doc.getObject(head)
        if src is not None and getattr(src, "Shape", None) is not None:
            return src
    return source_of(obj)


def is_index_op(obj):
    return obj.Name.startswith(INDEX_PREFIX)


def stock_swept_radius(job, cy, cz):
    """Plus grande distance du brut à l'axe A (arêtes échantillonnées) : rayon balayé pendant une rotation."""
    import math

    shape = job.Stock.Shape if job.Stock is not None else None
    if shape is None or shape.isNull():
        return 0.0
    radius = 0.0
    for edge in shape.Edges:
        for p in edge.discretize(Number=24):
            radius = max(radius, math.hypot(p.y - cy, p.z - cz))
    return radius


def rotation_height(project, base):
    """Z sûr avant de tourner A : au-dessus du brut balayé (rayon maximal autour de l'axe + marge de dégagement du
    job) et au moins le dégagement de l'opération qui suit. Le dégagement seul ne suffit pas : il vaut 5 mm
    tant que FreeCAD ne l'a pas calculé (l'outil descendait alors dans le brut) et un barreau carré balaie sa
    demi-diagonale, au-delà de « dessus du brut + marge »."""
    cy, cz, _sign = check_machine(project.machine)
    job = project.job
    offset = 5.0
    sheet = getattr(job, "SetupSheet", None)
    if sheet is not None and hasattr(sheet, "ClearanceHeightOffset"):
        offset = float(sheet.ClearanceHeightOffset.getValueAs("mm"))
    clearance = float(base.ClearanceHeight.getValueAs("mm")) if hasattr(base, "ClearanceHeight") else 0.0
    radius = stock_swept_radius(job, cy, cz)
    if project.machine.rotary.chuck_diameter_mm:
        radius = max(radius, float(project.machine.rotary.chuck_diameter_mm) / 2.)
    return max(clearance, cz + radius + offset)


def refresh(project):
    """Hauteurs des positionnements A recalculées (brut ou dégagements changés depuis leur création) ; retourne
    True si un positionnement a changé (le document doit être recalculé)."""
    from .dressups import base_operation

    if not project.has_job:
        return False
    ops = project.operations()
    sign = None
    changed = False
    for k, obj in enumerate(ops):
        if not is_index_op(obj):
            continue
        if sign is None:
            try:
                sign = check_machine(project.machine)[2]
            except ValueError:  # axe A retiré du profil depuis : l'export refuse les mots A, le calcul continue
                return False
        following = next((o for o in ops[k + 1:] if not is_index_op(o)), None)
        base = base_operation(following) if following is not None else obj
        gcode = ["G0 Z%.3f" % rotation_height(project, base), "G0 A%.4f" % (round(sign * getattr(obj, ANGLE_PROPERTY), 4) + 0.0)]  # jamais « A-0 »
        if list(obj.Gcode) != gcode:
            obj.Gcode = gcode
            changed = True
    return changed


def sync(project):
    """Recrée les positionnements A devant chaque groupe d'opérations au même angle.

    Sans aucune opération indexée, aucun mot A n'est produit (projet 3 axes pur). Sinon, chaque
    changement d'angle (en partant d'un état inconnu) reçoit ``G0 Z<dégagement>`` puis ``G0 A<θ>``,
    les opérations sans index étant usinées à A0.
    """
    import Path.Op.Custom as Custom

    job = project.job
    doc = project.doc
    reg = project.registry
    for obj in [o for o in doc.Objects if is_index_op(o)]:
        job.Operations.Group = [o for o in job.Operations.Group if o.Name != obj.Name]
        obj.Label = "CAM2027IndexRemoved"  # libère le libellé (suppression différée sur 1.1)
        doc.removeObject(obj.Name)
    ops = list(job.Operations.Group)

    def angle_of(obj):
        from .dressups import base_operation

        rec = reg.get(base_operation(obj).Name, {})
        return rec.get("index_deg")

    from .wrap import is_wrap_op

    if all(angle_of(o) is None for o in ops) and not any(is_wrap_op(o) for o in ops):
        return []
    _cy, _cz, sign = check_machine(project.machine)
    created = []
    current = None
    group = []
    previous = FreeCAD.ActiveDocument
    FreeCAD.setActiveDocument(doc.Name)
    try:
        for obj in ops:
            if is_wrap_op(obj):  # 4e axe continu : se positionne seul, laisse A à un angle quelconque
                group.append(obj)
                current = None
                continue
            angle = angle_of(obj) or 0.0
            if current is None or abs(angle - current) > 1e-9:
                from .dressups import base_operation

                base = base_operation(obj)
                clearance = rotation_height(project, base)
                idx = Custom.Create("%s_A%s" % (INDEX_PREFIX, angle_tag(angle)), parentJob=job)
                idx.Label = "Index A%g" % angle
                idx.addProperty("App::PropertyFloat", ANGLE_PROPERTY, "CAM2027", "Index angle A (deg)")
                setattr(idx, ANGLE_PROPERTY, float(angle))
                idx.Source = "Text"
                idx.Gcode = ["G0 Z%.3f" % clearance, "G0 A%.4f" % (round(sign * angle, 4) + 0.0)]  # jamais « A-0 »
                tc = getattr(base, "ToolController", None)
                if tc is not None:
                    idx.ToolController = tc  # même outil que l'opération suivante : pas de changement d'outil
                job.Operations.Group = [o for o in job.Operations.Group if o.Name != idx.Name]
                group.append(idx)
                created.append(idx)
                current = angle
            group.append(obj)
    finally:
        if previous is not None and previous.Name != doc.Name:
            FreeCAD.setActiveDocument(previous.Name)
    job.Operations.Group = group
    return created


def order_issues(project):
    """Contrôle de cohérence : chaque opération indexée suit un positionnement au bon angle."""
    from .dressups import base_operation

    issues = []
    if not project.has_job:
        return issues
    reg = project.registry
    current = None
    used = False
    from .wrap import is_wrap_op

    for obj in project.operations():
        if is_index_op(obj):
            current = getattr(obj, ANGLE_PROPERTY, None)
            continue
        if is_wrap_op(obj):
            current = None
            used = True
            continue
        angle = reg.get(base_operation(obj).Name, {}).get("index_deg")
        used = used or angle is not None
        if used and (current is None or abs((angle or 0.0) - current) > 1e-9):
            issues.append(("error", Msg("operation {op} expects A{a:g} but the axis is at {now}", op=obj.Label,
                                        a=angle or 0.0, now=Msg("an unknown angle") if current is None
                                        else "A%g" % current)))
    return issues
