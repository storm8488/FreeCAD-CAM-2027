# SPDX-License-Identifier: LGPL-2.1-or-later
"""Pages de l'espace Préparer dans le panneau contextuel : dimensions du brut et repère (création du job, au début
du projet ou autour de la pièce importée), profil machine.
Mêmes réglages et mêmes règles que les anciens dialogues ; un seul formulaire pour chaque réglage, ouvert
depuis le résumé du navigateur ou depuis les autres espaces."""

import FreeCADGui

from .qt import QtCore, QtWidgets
from ..i18n import UserError, tr, tr_msg
from ..project import jobsetup, undo
from ..project.machine import MachineProfile
from . import state, theme
from .inspector import Page


class WindowFitCombo(QtWidgets.QComboBox):
    """Liste déroulante dont le menu ne dépasse jamais du bord droit de la fenêtre (C070) : ses entrées sont plus
    larges que le panneau étroit où elle se trouve, le menu est alors décalé vers la gauche."""

    def showPopup(self):
        super(WindowFitCombo, self).showPopup()
        popup = self.view().window()
        if popup is self.window():
            return
        limit = self.window().frameGeometry().right()
        over = popup.frameGeometry().right() - limit
        if over > 0:
            popup.move(max(self.window().frameGeometry().left(), popup.x() - over), popup.y())

#: au-delà, la fusion des corps d'un assemblage est trop lente (STEP de 37 000 faces : environ 1 min)
MERGE_MAX_FACES = 20000


#: réglage du dernier nouveau projet (repris par le suivant, comme les dimensions d'un panneau habituel)
LAST_SETUP_PARAM = "LastJobSetup"


def _prefs():
    import FreeCAD

    return FreeCAD.ParamGet("User parameter:BaseApp/Preferences/CAM2027")


def last_setup():
    """Réglage du dernier nouveau projet, sinon celui par défaut."""
    import json

    raw = _prefs().GetString(LAST_SETUP_PARAM, "")
    try:
        return jobsetup.normalized(json.loads(raw)) if raw else jobsetup.defaults()
    except (ValueError, TypeError, UserError):
        return jobsetup.defaults()


def remember_setup(setup):
    import json

    _prefs().SetString(LAST_SETUP_PARAM, json.dumps(setup, sort_keys=True))


def _block(title, icon, parent_layout):
    """Bloc de la page : titre, pictogramme à gauche, contenu à droite ; retourne (bloc, mise en page du contenu)."""
    box = QtWidgets.QGroupBox(title)
    row = QtWidgets.QHBoxLayout(box)
    row.setContentsMargins(8, 6, 8, 6)
    row.setSpacing(10)
    pic = QtWidgets.QLabel()
    try:
        pic.setPixmap(theme.icon(icon).pixmap(32, 32))
    except FileNotFoundError:
        pass
    pic.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignHCenter)
    pic.setFixedWidth(36)
    row.addWidget(pic)
    content = QtWidgets.QVBoxLayout()
    content.setSpacing(4)
    row.addLayout(content, 1)
    parent_layout.addWidget(box)
    return box, content


class _LengthSpin(QtWidgets.QDoubleSpinBox):
    """Cote suivie de « mm » : un curseur posé derrière le suffixe (clic en bout de champ, Fin) est ramené derrière
    le dernier chiffre avant la frappe ; sinon Retour arrière bute sur « mm » et les chiffres tapés sont refusés,
    le champ garde son ancienne valeur [N6 K3, Astra C107]."""

    def __init__(self, parent=None):
        super(_LengthSpin, self).__init__(parent)
        self.lineEdit().installEventFilter(self)  # touches reçues par le champ lui-même (focus clavier)

    def _before_suffix(self):
        edit = self.lineEdit()
        end = len(edit.text()) - len(self.suffix())
        if not edit.hasSelectedText() and edit.cursorPosition() > end:
            edit.setCursorPosition(end)

    def eventFilter(self, obj, event):
        if obj is self.lineEdit() and event.type() == QtCore.QEvent.KeyPress:
            self._before_suffix()
        return super(_LengthSpin, self).eventFilter(obj, event)

    def keyPressEvent(self, event):
        self._before_suffix()
        super(_LengthSpin, self).keyPressEvent(event)


class StockPage(Page):
    """Réglage du travail : type de projet, taille et forme du brut, zéro Z, origine XY et repère (G54…),
    résolution du contrôle matière, couleur du brut. Au début d'un projet (``new_project``), OK crée le job sans
    pièce avec ce brut ; ensuite la même page règle le brut du job (ou le crée autour de la pièce, comme avant)."""

    #: unités d'affichage : (suffixe, mm par unité, décimales)
    UNITS = {"mm": (" mm", 1.0, 2), "in": (" in", jobsetup.INCH, 3)}

    def __init__(self, proj, parent=None, new_project=False):
        title = tr("Stock dimensions") if new_project else tr("Stock and fixture")
        super(StockPage, self).__init__(title, parent)
        self.proj = proj
        self.new_project = new_project
        from ..project import sheet as sheetmod

        has_models = bool(proj.job.Model.Group) if proj.has_job else bool(proj.model_candidates())
        self.has_models = has_models
        if proj.has_job:
            setup = jobsetup.read(proj)
        elif new_project:
            setup = last_setup()
        else:  # pièce importée d'abord (ancien ordre) : brut autour de la pièce, ou panneau pour un dessin seul
            setup = dict(jobsetup.defaults(), length=100.0, width=100.0, height=20.0, kind="box_margins")
            if sheetmod.vector_objects(proj.doc) and not proj.model_candidates():
                setup["kind"] = "sheet"
        setup = dict(setup)
        self._unit = "mm"
        body = self.scrolled_body()
        lay = QtWidgets.QVBoxLayout(body)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)

        # -- type de projet
        _box, c = _block(tr("Project type"), "cmd-two-sided", lay)
        self.ptype = QtWidgets.QButtonGroup(self)
        self.ptype_buttons = {}
        for key, label in (("single", tr("Single sided")), ("double", tr("Two-sided")),
                           ("rotary", tr("Rotary (A axis)"))):
            b = QtWidgets.QRadioButton(label)
            self.ptype.addButton(b)
            self.ptype_buttons[key] = b
            c.addWidget(b)
        self.ptype_buttons[setup.get("project_type", "single")].setChecked(True)

        # -- taille du travail
        _box, c = _block(tr("Job size"), "measure", lay)
        form = QtWidgets.QFormLayout()
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.ExpandingFieldsGrow)
        c.addLayout(form)
        kind = self.kind = WindowFitCombo()
        kinds = [("box", tr("Box of given size")), ("cylinder", tr("Cylinder (rotary / round stock)")),
                 ("cylinder_x", tr("Round bar along X on the A axis (4th axis)"))]
        if not new_project:
            kinds[1:1] = [("box_margins", tr("Box around the model with margins")),
                          ("sheet", tr("Sheet under the 2D drawing (top at Z 0)"))]
        for key, label in kinds:
            kind.addItem(label, key)
            kind.setItemData(kind.count() - 1, label, QtCore.Qt.ToolTipRole)
        # C003 : libellé coupé dans la liste fermée (panneau étroit) : le texte entier en infobulle
        kind.currentIndexChanged.connect(lambda _i: kind.setToolTip(kind.currentText()))
        kind.setCurrentIndex(max(0, kind.findData(setup.get("kind", "box"))))
        kind.setToolTip(kind.currentText())
        form.addRow(tr("Stock shape"), kind)

        def spin(value, lo=0.0, hi=5000.0):
            w = _LengthSpin()
            w.setRange(lo, hi)
            w.setDecimals(2)
            w.setSuffix(" mm")
            w.setValue(value)
            w.setProperty("mm_range", (lo, hi))
            return w

        self.length = spin(setup.get("length", 100.0), 0.1)
        self.width = spin(setup.get("width", 100.0), 0.1)
        self.height = spin(setup.get("height", 20.0), 0.1)
        self.radius = spin(setup.get("radius", 25.0), 0.1)
        # brut rond saisi au diamètre (cote d'une barre : Ø49) ; le rayon, caché, reste le réglage enregistré
        self.diameter = spin(2.0 * setup.get("radius", 25.0), 0.2, 10000.0)
        self.xy = spin(setup.get("xy", 2.0), 0.0, 1000.0)
        self.ztop = spin(setup.get("z_top", 0.0), 0.0, 1000.0)
        self.zbot = spin(setup.get("z_bottom", 0.0), 0.0, 1000.0)
        self.thickness = spin(setup.get("thickness", 18.0), 0.1, 500.0)
        self.sheet_margin = spin(setup.get("sheet_margin", 10.0), 0.0, 1000.0)
        self.size_labels = {}
        for w, label in ((self.length, tr("Length (X)")), (self.width, tr("Width (Y)")),
                         (self.height, tr("Thickness (Z)")), (self.radius, tr("Radius")),
                         (self.diameter, tr("Diameter")),
                         (self.xy, tr("XY margin")), (self.ztop, tr("Top margin")), (self.zbot, tr("Bottom margin")),
                         (self.thickness, tr("Sheet thickness")),
                         (self.sheet_margin, tr("Sheet margin around the drawing"))):
            form.addRow(label, w)
            self.size_labels[w] = form.labelForField(w)
        units = QtWidgets.QHBoxLayout()
        self.unit_buttons = {}
        for key, label in (("mm", tr("mm")), ("in", tr("inches"))):
            b = QtWidgets.QRadioButton(label)
            self.unit_buttons[key] = b
            units.addWidget(b)
        units.addStretch(1)
        form.addRow(tr("Units"), units)
        self.unit_buttons["mm"].setChecked(True)
        self.form = form

        # -- zéro Z
        self.z_box, c = _block(tr("Z zero position"), "surface", lay)
        self.z_buttons = {}
        for key, label in (("top", tr("Stock top")), ("bed", tr("Machine bed"))):
            b = QtWidgets.QRadioButton(label)
            self.z_buttons[key] = b
            c.addWidget(b)
        self.z_buttons[setup.get("z_zero", "top")].setChecked(True)

        # -- origine XY et repère
        self.xy_box, c = _block(tr("XY origin"), "origin", lay)
        grid_row = QtWidgets.QHBoxLayout()
        frame = QtWidgets.QFrame()
        frame.setObjectName("datumGrid")
        frame.setFrameShape(QtWidgets.QFrame.Box)
        grid = QtWidgets.QGridLayout(frame)
        grid.setContentsMargins(6, 6, 6, 6)
        grid.setSpacing(10)
        self.datum = QtWidgets.QButtonGroup(self)
        self.datum_buttons = {}
        names = {"back_left": tr("Back left"), "back_center": tr("Back centre"), "back_right": tr("Back right"),
                 "middle_left": tr("Middle left"), "center": tr("Centre"), "middle_right": tr("Middle right"),
                 "front_left": tr("Front left"), "front_center": tr("Front centre"), "front_right": tr("Front right")}
        for r, row in enumerate(jobsetup.DATUM_GRID):
            for col, key in enumerate(row):
                b = QtWidgets.QRadioButton()
                b.setToolTip(names[key])
                b.setAccessibleName(names[key])
                self.datum.addButton(b)
                self.datum_buttons[key] = b
                grid.addWidget(b, r, col, QtCore.Qt.AlignCenter)
        self.datum_buttons[setup.get("datum", "front_left")].setChecked(True)
        grid_row.addWidget(frame)
        side = QtWidgets.QFormLayout()
        self.use_offset = QtWidgets.QCheckBox(tr("Use an offset"))
        self.use_offset.setChecked(bool(setup.get("use_offset")))
        side.addRow(self.use_offset)
        offset = setup.get("offset", [0.0, 0.0])
        self.off_x = spin(offset[0], -5000.0)
        self.off_y = spin(offset[1], -5000.0)
        side.addRow(tr("X"), self.off_x)
        side.addRow(tr("Y"), self.off_y)
        grid_row.addLayout(side, 1)
        c.addLayout(grid_row)
        self.z_shift = float(setup.get("z_shift", 0.0))  # projet d'avant : origine Z quelconque, gardée telle quelle
        self.fixture = QtWidgets.QComboBox()
        self.fixture.addItems(["G54", "G55", "G56", "G57", "G58", "G59"])
        if proj.has_job and proj.job.Fixtures:
            self.fixture.setCurrentText(proj.job.Fixtures[0])
        else:
            self.fixture.setCurrentText(setup.get("fixture", "G54"))
        wcs = QtWidgets.QFormLayout()
        wcs.addRow(tr("Work coordinate system"), self.fixture)
        c.addLayout(wcs)
        self.follow_note = QtWidgets.QLabel(tr("This stock follows the part: the origin is the part origin, set on the machine (X Y at the stock corner or centre, Z on the stock top)."))
        self.follow_note.setWordWrap(True)
        theme.set_role(self.follow_note, "muted")
        c.addWidget(self.follow_note)

        # -- résolution du contrôle matière
        _box, c = _block(tr("Material check resolution"), "cmd-material-check", lay)
        self.resolution = QtWidgets.QComboBox()
        for key, label in (("standard", tr("Standard (fastest)")), ("fine", tr("Fine")),
                           ("very_fine", tr("Very fine (slowest)"))):
            self.resolution.addItem(label, key)
        self.resolution.setCurrentIndex(max(0, self.resolution.findData(setup.get("resolution", "standard"))))
        c.addWidget(self.resolution)
        self.points = QtWidgets.QLabel()
        self.points.setWordWrap(True)
        theme.set_role(self.points, "muted")
        c.addWidget(self.points)

        # -- matériau
        _box, c = _block(tr("Material"), "cmd-theme", lay)
        self.color = setup.get("color", jobsetup.DEFAULT_COLOR)
        self.color_button = QtWidgets.QPushButton(tr("Stock colour..."))
        self.color_button.clicked.connect(self._pick_color)
        c.addWidget(self.color_button)
        self._show_color()
        lay.addStretch(1)

        self.fields = {"box_margins": (self.xy, self.ztop, self.zbot), "box": (self.length, self.width, self.height),
                       "cylinder": (self.diameter, self.height), "sheet": (self.thickness, self.sheet_margin),
                       "cylinder_x": (self.diameter, self.length, self.xy) if has_models else (self.diameter, self.length)}
        self.lengths = (self.length, self.width, self.height, self.radius, self.diameter, self.xy, self.ztop,
                        self.zbot, self.thickness, self.sheet_margin, self.off_x, self.off_y)
        self.radius.setVisible(False)
        self.size_labels[self.radius].setVisible(False)
        self.diameter.valueChanged.connect(lambda v: self._sync(self.radius, v / 2.0))
        self.radius.valueChanged.connect(lambda v: self._sync(self.diameter, v * 2.0))
        kind.currentIndexChanged.connect(self._kind_changed)
        self.ptype.buttonClicked.connect(self._type_changed)
        for b in self.unit_buttons.values():
            b.toggled.connect(self._units_changed)
        for w in (self.length, self.width, self.radius, self.diameter, self.xy):
            w.valueChanged.connect(self._show_points)
        self.resolution.currentIndexChanged.connect(self._show_points)
        self.use_offset.toggled.connect(self._show_fields)
        if setup.get("units") == "in":
            self.unit_buttons["in"].setChecked(True)
        for combo in (self.kind, self.resolution, self.fixture):  # libellés longs : la page tient dans 360 px
            combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)
            combo.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self._show_fields()
        self.add_buttons(tr("OK") if new_project else tr("Apply"), tr("Cancel"))
        theme.apply(self)
        # contour du brut vu de dessus autour des 9 points d'origine
        self.setStyleSheet(self.styleSheet() + "\nQFrame#datumGrid { border: 2px solid %s; border-radius: 2px; }"
                           % theme.color("muted"))
        self._snapshot = self._state()

    # -- affichage -----------------------------------------------------------------------------------------

    def _positioned(self):
        """Brut posé autour de l'origine (les autres suivent la pièce)."""
        k = self.kind.currentData()
        return k in ("box", "cylinder") or (k == "cylinder_x" and not self.has_models)

    def _show_fields(self, _i=None):
        all_fields = {w for ws in self.fields.values() for w in ws}
        wanted = set(self.fields.get(self.kind.currentData(), ()))
        for w in all_fields:
            w.setVisible(w in wanted)
            label = self.size_labels.get(w)
            if label is not None:
                label.setVisible(w in wanted)
        positioned = self._positioned()
        self.z_box.setEnabled(positioned and self.kind.currentData() != "cylinder_x")
        for b in self.datum_buttons.values():
            b.setEnabled(positioned)
        self.use_offset.setEnabled(positioned)
        self.off_x.setEnabled(positioned and self.use_offset.isChecked())
        self.off_y.setEnabled(positioned and self.use_offset.isChecked())
        self.follow_note.setVisible(not positioned)
        self._show_points()

    @staticmethod
    def _sync(w, value):
        """Rayon et diamètre du brut rond suivis l'un par l'autre (sans boucle)."""
        if abs(w.value() - value) > 1e-9:
            w.blockSignals(True)
            w.setValue(value)
            w.blockSignals(False)

    def _kind_changed(self, _i=None):
        rotary = self.kind.currentData() == "cylinder_x"
        if rotary != self.ptype_buttons["rotary"].isChecked():
            self.ptype_buttons["rotary" if rotary else "single"].setChecked(True)
        self._show_fields()

    def _type_changed(self, _b=None):
        rotary = self.ptype_buttons["rotary"].isChecked()
        if rotary and self.kind.currentData() != "cylinder_x":
            self.kind.setCurrentIndex(self.kind.findData("cylinder_x"))
        elif not rotary and self.kind.currentData() == "cylinder_x":
            self.kind.setCurrentIndex(self.kind.findData("box"))

    def _units_changed(self, _checked=None):
        new = "in" if self.unit_buttons["in"].isChecked() else "mm"
        if new == self._unit:
            return
        old_factor = self.UNITS[self._unit][1]
        suffix, factor, decimals = self.UNITS[new]
        for w in self.lengths:
            mm = w.value() * old_factor
            lo, hi = w.property("mm_range") or (w.minimum() * old_factor, w.maximum() * old_factor)
            w.blockSignals(True)
            w.setDecimals(decimals)
            w.setRange(lo / factor, hi / factor)
            w.setSuffix(suffix)
            w.setValue(mm / factor)
            w.blockSignals(False)
        self._unit = new
        self._show_points()

    def _mm(self, w):
        return w.value() * self.UNITS[self._unit][1]

    def _footprint(self):
        k = self.kind.currentData()
        if k == "box":
            return self._mm(self.length), self._mm(self.width)
        if k == "cylinder":
            return 2 * self._mm(self.radius), 2 * self._mm(self.radius)
        if k == "cylinder_x" and not self.has_models:
            return self._mm(self.length), 2 * self._mm(self.radius)
        models = list(self.proj.job.Model.Group) if self.proj.has_job else self.proj.model_candidates()
        boxes = [m.Shape.BoundBox for m in models if getattr(m, "Shape", None) is not None and not m.Shape.isNull()]
        if not boxes:
            return None
        bb = boxes[0]
        for b in boxes[1:]:
            bb.add(b)
        margin = 2 * self._mm(self.xy) if k in ("box_margins", "cylinder_x") else 0.0
        if k == "cylinder_x":
            return max(self._mm(self.length), bb.XLength + margin), self._mm(self.diameter)
        return bb.XLength + margin, bb.YLength + margin

    def _show_points(self, _v=None):
        from ..project import sim

        res = jobsetup.resolution_mm(self.resolution.currentData())
        size = self._footprint()
        if not size:
            self.points.setText(tr("{res} mm grid", res=_decimal(res)))
            return
        n = jobsetup.points(size[0], size[1], res)
        text = tr("{n} points, {res} mm grid", n="{:,}".format(n).replace(",", " "), res=_decimal(res))
        if n > sim.MAX_CELLS:
            text += " - " + tr("too many for this size: the material check is refused above {m} points",
                               m="{:,}".format(sim.MAX_CELLS).replace(",", " "))
            theme.set_role(self.points, "warning")
        else:
            theme.set_role(self.points, "muted")
        self.points.setText(text)

    def _show_color(self):
        self.color_button.setIcon(_swatch(self.color))
        self.color_button.setToolTip(self.color)

    def _pick_color(self):
        from .qt import QtGui

        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.color), self, tr("Stock colour"))
        if c.isValid():
            self.color = c.name()
            self._show_color()

    # -- état ----------------------------------------------------------------------------------------------

    def setup(self):
        """Réglage saisi (mm)."""
        ptype = next(k for k, b in self.ptype_buttons.items() if b.isChecked())
        return jobsetup.normalized({
            "project_type": ptype, "kind": self.kind.currentData(), "length": self._mm(self.length),
            "width": self._mm(self.width), "height": self._mm(self.height), "radius": self._mm(self.diameter) / 2.0,
            "xy": self._mm(self.xy), "z_top": self._mm(self.ztop), "z_bottom": self._mm(self.zbot),
            "thickness": self._mm(self.thickness), "sheet_margin": self._mm(self.sheet_margin), "units": self._unit,
            "z_zero": "bed" if self.z_buttons["bed"].isChecked() else "top",
            "datum": next(k for k, b in self.datum_buttons.items() if b.isChecked()),
            "use_offset": self.use_offset.isChecked(), "offset": [self._mm(self.off_x), self._mm(self.off_y)],
            "z_shift": self.z_shift, "resolution": self.resolution.currentData(), "color": self.color,
            "fixture": self.fixture.currentText()})

    def _state(self):
        s = self.setup()
        s.pop("units")
        return tuple(sorted((k, repr(v) if not isinstance(v, float) else round(v, 6)) for k, v in s.items()))

    def has_unsaved_changes(self):
        return self._state() != self._snapshot

    # -- application ---------------------------------------------------------------------------------------

    def apply(self):
        from .commands import busy, _after_change, _info, _warn

        proj = self.proj
        setup = self.setup()
        k = setup["kind"]
        with undo.transaction(proj.doc, tr("Stock and fixture")):
            if k == "sheet" and proj.has_job and (jobsetup.read(proj) or {}).get("kind") == "sheet":
                # panneau rouvert : il reste tel quel (repère, résolution, couleur seulement)
                from ..project.stock import set_fixtures

                set_fixtures(proj.job, [setup["fixture"]])
                jobsetup.write(proj, setup)
                jobsetup.apply_color(proj.job, setup["color"])
                _after_change()
                return True
            if k == "sheet":
                try:
                    if proj.has_job:
                        _warn(tr("The project already has a job: the sheet is only available for a new 2D project."))
                        return False
                    with busy(tr("Stock and fixture")) as b:
                        proj.create_sheet_job(thickness=setup["thickness"], margin=setup["sheet_margin"],
                                              fixtures=[setup["fixture"]])
                    if b.stopped:
                        return False
                    jobsetup.write(proj, setup)
                    jobsetup.apply_color(proj.job, setup["color"])
                except Exception as exc:
                    _warn(tr_msg(exc))
                    return False
                FreeCADGui.SendMsgToActiveView("ViewFit")
                _after_change()
                return True
            centre = proj.machine.rotary.center_offset_mm
            if k == "cylinder_x" and centre is None:
                _warn(tr("Fill in the A axis centre in the machine profile first."))
                return False
            if k == "cylinder_x" and self.has_models:  # longueur déclarée, agrandie si la pièce et ses marges dépassent
                models = [o for o in FreeCADGui.Selection.getSelection() if getattr(o, "Shape", None)] or \
                    proj.model_candidates()
                if proj.has_job:
                    models = [c for c in proj.job.Model.Group]
                box = models[0].Shape.BoundBox
                for o in models[1:]:
                    box.add(o.Shape.BoundBox)
                setup["length"] = max(setup["length"], box.XLength + 2 * setup["xy"])
                spec = {"kind": k, "radius": setup["radius"], "length": setup["length"],
                        "x_start": box.XMin - setup["xy"], "center": tuple(centre)}
            elif k == "box_margins":
                spec = {"kind": k, "xy": setup["xy"], "z_top": setup["z_top"], "z_bottom": setup["z_bottom"]}
            else:
                spec = jobsetup.stock_spec(setup, centre)
            try:
                if not proj.has_job and not self.has_models and self._positioned():
                    from ..project import sheet as sheetmod
                    from ..project.importers import ImportResult

                    with busy(tr("Stock and fixture")) as b:
                        jobsetup.create_job(proj, setup, centre)
                        vectors = sheetmod.vector_objects(proj.doc)
                        if vectors:  # dessin importé d'abord, brut aux dimensions données : posé dedans
                            jobsetup.adopt_import(proj, ImportResult("vector", vectors))
                    if b.stopped:
                        return False
                    vo = proj.job.Stock.ViewObject
                    if vo is not None:  # le brut se voit tout de suite, en volume (pas encore de pièce dedans)
                        vo.Visibility = True
                        vo.DisplayMode = "Flat Lines"  # FreeCAD le pose en fil de fer : couleur invisible
                        vo.Transparency = 50
                        view = FreeCADGui.ActiveDocument.ActiveView if FreeCADGui.ActiveDocument else None
                        if view is not None and hasattr(view, "viewIsometric"):
                            view.viewIsometric()
                    if self.new_project:
                        remember_setup(setup)
                elif not proj.has_job:
                    sel = self._models_for_new_job()
                    if sel is None:
                        return False
                    with busy(tr("Stock and fixture")) as b:
                        proj.create_job(sel, stock=spec, fixtures=[setup["fixture"]])
                        if self._positioned():
                            jobsetup.place_in_stock(proj, sel)  # brut donné : la pièce est posée dedans
                    if b.stopped:
                        return False
                else:
                    jobsetup.apply_stock(proj, spec)  # la pièce suit le brut posé (C126)
                    from ..project.stock import set_fixtures

                    set_fixtures(proj.job, [setup["fixture"]])
                jobsetup.write(proj, setup)
                jobsetup.apply_color(proj.job, setup["color"])
            except Exception as exc:
                _warn(tr_msg(exc))
                return False
            FreeCADGui.SendMsgToActiveView("ViewFit")
            _after_change()
        return True

    def _models_for_new_job(self):
        """Pièces du job créé autour d'elles (ancien ordre : import puis brut) ; None = refus annoncé."""
        from .commands import busy, _info, _warn

        proj = self.proj
        candidates = proj.model_candidates()
        sel = [o for o in FreeCADGui.Selection.getSelection() if o in candidates]
        if not sel:
            sel = candidates
            if len(sel) > 1 and all(o.TypeId.startswith("Part::") for o in sel):
                unique = proj.unique_bodies(sel)
                if len(unique) < len(sel):
                    _info(tr("{n} duplicate bodies ignored (file imported twice?).", n=len(sel) - len(unique)))
                sel = unique
            faces = sum(len(o.Shape.Faces) for o in sel if hasattr(o, "Shape"))
            if len(sel) > 1 and all(o.TypeId.startswith("Part::") for o in sel):
                if faces <= MERGE_MAX_FACES:
                    with busy(tr("Merging the {n} bodies into one part...", n=len(sel))) as b:
                        merged = proj.merge_models(sel, proj.doc.Label)
                    if b.stopped:
                        return None
                    if merged is not None:
                        sel = [merged]
                    else:
                        _info(tr("The {n} bodies could not be merged into one solid: they are machined as separate parts.", n=len(sel)))
                else:
                    _info(tr("{n} bodies ({f} faces): too large to merge, they are machined as separate parts. To machine only some of them, select them before Stock and fixture.",
                             n=len(sel), f=faces))
        if not sel:
            from ..project import sheet as sheetmod

            if sheetmod.vector_objects(proj.doc):
                _warn(tr("The project only has 2D drawings: choose the stock type 'Sheet under the 2D drawing'."))
            else:
                _warn(tr("Import a part (STEP, STL, OBJ) or a drawing (SVG, DXF) first."))
            return None
        return sel


def _decimal(value):
    """Nombre court avec la virgule décimale en français (0,25)."""
    from ..i18n import language

    text = "%g" % value
    return text.replace(".", ",") if language() == "fr" else text


def _swatch(color):
    from .qt import QtGui

    pix = QtGui.QPixmap(16, 16)
    pix.fill(QtGui.QColor(color))
    return QtGui.QIcon(pix)


class MachinePage(Page):
    """Courses, avances, broche, contrôleur, postprocesseur, axe A (les valeurs inconnues restent vides)."""

    def __init__(self, proj, parent=None):
        super(MachinePage, self).__init__(tr("Machine profile"), parent)
        self.proj = proj
        m = proj.machine
        body = self.scrolled_body()
        outer = QtWidgets.QVBoxLayout(body)
        outer.setContentsMargins(10, 8, 10, 8)
        form = QtWidgets.QFormLayout()
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.ExpandingFieldsGrow)
        form.setRowWrapPolicy(QtWidgets.QFormLayout.WrapLongRows)  # libellé long : champ dessous (150 %, anglais)
        grbl = QtWidgets.QPushButton(tr("Read a GRBL $$ readout..."))
        grbl.setToolTip(tr("Paste the answer of GRBL to $$ (CNCjs console) or open a .txt file: travel, maximum feeds, acceleration and spindle range are filled in"))
        grbl.clicked.connect(self._read_grbl)
        outer.addWidget(grbl)
        outer.addLayout(form)
        self.widgets = {}
        from ..project.machine import FIELD_LABELS, default_machine

        # projet d'avant l'enregistrement du profil : cases vides pré-remplies par le profil enregistré de la
        # même machine (Appliquer les écrit dans le projet)
        saved = default_machine()
        saved = saved if saved.name == m.name else None
        for key in ("name", "vendor", "model", "controller", "post_processor", "post_processor_args", "travel_x_mm",
                    "travel_y_mm", "travel_z_mm", "max_feed_xy_mm_min", "max_feed_z_mm_min", "acceleration_mm_s2", "spindle_min_rpm",
                    "spindle_max_rpm", "spindle_power_w", "collet", "notes"):
            label = FIELD_LABELS[key]
            value = getattr(m, key)
            if value is None and saved is not None:
                value = getattr(saved, key)
            w = QtWidgets.QLineEdit("" if value is None else str(value))
            w.setPlaceholderText(tr("to fill in"))
            w.setCursorPosition(0)
            form.addRow(tr(label), w)
            self.widgets[key] = w
        self.range_note = QtWidgets.QLabel()
        self.range_note.setWordWrap(True)
        theme.set_role(self.range_note, "warning")
        bad_range = m.spindle_range_error()
        if bad_range:  # C146 : profil existant incohérent, montré tel quel (rien n'est corrigé)
            self.range_note.setText(tr("Inconsistent spindle range: min {lo:.0f} > max {hi:.0f} rpm, to correct",
                                       lo=bad_range[0], hi=bad_range[1]))
        self.range_note.setVisible(bool(bad_range))
        outer.insertWidget(1, self.range_note)
        self.rot = QtWidgets.QCheckBox(tr("Rotary axis A present (about X)"))
        self.rot.setChecked(bool(m.rotary.present))
        outer.addWidget(self.rot)
        abox = QtWidgets.QGroupBox(tr("A axis (indexed 3+1 and continuous)"))
        aform = QtWidgets.QFormLayout(abox)
        aform.setFieldGrowthPolicy(QtWidgets.QFormLayout.ExpandingFieldsGrow)
        self.direction = QtWidgets.QComboBox()
        self.direction.addItem(tr("to fill in"), None)
        self.direction.addItem(tr("Right hand: A+ counter-clockwise seen from +X"), "right_hand")
        self.direction.addItem(tr("Left hand: A+ clockwise seen from +X"), "left_hand")
        self.direction.setCurrentIndex(max(0, self.direction.findData(m.rotary.positive_direction)))
        # N5 : la liste prenait la largeur de son plus long choix (537 px de page pour un panneau de 426 px :
        # la droite des champs était cachée) ; le choix complet reste dans la liste déroulée
        self.direction.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.direction.setMinimumContentsLength(12)
        self.direction.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        aform.setRowWrapPolicy(QtWidgets.QFormLayout.WrapLongRows)
        aform.addRow(tr("A axis positive direction"), self.direction)
        centre = m.rotary.center_offset_mm or (None, None)
        self.a_fields = {}
        for key, label, value in (("cy", "A axis centre Y (mm)", centre[0]), ("cz", "A axis centre Z (mm)", centre[1]),
                                  ("min", "A axis min (deg)", m.rotary.min_deg), ("max", "A axis max (deg)", m.rotary.max_deg),
                                  ("feed", "A axis max feed (deg/min)", m.rotary.max_feed_deg_min),
                                  ("accel", "A axis acceleration (deg/s²)", m.rotary.acceleration_deg_s2)):
            w = QtWidgets.QLineEdit("" if value is None else str(value))
            w.setPlaceholderText(tr("to fill in"))
            w.setMinimumWidth(90)  # J3 : champ de l'axe A trop étroit, texte tronqué (« à rense... »)
            aform.addRow(tr(label), w)
            self.a_fields[key] = w
        # mandrin et contre-pointe (contrôle des collisions 4 axes) ; mandrin vide : cotes catalogue du K12-100
        # de l'utilisateur, montrées pré-remplies (Appliquer les enregistre)
        from ..project.machine import K12_100

        chuck_keys = ("chuck_diameter_mm", "chuck_length_mm", "chuck_jaw_length_mm", "chuck_jaw_diameter_mm",
                      "jaw_count")
        blank = all(getattr(m.rotary, k) is None for k in chuck_keys)
        self.chuck_fields = {}
        for key in chuck_keys + ("tailstock_diameter_mm", "tailstock_length_mm"):
            value = getattr(m.rotary, key)
            if value is None and blank and key in K12_100:
                value = K12_100[key]
            w = QtWidgets.QLineEdit("" if value is None else _number_text(value))
            w.setPlaceholderText(tr("to fill in"))
            w.setMinimumWidth(90)
            if key == "tailstock_diameter_mm":
                self.tailstock = QtWidgets.QCheckBox(tr("Tailstock"))
                self.tailstock.setChecked(bool(m.rotary.tailstock))
                aform.addRow(self.tailstock)
            aform.addRow(tr(FIELD_LABELS["rotary." + key]), w)
            self.chuck_fields[key] = w
        k12 = QtWidgets.QPushButton(tr("K12-100 chuck (catalogue values)"))

        def fill_k12():
            for key, value in K12_100.items():
                self.chuck_fields[key].setText(_number_text(value))

        k12.clicked.connect(fill_k12)
        self.k12_button = k12
        aform.addRow(k12)
        note = QtWidgets.QLabel(tr("The centre is the position of the rotation axis in the work coordinate system. Nothing is assumed: indexed operations are refused until the centre and the positive direction are filled in."))
        note.setWordWrap(True)
        theme.set_role(note, "muted")
        aform.addRow(note)
        abox.setEnabled(self.rot.isChecked())
        self.rot.toggled.connect(abox.setEnabled)
        outer.addWidget(abox)
        outer.addStretch(1)
        outer.addSpacing(24)  # J3 : les dernières lignes ne collent plus au bouton Appliquer
        self.add_buttons(tr("Apply"), tr("Cancel"))
        theme.apply(self)
        self._snapshot = self._state()

    def _read_grbl(self):
        """Relevé GRBL ``$$`` collé ou lu dans un .txt : les changements sont montrés, puis écrits dans les cases
        de la page (« Appliquer » les enregistre)."""
        from . import commands
        from ..project.machine import FIELD_LABELS, grbl_changes, parse_grbl_settings

        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(tr("Read a GRBL $$ readout"))
        lay = QtWidgets.QVBoxLayout(dlg)
        intro = QtWidgets.QLabel(tr("Paste the lines GRBL prints for $$ (for example $130=400.000), or open a .txt file. Unknown lines are ignored."))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        dlg.text = QtWidgets.QPlainTextEdit()
        dlg.text.setPlaceholderText("$110=3000.000\n$120=200.000\n$130=400.000")
        lay.addWidget(dlg.text, 1)
        pick = QtWidgets.QPushButton(tr("Open a .txt file..."))
        lay.addWidget(pick, 0, QtCore.Qt.AlignLeft)
        dlg.changes = QtWidgets.QLabel()
        dlg.changes.setWordWrap(True)
        lay.addWidget(dlg.changes)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setText(tr("Fill in the page"))
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)

        def current():
            return {k: w.text() for k, w in grbl_widgets.items()}

        grbl_widgets = dict(self.widgets)
        grbl_widgets.update({"rotary.max_feed_deg_min": self.a_fields["feed"],
                             "rotary.acceleration_deg_s2": self.a_fields["accel"]})

        def show(_=None):
            values = parse_grbl_settings(dlg.text.toPlainText())
            changes = grbl_changes(current(), values)
            if not values:
                dlg.changes.setText(tr("No GRBL setting recognised yet ($110-113, $120-121, $123, $130-132, $30, $31)."))
            elif not changes:
                dlg.changes.setText(tr("No change: the page already has these values."))
            else:
                rows = ["%s: %s → %s" % (tr(FIELD_LABELS[f]), old.strip() or tr("to fill in"), _number_text(new))
                        for f, old, new in changes]
                dlg.changes.setText(tr("Changes (written in the page, saved by Apply):") + "\n" + "\n".join(rows))
            buttons.button(QtWidgets.QDialogButtonBox.Ok).setEnabled(bool(changes))

        def open_file():
            path, _f = QtWidgets.QFileDialog.getOpenFileName(dlg, tr("Open a GRBL $$ readout"), "",
                                                             tr("Text files") + " (*.txt *.log);;* (*)")
            if not path:
                return
            try:
                with open(path, "rb") as f:
                    data = f.read()
                # « > grbl.txt » de Windows PowerShell 5.1 écrit en UTF-16
                utf16 = data[:2] in (b"\xff\xfe", b"\xfe\xff")
                dlg.text.setPlainText(data.decode("utf-16" if utf16 else "utf-8-sig", errors="replace"))
            except OSError as exc:
                dlg.changes.setText(tr("Cannot read {path}: {error}", path=path, error=str(exc)))

        dlg.text.textChanged.connect(show)
        pick.clicked.connect(open_file)
        dlg.open_file = open_file
        show()
        if commands.exec_dialog(dlg) != QtWidgets.QDialog.Accepted:
            return False
        changes = grbl_changes(current(), parse_grbl_settings(dlg.text.toPlainText()))
        for field, _old, new in changes:
            grbl_widgets[field].setText(_number_text(new))
            grbl_widgets[field].setCursorPosition(0)
        return bool(changes)

    def _state(self):
        return (tuple(w.text() for w in self.widgets.values()), self.rot.isChecked(), self.direction.currentIndex(),
                tuple(w.text() for w in self.a_fields.values()), tuple(w.text() for w in self.chuck_fields.values()),
                self.tailstock.isChecked())

    def has_unsaved_changes(self):
        return self._state() != self._snapshot

    def apply(self):
        from .commands import _after_change, _warn
        from ..project.machine import FIELD_LABELS

        m = self.proj.machine
        d = m.to_dict()
        numeric = ("travel_x_mm", "travel_y_mm", "travel_z_mm", "max_feed_xy_mm_min", "max_feed_z_mm_min", "acceleration_mm_s2",
                   "spindle_min_rpm", "spindle_max_rpm", "spindle_power_w")
        labels = dict(FIELD_LABELS, cy="A axis centre Y (mm)", cz="A axis centre Z (mm)", min="A axis min (deg)",
                      max="A axis max (deg)", feed="A axis max feed (deg/min)", accel="A axis acceleration (deg/s²)")

        def num(key, w):
            text = w.text().strip().replace(",", ".")
            if not text:
                return None
            try:
                return float(text)
            except ValueError:
                raise ValueError(tr("'{value}' is not a number: {field}", value=w.text().strip(), field=tr(labels[key])))

        try:
            for key, w in self.widgets.items():
                if key in numeric:
                    d[key] = num(key, w)
                else:
                    d[key] = w.text().strip() or (None if key in ("post_processor", "collet") else "")
            d["rotary"]["present"] = self.rot.isChecked()
            cy, cz = num("cy", self.a_fields["cy"]), num("cz", self.a_fields["cz"])
            d["rotary"]["center_offset_mm"] = (cy, cz) if cy is not None and cz is not None else None
            d["rotary"]["min_deg"] = num("min", self.a_fields["min"])
            d["rotary"]["max_deg"] = num("max", self.a_fields["max"])
            d["rotary"]["max_feed_deg_min"] = num("feed", self.a_fields["feed"])
            d["rotary"]["acceleration_deg_s2"] = num("accel", self.a_fields["accel"])
            d["rotary"]["positive_direction"] = self.direction.currentData()
            for key, w in self.chuck_fields.items():
                value = num("rotary." + key, w)
                d["rotary"][key] = int(value) if key == "jaw_count" and value is not None else value
            d["rotary"]["tailstock"] = self.tailstock.isChecked()
            new = MachineProfile.from_dict(d)
            for key in ("spindle_min_rpm", "spindle_max_rpm"):
                self.widgets[key].setStyleSheet("")
            if new.spindle_range_error():  # C146 : le maxi saisi est sous le mini
                lo, hi = new.spindle_range_error()
                self.widgets["spindle_max_rpm"].setStyleSheet("border: 2px solid #e08a00;")
                raise UserError("Spindle max ({hi:.0f} rpm) is below spindle min ({lo:.0f} rpm): one of the two looks wrong (24000 typed as 2400?)",
                                hi=hi, lo=lo)
        except ValueError as exc:
            _warn(tr_msg(exc))
            return False
        from ..project.machine import save_default_machine

        save_default_machine(new)  # repris par les prochains projets (sinon tout était à ressaisir)
        with undo.transaction(self.proj.doc, tr("Machine profile")):
            self.proj.set_machine(new)
            if self.proj.has_job and new.post_processor:
                try:
                    self.proj.job.PostProcessor = new.post_processor
                    self.proj.job.PostProcessorArgs = new.post_processor_args or ""
                except Exception as exc:
                    _warn(tr_msg(exc))
        _after_change()
        return True


def _number_text(value):
    """400.0 -> « 400 », 2.5 -> « 2.5 » (valeurs GRBL écrites dans les cases)."""
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def open_stock(proj, new_project=None):
    """Page du brut ; ``new_project`` None : celle du début de projet (brut aux dimensions données) quand rien
    n'est encore importé ni défini, comme le bouton « Ensuite » du navigateur."""
    from . import shell

    if new_project is None:
        from ..project import sheet as sheetmod

        new_project = not proj.has_job and not proj.model_candidates() and not sheetmod.vector_objects(proj.doc)

    shell.show_space("prepare")
    return shell.inspector().show_page(StockPage(proj, new_project=new_project))


def open_machine(proj):
    from . import shell

    shell.show_space("prepare")
    return shell.inspector().show_page(MachinePage(proj))
