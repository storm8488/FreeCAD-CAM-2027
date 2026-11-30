# SPDX-License-Identifier: LGPL-2.1-or-later
"""4e axe continu : contour et poche enroulés, finition 3D rotative (X, Z et A simultanés, G93).

Même repère déroulé que la gravure enroulée (``wrap.py``) : X le long de l'axe A, Y = longueur d'arc au
rayon ``R`` du brut rond (Y = 0 à A = 0), Z sous la surface du brut (0 = surface). Les mouvements produits
ici (``(kind, x, y, z)``) sont écrits par ``wrap.wrap_moves`` (temps inverse, avance réelle au rayon de
coupe) et tracés par ``wrap.preview_polylines``.

- **Contour / poche enroulés** : à la profondeur ``z`` la fraise (axe radial) coupe au rayon ``r = R + z`` ;
  un disque de rayon ``rt`` sur ce cylindre devient dans le repère déroulé une ellipse (X : ``rt``, Y :
  ``rt R / r``). Le décalage d'outil se fait donc dans le plan **réel** au rayon courant (Y multiplié par
  ``r / R``), puis le parcours est ramené au repère déroulé : la compensation suit le rayon de chaque
  niveau.
- **Parois radiales (XYZA)** : l'enroulement seul garde la fraise pointée vers l'axe ; son flanc est alors
  parallèle au rayon qui passe par son centre, pas à celui de la paroi, et la paroi d'une poche sort en biais
  (marche de ``rt × passe / r`` en haut de chaque niveau). Option ``radial_walls`` (fraise plate) : une passe de
  paroi tourne A jusqu'au point de contact de la paroi et décale la fraise en Y (et X) d'un rayon d'outil le long
  de la normale à la paroi : l'axe de la fraise reste parallèle au plan radial de la paroi, son flanc y est
  tangent sur toute la hauteur, le bout à la profondeur du niveau. Mouvements ``(kind, x, y, z, dy)`` : ``y`` =
  position déroulée du contact (donne A), ``dy`` = décalage Y machine (mm) ; X, Y, Z et A bougent ensemble
  (``gcode_lines``, ``preview``).
- **Finition 3D rotative** (« Rotary parallel » de Fusion) : lignes le long de l'axe, une par angle
  (pas angulaire = pas / rayon maximal de la pièce). Pour chaque angle θ la pièce est tournée de -θ
  autour de l'axe A (seules les facettes au-dessus de l'axe et à portée de la fraise sont gardées) et la
  hauteur de la pointe est calculée par OpenCamLib (``BatchDropCutter``) le long de X : hauteur exacte du
  modèle sous la fraise qui pointe vers l'axe. Niveaux d'ébauche optionnels (passe radiale) depuis le brut.
"""

import math

from ..i18n import Msg, UserError, tr, tr_msg
from ..tools.model import tapered_ball_cutter
from . import wrap as wrapmod

KINDS = {
    "wrap_contour": "Wrapped contour (continuous A axis)",
    "wrap_pocket": "Wrapped pocket (continuous A axis)",
    "rotary3d": "Rotary 3D finishing (continuous A axis)",
}
SIDES = ("outside", "inside", "on")
#: outils du contour et de la poche enroulés (rayon compensé à chaque profondeur : une fraise de rayon constant)
WRAP_TOOLS = ("endmill", "ballend", "bullnose")
#: fraises coniques (V, gravure, chanfrein, conique à bout rond) : la finition 3D rotative les accepte (cône
#: d'OpenCamLib)
CONE_TOOLS = ("vbit", "engrave", "chamfer", "taperedball")
#: écart de discrétisation des contours déroulés (mm)
DEFLECTION = 0.01
#: longueur maximale d'un morceau de passe de paroi radiale (le contact est recalculé à chaque point, mm)
WALL_STEP = 0.5


def _np():
    import numpy

    return numpy


def levels(start, depth, step_down):
    """Profondeurs des passes de ``start`` (0 = surface) à ``depth`` (< start)."""
    if depth >= start - 1e-9:
        raise UserError("wrapped machining: the depth must be below the start (negative, under the surface)")
    if step_down <= 0:
        raise UserError("wrapped machining: the step down must be positive")
    out, z = [], start
    while z > depth + 1e-9:
        z = max(depth, z - step_down)
        out.append(z)
    return out


def _scaled(shape, ky):
    import FreeCAD

    m = FreeCAD.Matrix()
    m.scale(1.0, ky, 1.0)
    return shape.transformGeometry(m) if abs(ky - 1.0) > 1e-12 else shape.copy()


def _faces(wires):
    """Faces planes (îlots compris) des fils fermés du dessin."""
    import Part

    closed = [w for w in wires if w.isClosed()]
    if not closed:
        raise UserError("wrapped pocket: the drawing has no closed contour")
    try:
        face = Part.makeFace(closed, "Part::FaceMakerBullseye")
    except Exception:
        face = Part.Compound([Part.Face(w) for w in closed])
    return face


def _offset_wires(shape, distance):
    """Fils décalés de ``distance`` (positif = vers l'extérieur) ; [] si plus rien."""
    if abs(distance) < 1e-9:
        return list(shape.Wires) if shape.Faces else list(shape.Wires)
    try:
        off = shape.makeOffset2D(distance, 0, False, False, False)
    except Exception:
        return []
    if off.isNull():
        return []
    return list(off.Wires)


def _polyline(wire, ky_back):
    """Points (x, y déroulé) d'un fil du plan réel, ramené au repère déroulé (Y / ky)."""
    pts = wire.discretize(Deflection=DEFLECTION)
    return [(p.x, p.y * ky_back) for p in pts]


def _ring_moves(rings, z, safe_z, link_ok):
    """Mouvements d'anneaux ``[(x, y)]`` ou ``[(x, y, dy)]`` (passe de paroi radiale) à la profondeur ``z``."""
    moves, prev = [], None
    for pts in rings:
        if len(pts) < 2:
            continue
        x0, y0 = pts[0][:2]
        if prev is None or not link_ok(prev[:2], (x0, y0)):
            if prev is not None:
                moves.append(("rapid", prev[0], prev[1], safe_z) + tuple(prev[2:]))
            moves.append(("rapid", x0, y0, safe_z) + tuple(pts[0][2:]))
            moves.append(("plunge", x0, y0, z) + tuple(pts[0][2:]))
        else:
            moves.append(("cut", x0, y0, z) + tuple(pts[0][2:]))
        moves.extend(("cut", p[0], p[1], z) + tuple(p[2:]) for p in pts[1:])
        prev = pts[-1]
    if prev is not None:
        moves.append(("rapid", prev[0], prev[1], safe_z) + tuple(prev[2:]))
    return moves


def _nearest(points, polylines):
    """Point le plus proche de chaque point ``(n, 2)`` sur des polylignes ``[(m, 2)]`` : tableau ``(n, 2)``."""
    np = _np()
    A = np.vstack([p[:-1] for p in polylines])
    D = np.vstack([p[1:] for p in polylines]) - A
    L2 = np.maximum((D * D).sum(axis=1), 1e-18)
    out = np.empty_like(points)
    for k in range(0, len(points), 256):
        P = points[k:k + 256]
        t = np.clip(((P[:, None, :] - A[None]) * D[None]).sum(axis=2) / L2[None], 0.0, 1.0)
        Q = A[None] + t[:, :, None] * D[None]
        d2 = ((Q - P[:, None, :]) ** 2).sum(axis=2)
        out[k:k + 256] = Q[np.arange(len(P)), d2.argmin(axis=1)]
    return out


def _wall_rings(real, distance, k):
    """Passes de paroi radiale autour de ``real`` (face du plan réel au rayon du niveau) : anneaux
    ``[(x, y déroulé du contact, dy)]`` ; [] si la fraise ne passe pas.

    Le centre de la fraise suit le décalage de ``distance`` (rayon d'outil, signé) dans le plan réel ; pour chaque
    point, le contact sur la paroi est le point le plus proche du dessin. A amène le contact au sommet, X et Y
    portent le décalage (normale à la paroi). Chaque segment du décalage prend ses contacts de son côté : à un
    angle rentrant, la fraise pivote sur place d'une paroi à l'autre."""
    np = _np()
    offset = _offset_wires(real, distance)
    if not offset:
        return []
    bounds = [np.array([(p.x, p.y) for p in w.discretize(Deflection=DEFLECTION)], dtype=float) for w in real.Wires]
    rings = []
    for wire in offset:
        q = np.array([(p.x, p.y) for p in wire.discretize(Deflection=DEFLECTION)], dtype=float)
        pts, probes = [], []
        for a, b in zip(q[:-1], q[1:]):
            length = float(np.hypot(*(b - a)))
            if length < 1e-9:
                continue
            n = max(1, int(math.ceil(length / WALL_STEP)))
            eps = min(1e-4, length / 4.0) / length
            for f in np.linspace(0.0, 1.0, n + 1):
                pts.append(a + (b - a) * f)
                probes.append(a + (b - a) * min(max(f, eps), 1.0 - eps))  # contact du côté de ce segment
        if len(pts) < 2:
            continue
        pts, contact = np.array(pts), _nearest(np.array(probes), bounds)
        ring = []
        for (x, t), (_cx, ct) in zip(pts.tolist(), contact.tolist()):
            p = (x, ct / k, t - ct)
            if not ring or max(abs(p[0] - ring[-1][0]), abs(p[1] - ring[-1][1]), abs(p[2] - ring[-1][2])) > 1e-9:
                ring.append(p)
        rings.append(ring)
    return rings


def _by_angle(shapes):
    """Zones du dessin dans l'ordre de A (Y déroulé croissant, puis X)."""
    return sorted(shapes, key=lambda s: (round(s.BoundBox.YMin, 6), round(s.BoundBox.XMin, 6)))


def contour_moves(wires, radius, tool_radius, side, depth, step_down, safe_z, start=0.0, radial_walls=False):
    """Contour enroulé : fil décalé du rayon d'outil au rayon de chaque niveau (côté extérieur / intérieur /
    sur le trait). ``radial_walls`` : contours fermés suivis avec le décalage Y (paroi radiale, fraise plate).
    Chaque contour est fait à toutes ses profondeurs avant le suivant, dans l'ordre de A (pas d'aller-retour de A
    entre deux dessins à chaque niveau)."""
    if side not in SIDES:
        raise UserError("wrapped contour: unknown side {side}", side=side)
    import Part

    distance = tool_radius if side == "outside" else -tool_radius
    moves = []
    for wire in _by_angle(wires):
        for z in levels(start, depth, step_down):
            k = (radius + z) / radius  # longueur d'arc réelle au rayon de coupe / longueur déroulée
            real = _scaled(wire, k)
            if side != "on" and not wire.isClosed():
                # un fil ouvert n'a ni intérieur ni extérieur : le suivre sur le trait couperait du côté à garder
                raise UserError("wrapped contour: the drawing has an open contour: choose the side On the line to follow it, or close it")  # noqa: E501
            if side == "on":
                # forme mise à l'échelle (``transformGeometry`` rend un Part.Shape, sans ``discretize``) : ses fils
                rings = [_polyline(w, 1.0 / k) for w in real.Wires]
            elif radial_walls:
                rings = _wall_rings(Part.Face(real), distance, k)
                if not rings:
                    raise UserError("wrapped contour: the tool does not fit inside a contour of the drawing")
            else:
                offset = _offset_wires(Part.Face(real), distance)
                if not offset:
                    raise UserError("wrapped contour: the tool does not fit inside a contour of the drawing")
                rings = [_polyline(w, 1.0 / k) for w in offset]
            moves += _ring_moves(rings, z, safe_z, lambda a, b: False)
    return moves


#: contours fermés au-delà desquels la poche enroulée est refusée : ses faces (îlots compris) et chacun de ses
#: décalages sont des appels d'OpenCascade d'un seul tenant, ni interrompus ni arrêtables, qui croissent comme le
#: carré du nombre de contours (200 carrés : 0,6 s pour les faces, 0,4 s par décalage ; 1 000 carrés : 14 s)
MAX_POCKET_CONTOURS = 250


def check_pocket_contours(wires, base):
    """Refuse (``wrap.DrawingRefused``) une poche enroulée de plus de ``MAX_POCKET_CONTOURS`` contours fermés."""
    n = sum(1 for w in wires if w.isClosed())
    if n > MAX_POCKET_CONTOURS:
        raise wrapmod.DrawingRefused("{name}: {n} closed contours, more than {max} for a wrapped pocket: split the drawing into several pockets, or use a wrapped contour",  # noqa: E501
                                     name=", ".join(o.Label for o, _s in base if o is not None), n=n,
                                     max=MAX_POCKET_CONTOURS)


def pocket_moves(wires, radius, tool_radius, stepover, depth, step_down, safe_z, start=0.0, radial_walls=False):
    """Poche enroulée : anneaux décalés vers l'intérieur (rayon d'outil puis pas), du centre vers les parois,
    à chaque niveau ; décalages calculés dans le plan réel au rayon du niveau. ``radial_walls`` : à chaque niveau,
    une passe de paroi décalée en Y après le vidage (parois radiales, fraise plate). Chaque zone du dessin (face
    séparée) est vidée à toutes ses profondeurs avant la suivante, dans l'ordre de A ; une zone où la fraise ne
    passe pas est sautée, refus si elle ne passe dans aucune à un niveau."""
    if stepover <= 0 or stepover > 2.0 * tool_radius:
        raise UserError("wrapped pocket: the stepover must be between 0 and the tool diameter")
    import Part

    zs = levels(start, depth, step_down)
    fits = [False] * len(zs)
    moves = []
    for zone0 in _by_angle(_faces(wires).Faces):
        for i, z in enumerate(zs):
            k = (radius + z) / radius
            face = _scaled(zone0, k)
            rings, d = [], tool_radius
            limit = _offset_wires(face, -tool_radius)
            if not limit:
                continue
            fits[i] = True
            while True:
                ws = _offset_wires(face, -d)
                if not ws:
                    break
                rings.append([_polyline(w, 1.0 / k) for w in ws])
                d += stepover
            ordered = [ring for group in reversed(rings) for ring in group]  # du centre vers les parois
            zone = Part.Face(Part.Wire(limit[0])) if len(limit) == 1 else None

            def link_ok(a, b, zone=zone, k=k):
                # liaison à la profondeur seulement à l'intérieur de la zone du centre de l'outil (déjà vidée) : le
                # segment entier (trois points ne suffisaient pas près d'un angle rentrant : entaille de 0,09 mm)
                if zone is None:
                    return False
                import FreeCAD

                if math.hypot(b[0] - a[0], (b[1] - a[1]) * k) > 2.0 * stepover:
                    return False
                pa, pb = FreeCAD.Vector(a[0], a[1] * k, 0), FreeCAD.Vector(b[0], b[1] * k, 0)
                if (pa - pb).Length < 1e-9:
                    return zone.isInside(pa, 1e-6, True)
                if not zone.isInside((pa + pb) * 0.5, 1e-6, True):
                    return False
                seg = Part.LineSegment(pa, pb).toShape()
                # le segment ne sort pas de la zone : il ne coupe aucun de ses bords (les bouts y sont posés)
                for w in zone.Wires:
                    for e in w.Edges:
                        d, pts, _info = e.distToShape(seg)
                        if d < 1e-6 and any((q[1] - pa).Length > 1e-4 and (q[1] - pb).Length > 1e-4 for q in pts):
                            return False
                return True
            moves += _ring_moves(ordered, z, safe_z, link_ok)
            if radial_walls:
                moves += _ring_moves(_wall_rings(face, -tool_radius, k), z, safe_z, lambda a, b: False)
    if not all(fits):
        raise UserError("wrapped pocket: the tool does not fit inside the pocket")
    return moves


# -- écriture XYZA (passes de paroi radiale) -------------------------------------------------------------------


def has_y_offset(moves):
    return any(len(m) > 4 and m[4] for m in moves)


def _tip(x, y, z, dy, radius):
    """Pointe de la fraise dans le repère pièce (relatif à l'axe) pour un mouvement déroulé décalé de ``dy`` :
    dans le repère tourné (contact au sommet), pointe en (dy, R + z) ; rotation inverse de l'angle y / R."""
    phi, h = y / radius, radius + z
    c, s = math.cos(phi), math.sin(phi)
    return x, dy * c + h * s, -dy * s + h * c


def gcode_lines(moves, radius, center, sign, feed, plunge_feed, max_a_rate=None, stats=None, precision=4):
    """Lignes G-code d'un parcours enroulé ; mouvements avec décalage Y (parois radiales) : X, Y, Z et A
    ensemble en G93, F = avance / déplacement de la pointe sur la pièce. Sans décalage : ``wrap.wrap_moves``
    (même sortie qu'avant). ``max_a_rate`` (deg/min) : coupes ralenties pour que A ne la dépasse pas, comptées
    dans ``stats`` (``wrap.bounded_inverse_feed``, ``precision`` : décimales du post-processeur) ; pivot sur place
    d'une paroi radiale : la pointe bouge à peine, A tourne."""
    stats = {} if stats is None else stats
    if not has_y_offset(moves):
        return wrapmod.wrap_moves(moves, radius, center, sign, feed, plunge_feed, max_a_rate, stats, precision)
    if radius <= 0:
        raise UserError("wrapping radius must be positive")
    cy, cz = center

    def machine(x, y, z, dy):
        return "X%.4f Y%.4f A%.4f" % (x, cy + dy, sign * math.degrees(y / radius)), "Z%.4f" % (cz + radius + z)

    def a_of(y):
        return float("%.4f" % (sign * math.degrees(y / radius)))

    lines, prev, inverse = ["G94"], None, False
    for m in moves:
        kind, x, y, z = m[:4]
        dy = m[4] if len(m) > 4 else 0.0
        if prev is None:
            # entrée : monter au plan de sécurité avant de tourner / translater
            lines += ["G0 %s" % machine(x, y, max(z, 0.0), dy)[1], "G0 %s" % machine(x, y, z, dy)[0]]
            if z < 0:
                lines.append("G0 %s" % machine(x, y, z, dy)[1])
            prev, last_a = (x, y, z, dy), a_of(y)
            continue
        if kind == "rapid":
            if inverse:
                lines.append("G94")
                inverse = False
            xya, zw = machine(x, y, z, dy)
            lines += ["G0 %s" % zw, "G0 %s" % xya] if z > prev[2] else ["G0 %s" % xya, "G0 %s" % zw]
            prev, last_a = (x, y, z, dy), a_of(y)
            continue
        if feed <= 0 or plunge_feed <= 0:
            raise UserError("wrapping needs positive feeds")
        rate = plunge_feed if kind == "plunge" else feed
        if not inverse:
            lines.append("G93")
            inverse = True
        px, py, pz, pdy = prev
        a, b = _tip(px, py, pz, pdy, radius), _tip(x, y, z, dy, radius)
        n = max(1, int(math.ceil(max(math.dist(a, b) / wrapmod.MAX_SEGMENT_MM,
                                     math.degrees(abs(y - py) / radius) / wrapmod.MAX_SEGMENT_DEG, 1e-9))))
        last, last_top = a, _tip(px, py, 0.0, pdy, radius)
        for i in range(1, n + 1):
            t = float(i) / n
            q = (px + (x - px) * t, py + (y - py) * t, pz + (z - pz) * t, pdy + (dy - pdy) * t)
            tip, top = _tip(q[0], q[1], q[2], q[3], radius), _tip(q[0], q[1], 0.0, q[3], radius)
            # pivot sur place (angle rentrant) : la pointe bouge à peine, l'axe de la fraise à la surface du brut
            # bouge (un quart de ce déplacement, pour ne pas lancer A à sa vitesse maximale)
            length = max(math.dist(tip, last), 0.25 * math.dist(top, last_top), 1e-3)
            last, last_top = tip, top
            xya, zw = machine(*q)
            a = a_of(q[1])
            f = wrapmod.bounded_inverse_feed(rate / length, a, last_a, max_a_rate, stats, length, precision)
            lines.append("G1 %s %s F%.4f" % (xya, zw, f))
            last_a = a
        prev = (x, y, z, dy)
    if inverse:
        lines.append("G94")
    return lines


#: points au-delà desquels l'aperçu 3D est allégé : son affichage est un seul appel de la vue 3D de FreeCAD, 1 s
#: pour les 190 000 points de la finition de la figurine, 9 s avec l'ébauche (passe radiale 2 mm)
MAX_PREVIEW_POINTS = 150000


def thin_preview(polylines, limit=None):
    """Aperçu allégé à ``limit`` points environ : un point sur ``k`` de chaque trait, ses deux bouts gardés (le
    parcours lui-même, son G-code et le contrôle matière ne changent pas). Inchangé sous la limite."""
    limit = MAX_PREVIEW_POINTS if limit is None else limit
    total = sum(len(p) for p in polylines)
    if total <= limit:
        return polylines
    k = -(-total // limit)
    return [p[:-1:k] + [p[-1]] if len(p) > 2 else p for p in polylines]


def preview(moves, radius, center):
    """Trajet de la pointe sur la pièce (repère pièce) pour l'aperçu 3D ; décalages Y compris ; allégé au-delà de
    ``MAX_PREVIEW_POINTS`` points (``thin_preview``)."""
    return thin_preview(_preview(moves, radius, center))


def _preview(moves, radius, center):
    if not has_y_offset(moves):
        return wrapmod.preview_polylines(moves, radius, center)
    import FreeCAD

    cy, cz = center
    out, current, prev = [], [], None
    for m in moves:
        kind, x, y, z = m[:4]
        dy = m[4] if len(m) > 4 else 0.0
        if kind == "rapid" or prev is None:
            if len(current) > 1:
                out.append(current)
            current, steps, prev = [], [1.0], (x, y, z, dy)
        else:
            n = max(1, int(math.ceil(math.degrees(abs(y - prev[1]) / radius) / wrapmod.MAX_SEGMENT_DEG)))
            steps = [float(i) / n for i in range(1, n + 1)]
        for t in steps:
            q = [p + (c - p) * t for p, c in zip(prev, (x, y, z, dy))]
            tx, ty, tz = _tip(q[0], q[1], q[2], q[3], radius)
            current.append(FreeCAD.Vector(tx, cy + ty, cz + tz))
        prev = (x, y, z, dy)
    if len(current) > 1:
        out.append(current)
    return out


# -- finition 3D rotative ---------------------------------------------------------------------------------------


class RotaryModel(object):
    """Pièce triangulée autour de l'axe A (droite parallèle à X passant par ``center``)."""

    def __init__(self, shapes, center, deflection=0.005):
        np = _np()
        from .sim import _mesh_source

        verts, tris = [], []
        for shape in shapes:
            base = sum(len(a) for a in verts)
            # surface d'un maillage (ou son clone) : les triangles du maillage, ceux de ses faces planes ; la
            # triangulation des 578 258 faces de la figurine était un seul appel d'OpenCascade de 50 s
            source = _mesh_source(shape)
            if source is not None:
                verts.append(np.array(source[0], dtype=float))
                tris.append(np.array(source[1], dtype=np.int64) + base)
                continue
            v, f = shape.tessellate(deflection)
            verts.append(np.array([(p.x, p.y, p.z) for p in v], dtype=float))
            tris.append(np.array(f, dtype=np.int64) + base)
        self.v = np.vstack(verts)
        self.f = np.vstack(tris)
        cy, cz = center
        self.y = self.v[:, 1] - cy
        self.z = self.v[:, 2] - cz
        self.r = np.hypot(self.y, self.z)
        self.r_max = float(self.r.max())
        self.x_min, self.x_max = float(self.v[:, 0].min()), float(self.v[:, 0].max())

    def heights(self, theta, xs, cutter, reach):
        """Hauteur de la pointe au-dessus de l'axe (fraise radiale) le long de ``xs`` à l'angle ``theta`` (rad),
        NaN où la fraise ne trouve rien. ``reach`` : demi-largeur de la fraise (facettes gardées)."""
        np = _np()
        from .scallop import ocl_module

        ocl = ocl_module()
        c, s = math.cos(theta), math.sin(theta)
        # point de la pièce à l'angle θ (y = r sin θ, z = r cos θ) amené au sommet (+Z) : rotation de -θ
        yr = self.y * c - self.z * s
        zr = self.y * s + self.z * c
        ty, tz = yr[self.f], zr[self.f]
        keep = (ty.min(axis=1) <= reach) & (ty.max(axis=1) >= -reach) & (tz.max(axis=1) > 0.0)
        if not keep.any():  # aucune facette sous la fraise : OpenCamLib planterait sur une surface vide (T3)
            return np.full(len(xs), np.nan)
        # boule : bord exact ; autres fraises (plate, torique, V) : bord tabulé (V de 12,7 : 535 Mo et 1,6 s par
        # angle sur la figurine sans ce tri, contre 229 Mo et 0,5 s pour la boule)
        ball = type(cutter).__name__ == "BallCutter"
        rise = None if ball else _rise_table(cutter)
        if ball or rise is not None:
            keep &= _above_floor(self.v[:, 0], yr, zr, self.f, keep, tz.max(axis=1), np.asarray(xs, dtype=float),
                                 float(cutter.getRadius()), rise)
        stl = ocl.STLSurf()
        X = self.v[:, 0]
        for a, b, d in self.f[keep].tolist():
            stl.addTriangle(ocl.Triangle(ocl.Point(X[a], yr[a], zr[a]), ocl.Point(X[b], yr[b], zr[b]),
                                         ocl.Point(X[d], yr[d], zr[d])))
        bdc = ocl.BatchDropCutter()
        bdc.setSTL(stl)
        bdc.setCutter(cutter)
        for x in xs.tolist():
            bdc.appendPoint(ocl.CLPoint(x, 0.0, -1.0e6))
        bdc.run()
        z = np.array([p.z for p in bdc.getCLPoints()], dtype=float)
        z[z <= -1.0e6 + 1.0] = np.nan
        # pointe jamais au-delà de l'axe : les facettes entièrement sous l'axe ne sont pas données à OpenCamLib, la
        # fraise y tombait à travers l'axe jusqu'à une facette qui le traverse et entaillait la pièce de l'autre
        # côté (figurine : 12,8 mm). Une facette sous l'axe ne porte la pointe que sous l'axe : à l'axe ou plus
        # haut, la fraise ne la touche pas ; relever la pointe à l'axe donne donc la hauteur exacte avec toutes
        # les facettes, bornée à l'axe.
        np.maximum(z, 0.0, out=z, where=np.isfinite(z))
        return z


#: couples (sommet, point) au-delà desquels le tri des facettes est sauté (environ 150 Mo de tableaux)
MAX_FLOOR_PAIRS = 3000000


#: fraises dont le bord est tabulé (``_rise_table``) : id -> (fraise, table), la fraise gardée (id non réutilisé)
_RISE = {}


def _rise_table(cutter, n=64):
    """Hauteur du bord de la fraise au-dessus de sa pointe en ``n + 1`` distances de 0 au rayon (``_edge_rise``) :
    ``(distances, hauteurs)``. Bords convexes (plate, torique, V) : l'interpolation linéaire ne les sous-estime
    jamais, le plancher de ``_above_floor`` reste sous la vraie hauteur."""
    np = _np()
    hit = _RISE.get(id(cutter))
    if hit is not None and hit[0] is cutter:
        return hit[1]
    R = float(cutter.getRadius())
    ds = np.r_[np.linspace(0.0, R, n, endpoint=False), R * (1.0 - 1e-9)]
    table = (ds, np.array([_edge_rise(cutter, d) for d in ds.tolist()]))
    if not np.isfinite(table[1]).all():
        table = None  # bord introuvable : pas de tri
    while len(_RISE) >= 8:
        _RISE.pop(next(iter(_RISE)))
    _RISE[id(cutter)] = (cutter, table)
    return table


def _above_floor(X, yr, zr, f, keep, tri_zmax, xs, R, rise=None):
    """Facettes gardées qui peuvent porter la fraise (rayon ``R``) en au moins un point de ``xs`` : résultat
    d'OpenCamLib inchangé, surface STL plus petite (finition 3D rotative : la reconstruire facette par facette
    à chaque angle coûtait autant que le calcul). ``rise`` : bord de la fraise (``_rise_table``), boule si None.

    La pointe posée sur une facette est sous le point de contact, donc sous le haut de la facette ; un sommet à
    une distance d < R de l'axe de la fraise la porte au moins à ``z + sqrt(R² - d²) - R``. Une facette dont le
    haut est sous ce plancher en tous les points de sa fenêtre (son étendue en X, élargie de R) ne touche
    jamais la boule la première : elle est écartée."""
    np = _np()
    n = len(xs)
    if n < 2 or np.any(np.diff(xs) < 0):  # fenêtres par ``searchsorted`` : points croissants seulement
        return np.ones(len(f), dtype=bool)
    verts = np.unique(f[keep])
    vx, vy, vz = X[verts], yr[verts], zr[verts]
    near = np.abs(vy) < R
    vx, vy, vz = vx[near], vy[near], vz[near]
    floor = np.full(n + 1, -np.inf)  # case n : borne des fenêtres qui vont jusqu'au bout
    if len(vx):
        half = np.sqrt(R * R - vy * vy)
        lo = np.searchsorted(xs, vx - half, "left")
        hi = np.searchsorted(xs, vx + half, "right")
        counts = hi - lo
        m = int(counts.sum())
        if m > MAX_FLOOR_PAIRS:  # échantillonnage très fin : pas de tri (mémoire), OpenCamLib sur tout
            return np.ones(len(f), dtype=bool)
        if m:
            k = np.repeat(np.arange(len(vx)), counts)
            smp = np.repeat(lo, counts) + (np.arange(m) - np.repeat(np.cumsum(counts) - counts, counts))
            d2 = (xs[smp] - vx[k]) ** 2 + vy[k] ** 2
            if rise is None:
                z = vz[k] + np.sqrt(np.clip(R * R - d2, 0.0, None)) - R
            else:  # bord tabulé : marge pour l'interpolation près du bord (torique : tangente verticale)
                z = vz[k] - np.interp(np.sqrt(d2), rise[0], rise[1]) - 1e-3
            order = np.argsort(smp, kind="stable")
            ss, zs = smp[order], z[order]
            starts = np.flatnonzero(np.r_[True, ss[1:] != ss[:-1]])
            floor[ss[starts]] = np.maximum.reduceat(zs, starts)
    out = np.ones(len(f), dtype=bool)
    idx = np.flatnonzero(keep)
    fx = X[f[idx]]
    lo = np.searchsorted(xs, fx.min(axis=1) - R, "left")
    hi = np.searchsorted(xs, fx.max(axis=1) + R, "right")
    some = hi > lo
    # plancher le plus bas de chaque fenêtre [lo, hi) : minimum par tranches (``reduceat`` sur les bornes)
    lowest = np.full(len(idx), -np.inf)
    if some.any():
        bounds = np.stack([lo[some], hi[some]], axis=1).ravel()
        lowest[some] = np.minimum.reduceat(floor, bounds)[::2]
    out[idx] = ~some | (tri_zmax[idx] >= lowest - 1e-9)
    return out


#: pente (dz / déplacement) au-delà de laquelle deux points voisins d'une passe sont reliés par une marche
STEEP_SLOPE = 2.0


def _stairs(run):
    """Points d'une passe ``[(x, y, z)]`` avec une marche entre deux voisins très écartés en hauteur.

    Au bord d'une paroi (poche, épaulement), un point est sur l'arête (fraise posée sur le bord) et le suivant au
    pied de la paroi : la droite qui les relie entre dans l'arête. La marche reste à la plus haute des deux
    hauteurs jusqu'au-dessus de l'autre point, puis descend (ou monte) seule : entre deux points voisins, la
    surface ne dépasse pas la plus haute des deux de plus que la flèche d'une boule sur l'écart (< 0,003 mm à
    0,25 mm)."""
    out = run[:1]
    for b in run[1:]:
        a = out[-1]
        if abs(b[2] - a[2]) > STEEP_SLOPE * math.hypot(b[0] - a[0], b[1] - a[1]) > 0.0:
            out.append((b[0], b[1], a[2]) if a[2] > b[2] else (a[0], a[1], b[2]))
        out.append(b)
    return out


def _edge_rise(cutter, d):
    """Hauteur du bord de la fraise au-dessus de sa pointe à la distance ``d`` de son axe (fraise posée par
    OpenCamLib sur une arête à ``d``) : ce qu'une arête entre deux lignes voisines peut dépasser leurs hauteurs."""
    from .scallop import ocl_module

    ocl = ocl_module()
    stl = ocl.STLSurf()
    stl.addTriangle(ocl.Triangle(ocl.Point(-1.0, d, 0.0), ocl.Point(1.0, d, 0.0), ocl.Point(0.0, d + 1e-3, 0.0)))
    bdc = ocl.BatchDropCutter()
    bdc.setSTL(stl)
    bdc.setCutter(cutter)
    bdc.appendPoint(ocl.CLPoint(0.0, 0.0, -1.0e6))
    bdc.run()
    z = bdc.getCLPoints()[0].z
    return max(0.0, -z) if z > -1.0e6 + 1.0 else float("inf")


def _heights(model, jobs, cutter, reach, spec):
    """Hauteurs ``model.heights`` de chaque ``(theta, xs)`` : dans des processus à part quand ``spec`` (description
    de ``cutter``) est donnée et que le calcul est assez gros (``parallel_rotary``), sinon ici, angle par angle."""
    if spec is not None:
        from . import parallel_rotary

        if parallel_rotary.wanted(model, jobs):
            out = parallel_rotary.heights(model, jobs, spec, reach)
            if out is not None:
                return out
    return [model.heights(theta, xs, cutter, reach) for theta, xs in jobs]


def rotary_moves(model, stock_radius, cutter, tool_radius, stepover, sample, safe_z, step_down=0.0, leave=0.0,
                 x_range=None, spiral=False, spec=None):
    """Lignes le long de l'axe (aller-retour), une par angle, en repère déroulé ; niveaux d'ébauche depuis le
    brut si ``step_down`` > 0 (pointe jamais sous ``max(modèle, niveau)``) ; ``leave`` : surépaisseur des niveaux
    d'ébauche, et de la finition seulement sans ébauche (``step_down`` = 0 : finition laissant une surépaisseur).
    Un niveau sur deux est parcouru à l'envers (dernière ligne en premier) : A ne refait pas un tour à chaque niveau.

    ``spiral`` : une hélice continue (A tourne sans arrêt, X avance de ``stepover`` par tour ; un tour à X constant
    à chaque bout) au lieu des lignes : pas de remontée ni de rapide entre deux passes, A sur plusieurs tours.

    Liaisons (lignes) : d'une passe à la suivante sur la même ligne, ou à la ligne voisine au même X, la fraise ne
    remonte qu'à 1 mm au-dessus de la matière connue (hauteurs déjà calculées des deux lignes sous la fraise, haut
    du niveau précédent, surépaisseur d'ébauche) plus ce que le bord de la fraise peut perdre entre deux points
    calculés ; sinon au plan de sécurité. Ligne voisine : seulement si l'écart des lignes au rayon du brut ne
    dépasse pas le rayon de l'outil (sinon les niveaux précédents laissent du brut entre les lignes)."""
    np = _np()
    if stepover <= 0 or sample <= 0:
        raise UserError("rotary finishing: the stepover and the sample interval must be positive")
    x0, x1 = x_range or (model.x_min, model.x_max)
    reach = tool_radius + 0.5
    if spiral:
        # point i : u = i / n_a tours, angle 2 pi u, X = x0 + pas (u - 1) borné à [x0, x1]
        n_a = max(8, int(math.ceil(2.0 * math.pi * model.r_max / sample)))
        turns = int(math.ceil((x1 - x0) / stepover)) + 2
        u = np.arange(turns * n_a + 1) / float(n_a)
        xs = np.clip(x0 + stepover * (u - 1.0), x0, x1)
        ys = u * (2.0 * math.pi * stock_radius)
        heights = np.empty(len(u))
        jobs = [(2.0 * math.pi * j / n_a, xs[j::n_a]) for j in range(n_a)]  # une triangulation tournée par angle
        for j, z in enumerate(_heights(model, jobs, cutter, reach, spec)):  # tous les tours à la fois
            heights[j::n_a] = z
        rows = [(xs, ys, heights - stock_radius)]
        info = {"lines": 0, "turns": turns, "samples": len(u)}
        row_dy = None  # pas de liaison entre passes de l'hélice
    else:
        n_x = max(2, int(math.ceil((x1 - x0) / sample)) + 1)
        xs = np.linspace(x0, x1, n_x)
        n_a = max(4, int(math.ceil(2.0 * math.pi * model.r_max / stepover)))
        thetas = np.arange(n_a) * (2.0 * math.pi / n_a)
        # repère déroulé : 0 = surface du brut ; surépaisseur ajoutée par niveau
        rows = []
        all_z = _heights(model, [(t, xs) for t in thetas], cutter, reach, spec)
        for k, t in enumerate(thetas):
            z = all_z[k] - stock_radius
            order = slice(None) if k % 2 == 0 else slice(None, None, -1)
            rows.append((xs[order], np.full(n_x, t * stock_radius), z[order]))
        info = {"lines": n_a, "samples": n_x}
        row_dy = 2.0 * math.pi * stock_radius / n_a  # écart des lignes voisines au rayon du brut
        rise = _rise_table(cutter)
        if rise is None:
            row_dy = None
        else:
            def rise_at(d):
                return float(np.interp(d, rise[0], rise[1])) + 1e-3 if d < tool_radius else float("inf")

            along = rise_at(sample / 2.0)  # bord de la fraise entre deux points d'une ligne
            across = rise_at(math.hypot(sample / 2.0, row_dy / 2.0))  # entre deux lignes voisines
            near = row_dy <= tool_radius  # pas de brut laissé entre deux lignes voisines
            window = tool_radius + sample
    floors = []
    if step_down > 0:
        z = 0.0
        finite = [r[2][np.isfinite(r[2])] + leave for r in rows]
        # jusqu'à la matière réelle seulement : la pointe la plus basse de la pièce, jamais sous l'axe
        low = max(min([float(f.min()) for f in finite if len(f)] or [-stock_radius]), -stock_radius)
        while z - step_down > low + 1e-9:
            z -= step_down
            floors.append(z)
        if leave > 1e-9 and z > low + 1e-9:  # dernière ébauche à la surépaisseur : la finition n'enlève qu'elle
            floors.append(low)
    floors.append(None)  # finition : la surface (surépaisseur seulement sans ébauche)
    finish_leave = 0.0 if step_down > 0 else leave
    moves, top, last, engaged = [], 0.0, None, 0.0
    for level, floor in enumerate(floors):
        level_leave = leave if floor is not None else finish_leave
        above = leave - level_leave  # surépaisseur d'ébauche restée au-dessus des hauteurs de ce niveau
        # un niveau sur deux à l'envers (lignes de la dernière à la première, chacune retournée ; hélice retournée) :
        # le niveau suivant repart d'où le précédent s'arrête, A ne revient pas en arrière d'un tour
        seq = rows if level % 2 == 0 else [(xr[::-1], yr[::-1], g[::-1]) for xr, yr, g in reversed(rows)]
        for r, (xr, yr, base) in enumerate(seq):
            grid = base + level_leave
            zz = grid if floor is None else np.where(np.isfinite(grid), np.maximum(grid, floor), floor)
            run, start = [], None
            for i in list(range(len(zz))) + [None]:
                if i is not None and np.isfinite(zz[i]) and zz[i] < top + 1e-9 + (0 if floor is not None else 1e9):
                    if not run:
                        start = i
                    run.append((float(xr[i]), float(yr[i]), float(zz[i])))
                    continue
                # ébauche : un point seul est usiné aussi (plongée), sinon le niveau suivant le croirait enlevé
                if len(run) >= (2 if floor is None else 1):
                    xa, ya, za = run[0]
                    link = None
                    if last is not None and row_dy is not None:
                        lx, ly, lz, l_level, l_row, l_end, l_xr, l_zz = last
                        if (l_level, l_row) == (level, r):  # même ligne : par-dessus les points sautés
                            skipped = zz[l_end + 1:start]
                            hi = float(np.max(skipped[np.isfinite(skipped)])) if np.isfinite(skipped).any() else top
                            link = max(lz, za, top, hi) + along
                        elif abs(xa - lx) < 1e-9 and abs(ya - ly) <= row_dy + 1e-9 and (near or top == 0.0):
                            # ligne voisine au même X : hauteurs des deux lignes sous la fraise
                            link = max(lz, za, top, _window_max(l_xr, l_zz, xa, window),
                                       _window_max(xr, zz, xa, window)) + across
                    if link is not None and link + above + 1.0 < safe_z:
                        h = link + above + 1.0
                        moves += [("rapid", lx, ly, h), ("rapid", xa, ya, h), ("plunge", xa, ya, za)]
                    else:
                        if last is not None:
                            moves.append(("rapid", last[0], last[1], safe_z))
                        moves.append(("rapid", xa, ya, safe_z))
                        moves.append(("rapid", xa, ya, min(safe_z, max(za + above, top) + 1.0)))
                        moves.append(("plunge", xa, ya, za))
                    moves.extend(("cut", xv, yv, zv) for xv, yv, zv in _stairs(run)[1:])
                    engaged = max(engaged, top - min(p[2] for p in run), above)
                    last = run[-1] + (level, r, i - 1 if i is not None else len(zz) - 1, xr, zz)
                run = []
        if floor is not None:
            top = floor
    if last is not None:
        moves.append(("rapid", last[0], last[1], safe_z))
    # profondeur de coupe la plus grande sous la matière restante (surface du brut, niveau précédent)
    info.update(levels=len(floors), r_max=model.r_max, engagement=engaged)
    check_tip_above_axis(moves, stock_radius)
    return moves, info


def _window_max(xr, zz, x, half):
    """Hauteur la plus haute (connue) de ``zz`` à moins de ``half`` de ``x`` ; -inf si aucune."""
    np = _np()
    sel = (np.abs(xr - x) <= half) & np.isfinite(zz)
    return float(zz[sel].max()) if sel.any() else -float("inf")


def check_tip_above_axis(moves, stock_radius):
    """Contrôle final de la finition 3D rotative : refuse (``UserError``) un parcours dont la pointe passe sous
    l'axe A (au-delà de l'axe, la fraise entre dans la pièce de l'autre côté) ou dont une hauteur est inconnue."""
    for m in moves:
        z = m[3]
        if m[0] != "rapid" and not (z >= -stock_radius - 1e-6):
            raise UserError("rotary finishing: the tool tip would go {d:.2f} mm past the A axis (X {x:.2f}): toolpath refused, it would cut into the other side of the part",  # noqa: E501
                            d=-(stock_radius + z) if z == z else float("nan"), x=m[1])


def cutter_spec(tool):
    """Description de la fraise OpenCamLib d'un outil de la bibliothèque (plate, boule, torique, conique), à
    passer aux processus de calcul : ``(description, rayon)``."""
    g = tool.geometry
    length = max(g.flute_length or 0.0, 4.0 * g.diameter)
    if tool.tool_type == "ballend":
        return ("drop", g.diameter, g.diameter / 2.0, length), g.diameter / 2.0
    if tool.tool_type == "bullnose" and g.corner_radius:
        return ("drop", g.diameter, g.corner_radius, length), g.diameter / 2.0
    if tool.tool_type in ("endmill",):
        return ("cyl", g.diameter, length), g.diameter / 2.0
    if tool.tool_type == "taperedball":  # boule tangente au cône
        ball, top, half = tapered_ball_cutter(g)
        if half <= 1e-6 or top <= ball + 1e-6:
            return ("drop", ball, ball / 2.0, length), ball / 2.0
        return ("ballcone", ball, top, math.radians(half)), top / 2.0
    if tool.tool_type in CONE_TOOLS and g.tip_included_angle_deg:
        half = math.radians(g.tip_included_angle_deg / 2.0)
        tip = g.tip_diameter or 0.0
        if tip > 1e-6:  # pointe plate : cylindre du bout, cône, puis corps
            return ("cylcone", tip, g.diameter, half), g.diameter / 2.0
        return ("cone", g.diameter, half, length), g.diameter / 2.0
    raise UserError("rotary finishing needs a flat, ball, bull nose or V end mill")


def cutter_from_spec(spec):
    """Fraise OpenCamLib d'une description ``cutter_spec``."""
    from .scallop import make_cutter as ball_or_bull, ocl_module

    kind, args = spec[0], spec[1:]
    if kind == "drop":  # boule ou torique, comme la finition à crête constante
        return ball_or_bull(*args)
    ocl = ocl_module()
    return {"cyl": ocl.CylCutter, "cylcone": ocl.CylConeCutter, "cone": ocl.ConeCutter,
            "ballcone": ocl.BallConeCutter}[kind](*args)


def make_cutter(tool):
    """Fraise OpenCamLib depuis un outil de la bibliothèque (plate, boule, torique, conique) ; (fraise, rayon)."""
    spec, radius = cutter_spec(tool)
    return cutter_from_spec(spec), radius


# -- carte de hauteur radiale (contrôle des tests) ---------------------------------------------------------------


class RadialMap(object):
    """Rayon de la matière restante sur une grille (X, angle) du repère pièce, pour vérifier un parcours
    enroulé : chaque position de la fraise (pointe au rayon ρ, angle θt) abaisse le rayon des rayons qu'elle
    couvre (fraise plate : plan du bout ; boule : sphère)."""

    def __init__(self, x0, x1, t0, t1, radius, res_x=0.1, res_t=None):
        np = _np()
        res_t = res_t or res_x / radius
        self.xs = np.arange(x0 + res_x / 2.0, x1, res_x)
        self.ts = np.arange(t0 + res_t / 2.0, t1, res_t)
        self.r = np.full((len(self.xs), len(self.ts)), float(radius))
        self.res_x, self.res_t = res_x, res_t

    def cut(self, x, theta, rho, kind, tool_radius):
        np = _np()
        rt = tool_radius
        i0, i1 = np.searchsorted(self.xs, [x - rt, x + rt])
        half = math.asin(min(1.0, rt / max(rho, rt))) + 1e-9
        j0, j1 = np.searchsorted(self.ts, [theta - half, theta + half])
        if i0 >= i1 or j0 >= j1:
            return
        dx = (self.xs[i0:i1] - x)[:, None]
        d = (self.ts[j0:j1] - theta)[None, :]
        if kind == "ball":
            cc = rho + rt
            b = cc * np.cos(d)
            disc = b * b - (cc * cc + dx * dx - rt * rt)
            r = np.where(disc >= 0, b - np.sqrt(np.maximum(disc, 0.0)), np.inf)
        else:
            w = np.sqrt(np.maximum(rt * rt - dx * dx, 0.0))
            r = np.where((np.abs(dx) <= rt) & (rho * np.abs(np.tan(d)) <= w), rho / np.cos(d), np.inf)
        sub = self.r[i0:i1, j0:j1]
        np.minimum(sub, r, out=sub)

    def sweep_moves(self, moves, radius, kind, tool_radius, step=None):
        """Balaye les mouvements de coupe déroulés (``(kind, x, y, z)``), interpolés comme la machine (X, A, Z
        linéaires). Les segments loin de la carte sont sautés ; les angles sont ramenés au tour de la carte."""
        step = step or min(self.res_x, self.res_t * radius) / 2.0
        xlo, xhi = self.xs[0] - tool_radius - self.res_x, self.xs[-1] + tool_radius + self.res_x
        tc = (self.ts[0] + self.ts[-1]) / 2.0
        span = (self.ts[-1] - self.ts[0]) / 2.0 + math.asin(min(1.0, tool_radius / (radius / 2.0))) + self.res_t

        def wrapped(theta):
            return tc + (theta - tc + math.pi) % (2.0 * math.pi) - math.pi

        prev = None
        for mk, x, y, z in moves:
            if mk == "rapid":
                prev = (x, y, z)
                continue
            if prev is not None:
                px, py, pz = prev
                t0, t1 = py / radius, y / radius
                w0 = wrapped(t0)
                far_x = max(x, px) < xlo or min(x, px) > xhi
                far_t = abs(w0 - tc) > span + abs(t1 - t0) and abs(wrapped(t1) - tc) > span + abs(t1 - t0)
                if not (far_x or far_t):
                    n = max(1, int(math.ceil(max(abs(x - px), abs(y - py), abs(z - pz)) / step)))
                    for k in range(1, n + 1):
                        t = float(k) / n
                        qx, qz = px + (x - px) * t, pz + (z - pz) * t
                        self.cut(qx, w0 + (t1 - t0) * t, radius + qz, kind, tool_radius)
            prev = (x, y, z)


# -- opérations du projet -------------------------------------------------------------------------------------------


def defaults(kind):
    base = {"start": 0.0, "depth": -1.0, "step_down": 0.5, "safe_margin": 5.0}
    if kind == "wrap_contour":
        base["side"] = "outside"
    elif kind == "wrap_pocket":
        base["stepover"] = 0.4  # fraction du diamètre
    if kind in ("wrap_contour", "wrap_pocket"):
        base["radial_walls"] = False  # projets existants : parcours inchangé ; le dialogue la propose cochée
    elif kind == "rotary3d":
        base = {"stepover": 0.5, "sample": 0.25, "step_down": 0.0, "leave": 0.0, "safe_margin": 5.0, "spiral": False}
    return base


#: finitions 3D rotatives déjà calculées dans la session : clé (pièce, brut, fraise, réglages) -> (étendue de la
#: pièce, mouvements, info). Créer l'opération la calcule, puis « Calculer » du dialogue recalcule toutes les
#: opérations enroulées (``Project.compute``) : sur la figurine, la même finition était calculée deux fois de suite.
_MEMO = {}
MEMO_MAX = 2


def _memo_key(project, op, shapes, center, radius, spec, params):
    """Clé des entrées de la finition 3D rotative : formes de la pièce (même forme OpenCascade, même placement),
    axe, rayon du brut, fraise et réglages ; None si une forme ne se laisse pas identifier (pas de reprise)."""
    import json

    import FreeCAD

    # document fermé : ses entrées partent (une forme d'un autre document pourrait reprendre l'adresse, donc le
    # ``hashCode``, d'une forme libérée)
    try:
        open_docs = {d.Name: getattr(d, "Uid", "") for d in FreeCAD.listDocuments().values()}
    except Exception:
        open_docs = {}
    for k in [k for k in _MEMO if open_docs.get(k[0][0]) != k[0][1]]:
        del _MEMO[k]
    try:
        parts = tuple((s.hashCode(), repr(s.Placement), s.ShapeType) for s in shapes)
    except Exception:
        return None
    return ((project.doc.Name, getattr(project.doc, "Uid", "")), op.Name, parts, tuple(center), float(radius),
            tuple(spec), json.dumps(params, sort_keys=True, default=str))


def generate(project, op):
    """(Re)calcule une opération rotative du projet : G-code G93 dans l'opération « Custom », aperçu 3D."""
    from .indexing import check_machine

    reg = project.registry
    rec = reg[op.Name]
    kind = rec["kind"]
    p = dict(defaults(kind), **rec["params"])
    cy, cz, sign = check_machine(project.machine)
    radius = wrapmod.radius_of_stock(project.job)
    wrapmod.check_stock_axis(project.job, (cy, cz))
    tool = project.library.tool(rec["tool_id"])
    tool_r = tool.geometry.diameter / 2.0
    safe = p["safe_margin"]
    warnings, generated = [], []
    if kind in ("wrap_contour", "wrap_pocket"):
        wrapmod.check_depth(p["depth"], radius)
        base = []
        for name, subs in rec["wrap_base"]:
            obj = project.doc.getObject(name)
            if obj is None:
                raise UserError("wrapped machining {op}: drawing object {name} not found", op=op.Label, name=name)
            base.append((obj, subs))
        wires = wrapmod.drawing_wires(base)
        # contour extérieur : la fraise passe à un rayon du dessin, son bord à deux rayons
        reach_x = 2.0 * tool_r if kind == "wrap_contour" and p.get("side", "outside") == "outside" else tool_r
        warnings += wrapmod.check_layout(wires, radius, wrapmod.stock_x_range(project.job), reach_x)
        rec["drawing_fp"] = wrapmod.drawing_fingerprint(project, rec)
        radial = bool(p.get("radial_walls"))
        if radial and tool.tool_type != "endmill":
            raise UserError("radial walls need a flat end mill (the side of the tool follows the wall)")
        if kind == "wrap_contour":
            moves = contour_moves(wires, radius, tool_r, p["side"], p["depth"], p["step_down"], safe, p["start"],
                                  radial_walls=radial)
        else:
            check_pocket_contours(wires, base)
            moves = pocket_moves(wires, radius, tool_r, p["stepover"] * tool.geometry.diameter, p["depth"],
                                 p["step_down"], safe, p["start"], radial_walls=radial)
    elif kind == "rotary3d":
        shapes = [o.Shape for o in project.job.Model.Group if getattr(o, "Shape", None) is not None]
        spec, tool_r = cutter_spec(tool)
        key = _memo_key(project, op, shapes, (cy, cz), radius, spec, p)
        hit = _MEMO.get(key) if key is not None else None
        if hit is None:
            model = RotaryModel(shapes, (cy, cz))
            extent = (model.r_max, model.x_min, model.x_max)
        else:
            extent = hit[0]
        r_max, x_min, x_max = extent
        if r_max > radius + 1e-6:
            raise UserError("rotary finishing: the part (radius {r:.2f} mm) is larger than the round stock ({s:.2f} mm)",
                            r=r_max, s=radius)
        if p.get("spiral"):
            rot = project.machine.rotary
            turns = math.ceil((x_max - x_min) / p["stepover"]) + 2
            limit = rot.max_deg if sign > 0 else (None if rot.min_deg is None else -rot.min_deg)
            if limit is not None and 360.0 * turns > limit + 1e-6:  # A va de 0 à ± 360° x tours
                raise UserError("rotary finishing: the spiral turns the A axis {t:.0f} times ({d:.0f}°), more than its travel ({a:g}° to {b:g}° in the machine profile): use lines along the axis",  # noqa: E501
                                t=turns, d=360.0 * turns, a=rot.min_deg, b=rot.max_deg)
        if hit is None:
            moves, info = rotary_moves(model, radius, cutter_from_spec(spec), tool_r, p["stepover"], p["sample"], safe,
                                       step_down=p["step_down"], leave=p["leave"], spiral=bool(p.get("spiral")),
                                       spec=spec)
            del model
            if key is not None:
                _MEMO[key] = (extent, moves, dict(info))
                while len(_MEMO) > MEMO_MAX:
                    _MEMO.pop(next(iter(_MEMO)))
        else:
            moves, info = list(hit[1]), dict(hit[2])
        rec["info"] = info
        flute = tool.geometry.flute_length
        if flute and info.get("engagement", 0.0) > flute + 1e-6:
            generated.append(tr_msg(Msg("the tool goes {d:.1f} mm into the material, deeper than its cutting length {f:.1f} mm: set a roughing step down, or rough the part first",  # noqa: E501
                                d=info["engagement"], f=flute)))
    else:
        raise UserError("unknown rotary operation {kind}", kind=kind)
    if not moves:
        raise UserError("{op}: no toolpath (nothing to cut)", op=op.Label)
    values = rec["values"]
    max_a_rate = project.machine.rotary.max_feed_deg_min
    stats = {}
    lines = gcode_lines(moves, radius, (cy, cz), sign, values["feed_mm_min"], values["plunge_feed_mm_min"],
                        max_a_rate, stats, _post_precision(project.machine))
    if stats.get("slowed"):
        generated.append(tr_msg(Msg("A axis max feed {m:.0f} deg/min: the feed is reduced on {n} of {t} cutting moves (down to {f:.0f} mm/min, near the axis)",  # noqa: E501
                            m=max_a_rate, n=stats["slowed"], t=stats["cuts"], f=stats["min_feed"])))
    gcode = wrapmod.path_gcode(lines)
    same = kind == "rotary3d" and hit is not None and list(op.Gcode) == list(gcode)
    if not same:
        op.Gcode = gcode
    shown = project.doc.getObject(op.Name + "_Preview")
    if same and shown is not None:
        # aperçu inchangé (mêmes mouvements) : pas réaffiché, 1 s d'affichage des 190 000 segments de la figurine
        shown.Label = tr("{name} (preview)", name=op.Label)
    else:
        project._wrap_preview(op, preview(moves, radius, (cy, cz)))
    # avertissements du calcul (vitesse de A, longueur de coupe) : gardés traduits (le registre est du JSON, le
    # gabarit d'un ``Msg`` s'y perd) et remplacés à chaque calcul ; ceux du placement : ``store_layout_warnings``
    old = rec.get("generated_warnings", [])
    rec["warnings"] = [w for w in rec.get("warnings", []) if w not in old]
    wrapmod.store_layout_warnings(rec, warnings)
    rec["warnings"] += generated
    rec["generated_warnings"] = generated
    project._save_registry(reg)
    project.doc.recompute()
    return lines, moves


def _post_precision(machine):
    """Décimales du post-processeur (``--precision=N`` de ses arguments ; 3 par défaut, comme le post grbl)."""
    import re

    m = re.search(r"--precision[= ](\d+)", machine.post_processor_args or "")
    return min(4, int(m.group(1))) if m else 3


def add_operation(project, kind, name, assembly_id, preset_id, base=None, params=None):
    """Crée une opération rotative continue (``KINDS``) ; ``base`` : dessin déroulé (contour, poche).

    Retourne ``(op, record)``. Même enregistrement que la gravure enroulée (préfixe ``CAM2027Wrap`` : contrôle
    matière 3 axes sauté, opération sur A)."""
    import FreeCAD
    import Path.Op.Custom as Custom

    from ..tools import bridge
    from .indexing import check_machine, sync

    if kind not in KINDS:
        raise UserError("unknown rotary operation {kind}", kind=kind)
    check_machine(project.machine)
    if kind != "rotary3d" and not base:
        raise UserError("wrapped machining: select the unrolled drawing")
    if kind != "rotary3d":
        wrapmod.check_drawing(base)  # modèle 3D ou dessin démesuré : refusé avant de créer quoi que ce soit
    if kind == "wrap_pocket":
        check_pocket_contours(wrapmod.drawing_wires(base), base)
    wrapmod.allow_job_without_model()  # job sans pièce (brut rond seul) : parcours construit quand même
    job = project.job
    asm, tool, holder = project.library.resolve_assembly(assembly_id)
    if kind == "rotary3d":
        make_cutter(tool)
    elif tool.tool_type not in WRAP_TOOLS:
        raise UserError("wrapped contour and pocket need an end mill (flat, ball or bull nose)")
    preset = tool.preset(preset_id)
    values = preset.resolve(tool)
    toolbit, bit_warnings = bridge.create_toolbit(project.doc, tool, label="%s (T%d)" % (tool.name, asm.output.tool_number))
    tc, _ = bridge.create_tool_controller(project.doc, asm, tool, values, toolbit=toolbit, label="TC: %s" % name)
    job.Proxy.addToolController(tc)
    previous = FreeCAD.ActiveDocument
    FreeCAD.setActiveDocument(project.doc.Name)
    try:
        op = Custom.Create(wrapmod.WRAP_PREFIX, parentJob=job)
    finally:
        if previous is not None and previous.Name != project.doc.Name:
            FreeCAD.setActiveDocument(previous.Name)
    op.Label = name
    op.ToolController = tc
    op.Source = "Text"
    if FreeCAD.GuiUp and op.ViewObject is not None:
        op.ViewObject.Visibility = False  # la vue des parcours ignore A : l'aperçu « (preview) » le remplace
    reg = project.registry
    reg[op.Name] = {
        "kind": kind, "label": name, "order": len(reg), "assembly_id": asm.id, "tool_id": tool.id,
        "holder_id": holder.id if holder else None, "preset_id": preset.id, "values": values,
        "tool_controller": tc.Name, "toolbit": toolbit.Name,
        "params": dict(defaults(kind), **{k: v for k, v in (params or {}).items()}),
        "wrap_base": [[obj.Name, list(subs)] for obj, subs in (base or [])],
        "ignored_params": [], "warnings": bit_warnings, "index_deg": None,
    }
    project._save_registry(reg)
    try:
        generate(project, op)
    except Exception:
        project.remove_operation(op)
        raise
    sync(project)
    project._renumber()
    return op, project.registry[op.Name]


def update_operation(project, op, **params):
    """Nouveaux réglages puis calcul ; s'il échoue, les réglages d'avant sont remis (le parcours n'a pas changé)."""
    reg = project.registry
    old = dict(reg[op.Name]["params"])
    reg[op.Name]["params"].update({k: v for k, v in params.items() if v is not None})
    project._save_registry(reg)
    try:
        return generate(project, op)
    except Exception:
        reg = project.registry
        reg[op.Name]["params"] = old
        project._save_registry(reg)
        raise
