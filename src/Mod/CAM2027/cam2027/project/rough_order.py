# SPDX-License-Identifier: LGPL-2.1-or-later
"""[N2] Ordre des passes et liaisons de l'adaptative (ébauche 3D et adaptative 2D de FreeCAD).

FreeCAD (``Path.Op.Adaptive.GenerateGCode``) usine ses régions niveau par niveau : sur le plateau de l'utilisateur
(135 alvéoles, 8 niveaux), chaque niveau parcourt tout le plateau, soit 769 sauts de plus de 30 mm et 129 m de
rapides. Chaque passe commence par une remontée à la hauteur de dégagement, puis une descente **en avance de
plongée** depuis la hauteur de sécurité jusqu'au haut de la passe (15 m à 600 mm/min dans le vide), et chaque
liaison « en zone dégagée » se termine par une descente de 3 mm en avance de plongée (15 m de plus).

Ici, sans toucher au calcul de FreeCAD :

1. **ordre** (``order_results``) : les passes (une région à un niveau) sont reprises au plus proche voisin. Deux
   passes dont les empreintes se touchent (disque de la fraise le long de tous leurs trajets, hélice comprise,
   avec une marge) gardent leur ordre d'origine : seules des passes qui travaillent dans des matières disjointes
   sont permutées, donc la matière enlevée est la même. Une alvéole est alors vidée niveau après niveau avant de
   passer à la voisine ;
2. **descentes et transits** (``lower_moves``) : le parcours est simulé (carte de hauteur du contrôle matière,
   brut = boîte du brut, fraise réduite d'une demi-cellule, coupes horizontales seulement : la carte surestime
   toujours la matière). Une descente verticale en avance de plongée se fait en rapide jusqu'à ``RAPID_MARGIN``
   au-dessus de la matière sous le disque de la fraise (élargi d'une demi-cellule), puis en avance. Un transit à
   la hauteur de dégagement entre deux passes se fait à ``RAPID_MARGIN`` au-dessus de la matière du couloir quand
   tout le couloir a déjà été usiné par la fraise (aucune bride possible là) ; sinon il reste où FreeCAD le met.

Installé seulement sur le code FreeCAD attendu (empreinte de ``GenerateGCode``) ; ``CAM2027_ROUGH_ORDER=0`` le
désactive.
"""

import hashlib
import inspect
import math
import os

#: désactive l'ordre et les liaisons (``0``)
ENV_SWITCH = "CAM2027_ROUGH_ORDER"
#: empreinte SHA-1 de ``Path.Op.Adaptive.GenerateGCode`` (FreeCAD 1.1.4)
GENERATE_SHA1 = "7e0b62c88823cb0bc6f3a559009cce9eba3e8798"
#: hauteur au-dessus de la matière simulée où un rapide s'arrête (mm)
RAPID_MARGIN = 1.0
#: pas de la grille des empreintes (mm) et marge autour du disque de la fraise
FOOTPRINT_CELL = 1.0
FOOTPRINT_MARGIN = 0.5
#: pas de la carte de hauteur des liaisons (mm)
SIM_RESOLUTION = 0.25
#: demi-diagonale d'une cellule de la carte, en pas (marge de lecture et réduction de la fraise simulée)
HALF_DIAGONAL = 0.71


def _np():
    import numpy

    return numpy


# -- ordre des passes ---------------------------------------------------------------------------------------


def _end_point(entry):
    for _motion, pts in reversed(entry["AdaptivePaths"]):
        if pts:
            return tuple(pts[-1][:2])
    return tuple(entry["StartPoint"][:2])


def _footprint_points(entry, step):
    """Points (x, y) le long des trajets d'une passe (un tous les ``step`` mm au plus) et de son hélice."""
    np = _np()
    out = []
    for _motion, pts in entry["AdaptivePaths"]:
        if not pts:
            continue
        P = np.asarray([p[:2] for p in pts], dtype=float)
        out.append(P)
        if len(P) > 1:
            D = P[1:] - P[:-1]
            L = np.hypot(D[:, 0], D[:, 1])
            n = np.ceil(L / step).astype(int)
            long = n > 1
            if long.any():
                idx = np.repeat(np.nonzero(long)[0], n[long] - 1)
                k = np.concatenate([np.arange(1, m) for m in n[long]]) / np.repeat(n[long], n[long] - 1)
                out.append(P[idx] + D[idx] * k[:, None])
    c = entry["HelixCenterPoint"]
    s = entry["StartPoint"]
    rh = math.hypot(s[0] - c[0], s[1] - c[1])
    m = max(8, int(math.ceil(2 * math.pi * rh / step)))
    a = np.arange(m) * (2 * math.pi / m)
    out.append(np.column_stack([c[0] + rh * np.cos(a), c[1] + rh * np.sin(a)]))
    out.append(np.asarray([[c[0], c[1]], [s[0], s[1]]], dtype=float))
    return np.concatenate(out)


def _shared_cells(pts, reach, cell):
    """Paires ``(i, j)``, ``i < j``, de nuages de points dont les cellules à moins de ``reach`` se touchent."""
    np = _np()
    k = int(math.ceil(reach / cell))
    di, dj = np.meshgrid(np.arange(-k, k + 1), np.arange(-k, k + 1), indexing="ij")
    keep = np.hypot(np.maximum(np.abs(di) - 0.5, 0), np.maximum(np.abs(dj) - 0.5, 0)) * cell <= reach
    di, dj = di[keep], dj[keep]
    allp = np.concatenate(pts)
    x0, y0 = allp.min(axis=0) - reach - 2 * cell
    width = int(math.ceil((allp[:, 1].max() - y0 + reach) / cell)) + 2 * k + 4
    owners = []
    cells = []
    for n, P in enumerate(pts):
        ij = np.unique(np.floor((P - (x0, y0)) / cell).astype(np.int64), axis=0)
        I = (ij[:, 0][:, None] + di[None, :]).ravel()
        J = (ij[:, 1][:, None] + dj[None, :]).ravel()
        c = np.unique(I * width + J)
        cells.append(c)
        owners.append(np.full(len(c), n, dtype=np.int64))
    cells = np.concatenate(cells)
    owners = np.concatenate(owners)
    order = np.lexsort((owners, cells))
    cells, owners = cells[order], owners[order]
    bounds = np.flatnonzero(np.diff(cells)) + 1
    pairs = set()
    for group in np.split(owners, bounds):
        if len(group) < 2:
            continue
        g = group.tolist()
        for b in range(1, len(g)):
            for a in g[:b]:
                pairs.add((a, g[b]))
    return pairs


def precedence(results, tool_radius, cell=FOOTPRINT_CELL, margin=FOOTPRINT_MARGIN, wide=(), levels=None):
    """Pour chaque passe ``j``, les passes ``i < j`` dont l'ordre doit être gardé :

    - leurs disques de fraise se touchent (le long de tous leurs trajets, hélice comprise) ;
    - ou une partie plus large de l'outil (``wide`` : ``(hauteur au-dessus de la pointe, rayon)`` de la queue, du
      porte-outil) passe, pendant l'une, au-dessus de l'autre plus bas que le haut de la matière de cette autre
      (``levels`` : ``(haut, bas)`` de chaque passe).

    Les points sont pris tous les ``cell`` mm : une cellule à ``reach`` = rayon + ``margin`` + 3/4 de cellule
    contient tout le disque réel (point réel à une demi-cellule d'un point pris, cellule à une demi-diagonale)."""
    pts = [_footprint_points(e, cell) for e in results]
    reach = tool_radius + margin + cell * 0.75
    pairs = _shared_cells(pts, reach, cell)
    if wide and levels:
        tops = [t for t, _b in levels]
        bottoms = [b for _t, b in levels]
        for lo, radius in wide:
            if min(bottoms) + lo >= max(tops):
                continue  # cette partie de l'outil reste au-dessus de toute la matière de l'opération
            half = 0.5 * (radius + tool_radius) + margin + cell * 0.75
            for i, j in _shared_cells(pts, half, cell):
                if bottoms[j] + lo < tops[i] or bottoms[i] + lo < tops[j]:
                    pairs.add((i, j))
    preds = [set() for _e in results]
    for i, j in pairs:
        preds[j].add(i)
    return preds


def order_results(results, tool_radius, start=None, wide=(), levels=None):
    """Indices des passes dans le nouvel ordre : plus proche voisin (fin d'une passe -> centre de l'hélice de la
    suivante), parmi les passes dont toutes les passes à garder avant elles (``precedence``) sont faites."""
    np = _np()
    n = len(results)
    if n < 3:
        return list(range(n))
    preds = precedence(results, tool_radius, wide=wide, levels=levels)
    waiting = [len(p) for p in preds]
    succs = [[] for _e in results]
    for j, p in enumerate(preds):
        for i in p:
            succs[i].append(j)
    starts = np.asarray([e["HelixCenterPoint"][:2] for e in results], dtype=float)
    ready = [j for j in range(n) if waiting[j] == 0]
    pos = np.asarray(start[:2] if start is not None else starts[0], dtype=float)
    out = []
    alive = _gui_tick()
    while ready:
        if not len(out) % 50:
            alive()
        R = np.asarray(ready)
        d = np.hypot(starts[R, 0] - pos[0], starts[R, 1] - pos[1])
        best = int(np.argmin(d - 1e-9 * (R == R.min())))  # à égalité : la plus ancienne
        j = ready.pop(best)
        out.append(j)
        pos = np.asarray(_end_point(results[j]), dtype=float)
        for s in succs[j]:
            waiting[s] -= 1
            if waiting[s] == 0:
                ready.append(s)
    if len(out) != n:  # impossible (graphe sans cycle : i < j), ordre d'origine par prudence
        return list(range(n))
    return out


# -- descentes et liaisons -------------------------------------------------------------------------------------


class _Material(object):
    """Carte de hauteur du parcours en cours d'écriture (coupes en attente balayées avant chaque lecture)."""

    def __init__(self, bounds, profile, res=SIM_RESOLUTION):
        from . import sim

        self.sim = sim
        self.zmap = sim.ZMap(bounds[0], bounds[1], bounds[2], bounds[3], bounds[4], res)
        # la carte ne connaît la matière qu'au centre des colonnes : la fraise est simulée plus petite d'une
        # demi-diagonale de cellule (une colonne vue usinée l'est alors en entier), et la matière est lue sur toutes
        # les colonnes que le disque réel touche (une demi-diagonale de plus) ; la carte surestime donc toujours la
        # matière, de 0,36 mm au plus en largeur à 0,25 mm (moins que la surépaisseur habituelle)
        self.radius = profile.radius
        shrink = min(HALF_DIAGONAL * res, 0.5 * profile.radius)
        self.profile = sim.ToolProfile(profile.kind, 2.0 * (profile.radius - shrink),
                                       corner_radius=max(0.0, profile.corner_radius - shrink),
                                       tip_diameter=2.0 * profile.tip_radius,
                                       included_angle_deg=profile.included_angle_deg)
        self.pending = []
        self.reach = profile.radius + HALF_DIAGONAL * self.zmap.res

    def cut(self, p0, p1):
        """Coupe horizontale (même Z aux deux bouts) : gardée en attente, balayée par gros paquets."""
        self.pending.append((p0[0], p0[1], p1[0], p1[1], p0[2]))

    def _flush(self):
        if not self.pending:
            return
        np = _np()
        A = np.asarray(self.pending, dtype=float)
        self.pending = []
        P0 = np.column_stack([A[:, 0], A[:, 1], A[:, 4]])
        P1 = np.column_stack([A[:, 2], A[:, 3], A[:, 4]])
        if self.profile.kind != "flat":
            self.zmap.sweep_arrays(P0, P1, self.profile)
            return
        # fraise plate, coupes horizontales : remplissage par colonnes, niveau par niveau (comme sweep_arrays)
        zs = A[:, 4]
        first = zs[0]
        if (zs == first).all():
            self.zmap._sweep_flat_level(P0, P1, float(first), self.profile.radius)
            return
        for zl in np.unique(zs):
            sel = zs == zl
            self.zmap._sweep_flat_level(P0[sel], P1[sel], float(zl), self.profile.radius)

    def top_under(self, x, y):
        """Hauteur maximale de la matière sous le disque de la fraise centré en (x, y), élargi d'une demi-cellule
        (coupes en attente balayées d'abord)."""
        np = _np()
        self._flush()
        z = self.zmap
        r = self.reach
        win = z._window(x - r, x + r, y - r, y + r)
        if win is None:
            return -float("inf")
        i0, i1, j0, j1, (X, Y) = win
        top = z.top[i0:i1, j0:j1][np.hypot(X - x, Y - y) <= r]
        if (x - r < z.x0 or y - r < z.y0 or x + r > z.x0 + z.nx * z.res or y + r > z.y0 + z.ny * z.res):
            return max(float(top.max()) if top.size else -float("inf"), float(z.initial.max()))  # bord du brut
        return float(top.max()) if top.size else -float("inf")


    def corridor(self, a, b):
        """Transit en ligne droite de ``a`` à ``b`` (XY) : ``(hauteur max de la matière sous le disque élargi d'un
        pas le long du trajet, toutes les colonnes sous le disque réel déjà usinées par cette fraise)``."""
        np = _np()
        self._flush()
        z = self.zmap
        r = self.reach
        win = z._window(min(a[0], b[0]) - r, max(a[0], b[0]) + r, min(a[1], b[1]) - r, max(a[1], b[1]) + r)
        if win is None:
            return float(z.initial.max()), False
        i0, i1, j0, j1, (X, Y) = win
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        t = np.clip(((X - a[0]) * dx + (Y - a[1]) * dy) / L2, 0.0, 1.0) if L2 > 0 else 0.0
        d = np.hypot(X - (a[0] + t * dx), Y - (a[1] + t * dy))
        top = z.top[i0:i1, j0:j1]
        need = float(top[d <= r].max())
        inside_map = (min(a[0], b[0]) - r >= z.x0 and min(a[1], b[1]) - r >= z.y0
                      and max(a[0], b[0]) + r <= z.x0 + z.nx * z.res and max(a[1], b[1]) + r <= z.y0 + z.ny * z.res)
        # colonnes sous le disque de la fraise, moins un pas : la fraise simulée est plus petite, et un bout
        # de trajet est souvent tangent au bord de ce qu'elle a usiné (passe de finition le long d'une paroi)
        under = d <= self.radius - z.res
        visited = bool(inside_map and (top[under] < z.initial[i0:i1, j0:j1][under] - 1e-6).all())
        return need, visited


def _profile(tool):
    """Profil de la fraise pour la simulation, ou None (forme inconnue : rien n'est abaissé)."""
    from . import sim

    shape = str(getattr(tool, "ShapeID", "") or getattr(tool, "ShapeName", "") or "").lower()
    d = float(getattr(getattr(tool, "Diameter", None), "Value", getattr(tool, "Diameter", 0.0)) or 0.0)
    if d <= 0:
        return None
    if shape in ("endmill", "flat"):
        return sim.ToolProfile("flat", d)
    if shape in ("ballend", "ball"):
        return sim.ToolProfile("ball", d)
    if shape in ("bullnose", "torus"):
        rc = getattr(tool, "FlatRadius", None)
        corner = getattr(tool, "CornerRadius", None)
        if corner is not None:
            return sim.ToolProfile("bull", d, corner_radius=float(getattr(corner, "Value", corner)))
        if rc is not None:
            return sim.ToolProfile("bull", d, corner_radius=d / 2.0 - float(getattr(rc, "Value", rc)))
    return None


def lower_moves(commands, bounds, profile, start=None, margin=RAPID_MARGIN):
    """Commandes Path réécrites ; ``bounds`` : ``(xmin, ymin, xmax, ymax, zmax)`` du brut. Retourne
    ``(commandes, statistiques)``.

    - une descente verticale en avance (G1 X Y fixes, Z qui baisse) se fait en rapide jusqu'à ``margin``
      au-dessus de la matière simulée sous la fraise (disque élargi d'une demi-cellule), puis en avance ;
    - un transit en rapide qui remonte au-dessus de ses deux extrémités (hauteur de dégagement) se fait à
      ``margin`` au-dessus de la matière du couloir, seulement si toutes les colonnes sous le disque de la fraise le
      long du couloir ont déjà été usinées par elle : la fraise et tout ce qui est au-dessus y sont déjà passés,
      aucune bride ne peut s'y trouver (à un pas de carte près sur le bord du disque). Sinon il reste tel quel.

    Seules les coupes horizontales sont simulées : une coupe ignorée (pente, hélice, plongée) laisse de la matière
    dans la carte, jamais l'inverse."""
    import Path

    mat = _Material(bounds, profile)
    out = []
    stats = {"descents": 0, "descent_saved_mm": 0.0, "links": 0, "link_saved_mm": 0.0}
    pos = list(start) if start is not None else None
    eps = 1e-6
    alive = _gui_tick()
    motions = ("G0", "G00", "G1", "G01", "G2", "G02", "G3", "G03")
    n = len(commands)
    k = 0
    while k < n:
        if not k % 2000:
            alive()
        c = commands[k]
        name = c.Name.upper()
        if name not in motions:
            out.append(c)
            k += 1
            continue
        p = c.Parameters
        if pos is None:
            out.append(c)
            pos = [p.get("X", 0.0), p.get("Y", 0.0), p.get("Z", 0.0)]
            k += 1
            continue
        if name in ("G0", "G00"):
            run, q, high = [], list(pos), pos[2]
            while k < n and (commands[k].Name.upper() in ("G0", "G00") or commands[k].Name.startswith("(")):
                ck = commands[k]
                if ck.Name.upper() in ("G0", "G00"):
                    pk = ck.Parameters
                    q = [pk.get("X", q[0]), pk.get("Y", q[1]), pk.get("Z", q[2])]
                    high = max(high, q[2])
                run.append(ck)
                k += 1
            done = False
            if math.hypot(q[0] - pos[0], q[1] - pos[1]) > eps and high > max(pos[2], q[2]) + 0.5:
                nxt = commands[k] if k < n else None
                np_ = nxt.Parameters if nxt is not None else {}
                descent = (nxt is not None and nxt.Name.upper() in ("G1", "G01")
                           and abs(np_.get("X", q[0]) - q[0]) < eps and abs(np_.get("Y", q[1]) - q[1]) < eps
                           and np_.get("Z", q[2]) < q[2] - eps)
                need, visited = mat.corridor(pos, q)
                h = max(pos[2], need + margin)
                if descent:
                    h = max(h, np_["Z"])
                if visited and h < high - 0.5:
                    out.extend(r for r in run if r.Name.startswith("("))
                    if h > pos[2] + eps:
                        out.append(Path.Command("G0", {"Z": h}))
                    out.append(Path.Command("G0", {"X": q[0], "Y": q[1], "Z": h}))
                    stats["links"] += 1
                    stats["link_saved_mm"] += 2.0 * (high - h)
                    pos = [q[0], q[1], h]
                    if not descent and abs(q[2] - h) > eps:
                        out.append(Path.Command("G0", {"Z": q[2]}))
                        pos = list(q)
                    done = True
            if not done:
                out.extend(run)
                pos = q
            continue
        end = [p.get("X", pos[0]), p.get("Y", pos[1]), p.get("Z", pos[2])]
        vertical = abs(end[0] - pos[0]) < eps and abs(end[1] - pos[1]) < eps
        if name in ("G1", "G01") and vertical and end[2] < pos[2] - eps:
            stop = max(mat.top_under(pos[0], pos[1]) + margin, end[2])
            if stop < pos[2] - eps:
                out.append(Path.Command("G0", {"Z": stop}))
                stats["descents"] += 1
                stats["descent_saved_mm"] += pos[2] - stop
                if end[2] < stop - eps:
                    out.append(c)
                pos = end
                k += 1
                continue
        out.append(c)
        if name in ("G1", "G01"):
            if abs(end[2] - pos[2]) < eps and (end[0] != pos[0] or end[1] != pos[1]):
                mat.cut(tuple(pos), tuple(end))
        elif name not in ("G0", "G00"):
            segs, _e = mat.sim.path_segments([c], pos)
            for _r, a_, b_ in segs:
                if abs(a_[2] - b_[2]) < eps:
                    mat.cut(tuple(a_), tuple(b_))
        pos = end
        k += 1
    return out, stats


# -- installation ------------------------------------------------------------------------------------------


def _gui_tick():
    """Rend la main à l'interface pendant un long passage (``operations.keep_gui_alive``), sans FreeCAD : rien."""
    try:
        from .operations import keep_gui_alive

        return keep_gui_alive
    except Exception:
        return lambda: None


def _enabled():
    return os.environ.get(ENV_SWITCH) != "0"


def install(mod):
    """Enveloppe ``GenerateGCode`` du module de l'adaptative (une fois, sur le code attendu)."""
    original = getattr(mod, "GenerateGCode", None)
    if original is None or getattr(original, "cam2027_ordered", False):
        return False
    try:
        if hashlib.sha1(inspect.getsource(original).encode()).hexdigest() != GENERATE_SHA1:
            return False
    except Exception:
        return False

    def generate(op, obj, adaptiveResults, helixDiameter):
        if not _enabled() or not adaptiveResults:
            return original(op, obj, adaptiveResults, helixDiameter)
        radius = float(op.tool.Diameter.Value) / 2.0
        try:
            top, bottom = float(obj.StartDepth.Value), float(obj.FinalDepth.Value)
            levels = [(float(e.get("TopDepth", top)), float(e.get("BottomDepth", bottom))) for e in adaptiveResults]
            order = order_results(adaptiveResults, radius, wide=_wide_parts(obj, op.tool, radius), levels=levels)
            ordered = [adaptiveResults[i] for i in order]
        except Exception as exc:  # ordre d'origine, toujours valable
            _warn("ordering skipped: %s" % exc)
            ordered = adaptiveResults
        first = len(op.commandlist)
        original(op, obj, ordered, helixDiameter)
        try:
            profile = _profile(op.tool)
            stock = getattr(getattr(op, "stock", None), "Shape", None)
            if profile is None or stock is None or stock.isNull():
                return
            bb = stock.BoundBox
            bounds = (bb.XMin, bb.YMin, bb.XMax, bb.YMax, bb.ZMax)
            cmds = op.commandlist[first:]
            start = None
            for c in reversed(op.commandlist[:first]):  # position avant ces commandes, si connue
                q = c.Parameters
                if all(a in q for a in "XYZ"):
                    start = [q["X"], q["Y"], q["Z"]]
                    break
            new, _stats = lower_moves(cmds, bounds, profile, start)
            op.commandlist[first:] = new
        except Exception as exc:  # liaisons d'origine, toujours valables
            _warn("rapid links kept as computed: %s" % exc)

    generate.cam2027_ordered = True
    mod.GenerateGCode = generate
    return True


#: partie plus large de l'outil supposée quand l'assemblage du projet est inconnu : rayon (mm)
WIDE_FALLBACK_RADIUS = 25.0


def _wide_parts(obj, tool, radius):
    """``(hauteur au-dessus de la pointe, rayon)`` des parties de l'outil plus larges que la fraise (queue,
    porte-outil), d'après l'assemblage de l'opération dans le projet Fraiz ; sinon une partie de
    ``WIDE_FALLBACK_RADIUS`` dès la fin de la longueur de coupe (prudent)."""
    try:
        from . import docobjects, sim
        from .project import Project

        info = docobjects.find_info(obj.Document)
        rec = (Project(obj.Document, info).registry or {}).get(obj.Name) if info is not None else None
        if rec and rec.get("assembly_id"):
            asm, ltool, holder = Project(obj.Document, info).library.resolve_assembly(rec["assembly_id"])
            env = sim.Envelope.from_assembly(asm, ltool, holder)
            return [(lo, r) for lo, _hi, r, role in env.parts if role != "cutter" and r > radius + 1e-6]
    except Exception:
        pass
    flute = getattr(tool, "CuttingEdgeHeight", None)
    flute = float(getattr(flute, "Value", flute)) if flute is not None else 0.0
    return [(flute, WIDE_FALLBACK_RADIUS)]


def _warn(text):
    try:
        import FreeCAD

        FreeCAD.Console.PrintWarning("Fraiz adaptive ordering: %s\n" % text)
    except Exception:
        pass
