# SPDX-License-Identifier: LGPL-2.1-or-later
"""Contour 2D (moteur CAM2027) : stratégie ``contour2027``.

Remplace ``Path.Op.Profile`` pour les contours et découpes : contours fermés (pièce entière vue de dessus sans
sélection, faces planes horizontales, arêtes ou dessins fermés), décalés **exactement** par OpenCascade
(``makeOffset2D`` : droites et arcs restent des droites et des arcs, les courbes libres deviennent des biarcs),
émis en G1 / G2 / G3 : pas de polyligne fine.

- compensation extérieure (``Outside``), intérieure (``Inside``) ou centre sur la ligne (``On``) ; trous d'une
  face usinés du côté opposé (la fraise reste hors de la matière de la face) ;
- avalant (``Climb`` : matière à droite du sens d'avance, broche horaire) ou opposition (``Conventional``) ;
- passes de profondeur de la profondeur de départ à la profondeur finale, contour par contour (trous d'abord) ;
- surépaisseur radiale (``StockToLeave``) et passe de finition à pleine profondeur (``FinishingPass``), entrée
  et sortie en arc tangent dans la saignée de l'ébauche ;
- descente d'un niveau au suivant en **rampe le long du contour** (angle ``RampAngle``), ou en **hélice** sur le
  cercle de l'arc d'entrée (``EntryStyle = Helix``) ; aucune plongée verticale dans la matière (la seule descente
  verticale se fait au-dessus de la profondeur de départ, ou dans la saignée déjà ouverte pour la finition) ;
- entrée / sortie en arc tangent côté libre (``LeadInOut``, rayon ``LeadRadius``, 0 = rayon de la fraise) :
  arc d'entrée au niveau précédent, arc de sortie au niveau atteint puis liaison au départ de l'arc d'entrée,
  aux mêmes positions à chaque niveau (chaque mouvement n'enlève qu'une passe axiale) ; rayon réduit, puis
  arcs abandonnés, s'ils entrent dans la pièce ;
- attaches (``TabCount``, ``TabWidth``, ``TabHeight``) placées automatiquement, réparties sur le périmètre et
  calées sur les plus longs segments droits, loin du départ ; la fraise passe au-dessus (pentes à 45°) ;
- dogbones aux coins intérieurs vifs (``Dogbones``) : aller-retour sur la bissectrice jusqu'à toucher le coin.
"""

import math

import FreeCAD
import Part

from ..i18n import Msg, UserError

KIND = "contour2027"
#: tolérance des biarcs qui remplacent les courbes libres (mm)
ARC_TOL = 0.002
#: angle au-delà duquel une jonction entre deux éléments est un coin (deg)
CORNER_DEG = 2.0
#: pente des côtés d'une attache (tan 45°)
TAB_SLOPE = 1.0
#: marge de sécurité des tests « dans la pièce » des arcs d'entrée (mm)
GUARD_EPS = 0.01
#: pas d'échantillonnage des tests des arcs d'entrée et des liaisons (mm)
SAMPLE = 0.25

V = FreeCAD.Vector


# -- éléments plans : ("L", p0, p1) / ("A", p0, p1, centre, ccw, balayage) -------------------------------

def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def _add(a, b, k=1.0):
    return (a[0] + k * b[0], a[1] + k * b[1])


def _unit(v):
    n = math.hypot(v[0], v[1])
    return (v[0] / n, v[1] / n) if n > 1e-12 else (0.0, 0.0)


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _left(t):
    return (-t[1], t[0])


def _right(t):
    return (t[1], -t[0])


def seg_length(seg):
    if seg[0] == "L":
        return math.dist(seg[1], seg[2])
    return math.dist(seg[1], seg[3]) * seg[5]


def seg_point(seg, d):
    """Point à la distance ``d`` du début de l'élément."""
    if seg[0] == "L":
        L = seg_length(seg)
        k = d / L if L > 1e-12 else 0.0
        return (seg[1][0] + k * (seg[2][0] - seg[1][0]), seg[1][1] + k * (seg[2][1] - seg[1][1]))
    _k, p0, _p1, c, ccw, _sw = seg
    r = math.dist(p0, c)
    a = math.atan2(p0[1] - c[1], p0[0] - c[0]) + (d / r if ccw else -d / r)
    return (c[0] + r * math.cos(a), c[1] + r * math.sin(a))


def seg_tangent(seg, d):
    if seg[0] == "L":
        return _unit(_sub(seg[2], seg[1]))
    p = seg_point(seg, d)
    radial = _unit(_sub(p, seg[3]))
    return _left(radial) if seg[4] else _right(radial)


def seg_split(seg, d0, d1):
    """Morceau de l'élément entre les distances ``d0`` et ``d1``."""
    a, b = seg_point(seg, d0), seg_point(seg, d1)
    if seg[0] == "L":
        return ("L", a, b)
    r = math.dist(seg[1], seg[3])
    return ("A", a, b, seg[3], seg[4], (d1 - d0) / r)


def seg_reverse(seg):
    if seg[0] == "L":
        return ("L", seg[2], seg[1])
    return ("A", seg[2], seg[1], seg[3], not seg[4], seg[5])


def _xy(v):
    return (v.x, v.y)


def edge_segments(edge):
    """Éléments plans d'une arête dans le sens de son paramètre : droites, arcs coupés en quarts de tour au
    plus, courbes libres en biarcs (``toBiArcs``)."""
    c = edge.Curve
    u0, u1 = edge.FirstParameter, edge.LastParameter
    if isinstance(c, (Part.Line, Part.LineSegment)):
        a, b = _xy(edge.valueAt(u0)), _xy(edge.valueAt(u1))
        return [("L", a, b)] if math.dist(a, b) > 1e-9 else []
    if isinstance(c, Part.Circle) and abs(abs(c.Axis.z) - 1.0) < 1e-9:
        n = max(1, int(math.ceil((u1 - u0) / (math.pi / 2.0) - 1e-9)))
        ccw = c.Axis.z > 0
        out = []
        for k in range(n):
            a = _xy(edge.valueAt(u0 + (u1 - u0) * k / n))
            b = _xy(edge.valueAt(u0 + (u1 - u0) * (k + 1) / n))
            out.append(("A", a, b, _xy(c.Center), ccw, (u1 - u0) / n))
        return out
    try:
        bs = c.toBSpline(u0, u1)
        geoms = bs.toBiArcs(ARC_TOL)
    except Exception:
        geoms = None
    if not geoms:  # repli : polyligne fine (courbe que les biarcs refusent)
        pts = [_xy(p) for p in edge.discretize(Deflection=ARC_TOL)]
        return [("L", a, b) for a, b in zip(pts, pts[1:]) if math.dist(a, b) > 1e-9]
    out = []
    for g in geoms:
        out.extend(edge_segments(g.toShape()))
    return out


def wire_loop(wire):
    """Éléments chaînés d'un contour fermé (chaque arête dans le sens du parcours)."""
    parts = [edge_segments(e) for e in wire.OrderedEdges]
    parts = [p for p in parts if p]
    if not parts:
        return []
    out = []
    for k, p in enumerate(parts):
        if out:
            cur = out[-1][2]
            if math.dist(cur, p[-1][2]) < math.dist(cur, p[0][1]):
                p = [seg_reverse(s) for s in reversed(p)]
        elif len(parts) > 1:
            nxt = parts[1]
            end, start = p[-1][2], p[0][1]
            dn = min(math.dist(end, nxt[0][1]), math.dist(end, nxt[-1][2]))
            ds = min(math.dist(start, nxt[0][1]), math.dist(start, nxt[-1][2]))
            if ds < dn:
                p = [seg_reverse(s) for s in reversed(p)]
        out.extend(p)
    return out


def signed_area(loop):
    pts = []
    for s in loop:
        pts.append(s[1])
        if s[0] == "A":
            pts.append(seg_point(s, seg_length(s) / 2.0))
    return 0.5 * sum(_cross(a, b) for a, b in zip(pts, pts[1:] + pts[:1]))


class Loop(object):
    """Contour fermé parcouru par la fraise : éléments, longueurs cumulées, côté de la matière."""

    def __init__(self, segs, mat_right, offset):
        self.segs = segs
        self.mat_right = mat_right  # matière à droite du sens d'avance (avalant)
        self.offset = offset  # distance du contour à la géométrie (rayon + surépaisseur ; 0 sur la ligne)
        self.cum = [0.0]
        for s in segs:
            self.cum.append(self.cum[-1] + seg_length(s))
        self.length = self.cum[-1]

    def locate(self, s):
        s = s % self.length
        lo, hi = 0, len(self.segs) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.cum[mid] <= s:
                lo = mid
            else:
                hi = mid - 1
        return lo, s - self.cum[lo]

    def point(self, s):
        i, d = self.locate(s)
        return seg_point(self.segs[i], d)

    def tangent(self, s):
        i, d = self.locate(s)
        return seg_tangent(self.segs[i], d)

    def free_normal(self, s):
        t = self.tangent(s)
        return _left(t) if self.mat_right else _right(t)

    def project(self, p):
        """Position (abscisse) du point du contour le plus proche de ``p``."""
        best = (float("inf"), 0.0)
        for i, s in enumerate(self.segs):
            L = seg_length(s)
            if s[0] == "L":
                d = _sub(s[2], s[1])
                k = max(0.0, min(1.0, ((p[0] - s[1][0]) * d[0] + (p[1] - s[1][1]) * d[1]) / (L * L))) if L > 0 else 0.0
                q = _add(s[1], d, k)
                cand = (math.dist(p, q), self.cum[i] + k * L)
            else:
                n = max(2, int(L / 0.05))
                cand = min((math.dist(p, seg_point(s, L * j / n)), self.cum[i] + L * j / n) for j in range(n + 1))
            best = min(best, cand)
        return best[1]

    def corners(self):
        """Coins vifs tournés à l'opposé de la matière (coins intérieurs de la pièce) : ``{k: (direction,
        longueur)}`` de l'os qui touche le coin de la géométrie, au début de l'élément ``k``."""
        out = {}
        sin_min = math.sin(math.radians(CORNER_DEG))
        n = len(self.segs)
        for k in range(n):
            a, b = self.segs[k - 1], self.segs[k]
            t_in = seg_tangent(a, seg_length(a))
            t_out = seg_tangent(b, 0.0)
            turn = _cross(t_in, t_out)
            cosang = t_in[0] * t_out[0] + t_in[1] * t_out[1]
            if abs(turn) < sin_min and cosang > 0:
                continue
            if (turn > 0) != self.mat_right:  # coin tourné vers la matière : arrondi par le décalage, rien à faire
                continue
            mat = _right if self.mat_right else _left
            n1, n2 = mat(t_in), mat(t_out)
            dot = n1[0] * n2[0] + n1[1] * n2[1]
            if dot < -0.95:  # coin presque en épingle : os trop long
                continue
            reach = math.hypot(n1[0] + n2[0], n1[1] + n2[1]) * self.offset / (1.0 + dot)
            bone = reach - self.offset
            if bone > 0.005:
                out[k] = (_unit(_add(n1, n2)), bone)
        return out


def oriented_loop(segs, want_ccw, mat_right, offset):
    if (signed_area(segs) > 0) != want_ccw:
        segs = [seg_reverse(s) for s in reversed(segs)]
    return Loop(segs, mat_right, offset)


# -- géométrie à contourner --------------------------------------------------------------------------------

def _flat(face):
    """Face plane horizontale ramenée à Z = 0 ; None sinon."""
    if face.BoundBox.ZLength > 1e-6:
        return None
    f = face.copy()
    f.translate(V(0, 0, -face.BoundBox.ZMin))
    return f


def silhouette(shape):
    """Contour extérieur vu de dessus d'un solide (trous bouchés, comme le contour FreeCAD sans sélection)."""
    import TechDraw

    faces = []
    for solid in (shape.Solids or [shape]):
        try:
            wire = TechDraw.findShapeOutline(solid, 1, V(0, 0, 1))
            f = _flat(Part.Face(wire))
        except Exception:
            f = None
        if f is not None and f.Area > 1e-6:
            faces.append(f)
    if not faces:
        return []
    out = faces[0].fuse(faces[1:]).removeSplitter() if len(faces) > 1 else faces[0]
    return [simplify_face(f) for f in out.Faces]


def simplify_face(face, tol=0.005):
    """Contours faits seulement de droites (maillage STL, silhouette) : points alignés à ``tol`` près fusionnés
    (Douglas-Peucker), pour ne pas émettre des centaines de G1 de quelques centièmes."""
    wires = []
    changed = False
    for w in face.Wires:
        edges = w.OrderedEdges
        if len(edges) < 8 or not all(isinstance(e.Curve, (Part.Line, Part.LineSegment)) for e in edges):
            wires.append(w)
            continue
        loop = wire_loop(w)
        pts = [s[1] for s in loop]
        keep = _douglas(pts + [pts[0]], tol)[:-1]
        if len(keep) < 3:
            wires.append(w)
            continue
        changed = changed or len(keep) < len(pts)
        wires.append(Part.makePolygon([V(x, y, 0) for x, y in keep] + [V(keep[0][0], keep[0][1], 0)]))
    if not changed:
        return face
    try:
        out = Part.makeFace(wires, "Part::FaceMakerBullseye")
        return out.Faces[0] if out.Faces else face
    except Exception:
        return face


def _douglas(pts, tol):
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        a, b = pts[i], pts[j]
        ab = _sub(b, a)
        L = math.hypot(ab[0], ab[1])
        best, k = -1.0, None
        for m in range(i + 1, j):
            p = pts[m]
            d = abs(_cross(ab, _sub(p, a))) / L if L > 1e-12 else math.dist(p, a)
            if d > best:
                best, k = d, m
        if k is not None and best > tol:
            keep[k] = True
            stack.append((i, k))
            stack.append((k, j))
    return [p for p, f in zip(pts, keep) if f]


def target_faces(base, models):
    """Faces planes à Z = 0 à contourner depuis ``[(objet, sous-éléments)]`` : faces planes horizontales choisies,
    contours fermés d'arêtes choisies, dessins fermés, silhouette d'un solide choisi sans sous-élément ou, sans
    sélection, de chaque corps du job. Retourne ``(faces, arêtes ouvertes ignorées)``."""
    faces, open_edges = [], 0
    items = list(base or [])
    if not items:
        for m in models or []:
            shape = getattr(m, "Shape", None)
            if shape is not None and not shape.isNull():
                faces.extend(silhouette(shape))
        if len(faces) > 1:
            # [T1] silhouette de toute la pièce : corps empilés réunis (chauffage Vz330 : le contour de la plaque
            # du dessus, seul, descendait à travers le socle jusqu'au fond, 30,8 mm d'entaille)
            faces = [simplify_face(f) for f in faces[0].fuse(faces[1:]).removeSplitter().Faces]
        return faces, 0
    for obj, subs in items:
        shape = getattr(obj, "Shape", None)
        if shape is None or shape.isNull():
            continue
        subs = [s for s in (subs or []) if s]
        if not subs:
            if shape.Solids:
                faces.extend(silhouette(shape))
                continue
            flat = [f for f in (_flat(f) for f in shape.Faces) if f is not None]
            if flat:
                faces.extend(flat)
                continue
            subs = ["Edge%d" % (i + 1) for i in range(len(shape.Edges))]
        edges = []
        for name in subs:
            el = shape.getElement(name)
            if name.startswith("Face"):
                f = _flat(el) if isinstance(el.Surface, Part.Plane) else None
                if f is None:
                    from .operations import _face_shadow

                    f = _face_shadow(el)
                    f = _flat(f) if f is not None else None
                if f is not None:
                    faces.append(f)
            elif name.startswith("Edge"):
                edges.append(el)
        if edges:
            flat_edges = []
            for e in edges:
                e = e.copy()
                e.translate(V(0, 0, -e.BoundBox.ZMin))
                flat_edges.append(e)
            closed = []
            for group in Part.sortEdges(flat_edges):
                w = Part.Wire(group)
                if w.isClosed():
                    closed.append(w)
                else:
                    open_edges += len(group)
            if closed:
                try:
                    made = Part.makeFace(closed, "Part::FaceMakerBullseye")
                    faces.extend(made.Faces)
                except Exception:
                    faces.extend(Part.Face(w) for w in closed)
    return faces, open_edges


def offset_face(face, d):
    """``face`` grossie de ``d`` (réduite si ``d`` < 0), trous compris (``flatfinish._grown`` : chaque contour
    décalé seul) ; liste de faces, vide si rien ne reste."""
    from .flatfinish import _grown

    if abs(d) < 1e-9:
        return [face]
    outer = _grown(Part.Face(face.OuterWire), d)
    if outer is None:
        return []
    res = outer
    for w in face.Wires:
        if w.isSame(face.OuterWire):
            continue
        hole = _grown(Part.Face(w), -d)
        if hole is not None and hole.Faces:
            res = res.cut(hole)
    return [f for f in res.Faces if f.Area > 1e-9]


def face_loops(face, side, offset, climb, holes=True):
    """Contours de la fraise autour d'une face (trous d'abord) et nombre de contours perdus (trop étroits)."""
    if not holes:
        face = Part.Face(face.OuterWire)
    d = {"Outside": offset, "Inside": -offset}.get(side, 0.0)
    n_in = len(face.Wires)
    faces = offset_face(face, d)
    loops = []
    n_out = 0
    for f in faces:
        outer = f.OuterWire
        ws = [w for w in f.Wires if not w.isSame(outer)] + [outer]
        for w in ws:
            segs = wire_loop(w)
            if not segs:
                continue
            n_out += 1
            is_outer = w.isSame(outer)
            material_inside = (side != "Inside") == is_outer
            want_ccw = material_inside != climb
            loops.append(oriented_loop(segs, want_ccw, climb, offset if side != "On" else 0.0))
    return loops, max(0, n_in - n_out), faces


# -- parcours ----------------------------------------------------------------------------------------------

class Moves(object):
    """Mouvements émis : ``("G0"|"G1", x, y, z)`` ou ``("G2"|"G3", x, y, z, i, j)``."""

    def __init__(self):
        self.out = []
        self.pos = None

    def rapid_to(self, p, clearance, safe):
        self.out.append(("G0", None, None, clearance))
        self.out.append(("G0", p[0], p[1], clearance))
        self.out.append(("G0", p[0], p[1], safe))
        self.pos = (p[0], p[1], safe)

    def line(self, p, z):
        if self.pos is not None and math.dist(self.pos[:2], p) < 1e-7 and abs(self.pos[2] - z) < 1e-7:
            return
        self.out.append(("G1", p[0], p[1], z))
        self.pos = (p[0], p[1], z)

    def seg(self, seg, z):
        """Élément ``seg`` (depuis la position courante) jusqu'à la hauteur ``z``."""
        if seg[0] == "L" or seg[5] < 1e-7:
            self.line(seg[2], z)
            return
        start = self.pos
        self.out.append(("G3" if seg[4] else "G2", seg[2][0], seg[2][1], z, seg[3][0] - start[0], seg[3][1] - start[1]))
        self.pos = (seg[2][0], seg[2][1], z)

    def retract(self, clearance):
        self.out.append(("G0", None, None, clearance))
        self.pos = None


def _arc_through(a, b, c, ccw):
    """Arc ``a`` -> ``b`` de centre ``c`` (balayage dans le sens donné)."""
    a0 = math.atan2(a[1] - c[1], a[0] - c[0])
    a1 = math.atan2(b[1] - c[1], b[0] - c[0])
    sweep = (a1 - a0) % (2 * math.pi) if ccw else (a0 - a1) % (2 * math.pi)
    return ("A", a, b, c, ccw, sweep)


class Tabs(object):
    """Attaches d'un contour : abscisses des centres, demi-largeur du plateau (fraise comprise), hauteur."""

    def __init__(self, loop, centres, half, top):
        self.loop, self.centres, self.half, self.top = loop, centres, half, top

    def kinks(self, z_low):
        D = max(0.0, (self.top - z_low) / TAB_SLOPE)
        out = []
        for c in self.centres:
            out.extend((c - self.half - D, c - self.half, c + self.half, c + self.half + D))
        return out

    def height(self, s):
        P = self.loop.length
        best = -float("inf")
        for c in self.centres:
            d = abs((s - c + P / 2.0) % P - P / 2.0)
            best = max(best, self.top - max(0.0, d - self.half) * TAB_SLOPE)
        return best


def walk(mv, loop, s0, length, z0, z1, ramp, tabs=None, bones=None):
    """Parcourt ``loop`` depuis l'abscisse ``s0`` sur ``length`` : Z de ``z0`` à ``z1`` sur les ``ramp`` premiers
    mm puis à ``z1``, relevé au-dessus des attaches ; os aux coins après la rampe. Retourne l'abscisse finale."""
    P = loop.length
    U = length
    z_low = min(z0, z1)
    marks = {0.0, U}
    if 0.0 < ramp < U:
        marks.add(ramp)
    k0 = int(math.floor(s0 / P))
    for k in range(int(U / P) + 2):  # bornes des éléments (tours successifs)
        for c in loop.cum:
            u = c + (k + k0) * P - s0
            if 0.0 < u < U:
                marks.add(u)
    if tabs is not None and tabs.centres and z_low < tabs.top:
        for kink in tabs.kinks(z_low):
            for k in range(-1, int(U / P) + 3):
                u = kink + (k + k0) * P - s0
                if 0.0 < u < U:
                    marks.add(u)
    marks = sorted(marks)

    def znom(u):
        return z1 if u >= ramp or ramp <= 0 else z0 + (z1 - z0) * u / ramp

    def zt(u):
        return tabs.height(s0 + u) if tabs is not None and tabs.centres and z_low < tabs.top else -float("inf")

    pieces = []
    for ua, ub in zip(marks, marks[1:]):
        if ub - ua < 1e-9:
            continue
        ga, gb = zt(ua) - znom(ua), zt(ub) - znom(ub)
        if ga * gb < 0:  # la rampe croise une pente d'attache : coupure au croisement
            um = ua + (ub - ua) * ga / (ga - gb)
            pieces += [(ua, um), (um, ub)]
        else:
            pieces.append((ua, ub))
    n = len(loop.segs)
    for ua, ub in pieces:
        i, da = loop.locate(s0 + ua)
        if seg_length(loop.segs[i]) - da < 1e-7:  # sur la borne : début de l'élément suivant
            i, da = (i + 1) % n, 0.0
        seg = loop.segs[i]
        L = seg_length(seg)
        db = min(da + (ub - ua), L)
        z = max(znom(ub), zt(ub))
        mv.seg(seg_split(seg, da, db), z)
        if bones and L - db < 1e-6 and ub > ramp + 1e-9:
            hit = bones.get((i + 1) % n)
            if hit is not None:
                b, length_b = hit
                p = (mv.pos[0], mv.pos[1])
                mv.line(_add(p, b, length_b), z)
                mv.line(p, z)
    return (s0 + U) % P


def _start(loop):
    """Abscisse de départ : milieu du plus long segment droit (arcs d'entrée et attaches s'y placent bien)."""
    best = None
    for i, s in enumerate(loop.segs):
        if s[0] == "L":
            L = seg_length(s)
            if best is None or L > best[0]:
                best = (L, loop.cum[i] + L / 2.0)
    return best[1] if best else 0.0


def place_tabs(loop, count, width, radius, height, s0, keep_out, blocked=None):
    """Centres des attaches : répartis sur le périmètre depuis le départ, chacun calé au milieu du plus proche
    segment droit assez long (plateau + pentes), hors de la zone de départ ``[s0 - keep_out[0], s0 + keep_out[1]]``
    et des abscisses ``c`` où ``blocked(c, pied de l'attache)`` est vrai (arc de sortie, retour par la saignée)."""
    if count <= 0 or loop.length <= 0:
        return []
    P = loop.length
    foot = width + 2.0 * radius + 2.0 * height / TAB_SLOPE
    straights = []
    for i, s in enumerate(loop.segs):
        L = seg_length(s)
        if s[0] == "L" and L >= foot:
            straights.append((loop.cum[i], L))

    def excluded(c):
        d = (c - s0) % P
        if d < keep_out[1] + foot / 2.0 or d > P - keep_out[0] - foot / 2.0:
            return True
        return blocked is not None and blocked(c, foot)

    def apart(c, chosen):
        return all(gap(c, o) >= foot for o in chosen)

    def gap(a, b):
        return abs((a - b + P / 2.0) % P - P / 2.0)

    chosen = []
    for k in range(count):
        target = (s0 + P * (k + 0.5) / count) % P
        cands = []
        for a, L in straights:  # point du segment droit le plus proche de la cible, plateau et pentes compris
            lo, hi = a + foot / 2.0, a + L - foot / 2.0
            cands.append(min(max(target, lo), hi))
        # repli : n'importe où sur le périmètre (contour rond, segments trop courts), au plus près de la cible
        steps = max(8, int(P / (foot / 4.0)))
        rest = [target + P * j / steps for j in range(steps)]
        cands.sort(key=lambda c: gap(c, target))
        cands += sorted(rest, key=lambda c: gap(c, target))
        for c in cands:
            c %= P
            if not excluded(c) and apart(c, chosen):
                chosen.append(c)
                break
    return sorted(chosen)


class Guard(object):
    """Zone interdite au centre de la fraise (la pièce grossie du rayon + surépaisseur, moins une marge) pour les
    arcs d'entrée et les liaisons hors du contour."""

    def __init__(self, faces, side, offset):
        self.side = side
        if side == "On":
            self.faces = []
            return
        d = offset - GUARD_EPS
        self.faces = [g for f in faces for g in offset_face(f, d if side == "Outside" else -d)]

    def ok(self, pts):
        if self.side == "On":
            return True
        for p in pts:
            inside = any(f.isInside(V(p[0], p[1], 0), 1e-6, True) for f in self.faces)
            if inside != (self.side == "Inside"):
                return False
        return True


def _samples(seg):
    L = seg_length(seg)
    n = max(2, int(L / SAMPLE) + 1)
    return [seg_point(seg, L * k / n) for k in range(n + 1)]


def _leads(loop, s_in, s_out, R, guard):
    """Arcs d'entrée (arrivée tangente en ``s_in``) et de sortie (départ tangent en ``s_out``) côté libre, de
    rayon ``R`` réduit jusqu'à tenir hors de la pièce, et liaison sortie -> entrée ; None si rien ne tient."""
    while R >= 0.1:
        p_in, t_in, n_in = loop.point(s_in), loop.tangent(s_in), loop.free_normal(s_in)
        c_in = _add(p_in, n_in, R)
        a = _add(c_in, t_in, -R)
        lead_in = _arc_through(a, p_in, c_in, _cross(_sub(a, c_in), _sub(p_in, c_in)) > 0)
        p_out, t_out, n_out = loop.point(s_out), loop.tangent(s_out), loop.free_normal(s_out)
        c_out = _add(p_out, n_out, R)
        b = _add(c_out, t_out, R)
        lead_out = _arc_through(p_out, b, c_out, _cross(_sub(p_out, c_out), _sub(b, c_out)) > 0)
        link = ("L", b, a)
        if guard.ok(_samples(lead_in) + _samples(lead_out)):
            # liaison droite sortie -> entrée seulement si elle reste hors de la pièce (rampe plus longue qu'un
            # côté : elle couperait un coin) ; sinon retour par la saignée déjà ouverte
            return lead_in, lead_out, (link if guard.ok(_samples(link)) else None), R
        R /= 2.0
    return None


def loop_pieces(loop, s_a, length):
    """Morceaux d'éléments du contour de l'abscisse ``s_a`` sur ``length`` (moins d'un tour)."""
    out = []
    u = 0.0
    n = len(loop.segs)
    while length - u > 1e-7:
        i, d = loop.locate(s_a + u)
        if seg_length(loop.segs[i]) - d < 1e-7:
            i, d = (i + 1) % n, 0.0
        L = seg_length(loop.segs[i])
        e = min(L, d + length - u)
        out.append(seg_split(loop.segs[i], d, e))
        u += e - d
    return out


def _helix_turns(c, start, z0, z1, angle):
    """Demi-tours d'hélice autour de ``c`` passant par ``start`` (sens et Z), nombre entier de tours."""
    r = math.dist(c, start)
    pitch = 2.0 * math.pi * r * math.tan(math.radians(max(angle, 0.1)))
    turns = max(1, int(math.ceil((z0 - z1) / pitch - 1e-9)))
    opposite = _add(c, _sub(c, start))
    return turns, opposite


def contour_moves(loops_by_face, levels, z_start, clearance, safe, radius, opts, finish=None):
    """Mouvements de tous les contours. ``loops_by_face`` : ``[(contours d'ébauche, guard)]`` ;
    ``finish`` : ``[(contours de finition, contours d'ébauche correspondants)]`` (surépaisseur > 0).
    Retourne ``(Moves, statistiques)``."""
    mv = Moves()
    st = {"loops": 0, "ramps": 0, "helix": 0, "leads": 0, "no_leads": 0, "tabs": 0, "bones": 0, "finish": 0,
          "tabs_missing": 0}
    tan = math.tan(math.radians(max(0.5, min(45.0, opts["ramp_angle"]))))
    steps = [a - b for a, b in zip([z_start] + levels[:-1], levels)]
    ramp = max(steps) / tan if steps else 0.0
    for loop, guard, tabs, s0 in loops_by_face:
        st["loops"] += 1
        if loop.length < 1e-6:
            continue
        bones = loop.corners() if opts["dogbones"] else None
        st["bones"] += len(bones or []) * (len(levels) if not finish else len(levels) + 1)
        st["tabs"] += len(tabs.centres) if tabs is not None else 0
        L = ramp
        helix = opts["helix"]
        leads = None
        if opts["leads"]:
            s_out = s0 if helix else (s0 + L) % loop.length
            leads = _leads(loop, s0, s_out, opts["lead_radius"] or radius, guard)
        if helix and leads is None:
            helix = False
        if leads is None:
            st["no_leads"] += 1 if opts["leads"] else 0
        if leads is not None:
            lead_in, lead_out, link, R = leads
            st["leads"] += 1
            mv.rapid_to(lead_in[1], clearance, safe)
        else:
            mv.rapid_to(loop.point(s0), clearance, safe)
        mv.line((mv.pos[0], mv.pos[1]), z_start)  # au-dessus de la matière (profondeur de départ)
        z_prev = z_start
        s = s0
        for k, z in enumerate(levels):
            if leads is not None and (k == 0 or link is not None):
                mv.seg(lead_in, z_prev)
            if helix:
                c = lead_in[3]
                turns, opposite = _helix_turns(c, loop.point(s0), z_prev, z, opts["ramp_angle"])
                ccw = lead_in[4]
                p = loop.point(s0)
                for h in range(2 * turns):
                    za = z_prev + (z - z_prev) * (h + 1) / (2.0 * turns)
                    mv.seg(_arc_through(mv.pos[:2], opposite if h % 2 == 0 else p, c, ccw), za)
                st["helix"] += 1
                s = walk(mv, loop, s0, loop.length, z, z, 0.0, tabs, bones)
            else:
                st["ramps"] += 1
                s = walk(mv, loop, s if leads is None else s0, L + loop.length, z_prev, z, L, tabs, bones)
            if leads is not None:
                mv.seg(lead_out, z)
                if k < len(levels) - 1 and link is not None:
                    mv.seg(link, z)
                elif k < len(levels) - 1:  # retour : arc de sortie à l'envers, puis la saignée jusqu'au départ
                    mv.seg(seg_reverse(lead_out), z)
                    for piece in reversed(loop_pieces(loop, s0, (s - s0) % loop.length)):
                        mv.seg(seg_reverse(piece), z)
            z_prev = z
        mv.retract(clearance)
    for floop, rough_loop, tabs, s0 in finish or []:
        st["finish"] += 1
        bones = floop.corners() if opts["dogbones"] else None
        z = levels[-1]
        leave = rough_loop.offset - floop.offset
        p, t, n = floop.point(s0), floop.tangent(s0), floop.free_normal(s0)
        R = max(radius, leave)
        d = math.sqrt(max(0.0, 2.0 * R * leave - leave * leave))
        x_in = _add(_add(p, t, -d), n, leave)
        x_out = _add(_add(p, t, d), n, leave)
        x_in = rough_loop.point(rough_loop.project(x_in))  # dans la saignée de l'ébauche
        x_out = rough_loop.point(rough_loop.project(x_out))

        def tangent_arc(x, forward):
            v = _sub(x, p)
            lam = (v[0] * v[0] + v[1] * v[1]) / (2.0 * (v[0] * n[0] + v[1] * n[1]))
            c = _add(p, n, lam)
            a, b = (x, p) if forward else (p, x)
            # arrivée (départ) tangente au sens d'avance : sens de rotation donné par la tangente en p
            ccw = _cross(_sub(p, c), t) > 0
            return _arc_through(a, b, c, ccw)

        mv.rapid_to(x_in, clearance, safe)
        mv.line(x_in, z)  # descente dans la saignée déjà ouverte
        if leave > 1e-6:
            mv.seg(tangent_arc(x_in, True), z)
        walk(mv, floop, s0, floop.length, z, z, 0.0, tabs, bones)
        if leave > 1e-6:
            mv.seg(tangent_arc(x_out, False), z)
        mv.retract(clearance)
    return mv, st


def levels_for(start, final, step_down):
    # une passe nulle ou négative donnait une seule passe à pleine profondeur (casse de fraise, T3) : refusée
    from .stockrough import depth_levels

    return depth_levels(start, final, step_down, Msg("2D contour"))


def plan(faces, radius, start, final, step_down, side="Outside", climb=True, leave=0.0, finishing=True,
         ramp_angle=3.0, helix=False, leads=True, lead_radius=0.0, tab_count=0, tab_width=5.0, tab_height=1.5,
         dogbones=False, holes=True, clearance=None, safe=None):
    """Mouvements d'un contour sur des faces planes à Z = 0. Retourne ``(Moves, statistiques)``."""
    if start - final <= 1e-6:
        raise UserError("2D contour: the start depth must be above the final depth")
    clearance = start + 5.0 if clearance is None else clearance
    safe = start + 2.0 if safe is None else safe
    levels = levels_for(start, final, step_down)
    leave = leave if side != "On" else 0.0
    opts = {"ramp_angle": ramp_angle, "helix": helix, "leads": leads, "lead_radius": lead_radius, "dogbones": dogbones and side != "On"}
    tab_top = final + tab_height if tab_count > 0 and tab_height > 0 and final + tab_height < start - 1e-6 else None
    tan = math.tan(math.radians(max(0.5, min(45.0, ramp_angle))))
    steps = [a - b for a, b in zip([start] + levels[:-1], levels)]
    ramp = max(steps) / tan
    rough, finish, narrow, missing = [], [], 0, 0
    # retour par la saignée (arc de sortie à l'envers) à un niveau intermédiaire sous le dessus des attaches
    back = ramp if not helix and tab_top is not None and any(z < tab_top - 1e-9 for z in levels[:-1]) else 0.0
    for face in faces:
        fin_loops, lost, _ = face_loops(face, side, radius if side != "On" else 0.0, climb, holes)
        narrow += lost
        rough_loops = fin_loops
        if leave > 1e-6:
            rough_loops, lost_r, _ = face_loops(face, side, radius + leave, climb, holes)
            narrow += max(0, lost_r - lost)
        guard = Guard([face], side, radius + leave)
        R = lead_radius or radius
        keep = (2.0 * R + radius, 2.0 * R + radius)  # arcs d'entrée et de sortie
        starts = {id(fl): _start(fl) for fl in fin_loops}
        pairs = []  # (contour d'ébauche, contour de finition le plus proche, départ de l'ébauche)
        for rl in rough_loops:
            fl = _nearest(fin_loops, rl)
            if fl is not None:
                s_f = starts[id(fl)]
                anchor = _add(fl.point(s_f), fl.free_normal(s_f), rl.offset - fl.offset)
                pairs.append((rl, fl, rl.project(anchor)))
            else:
                pairs.append((rl, None, _start(rl)))

        def blocked(c, foot, fl):
            # [C2] sur chaque contour d'ébauche (ses abscisses : la rampe y fait plus d'un tour quand elle est plus
            # longue que lui) : arc de sortie au bout de la rampe, retour par la saignée sur sa longueur. La rampe
            # elle-même passe au-dessus des attaches (``walk``), elle n'est plus exclue
            p = fl.point(c)
            for rl, f, s0r in pairs:
                if f is not fl or rl.length <= 0:
                    continue
                Pr = rl.length
                u = rl.project(p)
                if back > 0 and (u - s0r) % Pr < back % Pr + foot / 2.0:
                    return True
                if not helix:
                    e = (u - s0r - ramp) % Pr
                    if e < keep[1] + foot / 2.0 or e > Pr - keep[0] - foot / 2.0:
                        return True
            return False

        tab_xy = {}
        for fl in fin_loops:
            centres = place_tabs(fl, tab_count, tab_width, radius, tab_height, starts[id(fl)], keep,
                                 lambda c, foot, fl=fl: blocked(c, foot, fl)) if tab_top is not None else []
            missing += max(0, tab_count - len(centres))
            tab_xy[id(fl)] = [fl.point(c) for c in centres]
        for rl, fl, s0 in pairs:
            centres = [rl.project(p) for p in tab_xy[id(fl)]] if fl is not None else []
            tabs = Tabs(rl, centres, tab_width / 2.0 + radius, tab_top) if centres else None
            rough.append((rl, guard, tabs, s0))
            if leave > 1e-6 and finishing and fl is not None:
                ftabs = Tabs(fl, [fl.project(p) for p in tab_xy[id(fl)]], tab_width / 2.0 + radius, tab_top) if tab_xy[id(fl)] else None
                finish.append((fl, rl, ftabs, starts[id(fl)]))
    mv, st = contour_moves(rough, levels, start, clearance, safe, radius, opts, finish)
    st["levels"] = len(levels)
    st["narrow"] = narrow
    st["tabs_missing"] = missing
    return mv, st


def _nearest(loops, loop):
    if not loops:
        return None
    p = loop.point(0.0)
    return min(loops, key=lambda fl: math.dist(fl.point(fl.project(p)), p))


def moves_to_commands(moves, horiz_feed, vert_feed):
    import Path

    cmds = []
    last = None
    for m in moves:
        name = m[0]
        if name == "G0":
            params = {"Z": m[3]} if m[1] is None else {"X": m[1], "Y": m[2], "Z": m[3]}
            cmds.append(Path.Command("G0", params))
            if m[1] is not None:
                last = (m[1], m[2], m[3])
            continue
        vertical = last is not None and math.hypot(m[1] - last[0], m[2] - last[1]) < 1e-7
        params = {"X": m[1], "Y": m[2], "Z": m[3], "F": vert_feed if vertical and name == "G1" else horiz_feed}
        if name in ("G2", "G3"):
            params.update({"I": m[4], "J": m[5]})
        cmds.append(Path.Command(name, params))
        last = (m[1], m[2], m[3])
    return cmds


# -- opération FreeCAD -------------------------------------------------------------------------------------

import Path.Op.Base as PathOp  # noqa: E402  (FreeCAD CAM : chargé seulement dans FreeCAD)


class ObjectContour(PathOp.ObjectOp):
    """Opération ``contour2027`` (proxy enregistré dans le document : classe au niveau du module)."""

    def opFeatures(self, obj):
        return (PathOp.FeatureTool | PathOp.FeatureDepths | PathOp.FeatureStepDown | PathOp.FeatureHeights
                | PathOp.FeatureBaseFaces | PathOp.FeatureBaseEdges | PathOp.FeatureCoolant)

    def initOperation(self, obj):
        g = "Contour"
        obj.addProperty("App::PropertyEnumeration", "Side", g, "Outside, inside or on the contour")
        obj.Side = ["Outside", "Inside", "On"]
        obj.addProperty("App::PropertyEnumeration", "Direction", g, "Climb or conventional milling")
        obj.Direction = ["Climb", "Conventional"]
        obj.addProperty("App::PropertyBool", "processHoles", g, "Also contour the holes of the selected faces")
        obj.addProperty("App::PropertyDistance", "StockToLeave", g, "Radial stock left on the walls")
        obj.addProperty("App::PropertyBool", "FinishingPass", g, "Full-depth finishing pass removing the stock to leave")
        obj.addProperty("App::PropertyEnumeration", "EntryStyle", g, "Ramp along the contour or helix")
        obj.EntryStyle = ["Ramp", "Helix"]
        obj.addProperty("App::PropertyAngle", "RampAngle", g, "Ramp (or helix) angle from one level to the next (deg)")
        obj.addProperty("App::PropertyBool", "LeadInOut", g, "Tangent arc entry and exit on the free side")
        obj.addProperty("App::PropertyDistance", "LeadRadius", g, "Radius of the entry and exit arcs (0 = tool radius)")
        obj.addProperty("App::PropertyInteger", "TabCount", g, "Number of holding tabs per contour")
        obj.addProperty("App::PropertyDistance", "TabWidth", g, "Width of the tabs")
        obj.addProperty("App::PropertyDistance", "TabHeight", g, "Height of the tabs above the final depth")
        obj.addProperty("App::PropertyBool", "Dogbones", g, "Reach the sharp inner corners (dogbones)")
        obj.addProperty("App::PropertyString", "Report", g, "Last computation")
        obj.Side = "Outside"
        obj.Direction = "Climb"
        obj.processHoles = True
        obj.StockToLeave = 0.0
        obj.FinishingPass = True
        obj.EntryStyle = "Ramp"
        obj.RampAngle = 3.0
        obj.LeadInOut = True
        obj.LeadRadius = 0.0
        obj.TabCount = 0
        obj.TabWidth = 5.0
        obj.TabHeight = 1.5
        obj.Dogbones = False

    def opSetDefaultValues(self, obj, job):
        # profondeurs connues dès la création (éditeur), comme le contour FreeCAD
        stock = getattr(job, "Stock", None)
        models = [m for m in getattr(job.Model, "Group", []) if getattr(m, "Shape", None) is not None and not m.Shape.isNull()]
        if stock is not None and getattr(stock, "Shape", None) is not None and models:
            obj.OpStartDepth = stock.Shape.BoundBox.ZMax
            obj.OpFinalDepth = min(m.Shape.BoundBox.ZMin for m in models)

    def opUpdateDepths(self, obj):
        # comme le contour FreeCAD : du dessus du brut au dessous de la pièce
        tops = [self.stock.Shape.BoundBox.ZMax] if self.stock is not None and getattr(self.stock, "Shape", None) else []
        bottoms = [m.Shape.BoundBox.ZMin for m in self.model if getattr(m, "Shape", None) is not None and not m.Shape.isNull()]
        if not tops or not bottoms:
            return
        obj.OpStartDepth = tops[0]
        obj.OpFinalDepth = min(bottoms)
        # valeur de repli de FreeCAD (départ 1) sous la finale ; jamais une saisie de l'utilisateur, refusée ou
        # signalée par le calcul [C2]
        if obj.StartDepth.Value < obj.FinalDepth.Value - 1e-6 and abs(obj.StartDepth.Value - 1.0) < 1e-6:
            obj.StartDepth = tops[0]
            obj.FinalDepth = min(bottoms)

    def opExecute(self, obj):
        import Path

        faces, open_edges = target_faces(list(obj.Base or []), self.model)
        if not faces:
            raise UserError("2D contour: no closed contour in the selection")
        mv, st = plan(faces, self.radius, float(obj.StartDepth.Value), float(obj.FinalDepth.Value),
                      float(obj.StepDown.Value), obj.Side, obj.Direction == "Climb", float(obj.StockToLeave.Value),
                      bool(obj.FinishingPass), float(obj.RampAngle.Value), obj.EntryStyle == "Helix",
                      bool(obj.LeadInOut), float(obj.LeadRadius.Value), int(obj.TabCount), float(obj.TabWidth.Value),
                      float(obj.TabHeight.Value), bool(obj.Dogbones), bool(obj.processHoles),
                      float(obj.ClearanceHeight.Value), float(obj.SafeHeight.Value))
        cmds = moves_to_commands(mv.out, self.horizFeed, self.vertFeed)
        if cmds:
            self.commandlist.append(Path.Command("G0", {"Z": obj.ClearanceHeight.Value}))
        self.commandlist.extend(cmds)
        obj.Report = ("%d contour(s), %d level(s), %d ramp(s), %d helix(es), %d with lead arcs, %d without room for "
                      "lead arcs, %d tab(s), %d dogbone(s), %d finishing pass(es), %d contour(s) too narrow for the tool"
                      % (st["loops"], st["levels"], st["ramps"], st["helix"], st["leads"], st["no_leads"], st["tabs"],
                         st["bones"], st["finish"], st["narrow"]))
        if st["tabs_missing"]:  # [C2] attaches demandées sans place : la pièce se libérerait sans prévenir
            obj.Report += ", %d requested tab(s) without room" % st["tabs_missing"]
            FreeCAD.Console.PrintWarning("CAM2027 %s: %d of the requested tabs have no room (contour too short, or "
                                         "tabs taller than the cut)\n" % (obj.Label, st["tabs_missing"]))
        if open_edges:
            obj.Report += ", %d open edge(s) ignored" % open_edges
            FreeCAD.Console.PrintWarning("CAM2027 %s: %d open edge(s) ignored (closed contours only)\n" % (obj.Label, open_edges))


def Create(name, obj=None, parentJob=None):
    """Comme les modules ``Path.Op.*`` : crée l'objet et son proxy dans le document actif."""
    if obj is None:
        obj = FreeCAD.ActiveDocument.addObject("Path::FeaturePython", name)
    obj.Proxy = ObjectContour(obj, name, parentJob)
    return obj


def __getattr__(name):
    # ``operations.create_operation`` cherche le module d'interface (``Command.res``) pour le fournisseur de vue
    if name == "Command":
        from ..gui import flatpage

        return flatpage.command(KIND)
    raise AttributeError(name)
