# SPDX-License-Identifier: LGPL-2.1-or-later
"""4e axe continu : enroulement d'un parcours 2D sur un cylindre (X, Z et A simultanés).

Repère du dessin **déroulé** : X = le long de l'axe A (identique au X machine), Y = longueur d'arc
sur la surface du brut rond (Y = 0 à A = 0, Y = 2πR pour un tour), Z = profondeur sous la surface
(0 = surface, négatif dans la matière).

Transformation d'un point (x, y, z) : X = x, A = signe × y / R (en degrés), Z = cz + R + z, la
fraise restant au-dessus de l'axe (Y machine = cy). Les segments de coupe sont découpés (longueur
et angle maximaux) puis écrits en **temps inverse G93** : F = avance / longueur réelle du segment
(1/min), la longueur étant mesurée au rayon de coupe. Le programme revient en G94 à la fin.

Seule stratégie enroulée pour l'instant : la **gravure** de contours (la fraise suit les traits du
dessin à profondeur constante, en plusieurs passes). Les poches et contours décalés enroulés ne
sont pas faits.
"""

import math

import FreeCAD

from ..i18n import Msg, UserError

WRAP_PREFIX = "CAM2027Wrap"
KIND = "wrap_engrave"
LABEL = "Wrapped engraving (continuous A axis)"
MAX_SEGMENT_MM = 0.5
MAX_SEGMENT_DEG = 2.0
#: Path stocke les avances en mm/s : le postprocesseur multiplie F par 60 à la sortie
_PATH_FEED_SCALE = 1.0 / 60.0


#: arêtes au-delà desquelles un dessin déroulé est refusé (un dessin 2D, même chargé, en a quelques milliers ;
#: la surface de la figurine en a 870 000 : listées et triées, 12 Go et un calcul sans fin)
MAX_DRAWING_EDGES = 20000


class DrawingRefused(UserError):
    """Dessin d'une opération enroulée refusé avant tout calcul (modèle 3D, dessin démesuré)."""


def check_drawing(base):
    """Refuse tôt (``DrawingRefused``) un dessin déroulé qui n'est pas un dessin 2D : maillage, surface d'un
    maillage ou son clone, solide, ou plus de ``MAX_DRAWING_EDGES`` arêtes. Rien n'est listé : comptes seulement."""
    from .importers import is_mesh_model

    for obj, subs in base:
        if obj is None:
            continue
        shape = getattr(obj, "Shape", None)
        solid = shape is not None and not shape.isNull() and shape.countElement("Solid")
        if obj.TypeId.startswith("Mesh::") or is_mesh_model(obj) or shape is None or solid:
            raise DrawingRefused("{name}: the drawing of a wrapped operation must be a 2D drawing (here a 3D model); to machine a 3D model around the A axis, use Rotary 3D finishing",  # noqa: E501
                                 name=obj.Label)
        count = len(subs) if subs else (0 if shape.isNull() else shape.countElement("Edge"))
        if count > MAX_DRAWING_EDGES:
            raise DrawingRefused("{name}: the drawing has {n} edges, more than {max} for a wrapped operation: simplify it, or to machine a 3D model around the A axis use Rotary 3D finishing",  # noqa: E501
                                 name=obj.Label, n=count, max=MAX_DRAWING_EDGES)


def is_wrap_op(obj):
    return obj.Name.startswith(WRAP_PREFIX)


def check_stock_axis(job, center, tol=1e-3):
    """Le brut rond doit être centré sur l'axe A du profil machine (sinon l'enroulement serait faux)."""
    base = job.Stock.Placement.Base
    if abs(base.y - center[0]) > tol or abs(base.z - center[1]) > tol:
        raise UserError("the round stock axis (Y {y:.3f}, Z {z:.3f}) is not the A axis of the machine profile (Y {cy:.3f}, Z {cz:.3f})",
                        y=base.y, z=base.z, cy=center[0], cz=center[1])


def radius_of_stock(job):
    """Rayon du brut rond d'axe X du job (ValueError sinon)."""
    stock = getattr(job, "Stock", None)
    radius = getattr(stock, "Radius", None)
    if radius is None:
        raise UserError("wrapping needs a round stock along X (Stock and fixture > round bar on the A axis)")
    return float(radius.getValueAs("mm")) if hasattr(radius, "getValueAs") else float(radius)


def flat_engrave_moves(wires, depth, step_down, safe_z, deflection=0.01):
    """Gravure à plat (repère déroulé) : liste de ``(kind, x, y, z)`` avec kind ``rapid`` / ``plunge`` / ``cut``.

    Chaque fil est suivi à chaque passe ; ``depth`` < 0 ; ``safe_z`` > 0 au-dessus de la surface.
    """
    if depth >= 0:
        raise UserError("wrapped engraving: the depth must be below the surface (negative)")
    if step_down <= 0:
        raise UserError("wrapped engraving: the step down must be positive")
    levels = []
    z = 0.0
    while z > depth + 1e-9:
        z = max(depth, z - step_down)
        levels.append(z)
    moves = []
    for wire in wires:
        pts = wire.discretize(Deflection=deflection)
        if len(pts) < 2:
            continue
        for level in levels:
            p0 = pts[0]
            moves.append(("rapid", p0.x, p0.y, safe_z))
            moves.append(("plunge", p0.x, p0.y, level))
            for p in pts[1:]:
                moves.append(("cut", p.x, p.y, level))
            moves.append(("rapid", pts[-1].x, pts[-1].y, safe_z))
    return moves


def to_machine(x, y, z, radius, center, sign):
    """Point déroulé -> (X, A en degrés, Z) machine."""
    cy, cz = center
    return x, sign * math.degrees(y / radius), cz + radius + z


#: marge sous la vitesse maximale de A (arrondis du F par FreeCAD et par le post-processeur)
A_RATE_MARGIN = 0.9999


def bounded_inverse_feed(f, a, last_a, max_a_rate, stats, length, precision=4):
    """F en temps inverse ``f`` (1/min) d'une coupe qui amène A de ``last_a`` à ``a`` (degrés tels qu'écrits),
    réduit pour que A ne dépasse pas ``max_a_rate`` (deg/min, None : pas de limite), même après l'arrondi du
    post-processeur à ``precision`` décimales (A et F ; au moins 2 décimales supposées, l'export peut en changer).
    ``stats`` : coupes comptées, ralenties, avance réelle la plus basse (mm/min, ``length`` = déplacement en mm)."""
    stats["cuts"] = stats.get("cuts", 0) + 1
    if max_a_rate and last_a is not None:
        da = abs(a - last_a)
        q = max(10.0 ** -precision, 0.01)  # A écrit à q / 2 près à chaque bout, F à q / 2 près
        limit = max_a_rate * A_RATE_MARGIN
        if da > 0.0 and (da + q) * (f + q) > limit:
            f = math.floor((limit / (da + q) - q) * 1e4) / 1e4
            stats["slowed"] = stats.get("slowed", 0) + 1
            stats["min_feed"] = min(stats.get("min_feed", float("inf")), f * length)
    return f


def wrap_moves(moves, radius, center, sign, feed, plunge_feed, max_a_deg_min=None, stats=None, precision=4):
    """Lignes G-code enroulées (avances réelles en mm/min). Les mouvements de coupe sont en G93. ``max_a_deg_min`` :
    vitesse maximale de A (deg/min, profil machine) ; une coupe qui la dépasserait est ralentie
    (``bounded_inverse_feed``, ``precision`` : décimales du post-processeur)."""
    if radius <= 0:
        raise UserError("wrapping radius must be positive")
    stats = {} if stats is None else stats
    cy, cz = center
    z0 = cz + radius  # Z machine de la surface du brut (``to_machine``)
    lines = ["G94"]
    prev = None  # (x, y, z) déroulés
    inverse = False
    last_a = None  # A tel qu'écrit dans la dernière ligne
    for kind, x, y, z in moves:
        if prev is None:
            # entrée : monter au plan de sécurité avant de tourner, puis se placer au-dessus de l'axe
            X, A, Z = to_machine(x, y, max(z, 0.0), radius, center, sign)
            lines += ["G0 Z%.4f" % Z, "G0 Y%.4f" % cy, "G0 X%.4f A%.4f" % (X, A)]
            last_a = float("%.4f" % A)
            if z < 0:
                lines.append("G0 Z%.4f" % to_machine(x, y, z, radius, center, sign)[2])
            prev = (x, y, z)
            continue
        if kind == "rapid":
            if inverse:
                lines.append("G94")
                inverse = False
            X, A, Z = to_machine(x, y, z, radius, center, sign)
            if prev is not None and z > prev[2]:
                lines.append("G0 Z%.4f" % Z)  # remonter d'abord, puis tourner / translater
                lines.append("G0 X%.4f A%.4f" % (X, A))
            else:
                lines.append("G0 X%.4f A%.4f" % (X, A))
                lines.append("G0 Z%.4f" % Z)
            last_a = float("%.4f" % A)
            prev = (x, y, z)
            continue
        if feed <= 0 or plunge_feed <= 0:
            raise UserError("wrapping needs positive feeds")
        rate = plunge_feed if kind == "plunge" else feed
        if not inverse:
            lines.append("G93")
            inverse = True
        px, py, pz = prev
        dx, dy, dz = x - px, y - py, z - pz
        r_mid = radius + (z + pz) / 2.0
        arc = abs(dy) * r_mid / radius  # longueur d'arc au rayon de coupe
        n = max(1, int(math.ceil(max(math.hypot(dx, arc) / MAX_SEGMENT_MM,
                                     math.degrees(abs(dy) / radius) / MAX_SEGMENT_DEG, 1e-9))))
        prev = (x, y, z)
        # même longueur pour chaque segment (calculée une fois, mêmes opérations : ``to_machine`` déroulé ici, A
        # écrit une fois ; le parcours de la figurine a 120 000 coupes)
        length = math.sqrt((dx / n) ** 2 + (arc / n) ** 2 + (dz / n) ** 2)
        # pointe près de l'axe : elle bouge à peine mais le corps de la fraise tourne ; comme pour les parois
        # radiales, un quart du déplacement à la surface du brut (et la rotation n'est jamais sautée)
        length = max(length, 0.25 * abs(dy) / n)
        if length < 1e-9:
            continue
        inv = rate / length
        for k in range(1, n + 1):
            t = float(k) / n
            a_txt = "%.4f" % (sign * math.degrees((py + dy * t) / radius))
            a = float(a_txt)
            f = bounded_inverse_feed(inv, a, last_a, max_a_deg_min, stats, length, precision)
            lines.append("G1 X%.4f A%s Z%.4f F%.4f" % (px + dx * t, a_txt, z0 + (pz + dz * t), f))
            last_a = a
    if inverse:
        lines.append("G94")
    return lines


def preview_polylines(moves, radius, center):
    """Trajet de la pointe de la fraise **sur la pièce** (repère pièce, A = 0) pour l'aperçu 3D.

    La vue des parcours de FreeCAD ignore A ; ici chaque point déroulé (x, y, z) est reporté à
    l'angle y / R autour de l'axe : (x, cy + r sin θ, cz + r cos θ) avec r = R + z.
    """
    cy, cz = center
    vec, sin, cos = FreeCAD.Vector, math.sin, math.cos
    out, current, prev = [], [], None
    for kind, x, y, z in moves:  # ``on_part`` déroulé : 120 000 points sur la figurine
        if kind == "rapid" or prev is None:
            if len(current) > 1:
                out.append(current)
            theta, r = y / radius, radius + z
            current = [vec(x, cy + r * sin(theta), cz + r * cos(theta))]
        else:
            px, py, pz = prev
            n = max(1, int(math.ceil(math.degrees(abs(y - py) / radius) / MAX_SEGMENT_DEG)))
            for k in range(1, n + 1):  # un segment déroulé devient une hélice sur la pièce
                t = float(k) / n
                theta, r = (py + (y - py) * t) / radius, radius + (pz + (z - pz) * t)
                current.append(vec(px + (x - px) * t, cy + r * sin(theta), cz + r * cos(theta)))
        prev = (x, y, z)
    if len(current) > 1:
        out.append(current)
    return out


def path_gcode(lines):
    """Lignes pour une opération « Custom » FreeCAD : F converti dans l'unité interne de Path (mm/s)."""
    out = []
    for line in lines:
        words = line.split()
        if "F" in line:  # sans F : mots seulement remis bout à bout
            words = ["F%.6f" % (float(w[1:]) * _PATH_FEED_SCALE) if w[0] == "F" else w for w in words]
        out.append(" ".join(words))
    return out


def drawing_wires(base):
    """Fils (contours) des objets / sous-éléments du dessin déroulé (``check_drawing`` d'abord)."""
    import Part

    check_drawing(base)
    wires = []
    for obj, subs in base:
        shape = obj.Shape
        if subs:
            edges = [shape.getElement(s) for s in subs if s.startswith("Edge")]
            for face in [shape.getElement(s) for s in subs if s.startswith("Face")]:
                wires.extend(face.Wires)
            if edges:
                wires.extend(Part.Wire(group) for group in Part.sortEdges(edges))
        else:
            own = shape.Wires
            wires.extend(own)
            # arêtes hors des fils : ``hashCode`` (même forme, même placement, comme ``isSame``) au lieu de
            # comparer chaque arête à toutes celles des fils (quadratique : sans fin sur un gros dessin)
            in_wires = {we.hashCode() for w in own for we in w.Edges}
            loose = [e for e in shape.Edges if e.hashCode() not in in_wires]
            if loose:
                wires.extend(Part.Wire(group) for group in Part.sortEdges(loose))
    return wires


def check_layout(wires, radius, x_range=None, tool_radius=0.0):
    """Avertissements : dessin plus étendu en Y que la circonférence déroulée (recouvrement) ; outil au-delà d'un bout du brut
    rond en X (``x_range`` = (XMin, XMax) du brut : côté mandrin ou contre-pointe, coupé hors de la matière)."""
    warnings = []
    if not wires:
        raise UserError("wrapped engraving: no contour in the selected drawing")
    ymin = min(w.BoundBox.YMin for w in wires)
    ymax = max(w.BoundBox.YMax for w in wires)
    circ = 2 * math.pi * radius
    # Y négatifs ou au-delà d'un tour : A tourne d'autant, sans recouvrement ; seule l'étendue compte
    if ymax - ymin > circ + 1e-6:
        warnings.append(Msg("drawing Y {lo:.2f}..{hi:.2f} mm spans {s:.2f} mm, more than the unrolled circumference {c:.2f} mm: it overlaps itself once wrapped",  # noqa: E501
                            lo=ymin, hi=ymax, s=ymax - ymin, c=circ))
    if x_range is not None:
        xmin = min(w.BoundBox.XMin for w in wires) - tool_radius
        xmax = max(w.BoundBox.XMax for w in wires) + tool_radius
        if xmin < x_range[0] - 1e-6 or xmax > x_range[1] + 1e-6:
            warnings.append(Msg("drawing X {lo:.2f}..{hi:.2f} mm (tool included) goes past the ends of the round stock X {a:.2f}..{b:.2f} mm: the tool cuts beyond the stock, on the chuck or tailstock side",
                                lo=xmin, hi=xmax, a=x_range[0], b=x_range[1]))
    return warnings


def stock_x_range(job):
    """(XMin, XMax) du brut rond du job."""
    bb = job.Stock.Shape.BoundBox
    return bb.XMin, bb.XMax


def check_depth(depth, radius):
    """Refuse une profondeur qui atteint l'axe du brut rond (rayon de coupe nul ou négatif)."""
    if radius + depth <= 1e-6:
        raise UserError("wrapped machining: the depth {d:.2f} mm reaches the axis of the round stock (radius {r:.2f} mm): it must be less than the radius",  # noqa: E501
                        d=-depth, r=radius)


def engrave_reach(tool, depth):
    """Demi-largeur coupée par l'outil d'une gravure à ``depth`` (< 0) : fraise conique (V, gravure, chanfrein)
    ``pointe / 2 + |profondeur| x tan(angle / 2)``, bornée au rayon de l'outil ; rayon de l'outil sinon."""
    g = tool.geometry
    radius = g.diameter / 2.0
    angle = getattr(g, "tip_included_angle_deg", None)
    if tool.tool_type in ("vbit", "engrave", "chamfer") and angle and 0.0 < angle < 180.0:
        reach = (g.tip_diameter or 0.0) / 2.0 + abs(depth) * math.tan(math.radians(angle / 2.0))
        return min(radius, reach)
    if tool.tool_type in ("taperedball", "taper"):  # forme réelle : boule / coin / méplat puis cône
        from . import sim

        return sim.ToolProfile.from_library_tool(tool)[0].reach(abs(depth))
    return radius


def cut_reach(tool, depth):
    """Demi-largeur réellement coupée à la surface du brut par la fraise enfoncée de ``|depth|`` (forme réelle,
    ``sim.ToolProfile.reach``) : décalage du contour et de la poche enroulés. Plate : son rayon ; boule ou torique
    moins profonde que son rayon de bout : la corde du bout (boule Ø6 à 0,1 mm : 0,768 mm, pas 3 mm) ; V, conique :
    le cône à cette profondeur. Mesurée dans le plan au rayon de coupe : le long de l'axe c'est le contact exact ;
    le long d'un bord à angle constant la surface du cylindre s'éloigne de la fraise, qui laisse un peu de matière
    (V 90°, R12, 1 mm : 0,128 mm), jamais d'entaille."""
    from . import sim

    return sim.ToolProfile.from_library_tool(tool)[0].reach(abs(depth))


#: avertissements de placement (``check_layout``) d'une opération enroulée : préfixes du texte anglais
LAYOUT_PREFIXES = ("drawing Y", "drawing X")


def store_layout_warnings(rec, warnings):
    """Avertissements de placement du dernier calcul dans l'enregistrement : remplacent ceux du calcul précédent ;
    leur gabarit et leurs paramètres sont gardés (``layout_msgs``) pour les afficher traduits (``warning_text``) :
    le registre ne garde que le texte anglais."""
    failure = rec.pop("failure_warning", None)  # raison d'un calcul en échec (``Project._wrap_failed``) : réparé
    rec["warnings"] = [w for w in rec.get("warnings", [])
                       if not w.startswith(LAYOUT_PREFIXES) and w != failure] + list(warnings)
    rec["layout_msgs"] = {str(w): [w.template, dict(w.params)] for w in warnings if hasattr(w, "template")}


def warning_text(rec, warning):
    """Texte traduit d'un avertissement du registre d'une opération (placement d'une opération enroulée compris)."""
    from ..i18n import tr, tr_msg

    stored = (rec.get("layout_msgs") or {}).get(warning)
    if stored:
        return tr(stored[0], **stored[1])
    return tr_msg(warning)


_FP_MEMO = {}

#: opérations enroulées tirées d'un dessin (la finition 3D rotative suit la pièce du job)
DRAWING_KINDS = (KIND, "wrap_contour", "wrap_pocket")


def _shape_fp(obj):
    """Empreinte d'une forme : sa description BREP (géométrie exacte de chaque arête et placement), gardée pour la
    même forme OpenCascade dans la session (le navigateur la relit à chaque rafraîchissement)."""
    import hashlib

    shape = obj.Shape
    key = (obj.Name, shape.hashCode())
    fp = _FP_MEMO.get(key)
    if fp is None:
        fp = hashlib.sha1(shape.exportBrepToString().encode("utf-8")).hexdigest()
        if len(_FP_MEMO) > 512:
            _FP_MEMO.clear()
        _FP_MEMO[key] = fp
    return fp


_BB_MEMO = {}


def shape_bound_box(obj):
    """[N6 FZ3] Boîte englobante de la forme de ``obj`` (copie), gardée pour la même forme OpenCascade
    (``isSame`` : même forme, même placement) : OpenCascade la recalcule à chaque ``Shape.BoundBox``, 1,4 s
    d'interface figée pour la carpe koï (1,15 M faces), plusieurs fois par calcul (estimation, profondeurs). La
    mémoire garde la forme (comme ``rotary._model_fingerprint``) : un ``hashCode`` seul peut être repris par une
    nouvelle forme créée à la même adresse après une modification ; une seule forme gardée par objet."""
    import FreeCAD

    shape = obj.Shape
    key = (getattr(obj.Document, "Uid", obj.Document.Name), obj.Name)
    held = _BB_MEMO.get(key)
    if held is not None and held[0].isSame(shape):
        bb = held[1]
    else:
        bb = shape.BoundBox
        if len(_BB_MEMO) >= 64:
            _BB_MEMO.clear()
        _BB_MEMO[key] = (shape, bb)
    return FreeCAD.BoundBox(bb)


def drawing_fingerprint(project, rec):
    """Empreinte du dessin déroulé (forme et position de chaque objet), du brut rond (rayon, placement, boîte) et de
    l'axe A du profil (centre, sens) d'une opération enroulée : elle change quand l'un d'eux change après le calcul
    (l'opération est alors à recalculer)."""
    import hashlib

    from . import indexing

    parts = []
    for name, subs in rec.get("wrap_base") or []:
        obj = project.doc.getObject(name)
        shape = getattr(obj, "Shape", None)
        parts.append((name, tuple(subs), None if shape is None or shape.isNull() else _shape_fp(obj)))
    try:
        stock = project.job.Stock
        bb = stock.Shape.BoundBox
        parts.append((stock.TypeId, repr(getattr(stock, "Radius", None)), repr(stock.Placement),
                      tuple(round(v, 6) for v in (bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax))))
    except Exception:
        parts.append(None)
    try:
        parts.append(tuple(indexing.check_machine(project.machine)))
    except Exception:
        parts.append(None)
    return hashlib.sha1(repr(parts).encode("utf-8")).hexdigest()


def is_stale(project, rec):
    """Opération enroulée tirée d'un dessin calculée sur un autre dessin, un autre brut ou un autre axe A que ceux
    du document ; sans empreinte (projet d'avant l'empreinte, calcul en échec) : à recalculer aussi."""
    if rec.get("kind") not in DRAWING_KINDS:
        return False
    fp = rec.get("drawing_fp")
    return fp is None or fp != drawing_fingerprint(project, rec)


def allow_job_without_model():
    """Opération enroulée (« Custom » ``CAM2027Wrap``) dans un job sans pièce (brut rond posé par ses dimensions,
    puis un dessin) : FreeCAD refuse d'en construire le parcours (« le job n'a pas d'objet de base ») et le
    programme sortait sans aucun mouvement. Son parcours ne dépend que de son G-code : le job et son brut
    suffisent. Posé une fois par session (avec ``fast_model_bound_box``)."""
    import Path.Op.Custom as Custom

    fast_model_bound_box()
    cls = Custom.ObjectCustom
    if getattr(cls, "_cam2027_without_model", False):
        return
    import PathScripts.PathUtils as PathUtils

    base_and_stock, update_depths = cls._setBaseAndStock, cls.updateDepths

    def bare_job(obj):
        if not obj.Name.startswith(WRAP_PREFIX):
            return None
        job = PathUtils.findParentJob(obj)
        if job is None or job.Model.Group or getattr(job, "Stock", None) is None:
            return None
        return job

    def _setBaseAndStock(self, obj, ignoreErrors=False):
        job = bare_job(obj)
        if job is None:
            return base_and_stock(self, obj, ignoreErrors)
        self.job, self.model, self.stock = job, [], job.Stock
        return True

    def updateDepths(self, obj, ignoreErrors=False):
        if bare_job(obj) is None:  # profondeurs de FreeCAD lues sur la pièce : sans pièce, rien à mettre à jour
            return update_depths(self, obj, ignoreErrors)
        return None

    cls._setBaseAndStock = _setBaseAndStock
    cls.updateDepths = updateDepths
    cls._cam2027_without_model = True


def fast_model_bound_box():
    """[N6 FZ3] Boîte de la pièce du job (``ObjectJob.modelBoundBox``, lue par FreeCAD à chaque exécution d'une
    opération pour ses profondeurs) par ``shape_bound_box`` : même résultat, sans recalculer la boîte de la surface
    importée (1,4 s d'interface figée par opération pour la carpe koï, C007). Objets sans forme, groupe vide ou forme
    nulle : calcul de FreeCAD. Posé une fois par session."""
    import FreeCAD
    import Path.Main.Job as PathJob

    cls = PathJob.ObjectJob
    if getattr(cls, "_cam2027_fast_bound_box", False):
        return
    model_bound_box = cls.modelBoundBox

    def modelBoundBox(self, obj):
        group = obj.Model.Group
        if not group or any(getattr(o, "Shape", None) is None or o.Shape.isNull() for o in group):
            return model_bound_box(self, obj)
        bb = FreeCAD.BoundBox()
        for o in group:
            bb.add(shape_bound_box(o))
        return bb

    cls.modelBoundBox = modelBoundBox
    cls._cam2027_fast_bound_box = True
