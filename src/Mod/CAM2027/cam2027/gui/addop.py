# SPDX-License-Identifier: LGPL-2.1-or-later
"""Page « Ajouter une opération » du panneau contextuel : famille par résultat → stratégie (nom court, usage,
sélection attendue, outils compatibles) → moteur alternatif (choix secondaire) → outil et préréglage → nom.

« Créer l'opération » crée l'opération avec les valeurs du préréglage, calcule, puis ouvre **le même éditeur**
à la même place : plus de dialogue de création suivi d'un autre dialogue. La création reste une étape
d'annulation ; fermer l'éditeur sans l'accepter retire l'opération (comme avant).
"""

import FreeCADGui

from .qt import QtCore, QtWidgets
from ..i18n import UserError, tr, tr_msg
from ..project import families, undo
from ..project.operations import STRATEGIES
from . import opblocks, state, theme
from .inspector import Page
from .labels import cautious_preset_id, cautious_preset_note, preset_label

class ElidedButton(QtWidgets.QToolButton):
    """Bouton dont le libellé est abrégé (« … », infobulle = libellé complet) au lieu d'élargir le panneau."""

    def __init__(self, text):
        super(ElidedButton, self).__init__()
        self._full = text
        self.setToolTip(text)
        self.setText(text)

    def sizeHint(self):
        return QtCore.QSize(40, super(ElidedButton, self).sizeHint().height())

    def minimumSizeHint(self):
        return self.sizeHint()

    def resizeEvent(self, ev):
        room = self.width() - self.iconSize().width() - 24
        text = self.fontMetrics().elidedText(self._full, QtCore.Qt.ElideRight, max(room, 20))
        if text != self.text():
            self.setText(text)
        super(ElidedButton, self).resizeEvent(ev)


#: (clé, libellé, icône) des opérations 4 axes proposées quand le job a un axe A ; la clé est la stratégie du
#: dialogue rotatif (« rotary » : le dialogue sans stratégie imposée, « wrap_engrave » : celui de la gravure enroulée)
FOUR_AXIS = (
    ("rotary4_rough", "4-axis roughing", "cmd-rotary"),
    ("rotary4_finish", "4-axis finishing", "cmd-rotary"),
    ("rotary4_rest", "4-axis rest machining", "cmd-rotary"),
    ("rotary", "Rotary machining (A axis)", "cmd-rotary"),
    ("wrap_engrave", "Wrapped engraving (A axis)", "cmd-wrap-engrave"),
    ("wrap_contour", "Wrapped contour (continuous A axis)", "cmd-rotary"),
    ("wrap_pocket", "Wrapped pocket (continuous A axis)", "cmd-rotary"),
)


#: stratégies qui n'usinent que ce qui est choisi (dessin, arêtes) : sans sélection, rien à faire sur la pièce (C099)
SELECTION_REQUIRED = ("engrave", "vcarve")
#: sans sélection, la gravure prend tous les dessins 2D du projet (C101 : « toutes les formes du SVG »)
DRAWING_DEFAULT_KINDS = ("engrave",)
SELECTION_NOTE = "Select first the drawing shapes or edges to machine (3D view or model tree): this strategy only machines the selection."


class AddOperationPage(Page):
    def __init__(self, proj, base, parent=None):
        super(AddOperationPage, self).__init__(tr("Add operation"), parent)
        self.proj = proj
        self.base = base  # [(objet, [sous-éléments])] : sélection au moment de l'ouverture
        self.kind = None
        self._build()
        theme.apply(self)

    # -- construction --------------------------------------------------------------------------------

    def _build(self):
        from ..project import operations as opsmod
        from .toolpicker import ToolField



        body = self.scrolled_body()
        lay = QtWidgets.QVBoxLayout(body)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(6)
        self.blocks = {}

        def block(key, title, icon):
            b = opblocks.Block(key, title=tr(title), icon=icon)
            lay.addWidget(b)
            self.blocks[key] = b
            return b

        # 1. résultat : une famille par bouton
        b1 = block("result", "1. What result do you want?", "cmd-add-operation")
        rotary_project = self._rotary_project()
        if rotary_project:
            self._build_four_axis(b1)  # projet rotatif : le groupe 4 axes passe en premier
        self.family_buttons = {}
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(4)
        self.family_group = QtWidgets.QButtonGroup(self)
        self.family_group.setExclusive(True)
        for i, (key, label, icon, _kinds) in enumerate(families.FAMILIES):
            b = ElidedButton(tr(label))
            b.setIcon(theme.icon(icon))
            b.setCheckable(True)
            b.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
            b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            b.setProperty("family", key)
            b.clicked.connect(lambda _c=False, k=key: self._pick_family(k))
            self.family_group.addButton(b)
            grid.addWidget(b, i, 0)  # une colonne : deux colonnes dépassaient la largeur du panneau
            self.family_buttons[key] = b
        b1.body_layout.addLayout(grid)
        if not rotary_project:
            self._build_four_axis(b1)  # projet 1 ou 2 faces : les choix 3 axes d'abord, le groupe 4 axes après

        # 2. stratégie (pictogramme de la stratégie choisie)
        self.strategy_block = b2 = block("strategy", "2. Strategy", "pocket")
        self.kind_list = QtWidgets.QListWidget()
        self.kind_list.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.kind_list.setMaximumHeight(150)
        self.kind_list.currentItemChanged.connect(lambda cur, _prev: self._pick_kind(cur.data(QtCore.Qt.UserRole) if cur else None))
        b2.add_widget(self.kind_list)
        self.usage = QtWidgets.QLabel()
        self.usage.setWordWrap(True)
        b2.add_widget(self.usage)
        self.selection_hint = opblocks.muted("")
        b2.add_widget(self.selection_hint)
        self.engine_label = QtWidgets.QLabel(tr("Engine"))
        self.engine = QtWidgets.QComboBox()
        self.engine.setToolTip(tr("Alternative engine for the same result; the engine of an existing operation is never changed silently."))
        self.engine.currentIndexChanged.connect(self._pick_engine)
        b2.add_row(self.engine_label, self.engine)
        self.limits = opblocks.muted("")
        b2.add_widget(self.limits)

        # 3. outil et préréglage
        b3 = block("tool", "3. Tool and cutting preset", "cmd-tool-library")
        self.asm = ToolField(self.proj)  # comme Aspire : Choisir… (bibliothèque libre) / Modifier…
        self.asm.target = tr("the new operation")
        self.asm.on_chosen = self._tool_chosen
        self.asm.icon.hide()  # un pictogramme par bloc : celui du bloc suit le type de l'outil
        b3.add_widget(self.asm)
        self.asm.changed.connect(lambda: b3.set_icon(self.asm.type_icon()))
        self.tool_note = QtWidgets.QLabel()
        self.tool_note.setWordWrap(True)
        theme.set_role(self.tool_note, "warning")
        b3.add_widget(self.tool_note)
        self.preset = QtWidgets.QComboBox()
        self.preset.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.preset.setMinimumContentsLength(10)  # le libellé d'un préréglage long n'élargit pas le panneau
        b3.add_row(tr("Cutting preset"), self.preset)
        self.preset_note = QtWidgets.QLabel()  # ébauche prudente de T11 : à vérifier sur la machine [M2]
        self.preset_note.setWordWrap(True)
        theme.set_role(self.preset_note, "warning")
        self.preset_note.setVisible(False)
        b3.add_widget(self.preset_note)
        self.compatible = opblocks.muted("")
        b3.add_row(tr("Compatible tools"), self.compatible)

        # 4. nom et géométrie
        b4 = block("name", "4. Name and geometry", "op-name")
        self.name = QtWidgets.QLineEdit()
        self.name.setProperty("auto", True)
        self.name.textEdited.connect(lambda _t: self.name.setProperty("auto", False))  # nom tapé : ne plus le remplacer
        b4.add_row(tr("Name"), self.name)
        self.sel_label = QtWidgets.QLabel()
        self.sel_label.setWordWrap(True)
        b4.add_row(tr("Geometry (selection)"), self.sel_label)
        # C099 : une stratégie qui ne peut rien faire sans sélection le dit avant la création, pas après
        self.selection_note = QtWidgets.QLabel()
        self.selection_note.setWordWrap(True)
        theme.set_role(self.selection_note, "warning")
        self.selection_note.hide()
        b4.add_widget(self.selection_note)
        # C100 : la page suit la sélection (arbre, vue 3D) faite après son ouverture ; regroupée en un appel
        self._selection_timer = QtCore.QTimer(self)
        self._selection_timer.setSingleShot(True)
        self._selection_timer.timeout.connect(self.selection_changed)
        # [N4] enfant de la page dès sa création : sans axe A il n'est posé dans aucune mise en page ; sans parent
        # c'était une fenêtre cachée détruite côté C++ par le ramasse-miettes de Python à un moment quelconque, au
        # besoin pendant que PySide parcourait ``QApplication.allWidgets()`` : tas corrompu (T4-6)
        self.index = QtWidgets.QDoubleSpinBox(self)
        self.index.setRange(-361.0, 360.0)
        self.index.setDecimals(3)
        self.index.setSuffix(" °")
        self.index.setSpecialValueText(tr("(none: 3 axes)"))
        self.index.setValue(self.index.minimum())
        self.index.setToolTip(tr("Indexed 4th axis: the part is turned to this A angle, then machined in 3 axes. Select the faces or edges on the part as it is shown."))
        self.index.setEnabled(bool(self.proj.machine.rotary.present))
        if self.proj.machine.rotary.present:
            b4.add_row(tr("A index (deg)"), self.index)
        else:
            self.index.setVisible(False)
        b4.add_widget(opblocks.muted(tr("Depths, machining limit, allowance, strategy, ramp and clearance are set next, in this panel, with values prefilled from the cutting preset.")))
        lay.addStretch(1)
        self.asm.changed.connect(self._fill_presets)
        self.preset.currentIndexChanged.connect(lambda _i: setattr(self.asm, "preset_id", self.preset.currentData()))
        self.preset.currentIndexChanged.connect(lambda _i: self._show_preset_note())
        self.add_buttons(tr("Create the operation"), tr("Cancel"))
        self._opsmod = opsmod
        self._refresh_geometry()
        first = families.FAMILIES[0][0]
        if self.base and all(subs for _o, subs in self.base):
            # faces / arêtes sélectionnées : le contour est le résultat le plus courant
            first = "contour"
        self._pick_family(first)

    def _rotary_project(self):
        """Vrai si le type de projet choisi dans PRÉPARER est « Rotatif (axe A) » (C025, décision du 2 décembre 09:10)."""
        from ..project import jobsetup

        return jobsetup.is_rotary(self.proj)

    def _build_four_axis(self, b1):
        """Groupe « 4 axes » quand le job a un axe A (en premier dans un projet rotatif, sinon après les familles) : chaque bouton ouvre le dialogue de l'opération."""
        self.four_axis_buttons = {}
        self.four_axis_group = None
        if not self.proj.machine.rotary.present:
            return
        group = QtWidgets.QGroupBox(tr("4 axes"))
        grid = QtWidgets.QGridLayout(group)
        grid.setSpacing(4)
        # C005 : sans ce texte, « Surfaçage » restait affiché en 2. Stratégie et les pictogrammes (cylindre et flèche)
        # passaient pour des cadenas : chaque bouton ouvre sa propre fenêtre, les étapes 2 à 5 servent aux autres
        self.four_axis_hint = opblocks.muted(tr("Each 4-axis button opens its own window (strategy, tool, settings): the steps below are for the 3-axis operations."))
        grid.addWidget(self.four_axis_hint, 0, 0)
        # [P3] C118 : comme les entrées de menu (H7) et « Simulation 4 axes » (M3), grisés en simple ou double face
        # avec un brut ; sans brut, ils restent actifs (même règle que H7)
        flat = self.proj.has_job and not self._rotary_project()
        reason = tr("Reserved for rotary projects (A axis): Prepare > Stock and origin > Set..., project type Rotary (A axis).")
        for i, (key, label, icon) in enumerate(FOUR_AXIS):
            b = ElidedButton(tr(label))
            # infobulle = libellé complet (bouton abrégé) ; l'explication va dans la barre d'état et « Qu'est-ce que c'est ? »
            b.setStatusTip(tr("{op}: opens its window (strategy, tool, settings)", op=tr(label)))
            if flat:
                b.setStatusTip(tr(label) + " : " + reason)
                b.setWhatsThis(reason)
                b.setEnabled(False)
            b.setIcon(theme.icon(icon))
            b.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
            b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            b.clicked.connect(lambda _c=False, k=key: self._open_four_axis(k))
            grid.addWidget(b, i + 1, 0)  # une colonne : deux colonnes dépassaient la largeur du panneau
            self.four_axis_buttons[key] = b
        b1.body_layout.addWidget(group)
        self.four_axis_group = group

    def _open_four_axis(self, key):
        from . import commands

        with undo.transaction(self.proj.doc, tr("Add operation")):
            if key == "wrap_engrave":
                commands.open_wrap_dialog(self.proj)
            else:
                commands.open_wrap_dialog(self.proj, rotary=True, kind=None if key == "rotary" else key)

    # -- choix ---------------------------------------------------------------------------------------

    def _pick_family(self, key):
        self.family_buttons[key].setChecked(True)
        self.kind_list.blockSignals(True)
        self.kind_list.clear()
        for kind in families.primary_kinds(key):
            info = families.info(kind)
            item = QtWidgets.QListWidgetItem(tr(info["short"]))
            item.setData(QtCore.Qt.UserRole, kind)
            item.setToolTip(tr(STRATEGIES[kind]["label"]))
            self.kind_list.addItem(item)
        self.kind_list.blockSignals(False)
        self.kind_list.setCurrentRow(0)
        self._pick_kind(self.kind_list.item(0).data(QtCore.Qt.UserRole) if self.kind_list.count() else None)

    def _pick_kind(self, kind):
        """Stratégie principale choisie : fiche, moteurs alternatifs, outil adapté, nom proposé."""
        if kind is None:
            return
        self.engine.blockSignals(True)
        self.engine.clear()
        info = families.info(kind)
        self.engine.addItem(tr("{engine} (recommended)", engine=info["engine"]), kind)
        for alt in info["alternatives"]:
            self.engine.addItem(tr(families.info(alt)["short"]), alt)
        self.engine.blockSignals(False)
        has_alt = bool(info["alternatives"])
        self.engine.setVisible(has_alt)
        self.engine_label.setVisible(has_alt)
        self.strategy_block.set_icon(opblocks.strategy_icon(kind))
        self._set_kind(kind)

    def _pick_engine(self, _i=None):
        kind = self.engine.currentData()
        if kind:
            self._set_kind(kind)

    def _set_kind(self, kind):
        self.kind = kind
        info = families.info(kind)
        self.usage.setText(tr(info["usage"]))
        self.selection_hint.setText(tr("Selection: {what}", what=tr(info["selection"])))
        self.limits.setText(tr(STRATEGIES[kind]["limits"]) or "")
        self.limits.setVisible(bool(STRATEGIES[kind]["limits"]))
        from ..tools.model import TOOL_TYPES

        self.compatible.setText(", ".join(tr(TOOL_TYPES[t][0]) for t in families.tool_types(kind) if t in TOOL_TYPES) or "-")
        self._refresh_geometry()
        self.asm.blockSignals(True)
        self.asm.set_kind(kind)
        self.asm.blockSignals(False)
        self._fill_presets()
        if self.name.property("auto"):
            label = tr(info["short"])
            used = {o.Label for o in self.proj.operations()}
            n = 1
            while ("%s %d" % (label, n)) in used:
                n += 1
            self.name.setText("%s %d" % (label, n))

    def schedule_selection(self):
        """Sélection changée dans FreeCAD (``shell``) : relue une fois, après la rafale d'évènements."""
        self._selection_timer.start(0)

    def selection_changed(self):
        """C100 : la sélection faite après l'ouverture de la page (Rectangle choisi dans l'arbre) est celle
        que l'opération prendra."""
        if self.is_done():
            return
        try:
            self.base = current_selection(self.proj)
        except UserError:
            return  # recto-verso : faces de l'autre face, refus donné à la création
        self._refresh_geometry()

    def geometry(self):
        """Géométrie que prendra l'opération : la sélection ; sans elle, pour une gravure, tous les dessins 2D."""
        if self.base or self.kind not in DRAWING_DEFAULT_KINDS:
            return list(self.base)
        from ..project import sheet

        return [(o, []) for o in sheet.vector_objects(self.proj.doc)]

    def _missing_selection(self):
        return self.kind in SELECTION_REQUIRED and not self.geometry()

    def _refresh_geometry(self):
        if getattr(self, "primary_button", None) is None:
            return  # page en construction : refait à la fin
        if self.base:
            text = ", ".join("%s: %s" % (o.Label, " ".join(subs) or tr("whole")) for o, subs in self.base)
        elif self.geometry():
            text = tr("(nothing selected: every 2D drawing: {names})", names=", ".join(o.Label for o, _s in self.geometry()))
        else:
            text = tr("(nothing selected: whole part, or pocket floors / top faces found automatically)")
        self.sel_label.setText(text)
        missing = self._missing_selection()
        self.selection_note.setText(tr(SELECTION_NOTE) if missing else "")
        self.selection_note.setVisible(missing)
        self.primary_button.setEnabled(not missing)

    def select_strategy(self, kind):
        """Choisit la stratégie ``kind`` (famille, liste, moteur) ; utilisé par les scénarios."""
        family = families.family_of(kind)
        if family is None:
            raise ValueError("unknown strategy %r" % kind)
        self._pick_family(family)
        primaries = families.primary_kinds(family)
        if kind in primaries:
            self.kind_list.setCurrentRow(primaries.index(kind))
        else:
            owner = next(k for k in primaries if kind in families.info(k)["alternatives"])
            self.kind_list.setCurrentRow(primaries.index(owner))
            self.engine.setCurrentIndex(self.engine.findData(kind))
        return self.kind == kind

    def _tool_chosen(self, preset_id):
        """« Choisir » dans la bibliothèque : l'outil est déjà dans le champ, le préréglage est repris ici ;
        l'opération est créée par « Créer l'opération »."""
        if self.is_done():
            return False, tr("The operation panel was closed: choose a tool from its Tool block again.")
        idx = self.preset.findData(preset_id)
        if idx >= 0:
            self.preset.setCurrentIndex(idx)
        return True, tr("{tool} chosen for the new operation: click Create the operation.", tool=self.asm.tool().name)

    def _show_preset_note(self):
        text = cautious_preset_note(self.asm.tool(), self.preset.currentData())
        self.preset_note.setText(text)
        self.preset_note.setVisible(bool(text))

    def _fill_presets(self):
        self.preset.clear()
        tool = self.asm.tool()
        ok = tool is not None and self._opsmod.tool_fits(self.kind, tool)
        if tool is not None:
            for p in tool.presets:
                self.preset.addItem(preset_label(p), p.id)
            auto = cautious_preset_id(tool, self.kind)  # ébauche + T11 : préréglage prudent d'office [M2]
            if auto is not None:
                self.preset.setCurrentIndex(self.preset.findData(auto))
        self._show_preset_note()
        self.tool_note.setText("" if ok else tr("No tool of the right type for this strategy: click Choose... to choose one or create a new one."))
        self.tool_note.setVisible(not ok)

    # -- création ------------------------------------------------------------------------------------

    def apply(self):
        from . import commands

        if self.asm.currentData() is None or self.preset.currentData() is None:
            commands._warn(tr("No tool of the right type for this strategy: click Choose... to choose one or create a new one."))
            return False
        if self._missing_selection():  # Entrée malgré le bouton grisé
            commands._warn(tr(SELECTION_NOTE))
            return False
        index_deg = self.index.value() if self.index.isEnabled() and self.index.value() > self.index.minimum() else None
        with undo.transaction(self.proj.doc, tr("Add operation")):
            return create_operation(self.proj, self.kind, self.name.text().strip(), self.asm.currentData(),
                                    self.preset.currentData(), self.geometry(), index_deg)


class _IndexView:
    """Pièce vue à l'angle de l'index pour la géométrie automatique et les fonds par hauteur (fonds qui regardent
    +Z à cet angle, pas à A0) : objets du modèle remplacés par leur copie tournée, et retour. Sans index (ou sans
    géométrie automatique pour la stratégie), rien ne change."""

    def __init__(self, proj, k, index_deg):
        from ..project import indexing, operations as opsmod

        self.proj = proj
        self.angle = None
        self.to_turned, self.to_model = {}, {}
        if index_deg is None or abs(float(index_deg)) < 1e-9 or opsmod.auto_geometry(k, []) is None:
            return
        try:
            indexing.check_machine(proj.machine)
            indexing.check_angle(proj.machine, float(index_deg))
        except ValueError:  # refus donné par ``add_operation`` avec son message
            return
        self.angle = float(index_deg)

    def _turn(self, obj):
        from ..project import indexing, operations as opsmod

        if self.angle is None:
            return obj
        clone = opsmod.model_clone(self.proj.job, obj)  # clone du job ou pièce source cliquée
        if clone not in list(self.proj.job.Model.Group):
            return obj
        copy = self.proj.doc.getObject(self.to_turned.get(obj.Name, ""))
        if copy is None:  # jamais faite, ou supprimée depuis (opérations retirées) : refaite
            copy = indexing.rotated_model(self.proj.job, self.proj.machine, indexing.source_of(clone), self.angle)
            self.to_turned[obj.Name] = copy.Name
            self.to_model[copy.Name] = obj
        return copy

    def objects(self, models):
        return [self._turn(m) for m in models]

    def pairs(self, base):
        return [(self._turn(o), list(subs)) for o, subs in (base or [])]

    def back(self, base):
        return [(self.to_model.get(o.Name, o), list(subs)) for o, subs in (base or [])]

    def purge(self):
        from ..project import indexing

        if self.to_turned:
            indexing.purge_rotated(self.proj.doc)


def _index_view(proj, k, index_deg):
    return _IndexView(proj, k, index_deg)


#: profondeur par défaut (mm sous le dessin) d'un contour / d'une gravure sur un dessin 2D posé sur un brut épais
DRAWING_DEPTH = 1.0
_DRAWING_DEPTH_KINDS = ("contour2027", "profile", "pocket2d", "engrave")


def drawing_depth_params(proj, kind, base, params=None):
    """C036 : une opération sur un dessin 2D seul (SVG, DXF) ne descend pas jusqu'au fond du brut (-12 mm hérités du
    brut) : profondeur finale peu profonde, à régler. Rien pour un panneau sous le dessin (découpe à travers),
    une pièce 3D, ou une profondeur déjà donnée."""
    if kind not in _DRAWING_DEPTH_KINDS or "FinalDepth" in (params or {}) or not base:
        return {}
    from ..project import jobsetup

    if (jobsetup.read(proj) or {}).get("kind") == "sheet":
        return {}
    zmin = None
    for obj, _subs in base:
        shape = getattr(obj, "Shape", None)
        if shape is None or shape.isNull() or shape.Solids or shape.Shells:
            return {}
        z = shape.BoundBox.ZMin
        zmin = z if zmin is None else min(zmin, z)
    return {"FinalDepth": zmin - DRAWING_DEPTH}


def create_operation(proj, k, label, asm_id, preset_id, base, index_deg=None):
    """Crée l'opération (géométrie automatique, une par fond de poche), calcule, ouvre l'éditeur ; retourne True
    si une page d'édition a été ouverte ou un message donné (la page de création peut se fermer)."""
    from . import commands, opeditor, panels
    from .commands import busy, _after_change, _info, _warn, _warn_failed, default_params, helix_refusal

    opsmod = __import__("cam2027.project.operations", fromlist=["*"])
    lib = proj.library  # l'instantané a pu recevoir l'outil choisi
    a, tool, _h = lib.resolve_assembly(asm_id)
    values = tool.preset(preset_id).resolve(tool)
    params = default_params(k, tool, values)
    if k in ("millface", "offsetpocket"):
        base = opsmod.drawing_faces(proj.doc, base)  # dessin sélectionné entier : ses faces, pas la pièce (C116)
    if opsmod.whole_part_means_auto(k, base):
        base = []  # pièce sélectionnée en entier : comme sans sélection (fonds de poche, faces du dessus...)
    explicit = bool(base)
    params.update(drawing_depth_params(proj, k, base, params))
    turned = _index_view(proj, k, index_deg)
    if not base:
        models = list(proj.job.Model.Group)  # toute la pièce : chaque objet du modèle, pas seulement le premier
        with busy(tr("Computing the toolpaths...")) as b:
            seen = turned.objects(models)
            auto = opsmod.auto_geometry(k, seen)  # fonds des alvéoles d'un plateau : 0,5 s
            top = max(m.Shape.BoundBox.ZMax for m in seen) if seen else None  # à l'angle de l'index
        if auto:  # cherchée à l'angle de l'index, reportée sur la pièce (``add_operation`` la tourne)
            auto = turned.back(auto)
        else:
            turned.purge()
        if b.stopped:
            return True
        if auto is None:
            base = [(m, []) for m in models]
        elif auto:
            base = auto
        elif k == "millface":
            # pas de face plane au sommet (surface 3D d'un STL, dessus bombé) : comme le surfaçage de Fusion,
            # le dessus du brut est surfacé jusqu'au haut de la pièce, sur tout le brut
            base = [(proj.job.Stock, [opsmod.stock_top_face(proj.job.Stock)])]
            params.update({"BoundaryShape": "Stock",
                           "FinalDepth": top})
        else:
            _warn(tr("Nothing to machine found automatically for this strategy: select the faces in the 3D view (click, Ctrl+click), then add the operation."))
            return False
    if not label:
        label = tr(families.info(k)["short"]) if k in families.STRATEGY_INFO else tr(STRATEGIES[k]["label"]).split(" (")[0]
    parts = [(label, base)]
    # fonds de poche à plusieurs hauteurs : chacun jusqu'à son fond, comme Fusion. FreeCAD les usine jusqu'au
    # plus haut ; avec le plus bas comme profondeur finale, il descend partout (entailles de 1 mm sur le
    # disque WobbleRing, 40 mm sur le chauffage) : une opération par hauteur.
    # à un index, les hauteurs sont celles de la pièce tournée (à A0, ces fonds sont verticaux)
    groups = opsmod.floor_groups(turned.pairs(base)) if k in ("pocket", "pocket2d", "adaptive") else None
    if groups and len(groups) > 1:
        parts = [(tr("{name} (Z {z} mm)", name=label, z="%.2f" % z), turned.back(group)) for z, group in groups]
    try:
        added_ops = []
        for part_label, part_base in parts:
            part_params = dict(params)
            if (not explicit and k in ("pocket2d", "adaptive") and opsmod.floor_groups(turned.pairs(part_base))
                    and not opsmod.floors_have_islands(turned.pairs(part_base))):
                part_params.setdefault("UseOutline", True)  # trous débouchants laissés ouverts (Fusion)
            added_ops.append(proj.add_operation(k, part_label, a.id, preset_id, base=part_base,
                                                params=part_params, index_deg=index_deg))
        with busy(tr("Computing the toolpaths..."), stoppable=proj) as b:
            proj.compute()
    except Exception as exc:
        _warn_failed(proj, exc)
        _after_change()
        return True
    if b.stopped:  # opérations gardées, parcours incomplet (message de busy) ; pas de recalcul
        panels.refresh_project_panel()
        return True
    skipped = []
    if not explicit:
        failed = [o for o, _r in added_ops if proj.operation_state(o) == "failed"]
        skipped = [o.Label for o in failed]
        for o in failed:
            proj.remove_operation(o)
        added_ops = [(o, r) for o, r in added_ops if o not in failed]
    if added_ops and skipped:
        _info(tr("Left out, no toolpath with this tool (too narrow?): {names}", names=", ".join(skipped)))
    if not added_ops:
        _after_change()
        fit = opsmod.largest_tool_for(turned.pairs(base)) if k in ("pocket", "pocket2d", "adaptive") else None
        turned.purge()  # copies refaites pour ce diagnostic
        if fit is not None and fit < tool.geometry.diameter:
            _warn(tr("The {d} mm tool is too large for the pockets found on the part (largest tool that fits: {fit} mm): choose a smaller tool, or select the faces to machine.",
                     d="%g" % tool.geometry.diameter, fit="%.1f" % fit))
            return False
        why = helix_refusal(base, tool.geometry.diameter) if k == "helix" else None
        if why:
            _warn(why)
            return False
        _warn(tr("This strategy produced no toolpath on the whole part: select the faces or edges to machine, then add the operation again."))
        return False
    if len(added_ops) > 1:
        _after_change()
        _info(tr("One operation per pocket depth, each down to its own floor: {names}",
                 names=", ".join(o.Label for o, _r in added_ops)))
        return True
    op, rec = added_ops[0]
    if rec["warnings"]:
        _info("\n".join(tr_msg(w) for w in rec["warnings"]))
    _after_change()
    added = (proj.doc.UndoCount, tr("Add operation"))  # étape d'annulation de cet ajout (encore ouverte ici)

    def on_close(accepted):
        if not accepted:
            try:
                doc = proj.doc
                if (doc.UndoCount, (doc.UndoNames or [None])[0]) == added:
                    doc.undo()  # rien fait depuis l'ajout : on l'annule, comme s'il n'avait pas eu lieu
                else:
                    with undo.transaction(doc, tr("Delete")):
                        proj.remove_operation(op)
            except Exception as exc:
                _warn(tr("Operation failed: {error}", error=tr_msg(exc)))
            _after_change()

    opeditor.open_editor(proj, op, on_close=on_close, title=tr("New operation: {name}", name=op.Label))
    return True


def current_selection(proj):
    """Sélection FreeCAD du moment dans le document du projet : ``[(objet, [sous-éléments])]`` (ni le job ni
    le brut) ; recto-verso : refus (UserError) des faces de l'autre face."""
    from ..project import twosided

    base = []
    ignored = {proj.job.Name, getattr(proj.job.Stock, "Name", "")}
    for s in FreeCADGui.Selection.getSelectionEx():
        if s.Object.Document.Name == proj.doc.Name and getattr(s.Object, "Shape", None) \
                and s.Object.Name not in ignored:
            base.append((s.Object, list(s.SubElementNames)))
    return twosided.guard_base(proj, base)  # recto-verso : faces de la pièce de la face courante seulement


def open_page(proj):
    """Ouvre la page de création dans le panneau contextuel (sélection 3D du moment) ; retourne la page."""
    from . import shell

    try:
        base = current_selection(proj)
    except UserError as exc:
        from .commands import _warn

        _warn(tr_msg(exc))
        return None
    page = AddOperationPage(proj, base)
    shell.show_space("machine")
    return shell.inspector().show_page(page)
