# SPDX-License-Identifier: LGPL-2.1-or-later
"""Simulation animée de tous les jobs (commande « Simulation ») : dans la vue 3D, la fraise suit le G-code du job et
la matière s'enlève au fil de la lecture, avec le calcul du contrôle matière (``sim_play.player_for`` : même carte,
mêmes entailles au bout). Le simulateur de FreeCAD n'est pas utilisé.

- ``RotaryScene`` : brut rond (4 axes, indexé) : maillage en grille (X, θ) dont les sommets suivent le rayon
  restant (grille d'affichage bornée, seules les rangées changées sont réécrites), sous une rotation d'angle φ
  autour de l'axe A ; fraise placée en X, Y, Z machine ;
- ``ZMapScene`` : 3 axes : bloc dont le dessus suit la carte de hauteur (même bornage, mêmes rangées) ; recto-verso :
  le bloc de la face A tourne de 180° autour de l'axe de retournement, puis la face B le remplace ;
- ``SimulationPage`` : page du panneau contextuel : lecture / pause, vitesse, barre de progression (glisser pour
  aller à un point, reculer compris), fin directe, fermeture ; opération, commande et ligne machine courantes.
"""

import math
import time

from .qt import QtCore, QtWidgets
from ..i18n import tr, tr_msg
from ..project import operations as opsmod
from . import theme
from .inspector import Page

#: sommets de la grille d'affichage du brut au plus (la carte de calcul peut être plus fine)
DISPLAY_VERTICES = 120000
#: vitesses de lecture : (libellé, mm/s de l'abscisse de lecture ; None = aussi vite que le calcul)
SPEEDS = (("x1", 25.0), ("x10", 250.0), ("x100", 2500.0), ("x1000", 25000.0), ("Max", None))
DEFAULT_SPEED = 2
#: temps de calcul par image (s) : le reste de l'intervalle va au rendu
BUDGET = 0.030
#: « Aller à la fin » : temps de calcul par image (s), sous la pause maximale du contrôle matière (1 s) ; la vue
#: du brut n'est redessinée qu'au plus toutes les ``REDRAW_S`` secondes, et à la fin
END_BUDGET = 0.6
REDRAW_S = 1.0
#: lecture « Max » : brut redessiné au plus toutes les ``MAX_REDRAW_S`` secondes (le redessin d'une grande carte à
#: chaque image faisait tomber les images/s sous 20)
MAX_REDRAW_S = 0.2
TICK_MS = 15
SLIDER_STEPS = 1000


def _np():
    import numpy

    return numpy


def _block_min(a, fx, ft):
    """Minimum par blocs fx x ft (bords complétés) : une entaille reste visible sur la grille d'affichage."""
    np = _np()
    if fx == 1 and ft == 1:
        return a.copy()
    nx, nt = a.shape
    px, pt = (-nx) % fx, (-nt) % ft
    if px or pt:
        a = np.pad(a, ((0, px), (0, pt)), mode="edge")
    return a.reshape(a.shape[0] // fx, fx, a.shape[1] // ft, ft).min(axis=(1, 3))


def _tool_node(coin, profile):
    """Solide de révolution du profil (pointe en 0, axe +Z), partie droite au-dessus du brut."""
    np = _np()
    rt = profile.radius
    seg = 24
    qs = np.linspace(0.0, rt, 7)[1:]
    zs = profile.lift(qs)
    top = max(float(zs[-1]) + 4.0 * rt, 25.0)
    rings = [(float(q), float(z)) for q, z in zip(qs, zs)] + [(rt, top)]
    a = np.linspace(0.0, 2.0 * math.pi, seg, endpoint=False)
    pts = [(0.0, 0.0, float(profile.lift(np.array([0.0]))[0]))]
    for q, z in rings:
        pts += [(q * math.cos(t), q * math.sin(t), z) for t in a]
    pts.append((0.0, 0.0, top))
    idx = []
    for j in range(seg):
        idx += [0, 1 + (j + 1) % seg, 1 + j, -1]
    for k in range(len(rings) - 1):
        b0, b1 = 1 + k * seg, 1 + (k + 1) * seg
        for j in range(seg):
            jn = (j + 1) % seg
            idx += [b0 + j, b0 + jn, b1 + jn, b1 + j, -1]
    last, apex = 1 + (len(rings) - 1) * seg, len(pts) - 1
    for j in range(seg):
        idx += [apex, last + j, last + (j + 1) % seg, -1]
    sep = coin.SoSeparator()
    hints = coin.SoShapeHints()
    hints.vertexOrdering = coin.SoShapeHints.COUNTERCLOCKWISE
    hints.shapeType = coin.SoShapeHints.SOLID
    hints.creaseAngle = 0.8
    sep.addChild(hints)
    c = coin.SoCoordinate3()
    c.point.setValues(0, len(pts), pts)
    sep.addChild(c)
    fs = coin.SoIndexedFaceSet()
    fs.coordIndex.setValues(0, len(idx), idx)
    sep.addChild(fs)
    return sep


class RotaryScene(object):
    """Brut tournant et fraise dans la vue 3D (repère machine : la pièce tournée de φ autour de l'axe A)."""

    def __init__(self, view, player):
        from pivy import coin

        np = _np()
        self.coin = coin
        self.view = view
        self.player = player
        st = player.stock
        cy, cz = player.center
        nx, nt = st.r.shape
        f = max(1.0, math.sqrt(float(nx * nt) / DISPLAY_VERTICES))
        self.fx, self.ft = int(math.ceil(f)), int(math.ceil(f))
        shown = _block_min(st.surface(), self.fx, self.ft)
        mx, mt = shown.shape
        self.closed = st.full_turn
        xs = np.array([st.xs[min(i * self.fx, nx - 1):(i + 1) * self.fx].mean() for i in range(mx)])
        xs[0], xs[-1] = st.xs[0] - st.res_x / 2.0, st.xs[-1] + st.res_x / 2.0  # longueur réelle du brut
        ts = np.array([st.ts[min(j * self.ft, nt - 1):(j + 1) * self.ft].mean() for j in range(mt)])
        if self.closed:
            ts = np.concatenate([ts, ts[:1] + 2.0 * math.pi])
        self.xs, self.sin, self.cos = xs, np.sin(ts), np.cos(ts)
        self.cols = len(ts)
        self.shown = np.full(shown.shape, np.nan)

        self.root = coin.SoSeparator()
        stock = coin.SoSeparator()
        self.turn = coin.SoTransform()
        self.turn.center.setValue(0.0, cy, cz)
        stock.addChild(self.turn)
        hints = coin.SoShapeHints()
        hints.vertexOrdering = coin.SoShapeHints.COUNTERCLOCKWISE
        hints.shapeType = coin.SoShapeHints.UNKNOWN_SHAPE_TYPE
        hints.creaseAngle = 0.8
        stock.addChild(hints)
        mat = coin.SoMaterial()
        mat.diffuseColor.setValue(0.80, 0.62, 0.42)
        stock.addChild(mat)
        self.coords = coin.SoCoordinate3()
        self.coords.point.setNum(mx * self.cols + 2)
        stock.addChild(self.coords)
        mesh = coin.SoQuadMesh()
        mesh.verticesPerRow = self.cols
        mesh.verticesPerColumn = mx
        stock.addChild(mesh)
        # bouts du brut : éventails depuis l'axe (le rayon restant est vu de l'axe)
        caps = coin.SoIndexedFaceSet()
        c0, c1 = mx * self.cols, mx * self.cols + 1
        idx = []
        last = (mx - 1) * self.cols
        for j in range(self.cols - 1):
            idx += [c0, j, j + 1, -1, c1, last + j + 1, last + j, -1]  # normales vers l'extérieur (-X, +X)
        caps.coordIndex.setValues(0, len(idx), idx)
        stock.addChild(caps)
        self.coords.point.set1Value(c0, xs[0], cy, cz)
        self.coords.point.set1Value(c1, xs[-1], cy, cz)
        self.root.addChild(stock)
        self.tool_root = coin.SoSeparator()
        self.tool_at = coin.SoTranslation()
        self.tool_root.addChild(self.tool_at)
        self.tool_mat = coin.SoMaterial()
        self.tool_root.addChild(self.tool_mat)
        self.tool_switch = coin.SoSwitch()
        self.tool_root.addChild(self.tool_switch)
        self.root.addChild(self.tool_root)
        self.tools = {}  # profil -> rang dans le commutateur
        self.graph = None
        self.refresh_stock()
        if view is not None:
            self.graph = view.getSceneGraph()
            self.graph.addChild(self.root)

    # -- brut ---------------------------------------------------------------------------------------------------

    def refresh_stock(self):
        """Réécrit les rangées (X) dont le rayon affiché a changé ; retourne le nombre de rangées réécrites."""
        np = _np()
        new = _block_min(self.player.stock.surface(), self.fx, self.ft)
        rows = np.nonzero(np.any(new != self.shown, axis=1))[0]
        if not len(rows):
            return 0
        a, b = int(rows[0]), int(rows[-1]) + 1
        r = new[a:b]
        if self.closed:
            r = np.concatenate([r, r[:, :1]], axis=1)
        cy, cz = self.player.center
        pts = np.empty((b - a, self.cols, 3), dtype=np.float32)
        pts[..., 0] = self.xs[a:b, None]
        pts[..., 1] = cy + r * self.sin[None, :]
        pts[..., 2] = cz + r * self.cos[None, :]
        self.coords.point.setValues(a * self.cols, (b - a) * self.cols, pts.reshape(-1, 3).tolist())
        self.shown[a:b] = new[a:b]
        return b - a

    # -- fraise ---------------------------------------------------------------------------------------------------

    def place(self, pose, profile, rapid):
        """Pièce tournée de φ, fraise en (X, cy + dy, cz + h) ; profil None (positionnement de A) : fraise du
        dernier profil montrée."""
        x, dy, h, phi = pose
        cy, cz = self.player.center
        self.turn.rotation.setValue(self.coin.SbVec3f(1.0, 0.0, 0.0), phi)
        if profile is not None:
            key = id(profile)
            if key not in self.tools:
                self.tools[key] = self.tool_switch.getNumChildren()
                self.tool_switch.addChild(_tool_node(self.coin, profile))
            self.tool_switch.whichChild = self.tools[key]
        self.tool_at.translation.setValue(x, cy + dy, cz + h)
        self.tool_mat.diffuseColor.setValue(*((0.95, 0.55, 0.10) if rapid else (0.75, 0.78, 0.82)))

    def fit(self):
        """Vue isométrique cadrée sur le brut : le brut tourne et la fraise se voit de côté."""
        if self.view is not None:
            try:
                self.view.viewIsometric()
                self.view.fitAll()
            except Exception:
                pass

    def remove(self):
        if self.graph is not None:
            try:
                self.graph.removeChild(self.root)
            except Exception:
                pass
            self.graph = None


class _Block(object):
    """Bloc d'une carte de hauteur : dessus = ``SoQuadMesh`` des hauteurs (minimum par blocs de ``fx`` x ``fy``
    cellules, sommets bornés par ``DISPLAY_VERTICES``), côtés et dessous jusqu'à ``floor`` ; les côtés reprennent
    les sommets du bord du dessus (ils suivent la matière enlevée au bord)."""

    def __init__(self, coin, zmap, heights, floor):
        np = _np()
        self.heights = heights
        nx, ny = zmap.nx, zmap.ny
        f = max(1.0, math.sqrt(float(nx * ny) / DISPLAY_VERTICES))
        self.fx = self.fy = int(math.ceil(f))
        mx, my = -(-nx // self.fx), -(-ny // self.fy)
        xs = np.array([zmap.xs[i * self.fx:(i + 1) * self.fx].mean() for i in range(mx)])
        ys = np.array([zmap.ys[j * self.fy:(j + 1) * self.fy].mean() for j in range(my)])
        # une seule colonne (ou rangée) affichée : deux sommets, aux deux bords du brut, de même hauteur
        self.rx, self.ry = (2 if mx == 1 else 1), (2 if my == 1 else 1)
        xs, ys = np.repeat(xs, self.rx), np.repeat(ys, self.ry)
        mx, my = len(xs), len(ys)
        xs[0], xs[-1] = zmap.x0, zmap.x0 + nx * zmap.res  # bords réels du brut
        ys[0], ys[-1] = zmap.y0, zmap.y0 + ny * zmap.res
        self.xs, self.ys = xs, ys
        self.shown = np.full((mx, my), np.nan)
        # tour du bord (indices du dessus), puis un sommet de dessous sous chacun
        ring = [(0, j) for j in range(my)] + [(i, my - 1) for i in range(1, mx)] \
            + [(mx - 1, j) for j in range(my - 2, -1, -1)] + [(i, 0) for i in range(mx - 2, 0, -1)]
        top = [i * my + j for i, j in ring]
        base = mx * my
        self.node = coin.SoSeparator()
        self.coords = coin.SoCoordinate3()
        pts = [(float(xs[i]), float(ys[j]), float(floor)) for i, j in ring]
        self.coords.point.setNum(base + len(pts))
        self.coords.point.setValues(base, len(pts), pts)
        self.node.addChild(self.coords)
        mesh = coin.SoQuadMesh()
        mesh.verticesPerRow = my
        mesh.verticesPerColumn = mx
        self.node.addChild(mesh)
        idx = []
        n = len(ring)
        for k in range(n):
            k1 = (k + 1) % n
            idx += [top[k1], base + k1, base + k, top[k], -1]  # normales vers l'extérieur, comme le dessus
        corners = [base + ring.index(c) for c in ((0, 0), (0, my - 1), (mx - 1, my - 1), (mx - 1, 0))]
        idx += corners + [-1]
        self.sides = coin.SoIndexedFaceSet()
        self.sides.coordIndex.setValues(0, len(idx), idx)
        self.node.addChild(self.sides)
        self.refresh()

    def refresh(self):
        """Réécrit les rangées (X) dont la hauteur affichée a changé ; retourne leur nombre."""
        np = _np()
        new = _block_min(self.heights(), self.fx, self.fy)
        if self.rx > 1 or self.ry > 1:
            new = np.repeat(np.repeat(new, self.rx, axis=0), self.ry, axis=1)
        rows = np.nonzero(np.any(new != self.shown, axis=1))[0]
        if not len(rows):
            return 0
        a, b = int(rows[0]), int(rows[-1]) + 1
        my = len(self.ys)
        pts = np.empty((b - a, my, 3), dtype=np.float32)
        pts[..., 0] = self.xs[a:b, None]
        pts[..., 1] = self.ys[None, :]
        pts[..., 2] = new[a:b]
        self.coords.point.setValues(a * my, (b - a) * my, pts.reshape(-1, 3).tolist())
        self.shown[a:b] = new[a:b]
        return b - a


class ZMapScene(object):
    """Brut 3 axes et fraise dans la vue 3D : bloc dont le dessus suit la carte de hauteur du lecteur, fraise en X,
    Y, Z machine. Recto-verso : le bloc de la face A tourne de 180° autour de l'axe de retournement (centre du
    brut), puis le bloc de la face B (carte retournée) le remplace."""

    def __init__(self, view, player):
        from pivy import coin

        self.coin = coin
        self.view = view
        self.player = player
        self.root = coin.SoSeparator()
        hints = coin.SoShapeHints()
        hints.vertexOrdering = coin.SoShapeHints.COUNTERCLOCKWISE
        hints.shapeType = coin.SoShapeHints.UNKNOWN_SHAPE_TYPE
        hints.creaseAngle = 0.8
        self.root.addChild(hints)
        mat = coin.SoMaterial()
        mat.diffuseColor.setValue(0.80, 0.62, 0.42)
        self.root.addChild(mat)
        self.switch = coin.SoSwitch()
        self.root.addChild(self.switch)
        two = hasattr(player, "side_b_heights")
        floor = player.zmin if two else player.floor
        zmap = player.zmaps[0]
        self.blocks = [_Block(coin, zmap, lambda: zmap.top, floor)]
        if two:
            self.blocks.append(_Block(coin, player.zmaps[1], player.side_b_heights, floor))
        self.turn = coin.SoTransform()
        if two:
            cx, cy = player.center[0], player.center[1]
            self.turn.center.setValue(cx, cy, 0.5 * (player.zmin + player.zmax))
            self.axis = coin.SbVec3f(1.0, 0.0, 0.0) if player.axis == "X" else coin.SbVec3f(0.0, 1.0, 0.0)
        side_a = coin.SoSeparator()
        side_a.addChild(self.turn)
        side_a.addChild(self.blocks[0].node)
        self.switch.addChild(side_a)
        for block in self.blocks[1:]:
            self.switch.addChild(block.node)
        self.switch.whichChild = 0
        self.active = 0
        first = self.blocks[0]
        self.shown, self.fx, self.fy, self.top_coords = first.shown, first.fx, first.fy, first.coords
        self.tool_root = coin.SoSeparator()
        self.tool_at = coin.SoTranslation()
        self.tool_root.addChild(self.tool_at)
        self.tool_mat = coin.SoMaterial()
        self.tool_root.addChild(self.tool_mat)
        self.tool_switch = coin.SoSwitch()
        self.tool_root.addChild(self.tool_switch)
        self.root.addChild(self.tool_root)
        self.tools = {}  # profil -> rang dans le commutateur
        self.graph = None
        if view is not None:
            self.graph = view.getSceneGraph()
            self.graph.addChild(self.root)

    def refresh_stock(self):
        """Réécrit les rangées changées du bloc montré ; retourne leur nombre."""
        return self.blocks[self.active].refresh()

    def place(self, pose, profile, rapid):
        """Fraise en (X, Y, Z) ; recto-verso : face A tournée de ``turn`` x 180°, face B une fois retournée."""
        x, y, z, turn = pose
        if len(self.blocks) > 1:
            self.active = 1 if turn >= 1.0 else 0
            self.switch.whichChild = self.active
            self.turn.rotation.setValue(self.axis, math.pi * min(turn, 1.0))
        if profile is not None:
            key = id(profile)
            if key not in self.tools:
                self.tools[key] = self.tool_switch.getNumChildren()
                self.tool_switch.addChild(_tool_node(self.coin, profile))
            self.tool_switch.whichChild = self.tools[key]
        self.tool_at.translation.setValue(x, y, z)
        self.tool_mat.diffuseColor.setValue(*((0.95, 0.55, 0.10) if rapid else (0.75, 0.78, 0.82)))

    fit = RotaryScene.fit
    remove = RotaryScene.remove


def make_scene(view, player):
    """Vue du lecteur : brut rond tournant (``RotaryScene``) ou bloc 3 axes / recto-verso (``ZMapScene``)."""
    return ZMapScene(view, player) if hasattr(player, "zmaps") else RotaryScene(view, player)


class SimulationPage(Page):
    """Page du panneau contextuel qui pilote la lecture (horloge Qt ; calcul borné par image)."""

    dialog_like = False

    def __init__(self, player, view=None, doc=None, parent=None):
        rotary = not hasattr(player, "zmaps")
        super(SimulationPage, self).__init__(tr("4-axis simulation") if rotary else tr("Simulation"), parent)
        self.setObjectName("CAM2027_RotarySimulation" if rotary else "CAM2027_Simulation")
        self.player = player
        self.doc = doc
        self.scene = make_scene(view, player) if view is not None else None
        self.hidden = _hide_document(doc) if self.scene is not None else []
        self._held = doc.Name if self.scene is not None and doc is not None else None
        try:
            self._build(player, rotary)
        except Exception:  # page jamais montrée : scène retirée, objets rendus, affichage libéré
            self.close_simulation()
            raise
        self.timer.start()

    def _build(self, player, rotary):
        """Panneau, horloge et première image (la page est retirée proprement si cela échoue)."""
        self.playing = False
        self.seeking = False  # cible posée par la barre ou « fin » : la lecture la rattrape d'abord
        self.goal = 0.0  # abscisse de lecture visée
        self.shown = 0.0  # abscisse affichée (la fraise)
        self.last = time.perf_counter()
        self.frames = []
        self.worst = 0.0
        self._closed = False
        self._ticking = False
        self.requests = 0
        self._stock_at = None
        self._drawn = 0.0  # dernier dessin du brut (horloge)
        body = self.scrolled_body()
        lay = QtWidgets.QVBoxLayout(body)
        lay.setContentsMargins(10, 8, 10, 8)
        if rotary:
            text = tr("The round stock turns with A while the tool follows the program (X, Y, Z and A together, as on the machine). Same material removal as the 4-axis material check.")
        elif hasattr(player, "side_b_heights"):
            text = tr("The tool machines side A, the stock is turned over, then side B is machined on what side A left. Same material removal as the two-sided material check.")
        else:
            text = tr("The tool follows the program and removes the material. Same material removal as the material check.")
        intro = QtWidgets.QLabel(text)
        intro.setWordWrap(True)
        theme.set_role(intro, "muted")
        lay.addWidget(intro)
        row = QtWidgets.QHBoxLayout()
        self.play_button = QtWidgets.QPushButton(tr("Play"))
        self.play_button.clicked.connect(self.toggle_play)
        row.addWidget(self.play_button, 1)
        self.end_button = QtWidgets.QPushButton(tr("Go to the end"))
        self.end_button.setToolTip(tr("Remove all the material at once, as fast as the computation goes"))
        self.end_button.clicked.connect(self.go_to_end)
        row.addWidget(self.end_button)
        lay.addLayout(row)
        srow = QtWidgets.QHBoxLayout()
        srow.addWidget(QtWidgets.QLabel(tr("Speed")))
        self.speed = QtWidgets.QComboBox()
        for label, _v in SPEEDS:
            self.speed.addItem(tr(label) if label == "Max" else label.replace("x", "×"))
        self.speed.setCurrentIndex(DEFAULT_SPEED)
        self.speed.setToolTip(tr("×1: about the machine time at 1500 mm/min (rapids 5 times faster)"))
        srow.addWidget(self.speed, 1)
        lay.addLayout(srow)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(0, SLIDER_STEPS)
        self.slider.setToolTip(tr("Drag to go to a point of the program, backwards too"))
        self.slider.valueChanged.connect(self._slider_moved)
        lay.addWidget(self.slider)
        self.where = QtWidgets.QLabel()
        self.where.setWordWrap(True)
        lay.addWidget(self.where)
        self.line = QtWidgets.QLabel()
        self.line.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.line.setStyleSheet("font-family: Consolas, monospace;")
        lay.addWidget(self.line)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        theme.set_role(self.status, "muted")
        lay.addWidget(self.status)
        notes = [tr("Not simulated: {op} ({why})", op=label, why=tr_msg(why)) for label, why in player.skipped]
        notes += [tr("Approximation: {op} ({why})", op=label, why=tr_msg(why)) for label, why in player.approximations]
        if notes:
            skipped = QtWidgets.QLabel("\n".join(notes))
            skipped.setWordWrap(True)
            theme.set_role(skipped, "warning")
            lay.addWidget(skipped)
        lay.addStretch(1)
        self.add_buttons(tr("Close the simulation"))
        self.finished.connect(lambda _code: self.close_simulation())
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self.tick)
        self._show()
        if self.scene is not None:
            self.scene.fit()

    # -- commandes ------------------------------------------------------------------------------------------------

    def toggle_play(self):
        if self.playing:
            self.playing = False
            if not self.seeking:  # « Max » : la cible était la fin, la pause arrête le calcul ici
                self.goal = self.shown
        else:
            if self.shown >= self.player.length:  # au bout : relance du début
                self._request(0.0)
            self.playing = True
            self.last = time.perf_counter()
        self.play_button.setText(tr("Pause") if self.playing else tr("Play"))

    def go_to_end(self):
        self._request(self.player.length)

    def _slider_moved(self, value):
        if getattr(self, "_setting", False):
            return
        length = self.player.length
        self._request(length if value >= SLIDER_STEPS else length * value / float(SLIDER_STEPS))

    def _request(self, goal):
        """Cible posée par l'utilisateur (barre, fin, relance) ; numérotée : une cible posée pendant un balayage
        (rendu de main) n'est pas prise pour atteinte par ce balayage."""
        self.goal, self.seeking = goal, True
        self.requests += 1

    # -- horloge ------------------------------------------------------------------------------------------------

    def tick(self):
        """Une image : la lecture avance l'abscisse visée, le lecteur balaye jusqu'à elle (budget borné), la vue
        suit l'abscisse réellement calculée."""
        if self._closed or self._ticking:  # appel venu du rendu de main pendant un balayage
            return
        if not _alive(self.doc):  # document fermé pendant la simulation
            self.reject()
            return
        p = self.player
        now = time.perf_counter()
        dt, self.last = min(now - self.last, 0.25), now
        speed = SPEEDS[self.speed.currentIndex()][1]
        if self.playing and not self.seeking and not self.slider.isSliderDown():
            self.goal = p.length if speed is None else min(p.length, self.goal + speed * dt)
        target = p.index_at(self.goal)
        request = self.requests
        # « Aller à la fin » : longues tranches, vue redessinée rarement (le calcul, pas le rendu)
        to_end = self.seeking and target >= p.count
        if self.playing or self.seeking:  # en pause : rien ne bouge
            p.seek(target)
            self._ticking = True
            playing = self.playing
            try:
                # un segment peut durer plus que le budget : l'interface garde la main (rendu, boutons) ; un clic
                # (barre, fin, lecture, fermeture) arrête la tranche en cours
                with opsmod.GuiTicker():
                    p.advance(target, END_BUDGET if to_end else BUDGET, stop=lambda: (
                        self._closed or self.requests != request or self.playing != playing))
            finally:
                self._ticking = False
            if self._closed:
                return
            if self.requests != request:  # nouvelle cible pendant le balayage : la prochaine image la suit
                target = p.count + 1
        else:
            target = min(target, p.done)
        if p.done >= target:
            self.shown = self.goal
            self.seeking = False
        else:  # calcul en retard : la fraise reste où la matière est calculée
            self.shown = float(p.distance[max(0, p.done - 1)])
            if self.playing and not self.seeking:
                self.goal = self.shown if speed is not None else self.goal
        if self.playing and not self.seeking and self.shown >= p.length:
            self.playing = False
            self.play_button.setText(tr("Play"))
        fast = self.playing and not self.seeking and speed is None  # lecture « Max »
        self._show(lazy=to_end or fast, every=REDRAW_S if to_end else MAX_REDRAW_S)
        spent = time.perf_counter() - now
        self.worst = max(self.worst, spent)
        self.frames.append(now)
        self.frames = self.frames[-40:]

    def fps(self):
        f = self.frames
        return (len(f) - 1) / (f[-1] - f[0]) if len(f) > 1 and f[-1] > f[0] else 0.0

    def _show(self, lazy=False, every=REDRAW_S):
        """Vue et panneau ; ``lazy`` : brut redessiné au plus toutes les ``every`` secondes (et à la fin)."""
        p = self.player
        if not p.count:
            self.where.setText(tr("No operation to simulate."))
            return
        pose, i = p.pose(self.shown)
        label, profile = p.operation(i)
        label = label if isinstance(label, str) else tr_msg(label)  # étape de Fraiz (retournement) : traduite
        if self.scene is not None:
            self.scene.place(pose, profile if profile is not None else self._last_profile(i), bool(p.rapid[i]))
            now = time.perf_counter()
            due = not lazy or p.done >= p.count or now - self._drawn >= every
            if due and self._stock_at != (p.done, p.seeks):
                self._stock_at = (p.done, p.seeks)
                self._drawn = now
                self.scene.refresh_stock()
        o = p.op_at(i)
        self.where.setText(tr("Operation {n}/{m}: {op} - command {c}", n=o + 1, m=len(p.ops), op=label,
                              c=p.command_number(i) + 1))
        self.line.setText(p.machine_line(i))
        lag = p.done < p.index_at(self.goal)
        self.status.setText(tr("{pct} % of the program, {fps} images/s", pct="%.1f" % (
            100.0 * self.shown / p.length if p.length else 100.0), fps="%.0f" % self.fps())
            + (" - " + tr("computing the material...") if lag else ""))
        if not self.slider.isSliderDown():
            self._setting = True
            self.slider.setValue(int(round(SLIDER_STEPS * self.shown / p.length)) if p.length else SLIDER_STEPS)
            self._setting = False

    def _last_profile(self, i):
        """Positionnement de A : la fraise de la dernière opération qui coupe avant (ou après) lui."""
        o = self.player.op_at(i)
        ops = self.player.ops
        for k in list(range(o, -1, -1)) + list(range(o + 1, len(ops))):
            if ops[k][1] is not None:
                return ops[k][1]
        return None

    def close_simulation(self):
        """Arrête l'horloge, retire les nœuds de la vue, rend les objets masqués."""
        if getattr(self, "_closed", False):  # aussi pour une page dont la construction a échoué
            return
        self._closed = True
        if getattr(self, "timer", None) is not None:
            self.timer.stop()
        if self.scene is not None:
            self.scene.remove()
        _restore_document(self.doc, self.hidden)
        self.hidden = []
        if self._held is not None:  # document fermé entre-temps : la suspension tombe quand même
            from ..project import twosided

            twosided.hold_display(self._held, False)


#: nom d'avant la simulation de tous les jobs
RotarySimulationPage = SimulationPage


def _alive(doc):
    """Faux si le document a été fermé (objet FreeCAD détruit)."""
    if doc is None:
        return True
    try:
        import FreeCAD

        return FreeCAD.listDocuments().get(doc.Name) is doc
    except Exception:
        return False


def _hide_document(doc):
    """Masque les objets du document pendant la simulation (pièce, brut, parcours) ; retourne la visibilité de
    chacun, relevée avant tout changement (un groupe masqué ou montré entraîne ses enfants)."""
    from ..project import twosided

    if doc is not None:  # recto-verso : le panneau Projet ne remet pas la face courante pendant la simulation
        twosided.hold_display(doc.Name, True)
    seen = [(obj.Name, obj.ViewObject.Visibility) for obj in getattr(doc, "Objects", [])
            if getattr(obj, "ViewObject", None) is not None]
    for name, visible in seen:
        if visible:
            doc.getObject(name).ViewObject.Visibility = False
    return seen


def _restore_document(doc, seen):
    """Visibilités d'avant la simulation, dans l'ordre du document, visibles comme masquées ; rien si le document
    est fermé."""
    from ..project import twosided

    if doc is not None and _alive(doc):
        twosided.hold_display(doc.Name, False)
    if not seen or not _alive(doc):
        return
    for name, visible in seen:
        obj = doc.getObject(name)
        if obj is not None and obj.ViewObject is not None and obj.ViewObject.Visibility != visible:
            obj.ViewObject.Visibility = visible


def open_rotary_simulation(proj):
    """Ouvre la simulation animée 4 axes du job de ``proj`` (brut rond exigé) ; retourne la page (None si annulée
    ou refusée)."""
    return open_simulation(proj, rotary=True)


def open_simulation(proj, rotary=False):
    """Ouvre la simulation animée du job de ``proj`` dans le panneau contextuel, avec le lecteur que le contrôle
    matière prendrait (``sim_play.player_for`` : 3 axes, recto-verso, brut rond) ; ``rotary`` : 4 axes seulement
    (commande « Simulation 4 axes »). Retourne la page (None si annulée ou refusée)."""
    import FreeCAD
    import FreeCADGui

    from .commands import busy, _warn
    from ..project import sim_play, sim_rotary_play, twosided
    from . import shell

    if not proj.has_job or not twosided.all_operations(proj):  # recto-verso : les deux faces
        _warn(tr("No operation to simulate."))
        return None
    current = shell.inspector().page
    if isinstance(current, SimulationPage):  # simulation déjà ouverte : fermée d'abord (objets rendus)
        shell.inspector().close_page()
    if rotary and getattr(proj.job.Stock, "Radius", None) is None:
        _warn(tr("The 4-axis simulation needs a round stock (Stock and fixture)."))
        return None
    try:
        with busy(tr("Preparing the 4-axis simulation...") if rotary else tr("Preparing the simulation..."),
                  stoppable=proj) as b:
            player = sim_rotary_play.RotaryPlayer.from_project(proj) if rotary else sim_play.player_for(proj)
    except Exception as exc:
        _warn(tr("4-axis simulation failed: {error}", error=tr_msg(exc)) if rotary
              else tr("Simulation failed: {error}", error=tr_msg(exc)))
        return None
    if b.stopped:
        return None
    if not player.count:
        _warn(tr("No operation to simulate."))
        return None
    FreeCAD.setActiveDocument(proj.doc.Name)
    gdoc = FreeCADGui.getDocument(proj.doc.Name)
    view = gdoc.ActiveView if gdoc is not None else None
    if view is None or not hasattr(view, "getSceneGraph"):
        _warn(tr("The simulation needs a 3D view of the project."))
        return None
    page = SimulationPage(player, view, proj.doc)
    shell.show_space("verify")
    if shell.inspector().show_page(page) is None:
        page.close_simulation()
        return None
    return page
