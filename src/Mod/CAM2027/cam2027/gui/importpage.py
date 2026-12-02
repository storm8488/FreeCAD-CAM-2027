# SPDX-License-Identifier: LGPL-2.1-or-later
"""[B] Page « Importer un modèle 3D » quand le brut existe : deux étapes dans le panneau contextuel.

1. **Transformer** : orientation initiale (la face du modèle qui regarde vers le haut), rotation autour de Z
   (quarts de tour ou angle libre),
   taille X / Y / Z (proportions gardées, Appliquer), unités, centrage dans le brut.
2. **Position** : profondeur du plan zéro sous le dessus du brut (curseur + valeur), rejet de ce qui est sous le
   plan zéro, dépassements du brut montrés en rouge ; Retour / Importer / Annuler.

Rien n'entre dans le document avant « Importer » : l'aperçu est un nœud Coin posé dans la vue 3D (matrice du
placement, plan de coupe pour le rejet), retiré à la fermeture de la page. Le calcul est dans
``project/modelplace.py`` ; l'import placé et l'ajout au job dans ``Project.place_model``."""

import os

import FreeCAD
import FreeCADGui

from .qt import QtCore, QtWidgets
from ..i18n import tr, tr_msg
from ..project import modelplace, undo
from . import theme
from .inspector import Page

INCH = modelplace.INCH
#: positions du curseur de profondeur par millimètre
SLIDER_STEPS = 10

_previews = set()  # aperçus posés dans une vue 3D (les scénarios vérifient qu'il n'en reste aucun)


def active_previews():
    return [p for p in _previews if p.attached]


def _set_indices(field, facets):
    """Indices des triangles (``a, b, c, -1``) dans un SoMFInt32. [C1] Pas par ``setValues`` : pivy (FreeCAD
    1.1.4) n'y rend jamais le tableau converti, 4 octets par indice perdus à chaque appel (vu : 12 Mo à chaque
    ouverture de la page d'import pour la figurine, et à chaque mise à jour du rouge). Le texte d'Inventor
    passe par Coin seul."""
    import numpy

    if not len(facets):
        field.setNum(0)
        return
    index = numpy.hstack((numpy.asarray(facets, dtype=numpy.int64).reshape(-1, 3),
                          numpy.full((len(facets), 1), -1, dtype=numpy.int64))).ravel()
    field.set("[" + ",".join(map(str, index.tolist())) + "]")


#: [N6 FZ1] triangles par nœud Coin de l'aperçu : un ``coordIndex.set`` de toute la carpe koï (4,6 millions
#: d'indices) était un appel C++ de 0,6 s ; par tranches, l'horloge de ``busy`` rend la main entre deux
POINTS_CHUNK = 100000
FACETS_CHUNK = 100000


def mesh_nodes(coin, points, facets, chunk=FACETS_CHUNK, sep=None):
    """Séparateur (``sep`` ou nouveau) complété des sommets (``SoCoordinate3``, ``points`` numpy (n, 3)) et des
    triangles (``facets`` numpy (m, 3)) en un ``SoIndexedFaceSet`` par tranche de ``chunk`` triangles : aucun appel
    Coin sur tout le maillage d'un coup."""
    if sep is None:
        sep = coin.SoSeparator()
    coords = coin.SoCoordinate3()
    coords.point.setNum(len(points))
    for start in range(0, len(points), POINTS_CHUNK):
        block = points[start:start + POINTS_CHUNK].tolist()
        coords.point.setValues(start, len(block), block)
    sep.addChild(coords)
    for start in range(0, max(len(facets), 1), chunk):
        faces = coin.SoIndexedFaceSet()
        _set_indices(faces.coordIndex, facets[start:start + chunk])
        sep.addChild(faces)
    return sep


class _Preview(object):
    """Maillage du modèle dans la vue 3D : transformation = matrice du placement ; plan de coupe (rejet sous le
    plan zéro) ; dépassements du brut en rouge (coordonnées du projet)."""

    def __init__(self, doc, mesh, arrays=None):
        from pivy import coin

        self.coin = coin
        self.attached = False
        self.graph = None
        view = None
        gdoc = FreeCADGui.getDocument(doc.Name) if FreeCAD.GuiUp else None
        if gdoc is not None:
            try:
                views = gdoc.mdiViewsOfType("Gui::View3DInventor")
                view = views[0] if views else None
            except Exception:
                view = None
        self.root = coin.SoSeparator()
        self.clip_switch = coin.SoSwitch()
        self.clip = coin.SoClipPlane()
        self.clip_switch.addChild(self.clip)
        self.clip_switch.whichChild = coin.SO_SWITCH_NONE
        self.root.addChild(self.clip_switch)
        model = coin.SoSeparator()
        self.xf = coin.SoMatrixTransform()
        model.addChild(self.xf)
        # opaque : en transparence, Coin trie mal les triangles qui se recouvrent (taches sombres en diagonale)
        model.addChild(self._faces(mesh, (0.30, 0.62, 0.90), 0.0, arrays))
        self.root.addChild(model)
        self.over = coin.SoSeparator()
        self.root.addChild(self.over)
        self.view = view
        if view is not None:
            self.graph = view.getSceneGraph()
            self.graph.addChild(self.root)
            self.attached = True
            _previews.add(self)

    def fit(self):
        """Brut et aperçu dans la vue (le modèle du fichier peut être loin du brut avant le placement)."""
        if self.attached:
            try:
                self.view.fitAll()
            except Exception:
                pass

    def _faces(self, mesh, color, transparency, arrays=None):
        """``arrays`` : ``modelplace.mesh_arrays(mesh)`` déjà lus (sinon lus ici)."""
        coin = self.coin
        sep = coin.SoSeparator()
        hints = coin.SoShapeHints()
        hints.vertexOrdering = coin.SoShapeHints.COUNTERCLOCKWISE
        hints.shapeType = coin.SoShapeHints.UNKNOWN_SHAPE_TYPE
        hints.creaseAngle = 0.5  # arêtes vives d'un maillage STL, surfaces courbes lissées
        sep.addChild(hints)
        mat = coin.SoMaterial()
        mat.diffuseColor.setValue(*color)
        mat.transparency.setValue(transparency)
        sep.addChild(mat)
        points, facets = arrays if arrays is not None else modelplace.mesh_arrays(mesh)
        return mesh_nodes(coin, points, facets, sep=sep)

    def set_matrix(self, m):
        a = m.A  # FreeCAD : p' = M p (lignes) ; Coin : vecteurs lignes, matrice transposée
        self.xf.matrix.setValue(self.coin.SbMatrix(*[a[r * 4 + c] for c in range(4) for r in range(4)]))

    def set_clip(self, z):
        if z is None:
            self.clip_switch.whichChild = self.coin.SO_SWITCH_NONE
            return
        self.clip.plane.setValue(self.coin.SbPlane(self.coin.SbVec3f(0, 0, 1), float(z)))  # garde le dessus
        self.clip_switch.whichChild = 0

    def set_overflow(self, mesh):
        self.over.removeAllChildren()
        if mesh is not None and mesh.CountFacets:
            # [N5] mêmes triangles que le modèle (dans le même plan) : sans décalage, le bleu cachait le rouge
            offset = self.coin.SoPolygonOffset()
            offset.factor.setValue(-1.0)
            offset.units.setValue(-2.0)
            self.over.addChild(offset)
            self.over.addChild(self._faces(mesh, (0.92, 0.20, 0.18), 0.0))

    def remove(self):
        if self.attached and self.graph is not None:
            try:
                self.graph.removeChild(self.root)
            except Exception:
                pass
        self.attached = False
        _previews.discard(self)


def _section(text, icon_name):
    """Titre de bloc : pictogramme + libellé."""
    row = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(row)
    lay.setContentsMargins(0, 8, 0, 2)
    lay.setSpacing(6)
    pic = QtWidgets.QLabel()
    try:
        size = row.fontMetrics().height()
        pic.setPixmap(theme.icon(icon_name).pixmap(size, size))
    except Exception:
        pass
    lay.addWidget(pic)
    label = QtWidgets.QLabel(text)
    theme.set_role(label, "section")
    lay.addWidget(label, 1)
    return row


def _muted(text):
    label = QtWidgets.QLabel(text)
    label.setWordWrap(True)
    theme.set_role(label, "muted")
    return label


class ImportPage(Page):
    """Transformer puis Position ; « Importer » (ou Entrée sur la page Position) importe le modèle placé."""

    def __init__(self, proj, path, box, mesh, parent=None):
        super(ImportPage, self).__init__(tr("Import a 3D model"), parent)
        self.proj, self.path, self.box, self.mesh = proj, path, box, mesh
        self.stock = proj.stock_bounds()
        # [N5] brut rond : bornes exactes (celles d'OpenCascade sont larges) et dépassement autour de l'axe
        self.round = modelplace.round_stock(proj.job.Stock) if proj.has_job else None
        if self.round is not None:
            self.stock = modelplace.round_stock_bounds(self.round)
        self._points = None  # sommets du maillage d'aperçu (numpy), lus une fois
        self._facets = None  # ses triangles (numpy), pour le bord coupé par le plan zéro
        self.orientation = "top"
        self.rotate_z = 0
        self.scale = (1.0, 1.0, 1.0)
        self.depth = None  # None : dessus affleurant (suit l'orientation et la taille)
        self.flush = False  # brut rond d'axe X : « au ras du dessus » demandé au lieu du centrage sur l'axe
        self.axis_shift = None  # [N6 M1] décalage de « Centrer au mieux » (seulement au clic ; effacé si la pose change)
        self._enlarge_to = None  # [R1, C125] diamètre de brut rond proposé (dépassement autour de l'axe), ou None
        self.step = 0
        self._busy = False
        self._typed = False  # une taille a été saisie dans les champs depuis la dernière taille appliquée
        self.preview = None
        self._overflowing = False  # rouge des dépassements en calcul (la main est rendue à l'interface pendant)
        self._over_timer = QtCore.QTimer(self)
        self._over_timer.setSingleShot(True)
        self._over_timer.setInterval(150)
        self._over_timer.timeout.connect(self._update_overflow)

        self.stack = QtWidgets.QStackedWidget()
        self.outer.addWidget(self.stack, 1)
        self.stack.addWidget(self._transform_page())
        self.stack.addWidget(self._position_page())
        self.add_buttons(tr("Position >"), tr("Cancel"), extra=((tr("< Back"), self.go_back),))
        self.back_button = self.extra_buttons[tr("< Back")]
        self.primary_button.clicked.disconnect()
        self.primary_button.clicked.connect(self._primary)
        theme.apply(self)
        try:
            self.preview = _Preview(proj.doc, mesh, (self._vertices(), self._triangles()))
        except Exception as exc:  # pas de vue 3D (console) : la page marche sans aperçu
            FreeCAD.Console.PrintWarning("CAM2027: import preview unavailable: %s\n" % exc)
        self._show_step(0)
        self._refresh()
        if self.round is not None:
            self.fit_round(quiet=True)  # brut rond : orientation qui tient dans le cylindre dès l'ouverture
        if self.preview is not None:
            self.preview.fit()

    # -- construction -----------------------------------------------------------------------------------

    def _scrolled(self):
        body = QtWidgets.QWidget()
        area = QtWidgets.QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QtWidgets.QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        area.setWidget(body)
        lay = QtWidgets.QVBoxLayout(body)
        lay.setContentsMargins(10, 4, 10, 8)
        lay.setSpacing(4)
        return area, lay

    def _transform_page(self):
        area, lay = self._scrolled()
        head = QtWidgets.QLabel(tr("Step 1 of 2: transform the model"))
        head.setWordWrap(True)
        lay.addWidget(head)
        lay.addWidget(_muted(tr("File: {file}", file=os.path.basename(self.path))))

        lay.addWidget(_section(tr("Initial orientation"), "std-views"))
        lay.addWidget(_muted(tr("Which side of the model faces up.")))
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(12)
        self.orient_group = QtWidgets.QButtonGroup(self)
        self.orient_buttons = {}
        labels = {"top": tr("Top"), "bottom": tr("Bottom"), "front": tr("Front"), "back": tr("Back"),
                  "left": tr("Left"), "right": tr("Right")}
        for i, name in enumerate(modelplace.ORIENTATION_ORDER):
            b = QtWidgets.QRadioButton(labels[name])
            self.orient_group.addButton(b)
            self.orient_buttons[name] = b
            grid.addWidget(b, i // 2, i % 2)
            b.toggled.connect(lambda on, n=name: on and self._set_orientation(n))
        self.orient_buttons["top"].setChecked(True)
        lay.addLayout(grid)

        lay.addWidget(_section(tr("Rotation about Z"), "std-refresh"))
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(6)
        self.rot_group = QtWidgets.QButtonGroup(self)
        self.rot_buttons = {}
        for angle in modelplace.ROTATIONS_Z:
            b = QtWidgets.QRadioButton("%+d°" % angle if angle else "0°")
            self.rot_group.addButton(b)
            self.rot_buttons[angle] = b
            row.addWidget(b)
            b.toggled.connect(lambda on, a=angle: on and self._set_rotation(a))
        row.addStretch(1)
        self.rot_buttons[0].setChecked(True)
        lay.addLayout(row)
        # angle libre (degrés) : les boutons ci-dessus en sont les raccourcis
        angle_row = QtWidgets.QHBoxLayout()
        angle_row.addWidget(QtWidgets.QLabel(tr("Angle")))
        self.angle_spin = QtWidgets.QDoubleSpinBox()
        self.angle_spin.setRange(-180.0, 180.0)
        self.angle_spin.setDecimals(2)
        self.angle_spin.setSuffix("°")
        self.angle_spin.setKeyboardTracking(False)
        self.angle_spin.setToolTip(tr("Any angle about Z, in degrees"))
        self.angle_spin.valueChanged.connect(self._angle_edited)
        angle_row.addWidget(self.angle_spin)
        angle_row.addStretch(1)
        lay.addLayout(angle_row)
        # brut rond : les orientations sont des quarts de tour ; ce bouton essaie les 24 et garde celle qui tient
        self.fit_button = QtWidgets.QPushButton(tr("Fit in the round stock"))
        self.fit_button.setToolTip(tr("Turn the model so that it fits best in the cylinder (its long side along the cylinder axis)"))
        self.fit_button.clicked.connect(lambda: self.fit_round())
        self.fit_button.setVisible(self.round is not None)
        lay.addWidget(self.fit_button)

        lay.addWidget(_section(tr("Model size"), "measure"))
        form = QtWidgets.QFormLayout()
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.ExpandingFieldsGrow)
        self.size_spins = []
        for axis in ("X", "Y", "Z"):
            s = QtWidgets.QDoubleSpinBox()
            s.setRange(0.0, 100000.0)
            s.setKeyboardTracking(False)
            s.valueChanged.connect(lambda v, i=len(self.size_spins): self._size_edited(i, v))
            form.addRow(tr("Size {axis}", axis=axis), s)
            self.size_spins.append(s)
        self.keep_ratio = QtWidgets.QCheckBox(tr("Keep proportions"))
        self.keep_ratio.setChecked(True)
        form.addRow(self.keep_ratio)
        self.apply_size_button = QtWidgets.QPushButton(tr("Apply the size"))
        self.apply_size_button.clicked.connect(self.apply_size)
        form.addRow(self.apply_size_button)
        self.fit_size_button = QtWidgets.QPushButton(tr("Fit the size to the stock"))
        self.fit_size_button.setToolTip(tr("Scale the model, proportions kept, so that it fills the stock without sticking out"))
        self.fit_size_button.clicked.connect(lambda: self.fit_size())
        form.addRow(self.fit_size_button)
        units = QtWidgets.QHBoxLayout()
        self.unit_mm = QtWidgets.QRadioButton(tr("mm"))
        self.unit_in = QtWidgets.QRadioButton(tr("inches"))
        self.unit_mm.setChecked(True)
        group = QtWidgets.QButtonGroup(self)
        group.addButton(self.unit_mm)
        group.addButton(self.unit_in)
        units.addWidget(self.unit_mm)
        units.addWidget(self.unit_in)
        units.addStretch(1)
        # le bouton qui devient coché : l'autre se décoche avant, quand l'unité n'a pas encore changé
        self.unit_mm.toggled.connect(lambda on: on and self._units_changed(INCH))
        self.unit_in.toggled.connect(lambda on: on and self._units_changed(1.0))
        form.addRow(tr("Units"), units)
        lay.addLayout(form)
        self.center_check = QtWidgets.QCheckBox(tr("Centre the model in the stock"))
        self.center_check.setChecked(True)
        self.center_check.toggled.connect(lambda _on: self._pose_changed())
        lay.addWidget(self.center_check)
        self.center_best_button = self._center_best_button()
        lay.addWidget(self.center_best_button)
        self.enlarge_button = self._enlarge_button()
        lay.addWidget(self.enlarge_button)
        self.transform_info = _muted("")
        lay.addWidget(self.transform_info)
        lay.addStretch(1)
        return area

    def _position_page(self):
        area, lay = self._scrolled()
        head = QtWidgets.QLabel(tr("Step 2 of 2: position in the stock"))
        head.setWordWrap(True)
        lay.addWidget(head)
        lay.addWidget(_section(tr("Depth below the stock top"), "stock"))
        lay.addWidget(_muted(tr("The model's zero plane (its Z 0, or its bottom when it lies above Z 0) is placed this deep under the stock top.")))
        row = QtWidgets.QHBoxLayout()
        self.depth_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.depth_slider.valueChanged.connect(self._slider_moved)
        row.addWidget(self.depth_slider, 1)
        self.depth_spin = QtWidgets.QDoubleSpinBox()
        self.depth_spin.setRange(-10000.0, 10000.0)
        self.depth_spin.setKeyboardTracking(False)
        self.depth_spin.valueChanged.connect(self._depth_edited)
        row.addWidget(self.depth_spin)
        lay.addLayout(row)
        self.flush_button = QtWidgets.QPushButton(tr("Model top flush with the stock top"))
        self.flush_button.clicked.connect(self._flush)
        lay.addWidget(self.flush_button)

        lay.addWidget(_section(tr("Zero plane"), "origin"))
        self.discard_check = QtWidgets.QCheckBox(tr("Discard what is below the zero plane"))
        self.discard_check.toggled.connect(lambda _on: self._refresh())
        lay.addWidget(self.discard_check)

        lay.addWidget(_section(tr("Stock"), "warning"))
        self.overflow_check = QtWidgets.QCheckBox(tr("Show what sticks out of the stock (red)"))
        self.overflow_check.setChecked(True)
        self.overflow_check.toggled.connect(lambda _on: self._refresh())
        lay.addWidget(self.overflow_check)
        self.overflow_label = QtWidgets.QLabel()
        self.overflow_label.setWordWrap(True)
        lay.addWidget(self.overflow_label)
        self.center_best_button2 = self._center_best_button()
        lay.addWidget(self.center_best_button2)
        self.enlarge_button2 = self._enlarge_button()
        lay.addWidget(self.enlarge_button2)

        # [N5] « Créer les deux côtés » (Aspire) : projet double face, brut boîte. La face B usine le modèle
        # retourné autour de X (même brut, même repère) : « Usinage recto-verso » la règle ensuite.
        self.both_sides = QtWidgets.QCheckBox(tr("Create both sides (side B: the model flipped about X)"))
        self.both_sides_note = _muted(tr("Side B is machined from the model turned over about X, in the same stock. Set the dowels with Two-sided machining."))
        offered = self._two_sided_offered()
        self.both_sides.setChecked(offered)
        self.both_sides_box = _section(tr("Two-sided project"), "cmd-two-sided")
        for w in (self.both_sides_box, self.both_sides, self.both_sides_note):
            w.setVisible(offered)
            lay.addWidget(w)
        self.position_info = _muted("")
        lay.addWidget(self.position_info)
        lay.addStretch(1)
        return area

    def _center_best_button(self):
        """[N6 M1] « Centrer au mieux » : projet rotatif (brut rond d'axe X) seulement."""
        b = QtWidgets.QPushButton(tr("Centre at best on the A axis"))
        b.setToolTip(tr("Move the part so that the smallest circle around its vertices is centred on the A axis"))
        b.clicked.connect(lambda: self.center_best())
        b.setVisible(modelplace.axis_z(self.round) is not None)
        return b

    def _enlarge_button(self):
        """[R1, C125] « Agrandir le brut à Ø… » : brut rond dont la pièce placée dépasse autour de l'axe (comme la
        fenêtre de refus du contrôle 4 axes, K3) ; affiché par ``_refresh``."""
        b = QtWidgets.QPushButton()
        b.clicked.connect(lambda: self.enlarge_stock())
        b.setVisible(False)
        return b

    def enlarge_stock(self):
        """Brut rond porté au diamètre proposé (une étape d'annulation), puis relu par la page. Retourne le diamètre
        (mm), None sans dépassement autour de l'axe."""
        from ..project import jobsetup

        d = self._enlarge_to
        if d is None:
            return None
        with undo.transaction(self.proj.doc, tr("Stock and fixture")):
            jobsetup.set_round_diameter(self.proj, d)
        self.round = modelplace.round_stock(self.proj.job.Stock)
        self.stock = modelplace.round_stock_bounds(self.round)
        self._refresh()
        return d

    def _two_sided_offered(self):
        """Projet réglé en double face (« Dimensions du brut ») ou déjà recto-verso, brut boîte."""
        from ..project import jobsetup, twosided

        if self.round is not None or not self.proj.has_job:
            return False
        try:
            setup = jobsetup.read(self.proj) or {}
        except Exception:
            setup = {}
        return setup.get("project_type") == "double" or twosided.is_two_sided(self.proj)

    # -- état ---------------------------------------------------------------------------------------------

    def _factor(self):
        return INCH if self.unit_in.isChecked() else 1.0

    def _free_angle(self):
        return abs(self.rotate_z / 90.0 - round(self.rotate_z / 90.0)) > 1e-9

    def _vertices(self):
        """Sommets du maillage d'aperçu (numpy), lus une fois avec ses triangles ([N6 FZ1] ``mesh_arrays`` : pas
        de ``Topology``, lu deux fois avant, 0,34 s d'interface figée chaque fois pour la carpe koï)."""
        if self._points is None:
            self._points, self._facets = modelplace.mesh_arrays(self.mesh)
        return self._points

    def _triangles(self):
        if self._facets is None:
            self._vertices()
        return self._facets

    def _oriented(self):
        return modelplace.oriented_box(self.box, self.orientation, self.rotate_z,
                                       self._vertices() if self._free_angle() else None)

    def spec(self):
        """Réglages courants (ceux de ``modelplace.placement_matrix``) ; ``discard_below`` à part. Angle libre :
        les sommets du modèle donnent les boîtes exactes (aperçu, taille et import identiques)."""
        return {"orientation": self.orientation, "rotate_z": self.rotate_z, "scale": self.scale,
                "center": self.center_check.isChecked(), "depth": self.depth, "source_box": self.box,
                "stock_bounds": self.stock, "axis_z": None if self.flush else modelplace.axis_z(self.round),
                "points": self._vertices() if self._free_angle() else None, "axis_shift": self.axis_shift}

    def center_best(self):
        """[N6 M1] « Centrer au mieux » : le modèle, centré sur l'axe A (profondeur automatique), est décalé pour que
        le centre du cercle minimal de ses sommets (ceux gardés au-dessus du plan zéro si rejet) soit sur l'axe.
        Retourne le rayon obtenu (mm), None sans brut rond d'axe X."""
        if modelplace.axis_z(self.round) is None:
            return None
        if self._pending_size() and not self.apply_size():
            return None
        self.depth, self.flush, self.axis_shift = None, False, None
        m, info = self.placement()
        pts = self._placed_points(m)
        if self.discard_check.isChecked():
            pts = modelplace.kept_points(pts, self._triangles(), info["zero_z"])
        if not len(pts):
            self._refresh()
            return None
        shift, r = modelplace.axis_center_shift(pts, self.round)
        self.axis_shift = (shift.x, shift.y, shift.z)
        self._refresh()
        return r

    def _pose_changed(self):
        """Orientation, rotation, taille ou centrage changés : le décalage de « Centrer au mieux » (calculé pour
        l'ancienne pose) est oublié, le modèle reprend le centrage de sa boîte."""
        self.axis_shift = None
        self._refresh()

    def fit_round(self, quiet=False):
        """Brut rond : pose (orientation, rotation autour de Z) qui fait le mieux tenir le modèle ; une pose qui
        tient déjà est gardée telle quelle."""
        from .commands import _info

        if self.round is None:
            return None
        if self._pending_size() and not self.apply_size():  # taille saisie sans « Appliquer » : prise en compte
            return None
        discard = self.discard_check.isChecked()
        fit = modelplace.best_fit(self.box, self._vertices(), self.round, self.spec(), discard=discard,
                                  facets=self._triangles() if discard else None)
        for b in self.orient_buttons.values():
            b.blockSignals(True)  # un seul rafraîchissement, après
        try:
            self.orient_buttons[fit["orientation"]].setChecked(True)
        finally:
            for b in self.orient_buttons.values():
                b.blockSignals(False)
        self._show_rotation(fit["rotate_z"])
        self.orientation, self.rotate_z, self.scale = fit["orientation"], fit["rotate_z"], fit["scale"]
        if fit["depth"] is None:
            self.depth, self.flush = None, False
        self.axis_shift = fit.get("axis_shift")
        self._refresh()
        if fit["overflow"] > 1e-6 and not quiet:
            over = "∞" if fit["overflow"] == float("inf") else _n(fit["overflow"])
            if fit.get("radius", 0.0) > self.round["radius"] + 1e-6 and fit["radius"] != float("inf"):
                _info(tr(modelplace.ROUND_TOO_SMALL, over=over, d=_n(modelplace.fitting_diameter(fit["radius"]), 1)))
            else:
                _info(tr("No orientation fits completely: {over} mm still stick out. Reduce the model size.", over=over))
        return fit

    def fit_size(self):
        """« Ajuster la taille au brut » : plus grande taille (proportions gardées) qui tient dans le brut, pose
        courante, profondeur automatique."""
        from .commands import _info

        discard = self.discard_check.isChecked()
        fit = modelplace.fit_size(self.box, self._vertices(), self.spec(), self.stock, self.round, discard=discard,
                                  facets=self._triangles() if discard else None)
        if fit is None:
            _info(tr("The model cannot fit in the stock."))
            return None
        self.scale, self.depth, self.axis_shift = fit["scale"], None, fit.get("axis_shift")
        self._refresh()
        return fit

    def placement(self):
        return modelplace.placement_matrix(self.box, self.spec(), self.stock)

    def matrix(self):
        return tuple(self.placement()[0].A)

    def preview_shown(self):
        return self.preview is not None and self.preview.attached

    def slider_position(self, depth):
        return int(round(depth * SLIDER_STEPS))

    def _set_orientation(self, name):
        self.orientation = name
        self._pose_changed()

    def _set_rotation(self, angle):
        self.rotate_z = angle
        self._show_rotation(angle)
        self._pose_changed()

    def _angle_edited(self, value):
        quarter = [a for a in modelplace.ROTATIONS_Z if abs(a - value) < 1e-9]
        self._set_rotation(quarter[0] if quarter else float(value))

    def _show_rotation(self, angle):
        """Champ d'angle et bouton du quart de tour (aucun si l'angle est libre), sans signal."""
        if not hasattr(self, "angle_spin"):  # page en construction
            return
        widgets = [self.angle_spin] + list(self.rot_buttons.values())
        for w in widgets:
            w.blockSignals(True)
        try:
            self.angle_spin.setValue(float(angle))
            button = self.rot_buttons.get(angle)
            if button is not None:
                button.setChecked(True)
            elif self.rot_group.checkedButton() is not None:
                self.rot_group.setExclusive(False)  # sinon le bouton coché ne se décoche pas
                self.rot_group.checkedButton().setChecked(False)
                self.rot_group.setExclusive(True)
        finally:
            for w in widgets:
                w.blockSignals(False)

    def _applied_sizes(self):
        o = self._oriented()
        return (o.XLength * self.scale[0], o.YLength * self.scale[1], o.ZLength * self.scale[2])

    def _show_sizes(self, sizes):
        f = self._factor()
        suffix = " in" if f != 1.0 else " mm"
        self._busy = True
        try:
            for s, v in zip(self.size_spins, sizes):
                s.setDecimals(4 if f != 1.0 else 2)
                s.setSuffix(suffix)
                s.setValue(v / f)
        finally:
            self._busy = False

    def _size_edited(self, axis, value):
        if self._busy:
            return
        self._typed = True
        if self.keep_ratio.isChecked():
            self._show_sizes(modelplace.proportional_size(self._oriented_scaled_box(), axis, value * self._factor()))
        self.apply_size_button.setEnabled(self._pending_size())

    def _oriented_scaled_box(self):
        o = self._oriented()
        s = self.scale
        return FreeCAD.BoundBox(o.XMin * s[0], o.YMin * s[1], o.ZMin * s[2], o.XMax * s[0], o.YMax * s[1], o.ZMax * s[2])

    def _wanted_sizes(self):
        f = self._factor()
        return tuple(s.value() * f for s in self.size_spins)

    def _differs(self, factor):
        """Une taille a été saisie (champs affichés dans l'unité ``factor``) et diffère de la taille appliquée.
        Seule une saisie compte : l'arrondi de l'affichage n'en est pas une (100 mm affichés 3,9370 in donnaient
        99,9998 mm, appliqués à « Position »)."""
        return self._typed and any(abs(s.value() * factor - a) > 1e-6 * max(1.0, a)
                                   for s, a in zip(self.size_spins, self._applied_sizes()))

    def _pending_size(self):
        return self._differs(self._factor())

    def apply_size(self):
        """« Appliquer » : la taille saisie devient l'échelle du modèle (aperçu mis à jour)."""
        from .commands import _warn

        try:
            self.scale = modelplace.scale_for_size(self._oriented(), self._wanted_sizes())
        except Exception as exc:
            _warn(tr_msg(exc))
            return False
        self._pose_changed()
        return True

    def _units_changed(self, previous):
        """``previous`` : facteur de l'unité quittée (les champs l'affichent encore)."""
        typed = tuple(s.value() * previous for s in self.size_spins)
        pending = self._differs(previous)
        if pending:
            self._show_sizes(typed)
        self._refresh(sizes=not pending)  # textes dans la nouvelle unité ; une taille saisie reste saisie

    def _show_depth(self):
        _m, info = self.placement()
        f = self._factor()
        self._busy = True
        try:
            self.depth_spin.setSuffix(" in" if f != 1.0 else " mm")
            self.depth_spin.setDecimals(4 if f != 1.0 else 2)
            self.depth_spin.setValue(info["depth"] / f)
            box = info["box"]
            top = max(self.stock["zmax"] - self.stock["zmin"], box.ZLength, info["depth"]) * 1.25
            self.depth_slider.setRange(self.slider_position(min(0.0, info["depth"])), self.slider_position(top))
            self.depth_slider.setValue(self.slider_position(info["depth"]))
        finally:
            self._busy = False

    def _slider_moved(self, value):
        if self._busy:
            return
        self.depth = value / float(SLIDER_STEPS)
        self._refresh()

    def _depth_edited(self, value):
        if self._busy:
            return
        self.depth = value * self._factor()
        self._refresh()

    def _flush(self):
        self.depth = None
        self.flush = True  # au ras du dessus, même sur un brut rond d'axe X ; suit la taille et l'orientation
        self._refresh()

    def _refresh(self, sizes=True):
        """Valeurs affichées et aperçu après chaque changement ; ``sizes`` : les champs de taille reprennent la
        taille appliquée."""
        if not hasattr(self, "overflow_label"):
            return
        if sizes:
            self._show_sizes(self._applied_sizes())
            self._typed = False
        self.apply_size_button.setEnabled(not sizes and self._pending_size())
        self._show_depth()
        m, info = self.placement()
        box = info["box"]
        f = self._factor()  # textes dans l'unité choisie, arrondis dans cette unité
        unit = "in" if f != 1.0 else tr("mm")
        n = lambda v: _n(v / f, 4 if f != 1.0 else 2)  # noqa: E731
        self.transform_info.setText(tr("Model in the file: {x} × {y} × {z} {unit}; placed: {px} × {py} × {pz} {unit}",
                                       x=n(self.box.XLength), y=n(self.box.YLength), z=n(self.box.ZLength),
                                       px=n(box.XLength), py=n(box.YLength), pz=n(box.ZLength), unit=unit))
        st = self.stock
        size = modelplace.stock_size_text(self.proj.job.Stock, st, n) if self.proj.has_job else \
            "%s × %s × %s" % (n(st["length"]), n(st["width"]), n(st["height"]))
        self.position_info.setText(tr("Stock {size} {unit}, top at Z {top}. Model from Z {zmin} to Z {zmax}, zero plane at Z {zero}.",
                                      size=size, top=n(st["zmax"]),
                                      zmin=n(box.ZMin), zmax=n(box.ZMax), zero=n(info["zero_z"]), unit=unit))
        discard = self.discard_check.isChecked()
        points = None
        if discard:  # seulement ce qui est gardé : sommets au-dessus du plan zéro et bord coupé
            points = modelplace.kept_points(self._placed_points(m), self._triangles(), info["zero_z"])
            box = modelplace.kept_box(points)
            if box is not None and box.ZLength <= 1e-6:  # [C1] modèle sous le plan : seul son dessus, au ras
                box = None
        if box is None:
            over = {}
        elif self.round is not None:
            over = modelplace.overflow_round(box, points if discard else self._placed_points(m), self.round)
        else:
            over = modelplace.overflow(box, st)
        sides = [("%s %s" % (k.upper(), n(v))) for k, v in over.items() if v]
        self._enlarge_to = None  # [R1, C125] dépassement autour de l'axe : le brut rond peut être agrandi
        if self.round is not None and over.get("r", 0.0) > 0.0 and over["r"] != float("inf"):
            self._enlarge_to = modelplace.fitting_diameter(self.round["radius"] + over["r"])
        for b in (self.enlarge_button, self.enlarge_button2):
            if self._enlarge_to is not None:
                b.setText(tr("Enlarge the stock to Ø{d} mm", d=_n(self._enlarge_to, 1)))
            b.setVisible(self._enlarge_to is not None)
        if box is None:
            self.overflow_label.setText(tr("Nothing is kept above the zero plane."))
            theme.set_role(self.overflow_label, "warning")
        elif sides:
            self.overflow_label.setText(tr("Sticks out of the stock ({unit}): {sides}", unit=unit, sides=", ".join(sides)))
            theme.set_role(self.overflow_label, "warning")
        else:
            self.overflow_label.setText(tr("The model fits in the stock."))
            theme.set_role(self.overflow_label, "muted")
        if self.preview is not None:
            self.preview.set_matrix(m)
            self.preview.set_clip(info["zero_z"] if discard else None)
            self._over_timer.start()
        self._last = (m, info)

    def _placed_points(self, m, keep_z=None):
        """Sommets du maillage placés par la matrice ``m`` (numpy) ; ``keep_z`` : ceux au-dessus du plan."""
        import numpy

        a = m.A
        rot = numpy.array([[a[0], a[1], a[2]], [a[4], a[5], a[6]], [a[8], a[9], a[10]]])
        pts = self._vertices().dot(rot.T) + numpy.array((a[3], a[7], a[11]))
        if keep_z is not None:
            pts = pts[pts[:, 2] >= keep_z - 1e-9]
        return pts

    def _update_overflow(self):
        if self.preview is None or not self.preview.attached:
            return
        if not self.overflow_check.isChecked() or self.step != 1:
            self.preview.set_overflow(None)
            return
        if self._overflowing:  # [N6 FZ1] demandé pendant le calcul (main rendue) : refait après, avec la pose finale
            self._over_timer.start()
            return
        from ..project.operations import GuiTicker

        m, info = self._last
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)  # [C1] 0,6 à 2 s pour la figurine
        self._overflowing = True
        try:
            # [N6 FZ1] l'horloge rend la main à l'interface pendant le calcul (1,2 s d'un bloc avant, carpe koï)
            with GuiTicker():
                mesh = self.mesh.copy()
                mesh.transform(m)
                if self.discard_check.isChecked():
                    mesh = modelplace.keep_above(mesh, info["zero_z"])
                if self.round is not None:
                    over = modelplace.overflow_mesh_round(mesh, self.round)
                else:
                    over = modelplace.overflow_mesh(mesh, self.stock)
                if self._last[0] is not m or self.step != 1 or not self.preview.attached:
                    return  # pose changée ou page fermée pendant le calcul : résultat périmé (le minuteur refait)
                self.preview.set_overflow(over)
        finally:
            self._overflowing = False
            QtWidgets.QApplication.restoreOverrideCursor()

    # -- étapes et boutons -----------------------------------------------------------------------------------

    def _show_step(self, step):
        self.step = step
        self.stack.setCurrentIndex(step)
        self.back_button.setVisible(step == 1)
        self.primary_button.setText(tr("Import") if step == 1 else tr("Position >"))
        keys = self.findChild(QtWidgets.QLabel, "pageKeys")
        if keys is not None:
            keys.setText(tr("Enter: {action} · Esc: cancel", action=self.primary_button.text()))
        self._over_timer.start()

    def _primary(self):
        if self.step == 0:
            self.go_next()
        else:
            self.accept()

    def go_next(self):
        if self._pending_size() and not self.apply_size():
            return
        self._show_step(1)

    def go_back(self):
        self._show_step(0)

    def has_unsaved_changes(self):
        return not self.is_done()

    def accept(self):
        if self.is_done():
            return
        super(ImportPage, self).accept()

    def apply(self):
        """Importe le fichier placé dans le brut et l'ajoute à la pièce du job."""
        from .commands import busy, _after_change, _info, _warn

        if self._pending_size() and not self.apply_size():
            return False
        spec = self.spec()
        discard = self.discard_check.isChecked()
        name = os.path.basename(self.path)
        with undo.transaction(self.proj.doc, tr("Import a 3D model")):
            try:
                with busy(tr("Importing {file}...", file=name)) as b:
                    res, clones, _info_place = self.proj.place_model(self.path, spec, discard_below=discard,
                                                                   source_mesh=self.mesh)
            except Exception as exc:
                _warn(tr("Import failed: {error}", error=tr_msg(exc)))
                return False
            if b.stopped:
                return False
            # proposé (projet double face, brut boîte) et coché, quelle que soit l'étape affichée : la case n'est
            # visible qu'à l'étape Position, et un import appliqué depuis l'étape Taille ne créait pas la face B
            if clones and self._two_sided_offered() and self.both_sides.isChecked():
                from ..project import twosided

                try:
                    if twosided.is_two_sided(self.proj):
                        twosided.resync(self.proj)  # face B refaite avec la pièce ajoutée
                    else:
                        twosided.enable(self.proj, "X")
                except Exception as exc:
                    res.warnings.append(tr("Side B not created: {error}", error=tr_msg(exc)))
        self._remove_preview()
        FreeCADGui.SendMsgToActiveView("ViewFit")
        _after_change()
        lines = [tr("Placed in the stock: {objects}", objects=", ".join(c.Label for c in clones) or "-")]
        lines += [tr_msg(w) for w in res.warnings]
        if res.warnings:
            _info("\n".join(lines))
        return True

    def _remove_preview(self):
        self._over_timer.stop()
        if self.preview is not None:
            self.preview.remove()

    def done(self, code):
        self._remove_preview()
        super(ImportPage, self).done(code)


def _n(value, digits=2):
    """Nombre court pour les textes (``digits`` décimales au plus : 2 en mm, 4 en pouces ; virgule décimale en
    français, N5)."""
    from ..i18n import language

    text = ("%.*f" % (digits, value)).rstrip("0").rstrip(".")
    text = "0" if text in ("-0", "") else text
    return text.replace(".", ",") if language() == "fr" else text


def open_import(proj, path):
    """Lit le fichier et ouvre la page ; retourne la page, ou None si le fichier est illisible."""
    from .commands import busy, _warn
    from . import shell

    page = None
    try:
        with busy(tr("Importing {file}...", file=os.path.basename(path))) as b:
            box, mesh = modelplace.read_source(path)
            # [N6 FZ1] page (sommets, aperçu par tranches, pose dans le brut rond) construite dans la fenêtre de
            # progression : l'horloge rend la main entre deux tranches (3,1 s d'un bloc avant, carpe koï)
            page = ImportPage(proj, path, box, mesh)
    except Exception as exc:
        _warn(tr("Import failed: {error}", error=tr_msg(exc)))
        return None
    if b.stopped:
        if page is not None:  # arrêtée après la construction : l'aperçu posé dans la vue est retiré
            page._remove_preview()
            page.deleteLater()
        return None
    shell.show_space("prepare")
    return shell.inspector().show_page(page)
