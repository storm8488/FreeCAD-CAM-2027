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
from ..tools.model import tapered_ball_cutter, taper_cutter
from ..tools.vectric_import import ESTIMATED_TAG
from . import flutelimit
from . import meshlod
from . import progress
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
CONE_TOOLS = ("vbit", "engrave", "chamfer", "taperedball", "taper")
#: écart de discrétisation des contours déroulés (mm)
DEFLECTION = 0.01
#: longueur maximale d'un morceau de passe de paroi radiale (le contact est recalculé à chaque point, mm)
WALL_STEP = 0.5
#: passes au plus du contour et de la poche enroulés (100 mm de profondeur par passes de 0,01 mm)
MAX_LEVELS = 10000


def _np():
    import numpy

    return numpy


def levels(start, depth, step_down):
    """Profondeurs des passes de ``start`` (0 = surface) à ``depth`` (< start)."""
    if not (depth < start - 1e-9) or not math.isfinite(depth) or not math.isfinite(start):  # NaN, infini compris
        raise UserError("wrapped machining: the depth must be below the start (negative, under the surface)")
    if not (step_down > 0):
        raise UserError("wrapped machining: the step down must be positive")
    if not math.isfinite((start - depth) / step_down):  # pas infime (1e-320) : nombre de passes infini
        raise UserError("wrapped machining: the passes do not go down with this step down at these depths: check the start and the depth, or raise the step down")  # noqa: E501
    if (start - depth) / step_down > MAX_LEVELS:  # départ démesuré : un million de passes, calcul sans fin
        raise UserError("wrapped machining: {n:.0f} passes from the start to the depth (at most {m}): check the start and the depth, or raise the step down",  # noqa: E501
                        n=math.ceil((start - depth) / step_down), m=MAX_LEVELS)
    out, z = [], start
    while z > depth + 1e-9:
        nz = max(depth, z - step_down)
        if not nz < z or len(out) >= MAX_LEVELS:  # z - pas == z en flottants (profondeurs démesurées)
            raise UserError("wrapped machining: the passes do not go down with this step down at these depths: check the start and the depth, or raise the step down")  # noqa: E501
        z = nz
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
    return [_canonical_start(w) for w in off.Wires]


def _canonical_start(wire):
    """Fil fermé recommencé à l'arête dont le départ a le plus petit (Y, X) : OpenCascade fait commencer le
    décalage d'un contour mis à l'échelle (cercle -> ellipse) sur l'un de ses points de quadrant selon les adresses
    mémoire, et le même projet donnait un G-code différent à chaque calcul. Mêmes arêtes, même sens."""
    import Part

    if not wire.isClosed():
        return wire
    edges = wire.OrderedEdges
    if len(edges) < 2:
        return wire
    i = _start_index([(round(p.y, 6), round(p.x, 6)) for p in (e.firstVertex(True).Point for e in edges)])
    return wire if i == 0 else Part.Wire(edges[i:] + edges[:i])


def _start_index(keys):
    """Indice de départ : plus petite clé ; à égalité (contour qui repasse par son point le plus bas), la suite des
    départs qui viennent ensuite départage, quelle que soit l'arête par laquelle le fil commence."""
    low = min(keys)
    return min((i for i, k in enumerate(keys) if k == low), key=lambda i: keys[i:] + keys[:i])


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
    cos, sin, dist, degrees = math.cos, math.sin, math.dist, math.degrees  # boucle de 300 000 points (figurine)
    bounded, emit = wrapmod.bounded_inverse_feed, lines.append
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
            qx, qy, qz, qd = px + (x - px) * t, py + (y - py) * t, pz + (z - pz) * t, pdy + (dy - pdy) * t
            # ``_tip`` de la pointe et du haut (z = 0 : h = radius) en ligne, même angle : mêmes calculs, au bit près
            phi = qy / radius
            c, s = cos(phi), sin(phi)
            h = radius + qz
            tip, top = (qx, qd * c + h * s, -qd * s + h * c), (qx, qd * c + radius * s, -qd * s + radius * c)
            # pivot sur place (angle rentrant) : la pointe bouge à peine, l'axe de la fraise à la surface du brut
            # bouge (un quart de ce déplacement, pour ne pas lancer A à sa vitesse maximale)
            length = max(dist(tip, last), 0.25 * dist(top, last_top), 1e-3)
            last, last_top = tip, top
            a_txt = "%.4f" % (sign * degrees(phi))  # ``machine`` et ``a_of`` : un seul formatage
            a = float(a_txt)
            f = bounded(rate / length, a, last_a, max_a_rate, stats, length, precision)
            emit("G1 X%.4f Y%.4f A%s Z%.4f F%.4f" % (qx, cy + qd, a_txt, cz + radius + qz, f))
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
        px, py, pz, pd = prev
        for t in steps:  # ``_tip`` en ligne : mêmes calculs, au bit près
            qx, qy, qz, qd = px + (x - px) * t, py + (y - py) * t, pz + (z - pz) * t, pd + (dy - pd) * t
            phi, h = qy / radius, radius + qz
            c, s = math.cos(phi), math.sin(phi)
            current.append(FreeCAD.Vector(qx, cy + (qd * c + h * s), cz + (-qd * s + h * c)))
        prev = (x, y, z, dy)
    if len(current) > 1:
        out.append(current)
    return out


# -- finition 3D rotative ---------------------------------------------------------------------------------------


class RotaryModel(object):
    """Pièce triangulée autour de l'axe A (droite parallèle à X passant par ``center``)."""

    #: ``r_within`` : facettes plus larges en X (zones interdites, longues facettes) testées toutes à chaque appel
    R_WITHIN_WIDTH = 2.0

    def __init__(self, shapes, center, deflection=0.005, obstacles=None, mesh_tol=0.0):
        """``obstacles`` : zones interdites ``[(x0, x1, rayon)]`` (mandrin, contre-pointe : ``keepout_zones``),
        cylindres autour de l'axe ajoutés aux facettes : la fraise et ses corps sont posés dessus comme sur la pièce
        (jamais dedans) ; ``r_max``, ``x_min`` et ``x_max`` restent ceux de la pièce.

        ``mesh_tol`` (mm) : un maillage importé est allégé à cet écart près de sa surface (``meshlod``) ; 0 : tel
        quel. ``mesh_info`` : triangles avant / après (None sans allègement).

        ``r_part`` : plus grand rayon des sommets de la vraie pièce (maillage d'origine, avant allègement), celui que
        l'import compare au brut rond ; le maillage allégé peut sortir de quelques centièmes (``r_max`` : figurine
        ajustée à Ø50, 25,01 mm) : le contrôle « la pièce tient dans le brut » se fait sur ``r_part`` [N6 FZ7]."""
        np = _np()
        from . import meshlod
        from .sim import _mesh_source

        verts, tris = [], []
        r_part = 0.0
        self.mesh_info = None
        for shape in shapes:
            base = sum(len(a) for a in verts)
            # surface d'un maillage (ou son clone) : les triangles du maillage, ceux de ses faces planes ; la
            # triangulation des 578 258 faces de la figurine était un seul appel d'OpenCascade de 50 s
            source = _mesh_source(shape)
            if source is not None:
                real = np.asarray(source[0], dtype=float).reshape(-1, 3)
                if len(real):
                    r_part = max(r_part, float(np.hypot(real[:, 1] - center[0], real[:, 2] - center[1]).max()))
                v, f, info = meshlod.for_toolpath(source[0], source[1], mesh_tol)
                if info is not None:
                    prev = self.mesh_info or {"before": 0, "after": 0}
                    self.mesh_info = dict(info, before=prev["before"] + info["before"],
                                          after=prev["after"] + info["after"])
                verts.append(np.array(v, dtype=float))
                tris.append(np.array(f, dtype=np.int64) + base)
                continue
            v, f = shape.tessellate(deflection)
            verts.append(np.array([(p.x, p.y, p.z) for p in v], dtype=float))
            tris.append(np.array(f, dtype=np.int64) + base)
            if len(v):
                r_part = max(r_part, float(np.hypot(verts[-1][:, 1] - center[0], verts[-1][:, 2] - center[1]).max()))
        cy, cz = center
        part = np.vstack(verts)
        r = np.hypot(part[:, 1] - cy, part[:, 2] - cz)
        self.r_max = float(r.max())
        self.r_part = r_part
        self.x_min, self.x_max = float(part[:, 0].min()), float(part[:, 0].max())
        #: zones interdites grossies ``[(x0, x1, rayon)]`` : marge des descentes raides en droite (``_steep_clear``)
        self.obstacles = [tuple(map(float, o)) for o in (obstacles or ())]
        if obstacles:
            import FreeCAD
            import Part

            for x0, x1, radius in obstacles:
                base = sum(len(a) for a in verts)
                cyl = Part.makeCylinder(radius, x1 - x0, FreeCAD.Vector(x0, cy, cz), FreeCAD.Vector(1, 0, 0))
                v, f = cyl.tessellate(0.05)
                verts.append(np.array([(p.x, p.y, p.z) for p in v], dtype=float))
                tris.append(np.array(f, dtype=np.int64) + base)
        self.v = np.vstack(verts)
        self.f = np.vstack(tris)
        self.y = self.v[:, 1] - cy
        self.z = self.v[:, 2] - cz
        self.r = np.hypot(self.y, self.z)

    def heights(self, theta, xs, cutter, reach, dy=0.0, bodies=None):
        """Hauteur de la pointe au-dessus de l'axe (fraise radiale) le long de ``xs`` à l'angle ``theta`` (rad),
        NaN où la fraise ne trouve rien. ``reach`` : demi-largeur de la fraise (facettes gardées).

        ``dy`` : fraise décalée de ``dy`` en Y machine (axe de la fraise parallèle au rayon de l'angle ``theta``, à
        ``dy`` de lui : passes inclinées XYZA) ; la pièce tournée est recentrée sur la fraise (Y - dy), le tri des
        facettes et OpenCamLib ne changent pas. ``dy`` = 0 : mêmes hauteurs qu'avant.

        ``bodies`` : corps au-dessus de la pointe (queue, pince, porte-outil), ``[(rayon, hauteur au-dessus de la
        pointe)]`` : chacun est posé sur la pièce comme une fraise plate de ce rayon, la pointe est relevée s'il
        touche avant elle (hauteur = max des hauteurs). Un corps plus haut que la pièce entière est sauté."""
        np = _np()
        z = self._drop(theta, xs, cutter, reach, dy)
        for radius, above in bodies or ():
            if above >= self._r_all() - 1e-9:  # pointe jamais sous l'axe : ce corps reste au-dessus de la pièce
                continue
            # facettes sous le corps toutes à moins de ``above`` de l'axe : il se poserait pointe sous l'axe (bz <= 0),
            # jamais au-dessus de z (>= 0) ni sur une ligne vide ; même résultat sans son calcul
            if len(xs):
                _yr, _zr, tymin, tymax, tzmax = self._rotated(theta, dy)
                fxmin, fxmax = self._x_spans()
                band = ((tymin <= radius + 0.5) & (tymax >= -radius - 0.5)
                        & (fxmax >= float(np.min(xs)) - radius - 0.5) & (fxmin <= float(np.max(xs)) + radius + 0.5))
                if not band.any() or float(tzmax[band].max()) <= above:
                    continue
            bz = self._drop(theta, xs, _body_cutter(radius), radius + 0.5, dy) - above
            # sans pièce sous la fraise, un corps qui touche la relève quand même (au-dessus de l'axe seulement)
            z = np.where(np.isnan(z), np.where(bz > 0.0, bz, np.nan), np.fmax(z, bz))
        return z

    def _r_all(self):
        """Rayon le plus grand de toutes les facettes (pièce et zones interdites) autour de l'axe."""
        r = getattr(self, "r_all", None)
        if r is None:
            r = self.r_all = float(_np().hypot(self.y, self.z).max())
        return r

    def _x_spans(self):
        """X min et X max de chaque facette (ne dépendent pas de l'angle)."""
        spans = getattr(self, "_xspan", None)
        if spans is None:
            fx = self.v[:, 0][self.f]
            spans = self._xspan = (fx.min(axis=1), fx.max(axis=1))
        return spans

    def r_within(self, x0, x1):
        """Plus grand rayon (distance à l'axe) des facettes (pièce et zones interdites) qui ont un point entre
        X ``x0`` et ``x1`` ; -inf si aucune."""
        np = _np()
        idx = getattr(self, "_rw", None)
        if idx is None:  # facettes étroites triées par X min (tranche par ``searchsorted``), larges à part
            fr = np.hypot(self.y, self.z)[self.f].max(axis=1)
            fxmin, fxmax = self._x_spans()
            wide = ~(fxmax - fxmin <= self.R_WITHIN_WIDTH)
            narrow = np.flatnonzero(~wide)
            narrow = narrow[np.argsort(fxmin[narrow], kind="stable")]
            idx = self._rw = (fxmin[narrow], fxmax[narrow], fr[narrow], fxmin[wide], fxmax[wide], fr[wide])
        nmin, nmax, nfr, wmin, wmax, wfr = idx
        # étroite qui touche [x0, x1] : X min entre x0 - 2 largeurs (marge d'arrondi) et x1 ; même test ensuite
        a = np.searchsorted(nmin, x0 - 2.0 * self.R_WITHIN_WIDTH, "left")
        b = np.searchsorted(nmin, x1, "right")
        best = -float("inf")
        sel = (nmax[a:b] >= x0) & (nmin[a:b] <= x1)
        if sel.any():
            best = float(nfr[a:b][sel].max())
        sel = (wmax >= x0) & (wmin <= x1)
        if sel.any():
            best = max(best, float(wfr[sel].max()))
        return best

    def _rotated(self, theta, dy):
        """Pièce amenée à l'angle ``theta`` (point à θ au sommet, +Z : rotation de -θ) et recentrée sur la fraise
        décalée de ``dy`` : ``(y, z des sommets, y min / y max / z max de chaque facette)``. Le dernier angle est
        gardé : la fraise et ses corps (``heights``) le demandent l'un après l'autre."""
        np = _np()
        key = (float(theta), float(dy))
        hit = getattr(self, "_rot", None)
        if hit is not None and hit[0] == key:
            return hit[1]
        c, s = math.cos(theta), math.sin(theta)
        yr = self.y * c - self.z * s - dy
        zr = self.y * s + self.z * c
        ty, tz = yr[self.f], zr[self.f]
        out = (yr, zr, ty.min(axis=1), ty.max(axis=1), tz.max(axis=1))
        self._rot = (key, out)
        return out

    def _drop(self, theta, xs, cutter, reach, dy=0.0):
        np = _np()
        from .scallop import ocl_module

        ocl = ocl_module()
        yr, zr, tymin, tymax, tzmax = self._rotated(theta, dy)
        keep = (tymin <= reach) & (tymax >= -reach) & (tzmax > 0.0)
        if not keep.any():  # aucune facette sous la fraise : OpenCamLib planterait sur une surface vide (T3)
            return np.full(len(xs), np.nan)
        # boule : bord exact ; autres fraises (plate, torique, V) : bord tabulé (V de 12,7 : 535 Mo et 1,6 s par
        # angle sur la figurine sans ce tri, contre 229 Mo et 0,5 s pour la boule)
        ball = type(cutter).__name__ == "BallCutter"
        rise = None if ball else _rise_table(cutter)
        if ball or rise is not None:
            keep &= _above_floor(self.v[:, 0], yr, zr, self.f, keep, tzmax, np.asarray(xs, dtype=float),
                                 float(cutter.getRadius()), rise)
        stl = ocl.STLSurf()
        X = self.v[:, 0]
        for a, b, d in self.f[keep].tolist():
            stl.addTriangle(ocl.Triangle(ocl.Point(X[a], yr[a], zr[a]), ocl.Point(X[b], yr[b], zr[b]),
                                         ocl.Point(X[d], yr[d], zr[d])))
        bdc = ocl.BatchDropCutter()
        bdc.setSTL(stl)
        bdc.setCutter(cutter)
        for x in np.asarray(xs, dtype=float).tolist():
            bdc.appendPoint(ocl.CLPoint(x, 0.0, -1.0e6))
        bdc.run()
        z = np.array([p.z for p in bdc.getCLPoints()], dtype=float)
        z[z <= -1.0e6 + 1.0] = np.nan
        if isinstance(cutter, (ocl.BallConeCutter, ocl.BullConeCutter, ocl.CylConeCutter)):
            # fraise composée : dropCutter ne regarde plus les sommets ni les arêtes d'une facette dès que son plan
            # relève la fraise, or ici un contact de plan (bord du cône) peut être plus bas qu'une arête de la même
            # facette (pointe dépendant de l'ordre des facettes : cône dans l'arête). Deuxième passe partie de la
            # première hauteur, au-dessus de tous les contacts de plan : sommets et arêtes de toutes les facettes,
            # hauteur = plus haut de tous les contacts.
            bdc = ocl.BatchDropCutter()
            bdc.setSTL(stl)
            bdc.setCutter(cutter)
            for x, h in zip(np.asarray(xs, dtype=float).tolist(), z.tolist()):
                bdc.appendPoint(ocl.CLPoint(x, 0.0, -1.0e6 if math.isnan(h) else h))
            bdc.run()
            z = np.array([p.z for p in bdc.getCLPoints()], dtype=float)
            z[z <= -1.0e6 + 1.0] = np.nan
        # pointe jamais au-delà de l'axe : les facettes entièrement sous l'axe ne sont pas données à OpenCamLib, la
        # fraise y tombait à travers l'axe jusqu'à une facette qui le traverse et entaillait la pièce de l'autre
        # côté (figurine : 12,8 mm). Une facette sous l'axe ne porte la pointe que sous l'axe : à l'axe ou plus
        # haut, la fraise ne la touche pas ; relever la pointe à l'axe donne donc la hauteur exacte avec toutes
        # les facettes, bornée à l'axe. Fraise décalée de dy : même raisonnement (la pointe est le point le plus
        # bas de la fraise) ; la borne devient une distance à l'axe d'au moins |dy|, jamais de l'autre côté du plan
        # horizontal de l'axe.
        np.maximum(z, 0.0, out=z, where=np.isfinite(z))
        return z


#: fraises plates des corps au-dessus de la pointe (``heights(bodies=...)``), par rayon : table de bord gardée
_BODIES = {}


def _body_cutter(radius):
    from .scallop import ocl_module

    key = round(float(radius), 6)
    c = _BODIES.get(key)
    if c is None:
        c = _BODIES[key] = ocl_module().CylCutter(2.0 * key, 1000.0)
    return c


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


def _stairs(run, straight=None):
    """Points d'une passe ``[(x, y, z)]`` avec une marche entre deux voisins très écartés en hauteur.

    Au bord d'une paroi (poche, épaulement), un point est sur l'arête (fraise posée sur le bord) et le suivant au
    pied de la paroi : la droite qui les relie entre dans l'arête. La marche reste à la plus haute des deux
    hauteurs jusqu'au-dessus de l'autre point, puis descend (ou monte) seule : entre deux points voisins, la
    surface ne dépasse pas la plus haute des deux de plus que la flèche d'une boule sur l'écart (< 0,003 mm à
    0,25 mm).

    ``straight`` (un booléen par point) : vrai si la droite qui arrive à ce point a été vérifiée par ``_refine``
    (hauteurs exactes entre ses deux bouts sur la droite, ``detail``) : elle est gardée, sans marche."""
    out = run[:1]
    for k, b in enumerate(run[1:], 1):
        a = out[-1]
        if straight is not None and straight[k]:
            pass
        elif abs(b[2] - a[2]) > STEEP_SLOPE * math.hypot(b[0] - a[0], b[1] - a[1]) > 0.0:
            out.append((b[0], b[1], a[2]) if a[2] > b[2] else (a[0], a[1], b[2]))
        out.append(b)
    return out


def _edge_rise(cutter, d):
    """Hauteur du bord de la fraise au-dessus de sa pointe à la distance ``d`` de son axe (fraise posée par
    OpenCamLib sur une arête à ``d``) : ce qu'une arête entre deux lignes voisines peut dépasser leurs hauteurs."""
    from .scallop import ocl_module

    ocl = ocl_module()
    tri = ocl.Triangle(ocl.Point(-1.0, d, 0.0), ocl.Point(1.0, d, 0.0), ocl.Point(0.0, d + 1e-3, 0.0))
    cl = ocl.CLPoint(0.0, 0.0, -1.0e6)
    # chute directe sur la seule facette : ce que ``BatchDropCutter`` en fait (facette sous la fraise, point dessous),
    # au bit près, sans lancer ses fils à chaque appel (~0,1 s par appel sur une machine chargée, 1 156 appels par
    # finition 4 axes)
    cutter.dropCutter(cl, tri)
    z = cl.z
    return max(0.0, -z) if z > -1.0e6 + 1.0 else float("inf")


def _heights(model, jobs, cutter, reach, spec, bodies=None):
    """Hauteurs ``model.heights`` de chaque ``(theta, xs)`` ou ``(theta, xs, dy)`` : dans des processus à part quand
    ``spec`` (description de ``cutter``) est donnée et que le calcul est assez gros (``parallel_rotary``), sinon
    ici, angle par angle. ``bodies`` : corps au-dessus de la pointe (``RotaryModel.heights``). Carte graphique
    d'abord quand elle est activée (``gpu.runner``, prototype : ``CAM2027_GPU=1``) ; repli ici sinon."""
    from ..gpu import runner as gpu_runner

    out = gpu_runner.rotary_heights(model, jobs, cutter, bodies)
    if out is not None:
        return out
    if spec is not None:
        from . import parallel_rotary

        if parallel_rotary.wanted(model, jobs):
            out = parallel_rotary.heights(model, jobs, spec, reach, bodies=bodies)
            if out is not None:
                return out
    out = []
    progress.ensure_work(len(jobs))
    for j in jobs:
        extra = {"dy": j[2]} if len(j) > 2 and j[2] else {}
        if bodies:
            extra["bodies"] = bodies
        out.append(model.heights(j[0], j[1], cutter, reach, **extra))  # sans décalage ni corps : l'appel d'avant
        progress.step()
    return out


#: entaille tolérée entre deux points calculés d'une passe 4 axes (mm) : au-delà, le point du milieu est inséré
REFINE_TOL = 0.005
#: subdivisions successives au plus (un pas d'échantillon de 0,5 mm descend à 0,03 mm)
REFINE_LEVELS = 4
#: finition 4 axes : matière tolérée au-dessus de la pièce entre deux points calculés d'une passe (mm) ; au-delà le
#: point du milieu est inséré aussi (creux étroit, pied d'une paroi : détail que la droite ne suivait pas)
DETAIL_TOL = 0.01
#: finition 4 axes : niveaux de subdivision où un segment raide (``STEEP_SLOPE``) est toujours coupé en deux avant
#: d'être gardé en droite (une droite raide n'est acceptée qu'avec ses deux bouts, son milieu et ses quarts exacts)
STEEP_SPLIT = 1


def _path_mid(za, zb, dx):
    """Hauteur du parcours au milieu de deux points voisins : droite, ou marche à la plus haute (``_stairs``)."""
    np = _np()
    steep = np.abs(zb - za) > STEEP_SLOPE * dx
    return np.where(steep, np.maximum(za, zb), (za + zb) / 2.0)


#: niveaux de subdivision de ``_refine`` calculés avec la ligne (un appel d'OpenCamLib par ligne coûte surtout sa
#: surface, ~1,4 s par angle sur la figurine, presque pas ses points) ; les niveaux suivants : appels à part
REFINE_PRE = 2


def _dense(xs, depth):
    """``xs`` avec les milieux de ``depth`` subdivisions successives, calculés comme ``_refine`` (``(a + b) / 2``) :
    les X de ``_refine`` jusqu'à ce niveau y sont, bit pour bit ; ``xs`` = résultat[::2 ** depth]."""
    np = _np()
    xs = np.asarray(xs, dtype=float)
    for _k in range(depth):
        if len(xs) < 2:
            break
        out = np.empty(2 * len(xs) - 1)
        out[0::2], out[1::2] = xs, (xs[:-1] + xs[1:]) / 2.0
        xs = out
    return xs


def _heights_pre(model, jobs, cutter, reach, spec, bodies, depth=None):
    """Hauteurs de ``jobs`` (``_heights``) et, du même appel par ligne, celles des milieux des ``depth`` premiers
    niveaux de ``_refine`` : ``(hauteurs aux X des jobs, pré-calcul pour _refine)``. Mêmes hauteurs qu'en appels
    séparés (sur plus de points, le tri des facettes de ``_above_floor`` en garde plus ; OpenCamLib donne les mêmes
    hauteurs)."""
    np = _np()
    depth = REFINE_PRE if depth is None else depth
    dense = [(j[0], _dense(j[1], depth)) + tuple(j[2:]) for j in jobs]
    hd = [np.asarray(h, dtype=float) for h in _heights(model, dense, cutter, reach, spec, bodies)]
    step = 2 ** depth
    hs = [h[::step] if len(j[1]) > 1 else h for j, h in zip(jobs, hd)]
    return hs, ([d[1] for d in dense], hd, depth)


def _refine(model, jobs, hs, cutter, reach, spec, bodies, tol=REFINE_TOL, levels=REFINE_LEVELS, pre=None,
            detail=None):
    """Passes ``jobs`` (``(theta, xs[, dy])``) de hauteurs ``hs`` subdivisées là où le parcours entre deux points
    calculés passerait sous la pièce : hauteur exacte au milieu de chaque segment (deux points connus), insérée si
    elle dépasse le parcours de plus de ``tol`` ; recommencé sur les deux moitiés, ``levels`` fois au plus.
    ``pre`` (``_heights_pre``) : milieux des premiers niveaux déjà calculés, relus au lieu d'être recalculés.
    Retourne ``[(xs, hauteurs)]`` (X croissants).

    ``detail`` (mm, finition) : le parcours suit aussi la pièce par le dessus. Le milieu est inséré quand il est
    plus de ``detail`` sous la droite qui relie les deux bouts (creux entre deux points), ou plus de ``tol``
    au-dessus ; les quarts du segment sont contrôlés de même quand ``pre`` les donne (sans calcul de plus). Un
    segment raide (``STEEP_SLOPE``) est comparé à sa droite, plus à sa marche : coupé d'office aux ``STEEP_SPLIT``
    premiers niveaux, puis gardé en droite si son milieu est dessus (paroi inclinée suivie au lieu de marches de la
    largeur de l'échantillon). Retourne alors ``[(xs, hauteurs, droites)]`` : ``droites[i]`` vrai si la droite qui
    arrive au point ``i`` a été vérifiée (``_stairs`` n'y met pas de marche) ; un segment raide jamais vérifié
    (dernier niveau) garde sa marche, large d'un seizième d'échantillon au plus."""
    np = _np()
    out = [(np.asarray(j[1], dtype=float), np.asarray(h, dtype=float)) for j, h in zip(jobs, hs)]
    ok = [np.zeros(len(xs), dtype=bool) for xs, _h in out] if detail is not None else None
    todo = [None] * len(out)  # None : tous les segments ; sinon indices des segments à vérifier
    for _level in range(levels):
        asks, where = [], []
        for k, (xs, h) in enumerate(out):
            if len(xs) < 2:
                continue
            seg = np.arange(len(xs) - 1) if todo[k] is None else todo[k]
            seg = seg[np.isfinite(h[seg]) & np.isfinite(h[seg + 1])]
            if not len(seg):
                continue
            j = jobs[k]
            asks.append((j[0], (xs[seg] + xs[seg + 1]) / 2.0) + tuple(j[2:]))
            where.append((k, seg))
        if not asks:
            break
        mids = _pre_mids(pre, _level, where, asks) if pre is not None and _level < pre[2] else None
        if mids is None:
            progress.phase("Refining the passes")
            mids = _heights(model, asks, cutter, reach, spec, bodies)
        quarters = detail is not None and pre is not None and _level + 1 < pre[2]
        todo = [np.zeros(0, dtype=int)] * len(out)
        for (k, seg), (_t, xm, *_r), hm in zip(where, asks, mids):
            xs, h = out[k]
            hm = np.asarray(hm, dtype=float)
            dx = xs[seg + 1] - xs[seg]
            if detail is None:
                bad = np.isfinite(hm) & (hm > _path_mid(h[seg], h[seg + 1], dx) + tol)
            else:
                za, dz = h[seg], h[seg + 1] - h[seg]
                known = np.isfinite(hm)
                with np.errstate(invalid="ignore"):
                    off = hm - (za + dz / 2.0)
                    bad = known & ((off > tol) | (off < -detail))
                    if quarters:  # quarts du segment : milieux du niveau suivant, déjà calculés avec la ligne
                        for w, xq in ((0.25, (xs[seg] + xm) / 2.0), (0.75, (xm + xs[seg + 1]) / 2.0)):
                            hq = _pre_at(pre, k, xq)
                            if hq is not None:
                                off = hq - (za + dz * w)
                                bad |= known & np.isfinite(hq) & ((off > tol) | (off < -detail))
                    if _level < STEEP_SPLIT:
                        bad |= known & (np.abs(dz) > STEEP_SLOPE * dx)
                ok[k][seg[known & ~bad] + 1] = True
            if not bad.any():
                continue
            ins = seg[bad] + 1  # inséré avant le point suivant du segment
            xs2, h2 = np.insert(xs, ins, xm[bad]), np.insert(h, ins, hm[bad])
            if ok is not None:
                ok[k] = np.insert(ok[k], ins, False)
            # segments à revoir : les deux moitiés de chaque segment coupé (indices dans le nouveau tableau)
            new_pos = ins + np.arange(len(ins))
            todo[k] = np.unique(np.r_[new_pos - 1, new_pos])
            out[k] = (xs2, h2)
    if ok is not None:
        return [(xs, h, o) for (xs, h), o in zip(out, ok)]
    return out


def _pre_at(pre, k, x):
    """Hauteurs de la ligne ``k`` aux ``x`` lues dans le pré-calcul ``pre`` ; None si un X n'y est pas exactement."""
    np = _np()
    dxs, dhs, _depth = pre
    i = np.searchsorted(dxs[k], x)
    if len(x) and (i.max() >= len(dxs[k]) or not np.array_equal(dxs[k][i], x)):
        return None
    return dhs[k][i]


def _pre_mids(pre, level, where, asks):
    """Hauteurs des milieux ``asks`` lues dans le pré-calcul ``pre`` ; None si un X n'y est pas exactement."""
    np = _np()
    dxs, dhs, _depth = pre
    mids = []
    for (k, _seg), (_t, xm, *_r) in zip(where, asks):
        i = np.searchsorted(dxs[k], xm)
        if len(xm) and (i.max() >= len(dxs[k]) or not np.array_equal(dxs[k][i], xm)):
            return None
        mids.append(dhs[k][i])
    return mids


#: finition depuis une ébauche : matière laissée au-dessus de l'axe (mm) à partir de laquelle un point sans pièce
#: sous la fraise est usiné, pointe sur l'axe (C136)
AIR_LEFT_MIN = 0.1
#: finition sans ébauche : avertissement des zones où le brut reste (aucune pièce sous la fraise, point sauté)
AIR_WARNING = ("Zones not machined (no part under the tool, the stock stays there): {zones}; {n} points: run a "
               "roughing before the finishing")


def rotary_moves(model, stock_radius, cutter, tool_radius, stepover, sample, safe_z, step_down=0.0, leave=0.0,
                 x_range=None, spiral=False, spec=None, bodies=None, finish=True, start=None, refine=False,
                 stock_x=None, flute=None, detail=None):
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
    dépasse pas le rayon de l'outil (sinon les niveaux précédents laissent du brut entre les lignes).

    Vrai 4 axes : ``bodies`` (corps au-dessus de la pointe, ``RotaryModel.heights``) ; ``finish`` = False : niveaux
    d'ébauche seuls, sans la passe de finition ; ``start`` (``RotaryStock``) : matière laissée par une ébauche, la
    finition part de là (liaisons au-dessus de cette matière, engagement mesuré depuis elle). Lignes : ``info``
    reçoit la grille des hauteurs (``grid`` : angles, X, profondeurs déroulées), le dernier niveau d'ébauche
    (``last_floor``) et ce que le bord de la fraise laisse entre deux lignes (``across``, infini si les lignes ne se
    recouvrent pas). ``refine`` : lignes subdivisées là où le parcours passerait sous la pièce (``_refine``) ;
    ``detail`` (mm, avec ``refine``) : aussi là où il resterait plus de ``detail`` au-dessus d'elle, parois raides
    suivies en droites vérifiées au lieu de marches (finition).

    ``stock_x`` (X min, X max du brut, 4 axes) : au-delà des bouts des lignes, le brut n'est pas usiné ; la fraise qui
    s'y avance de son rayon (bout de ligne) passe d'une ligne à l'autre et y redescend au-dessus de la surface du
    brut, puis plonge (entre deux lignes, le bord de la fraise y a laissé du brut jusqu'à la surface).

    ``flute`` (longueur de coupe, mm ; None : pas de borne) : la pointe ne descend jamais plus bas que ``flute`` sous
    la matière restante (surface du brut, niveau précédent, brut donné) ; passe d'ébauche réduite à ``flute``
    (``info["step_down_capped"]``) ; zone laissée dans ``info["flute_limit"]`` (``flutelimit.summarize``)."""
    np = _np()
    if stepover <= 0 or sample <= 0:
        raise UserError("rotary finishing: the stepover and the sample interval must be positive")
    x0, x1 = x_range or (model.x_min, model.x_max)
    near_end = _end_guard(x0, x1, tool_radius, stock_x)
    reach = tool_radius + 0.5
    row_ok = None  # droites vérifiées de chaque ligne (``_refine`` avec ``detail``), dans l'ordre de parcours
    rise_box = []  # bord de la fraise (``_fine_rise``), calculé à la première descente raide près d'une zone
    progress.phase("Radial passes")
    if spiral:
        # point i : u = i / n_a tours, angle 2 pi u, X = x0 + pas (u - 1) borné à [x0, x1]
        n_a = max(8, int(math.ceil(2.0 * math.pi * model.r_max / sample)))
        turns = int(math.ceil((x1 - x0) / stepover)) + 2
        u = np.arange(turns * n_a + 1) / float(n_a)
        xs = np.clip(x0 + stepover * (u - 1.0), x0, x1)
        ys = u * (2.0 * math.pi * stock_radius)
        heights = np.empty(len(u))
        jobs = [(2.0 * math.pi * j / n_a, xs[j::n_a]) for j in range(n_a)]  # une triangulation tournée par angle
        for j, z in enumerate(_heights(model, jobs, cutter, reach, spec, bodies)):  # tous les tours à la fois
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
        if refine:
            all_z, pre = _heights_pre(model, [(t, xs) for t in thetas], cutter, reach, spec, bodies)
            lines = _refine(model, [(t, xs) for t in thetas], all_z, cutter, reach, spec, bodies, pre=pre,
                            detail=detail)
            if detail is not None:
                row_ok = []
        else:
            all_z = _heights(model, [(t, xs) for t in thetas], cutter, reach, spec, bodies)
            lines = [(xs, h) for h in all_z]
        for k, t in enumerate(thetas):
            xk, z = lines[k][0], np.asarray(lines[k][1], dtype=float) - stock_radius
            order = slice(None) if k % 2 == 0 else slice(None, None, -1)
            rows.append((xk[order], np.full(len(xk), t * stock_radius), z[order]))
            if row_ok is not None:
                row_ok.append(lines[k][2] if k % 2 == 0 else _reversed_ok(lines[k][2]))
        info = {"lines": n_a, "samples": n_x, "grid": (thetas, xs, np.array(all_z, dtype=float) - stock_radius)}
        row_dy = 2.0 * math.pi * stock_radius / n_a  # écart des lignes voisines au rayon du brut
        rise = _rise_table(cutter)
        # bord de la fraise entre deux lignes, plus la flèche du brut entre elles ; bord inconnu : un rayon d'outil
        gap = math.hypot(sample / 2.0, row_dy / 2.0)
        # lignes qui ne se recouvrent pas (ou bord inconnu) : brut intact possible entre elles
        info["across"] = float("inf") if rise is None or gap >= tool_radius else (
            stock_radius * (1.0 / math.cos(math.pi / n_a) - 1.0) + float(np.interp(gap, rise[0], rise[1])) + 1e-3)
        if rise is None:
            row_dy = None
        else:
            def rise_at(d):
                return float(np.interp(d, rise[0], rise[1])) + 1e-3 if d < tool_radius else float("inf")

            along = rise_at(sample / 2.0)  # bord de la fraise entre deux points d'une ligne
            across = rise_at(math.hypot(sample / 2.0, row_dy / 2.0))  # entre deux lignes voisines
            near = row_dy <= tool_radius  # pas de brut laissé entre deux lignes voisines
            if stock_x is not None:  # 4 axes : crête entre deux plans de coupe (flèche au rayon du brut)
                across += stock_radius * (1.0 / math.cos(math.pi / n_a) - 1.0)
            window = tool_radius + sample
    if flute and step_down > flute + 1e-9:  # une passe d'ébauche plus haute que la goujure : réduite à elle
        info["step_down_capped"] = float(flute)
        step_down = float(flute)
    clamped = []  # points de finition bornés à la goujure : (X, angle, matière laissée)
    air_left = []  # finition sans ébauche : points sans pièce sous la fraise, brut laissé (X, angle, épaisseur)
    floors = []
    if step_down > 0:
        z = 0.0
        finite = [r[2][np.isfinite(r[2])] + leave for r in rows]
        # jusqu'à la matière réelle seulement : la pointe la plus basse de la pièce, jamais sous l'axe
        low = max(min([float(f.min()) for f in finite if len(f)] or [-stock_radius]), -stock_radius)
        while z - step_down > low + 1e-9:
            z -= step_down
            floors.append(z)
        # dernière ébauche à la surépaisseur (la finition n'enlève qu'elle) ; ébauche seule : jusqu'à la matière
        if (leave > 1e-9 or not finish) and z > low + 1e-9:
            floors.append(low)
    info["last_floor"] = floors[-1] if floors else None
    if finish:
        floors.append(None)  # finition : la surface (surépaisseur seulement sans ébauche)
    finish_leave = 0.0 if step_down > 0 else leave
    # brut donné (ébauche faite) : matière la plus haute restante, au lieu de la surface du brut
    given = start  # (``start`` sert plus bas d'indice de début de passe)
    top0 = 0.0 if given is None or step_down > 0 else given.top(x0 - tool_radius, x1 + tool_radius)
    moves, top, last, engaged = [], top0, None, 0.0
    for level, floor in enumerate(floors):
        level_leave = leave if floor is not None else finish_leave
        above = leave - level_leave  # surépaisseur d'ébauche restée au-dessus des hauteurs de ce niveau
        # un niveau sur deux à l'envers (lignes de la dernière à la première, chacune retournée ; hélice retournée) :
        # le niveau suivant repart d'où le précédent s'arrête, A ne revient pas en arrière d'un tour
        seq = rows if level % 2 == 0 else [(xr[::-1], yr[::-1], g[::-1]) for xr, yr, g in reversed(rows)]
        seq_ok = None
        if row_ok is not None:
            seq_ok = row_ok if level % 2 == 0 else [_reversed_ok(o) for o in reversed(row_ok)]
        for r, (xr, yr, base) in enumerate(seq):
            grid = base + level_leave
            zz = grid if floor is None else np.where(np.isfinite(grid), np.maximum(grid, floor), floor)
            if floor is None and given is not None:
                # fraise sans facette de la pièce sous elle (NaN : rien au-dessus de l'axe, corps compris) : pointe
                # posée sur l'axe là où l'ébauche a laissé de la matière (contre une paroi, un relief que la fraise
                # d'ébauche ne pouvait pas longer) ; avant, le point était sauté et cette matière restait (C136)
                air = ~np.isfinite(zz)
                if air.any():
                    left = given.at(yr / stock_radius, xr)
                    zz = np.where(air & (left > -stock_radius + AIR_LEFT_MIN), -stock_radius, zz)
            elif floor is None and len(floors) == 1:
                # finition depuis le brut entier, sans ébauche : point sans pièce sous la fraise toujours sauté (pas de
                # plongée sur toute la hauteur), le brut y reste : zone notée pour l'avertissement (C136, décision)
                air = ~np.isfinite(zz)
                if air.any():
                    air_left.append((xr[air], yr[air] / stock_radius, np.full(int(air.sum()), top + stock_radius)))
            if flute:  # jamais plus bas que la goujure sous la matière restante
                lim = (given.at(yr / stock_radius, xr) if given is not None and floor is None else top) - flute
                short = np.isfinite(zz) & (zz < lim - 1e-9)
                if short.any():
                    lim = np.broadcast_to(lim, zz.shape)
                    if floor is None:
                        clamped.append((xr[short], yr[short] / stock_radius, (lim - zz)[short]))
                    zz = np.where(short, lim, zz)
            run, start = [], None
            # points usinés et leurs coordonnées tirés du tableau d'un coup (mêmes valeurs qu'élément par élément)
            cut = (np.isfinite(zz) & (zz < top + 1e-9 + (0 if floor is not None else 1e9))).tolist()
            pts = list(zip(xr.tolist(), yr.tolist(), zz.tolist()))
            for i in list(range(len(zz))) + [None]:
                if i is not None and cut[i]:
                    if not run:
                        start = i
                    run.append(pts[i])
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
                        if near_end(xa) or near_end(lx):  # brut des bouts : au-dessus de sa surface
                            h = max(h, min(safe_z, 1.0))
                        moves += [("rapid", lx, ly, h), ("rapid", xa, ya, h), ("plunge", xa, ya, za)]
                    else:
                        if last is not None:
                            moves.append(("rapid", last[0], last[1], safe_z))
                        moves.append(("rapid", xa, ya, safe_z))
                        down = max(za + above, top, 0.0 if near_end(xa) else -float("inf")) + 1.0
                        moves.append(("rapid", xa, ya, min(safe_z, down)))
                        moves.append(("plunge", xa, ya, za))
                    straight = None if seq_ok is None else seq_ok[r][start:start + len(run)].tolist()
                    if straight is not None and getattr(model, "obstacles", None):
                        straight = _steep_clear(run, straight, model.obstacles, cutter, rise_box, stock_radius,
                                                tool_radius)
                    moves.extend(("cut", xv, yv, zv) for xv, yv, zv in _stairs(run, straight)[1:])
                    if given is not None and floor is None:  # depuis le brut donné : sa matière au-dessus du point
                        pr = np.array(run)
                        engaged = max(engaged, float(np.max(given.at(pr[:, 1] / stock_radius, pr[:, 0]) - pr[:, 2])))
                    else:
                        engaged = max(engaged, top - min(p[2] for p in run), above)
                    last = run[-1] + (level, r, i - 1 if i is not None else len(zz) - 1, xr, zz)
                run = []
        if floor is not None:
            top = floor
    if last is not None:
        moves.append(("rapid", last[0], last[1], safe_z))
    # profondeur de coupe la plus grande sous la matière restante (surface du brut, niveau précédent)
    info.update(levels=len(floors), r_max=model.r_max, engagement=engaged)
    if air_left:
        air = flutelimit.summarize(*(np.concatenate(c) for c in zip(*air_left)), flute=0.0)
        if air:
            info["air_left"] = air
    if clamped:
        limit = flutelimit.summarize(*(np.concatenate(c) for c in zip(*clamped)), flute=flute)
        if limit:
            info["flute_limit"] = limit
        if finish and "grid" in info:  # passe radiale bornée : la reprise inclinée part de ce qu'elle a coupé
            thetas, gxs, gz = info["grid"]
            T, X = np.meshgrid(thetas, gxs, indexing="ij")
            glim = (given.at(T, X) if given is not None else np.full(gz.shape, top)) - flute
            info["grid"] = (thetas, gxs, np.where(np.isfinite(gz) & (gz < glim), glim, gz))
    check_tip_above_axis(moves, stock_radius)
    return moves, info


def _steep_clear(run, straight, obstacles, cutter, rise_box, stock_radius, tool_radius):
    """Droites vérifiées ``straight`` (``_stairs``) d'une passe ``run``, sans les descentes raides qui passent à
    moins de ``DIAGONAL_KEEPOUT_EXTRA`` au-dessus d'une zone interdite grossie (``obstacles`` du modèle : mandrin,
    contre-pointe), le long de leur étendue (``_cutter_clear``, vrai bord de la fraise) : celles-là gardent la
    marche d'avant, dont le palier et la descente verticale restent au-dessus de leurs deux bouts posés sur la zone.
    ``rise_box`` : bord de la fraise (``_fine_rise``), calculé une fois ; introuvable : marche partout près d'une
    zone."""
    out = list(straight)
    for k in range(1, len(run)):
        if not out[k]:
            continue
        (xa, ya, za), (xb, yb, zb) = run[k - 1], run[k]
        if abs(zb - za) <= STEEP_SLOPE * math.hypot(xb - xa, yb - ya):
            continue
        for x0, x1, r in obstacles:
            if max(xa, xb) + tool_radius < x0 or min(xa, xb) - tool_radius > x1:
                continue
            if not rise_box:
                rise_box.append(_fine_rise(cutter))
            if rise_box[0] is None or not _cutter_clear(rise_box[0], r + DIAGONAL_KEEPOUT_EXTRA, xa, stock_radius + za,
                                                        xb, stock_radius + zb, 0.0, x0, x1, margin=0.0):
                out[k] = False
                break
    return out


def _reversed_ok(ok):
    """Droites vérifiées (``_refine``) d'une ligne parcourue à l'envers : ``ok[i]`` = droite qui arrive au point i."""
    np = _np()
    return np.r_[False, ok[:0:-1]] if len(ok) else ok


def _end_guard(x0, x1, tool_radius, stock_x):
    """``near_end(x)`` : la fraise en ``x`` s'avance au-delà d'un bout des lignes ``x0..x1`` dans du brut que le
    parcours n'usine pas (``stock_x`` : étendue X du brut ; None : jamais, comme avant le vrai 4 axes)."""
    if stock_x is None:
        return lambda x: False
    lo = stock_x[0] < x0 - 1e-6
    hi = stock_x[1] > x1 + 1e-6

    def near_end(x):
        return (lo and x - x0 < tool_radius + 1e-9) or (hi and x1 - x < tool_radius + 1e-9)

    return near_end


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


# -- vrai 4 axes : ébauche radiale par niveaux, finition radiale + reprise inclinée (X, Y, Z, A) ----------------


class RotaryStock(object):
    """Matière laissée autour de l'axe par une ébauche 4 axes (``rough_moves``), point de départ d'une finition.

    ``z[k, i]`` : profondeur déroulée (0 = surface du brut, négatif dessous) de la matière restante sur la ligne
    radiale d'angle ``thetas[k]`` en ``xs[i]`` ; ``across`` : ce qui peut rester au-dessus entre deux lignes
    voisines (bord de la fraise, flèche du brut). Hors de la grille (au-delà des X de l'ébauche) : surface du brut."""

    def __init__(self, thetas, xs, z, across=0.0, reach=0.0):
        np = _np()
        self.thetas = np.asarray(thetas, dtype=float)
        self.xs = np.asarray(xs, dtype=float)
        self.z = np.minimum(np.asarray(z, dtype=float), 0.0)
        self.across = float(across)
        self.reach = float(reach)  # rayon de la fraise d'ébauche : ses lignes coupent jusque-là au-delà des bouts

    def covers(self, x0, x1):
        """Toute l'étendue X ``x0..x1`` est passée par l'ébauche (sinon du brut intact y reste)."""
        return x0 >= self.xs[0] - self.reach - 1e-9 and x1 <= self.xs[-1] + self.reach + 1e-9

    def top(self, x0=None, x1=None):
        """Profondeur de la matière restante la plus haute (≤ 0) ; 0 (surface du brut) si l'étendue ``x0..x1``
        dépasse celle de l'ébauche."""
        if x0 is not None and not self.covers(x0, x1):
            return 0.0
        return min(0.0, float(self.z.max()) + self.across)

    def at(self, theta, x):
        """Matière restante (profondeur déroulée) aux points ``(theta, x)`` (tableaux) : la plus haute des quatre
        lignes / échantillons qui les entourent, plus ``across`` ; surface du brut (0) hors des X de l'ébauche
        (élargis du rayon de sa fraise : bout de ligne pris)."""
        np = _np()
        theta, x = np.broadcast_arrays(np.asarray(theta, dtype=float), np.asarray(x, dtype=float))
        n_a = len(self.thetas)
        u = np.mod(theta, 2.0 * math.pi) / (2.0 * math.pi / n_a)
        k0 = np.floor(u).astype(int) % n_a
        k1 = (k0 + 1) % n_a
        i1 = np.clip(np.searchsorted(self.xs, x, "left"), 0, len(self.xs) - 1)
        i0 = np.clip(i1 - 1, 0, len(self.xs) - 1)
        out = np.maximum.reduce([self.z[k0, i0], self.z[k0, i1], self.z[k1, i0], self.z[k1, i1]]) + self.across
        outside = (x < self.xs[0] - self.reach - 1e-9) | (x > self.xs[-1] + self.reach + 1e-9)
        return np.where(outside, 0.0, np.minimum(out, 0.0))


def rough_moves(model, stock_radius, cutter, tool_radius, stepover, sample, safe_z, step_down, leave=0.0,
                x_range=None, spec=None, bodies=None, stock_x=None, flute=None):
    """Ébauche 4 axes : niveaux radiaux (lignes le long de l'axe, une par angle) depuis la surface du brut jusqu'à
    la matière (pas sous la pointe la plus basse de la pièce), ``leave`` laissée sur la pièce ; fraise plate ou
    boule (toute fraise d'OpenCamLib). ``bodies`` : queue / pince / porte-outil (``RotaryModel.heights``).

    Retourne ``(moves, info, stock)`` : mouvements déroulés ``(kind, x, y, z)`` (``gcode_lines``), ``info``
    (``levels``, ``engagement``...) et ``stock`` (``RotaryStock``), la matière laissée, à donner à la finition."""
    np = _np()
    if step_down <= 0:
        raise UserError("4-axis roughing: the step down must be positive")
    if leave < 0:
        raise UserError("4-axis roughing: the stock to leave must not be negative")
    moves, info = rotary_moves(model, stock_radius, cutter, tool_radius, stepover, sample, safe_z, step_down=step_down,
                               leave=leave, x_range=x_range, spec=spec, bodies=bodies, finish=False, refine=True,
                               stock_x=stock_x, flute=flute)
    thetas, xs, grid = info.pop("grid")
    floor = info["last_floor"]
    # après tous les niveaux : modèle + surépaisseur, jamais sous le dernier niveau ; rien d'enlevé sans niveau
    if floor is None:
        rest = np.zeros_like(grid)
    else:
        rest = np.where(np.isfinite(grid), np.maximum(grid + leave, floor), floor)
    return _plunge_steps(moves), info, RotaryStock(thetas, xs, rest, info["across"], tool_radius)


#: angle d'inclinaison des passes de reprise par défaut (degrés, de part et d'autre du rayon)
TILT_DEG = 30.0
#: seuil de reprise par défaut (mm) : une passe inclinée n'est gardée que là où sa pointe descend au moins d'autant
#: plus bas que la passe radiale
REST_THRESHOLD = 0.2
#: inclinaison maximale : au-delà, la fraise arrive presque de côté (corps et porte-outil contre la pièce)
MAX_TILT_DEG = 60.0


def finish_moves(model, stock_radius, cutter, tool_radius, stepover, sample, safe_z, tilt_deg=TILT_DEG,
                 rest_threshold=REST_THRESHOLD, start=None, x_range=None, spec=None, bodies=None, tilt=True,
                 stock_x=None, flute=None):
    """Finition 4 axes : passe radiale (lignes le long de l'axe, fraise pointée vers l'axe, X Z A), puis reprise
    inclinée à ± ``tilt_deg`` (X Y Z A en G93) gardée seulement là où elle descend d'au moins ``rest_threshold``
    plus bas que la passe radiale (flancs cachés, creux entre deux reliefs, parois raides). Boule, V, conique à bout
    rond (toute fraise d'OpenCamLib). ``start`` (``RotaryStock`` d'une ébauche) : la finition part de cette matière
    (approches et liaisons au-dessus d'elle, engagement mesuré depuis elle) ; None : brut rond entier.
    ``tilt`` = False : passe radiale seule.

    Retourne ``(moves, info)`` ; mouvements radiaux ``(kind, x, y, z)``, de reprise ``(kind, x, y, z, dy)``
    (``dy`` : décalage Y machine, ``gcode_lines``). ``info`` : celui de la passe radiale, plus ``rest_segments``,
    ``rest_points``, ``rest_depth`` (profondeur la plus grande de la reprise sous la passe radiale), ``tilt_offset``."""
    moves, info = rotary_moves(model, stock_radius, cutter, tool_radius, stepover, sample, safe_z, x_range=x_range,
                               spec=spec, bodies=bodies, start=start, refine=True, stock_x=stock_x, flute=flute,
                               detail=DETAIL_TOL)
    grid = info.pop("grid")
    if tilt:
        xg = grid[1]
        # la reprise inclinée balaye les mêmes X (fraise inclinée : son étendue en X ne change pas)
        top = 0.0 if start is None else start.top(xg[0] - tool_radius, xg[-1] + tool_radius)
        rest, rinfo = tilted_rest_moves(model, stock_radius, cutter, tool_radius, grid, safe_z, tilt_deg,
                                        rest_threshold, top=top, spec=spec, bodies=bodies,
                                        near_end=_end_guard(xg[0], xg[-1], tool_radius, stock_x), flute=flute)
        moves = moves + rest
        if "flute_limit" in rinfo:  # reprise bornée aussi : une seule zone laissée, radiale et inclinée réunies
                rinfo["flute_limit"] = flutelimit.merge(info.get("flute_limit"), rinfo["flute_limit"])
        info.update(rinfo)
        check_tip_above_axis(moves, stock_radius)
    return _plunge_steps(moves, steep=True), info


def _plunge_steps(moves, include_rises=False, steep=False):
    """Use plunge feed for descending stairs, or both axial directions for rotary3d.

    ``steep``: also for a cut that goes down a slope steeper than ``STEEP_SLOPE`` (verified straight line along a
    steep wall, ``_refine`` with ``detail``): it replaces a stair whose descent was made at the plunge feed."""
    out, prev = [], None
    for m in moves:
        if (m[0] == "cut" and prev is not None and prev[0] != "rapid"
                and (m[3] < prev[3] - 1e-9 or (include_rises and m[3] > prev[3] + 1e-9))
                and abs(m[1] - prev[1]) < 1e-12 and abs(m[2] - prev[2]) < 1e-12 and m[4:] == prev[4:]):
            m = ("plunge",) + tuple(m[1:])
        elif (steep and m[0] == "cut" and prev is not None and prev[0] != "rapid" and m[4:] == prev[4:]
                and prev[3] - m[3] > STEEP_SLOPE * math.hypot(m[1] - prev[1], m[2] - prev[2])):
            m = ("plunge",) + tuple(m[1:])
        out.append(m)
        prev = m
    return out


def tilted_rest_moves(model, stock_radius, cutter, tool_radius, grid, safe_z, tilt_deg=TILT_DEG,
                      rest_threshold=REST_THRESHOLD, top=0.0, spec=None, bodies=None, near_end=None, flute=None):
    """Reprise inclinée d'une passe radiale (``grid`` = ``(angles, X, profondeurs)`` de ``rotary_moves``).

    Pour chaque angle ψ de la passe radiale et chaque côté (+ / -) : A tourné à ψ, fraise décalée en Y de
    ``± ρ sin α`` (ρ : rayon moyen de la pointe radiale sur la pièce, α = ``tilt_deg``) : son axe arrive sur un point
    au rayon ρ incliné de α par rapport au rayon. Hauteurs exactes (``RotaryModel.heights`` avec ``dy``, corps
    compris). Un point est gardé si la pointe (repère pièce : angle θ', rayon r') est au moins ``rest_threshold``
    sous la pointe radiale au même angle et au même X ; morceaux de deux points au moins (élargis d'un point de
    chaque côté). Chaque morceau : rapide au plan de sécurité, approche à 1 mm au-dessus de ``top`` (matière la plus
    haute restante ; au-dessus de la surface du brut là où la fraise dépasse un bout des lignes, ``near_end``),
    plongée, coupe, retour au plan de sécurité.

    ``flute`` (longueur de coupe, mm) : un point plus de ``flute`` sous la passe radiale est relevé le long de l'axe
    de la fraise jusqu'à ``flute`` sous elle (abandonné s'il ne peut pas l'être) ; zone laissée dans
    ``info["flute_limit"]``."""
    np = _np()
    if not (0.0 < tilt_deg <= MAX_TILT_DEG):
        raise UserError("4-axis finishing: the tilt angle must be between 0 and {m:g} degrees", m=MAX_TILT_DEG)
    if rest_threshold < 0:
        raise UserError("4-axis finishing: the rest threshold must not be negative")
    progress.phase("Tilted rest pass")
    thetas, xs, zr = grid
    hr = np.asarray(zr, dtype=float) + stock_radius  # pointe radiale au-dessus de l'axe
    finite = hr[np.isfinite(hr)]
    info = {"rest_segments": 0, "rest_points": 0, "rest_depth": 0.0, "tilt_offset": 0.0}
    if not len(finite):
        return [], info
    rho = float(finite.mean())
    D = rho * math.sin(math.radians(tilt_deg))
    info["tilt_offset"] = D
    n_a = len(thetas)
    clamped = []
    jobs = [(float(t), xs, side * D) for side in (1.0, -1.0) for t in thetas]
    hs, pre = _heights_pre(model, jobs, cutter, tool_radius + 0.5, spec, bodies)
    lines = _refine(model, jobs, hs, cutter, tool_radius + 0.5, spec, bodies, pre=pre)
    approach = min(safe_z, top + 1.0)
    rise = _rise_table(cutter)
    blocks = []  # mouvements de chaque ligne
    for j, ((psi, _xs, dy), (xs, h)) in enumerate(zip(jobs, lines)):
        moves = []
        blocks.append(moves)
        c, s = math.cos(psi), math.sin(psi)
        py, pz = dy * c + h * s, -dy * s + h * c  # pointe dans le repère pièce
        k0 = np.floor(np.mod(np.arctan2(py, pz), 2.0 * math.pi) / (2.0 * math.pi / n_a)).astype(int) % n_a
        # pointe radiale la plus basse des deux lignes qui entourent l'angle de la pointe inclinée, interpolée
        # en X (NaN si une ligne est vide) : un point n'est gardé que s'il descend sous les deux
        fi = np.clip((xs - grid[1][0]) / max(grid[1][-1] - grid[1][0], 1e-12) * (len(grid[1]) - 1), 0.0,
                     len(grid[1]) - 1.0)
        i0 = np.minimum(np.floor(fi).astype(int), len(grid[1]) - 2) if len(grid[1]) > 1 else np.zeros(len(xs), int)
        w = fi - i0

        def along(k):
            return hr[k, i0] * (1.0 - w) + hr[k, np.minimum(i0 + 1, len(grid[1]) - 1)] * w

        h_rad = np.minimum(along(k0), along((k0 + 1) % n_a))
        depth = h_rad - np.hypot(py, pz)
        if flute:  # jamais plus de la goujure sous la passe radiale : pointe relevée le long de l'axe de la fraise
            over = np.isfinite(h) & np.isfinite(depth) & (depth > flute + 1e-9)
            if over.any():
                clamped.append((xs[over], np.full(int(over.sum()), psi), depth[over] - flute))
                target = h_rad - flute  # distance à l'axe voulue pour la pointe
                with np.errstate(invalid="ignore"):
                    raised = np.where(target > abs(dy), np.sqrt(np.maximum(target * target - dy * dy, 0.0)), np.nan)
                h = np.where(over, raised, h)
                py, pz = dy * c + h * s, -dy * s + h * c
                depth = np.where(over, flute, depth)
        good = np.isfinite(h) & np.isfinite(depth)
        keep = good & (depth >= rest_threshold)
        if not keep.any():
            continue
        grown = keep.copy()
        grown[1:] |= keep[:-1]
        grown[:-1] |= keep[1:]
        grown &= good
        # lignes d'un côté sur deux parcourues à l'envers : la suivante repart du bout où la précédente s'arrête
        order = list(range(len(xs))) if j % 2 == 0 else list(range(len(xs) - 1, -1, -1))
        y = psi * stock_radius
        run, prev = [], None
        for i in order + [None]:
            if i is not None and grown[i]:
                run.append(i)
                continue
            if len(run) >= 2:
                pts = [(float(xs[q]), y, float(h[q]) - stock_radius) for q in run]
                x0, _y0, z0 = pts[0]
                down = max(approach, z0 + 1.0, 1.0 if near_end is not None and near_end(x0) else -float("inf"))
                link = None if prev is None else _rest_link(prev, run[0], xs, h, stock_radius, rise, down, near_end,
                                                            model, tool_radius)
                if link is not None and link < safe_z:  # morceau suivant de la même ligne : par-dessus l'écart
                    moves[-1] = ("rapid", moves[-1][1], y, link, dy)
                    moves.append(("rapid", x0, y, link, dy))
                    if down < link - 1e-9:
                        moves.append(("rapid", x0, y, down, dy))
                    moves.append(("plunge", x0, y, z0, dy))
                else:
                    moves += [("rapid", x0, y, safe_z, dy), ("rapid", x0, y, min(safe_z, down), dy),
                              ("plunge", x0, y, z0, dy)]
                moves += [("cut", px, py_, pz_, dy) for px, py_, pz_ in _stairs(pts)[1:]]
                moves.append(("rapid", pts[-1][0], y, safe_z, dy))
                info["rest_segments"] += 1
                info["rest_points"] += len(run)
                info["rest_depth"] = max(info["rest_depth"], float(depth[run][keep[run]].max()))
                prev = (run[-1], pts[-1][2])
            run = []
    if clamped:
        limit = flutelimit.summarize(*(np.concatenate(c) for c in zip(*clamped)), flute=flute)
        if limit:
            info["flute_limit"] = limit
    return _join_sides(blocks[:n_a], blocks[n_a:]), info


def _join_sides(plus, minus):
    """Lignes du côté + puis du côté - de la reprise inclinée ; le côté - dans l'ordre des angles ou à l'envers
    (chaque ligne gardée telle quelle), celui qui repart le plus près (en A) de la fin du côté + : avant, toujours
    dans l'ordre, A pouvait faire presque un tour entier en rapide au changement de côté."""
    plus = [b for b in plus if b]
    minus = [b for b in minus if b]
    if plus and minus and abs(minus[-1][0][2] - plus[-1][-1][2]) < abs(minus[0][0][2] - plus[-1][-1][2]):
        minus = minus[::-1]
    return [m for b in plus + minus for m in b]


def _rest_link(prev, first, xs, h, stock_radius, rise, down, near_end, model, tool_radius):
    """Hauteur de liaison (repère déroulé) entre deux morceaux d'une même ligne de reprise inclinée, ``prev`` =
    ``(indice, hauteur)`` du dernier point du morceau d'avant, ``first`` : indice du premier point du suivant ; None
    si la fraise doit remonter au plan de sécurité (bord de fraise inconnu, points trop écartés). Au moins
    ``down`` (au-dessus de la matière la plus haute restante, de la plongée suivante), 1 mm au-dessus de la fin du
    morceau d'avant et des hauteurs de la fraise sur tout l'écart (pièce, zones interdites) plus ce que son bord
    peut perdre entre deux points calculés ; au-dessus du brut des bouts là où la fraise les dépasse. Et au-dessus
    de toutes les facettes (pièce, zones interdites) sous la fraise sur l'écart (``model``, rayon de l'outil
    ``tool_radius``) : une zone étroite plus haute que le brut peut passer entre deux points calculés."""
    np = _np()
    if rise is None:
        return None
    q, lz = prev
    lo, hi = min(q, first), max(q, first)
    gap = h[lo:hi + 1]
    spacing = float(np.max(np.diff(xs[lo:hi + 1]))) if hi > lo else 0.0
    if spacing / 2.0 >= rise[0][-1]:
        return None
    edge = float(np.interp(spacing / 2.0, rise[0], rise[1])) + 1e-3
    known = gap[np.isfinite(gap)]
    top = float(known.max()) - stock_radius + edge + 1.0 if len(known) else -float("inf")
    ends = 1.0 if near_end is not None and near_end(float(xs[q])) else -float("inf")
    reach = tool_radius + 0.5
    under = model.r_within(float(xs[lo]) - reach, float(xs[hi]) + reach) - stock_radius + 1.0
    return max(down, lz + 1.0, top, ends, under)


#: reprise 4 axes : surépaisseur minimale reprise par défaut (mm) ; plus mince, la matière laissée est la crête
#: normale d'une finition
EXCESS_MIN = 0.1
#: reprise 4 axes : pas de la carte de matière restante (contrôle matière, mm)
REST4_RESOLUTION = 0.25
REST4_NOTHING = ("4-axis rest machining: the previous operations leave no excess stock thicker than {e:g} mm on the "
                 "part: nothing to machine")
REST4_NO_PREVIOUS = ("4-axis rest machining {op}: no previous operation in the program, nothing to take the excess "
                     "stock from: place it after the roughing or finishing")
#: dialogue : texte d'information et aide du champ de la surépaisseur minimale
REST4_INFO = ("Round stock Ø{d} mm. The material check of the previous operations of the program locates the "
              "excess stock left on the part; this finer tool only cuts there (radial pass, tilted rest pass "
              "optional), X, Z and A together (G93).")
REST4_EXCESS_TIP = ("Only the zones where the previous operations leave more stock than this on the part are "
                    "machined (thinner: normal scallops of a finishing).")


def _windows(stock, x, theta, r, reach):
    """Fenêtres des cellules de ``stock`` (``RadialStock``) sous l'empreinte d'une fraise de rayon ``reach`` dont la
    pointe est en ``(x, theta, r)`` (tableaux) : ``(i0, i1, j0, j1)``, lignes ``i0..i1-1`` et colonnes ``j0..j1-1``
    d'une carte répétée trois fois en angle (``_tiled``, tour complet ; sinon bordée de vide)."""
    np = _np()
    nx, nt = stock.r.shape
    x0, t0 = stock.xs[0] - stock.res_x / 2.0, stock.ts[0] - stock.res_t / 2.0
    i0 = np.clip(np.floor((x - reach - x0) / stock.res_x), 0, nx).astype(int)
    i1 = np.clip(np.floor((x + reach - x0) / stock.res_x) + 1, 0, nx).astype(int)
    half = np.minimum(reach / np.maximum(r, reach), math.pi)  # demi-angle de l'empreinte au rayon de la pointe
    u = np.mod(theta - t0, 2.0 * math.pi) if stock.full_turn else theta - t0
    j0 = np.clip(np.floor((u - half) / stock.res_t) + nt, 0, 3 * nt).astype(int)
    j1 = np.clip(np.floor((u + half) / stock.res_t) + 1 + nt, 0, 3 * nt).astype(int)
    whole = half >= math.pi - 1e-12
    j0, j1 = np.where(whole, nt, j0), np.where(whole, 2 * nt, j1)
    return i0, i1, j0, j1


def _tiled(stock, a, fill):
    """Carte ``a`` (X, angle) répétée trois fois en angle (tour complet) ou bordée de ``fill`` (fenêtre)."""
    np = _np()
    if stock.full_turn:
        return np.concatenate([a, a, a], axis=1)
    pad = np.full(a.shape, fill, dtype=a.dtype)
    return np.concatenate([pad, a, pad], axis=1)


def rest4_moves(model, stock_radius, cutter, tool_radius, stepover, sample, safe_z, stock, excess,
                excess_min=EXCESS_MIN, tilt=True, tilt_deg=TILT_DEG, rest_threshold=REST_THRESHOLD, spec=None,
                bodies=None, stock_x=None, stickout=None):
    """Reprise 4 axes : finition (``finish_moves`` : passe radiale, reprise inclinée si ``tilt``) de la fraise fine,
    gardée seulement là où son empreinte (rayon ``tool_radius`` autour de la pointe, en X et le long de l'arc)
    couvre une cellule où les opérations d'avant laissent plus de ``excess_min`` sur la pièce.

    ``stock`` : ``RadialStock`` balayé par les opérations d'avant (``sim_rotary.rest_map``), ``excess`` : sa
    surépaisseur par cellule (``RadialStock.excess``). Lignes limitées aux X des cellules signalées (plus le rayon de
    la fraise). Chaque morceau gardé (deux points au moins, élargi d'un point de chaque côté sur sa ligne) : rapide au
    plan de sécurité, descente rapide à 1 mm au-dessus de la matière restante la plus haute sous les empreintes du
    morceau, plongée, coupe, retour au plan de sécurité. ``info`` : celui de la finition, plus ``rest_cells``
    (cellules signalées), ``excess_max``, ``rest_segments``, ``rest_points`` et ``engagement`` (surépaisseur la
    plus épaisse sous les morceaux gardés).

    Corps de l'outil (``bodies`` : queue, pince, porte-outil) : refus si, sur un morceau, un corps descend sous la
    matière restante la plus haute sous son empreinte (carte ``stock``, fenêtre du rayon du corps) : contrôle local,
    au lieu de la matière la plus haute de tout le brut (bouts du brut non usinés)."""
    np = _np()
    if excess_min < 0:
        raise UserError("4-axis rest machining: the minimum excess stock must not be negative")
    finite = np.isfinite(excess)
    flagged = finite & (excess > excess_min)
    if not flagged.any():
        raise UserError(REST4_NOTHING, e=excess_min)
    rows = np.flatnonzero(flagged.any(axis=1))
    half_x = stock.res_x / 2.0
    lo = max(model.x_min, float(stock.xs[rows[0]]) - half_x - tool_radius)
    hi = min(model.x_max, float(stock.xs[rows[-1]]) + half_x + tool_radius)
    if hi - lo < sample:
        lo, hi = lo - sample / 2.0, hi + sample / 2.0
    moves, info = finish_moves(model, stock_radius, cutter, tool_radius, stepover, sample, safe_z, tilt_deg=tilt_deg,
                               rest_threshold=rest_threshold, x_range=(lo, hi), spec=spec, bodies=bodies, tilt=tilt,
                               stock_x=stock_x)
    feed = [k for k, m in enumerate(moves) if m[0] != "rapid"]
    info.update(rest_cells=int(flagged.sum()), excess_max=float(excess[finite].max()), rest_segments=0,
                rest_points=0, engagement=0.0)
    if not feed:
        return [], info
    fm = [moves[k] for k in feed]
    x = np.array([m[1] for m in fm])
    dy = np.array([m[4] if len(m) > 4 else 0.0 for m in fm])
    h = np.array([stock_radius + m[3] for m in fm])
    theta = np.array([m[2] for m in fm]) / stock_radius + np.arctan2(dy, h)
    i0, i1, j0, j1 = _windows(stock, x, theta, np.hypot(dy, h), tool_radius)
    sat = np.zeros((flagged.shape[0] + 1, 3 * flagged.shape[1] + 1))
    sat[1:, 1:] = _tiled(stock, flagged, False).cumsum(axis=0).cumsum(axis=1)
    hit = (sat[i1, j1] - sat[i0, j1] - sat[i1, j0] + sat[i0, j0]) > 0.5
    keep = dict(zip(feed, range(len(feed))))
    surface = _tiled(stock, stock.surface(), -np.inf)
    thick = _tiled(stock, np.where(finite, excess, 0.0), 0.0)
    # lignes : mouvements d'avance consécutifs au même angle et au même décalage Y
    lines, cur, key = [], [], None
    for k, m in enumerate(moves):
        if m[0] == "rapid":
            if cur:
                lines.append(cur)
            cur, key = [], None
            continue
        mk = (m[2], m[4] if len(m) > 4 else 0.0)
        if cur and mk != key:
            lines.append(cur)
            cur = []
        cur.append(k)
        key = mk
    if cur:
        lines.append(cur)
    out = []
    for line in lines:
        q = np.array([keep[k] for k in line])
        good = hit[q]
        grown = good.copy()
        grown[1:] |= good[:-1]
        grown[:-1] |= good[1:]
        run = []
        for n in list(range(len(q))) + [None]:
            if n is not None and grown[n]:
                run.append(n)
                continue
            if len(run) >= 2:
                idx = q[run]
                a0, a1 = int(i0[idx].min()), int(i1[idx].max())
                b0, b1 = int(j0[idx].min()), int(j1[idx].max())
                top = float(surface[a0:a1, b0:b1].max()) if a1 > a0 and b1 > b0 else stock_radius
                info["engagement"] = max(info["engagement"],
                                         float(thick[a0:a1, b0:b1].max()) if a1 > a0 and b1 > b0 else 0.0)
                for rb, above in bodies or ():
                    rr = np.hypot(dy[idx], h[idx] + above)  # bas du corps : distance à l'axe
                    w0, w1, v0, v1 = _windows(stock, x[idx], theta[idx], rr, rb)
                    a0b, a1b, b0b, b1b = int(w0.min()), int(w1.max()), int(v0.min()), int(v1.max())
                    if a1b > a0b and b1b > b0b and float(surface[a0b:a1b, b0b:b1b].max()) > float(rr.min()) + 1e-6:
                        _refuse_body(rb, above, float(rr.min()),
                                     float(surface[a0b:a1b, b0b:b1b].max()) - float(rr.min()), stickout)
                first, last = moves[line[run[0]]], moves[line[run[-1]]]
                extra = tuple(first[4:])
                down = min(safe_z, max(top - stock_radius + 1.0, first[3] + 1.0))
                out += [("rapid", first[1], first[2], safe_z) + extra, ("rapid", first[1], first[2], down) + extra,
                        ("plunge",) + tuple(first[1:])]
                out += [moves[line[n]] for n in run[1:]]
                out.append(("rapid", last[1], last[2], safe_z) + extra)
                info["rest_segments"] += 1
                info["rest_points"] += len(run)
            run = []
    check_tip_above_axis(out, stock_radius)
    return _plunge_steps(out), info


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
    if tool.tool_type == "taper":  # conique à bout plat, torique ou rond (``taper_cutter``)
        _tip, d, rc, top, half = taper_cutter(g)
        a = math.radians(half)
        if half <= 1e-6 or top <= d + 1e-6:  # sans cône
            if rc > 1e-9:
                return ("drop", d, rc, length), d / 2.0
            return ("cyl", d, length), d / 2.0
        if rc >= d / 2.0 - 1e-9:
            return ("ballcone", d, top, a), top / 2.0
        if rc > 1e-9:
            return ("bullcone", d, rc, top, a), top / 2.0
        return ("cylcone", d, top, a), top / 2.0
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
        cutter = ball_or_bull(*args)
    else:
        ocl = ocl_module()
        cutter = {"cyl": ocl.CylCutter, "cylcone": ocl.CylConeCutter, "cone": ocl.ConeCutter,
                  "ballcone": ocl.BallConeCutter, "bullcone": ocl.BullConeCutter}[kind](*args)
    try:  # forme exacte pour le calcul GPU (``gpu.runner.cutter_shape`` : OpenCamLib ne rend pas ses paramètres)
        cutter.cam2027_shape = tuple(spec)
    except AttributeError:
        pass
    return cutter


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


# -- vrai 4 axes : porte-outil, mandrin, contre-pointe ----------------------------------------------------------


def tool_bodies(tool, assembly=None, holder=None):
    """Corps au-dessus de la pointe plus larges que la partie coupante (``RotaryModel.heights``) :
    ``[(rayon, hauteur au-dessus de la pointe)]``. Tronçons de la queue de l'outil plus larges que la coupe (depuis
    l'épaulement ou le haut des goujures, jusqu'à la sortie d'outil), puis chaque tronçon du porte-outil (rayon le
    plus grand du tronçon) à partir de la sortie d'outil de l'assemblage. Sans porte-outil : la queue seule."""
    g = tool.geometry
    cut_r = g.diameter / 2.0
    bodies = []
    stickout = getattr(assembly, "stickout", None)
    z = float(g.shoulder_length or g.flute_length or 0.0)
    for seg in getattr(tool, "shank_segments", None) or []:  # queue, du haut des goujures vers la pince
        if stickout and z >= stickout - 1e-9:
            break
        r = max(seg.lower_diameter, seg.upper_diameter) / 2.0
        if r > cut_r + 1e-6:
            bodies.append((r, z))
        z += seg.length
    if holder is not None and stickout:
        z = float(stickout)
        for seg in holder.segments:
            r = max(seg.lower_diameter, seg.upper_diameter) / 2.0
            if r > cut_r + 1e-6:
                bodies.append((r, z))
            z += seg.length
    return bodies


#: marge (mm) entre la fraise ou un de ses corps et le mandrin / la contre-pointe
KEEPOUT_MARGIN = 2.0
#: finition 4 axes : marge de plus (mm) exigée tout le long d'une descente raide gardée en droite (``_refine`` avec
#: ``detail``) près du mandrin ou de la contre-pointe ; en dessous, la marche d'avant (palier, puis descente)
DIAGONAL_KEEPOUT_EXTRA = 0.5
#: longueur prise en X pour le mandrin quand le profil ne la donne pas, et pour la contre-pointe (mm)
KEEPOUT_LENGTH = 60.0


def keepout_zones(machine, x_range, stock_radius):
    """Zones interdites autour de l'axe A : ``([(x0, x1, rayon, nom)], avertissements)``.

    Mandrin côté X min du brut rond (de ``X min - longueur`` à ``X min``), rayon = diamètre du mandrin du profil / 2 ;
    avec une longueur de mors (``chuck_jaw_length_mm``) : les mors de ``X min - mors`` à ``X min`` (diamètre de leur
    enveloppe, sinon celui du corps), puis le corps de la longueur du mandrin derrière eux. Contre-pointe côté X max
    (si le profil en a une), du diamètre et de la longueur du profil (sinon : rayon du brut, 60 mm). Mandrin de diamètre inconnu : rayon du
    brut, avec un avertissement (ses mors dépassent le brut, à renseigner dans le profil)."""
    rot = machine.rotary
    xmin, xmax = x_range
    warnings = []
    if rot.chuck_diameter_mm:
        chuck_r = max(float(rot.chuck_diameter_mm) / 2.0, stock_radius)
    else:
        chuck_r = stock_radius
        warnings.append(Msg("chuck diameter unknown in the machine profile: only the stock radius is kept clear on the chuck side"))  # noqa: E501
    length = float(rot.chuck_length_mm or KEEPOUT_LENGTH)
    jaws = float(getattr(rot, "chuck_jaw_length_mm", None) or 0.0)
    if jaws > 0.0:  # mors devant la face du mandrin (jusqu'au brut), puis le corps
        jaw_d = getattr(rot, "chuck_jaw_diameter_mm", None)
        jaw_r = max(float(jaw_d) / 2.0, stock_radius) if jaw_d else chuck_r
        zones = [(xmin - jaws, xmin, jaw_r, "chuck jaws"), (xmin - jaws - length, xmin - jaws, chuck_r, "chuck")]
    else:
        zones = [(xmin - length, xmin, chuck_r, "chuck")]
    if rot.tailstock:
        tail_d = getattr(rot, "tailstock_diameter_mm", None)
        tail_r = max(float(tail_d) / 2.0, stock_radius) if tail_d else stock_radius
        zones.append((xmax, xmax + float(getattr(rot, "tailstock_length_mm", None) or KEEPOUT_LENGTH), tail_r,
                      "tailstock"))
    return zones, warnings


def _obstacles(zones):
    """Zones grossies de la marge, pour le modèle (``RotaryModel(obstacles=...)``)."""
    return [(x0 - KEEPOUT_MARGIN, x1 + KEEPOUT_MARGIN, r + KEEPOUT_MARGIN) for x0, x1, r, _n in zones]


def _rise_below(rise, d):
    """Bord de la fraise (table ``(distances, hauteurs)``) aux distances ``d``, jamais au-dessus du vrai bord : le
    bord est convexe, la corde de deux points le surestime, la sécante d'un pas voisin prolongée le minore (celle
    du pas d'avant ; au premier pas, celle du pas d'après, bord jamais négatif). Au-delà du rayon : infini (la
    fraise ne passe pas au-dessus)."""
    np = _np()
    ds, hs = rise
    i = np.clip(np.searchsorted(ds, d, side="right") - 1, 0, len(ds) - 2)
    a = np.where(i > 0, i - 1, 1)  # sécante du pas voisin [a, a + 1] de [i, i + 1]
    slope = (hs[a + 1] - hs[a]) / (ds[a + 1] - ds[a])
    low = np.maximum(hs[a] + slope * (np.minimum(d, ds[-1]) - ds[a]), 0.0)
    return np.where(d >= ds[-1], np.inf, low)


def _fine_rise(cutter, n=512):
    """Bord de la fraise en ``n + 1`` distances de 0 au rayon (``_edge_rise``), pour le contrôle du mandrin : pas
    assez fin pour que ``_rise_below`` reste à moins de 0,01 mm du bord (boule R0,5 d'une fraise conique) ; None si
    le bord est introuvable."""
    np = _np()
    R = float(cutter.getRadius())
    ds = np.r_[np.linspace(0.0, R, n, endpoint=False), R * (1.0 - 1e-9)]
    hs = np.array([_edge_rise(cutter, d) for d in ds.tolist()])
    return (ds, hs) if np.isfinite(hs).all() else None


def _cutter_clear(rise, need, xa, ha, xb, hb, dy, x0, x1, margin=KEEPOUT_MARGIN):
    """La fraise (bord ``rise``, ``_fine_rise``) qui va de (X ``xa``, pointe à ``ha`` de l'axe) à (``xb``, ``hb``),
    décalée de ``dy`` en Y, reste-t-elle à ``need`` au moins de l'axe au-dessus de la zone ``[x0, x1]`` grossie de
    la marge ? Segment découpé en morceaux de 0,002 mm en X au plus (2000 au plus) ; sur chaque morceau, minorant :
    pointe la plus basse et bord pris à l'écart le plus petit à la zone. Décalé en Y : le dessous de la fraise par
    bandes de Y (Y le plus proche de l'axe, bord le plus bas) pour les morceaux encore trop bas."""
    np = _np()
    n = max(1, min(2000, int(math.ceil(abs(xb - xa) / 0.002))))
    xs, hs = np.linspace(xa, xb, n + 1), np.linspace(ha, hb, n + 1)
    a, b = np.minimum(xs[:-1], xs[1:]), np.maximum(xs[:-1], xs[1:])
    lo_z, hi_z = x0 - margin, x1 + margin
    gmin = np.where((b >= lo_z) & (a <= hi_z), 0.0, np.maximum(lo_z - b, a - hi_z))
    hmin = np.minimum(hs[:-1], hs[1:])
    low = np.flatnonzero(hmin + _rise_below(rise, gmin) < need)
    if not len(low):
        return True
    if dy <= 0.0:  # sans décalage, le point du dessous sous l'axe de la fraise est le plus proche de l'axe A
        return False
    R = rise[0][-1]
    for g, h in zip(gmin[low].tolist(), hmin[low].tolist()):
        w = math.sqrt(max(R * R - g * g, 0.0))
        vs = np.linspace(-w, w, 4001)
        va, vb = vs[:-1], vs[1:]
        ya, yb = dy + va, dy + vb
        ymin = np.where((ya <= 0.0) & (yb >= 0.0), 0.0, np.minimum(np.abs(ya), np.abs(yb)))
        vmin = np.where((va <= 0.0) & (vb >= 0.0), 0.0, np.minimum(np.abs(va), np.abs(vb)))
        zmin = h + _rise_below(rise, np.hypot(g, vmin))
        if np.min(np.hypot(ymin, np.maximum(zmin, 0.0))) < need:
            return False
    return True


def check_keepout(moves, zones, stock_radius, tool_radius, bodies=(), cutter=None, margin=KEEPOUT_MARGIN,
                  cuts_only=False):
    """Contrôle final : refuse (``UserError``) un parcours dont la fraise ou un de ses corps (``tool_bodies``)
    passe dans une zone interdite (``keepout_zones``) grossie de ``KEEPOUT_MARGIN`` (0,1 mm de tolérance pour la
    triangulation des obstacles), rapides compris. Distance à l'axe prise au plus court (hauteur de la pointe dans
    le repère tourné, décalage Y ignoré) ; segment : à sa hauteur la plus basse sur toute son étendue en X ;
    premier mouvement : arrivée d'une position inconnue (toutes les X).

    ``cutter`` (fraise OpenCamLib) : sa vraie forme, comme le calcul qui la pose sur le mandrin grossi de la marge
    (``_obstacles``, grossi aussi en X) ; la boule et la fraise conique à bout rond y descendent plus bas qu'un
    cylindre. Un segment que le cylindre refuse est repris le long de son étendue (``_cutter_clear``) : la pointe
    peut descendre sous la zone de la hauteur du bord de la fraise à la distance en X de son axe à la zone grossie
    (bord minoré, ``_rise_below``), avec le décalage Y des passes inclinées (5e élément du mouvement). Sans
    ``cutter`` : un cylindre du rayon de la fraise posé sur la pointe. Les corps restent des cylindres.

    ``margin`` 0 et ``cuts_only`` : vraies collisions des seuls mouvements de coupe et de plongée (finition 3D
    rotative, dont le calcul ne contourne pas le mandrin) ; les rapides à la hauteur de sécurité n'y comptent pas."""
    np = _np()
    if not zones or not moves:
        return
    rise = None  # bord de la fraise, calculé à la première position qui en a besoin
    shapes = [(tool_radius, 0.0)] + list(bodies or ())
    X = np.array([m[1] for m in moves], dtype=float)
    Z = np.array([m[3] for m in moves], dtype=float)
    D = np.array([m[4] if len(m) > 4 else 0.0 for m in moves], dtype=float)
    pX, pZ, pD = np.r_[X[:1], X[:-1]], np.r_[Z[:1], Z[:-1]], np.r_[D[:1], D[:-1]]  # depuis la position précédente
    lo, hi, H = np.minimum(X, pX), np.maximum(X, pX), stock_radius + np.minimum(Z, pZ)
    # décalage Y le plus petit du segment (0 s'il change de côté)
    dy = np.where(D * pD > 0.0, np.minimum(np.abs(D), np.abs(pD)), 0.0)
    lo[0], hi[0], dy[0] = -np.inf, np.inf, 0.0
    checked = np.ones(len(moves), dtype=bool)
    if cuts_only:  # segments parcourus en coupe ; le premier vient d'une position inconnue
        checked = np.array([m[0] != "rapid" for m in moves], dtype=bool)
        checked[0] = False
    for x0, x1, r, name in zones:
        need = r + margin - 0.1
        for k, (rb, above) in enumerate(shapes):
            bad = np.flatnonzero(checked & (hi + rb > x0 + 1e-6) & (lo - rb < x1 - 1e-6) & (H + above < need))
            if cutter is not None and k == 0 and len(bad):  # la fraise par sa forme
                rise = rise or _fine_rise(cutter)
            if rise is not None and k == 0 and len(bad):  # la fraise par sa forme, le long de chaque segment
                first = next((i for i in bad.tolist() if i == 0 or not _cutter_clear(
                    rise, need, pX[i], stock_radius + pZ[i], X[i], stock_radius + Z[i], dy[i], x0, x1, margin)), None)
                bad = [] if first is None else [first]
            if len(bad):
                x, h = float(X[bad[0]]), float(H[bad[0]])
                if above == 0.0:
                    raise UserError("4-axis machining: the tool would hit the {zone} near X {x:.1f} ({d:.1f} mm from the axis, {zone} radius {r:.1f} mm): move the part away from it or raise the safe height",  # noqa: E501
                                    zone=tr(name), x=x, d=h, r=r)
                raise UserError("4-axis machining: the tool holder or shank would hit the {zone} near X {x:.1f} ({d:.1f} mm from the axis, {zone} radius {r:.1f} mm): move the part away from it, raise the safe height or shorten the tool stickout",  # noqa: E501
                                zone=tr(name), x=x, d=h + above, r=r)


#: distance (mm) au mandrin, à ses mors ou à la contre-pointe sous laquelle une coupe est signalée (frôlement)
NEAR_MISS_MM = 5.0


def keepout_near_misses(moves, zones, stock_radius, tool_radius, bodies=(), cutter=None, limit=NEAR_MISS_MM,
                        kept_margin=None):
    """Frôlements : pour chaque zone interdite (cotes réelles, sans la marge), la coupe ou plongée la plus proche
    à moins de ``limit`` mm, en ``Msg`` (avertissement, jamais un refus). Distance dans le plan (X, distance à
    l'axe) entre la zone et la fraise (bord de sa vraie forme au-dessus de la zone si ``cutter`` est donné,
    sinon un cylindre) ou un corps (cylindre). Décalage Y ignoré : distance minorée.

    ``kept_margin`` (mm) : le calcul a contourné la zone à cette marge (ébauche, finition et reprise 4 axes) ;
    le message le dit et dit quoi changer : plus de brut entre la zone et la pièce, ou l'outil plus sorti
    (constat C054 : « 2.0 mm du mors » sans savoir que c'était la marge voulue ni comment l'éviter)."""
    np = _np()
    if not zones or len(moves) < 2:
        return []
    X = np.array([m[1] for m in moves], dtype=float)
    Z = np.array([m[3] for m in moves], dtype=float)
    cut = np.array([m[0] != "rapid" for m in moves], dtype=bool)
    cut[0] = False  # arrivée d'une position inconnue
    pX, pZ = np.r_[X[:1], X[:-1]], np.r_[Z[:1], Z[:-1]]
    idx = np.flatnonzero(cut)
    if not len(idx):
        return []
    lo, hi = np.minimum(X, pX)[idx], np.maximum(X, pX)[idx]
    H = stock_radius + np.minimum(Z, pZ)[idx]
    rise = _fine_rise(cutter) if cutter is not None else None
    out = []
    for x0, x1, r, name in zones:
        gap = np.maximum(np.maximum(x0 - hi, lo - x1), 0.0)  # axe de l'outil -> face de la zone, en X
        best = None
        for k, (rb, above) in enumerate([(tool_radius, 0.0)] + list(bodies or ())):
            lift = _rise_below(rise, np.minimum(gap, rise[0][-1])) if (k == 0 and rise is not None) else 0.0
            over = np.maximum(H + above + np.where(gap < rb, lift, 0.0) - r, 0.0)
            d = np.where(gap >= rb, np.hypot(gap - rb, over), over)
            i = int(np.argmin(d))
            if best is None or d[i] < best[0] - 1e-12:
                best = (float(d[i]), float(X[idx[i]]), k)
        if best is not None and best[0] < limit and kept_margin is not None:
            if best[2] == 0:
                out.append(Msg("4-axis machining: the tool passes {d:.1f} mm from the {zone} near X {x:.1f} ({m:.1f} mm safety margin kept by the computation: the part may stay uncut there). To cut closer, leave more stock on that side of the part; otherwise check the {zone} dimensions in the machine profile",  # noqa: E501
                               d=best[0], zone=Msg(name), x=best[1], m=kept_margin))
            else:
                out.append(Msg("4-axis machining: the tool holder or shank passes {d:.1f} mm from the {zone} near X {x:.1f} ({m:.1f} mm safety margin kept by the computation: the part may stay uncut there). To cut closer, leave more stock on that side of the part or use a longer tool stickout; otherwise check the {zone} dimensions in the machine profile",  # noqa: E501
                               d=best[0], zone=Msg(name), x=best[1], m=kept_margin))
        elif best is not None and best[0] < limit:
            if best[2] == 0:
                out.append(Msg("4-axis machining: the tool passes {d:.1f} mm from the {zone} near X {x:.1f} (cutting move): check the {zone} dimensions in the machine profile and the part position",  # noqa: E501
                               d=best[0], zone=Msg(name), x=best[1]))
            else:
                out.append(Msg("4-axis machining: the tool holder or shank passes {d:.1f} mm from the {zone} near X {x:.1f} (cutting move): check the {zone} dimensions in the machine profile, or lengthen the tool stickout",  # noqa: E501
                               d=best[0], zone=Msg(name), x=best[1]))
    return out


#: opérations du vrai 4 axes (même enregistrement que ``KINDS`` ; le dialogue les ajoute à sa liste)
KINDS4 = {
    "rotary4_rough": "4-axis roughing",
    "rotary4_finish": "4-axis finishing",
    "rotary4_rest": "4-axis rest machining",
}
#: fraises de l'ébauche et de la finition 4 axes : toute fraise dont OpenCamLib a la forme (``cutter_spec`` : plate,
#: boule, torique, V, gravure à méplat, chanfrein, conique à bout plat, torique ou rond) ; calcul, simulation et
#: contrôle prennent sa forme réelle
ROUGH4_TOOLS = WRAP_TOOLS + CONE_TOOLS
FINISH4_TOOLS = WRAP_TOOLS + CONE_TOOLS
#: reprise 4 axes : boule, V, gravure, conique à bout rond (une plus fine que celles d'avant)
REST4_TOOLS = ("ballend", "vbit", "engrave", "taperedball")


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
    elif kind == "rotary4_rough":
        base = {"stepover": 1.5, "sample": 0.5, "step_down": 2.0, "leave": 0.5, "safe_margin": 5.0}
    elif kind == "rotary4_finish":
        # ``from_rough`` : nom de l'opération d'ébauche 4 axes dont la finition part (None : brut rond entier)
        base = {"stepover": 0.5, "sample": 0.25, "tilt": True, "tilt_deg": TILT_DEG,
                "rest_threshold": REST_THRESHOLD, "from_rough": None, "safe_margin": 5.0}
    elif kind == "rotary4_rest":
        # ``excess_min`` : surépaisseur laissée par les opérations d'avant à partir de laquelle une zone est reprise ;
        # ``resolution`` : pas de la carte de matière (contrôle matière 4 axes)
        base = {"stepover": 0.3, "sample": 0.2, "tilt": True, "tilt_deg": TILT_DEG,
                "rest_threshold": REST_THRESHOLD, "excess_min": EXCESS_MIN, "resolution": REST4_RESOLUTION,
                "safe_margin": 5.0}
    if kind in ("rotary3d", "rotary4_finish"):
        # 0.3.0 : finition 4 axes à 0,001 mm (grain d'Aspire, environ 3 fois plus long) ; 3D rotative à 0,01 mm
        base.update(stepover_mode="scallop", scallop_height=0.001 if kind == "rotary4_finish" else 0.01)
    if kind in ("rotary3d",) + tuple(KINDS4):
        base["mesh_tol"] = meshlod.DEFAULT_TOL  # maillage importé allégé à cet écart près pour le calcul (mm)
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
    """(Re)calcule une opération rotative du projet : G-code G93 dans l'opération « Custom », aperçu 3D.

    Finition 3D rotative et 4 axes : avancement réel (``progress``, angles calculés) ouvert avec la durée estimée
    avant le calcul, fermé à la fin."""
    from . import operations

    with operations.computation():  # [S5] jamais lancé dans un rendu de main d'un autre calcul
        return _generate_with_progress(project, op)


def _generate_with_progress(project, op):
    rec = project.registry.get(op.Name) or {}
    started = False
    if rec.get("kind") in EST_CALLS and not progress.active() and not memo_hit(project, op):
        plan = None
        try:
            plan = estimate_plan(project, rec["kind"], rec.get("params"), project.library.tool(rec["tool_id"]))
        except Exception:  # estimation impossible (brut, outil) : le calcul dira pourquoi
            plan = None
        progress.begin(op.Label, plan[1] if plan else 0, plan[0] if plan else None)
        started = True
    try:
        out = _generate(project, op)
        if started:
            progress.finish()
        return out
    finally:
        if started:
            progress.end()


class _Batch(object):
    """Opérations d'un ``batch_progress`` : ``start(op)`` avant le calcul d'une opération (son nom et son rang
    dans le texte), ``done(op)`` après (le travail prévu pour elle compté fait, même si sa mémoire de calcul l'a
    rendue tout de suite)."""

    def __init__(self, plans=None):
        self.plans = plans or {}  # nom de l'opération -> unités prévues
        self.cum, self.index = 0, 0

    def start(self, op):
        if op.Name in self.plans:
            self.index += 1
            progress.relabel("%s (%d/%d)" % (op.Label, self.index, len(self.plans)))

    def done(self, op):
        if op.Name in self.plans:
            self.cum += self.plans[op.Name]
            progress.advance(self.cum)


def batch_progress(project, ops):
    """Un seul avancement pour plusieurs opérations rotatives recalculées à la suite (``Project.compute``, que le
    contrôle matière appelle) : travail et durée estimée de toutes, temps restant du lot entier. Avant, chaque
    opération ouvrait le sien : « 2 min restantes » puis « 12 min » à l'opération suivante (constat C047).
    Rend un ``_Batch`` ; sans effet (``start``/``done`` vides) pour moins de deux opérations à avancement, une
    estimation impossible ou un avancement déjà ouvert."""
    import contextlib

    @contextlib.contextmanager
    def _ctx():
        plans, secs = {}, 0.0
        if not progress.active():
            reg = project.registry
            for op in ops:
                rec = reg.get(op.Name) or {}
                if rec.get("kind") not in EST_CALLS:
                    continue
                if memo_hit(project, op):  # déjà en mémoire : rendue tout de suite, ni travail ni durée (C112)
                    plans[op.Name] = 0
                    continue
                try:
                    plan = estimate_plan(project, rec["kind"], rec.get("params"), project.library.tool(rec["tool_id"]))
                except Exception:  # estimation impossible : chaque opération garde son propre avancement
                    plans = None
                    break
                plans[op.Name] = plan[1]
                secs += plan[0]
        if not plans or len(plans) < 2 or not sum(plans.values()):
            yield _Batch()
            return
        progress.begin("", sum(plans.values()), secs)
        try:
            yield _Batch(plans)
        finally:
            progress.end()

    return _ctx()


def _generate(project, op):
    from .indexing import check_machine

    reg = project.registry
    rec = reg[op.Name]
    kind = rec["kind"]
    p = dict(defaults(kind), **rec["params"])
    for key, value in sorted(p.items()):  # NaN passait les contrôles « <= 0 » (poche enroulée : calcul sans fin)
        if isinstance(value, float) and not math.isfinite(value):
            raise UserError("{op}: the setting {name} is not a number (NaN or infinite)", op=op.Label, name=key)
    p["stepover_mode"] = rec["params"].get("stepover_mode", "manual")
    cy, cz, sign = check_machine(project.machine)
    radius = wrapmod.radius_of_stock(project.job)
    wrapmod.check_stock_axis(project.job, (cy, cz))
    tool = project.library.tool(rec["tool_id"])
    tool_r = tool.geometry.diameter / 2.0
    if kind in ("wrap_contour", "wrap_pocket"):
        # demi-largeur réelle de la fraise à la profondeur finale (boule peu profonde, V, conique...) ; les passes
        # moins profondes, au même décalage, restent dans la saignée de la dernière
        tool_r = wrapmod.cut_reach(tool, p["depth"])
    safe = p["safe_margin"]
    warnings, generated = [], []
    if ESTIMATED_TAG in (tool.tags or ()):  # longueurs déduites à l'import Aspire : rien de mesuré
        generated.append(tr_msg(Msg("tool {name}: cutting length and stickout were estimated at the Aspire import, not measured: the shank and holder clearance is not verified, check them in the tool library",  # noqa: E501
                                    name=tool.name)))
    flute = float(tool.geometry.flute_length or 0.0) or None
    limit = None  # zone laissée par la borne de la goujure (``flutelimit``)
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
        depth = p["depth"]
        if flute and -depth > flute + 1e-6:  # rainure plus profonde que la goujure : bornée à elle
            depth = -flute
            limit = _wrap_flute_limit(wires, radius, -p["depth"] - flute, flute)
        if kind == "wrap_contour":
            moves = contour_moves(wires, radius, tool_r, p["side"], depth, p["step_down"], safe, p["start"],
                                  radial_walls=radial)
        else:
            check_pocket_contours(wires, base)
            moves = pocket_moves(wires, radius, tool_r, p["stepover"] * 2.0 * tool_r, depth,
                                 p["step_down"], safe, p["start"], radial_walls=radial)
    elif kind == "rotary3d":
        # [S5] empreinte des entrées AVANT le calcul : un relief modifié pendant lui laisse l'opération à recalculer
        fp4 = _fingerprint4(project, rec)
        shapes = [o.Shape for o in part_objects(project)]
        spec, tool_r = cutter_spec(tool)
        key = _memo_key(project, op, shapes, (cy, cz), radius, spec, dict(p, _flute=flute))
        hit = _MEMO.get(key) if key is not None else None
        if hit is None:
            progress.phase("Preparing the part mesh", busy=True)  # allègement : 30 à 80 s sans unités [FZ8 C038]
            model = RotaryModel(shapes, (cy, cz), mesh_tol=p["mesh_tol"])
            extent = (model.r_max, model.x_min, model.x_max, model.r_part)
        else:
            extent = hit[0]
        r_max, x_min, x_max, r_part = extent
        from .rotary_scallop import resolve_stepover

        step = resolve_stepover(spec, p, r_max)
        _check_part_in_stock(r_part, radius, op.Label)
        if p.get("spiral"):
            rot = project.machine.rotary
            turns = math.ceil((x_max - x_min) / step) + 2
            limit = rot.max_deg if sign > 0 else (None if rot.min_deg is None else -rot.min_deg)
            if limit is not None and 360.0 * turns > limit + 1e-6:  # A va de 0 à ± 360° x tours
                raise UserError("rotary finishing: the spiral turns the A axis {t:.0f} times ({d:.0f}°), more than its travel ({a:g}° to {b:g}° in the machine profile): use lines along the axis",  # noqa: E501
                                t=turns, d=360.0 * turns, a=rot.min_deg, b=rot.max_deg)
        if hit is None:
            moves, info = rotary_moves(model, radius, cutter_from_spec(spec), tool_r, step, p["sample"], safe,
                                       step_down=p["step_down"], leave=p["leave"], spiral=bool(p.get("spiral")),
                                       spec=spec, flute=flute, refine=True)
            # Refinement can introduce vertical stairs in either direction.
            # Classify them before caching/export so G93 uses the axial feed.
            moves = _plunge_steps(moves, include_rises=True)
            info.update(computed_stepover=step, scallop_radius=r_max, stepover_mode=p["stepover_mode"],
                        scallop_height=p.get("scallop_height", 0.01))
            del model
            info.pop("grid", None)  # tableaux : ni dans le registre (JSON) ni dans la mémoire des calculs
            if key is not None:
                _MEMO[key] = (extent, moves, dict(info))
                while len(_MEMO) > MEMO_MAX:
                    _MEMO.pop(next(iter(_MEMO)))
        else:
            moves, info = list(hit[1]), dict(hit[2])
        # son calcul ne contourne pas le mandrin : une coupe dedans est refusée, un frôlement signalé
        generated += [tr_msg(w) for w in _chuck_check(project, rec, tool, moves, radius, spec, refuse_cuts=True)]
        rec["info"] = info
        limit = info.get("flute_limit")
        if flute and info.get("engagement", 0.0) > flute + 1e-6:
            generated.append(tr_msg(Msg("the tool goes {d:.1f} mm into the material, deeper than its cutting length {f:.1f} mm: set a roughing step down, or rough the part first",  # noqa: E501
                                d=info["engagement"], f=flute)))
    elif kind in KINDS4:
        moves, info, hit, extra = _generate4(project, op, rec, (cy, cz), radius)
        rec["info"] = info
        limit = info.get("flute_limit")
        generated += [tr_msg(w) for w in extra]  # remplacés à chaque calcul
        if flute and info.get("engagement", 0.0) > flute + 1e-6:
            generated.append(tr_msg(Msg("the tool goes {d:.1f} mm into the material, deeper than its cutting length {f:.1f} mm: set a roughing step down, or rough the part first",  # noqa: E501
                                d=info["engagement"], f=flute)))
        if flute and info.get("rest_depth", 0.0) > flute + 1e-6:
            generated.append(tr_msg(Msg("the tilted rest pass goes {d:.1f} mm below the radial pass, deeper than the cutting length {f:.1f} mm: rough the part with a smaller tool first",  # noqa: E501
                                d=info["rest_depth"], f=flute)))
    else:
        raise UserError("unknown rotary operation {kind}", kind=kind)
    if kind not in ("wrap_contour", "wrap_pocket") and info.get("step_down_capped"):
        generated.append(tr_msg(Msg(flutelimit.STEP_CAPPED, s=p["step_down"], f=flute)))
    if limit:  # alerter et limiter : coupe bornée, zone laissée, fraise plus longue proposée ; export non bloqué
        rec["flute_limit"] = flutelimit.mirrored(limit) if sign < 0 else limit
        generated.append(tr_msg(flutelimit.warning(rec["flute_limit"], tool, project.library)))
    else:
        rec.pop("flute_limit", None)
    air = info.get("air_left") if kind in ("rotary3d", "rotary4_finish") else None
    if air:  # finition sans ébauche : brut laissé là où la fraise ne trouve pas la pièce (C136, décision)
        air = flutelimit.mirrored(air) if sign < 0 else air
        generated.append(tr_msg(Msg(AIR_WARNING, zones=flutelimit.describe(air), n=air["points"])))
    if not moves:
        raise UserError("{op}: no toolpath (nothing to cut)", op=op.Label)
    if kind not in KINDS4:
        # entry above the chuck; its "diameter unknown" note stays a 4-axis warning (these operations never
        # checked the chuck: the path stays "computed")
        zones, _notes = keepout_zones(project.machine, wrapmod.stock_x_range(project.job), radius)
        moves = _clear_entry(moves, zones, radius, safe)
    # 4 axes : surcharges d'avance propres à l'opération comprises
    values = project.effective_values(rec) if kind in KINDS4 else rec["values"]
    max_a_rate = project.machine.rotary.max_feed_deg_min
    stats = {}
    lines = gcode_lines(moves, radius, (cy, cz), sign, values["feed_mm_min"], values["plunge_feed_mm_min"],
                        max_a_rate, stats, _post_precision(project.machine))
    if stats.get("slowed"):
        generated.append(tr_msg(Msg("A axis max feed {m:.0f} deg/min: the feed is reduced on {n} of {t} cutting moves (down to {f:.0f} mm/min, near the axis)",  # noqa: E501
                            m=max_a_rate, n=stats["slowed"], t=stats["cuts"], f=stats["min_feed"])))
    gcode = wrapmod.path_gcode(lines)
    same = kind in ("rotary3d",) + tuple(KINDS4) and hit is not None and list(op.Gcode) == list(gcode)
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
    if kind == "rotary3d":
        rec["fp4"] = fp4
    project._save_registry(reg)
    project.doc.recompute()
    return lines, moves


def _wrap_flute_limit(wires, radius, missing, flute):
    """Zone laissée par un contour ou une poche enroulés bornés à la goujure : tout le dessin (étendue X, angles du
    dessin déroulé), ``missing`` mm sous la goujure."""
    xs, ys = [], []
    for w in wires:
        bb = w.BoundBox
        xs += [bb.XMin, bb.XMax]
        ys += [bb.YMin, bb.YMax]
    a0, a1 = math.degrees(min(ys) / radius), math.degrees(max(ys) / radius)
    zone = {"x0": float(min(xs)), "x1": float(max(xs)), "a0": round(a0, 3), "a1": round(a1, 3),
            "depth": float(missing)}
    return {"flute": float(flute), "depth": float(missing), "needed": float(flute) + float(missing), "points": 0,
            "zones": [zone]}


def _generate4(project, op, rec, center, radius):
    """Ébauche ou finition 4 axes d'une opération du projet : ``(moves, info, memo trouvé, avertissements)``.
    Corps de l'outil (queue, porte-outil de l'assemblage), mandrin et contre-pointe posés comme obstacles puis
    contrôlés sur tout le parcours ; la finition part du brut de son ébauche (``from_rough``) si elle est donnée."""
    zones, warnings = keepout_zones(project.machine, wrapmod.stock_x_range(project.job), radius)
    fp4 = _fingerprint4(project, rec)  # [S5] avant le calcul : un relief modifié pendant lui reste à recalculer
    moves, info, hit, _stock = _compute4(project, op, rec, center, radius, zones)
    rec["fp4"] = fp4
    tool = project.library.tool(rec["tool_id"])
    warnings = list(warnings) + _chuck_check(project, rec, tool, moves, radius, cutter_spec(tool)[0])
    return moves, info, hit, warnings


def _chuck_check(project, rec, tool, moves, radius, spec, refuse_cuts=False):
    """Mandrin (mors compris) et contre-pointe du profil contre la fraise (vraie forme), la queue et le porte-outil
    de l'assemblage : frôlements des coupes (``keepout_near_misses``) ; ``refuse_cuts`` : refus d'une coupe qui y
    entre (cotes réelles, sans marge ; les rapides ne comptent pas), seulement avertie si le diamètre du mandrin
    n'est pas dans le profil (zone supposée au rayon du brut)."""
    zones, _notes = keepout_zones(project.machine, wrapmod.stock_x_range(project.job), radius)
    if not zones:
        return []
    asm, _tool, holder = project.library.resolve_assembly(rec["assembly_id"])
    bodies = tool_bodies(tool, asm, holder)
    try:
        cutter = cutter_from_spec(spec)
    except UserError:
        cutter = None  # forme non prise en charge : cylindre (prudent)
    tool_r = tool.geometry.diameter / 2.0
    if refuse_cuts:
        try:
            check_keepout(moves, zones, radius, tool_r, bodies, cutter=cutter, margin=0.0, cuts_only=True)
        except UserError as exc:
            if project.machine.rotary.chuck_diameter_mm:
                raise
            # mandrin inconnu : sa zone n'est que le rayon du brut (supposée) ; signalé, pas refusé
            return [exc]
    # 4 axes (``refuse_cuts`` faux) : le calcul pose la fraise et ses corps sur les zones grossies de la marge
    return keepout_near_misses(moves, zones, radius, tool_r, bodies, cutter=cutter,
                               kept_margin=None if refuse_cuts else KEEPOUT_MARGIN)


def _rough_of(project, op, p):
    """Opération d'ébauche 4 axes dont part la finition ``op`` : ``(op, record)`` ; refus si elle n'existe plus,
    n'est plus une ébauche 4 axes, est désactivée ou vient après la finition dans le programme."""
    problem = _rough_problem(project, op, p)
    if problem is not None:
        raise UserError(problem[0], **problem[1])
    return project.doc.getObject(p["from_rough"]), project.registry[p["from_rough"]]


def _rough_problem(project, op, p):
    """Raison (gabarit, paramètres) pour laquelle la finition ``op`` ne peut pas partir de son ébauche, ou None."""
    from .export import _is_active

    rough = project.doc.getObject(p["from_rough"])
    rrec = project.registry.get(p["from_rough"]) if rough is not None else None
    if rrec is None or rrec.get("kind") != "rotary4_rough":
        return ("4-axis finishing {op}: its roughing operation {name} no longer exists",
                {"op": op.Label, "name": p["from_rough"]})
    group = list(project.job.Operations.Group)
    if not _is_active(rough) or rough not in group or op not in group or group.index(rough) > group.index(op):
        return ("4-axis finishing {op}: its roughing {name} must be active and come before it in the program",
                {"op": op.Label, "name": rough.Label})
    return None


def _key4(project, op, rec, center, radius, zones):
    """Clé de la mémoire des calculs d'une opération 4 axes et ce qui sert à la calculer, sans rien calculer :
    ``(clé ou None, p, tool, flute, shapes, spec, tool_r, bodies, start_key, stock_x)``."""
    kind = rec["kind"]
    p = dict(defaults(kind), **rec["params"])
    p["stepover_mode"] = rec["params"].get("stepover_mode", "manual")
    safe = p["safe_margin"]
    if not (safe > 0):
        raise UserError("4-axis machining: the safe height must be above the stock (positive)")
    tool = project.library.tool(rec["tool_id"])
    flute = float(tool.geometry.flute_length or 0.0) or None
    shapes = [o.Shape for o in part_objects(project)]
    spec, tool_r = cutter_spec(tool)
    asm, _tool, holder = project.library.resolve_assembly(rec["assembly_id"])
    bodies = tool_bodies(tool, asm, holder)
    start_key = None
    if kind == "rotary4_rest":
        prior = _previous_ops(project, op)
        if not prior:
            raise UserError(REST4_NO_PREVIOUS, op=op.Label)
        start_key = ("rest", _paths_digest(prior))  # mémoire : mêmes parcours d'avant, même matière laissée
    if kind == "rotary4_finish" and p.get("from_rough"):
        rough, rrec = _rough_of(project, op, p)
        rasm, rtool, rholder = project.library.resolve_assembly(rrec["assembly_id"])
        start_key = (rough.Name, json_key(rrec["params"]), rrec["tool_id"], rrec["assembly_id"],
                     tool_bodies(rtool, rasm, rholder), cutter_spec(rtool)[0], rtool.geometry.flute_length)
    stock_x = wrapmod.stock_x_range(project.job)
    key = _memo_key(project, op, shapes, center, radius, spec,
                    dict(p, _kind=kind, _bodies=bodies, _zones=zones, _start=start_key, _stock_x=stock_x, _flute=flute))
    return key, p, tool, flute, shapes, spec, tool_r, bodies, start_key, stock_x


def memo_hit(project, op):
    """Vrai si le calcul 4 axes de ``op`` est déjà dans la mémoire des calculs (même clé que ``_compute4``) : il
    sera rendu tout de suite, sans durée à estimer. Sans rien calculer ; faux au moindre doute (estimation
    complète). Une reprise dont les parcours précédents changent en route peut manquer la mémoire malgré tout."""
    from .indexing import check_machine

    try:
        rec = project.registry[op.Name]
        if rec.get("kind") not in ("rotary4_rough", "rotary4_finish", "rotary4_rest"):
            return False
        cy, cz, _sign = check_machine(project.machine)
        radius = wrapmod.radius_of_stock(project.job)
        zones, _notes = keepout_zones(project.machine, wrapmod.stock_x_range(project.job), radius)
        key = _key4(project, op, rec, (cy, cz), radius, zones)[0]
    except Exception:
        return False
    return key is not None and key in _MEMO


def _stickout(project, rec):
    """Sortie d'outil (mm) de l'assemblage de l'opération, ou None : au-dessus, les corps sont le porte-outil."""
    asm = project.library.resolve_assembly(rec["assembly_id"])[0]
    return getattr(asm, "stickout", None) or None


def _compute4(project, op, rec, center, radius, zones):
    """Parcours 4 axes (mémoire des calculs) : ``(moves, info, memo trouvé, brut laissé ou None)``. Contrôles
    (mandrin, contre-pointe, corps contre la matière restante) faits avant toute mise en mémoire."""
    kind = rec["kind"]
    key, p, tool, flute, shapes, spec, tool_r, bodies, start_key, stock_x = _key4(project, op, rec, center, radius,
                                                                                  zones)
    safe = p["safe_margin"]
    start = None
    if kind == "rotary4_finish" and p.get("from_rough"):
        rough, rrec = _rough_of(project, op, p)
        _m, _i, _h, start = _compute4(project, rough, rrec, center, radius, zones)
    hit = _MEMO.get(key) if key is not None else None
    if hit is not None:
        return list(hit[1]), dict(hit[2]), hit, hit[3]
    if kind == "rotary4_rest":
        from . import sim_rotary

        progress.phase("Mapping the stock left by the previous operations", busy=True)  # ~4 min [FZ8 C043]
        left, excess, simulated = sim_rotary.rest_map(project, op, p["resolution"])
        if not simulated:
            raise UserError(REST4_NO_PREVIOUS, op=op.Label)
    progress.phase("Preparing the part mesh", busy=True)  # allègement : 30 à 80 s sans unités [FZ8 C038]
    model = RotaryModel(shapes, center, obstacles=_obstacles(zones), mesh_tol=p["mesh_tol"])
    _check_part_in_stock(model.r_part, radius, op.Label)
    cutter = cutter_from_spec(spec)
    if kind == "rotary4_rough":
        moves, info, stock = rough_moves(model, radius, cutter, tool_r, p["stepover"], p["sample"], safe,
                                         p["step_down"], p["leave"], spec=spec, bodies=bodies, stock_x=stock_x,
                                         flute=flute)
        top = 0.0
    elif kind == "rotary4_rest":
        moves, info = rest4_moves(model, radius, cutter, tool_r, p["stepover"], p["sample"], safe, left, excess,
                                  excess_min=p["excess_min"], tilt=bool(p.get("tilt", True)), tilt_deg=p["tilt_deg"],
                                  rest_threshold=p["rest_threshold"], spec=spec, bodies=bodies, stock_x=stock_x,
                                  stickout=_stickout(project, rec))
        stock, top = None, None  # corps contrôlés contre la matière restante locale (``rest4_moves``)
        del left, excess
    else:
        from .rotary_scallop import resolve_stepover

        step = resolve_stepover(spec, p, model.r_max)
        moves, info = finish_moves(model, radius, cutter, tool_r, step, p["sample"], safe,
                                   tilt_deg=p["tilt_deg"], rest_threshold=p["rest_threshold"], start=start,
                                   spec=spec, bodies=bodies, tilt=bool(p.get("tilt", True)), stock_x=stock_x,
                                   flute=flute)
        info.update(computed_stepover=step, scallop_radius=model.r_max, stepover_mode=p["stepover_mode"],
                    scallop_height=p.get("scallop_height", 0.01))
        stock, top = None, (0.0 if start is None else start.top())
    del model
    for k in ("grid", "across"):  # tableaux, infini : ni dans le registre (JSON) ni utiles après le calcul
        info.pop(k, None)
    moves = _lift_rapids(moves, zones, radius, safe, max([tool_r] + [rb for rb, _a in bodies]))
    moves = _clear_entry(moves, zones, radius, safe)
    check_keepout(moves, zones, radius, tool_r, bodies, cutter=cutter)
    stickout = _stickout(project, rec)
    if start is not None and kind == "rotary4_finish":
        check_bodies_clear_stock(moves, bodies, radius, start, stickout=stickout)  # matière autour du corps (C156)
    elif top is not None:
        check_bodies_clear(moves, bodies, radius, top, stickout=stickout)
    if key is not None:
        _MEMO[key] = ((), moves, dict(info), stock)
        while len(_MEMO) > MEMO_MAX:
            _MEMO.pop(next(iter(_MEMO)))
    return moves, info, None, stock


def _lift_rapids(moves, zones, radius, safe, reach):
    """Remontées au-dessus des zones interdites : quand la fraise (ou un corps, rayon ``reach``) passe à portée d'une
    zone en X, les rapides faits à la hauteur de sécurité ``safe`` montent au rayon de la zone + ``KEEPOUT_MARGIN``
    (comme ``_clear_entry``). Les coupes, elles, contournent déjà la zone (obstacle du calcul). Tous ces rapides
    montent ensemble : un rapide entre deux hauteurs différentes descendrait en biais au-dessus de la zone."""
    near = [r + KEEPOUT_MARGIN - radius for x0, x1, r, _n in zones
            if any(x0 - KEEPOUT_MARGIN - reach < m[1] < x1 + KEEPOUT_MARGIN + reach for m in moves)]
    clear = max(near, default=safe)
    if clear <= safe:
        return moves
    return [(m[0], m[1], m[2], clear) + tuple(m[4:]) if m[0] == "rapid" and abs(m[3] - safe) < 1e-9 else m
            for m in moves]


def _previous_ops(project, op):
    """Objets du programme (habillages compris) actifs et placés avant ``op`` qui coupent (outil connu, pas un
    palpage) : la matière qu'ils laissent est celle de la reprise 4 axes ``op``."""
    from . import dressups as dressupmod

    reg = project.registry
    out = []
    for obj in project.operations():
        base = dressupmod.base_operation(obj)
        if base.Name == op.Name:
            break
        rec = reg.get(base.Name) or {}
        if getattr(base, "Active", True) is not False and rec.get("tool_id") and rec.get("kind") != "probe":
            out.append(obj)
    return out


def _paths_digest(objs):
    """Empreinte des parcours calculés de ``objs`` (clé de la mémoire des calculs de la reprise 4 axes)."""
    import hashlib

    h = hashlib.sha256()
    for obj in objs:
        h.update(obj.Name.encode("utf-8"))
        h.update(obj.Path.toGCode().encode("utf-8"))
    return h.hexdigest()


def _clear_entry(moves, zones, radius, safe):
    """Entrée et sortie de l'opération au-dessus des zones interdites : la fraise arrive d'une position inconnue
    (opération précédente) et repart vers une autre ; un rapide à cette hauteur au premier et au dernier point."""
    if not moves:
        return moves
    clear = max([safe] + [r + KEEPOUT_MARGIN - radius for _x0, _x1, r, _n in zones])
    first, last = moves[0], moves[-1]
    return ([("rapid", first[1], first[2], max(clear, first[3])) + tuple(first[4:])] + list(moves)
            + [("rapid", last[1], last[2], max(clear, last[3])) + tuple(last[4:])])


#: refus : porte-outil (au-dessus de la sortie d'outil) contre la matière restante ; {e} : mm à sortir en plus
BODIES_HOLDER_REFUSAL = "4-axis machining: the tool holder (radius {r:.1f} mm, {a:.1f} mm above the tip) would rub the stock left around the tool, down to {d:.1f} mm from the axis: lengthen the tool stickout by at least {e} mm, or rough with a bigger tool first"  # noqa: E501
#: refus : queue de l'outil (sous la sortie d'outil : la sortir ne la remonte pas) ; {e} : mm de partie utile en plus
BODIES_SHANK_REFUSAL = "4-axis machining: the tool shank (radius {r:.1f} mm, {a:.1f} mm above the tip) would rub the stock left around the tool, down to {d:.1f} mm from the axis: use a tool with at least {e} mm more reach (longer cutting length or neck), or rough with a bigger tool first"  # noqa: E501
#: marge ajoutée aux mm manquants du message de refus des corps, avant l'arrondi au mm au-dessus
BODIES_EXTRA_MARGIN = 0.5


def _refuse_body(rb, above, d, missing, stickout):
    """Refus d'un corps (rayon ``rb``, ``above`` mm au-dessus de la pointe) descendu à ``d`` de l'axe, à ``missing``
    mm sous la matière : le message dit combien de mm il faut gagner (marge comprise, arrondi au mm au-dessus).
    Porte-outil (au-dessus de ``stickout``) : sortir l'outil d'autant ; queue : une partie utile plus longue."""
    e = max(1, int(math.ceil(missing + BODIES_EXTRA_MARGIN - 1e-9)))
    holder = stickout is not None and above >= float(stickout) - 1e-6
    raise UserError(BODIES_HOLDER_REFUSAL if holder else BODIES_SHANK_REFUSAL, r=rb, a=above, d=d, e=e)


def check_bodies_clear(moves, bodies, stock_radius, top=0.0, stickout=None):
    """Refuse (``UserError``) un parcours où un corps au-dessus de la pointe (queue plus large, porte-outil) descend
    sous la matière restante la plus haute (rayon ``stock_radius + top``) pendant une coupe ou une plongée : le corps
    frotterait le brut que la fraise, plus étroite, n'a pas enlevé autour de lui. Distance au plus court (hauteur de
    la pointe dans le repère tourné). ``stickout`` : sortie d'outil (corps au-dessus = porte-outil), pour le
    message."""
    np = _np()
    cuts = [m[3] for m in moves if m[0] != "rapid"]
    if not cuts or not bodies:
        return
    low = float(np.min(cuts)) + stock_radius
    for rb, above in bodies:
        if low + above < stock_radius + top - 1e-6:
            _refuse_body(rb, above, low + above, stock_radius + top - (low + above), stickout)


def check_bodies_clear_stock(moves, bodies, stock_radius, start, stickout=None):
    """Comme ``check_bodies_clear``, contre la matière laissée par l'ébauche ``start`` (``RotaryStock``) AUTOUR du
    corps, pas la plus haute de tout le brut (C156 : finition de la figurine refusée parce qu'il restait du brut
    entier loin de la fraise). Pour chaque coupe ou plongée dont le corps descend sous la matière la plus haute :
    lignes radiales de l'ébauche à moins du rayon du corps en X ; une ligne (matière pleine de l'axe à son rayon)
    gêne si elle monte au-dessus du bas du corps dans la bande de sa largeur (repère tourné : corps vertical au
    décalage ``dy``). Hors des X de l'ébauche : brut entier."""
    np = _np()
    feed = [m for m in moves if m[0] != "rapid"]
    if not feed or not bodies:
        return
    x = np.array([m[1] for m in feed], dtype=float)
    psi = np.array([m[2] for m in feed], dtype=float) / stock_radius  # angle de A (repère tourné)
    h = np.array([m[3] for m in feed], dtype=float) + stock_radius
    dy = np.array([m[4] if len(m) > 4 else 0.0 for m in feed], dtype=float)
    top = stock_radius + start.top()
    zs = np.minimum(start.z + start.across, 0.0)
    xs, thetas = start.xs, start.thetas
    dx = float(np.min(np.diff(xs))) if len(xs) > 1 else 1.0
    worst = None
    for rb, above in bodies:
        hb = h + above  # bas du corps, le long de l'axe de la fraise
        sus = np.flatnonzero(np.hypot(dy, hb) < top - 1e-6)
        if not len(sus):
            continue
        # matière la plus haute de chaque ligne à moins de ``rb`` (plus un pas) en X du corps
        w = int(math.ceil(rb / max(dx, 1e-9))) + 1
        zmax = zs.copy()
        for s in range(1, w + 1):
            zmax[:, s:] = np.maximum(zmax[:, s:], zs[:, :-s])
            zmax[:, :-s] = np.maximum(zmax[:, :-s], zs[:, s:])
        for c in range(0, len(sus), 2000):
            q = sus[c:c + 2000]
            i = np.clip(np.searchsorted(xs, x[q]), 0, len(xs) - 1)
            out = (x[q] - rb < xs[0] - start.reach - 1e-9) | (x[q] + rb > xs[-1] + start.reach + 1e-9)
            rs = stock_radius + np.where(out[:, None], 0.0, zmax[:, i].T)  # (coupes, lignes)
            phi = thetas[None, :] - psi[q, None]
            cs, sn = np.cos(phi), np.sin(phi)
            b = hb[q, None]
            with np.errstate(divide="ignore", invalid="ignore"):
                r1 = np.where(cs > 1e-9, b / cs, np.inf)  # la ligne entre sous le bas du corps à ce rayon
            y0, y1 = r1 * sn, rs * sn
            d = dy[q, None]
            hit = (cs > 1e-9) & (rs > r1) & (np.minimum(y0, y1) <= d + rb) & (np.maximum(y0, y1) >= d - rb)
            if not hit.any():
                continue
            miss = np.where(hit, rs * cs - b, -np.inf).max(axis=1)
            k = int(np.argmax(miss))
            if worst is None or miss[k] > worst[3]:
                worst = (rb, above, float(np.hypot(dy[q[k]], hb[q[k]])), float(miss[k]))
    if worst is not None:
        _refuse_body(*worst, stickout)


#: révision du calcul 4 axes dans l'empreinte : un parcours d'une version d'avant (finition 4 axes en marches sur les
#: parois raides, creux entre deux points non suivis) est « à recalculer », l'export le refuse
GEN4 = 5


_MODEL_FP_MEMO = {}


def part_objects(project):
    """Objets du groupe Modèle du job qui forment la pièce 4 axes, sans les clones des dessins 2D (vecteurs dessinés
    ou importés et leurs faces : plats, sans solide). Avant, dessiner un rectangle dans un projet rotatif rendait les
    opérations 4 axes « à recalculer » et le recalcul automatique les mettait en échec (C115)."""
    from . import importers

    out = []
    for obj in project.job.Model.Group:
        shape = getattr(obj, "Shape", None)
        if shape is None:
            continue
        # boîte gardée par forme : celle de la figurine maillée (578 000 faces) coûtait 0,2 s à chaque empreinte
        key = (getattr(project.doc, "Uid", project.doc.Name), obj.Name)
        held = _FLAT_MEMO.get(key)
        if held is None or not held[0].isSame(shape):
            # surface d'un maillage importé (ou son clone) : un relief, jamais un dessin plat ; sa boîte (1,15 M
            # faces : 1,4 s) n'est pas lue, comme dans l'estimation F9 (test_n6_f9_estimate). Un dessin, même de
            # milliers de faces (texte, logo vectorisé), reste reconnu par sa forme.
            flat = not importers.is_mesh_model(obj) and not shape.isNull() and \
                not shape.countElement("Solid") and shape.BoundBox.ZLength <= 1e-6
            if len(_FLAT_MEMO) >= 64:
                _FLAT_MEMO.clear()
            held = _FLAT_MEMO[key] = (shape, flat)
        if not held[1]:
            out.append(obj)
    return out


_FLAT_MEMO = {}


def _model_fingerprint(project):
    """Persistent model geometry, ignoring display meshes and OCC check flags.

    FCStd round trips change tiny numerical residues and the BREP checked flag. Normalize
    numbers to 1e-9 mm so reopening does not invalidate paths; all surfaces, curves, topology
    and placements remain part of the digest (a bounding box would miss local relief edits).
    """
    import hashlib
    import re

    out = []
    for obj in part_objects(project):
        shape = obj.Shape
        # The memo keeps the shape alive: an OCC hashCode alone can be reused by a new shape allocated at the
        # freed address after a model edit, which would return the old digest (edit missed).
        key = (getattr(project.doc, "Uid", project.doc.Name), obj.Name)
        held = _MODEL_FP_MEMO.get(key)
        hit = held[2] if held is not None and held[0].isSame(shape) and held[1] == repr(shape.Placement) else None
        saved = _saved_model_digest(obj) if hit is None else None  # [L1] rouvert : maillage non relu
        if saved is not None:
            hit = saved
            if len(_MODEL_FP_MEMO) >= 32:
                _MODEL_FP_MEMO.clear()
            _MODEL_FP_MEMO[key] = (shape, repr(shape.Placement), hit)
        if hit is None:
            from .sim import _mesh_source
            mesh = _mesh_source(shape)
            if mesh is not None:
                # Imported triangle surfaces: hash their exact triangles without serializing
                # hundreds of MB of BREP (the figurine has 578,258 faces).
                np = _np()
                points, facets = mesh
                digest = hashlib.sha256(np.round(points, 9).astype("<f8").tobytes())
                digest.update(np.asarray(facets, dtype="<i8").tobytes())
                hit = digest.hexdigest()
            else:
                brep = shape.cleaned().exportBrepToString()
                brep = re.sub(r"(?m)^[01]{7}\s*$", "", brep)
                brep = re.sub(r"(?<!\S)[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?(?!\S)",
                              lambda m: "%.9f" % (round(float(m.group()), 9) + 0.), brep)
                hit = hashlib.sha256(brep.encode("utf-8")).hexdigest()
            if len(_MODEL_FP_MEMO) >= 32:
                _MODEL_FP_MEMO.clear()
            _MODEL_FP_MEMO[key] = (shape, repr(shape.Placement), hit)
        out.append((obj.Name, hit))
    return out


#: [L1] empreinte du relief d'une pièce issue d'un maillage, enregistrée avec le projet : ``[clé légère, empreinte]``
MODEL_DIGEST_PROPERTY = "CAM2027ModelDigest"


def _light_model_key(obj):
    """Clé d'une pièce issue d'un maillage lue sans ses faces ni ses triangles : placements de la pièce, de ses
    surfaces et de leurs maillages d'origine, nombres de points et de facettes et boîte de ces maillages ; None si
    ce n'est pas une telle pièce."""
    import json

    from . import importers

    if not importers.is_mesh_model(obj):
        return None
    sources = [obj] if importers.is_mesh_surface(obj) else [
        s for s in getattr(obj, "Objects", None) or [] if importers.is_mesh_surface(s)]
    out = [obj.Name, repr(obj.Placement)]
    for src in sources:
        mesh = src.Document.getObject(src.Name[:-len("_surface")]) if src.Name.endswith("_surface") else None
        kernel = getattr(mesh, "Mesh", None)
        if kernel is None:
            return None
        out.append([src.Name, repr(src.Placement), repr(mesh.Placement), kernel.CountPoints, kernel.CountFacets,
                    repr(kernel.BoundBox)])
    return json.dumps(out)


def _saved_model_digest(obj):
    """[L1] Empreinte du relief enregistrée avec le projet (``store_model_digests``) si la pièce n'a pas changé depuis
    l'ouverture : ses surfaces ont encore les faces reconstruites à l'ouverture (``importers.restored_shape``) et sa clé
    légère est la même. Sinon None (empreinte calculée). Juste après l'ouverture de la carpe, la calculer relisait et
    contrôlait 1,15 M triangles dans le fil de l'interface (5,8 s figées, Astra C108)."""
    import json

    from . import importers

    raw = getattr(obj, MODEL_DIGEST_PROPERTY, "") if MODEL_DIGEST_PROPERTY in obj.PropertiesList else ""
    if not raw:
        return None
    try:
        key, digest = json.loads(raw)
    except (ValueError, TypeError):
        return None
    sources = [obj] if importers.is_mesh_surface(obj) else [
        s for s in getattr(obj, "Objects", None) or [] if importers.is_mesh_surface(s)]
    if not sources:
        return None
    for src in sources:
        restored = importers.restored_shape(src)
        if restored is None or not restored.isSame(src.Shape):
            return None
    if not obj.Shape.isPartner(sources[0].Shape) or key != _light_model_key(obj):
        return None
    return digest


def store_model_digests(doc):
    """[L1] Avant l'enregistrement : empreinte du relief de chaque pièce issue d'un maillage, si elle est connue pour
    sa forme actuelle (déjà calculée dans la session), enregistrée dans la pièce avec sa clé légère ; reprise à la
    réouverture (``_saved_model_digest``). L'objet ne passe pas pour modifié ni à recalculer."""
    import json

    uid = getattr(doc, "Uid", doc.Name)
    for obj in doc.Objects:
        held = _MODEL_FP_MEMO.get((uid, obj.Name))
        known = MODEL_DIGEST_PROPERTY in obj.PropertiesList
        if held is None and not known:
            continue
        key = _light_model_key(obj)
        if key is None:
            continue
        shape = obj.Shape
        if held is not None and held[0].isSame(shape) and held[1] == repr(shape.Placement):
            value = json.dumps([key, held[2]])
        elif _saved_model_digest(obj) is not None:  # rouverte, inchangée : l'empreinte enregistrée reste juste
            continue
        else:  # pièce changée sans nouvelle empreinte : l'ancienne ne doit pas être reprise à la réouverture
            value = ""
        if getattr(obj, MODEL_DIGEST_PROPERTY, "") == value:
            continue
        touched = "Touched" in obj.State
        if MODEL_DIGEST_PROPERTY not in obj.PropertiesList:
            obj.addProperty("App::PropertyString", MODEL_DIGEST_PROPERTY, "CAM2027",
                            "Fingerprint of the 3D relief when the project was saved (not read again when reopened)")
            obj.setEditorMode(MODEL_DIGEST_PROPERTY, 2)
            obj.setPropertyStatus(MODEL_DIGEST_PROPERTY, ["Output", "NoRecompute"])
        setattr(obj, MODEL_DIGEST_PROPERTY, value)
        proxy = getattr(obj, "Proxy", None)
        if hasattr(proxy, "props_changed_clear"):  # clone Draft : rien à recalculer
            proxy.props_changed_clear()
        if not touched:
            obj.purgeTouched()


def _fingerprint4(project, rec):
    """Empreinte de ce dont dépend un parcours 4 axes hors de ses réglages : profil de l'axe A, brut, assemblage
    (sortie d'outil, porte-outil) et, pour une finition, l'ébauche dont elle part (réglages, outil, empreinte)."""
    import json

    def one(r):
        asm = project.library.assembly(r["assembly_id"])
        holder = project.library.holder(asm.holder_id) if asm.holder_id else None
        return [r.get("params"), r.get("tool_id"), asm.stickout, holder.to_dict() if holder else None,
                cutter_spec(project.library.tool(r["tool_id"]))[0]]

    try:
        # brut rond : ses propriétés (rayon, longueur, placement), pas sa boîte englobante, qui change avec la
        # triangulation de l'affichage (R 24,5 : 24,4837 dans l'interface, 24,5 rouvert sans) : toute opération 4
        # axes aurait été « à recalculer » après une réouverture
        st = project.job.Stock
        pl = st.Placement
        height = getattr(st, "Height", 0.0)
        stock = [round(float(v), 6) for v in (wrapmod.radius_of_stock(project.job), getattr(height, "Value", height),
                                              pl.Base.x, pl.Base.y, pl.Base.z) + tuple(pl.Rotation.Q)]
        # Exact geometry, including local relief edits that leave the bounding box unchanged.
        # Use the persistent BREP digest, not OCC hashCode (different after reopening a project).
        model = _model_fingerprint(project)
        data = [GEN4, project.machine.rotary.to_dict(), stock, one(rec), model]
        name = (rec.get("params") or {}).get("from_rough")
        rrec = project.registry.get(name) if name else None
        if rrec is not None:
            data.append(one(rrec))
        if rec.get("kind") == "rotary4_rest":
            data.append(_previous_key(project, rec))
        return json.dumps(data, sort_keys=True, default=str)
    except Exception as exc:  # assemblage disparu... : empreinte introuvable, l'export le dira
        return "unknown: %s" % exc


def _previous_key(project, rec):
    """Ce dont dépend la matière laissée avant la reprise 4 axes ``rec`` : opérations actives d'avant (ordre,
    réglages, outil, empreinte des opérations 4 axes)."""
    from . import dressups as dressupmod

    reg = project.registry
    out = []
    for obj in project.operations():
        base = dressupmod.base_operation(obj)
        r = reg.get(base.Name) or {}
        if r.get("tool_controller") == rec.get("tool_controller"):
            return out
        if getattr(base, "Active", True) is not False:
            out.append([obj.Name, r.get("kind"), r.get("params"), r.get("tool_id"), r.get("assembly_id"),
                        r.get("index_deg"), r.get("fp4")])
    return out


def export_issues(project):
    """Erreurs d'export des opérations 4 axes actives : calculées avec un autre axe A, un autre brut, un autre
    porte-outil ou une autre ébauche que ceux du projet (à recalculer), finition dont l'ébauche est désactivée,
    absente ou placée après elle."""
    from .export import _is_active

    if not project.has_job:
        return []
    out = []
    reg = project.registry
    for op in project.job.Operations.Group:
        rec = reg.get(op.Name)
        if not rec or rec.get("kind") not in (*KINDS4, "rotary3d") or not _is_active(op):
            continue
        if rec.get("fp4") != _fingerprint4(project, rec):
            out.append(("error", Msg("4-axis operation {op} was computed for another model, A axis, stock, tool holder or roughing: recompute it",  # noqa: E501
                                     op=op.Label)))
            continue
        p = rec.get("params") or {}
        if rec["kind"] == "rotary4_finish" and p.get("from_rough"):
            problem = _rough_problem(project, op, p)
            if problem is not None:
                out.append(("error", Msg(problem[0], **problem[1])))
    return out + flutelimit.export_warnings(project)


def is_stale4(project, rec):
    """Opération 4 axes calculée avec un autre axe A, un autre brut, un autre porte-outil ou une autre ébauche que
    ceux du projet (« à recalculer » dans la liste des opérations ; l'export la refuse).

    [L2] Surface allégée encore vide (faces en reconstruction à la réouverture, interface rafraîchie pendant ce
    temps) : rien à comparer, l'opération n'est pas périmée. Avant, la carpe rouverte était « À recalculer » et le
    recalcul automatique pouvait relancer l'ébauche sur une pièce vide (C110)."""
    if rec.get("kind") not in (*KINDS4, "rotary3d"):
        return False
    if _model_pending(project):
        return False
    return rec.get("fp4") != _fingerprint4(project, rec)


def _model_pending(project):
    """Pièce maillée (surface d'un gros maillage ou son clone) dont la forme n'est pas encore reconstruite."""
    from . import importers

    try:
        return any(importers.is_mesh_model(o) and o.Shape.isNull() for o in project.job.Model.Group
                   if getattr(o, "Shape", None) is not None)
    except Exception:  # job absent... : ``_fingerprint4`` le dira
        return False


def json_key(params):
    import json

    return json.dumps(params, sort_keys=True, default=str)


#: coût d'un angle de calcul 4 axes (s, un processus) : ``EST_PER_TRI`` par triangle du modèle (tri des facettes,
#: surface OpenCamLib) plus ``EST_PER_POINT`` par point de la ligne. Mesuré sur la carpe koï de l'utilisateur
#: (ébauche fraise plate 6, 61 lignes, 8 processus, machine chargée) : 141 s avec le maillage allégé (314 000
#: triangles, allègement compris), 1 923 s avec le maillage entier (1,15 M : plus lent que proportionnel, la
#: valeur sous-estime donc le maillage entier). L'avancement corrige l'estimation par la vitesse mesurée.
EST_PER_TRI = 2.2e-5
EST_PER_POINT = 5.0e-4
#: appels par angle (ligne et ses milieux, subdivisions suivantes ; finition : passes inclinées des deux côtés)
EST_CALLS = {"rotary3d": 1.5, "rotary4_rough": 1.5, "rotary4_finish": 4.0, "rotary4_rest": 4.0}
#: allègement du maillage (s par triangle d'origine, une fois par maillage et par tolérance)
EST_REDUCE_PER_TRI = 2.8e-5


def _model_triangles(project):
    """Triangles de la pièce du job : ceux des maillages importés (sans les lire), sinon ~20 par face ;
    ``(triangles, triangles de maillage, longueur X de la pièce)``."""
    from . import importers

    total = meshed = 0
    x0, x1 = float("inf"), -float("inf")
    for obj in part_objects(project):
        shape = obj.Shape
        if shape.isNull():
            continue
        sources = [obj] + list(getattr(obj, "Objects", None) or [])
        mesh = surface = None
        for src in sources:
            if importers.is_mesh_surface(src) and src.Name.endswith("_surface"):
                mesh, surface = src.Document.getObject(src.Name[:-len("_surface")]), src
                break
        if mesh is not None and hasattr(mesh, "Mesh"):
            n = int(mesh.Mesh.CountFacets)
            total += n
            meshed += n
            # boîte des sommets du maillage, placée comme la pièce : celle de la surface (1,15 M faces) prenait
            # 1,4 s à chaque estimation, soit 3 à 4 s de gel à l'ouverture d'une opération 4 axes (carpe)
            bb = _mesh_box(mesh.Mesh.BoundBox, shape.Placement.multiply(surface.Shape.Placement.inverse()))
        else:
            total += 20 * int(shape.countElement("Face"))
            bb = shape.BoundBox
        x0, x1 = min(x0, bb.XMin), max(x1, bb.XMax)
    return total, meshed, (x1 - x0 if x1 > x0 else 0.0)


def _mesh_box(box, placement):
    """Boîte englobante de ``box`` déplacée par ``placement`` (ses 8 coins : exacte pour une translation)."""
    import FreeCAD

    out = FreeCAD.BoundBox()
    for i in range(8):
        out.add(placement.multVec(box.getPoint(i)))
    return out


def estimate_seconds(project, kind, params, tool):
    """Durée estimée du calcul d'une opération rotative (s), avant de le lancer : angles x appels x (triangles du
    modèle, allégé si ``mesh_tol`` > 0, et points de ligne) / processus, plus l'allègement du maillage s'il n'est
    pas encore fait. Ordre de grandeur (machine de l'utilisateur), pas une promesse. None hors finition 3D et 4 axes."""
    plan = estimate_plan(project, kind, params, tool)
    return None if plan is None else plan[0]


def estimate_plan(project, kind, params, tool):
    """``(secondes estimées, angles à calculer)`` d'une opération rotative (``estimate_seconds``) ; les angles
    servent d'unités à l'avancement (``progress``). None hors finition 3D et 4 axes."""
    if kind not in EST_CALLS:
        return None
    import os

    from . import parallel_rotary
    from .rotary_scallop import resolve_stepover

    p = dict(defaults(kind), **(params or {}))
    radius = wrapmod.radius_of_stock(project.job)
    total, meshed, length = _model_triangles(project)
    tol = float(p.get("mesh_tol") or 0.0)
    reduce_s = 0.0
    n_tri = total
    if tol > 0 and meshed >= meshlod.MIN_TRIANGLES:
        n_tri = total - meshed + int(meshed * meshlod.EXPECTED_RATIO)
        reduce_s = meshed * EST_REDUCE_PER_TRI
    step = p["stepover"]
    if kind in ("rotary3d", "rotary4_finish") and p.get("stepover_mode", "scallop") == "scallop":
        try:
            step = resolve_stepover(cutter_spec(tool)[0], p, radius)
        except (UserError, ValueError, KeyError):
            pass
    angles = max(4, int(math.ceil(2.0 * math.pi * radius / max(step, 1e-3))))
    points = 4.0 * max(2.0, length / max(p["sample"], 1e-3))
    workers = max(1, min(parallel_rotary.MAX_WORKERS, (os.cpu_count() or 2) - 1))
    per_angle = EST_PER_TRI * n_tri + EST_PER_POINT * points
    units = int(math.ceil(angles * EST_CALLS[kind]))
    return reduce_s + units * per_angle / workers, units


PART_OUT_OF_STOCK = "{op}: the part (radius {r:.2f} mm) is larger than the round stock (Ø{sd:.2f} mm, radius {s:.2f} mm); a round stock of at least Ø{d:.1f} mm fits"


def _check_part_in_stock(r_part, radius, op_label):
    """Même règle que l'import (``modelplace.radial_overflow``, 1e-6 mm) sur les sommets de la vraie pièce
    (``RotaryModel.r_part``) ; le message nomme l'opération calculée (ébauche, finition, reprise) [N6 FZ7]."""
    if r_part > radius + 1e-6:
        from .modelplace import fitting_diameter

        raise UserError(PART_OUT_OF_STOCK, op=op_label, r=r_part, s=radius, sd=2.0 * radius,
                        d=fitting_diameter(r_part))  # [N6 H2] diamètre qui tient, même arrondi que l'import


def _post_precision(machine):
    """Décimales du post-processeur (``--precision=N`` de ses arguments ; 3 par défaut, comme le post grbl)."""
    import re

    m = re.search(r"--precision[= ](\d+)", machine.post_processor_args or "")
    return min(4, int(m.group(1))) if m else 3


def check_tool(kind, tool):
    """UserError si la stratégie rotative ``kind`` refuse la fraise ``tool``."""
    if kind == "rotary4_rough" and tool.tool_type not in ROUGH4_TOOLS:
        raise UserError("4-axis roughing needs a milling cutter (flat, ball, bull nose, V, engraving or tapered)")
    if kind == "rotary4_finish" and tool.tool_type not in FINISH4_TOOLS:
        raise UserError("4-axis finishing needs a milling cutter (flat, ball, bull nose, V, engraving or tapered)")
    if kind == "rotary4_rest" and tool.tool_type not in REST4_TOOLS:
        raise UserError("4-axis rest machining needs a ball, V or tapered ball end mill")
    if kind == "rotary3d" or kind in KINDS4:
        make_cutter(tool)
    elif tool.tool_type not in WRAP_TOOLS + CONE_TOOLS:
        raise UserError("wrapped contour and pocket need a milling cutter (flat, ball, bull nose, V, engraving or tapered)")


def check_base(kind, base):
    """UserError si le dessin déroulé ``base`` ne convient pas au contour ou à la poche enroulés."""
    wrapmod.check_drawing(base)  # modèle 3D ou dessin démesuré : refusé avant de créer quoi que ce soit
    if kind == "wrap_pocket":
        check_pocket_contours(wrapmod.drawing_wires(base), base)


def add_operation(project, kind, name, assembly_id, preset_id, base=None, params=None):
    """Crée une opération rotative continue (``KINDS``) ; ``base`` : dessin déroulé (contour, poche).

    Retourne ``(op, record)``. Même enregistrement que la gravure enroulée (préfixe ``CAM2027Wrap`` : contrôle
    matière 3 axes sauté, opération sur A)."""
    import FreeCAD
    import Path.Op.Custom as Custom

    from ..tools import bridge
    from .indexing import check_machine, sync

    if kind not in KINDS and kind not in KINDS4:
        raise UserError("unknown rotary operation {kind}", kind=kind)
    check_machine(project.machine)
    surface = kind == "rotary3d" or kind in KINDS4
    if not surface and not base:
        raise UserError("wrapped machining: select the unrolled drawing")
    if not surface:
        check_base(kind, base)
    wrapmod.allow_job_without_model()  # job sans pièce (brut rond seul) : parcours construit quand même
    job = project.job
    asm, tool, holder = project.library.resolve_assembly(assembly_id)
    check_tool(kind, tool)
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
    # Explicit callers supplying only a step retain the legacy/manual API.
    params = dict(params or {})
    if kind in ("rotary3d", "rotary4_finish") and "stepover" in params and "stepover_mode" not in params:
        params["stepover_mode"] = "manual"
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


def update_operation(project, op, assembly_id=None, preset_id=None, base=None, **params):
    """Nouveaux réglages, outil (``assembly_id``, ``preset_id``) ou dessin déroulé (``base``), puis calcul ; s'il
    échoue, l'opération d'avant est remise (outil, réglages ; le parcours n'a pas changé)."""
    kind = project.registry[op.Name]["kind"]
    if assembly_id:
        check_tool(kind, project.library.resolve_assembly(assembly_id)[1])
    if base is not None and kind not in ("rotary3d",) + tuple(KINDS4):
        check_base(kind, base)
    if kind in ("rotary3d", "rotary4_finish") and "stepover" in params and "stepover_mode" not in params:
        params["stepover_mode"] = "manual"

    def change(rec):
        rec["params"].update({k: v for k, v in params.items() if v is not None})
        if base is not None and kind not in ("rotary3d",) + tuple(KINDS4):
            rec["wrap_base"] = [[obj.Name, list(subs)] for obj, subs in base]

    return project.edit_wrap_operation(op, assembly_id, preset_id, change, lambda: generate(project, op))
