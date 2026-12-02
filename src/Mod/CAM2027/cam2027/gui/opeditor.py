# SPDX-License-Identifier: LGPL-2.1-or-later
"""Éditeur d'opération : une page du panneau contextuel en blocs à pictogramme, dans l'ordre de la page de
réglage d'un parcours d'Aspire (``gui/opblocks.py``).

1. Outil (nom, Choisir… / Modifier…, préréglage, passe axiale et recouvrement) ; 2. profondeurs de coupe ;
3. limite d'usinage (contour du modèle, contour du brut, géométrie choisie, décalage) ; 4. surcote ;
5. stratégie (motif, sens, ordre, profil de finition, zones déjà usinées, angle…) ; 6. filetage ; 7. descente en
rampe ; 8. dégagement Z et position initiale ; 9. nom ; 10. réglages avancés dans une section repliée (avances et
vitesses, entrées / sorties et attaches, réglages spécialisés, reprise et zone). Seuls les blocs qui ont un sens
pour la stratégie sont montrés. Un bandeau garde visibles le diamètre, la broche, les avances, la profondeur
finale, la passe axiale et les hauteurs de sécurité ; un résumé concret précède le calcul.

Travaille toujours sur une opération FreeCAD existante : les genres de propriétés, les énumérations et les
valeurs courantes sont lus sur l'objet (``operations.param_kind`` / ``read_params``), les libellés et aides
viennent de ``project.paramspec``, le bloc de chaque propriété de ``opblocks.block_of``. La même page sert à la
création (ouverte juste après « Ajouter une opération ») et à la modification. ``tabs`` reste une façade
« onglets » sur les blocs et les sections avancées (scripts et scénarios) ; ``widgets`` donne le champ de chaque
propriété, où qu'il soit.
"""

from collections import OrderedDict

import FreeCAD
import FreeCADGui

from .qt import QtCore, QtGui, QtWidgets
from ..i18n import tr, tr_msg
from .labels import cautious_preset_id, cautious_preset_note, preset_label, v_angle
from ..tools import bridge
from ..project.operations import STRATEGIES, param_kind, read_params, thread_names
from ..project import paramspec, undo
from ..project import leads as _leads
from .. import compat26
from . import opblocks, state, panels, theme
from .inspector import Page


_DRESSUP_KINDS = ("profile", "pocket", "adaptive", "slot", "millface")
_DRESSUP_CHOICES = {
    "Method": ("RampMethod1", "RampMethod2", "RampMethod3", "Helix"),
    "RampFeedRate": ("Horizontal Feed Rate", "Vertical Feed Rate", "Ramp Feed Rate", "Custom"),
    "Style": ("Dogbone", "T-bone horizontal", "T-bone vertical", "T-bone long edge", "T-bone short edge"),
    "Side": ("Left", "Right"),
    "Incision": ("adaptive", "fixed", "custom"),
    "StyleIn": _leads.styles(),
    "StyleOut": _leads.styles(),
}
_DRESSUP_LABELS = {
    "Style": "Bone style",
    "Side": "Side of the path",
    "Incision": "Bone length",
    "Custom": "Custom length",
    "Width": "Tag width",
    "Height": "Tag height",
    "Angle": "Angle",
    "Radius": "Fillet radius",
    "Method": "Ramp method",
    "RampFeedRate": "Ramp feed rate",
    "UseStartDepth": "Only below a start depth",
    "DressupStartDepth": "Ramp start depth",
    "StyleIn": "Lead-in style",
    "RadiusIn": "Lead-in radius",
    "AngleIn": "Lead-in sweep angle",
    "StyleOut": "Lead-out style",
    "RadiusOut": "Lead-out radius",
    "AngleOut": "Lead-out sweep angle",
}

#: paramètres toujours visibles dans le bandeau (nom FreeCAD -> libellé court)
_KEY_PARAMS = (("FinalDepth", "Depth"), ("StepDown", "Step down"), ("SafeHeight", "Safe"), ("ClearanceHeight", "Clearance"))


class Section(QtWidgets.QWidget):
    """Section dépliable : en-tête (flèche + titre) et corps ; ``owner`` : bloc parent à déplier avant elle."""

    def __init__(self, title, body, expanded=True, parent=None, icon=None):
        super(Section, self).__init__(parent)
        self.title_text = title
        self.owner = None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QtWidgets.QWidget()
        hl = QtWidgets.QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(0)
        self.pictogram = None
        if icon:
            self.pictogram = QtWidgets.QLabel()
            self.pictogram.setFixedWidth(36)
            self.pictogram.setAlignment(QtCore.Qt.AlignCenter)
            try:
                self.pictogram.setPixmap(theme.icon(icon).pixmap(24, 24))
            except FileNotFoundError:
                pass
            hl.addWidget(self.pictogram)
        self.header = QtWidgets.QToolButton()
        self.header.setObjectName("sectionHeader")
        self.header.setText(title)
        self.header.setCheckable(True)
        self.header.setChecked(expanded)
        self.header.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.header.setArrowType(QtCore.Qt.DownArrow if expanded else QtCore.Qt.RightArrow)
        self.header.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.header.toggled.connect(self._toggled)
        hl.addWidget(self.header, 1)
        lay.addWidget(head)
        self.body = body
        body.setContentsMargins(8, 4, 8, 8)
        body.setVisible(expanded)
        lay.addWidget(body)

    def _toggled(self, on):
        self.header.setArrowType(QtCore.Qt.DownArrow if on else QtCore.Qt.RightArrow)
        self.body.setVisible(on)

    def set_expanded(self, on):
        self.header.setChecked(bool(on))

    def expanded(self):
        return self.header.isChecked()


class _Sections(object):
    """Façade « onglets » sur les blocs et les sections avancées : ``count`` / ``tabText`` / ``setCurrentIndex`` /
    ``currentWidget`` / ``addTab`` comme un ``QTabWidget`` (scripts, scénarios, modules qui ajoutent une section).
    ``addTab`` ajoute une section repliée dans les réglages avancés."""

    def __init__(self, editor):
        self.editor = editor
        self.sections = []
        self._current = 0

    def add(self, section):
        self.sections.append(section)
        return len(self.sections) - 1

    def addTab(self, widget, title, expanded=False):
        section = Section(title, widget, expanded)
        advanced = getattr(self.editor, "advanced", None)
        if advanced is not None:
            section.owner = advanced
            advanced.body_layout.addWidget(section)
        else:
            self.editor.sections_layout.addWidget(section)
        return self.add(section)

    def count(self):
        return len(self.sections)

    def tabText(self, index):
        return self.sections[index].title_text

    def widget(self, index):
        return self.sections[index].body

    def currentIndex(self):
        return self._current

    def currentWidget(self):
        return self.sections[self._current].body if self.sections else None

    def setCurrentIndex(self, index):
        if index < 0 or index >= len(self.sections):
            return
        self._current = index
        section = self.sections[index]
        owner = getattr(section, "owner", None)
        if owner is not None:
            owner.set_expanded(True)
        section.set_expanded(True)
        area = getattr(self.editor, "scroll_area", None)
        if area is not None:
            QtWidgets.QApplication.processEvents()
            area.ensureWidgetVisible(section.header)
            # pas de défilement horizontal (barre coupée) : à 150 %, le décalage rognait le début des libellés (T2)
            area.horizontalScrollBar().setValue(0)

    def section(self, index):
        return self.sections[index]


def fit_width(root):
    """Rien ne force la largeur de la page : listes déroulantes à leur largeur utile (pas celle du plus long
    choix, « Préréglage… (ébauche, bois) »), libellés repliés ; le panneau de 360-440 px ne défile jamais en
    largeur."""
    for combo in root.findChildren(QtWidgets.QComboBox):
        combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(10)
        combo.setSizePolicy(QtWidgets.QSizePolicy.Expanding, combo.sizePolicy().verticalPolicy())
    for label in root.findChildren(QtWidgets.QLabel):
        if not label.wordWrap() and len(label.text()) > 28:
            label.setWordWrap(True)


def _decimals(value, minimum=3, maximum=6):
    """Décimales du champ : au moins ``minimum``, assez pour relire la valeur sans l'arrondir (0,0025 mm de
    déflexion devenait 0,003 et « Calculer » l'écrivait sans qu'on ait rien touché)."""
    try:
        v = abs(float(value or 0.0))
    except (TypeError, ValueError):
        return minimum
    n = minimum
    while n < maximum and abs(round(v, n) - round(v, maximum)) > 10 ** -(maximum + 1):
        n += 1
    return n


class _VectorWidget(QtWidgets.QWidget):
    """Trois champs X / Y / Z en mm pour une propriété vecteur."""

    def __init__(self, value=None, parent=None):
        super(_VectorWidget, self).__init__(parent)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.boxes = []
        for i, axis in enumerate(("X", "Y", "Z")):
            lay.addWidget(QtWidgets.QLabel(axis))
            box = QtWidgets.QDoubleSpinBox()
            box.setRange(-100000, 100000)
            box.setDecimals(3)
            box.setValue(float(value[i]) if value else 0.0)
            lay.addWidget(box)
            self.boxes.append(box)

    def value(self):
        return tuple(b.value() for b in self.boxes)


class OperationEditor(Page):
    """Page non modale ; ``on_close(accepted)`` est appelé à la fermeture."""

    dialog_like = False

    def __init__(self, proj, op, parent=None, on_close=None, title=None):
        super(OperationEditor, self).__init__(title or tr("Operation: {name}", name=op.Label), parent)
        self.proj = proj
        self.op = op
        self.op_key = (proj.doc.Name, op.Name)  # lisible même quand l'objet n'existe plus
        self.rec = proj.registry.get(op.Name, {})
        self.kind = self.rec.get("kind", "?")
        self.on_close = on_close
        self.widgets = {}
        self.blocks = OrderedDict()
        self.advanced = None
        self.limit = None
        self.rest_limit = None
        self._build()
        theme.apply(self)
        self._snapshot = self._current_state()
        self._refresh_key_values()
        # clavier : Ctrl+Entrée = appliquer ; le nom a le focus à l'ouverture
        shortcut_cls = getattr(QtGui, "QShortcut", None) or QtWidgets.QShortcut  # Qt6 : QtGui, Qt5 : QtWidgets
        self._shortcuts = []
        for seq in ("Ctrl+Return", "Ctrl+Enter"):
            sc = shortcut_cls(QtGui.QKeySequence(seq), self)
            sc.setContext(QtCore.Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(self.apply)
            self._shortcuts.append(sc)
        for edit in self.findChildren(QtWidgets.QLineEdit) + self.findChildren(QtWidgets.QAbstractSpinBox):
            edit.installEventFilter(self)
        self.name.setFocus()
        self.name.selectAll()

    def eventFilter(self, obj, event):
        """Ctrl+Z / Ctrl+Y dans un champ de la page sans saisie en attente : l'annulation du document (FreeCAD), pas
        celle du champ. Après Ctrl+Entrée, le focus reste (ou revient, après Alt+Tab) dans le champ Nom ; le champ
        prenait Ctrl+Z pour effacer sa propre frappe, le changement appliqué restait et la page repassait
        « modifiée » (fusion de la nuit 4). Une saisie en attente garde l'annulation du champ. FreeCAD accepte le
        raccourci pour les champs de saisie avant les filtres de Fraiz : la touche arrive donc au champ, et c'est
        elle qui lance Annuler / Rétablir."""
        kind = event.type()
        if kind not in (QtCore.QEvent.ShortcutOverride, QtCore.QEvent.KeyPress):
            return False
        undo_key = event.matches(QtGui.QKeySequence.Undo)
        if not undo_key and not event.matches(QtGui.QKeySequence.Redo):
            return False
        try:
            pending = self.has_unsaved_changes()
        except (RuntimeError, AttributeError):  # page en construction ou détruite
            return False
        if pending:
            return False
        if kind == QtCore.QEvent.ShortcutOverride:
            event.ignore()  # sans autre filtre : la commande Annuler / Rétablir de la fenêtre reçoit le raccourci
            return True
        FreeCADGui.runCommand("Std_Undo" if undo_key else "Std_Redo")
        return True

    def first_field(self):
        return self.name  # le nom, en bas de la page, garde le clavier à l'ouverture

    def handle_key(self, event):
        """Entrée : Calculer (la page se ferme une fois calculé) ; Ctrl+Entrée : appliquer et rester sur la page
        (avant : Ctrl+Entrée passait aussi par le bouton principal et fermait la page)."""
        if event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter) and event.modifiers() & QtCore.Qt.ControlModifier:
            self.apply()
            return True
        return super(OperationEditor, self).handle_key(event)

    # -- construction ----------------------------------------------------------

    def _build(self):
        meta = STRATEGIES.get(self.kind, {"label": extra_label(self.kind), "limits": "", "params": ()})
        from ..project import families

        info = families.STRATEGY_INFO.get(self.kind)
        # bandeau des valeurs clés (toujours visible) et résumé avant calcul
        self.key_strip = QtWidgets.QLabel()
        self.key_strip.setObjectName("keyStrip")
        self.key_strip.setWordWrap(True)
        self.key_strip.setContentsMargins(10, 2, 10, 2)
        self.key_strip.setTextFormat(QtCore.Qt.RichText)
        self.outer.addWidget(self.key_strip)
        self.summary = QtWidgets.QLabel()
        self.summary.setWordWrap(True)
        self.summary.setContentsMargins(10, 0, 10, 4)
        theme.set_role(self.summary, "muted")
        self.outer.addWidget(self.summary)

        body = self.scrolled_body()
        self.sections_layout = QtWidgets.QVBoxLayout(body)
        self.sections_layout.setContentsMargins(8, 6, 8, 6)
        self.sections_layout.setSpacing(6)
        self.tabs = _Sections(self)
        names = [n for n in meta.get("params", ()) if n in self.op.PropertiesList]
        self._kinds = {n: param_kind(self.op, n) for n in names}
        placed = {n: opblocks.block_of(self.kind, n, self._kinds[n][0]) for n in names}

        def names_in(key):
            return [n for n in names if placed[n] == key]

        # l'ordre de la page de référence
        self._tool_block(names_in("tool"))
        self._param_block("depths", names_in("depths"))
        self._limit_block(names_in("limit"))
        self._param_block("allowance", names_in("allowance"))
        self._strategy_block(names_in("strategy"), info, meta)
        self._param_block("thread", names_in("thread"))
        self._ramp_block(names_in("ramp"))
        self._clearance_block(names_in("clearance"))
        self._name_block()
        self._advanced_block(names_in("entry"), names_in("advanced"))
        if meta.get("limits"):
            limits = QtWidgets.QLabel(tr(meta["limits"]))
            limits.setWordWrap(True)
            limits.setContentsMargins(2, 4, 2, 4)
            limits.setProperty("role", "muted")
            self.sections_layout.addWidget(limits)
        self.sections_layout.addStretch(1)

        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        self.status.setContentsMargins(10, 4, 10, 0)
        self.outer.addWidget(self.status)
        self.add_buttons(tr("Compute"), tr("Close"), extra=((tr("Discard changes"), self.revert),))
        self.primary_button.setToolTip(tr("Apply the settings and compute the toolpaths (Enter)"))
        self.primary_button.clicked.disconnect()
        self.primary_button.clicked.connect(self.apply_and_close)
        self.cancel_button.clicked.disconnect()
        self.cancel_button.clicked.connect(self.close_requested)
        self.revert_button = self.extra_buttons[tr("Discard changes")]
        self.revert_button.setEnabled(False)
        fit_width(body)
        self._watch_changes()

    def _add_block(self, block):
        """Pose le bloc dans la page et l'inscrit dans la façade des sections."""
        self.blocks[block.key] = block
        self.sections_layout.addWidget(block)
        self.tabs.add(block)
        return block

    def _watch_changes(self):
        """Chaque champ signale sa modification : bandeau, résumé et bouton « Annuler les modifications »."""
        # [N4] signal lu seulement sur les champs de saisie : lire les 4 noms sur chaque widget de la page (étiquettes,
        # cadres, champs internes des boîtes numériques) gardait ~15 Ko d'objets signal de PySide par ouverture
        for w in self.findChildren(QtWidgets.QWidget):
            if isinstance(w, (QtWidgets.QScrollBar, QtWidgets.QAbstractScrollArea)):
                continue
            parent = w.parentWidget()
            if isinstance(w, QtWidgets.QLineEdit) and isinstance(parent, (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox)):
                if isinstance(parent, QtWidgets.QComboBox):
                    names = ("textChanged",)  # texte tapé dans une liste modifiable
                else:
                    continue  # champ interne d'une boîte numérique : sa boîte signale déjà valueChanged
            elif isinstance(w, (QtWidgets.QAbstractSpinBox, QtWidgets.QAbstractSlider)):
                names = ("valueChanged",)
            elif isinstance(w, QtWidgets.QComboBox):
                names = ("currentIndexChanged",)
            elif isinstance(w, QtWidgets.QAbstractButton):
                names = ("toggled",)
            elif isinstance(w, QtWidgets.QLineEdit):
                names = ("textChanged",)
            elif type(w).__module__.startswith("cam2027"):
                names = ("valueChanged", "currentIndexChanged", "toggled", "textChanged")  # champs propres
            else:
                continue
            for sig in names:
                signal = getattr(w, sig, None)
                if signal is not None:
                    try:
                        signal.connect(self._on_change)
                    except (TypeError, RuntimeError):
                        pass
        if self.limit is not None:
            self.limit.changed.connect(self._on_change)

    def _on_change(self, *_a):
        if not hasattr(self, "revert_button") or not hasattr(self, "_snapshot"):
            return  # page en construction
        self._refresh_key_values()
        self.revert_button.setEnabled(self.has_unsaved_changes())

    # -- bloc Outil ------------------------------------------------------------------

    def _tool_block(self, names):
        from .toolpicker import ToolField

        block = self._add_block(opblocks.Block("tool"))
        # comme Aspire : Choisir… (bibliothèque en fenêtre libre) / Modifier…, outils du document en liste
        self.asm_combo = ToolField(self.proj, self.rec.get("kind"))
        self.asm_combo.target = self.op.Label
        self.asm_combo.op_name = self.op.Name  # [C135]
        self.asm_combo.on_chosen = self._tool_chosen
        self.asm_combo.reopen = lambda key=self.op_key: _tool_field_of(key)
        self.asm_combo.set_assembly(self.rec.get("assembly_id"))
        self.asm_combo.icon.hide()  # un pictogramme par bloc : celui du bloc suit le type de l'outil
        block.add_widget(self.asm_combo)
        self.asm_combo.changed.connect(lambda b=block: b.set_icon(self.asm_combo.type_icon()))
        block.set_icon(self.asm_combo.type_icon())
        self.preset_combo = QtWidgets.QComboBox()
        self.preset_combo.setToolTip(tr("Values are copied at creation time: a later change of the library never alters this operation. Choosing another tool or preset here and applying copies the new values (another cutter replaces the tool controller; strategy settings are kept)."))
        block.add_row(tr("Cutting preset"), self.preset_combo)
        self.preset_note = QtWidgets.QLabel()  # ébauche prudente de T11 : à vérifier sur la machine [M2]
        self.preset_note.setWordWrap(True)
        theme.set_role(self.preset_note, "warning")
        self.preset_note.setVisible(False)
        block.add_widget(self.preset_note)
        self._add_params(block, names)
        self.asm_combo.changed.connect(self._fill_presets)
        self.preset_combo.currentIndexChanged.connect(lambda _i: self._show_values())
        self._fill_presets(select=self.rec.get("preset_id"))
        return block

    def _tool_chosen(self, preset_id):
        """« Choisir » dans la bibliothèque : outil (déjà posé dans le champ) et préréglage appliqués à
        l'opération et parcours recalculés, en une étape d'annulation (Ctrl+Z rend l'outil d'avant)."""
        if self.is_done():
            return False, tr("The operation panel was closed: choose a tool from its Tool block again.")
        idx = self.preset_combo.findData(preset_id)
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        if not self.apply():
            return False, self.status.text()
        return True, tr("{tool} applied to {op}: toolpaths computed (Ctrl+Z undoes it).",
                        tool=tr(self.asm_combo.tool().name), op=self.op.Label)

    def _fill_presets(self, select=None):
        lib = self.proj.library
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        asm_id = self.asm_combo.currentData()
        tool = lib.tool(lib.assembly(asm_id).tool_id) if asm_id else None
        if tool is not None:
            for p in tool.presets:
                self.preset_combo.addItem(preset_label(p), p.id)
            idx = self.preset_combo.findData(select) if select else -1
            if idx < 0:  # ébauche + T11 : préréglage prudent d'office [M2]
                idx = self.preset_combo.findData(cautious_preset_id(tool, self.rec.get("kind")))
            self.preset_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.preset_combo.blockSignals(False)
        self._show_values()

    def _show_values(self):
        self.asm_combo.preset_id = self.preset_combo.currentData()  # préréglage proposé par la bibliothèque
        asm_id = self.asm_combo.currentData()
        lib = self.proj.library
        note = cautious_preset_note(lib.tool(lib.assembly(asm_id).tool_id) if asm_id else None,
                                    self.preset_combo.currentData())
        self.preset_note.setText(note)
        self.preset_note.setVisible(bool(note))
        self._show_preset_values()

    def _show_preset_values(self):
        """Valeurs du préréglage choisi : avances de la section « Avances et vitesses », bandeau."""
        lib = self.proj.library
        asm_id, preset_id = self.asm_combo.currentData(), self.preset_combo.currentData()
        if not asm_id or not preset_id:
            return
        tool = lib.tool(lib.assembly(asm_id).tool_id)
        try:
            values = tool.preset(preset_id).resolve(tool)
        except (KeyError, ValueError) as exc:
            self.status.setText(tr_msg(exc))
            return
        self._preset_values = values
        self._preset_name = preset_label(tool.preset(preset_id))
        if hasattr(self, "feed_widgets"):
            # autre outil ou préréglage : ses valeurs remplacent les surcharges de l'ancien
            same = (asm_id, preset_id) == (self.rec.get("assembly_id"), self.rec.get("preset_id"))
            self._load_feeds(self.proj.effective_values(self.rec) if same else values)
        if hasattr(self, "key_strip"):
            self._refresh_key_values()

    # -- avances et vitesses (section avancée) --------------------------------------

    FEEDS = (("spindle_rpm", "Spindle speed", "rpm"), ("feed_mm_min", "Cutting feed", "mm/min"),
             ("plunge_feed_mm_min", "Plunge feed", "mm/min"))

    def _feeds_tab(self):
        """Broche, avance, plongée : valeur du préréglage ou surcharge propre à l'opération, source affichée."""
        w = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(w)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.ExpandingFieldsGrow)
        form.setRowWrapPolicy(QtWidgets.QFormLayout.WrapLongRows)
        self.feed_widgets = {}
        for key, label, unit in self.FEEDS:
            spin = QtWidgets.QDoubleSpinBox()
            spin.setRange(0.1, 1000000.0)
            spin.setDecimals(0)
            spin.setSuffix(" " + unit)
            source = QtWidgets.QLabel()
            source.setProperty("role", "muted")
            source.setWordWrap(True)
            col = QtWidgets.QVBoxLayout()
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(0)
            col.addWidget(spin)
            col.addWidget(source)
            form.addRow(tr(label), col)
            self.feed_widgets[key] = (spin, source)
            spin.valueChanged.connect(lambda _v: self._refresh_feed_sources())
        self.values_grid = QtWidgets.QGridLayout()
        box = QtWidgets.QGroupBox(tr("Values of the cutting preset"))
        box.setLayout(self.values_grid)
        form.addRow(box)
        reset = QtWidgets.QPushButton(tr("Back to the preset values"))
        reset.clicked.connect(lambda: self._load_feeds(getattr(self, "_preset_values", None) or self.rec.get("values") or {}))
        form.addRow(reset)
        note = QtWidgets.QLabel(tr("Values copied from the cutting preset when the operation was created. A value changed here is kept for this operation only and shown as overridden; choosing another tool or preset puts the preset values back. Engagements (step down, step over) are in the Tool block."))
        note.setWordWrap(True)
        note.setProperty("role", "muted")
        form.addRow(note)
        self._load_feeds(self.proj.effective_values(self.rec))
        return w

    def _load_feeds(self, values):
        for key, (spin, _src) in self.feed_widgets.items():
            spin.blockSignals(True)
            spin.setValue(float(values.get(key, spin.value())))
            spin.blockSignals(False)
        self._refresh_feed_sources()
        self._fill_values_grid()
        if hasattr(self, "key_strip"):
            self._on_change()

    def _fill_values_grid(self):
        grid = getattr(self, "values_grid", None)
        if grid is None:
            return
        while grid.count():
            item = grid.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        values = getattr(self, "_preset_values", None)
        if not values:
            return
        rows = (
            (tr("Spindle speed"), "%.0f rpm" % values["spindle_rpm"]),
            (tr("Surface speed"), "%.1f m/min" % values["surface_speed_m_min"]),
            (tr("Cutting feed"), "%.0f mm/min" % values["feed_mm_min"]),
            (tr("Feed per tooth"), "%.4f mm" % values["feed_per_tooth_mm"]),
            (tr("Plunge feed"), "%.0f mm/min" % values["plunge_feed_mm_min"]),
            (tr("Axial / radial engagement"), "%.2f / %.2f mm" % (values["axial_engagement_mm"], values["radial_engagement_mm"])),
        )
        for i, (k, v) in enumerate(rows):
            grid.addWidget(QtWidgets.QLabel(k), i, 0)
            grid.addWidget(QtWidgets.QLabel("<b>%s</b>" % v), i, 1)

    def _refresh_feed_sources(self):
        preset = getattr(self, "_preset_values", None) or self.rec.get("values") or {}
        name = getattr(self, "_preset_name", "") or ""
        for key, (spin, source) in self.feed_widgets.items():
            base = preset.get(key)
            if base is None:
                source.setText("")
            elif abs(spin.value() - float(base)) > 1e-9:
                source.setText(tr("Overridden for this operation (preset: {v})", v="%.0f" % float(base)))
                source.setProperty("role", "warning")
            else:
                source.setText(tr("From the preset: {name}", name=name))
                source.setProperty("role", "muted")
            source.style().unpolish(source)
            source.style().polish(source)

    def _feed_overrides(self):
        return {key: spin.value() for key, (spin, _src) in self.feed_widgets.items()}

    def _apply_tool(self):
        asm_id, preset_id = self.asm_combo.currentData(), self.preset_combo.currentData()
        if asm_id and preset_id and (asm_id, preset_id) != (self.rec.get("assembly_id"), self.rec.get("preset_id")):
            self.rec = self.proj.change_operation_tool(self.op, asm_id, preset_id)

    # -- bloc Limite d'usinage ------------------------------------------------------

    def _limit_block(self, names):
        has_base = "Base" in self.op.PropertiesList
        base = [(obj, list(subs)) for obj, subs in (self.op.Base or [])] if has_base else None
        bound_prop = next((n for n in names if n in opblocks.BOUND_PROPS), None)
        bound_value, choices = None, ()
        if bound_prop is not None:
            choices = self._kinds[bound_prop][1]
            bound_value = read_params(self.op, [bound_prop]).get(bound_prop)
        self.limit = opblocks.LimitChoice(self.proj.doc.Name, has_base, base, bound_prop, bound_value, choices)
        if not has_base:
            # opération générée par sa commande (angles vifs du V-carving...) : pas de géométrie à choisir ici
            self.limit.hint.setText(tr("This operation is generated by its command: it has no geometry to choose here."))
            self.limit.hint.setVisible(True)
            self.limit.body_layout.insertWidget(0, self.limit.hint)
            for b in self.limit.radios.values():
                b.setEnabled(False)
        if self.limit.bound_combo is not None:
            self.widgets[bound_prop] = ("enum", self.limit.bound_combo)
        self._add_block(self.limit)
        self.base_list = self.limit.base_list
        self._add_params(self.limit, [n for n in names if n not in opblocks.BOUND_PROPS])
        return self.limit

    def geometry_summary(self):
        """« 2 face(s) » / « whole part » / « whole stock »."""
        return self.limit.summary() if self.limit is not None else tr("whole part")

    # -- bloc Stratégie -------------------------------------------------------------

    def _strategy_block(self, names, info, meta):
        block = self._add_block(opblocks.Block("strategy", icon=opblocks.strategy_icon(self.kind)))
        label = QtWidgets.QLabel("<b>%s</b>" % tr(info["short"] if info else meta["label"]))
        label.setWordWrap(True)
        label.setToolTip(tr(meta["label"]))
        block.add_widget(label)
        if info:
            block.add_widget(opblocks.muted(tr("engine: {name}", name=info["engine"])))
        self._add_params(block, names)
        return block

    # -- bloc Descente en rampe -----------------------------------------------------

    def _ramp_block(self, names):
        self.dressup_boxes = {}
        with_dressup = self.kind in _DRESSUP_KINDS
        if not names and not with_dressup:
            return None
        block = self._add_block(opblocks.Block("ramp"))
        if names:
            self._add_params(block, names)
        if with_dressup:
            block.add_widget(self._dressup_box("ramp"))
        return block

    # -- bloc Dégagement Z et position initiale -------------------------------------

    def _clearance_block(self, names):
        block = self._add_block(opblocks.Block("clearance"))
        self._add_params(block, names)
        block.add_widget(opblocks.muted(self._start_text()))
        return block

    def _start_text(self):
        """Position initiale : point de départ de l'opération s'il est imposé, sinon au-dessus de la première coupe."""
        try:
            if getattr(self.op, "UseStartPoint", False):
                p = self.op.StartPoint
                return tr("Start position: X {x} Y {y} Z {z} mm", x="%.2f" % p.x, y="%.2f" % p.y, z="%.2f" % p.z)
        except Exception:
            pass
        fixtures = []
        try:
            fixtures = list(self.proj.job.Fixtures or [])
        except Exception:
            pass
        if fixtures:
            return tr("Start position: above the first cut, at the clearance height, in the work offset {fixture}.",
                      fixture=", ".join(fixtures))
        return tr("Start position: above the first cut, at the clearance height.")

    # -- bloc Nom -------------------------------------------------------------------

    def _name_block(self):
        block = self._add_block(opblocks.Block("name"))
        self.name = QtWidgets.QLineEdit(self.op.Label)
        block.add_row(tr("Name"), self.name)
        self.index = QtWidgets.QDoubleSpinBox(self)  # [N4] enfant de la page même sans axe A (voir addop.py)
        self.index.setRange(-361.0, 360.0)
        self.index.setDecimals(3)
        self.index.setSuffix(" °")
        self.index.setSpecialValueText(tr("(none: 3 axes)"))
        current = self.rec.get("index_deg")
        self.index.setValue(self.index.minimum() if current is None else float(current))
        self.index.setToolTip(tr("Indexed 4th axis: the part is turned to this A angle, then machined in 3 axes. Select the faces or edges on the part as it is shown."))
        if self.proj.machine.rotary.present or current is not None:
            block.add_row(tr("A index (deg)"), self.index)
        else:
            self.index.setVisible(False)
        return block

    # -- réglages avancés (section repliée) ------------------------------------------

    def _advanced_block(self, entry_names, other_names):
        body = QtWidgets.QWidget()
        self.advanced = Section(tr(opblocks.TITLES["advanced"]), body, expanded=False, icon=opblocks.ICONS["advanced"])
        self.advanced.key = "advanced"
        self.advanced.body_layout = QtWidgets.QVBoxLayout(body)
        self.advanced.body_layout.setContentsMargins(0, 2, 0, 2)
        self.advanced.body_layout.setSpacing(2)
        self.blocks["advanced"] = self.advanced
        self.sections_layout.addWidget(self.advanced)
        self.tabs.addTab(self._feeds_tab(), tr("Feeds and speeds"))
        if self.kind in _DRESSUP_KINDS or entry_names:
            self.tabs.addTab(self._dressup_tab(entry_names), tr("Entry, exit and tabs"))
        if other_names:
            self.tabs.addTab(self._params_tab(other_names), tr("Strategy settings"))
        from . import restlimit

        self.rest_limit = restlimit.add_tab(self)  # reprise de matière, limiter à une zone
        if self.rest_limit is not None and self.rest_limit.rest_box is not None and "strategy" in self.blocks:
            # « éviter les zones déjà usinées » : la reprise de matière se règle avec la stratégie
            box = self.rest_limit.rest_box
            box.setTitle(tr("Avoid the areas already machined (rest machining)"))
            self.blocks["strategy"].add_widget(box)
        return self.advanced

    # -- paramètres ----------------------------------------------------------------

    def _add_params(self, block, names):
        """Un réglage par ligne dans le formulaire du bloc ; chaque champ inscrit dans ``widgets``."""
        current = read_params(self.op, names)
        for n in names:
            label, _group, help_text = paramspec.spec(n)
            kind, choices = self._kinds.get(n) or param_kind(self.op, n)
            widget = self._make_widget(n, kind, choices, current.get(n))
            if widget is None:
                continue
            if help_text:
                widget.setToolTip(tr(help_text))
            lbl = QtWidgets.QLabel(tr(label))
            lbl.setToolTip(tr(help_text) if help_text else "")
            block.add_row(lbl, widget)
            self.widgets[n] = (kind, widget)

    def _param_block(self, key, names):
        if not names:
            return None
        block = self._add_block(opblocks.Block(key))
        self._add_params(block, names)
        return block

    def _params_tab(self, names):
        w = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(w)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.ExpandingFieldsGrow)
        form.setRowWrapPolicy(QtWidgets.QFormLayout.WrapLongRows)  # libellé au-dessus du champ quand c'est étroit

        class _Form(object):
            def add_row(self_, label, widget):
                form.addRow(label, widget)

        self._add_params(_Form(), names)
        return w

    def _make_widget(self, name, kind, choices, value):
        if name == "ThreadName" and self.kind == "threadmill":
            w = QtWidgets.QComboBox()
            w.setEditable(True)
            try:
                w.addItems(thread_names(getattr(self.op, "ThreadType", "MetricInternal6H")))
            except Exception:
                pass
            w.setCurrentText(value or "")
            return w
        if kind in ("length", "angle", "float"):
            w = QtWidgets.QDoubleSpinBox()
            w.setRange(-100000, 100000)
            w.setDecimals(_decimals(value, 3 if kind != "float" else 4))
            w.setSuffix(" mm" if kind == "length" else (" °" if kind == "angle" else ""))
            w.setValue(float(value or 0.0))
            return w
        if kind == "percent":
            w = QtWidgets.QSpinBox()
            w.setRange(0, 100)
            w.setSuffix(" %")
            w.setValue(int(value or 0))
            return w
        if kind == "int":
            w = QtWidgets.QSpinBox()
            w.setRange(-100000, 100000)
            w.setValue(int(value or 0))
            return w
        if kind == "bool":
            w = QtWidgets.QCheckBox()
            w.setChecked(bool(value))
            return w
        if kind == "enum":
            w = QtWidgets.QComboBox()
            for c in choices:
                w.addItem(tr(c), c)
            if value in choices:
                w.setCurrentIndex(list(choices).index(value))
            return w
        if kind == "string":
            return QtWidgets.QLineEdit(value or "")
        if kind == "vector":
            return _VectorWidget(value)
        return None

    # -- habillages ------------------------------------------------------------------

    def _dressup_box(self, key):
        """Boîte cochable d'un habillage (attaches, rampe, dogbones, arcs) ; None s'il n'a pas de sens ici."""
        from ..project import dressups as dressupmod

        if self.kind not in _DRESSUP_KINDS:
            return None
        if key == "tags" and self.kind != "profile":
            return None
        if key == "leads" and self.kind not in ("profile", "slot"):
            return None
        if key == "dogbone" and (self.kind not in ("profile", "pocket", "adaptive") or not dressupmod.dogbone_possible(self.op)):
            return None
        existing = {dressupmod.dressup_kind(d): d for d in self.proj.dressups(self.op)}
        meta = dressupmod.DRESSUPS[key]
        box = QtWidgets.QGroupBox(tr(meta["label"]))
        box.setCheckable(True)
        box.setChecked(key in existing)
        form = QtWidgets.QFormLayout(box)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.ExpandingFieldsGrow)
        form.setRowWrapPolicy(QtWidgets.QFormLayout.WrapLongRows)
        limits = QtWidgets.QLabel(tr(meta["limits"]))
        limits.setWordWrap(True)
        limits.setProperty("role", "muted")
        form.addRow(limits)
        widgets = {}
        values = dressupmod.dressup_params(existing[key]) if key in existing else {}
        if key == "tags":
            count = QtWidgets.QSpinBox()
            count.setRange(0, 50)
            count.setValue(int(values.get("Count", 4)))
            form.addRow(tr("Number of tags"), count)
            widgets["Count"] = ("int", count)
        for name, pkind in meta["params"]:
            widget = self._make_widget(name, pkind, _DRESSUP_CHOICES.get(name, ()), values.get(name))
            if widget is None:
                continue
            if pkind in ("length", "angle"):
                widget.setRange(0, 10000)
                widget.setSpecialValueText(tr("(automatic)"))
                widget.setValue(float(values.get(name) or 0.0))
            form.addRow(tr(_DRESSUP_LABELS.get(name, name)), widget)
            widgets[name] = (pkind, widget)
        self.dressup_boxes[key] = (box, widgets)
        return box

    def _dressup_tab(self, entry_names=()):
        """Section « Entrée, sortie et attaches » : paramètres d'entrée de la stratégie, attaches, dogbones, arcs
        (la rampe est dans son bloc)."""
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        if entry_names:
            lay.addWidget(self._params_tab(entry_names))
        if self.kind in _DRESSUP_KINDS:
            info = QtWidgets.QLabel(tr("Dressups transform the computed toolpath: holding tags keep the part attached to the stock on a profile cut, a ramp entry replaces vertical plunges. 0 = FreeCAD default value."))
            info.setWordWrap(True)
            theme.set_role(info, "muted")
            lay.addWidget(info)
        for key in ("tags", "dogbone", "leads"):
            box = self._dressup_box(key)
            if box is not None:
                lay.addWidget(box)
        return w

    def _apply_dressups(self):
        from ..project import dressups as dressupmod

        existing = {dressupmod.dressup_kind(d): d for d in self.proj.dressups(self.op)}
        for key, (box, widgets) in self.dressup_boxes.items():
            wanted = box.isChecked()
            vals = self._widget_values(widgets)
            count = vals.pop("Count", None)
            params = {k: v for k, v in vals.items()
                      if not (isinstance(v, float) and v == 0.0)}  # 0 = valeur par défaut FreeCAD
            if wanted and key not in existing:
                self.proj.add_dressup(self.op, key, params=params or None, count=count)
            elif wanted:
                obj = existing[key]
                dressupmod.set_dressup_params(obj, params)
                if key == "tags" and count is not None and (count != len(obj.Positions) or params):
                    compat26.generate_tags(obj.Proxy, obj, int(count))
            elif key in existing:
                self.proj.remove_dressup(self.op, key)

    # -- bandeau et résumé ------------------------------------------------------------

    def _refresh_key_values(self):
        """Diamètre, broche, avance, plongée, profondeur finale, passe axiale, hauteurs : toujours lisibles."""
        parts = []
        tool = self.asm_combo.tool() if hasattr(self, "asm_combo") else None
        if tool is not None and v_angle(tool):
            parts.append("V <b>%.3g</b>°" % v_angle(tool))
        elif tool is not None:
            parts.append("Ø <b>%.4g</b> mm" % tool.geometry.diameter)
        if hasattr(self, "feed_widgets"):
            f = {k: spin.value() for k, (spin, _s) in self.feed_widgets.items()}
            parts.append("S <b>%.0f</b>" % f.get("spindle_rpm", 0))
            parts.append("F <b>%.0f</b>" % f.get("feed_mm_min", 0))
            parts.append(tr("plunge") + " <b>%.0f</b>" % f.get("plunge_feed_mm_min", 0))
        for name, label in _KEY_PARAMS:
            if name in self.widgets:
                kind, w = self.widgets[name]
                parts.append("%s <b>%.3g</b> mm" % (tr(label), w.value()))
        self.key_strip.setText(" &nbsp;·&nbsp; ".join(parts))
        # résumé concret avant calcul
        summary = [self.geometry_summary()]
        if tool is not None and v_angle(tool):
            summary.append(tr("V-bit {a}°", a="%.3g" % v_angle(tool)))
        elif tool is not None:
            summary.append(tr("tool Ø {d} mm", d="%.4g" % tool.geometry.diameter))
        if "FinalDepth" in self.widgets:
            summary.append(tr("depth {z} mm", z="%.3g" % self.widgets["FinalDepth"][1].value()))
        if "StepDown" in self.widgets:
            summary.append(tr("step down {s} mm", s="%.3g" % self.widgets["StepDown"][1].value()))
        self.summary.setText(" — ".join(summary))

    # -- lecture / application -------------------------------------------------

    def params(self):
        return self._widget_values(self.widgets)

    @staticmethod
    def _widget_values(widgets):
        out = {}
        for n, (kind, w) in widgets.items():
            if isinstance(w, _VectorWidget):
                out[n] = w.value()
            elif isinstance(w, QtWidgets.QComboBox):
                data = w.currentData()
                out[n] = data if data is not None else w.currentText()
            elif isinstance(w, QtWidgets.QCheckBox):
                out[n] = w.isChecked()
            elif isinstance(w, (QtWidgets.QDoubleSpinBox, QtWidgets.QSpinBox)):
                out[n] = w.value()
            elif isinstance(w, QtWidgets.QLineEdit):
                out[n] = w.text()
        return out

    def _apply(self):
        with undo.transaction(self.proj.doc, tr("Edit the operation")):
            return self._apply_changes()

    def _apply_changes(self):
        try:
            label = self.name.text().strip()
            if label:
                self.op.Label = label
            base = self.limit.base() if self.limit is not None else None
            if base is not None:
                self.proj.set_operation_base(self.op, base)
            self._apply_tool()
            self.rec = self.proj.set_operation_feeds(self.op, self._feed_overrides())
            wanted = self.index.value() if self.index.value() > self.index.minimum() else None
            if wanted != self.rec.get("index_deg"):
                self.proj.set_operation_index(self.op, wanted)
                self.rec = self.proj.registry.get(self.op.Name, self.rec)
                if self.limit is not None and self.limit.has_base:
                    self.limit.set_base([(o, list(subs)) for o, subs in (self.op.Base or [])])
            ignored = self.proj.update_operation(self.op, self.params())
            self._apply_dressups()
            if self.rest_limit is not None:
                self.rest_limit.apply()
            from .commands import busy

            with busy(tr("Computing the toolpaths..."), stoppable=self.proj):
                self.proj.compute()
            from ..project import dressups as dressupmod
            from ..project.operations import toolpath_summary

            top = dressupmod.top_of(self.proj.job, self.op)
            summary = toolpath_summary(top)
            summary["valid"] = top.isValid()
        except Exception as exc:
            self.status.setText("<span style='color:%s'>%s</span>" % (theme.status_color("error"), tr("Operation failed: {error}", error=tr_msg(exc))))
            return False
        text = []
        if summary:
            if not summary["valid"] or summary["commands"] == 0:
                # [C2] sans le résumé : « 510 commandes » à côté de « aucun parcours valide » se contredisait
                text.append(tr("No valid toolpath: check the geometry and the depths."))
            else:
                text.append(tr("{n} commands, {length:.0f} mm, Z {zmin:.2f} to {zmax:.2f}",
                               n=summary["commands"], length=summary["length_mm"],
                               zmin=summary["zmin"] or 0.0, zmax=summary["zmax"] or 0.0))
        if ignored:
            text.append(tr("Ignored parameters: {p}", p=", ".join(ignored)))
        self.status.setText("<br>".join(text))
        self.setWindowTitle(tr("Operation: {name}", name=self.op.Label))
        panels.refresh_project_panel()
        return True

    def _current_state(self):
        """Valeurs affichées (nom, outil, limite, paramètres, habillages) pour détecter une modification non appliquée."""
        dressups = {}
        for key, (box, widgets) in getattr(self, "dressup_boxes", {}).items():
            dressups[key] = (box.isChecked(), tuple(sorted(self._widget_values(widgets).items())))
        return (self.name.text(), self.index.value(), self.asm_combo.currentData(), self.preset_combo.currentData(),
                tuple(sorted(self._feed_overrides().items())) if hasattr(self, "feed_widgets") else (),
                self.limit.state() if self.limit is not None else None,
                tuple(sorted((k, repr(v)) for k, v in self.params().items())), tuple(sorted(dressups.items())),
                self.rest_limit.state() if getattr(self, "rest_limit", None) is not None else None)

    def has_unsaved_changes(self):
        return self._current_state() != self._snapshot

    def apply(self):
        ok = self._apply()
        if ok:
            self._snapshot = self._current_state()
            self.revert_button.setEnabled(False)
        return ok

    def apply_and_close(self):
        """Bouton « Calculer » : la page se ferme quand le parcours est calculé ; elle reste ouverte sur l'erreur
        ou sur « aucun parcours valide » pour qu'on corrige."""
        if not self.apply():
            return False
        from ..project import dressups as dressupmod
        from ..project.operations import toolpath_summary

        top = dressupmod.top_of(self.proj.job, self.op)
        if top.isValid() and toolpath_summary(top)["commands"]:
            self.done(1)
        return True

    def revert(self):
        """Annule les modifications non appliquées : la page est reconstruite depuis l'opération."""
        if not self.has_unsaved_changes():
            return
        cb, self.on_close = self.on_close, None
        self._keep_selection = True
        self.done(0)
        open_editor(self.proj, self.op, on_close=cb)

    def accept(self):
        if not self.has_unsaved_changes() or self.apply():  # rien à appliquer : pas d'étape d'annulation vide
            self.done(1)

    def reject(self):
        # Échap / fermeture : ne pas perdre en silence des modifications non appliquées
        if self.has_unsaved_changes():
            answer = QtWidgets.QMessageBox.question(
                self, "Fraiz", tr("Discard the changes that were not applied?"),
                QtWidgets.QMessageBox.Discard | QtWidgets.QMessageBox.Cancel, QtWidgets.QMessageBox.Cancel)
            if answer != QtWidgets.QMessageBox.Discard:
                return
        self.done(0)

    def close_requested(self):
        """Bouton « Fermer » : applique d'abord s'il reste des modifications (question explicite)."""
        if self.has_unsaved_changes():
            box = QtWidgets.QMessageBox(self.window())
            box.setWindowTitle("Fraiz")
            box.setText(tr("Changes not applied yet."))
            box.setInformativeText(tr("Apply them, discard them, or stay on this panel?"))
            apply_b = box.addButton(tr("Apply"), QtWidgets.QMessageBox.AcceptRole)
            discard = box.addButton(tr("Discard"), QtWidgets.QMessageBox.DestructiveRole)
            stay = box.addButton(tr("Stay"), QtWidgets.QMessageBox.RejectRole)
            box.setDefaultButton(stay)
            from .inspector import _ask

            answer = _ask(box)
            if answer is stay:
                return
            if answer is apply_b:
                self.accept()
                return
            if answer is discard:
                self.done(0)
                return
        self.accept()

    def done(self, code):
        if self.is_done():
            return
        super(OperationEditor, self).done(code)
        if not getattr(self, "_keep_selection", False):
            clear_3d_selection()  # C031/C034 : les faces prises pour cette opération ne doivent pas passer à la suivante
        cb, self.on_close = self.on_close, None
        if cb:
            cb(bool(code))


def clear_3d_selection():
    """Vide la sélection 3D (sans erreur si la vue n'existe pas)."""
    try:
        FreeCADGui.Selection.clearSelection()
    except Exception:
        pass


def extra_label(kind):
    """Libellé (anglais, traduit par ``tr``) d'une opération CAM2027 hors des stratégies : sinon l'identifiant
    interne (``vcarve_corners``...) s'affichait."""
    from ..project import inlay, probe, rotary, wrap
    from ..project.bitmap import KIND_LABELS

    labels = dict(KIND_LABELS, **{inlay.CORNERS_KIND: inlay.CORNERS_LABEL, wrap.KIND: wrap.LABEL,
                                  probe.KIND: "Probe the origin"})
    labels.update(rotary.KINDS, **rotary.KINDS4)
    return labels.get(kind, kind)


_open_editors = []
_observer = None


class _DocumentObserver(object):
    """Ferme les éditeurs d'un document qui se ferme, et celui d'une opération qui disparaît (Ctrl+Z juste après
    l'ajout, suppression) : OK sur l'opération retirée donnait « Access violation »."""

    def slotDeletedObject(self, obj):
        try:
            key = (obj.Document.Name, obj.Name)
        except Exception:
            return
        for ed in list(_open_editors):
            if getattr(ed, "op_key", None) == key:
                QtCore.QTimer.singleShot(0, lambda ed=ed: _close_orphan(ed))

    def slotUndoDocument(self, doc):
        # l'annulation retire l'objet sans signaler sa suppression ; sinon l'éditeur relit l'opération
        for ed in list(_open_editors):
            if getattr(ed, "op_key", (None,))[0] == doc.Name:
                QtCore.QTimer.singleShot(0, lambda ed=ed: _close_orphan(ed) or _reload_after_undo(ed))

    def slotRedoDocument(self, doc):
        self.slotUndoDocument(doc)

    def slotDeletedDocument(self, doc):
        for ed in list(_open_editors):
            try:
                same = ed.proj.doc.Name == doc.Name
            except Exception:
                same = True  # objets déjà détruits
            if same:
                ed.on_close = None
                _open_editors.remove(ed)
                try:
                    ed.done(0)
                except RuntimeError:
                    pass


def _close_orphan(ed):
    """Éditeur dont l'opération a été retirée du document : fermé sans rien appliquer ni rappeler ``on_close``
    (l'ajout est déjà annulé). Rien si l'opération est revenue entre-temps (Ctrl+Y)."""
    if ed not in _open_editors:
        return
    doc = FreeCAD.getDocument(ed.op_key[0]) if ed.op_key[0] in FreeCAD.listDocuments() else None
    if doc is not None and doc.getObject(ed.op_key[1]) is not None:
        return
    ed.on_close = None
    _open_editors.remove(ed)
    try:
        ed.done(0)
    except RuntimeError:
        pass


def _reload_after_undo(ed):
    """Ctrl+Z / Ctrl+Y avec l'éditeur ouvert sur une opération toujours là : sans saisie en attente, la page est
    reconstruite depuis l'opération (T2 : elle gardait la valeur annulée, que le prochain Appliquer remettait en
    silence). Une saisie en attente est laissée telle quelle."""
    if ed not in _open_editors or ed.is_done():
        return
    try:
        if ed.has_unsaved_changes():
            return
        op = FreeCAD.getDocument(ed.op_key[0]).getObject(ed.op_key[1])
    except Exception:  # document fermé, page déjà détruite
        return
    if op is None:
        return
    focus = QtWidgets.QApplication.focusWidget()
    keep = focus is not None and not ed.isAncestorOf(focus) and focus is not ed
    cb, ed.on_close = ed.on_close, None
    ed._keep_selection = True
    ed.done(0)
    open_editor(ed.proj, op, on_close=cb)
    if keep:
        # le focus reste où il était (vue 3D, liste) : sinon Ctrl+Y suivant partait dans le champ Nom ; après le
        # placement du focus de la nouvelle page (même file d'attente)
        def restore():
            try:
                focus.setFocus(QtCore.Qt.OtherFocusReason)
            except RuntimeError:
                pass
        QtCore.QTimer.singleShot(0, restore)


def _tool_field_of(op_key):
    """Bloc Outil de l'éditeur ouvert sur l'opération ``op_key`` (page reconstruite après Ctrl+Z), sinon None."""
    for ed in reversed(_open_editors):
        if ed.op_key == op_key and not ed.is_done():
            return ed.asm_combo
    return None


def open_editor(proj, op, on_close=None, title=None):
    """Ouvre l'éditeur de l'opération ``op`` dans le panneau contextuel et le retourne."""
    global _observer
    if _observer is None:
        _observer = _DocumentObserver()
        FreeCAD.addDocumentObserver(_observer)
    editor = OperationEditor(proj, op, on_close=on_close, title=title)
    _open_editors.append(editor)
    editor.finished.connect(lambda _r: _open_editors.remove(editor) if editor in _open_editors else None)
    from . import shell

    shown = shell.inspector().show_page(editor)
    if shown is None:
        return editor  # la page précédente a gardé la place ; l'éditeur est déjà terminé
    shell.show_space("machine")
    return editor
