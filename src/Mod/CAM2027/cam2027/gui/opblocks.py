# SPDX-License-Identifier: LGPL-2.1-or-later
"""Blocs de la page de réglage d'un parcours (éditeur d'opération, « Ajouter une opération »), façon Aspire :
un bloc par sujet, dans l'ordre de la page de référence, un pictogramme par bloc, un réglage par ligne, les unités
à droite.

Ordre des blocs : Outil, Profondeurs de coupe, Limite d'usinage, Surcote, Stratégie, Filetage, Descente en rampe,
Dégagement Z et position initiale, Nom, Réglages avancés (section repliée : avances et vitesses, entrées / sorties
et attaches, réglages spécialisés, reprise et zone). ``block_of`` dit dans quel bloc va chaque propriété FreeCAD
d'une stratégie : seuls les blocs qui ont au moins un réglage sont montrés, le reste va dans la section repliée.

``LimitChoice`` est le bloc « Limite d'usinage » : contour du modèle (toute la pièce), contour du brut (pour les
stratégies qui savent balayer le brut : ``BoundBox``), géométrie choisie dans la vue 3D (faces, arêtes, tracés du
dessin : ``Base``). Pas de dépendance à l'éditeur : testable hors écran.
"""

from .qt import QtCore, QtWidgets
from ..i18n import tr
from . import theme

#: ordre des blocs (clé interne) ; la façade ``tabs`` de l'éditeur suit le même ordre
ORDER = ("tool", "depths", "limit", "allowance", "strategy", "thread", "ramp", "clearance", "name", "advanced")

#: titres (anglais, traduits par ``tr``)
TITLES = {
    "tool": "Tool",
    "depths": "Cutting depths",
    "limit": "Machining limit",
    "allowance": "Machining allowance",
    "strategy": "Strategy",
    "thread": "Thread",
    "ramp": "Ramp entry",
    "clearance": "Z clearance and start position",
    "name": "Name",
    "advanced": "Advanced settings",
    # « Ajouter une opération »
    "result": "1. What result do you want?",
    "kind": "2. Strategy",
    "tooladd": "3. Tool and cutting preset",
    "nameadd": "4. Name and geometry",
}

#: pictogrammes « Atelier » (Resources/icons/atelier/{dark,light}) : un par bloc
ICONS = {
    "tool": "cmd-tool-library",
    "depths": "op-depths",
    "limit": "op-limit",
    "allowance": "op-allowance",
    "strategy": "pocket",  # remplacé par le pictogramme de la stratégie (``strategy_icon``)
    "thread": "drill",
    "ramp": "op-ramp",
    "clearance": "op-clearance",
    "name": "op-name",
    "advanced": "cmd-advanced",
    "result": "cmd-add-operation",
    "kind": "pocket",
    "tooladd": "cmd-tool-library",
    "nameadd": "op-name",
}

#: stratégie -> pictogramme (le même que la liste des opérations)
STRATEGY_ICONS = {
    "profile": "contour", "contour2027": "contour", "slot": "contour", "chamfer": "engrave",
    "pocket": "pocket", "pocket2d": "pocket", "offsetpocket": "pocket", "adaptive": "pocket", "rough3d": "pocket",
    "stockrough": "pocket", "drilling": "drill", "helix": "drill", "threadmill": "drill",
    "millface": "surface", "surface3d": "surface", "waterline": "surface", "scallop": "surface", "flat3d": "surface",
    "pencil": "surface", "engrave": "engrave", "vcarve": "engrave",
}


def strategy_icon(kind):
    """Pictogramme d'une stratégie, celui de sa famille à défaut."""
    if kind in STRATEGY_ICONS:
        return STRATEGY_ICONS[kind]
    try:
        from ..project import families

        family = families.family_of(kind)
        for key, _label, icon, _kinds in families.FAMILIES:
            if key == family:
                return icon
    except Exception:
        pass
    return "pocket"


# -- répartition des propriétés dans les blocs -----------------------------------------------------------------

_TOOL = ("StepDown", "StepOver", "ScallopHeight")
_DEPTHS = ("StartDepth", "FinalDepth", "FinishDepth")
_LIMIT = ("BoundBox", "BoundaryShape", "BoundaryAdjustment", "UseOutline", "processPerimeter", "processHoles",
          "processCircles")
_ALLOWANCE = ("StockToLeave", "OffsetExtra", "ExtraOffset", "DepthOffset")
_STRATEGY = ("Side", "Direction", "CutMode", "OperationType", "OffsetPattern", "ClearingPattern", "CutPattern",
             "StartAt", "ZigZagAngle", "CutPatternAngle", "SteepShallow", "ThresholdAngle", "LayerMode",
             "FinishingPass", "FinishingProfile", "WallPass", "ClearLastLayer", "RestMachining",
             "ExcludeRaisedAreas", "ClearEdges", "ForceInsideOut", "StepRest", "MaxStepHeight",
             # perçage, alésage hélicoïdal, gravure, rainure, chanfrein, reprise des angles
             "PeckEnabled", "PeckDepth", "DwellEnabled", "DwellTime", "RetractMode", "StartSide", "StartRadius",
             "StartVertex", "CustomPoint1", "CustomPoint2", "Reference1", "Reference2", "ExtendRadius",
             "ExtendPathStart", "ExtendPathEnd", "PathOrientation", "ReverseDirection", "Width", "ExtraDepth",
             "EntryPoint", "ReferenceDiameter", "Threshold", "MaxSlope")
_THREAD = ("ThreadOrientation", "ThreadType", "ThreadName", "ThreadFit", "MajorDiameter", "MinorDiameter", "Pitch",
           "TPI", "Passes")
_RAMP = ("EntryStyle", "RampAngle", "HelixAngle", "HelixConeAngle", "HelixDiameterLimit", "UseHelixArcs")
_CLEARANCE = ("ClearanceHeight", "SafeHeight", "RetractHeight")
_ENTRY = ("LeadInOut", "LeadRadius", "TabCount", "TabWidth", "TabHeight")

#: bloc des propriétés nommées ; tout le reste va dans « Réglages de la stratégie » (section repliée)
_BLOCKS = {}
for _names, _key in ((_TOOL, "tool"), (_DEPTHS, "depths"), (_LIMIT, "limit"), (_ALLOWANCE, "allowance"),
                     (_STRATEGY, "strategy"), (_THREAD, "thread"), (_RAMP, "ramp"), (_CLEARANCE, "clearance"),
                     (_ENTRY, "entry")):
    for _n in _names:
        _BLOCKS[_n] = _key

#: propriétés qui ont une signification dans le bloc Limite (``LimitChoice``) : énumération modèle / brut
BOUND_PROPS = {"BoundBox": ("BaseBoundBox", "Stock"), "BoundaryShape": (None, "Stock")}


def block_of(kind, name, param_kind=None):
    """Clé du bloc où va la propriété ``name`` de la stratégie ``kind`` : ``tool``, ``depths``, ``limit``,
    ``allowance``, ``strategy``, ``thread``, ``ramp``, ``clearance``, ``entry`` (section repliée « Entrée, sortie et
    attaches ») ou ``advanced`` (section repliée « Réglages de la stratégie »)."""
    key = _BLOCKS.get(name, "advanced")
    if name == "ExtraOffset" and param_kind not in (None, "length"):
        return "strategy"  # perçage : « pointe du foret », pas une surcote
    if name == "LeadInOut" and kind == "threadmill":
        return "thread"
    return key


# -- bloc ---------------------------------------------------------------------------------------------------------


class Block(QtWidgets.QGroupBox):
    """Bloc de la page : titre, pictogramme à gauche, contenu à droite (``body`` / ``body_layout``). Même interface
    que la section repliable de l'éditeur (``header``, ``body``, ``title_text``, ``set_expanded``, ``expanded``) pour
    la façade « onglets » des scripts et des scénarios ; un bloc est toujours déplié."""

    def __init__(self, key, title=None, icon=None, parent=None):
        self.key = key
        self.title_text = title if title is not None else tr(TITLES[key])
        super(Block, self).__init__(self.title_text, parent)
        self.setObjectName("opBlock")
        self.owner = None  # section parente (réglages avancés) à déplier pour montrer ce bloc
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(10)
        self.pictogram = QtWidgets.QLabel()
        self.pictogram.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignHCenter)
        self.pictogram.setFixedWidth(36)
        self.set_icon(icon or ICONS.get(key, "pocket"))
        row.addWidget(self.pictogram)
        self.body = QtWidgets.QWidget()
        self.body_layout = QtWidgets.QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(4)
        row.addWidget(self.body, 1)
        self.header = self  # cible du défilement (« montrer cette section »)
        self._form = None

    def set_icon(self, name):
        self.icon_name = name
        try:
            self.pictogram.setPixmap(theme.icon(name).pixmap(32, 32))
        except FileNotFoundError:
            self.pictogram.clear()

    def form(self):
        """Formulaire du bloc (libellé à gauche, champ à droite, libellé au-dessus quand c'est étroit)."""
        if self._form is None:
            self._form = QtWidgets.QFormLayout()
            self._form.setContentsMargins(0, 0, 0, 0)
            self._form.setFieldGrowthPolicy(QtWidgets.QFormLayout.ExpandingFieldsGrow)
            self._form.setRowWrapPolicy(QtWidgets.QFormLayout.WrapLongRows)
            self.body_layout.addLayout(self._form)
        return self._form

    def add_row(self, label, widget):
        self.form().addRow(label, widget)

    def add_widget(self, widget):
        self.body_layout.addWidget(widget)
        self._form = None  # un formulaire ouvert ensuite suit ce widget

    def set_expanded(self, _on):
        pass  # toujours déplié

    def expanded(self):
        return True


def muted(text):
    label = QtWidgets.QLabel(text)
    label.setWordWrap(True)
    theme.set_role(label, "muted")
    return label


# -- limite d'usinage --------------------------------------------------------------------------------------------


class LimitChoice(Block):
    """Bloc « Limite d'usinage » : contour du modèle (toute la pièce), contour du brut (``BoundBox`` = Stock),
    géométrie choisie (faces, arêtes, tracés : ``Base``), avec la liste de la géométrie, les boutons de prise de la
    sélection 3D et, selon la stratégie, le décalage de la limite et les contours traités.

    ``base()`` : géométrie effective ``[(objet, [sous-éléments])]`` (vide = tout le modèle), None pour une
    opération sans géométrie à choisir. ``bound_value()`` : valeur de la propriété de limite (``BoundBox`` /
    ``BoundaryShape``) à écrire, ou None. ``state()`` sert à détecter une modification non appliquée."""

    changed = QtCore.Signal()

    def __init__(self, doc_name, has_base, base, bound_prop=None, bound_value=None, bound_choices=(), parent=None):
        super(LimitChoice, self).__init__("limit", parent=parent)
        self.doc_name = doc_name
        self.has_base = has_base
        self.picked = [(obj, list(subs)) for obj, subs in (base or [])]
        self.bound_prop = bound_prop if bound_prop in BOUND_PROPS else None
        self._bound_initial = bound_value
        self._bound_choices = tuple(bound_choices)
        self.radios = {}
        self._ready = False
        self.group = QtWidgets.QButtonGroup(self)
        self.group.setExclusive(True)
        choices = [("model", tr("Model boundary"), tr("The whole part: everything the strategy finds on the model."))]
        if self.bound_prop == "BoundBox":
            choices.append(("stock", tr("Stock boundary"), tr("The whole stock: the passes cover the stock, not only the model.")))
        if has_base:
            choices.append(("selected", tr("Selected geometry"), tr("Faces, edges or drawing vectors chosen in the 3D view.")))
        for key, label, tip in choices:
            b = QtWidgets.QRadioButton(label)
            b.setToolTip(tip)
            b.setProperty("limit", key)
            self.group.addButton(b)
            self.radios[key] = b
            self.add_widget(b)
            b.toggled.connect(self._toggled)
        # géométrie choisie : liste et boutons
        self.geometry = QtWidgets.QWidget()
        glay = QtWidgets.QVBoxLayout(self.geometry)
        glay.setContentsMargins(0, 0, 0, 0)
        glay.setSpacing(4)
        self.base_list = QtWidgets.QListWidget()
        self.base_list.setMaximumHeight(90)
        self.base_list.setToolTip(tr("Click an item to highlight it in the 3D view"))
        self.base_list.itemClicked.connect(self._highlight)
        glay.addWidget(self.base_list)
        grid = QtWidgets.QVBoxLayout()  # un bouton par ligne : tient dans un panneau de 360 px à 150 %
        grid.setSpacing(4)
        self.replace_button = QtWidgets.QPushButton(tr("Use the 3D selection"))
        self.add_button = QtWidgets.QPushButton(tr("Add the 3D selection"))
        self.clear_button = QtWidgets.QPushButton(tr("Whole model"))
        self.replace_button.clicked.connect(lambda: self.take_selection(replace=True))
        self.add_button.clicked.connect(lambda: self.take_selection(replace=False))
        self.clear_button.clicked.connect(self.clear_base)
        for b in (self.replace_button, self.add_button, self.clear_button):
            grid.addWidget(b)
        glay.addLayout(grid)
        self.hint = muted(tr("Select faces, edges or drawing vectors in the 3D view, then take the selection."))
        glay.addWidget(self.hint)
        self.add_widget(self.geometry)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        self.add_widget(self.status)
        # valeur de la limite (BoundBox / BoundaryShape) : liste cachée tenue en phase avec les boutons radio
        self.bound_combo = None
        if self.bound_prop is not None:
            self.bound_combo = QtWidgets.QComboBox(self)  # parent : jamais posée dans le cas BoundBox
            for c in self._bound_choices:
                self.bound_combo.addItem(tr(c), c)
            if bound_value in self._bound_choices:
                self.bound_combo.setCurrentIndex(list(self._bound_choices).index(bound_value))
            self.bound_combo.currentIndexChanged.connect(lambda _i: self.changed.emit())
            if self.bound_prop == "BoundBox":
                self.bound_combo.setVisible(False)  # dit par les boutons radio
            else:
                from ..project import paramspec

                label, _group, help_text = paramspec.spec(self.bound_prop)
                self.bound_combo.setToolTip(tr(help_text))
                self.add_row(tr(label), self.bound_combo)
        self._refresh_base_list()
        initial = "selected" if (has_base and self.picked) else ("stock" if bound_value == "Stock" and "stock" in self.radios else "model")
        self.radios[initial].setChecked(True)
        self._show_geometry()
        self._ready = True

    # -- état ----------------------------------------------------------------------------------------------------

    def current(self):
        for key, b in self.radios.items():
            if b.isChecked():
                return key
        return "model"

    def select(self, key):
        if key in self.radios:
            self.radios[key].setChecked(True)

    def base(self):
        """Géométrie effective : None (rien à choisir), [] (tout le modèle) ou la liste choisie."""
        if not self.has_base:
            return None
        return [(obj, list(subs)) for obj, subs in self.picked] if self.current() == "selected" else []

    def bound_value(self):
        if self.bound_combo is None:
            return None
        return self.bound_combo.currentData()

    def state(self):
        return (self.current(), tuple((o.Name, tuple(subs)) for o, subs in self.picked), self.bound_value())

    def summary(self):
        """« 2 face(s) » / « whole part » / « whole stock » / « generated geometry »."""
        if not self.has_base:
            return tr("generated geometry")
        key = self.current()
        if key == "stock":
            return tr("whole stock")
        if key != "selected" or not self.picked:
            return tr("whole part")
        subs = [s for _o, ss in self.picked for s in ss]
        if not subs:
            return tr("{n} object(s)", n=len(self.picked))
        kinds = {"Face": tr("face(s)"), "Edge": tr("edge(s)"), "Vertex": tr("vertex/vertices")}
        counts = {}
        for s in subs:
            kind = next((k for k in kinds if s.startswith(k)), "?")
            counts[kind] = counts.get(kind, 0) + 1
        return ", ".join("%d %s" % (n, kinds.get(k, k)) for k, n in counts.items())

    # -- réactions -----------------------------------------------------------------------------------------------

    def _toggled(self, on):
        if not on:
            return
        key = self.current()
        if self.bound_combo is not None and self.bound_prop == "BoundBox":
            wanted = "Stock" if key == "stock" else "BaseBoundBox"
            idx = self.bound_combo.findData(wanted)
            if idx >= 0 and idx != self.bound_combo.currentIndex():
                self.bound_combo.setCurrentIndex(idx)  # émet changed
        self._show_geometry()
        if self._ready and self.has_base and key == "selected":
            QtCore.QTimer.singleShot(0, self._reveal_buttons)  # pas à l'ouverture de la page
        self.changed.emit()

    def _show_geometry(self):
        self.geometry.setVisible(self.has_base and self.current() == "selected")

    def _reveal_buttons(self):
        """C030 : la liste et les boutons apparus font grandir la page ; la zone défilante est remise à jour et fait
        défiler jusqu'au dernier bouton, sinon il restait sous le pied de page fixe."""
        try:
            area = self.parentWidget()
            while area is not None and not isinstance(area, QtWidgets.QScrollArea):
                area = area.parentWidget()
            if area is None or not self.geometry.isVisible():
                return
            body = area.widget()
            if body is not None and body.layout() is not None:
                body.layout().invalidate()
                body.layout().activate()
                body.updateGeometry()
            area.ensureWidgetVisible(self.clear_button, 0, 12)
        except RuntimeError:  # page déjà détruite
            pass

    def set_base(self, base):
        """Géométrie relue sur l'opération (après un changement d'index A) ; bouton radio suivi."""
        self.picked = [(obj, list(subs)) for obj, subs in (base or [])]
        self._refresh_base_list()
        if self.has_base and self.picked:
            self.select("selected")
        elif self.current() == "selected":
            self.select("model")

    def _refresh_base_list(self):
        self.base_list.clear()
        if not self.picked:
            self.base_list.addItem(tr("(whole model)"))
        for obj, subs in self.picked:
            item = QtWidgets.QListWidgetItem("%s: %s" % (obj.Label, " ".join(subs) or tr("whole")))
            item.setData(QtCore.Qt.UserRole, (obj.Name, list(subs)))
            self.base_list.addItem(item)

    def _highlight(self, item):
        data = item.data(QtCore.Qt.UserRole)
        if not data:
            return
        name, subs = data
        try:
            import FreeCADGui

            FreeCADGui.Selection.clearSelection()
            for sub in subs or [""]:
                FreeCADGui.Selection.addSelection(self.doc_name, name, sub)
        except Exception:
            pass

    def take_selection(self, replace=True, selection=None):
        """Sélection 3D (ou ``selection`` : [(objet, [sous-éléments])] pour les tests) prise comme géométrie."""
        if selection is None:
            selection = []
            try:
                import FreeCADGui

                for s in FreeCADGui.Selection.getSelectionEx():
                    if s.Object.Document.Name == self.doc_name and getattr(s.Object, "Shape", None):
                        selection.append((s.Object, list(s.SubElementNames)))
            except Exception:
                selection = []
        if not selection:
            self.status.setText(tr("Nothing selected in the 3D view."))
            return False
        self.picked = list(selection) if replace else self.picked + list(selection)
        self.status.setText("")
        self._refresh_base_list()
        self.select("selected")
        QtCore.QTimer.singleShot(0, self._reveal_buttons)
        self.changed.emit()
        return True

    def clear_base(self):
        self.picked = []
        self._refresh_base_list()
        self.select("model")
        self.changed.emit()
