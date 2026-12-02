# SPDX-License-Identifier: LGPL-2.1-or-later
"""Bloc Outil d'une opération, comme Aspire : pictogramme et nom de l'outil, « Choisir… » et « Modifier… ».

« Choisir… » ouvre la bibliothèque d'outils dans sa fenêtre libre non modale (``panels.show_tool_library``) :
arbre des outils par type, recherche, fiche et dessin de l'outil, préréglages ; « Choisir » y applique l'outil
et le préréglage (``ToolField.choose``). Les assemblages (outil + porte-outil + sortie) ne sont pas montrés :
chaque outil a le sien, créé automatiquement (``ToolLibrary.ensure_usable``) ; c'est lui que l'opération
enregistre (contrôle des collisions, numéro d'outil). Un outil choisi qui n'est pas encore dans l'instantané
du projet y est ajouté (``Project.merge_library``).
"""

import json

from .qt import QtCore, QtWidgets
from ..i18n import tr
from . import state, theme


def tool_label(tool, number=None):
    """« #1 - Ø6 mm (6 mm flat end mill 2F) » : numéro, diamètre, nom (comme la liste de Fusion)."""
    head = ("#%d - " % number) if number else ""
    return "%sØ%.4g mm (%s)" % (head, tool.geometry.diameter, tr(tool.name))


def _all_tools(proj):
    """Outils de la bibliothèque de l'utilisateur, puis ceux qui ne sont que dans l'instantané du projet
    (projet venu d'un autre poste) : ``[(outil, bibliothèque d'où il vient)]``."""
    user = state.library()
    out = [(t, user) for t in user.tools.values()]
    seen = set(user.tools)
    snap = proj.library
    out += [(t, snap) for t in snap.tools.values() if t.id not in seen]
    return out


def tool_key(tool):
    """Même outil sous un autre identifiant : même nom, type et cotes (``ToolLibrary.merge_new_from``)."""
    return (tool.name, tool.tool_type, json.dumps(tool.geometry.to_dict(), sort_keys=True))


def snapshot_tool_id(snap, tool):
    """Identifiant de ``tool`` (outil de la bibliothèque de l'utilisateur) dans l'instantané ``snap`` : le sien,
    ou celui du même outil enregistré sous un autre identifiant (même nom, type et cotes : l'instantané ne
    reprend pas un tel doublon, ``ToolLibrary.merge_new_from``) ; None s'il n'y est pas."""
    if tool is None:
        return None
    if tool.id in snap.tools:
        return tool.id
    key = tool_key(tool)
    for t in snap.tools.values():
        if tool_key(t) == key:
            return t.id
    return None


def snapshot_preset_id(tool, preset_id, name=None):
    """Préréglage de ``tool`` (outil de l'instantané) qui correspond au préréglage ``preset_id`` choisi dans la
    bibliothèque : le même identifiant, sinon le même nom, sinon le premier ; None si l'outil n'en a pas."""
    for p in tool.presets:
        if p.id == preset_id:
            return p.id
    for p in tool.presets:
        if name and p.name == name:
            return p.id
    return tool.presets[0].id if tool.presets else None


def _edited_copy(proj, user, tool, op_name=None):
    """Outil de la bibliothèque modifié (cotes, type ou nom) depuis sa copie dans l'instantané du projet : sa
    version actuelle y est ajoutée sous un nouvel identifiant, avec son assemblage, ou retrouvée si elle y est
    déjà. L'ancienne copie reste pour les opérations calculées avec elle : si une autre opération que ``op_name``
    l'utilise encore, la nouvelle version prend le premier numéro libre (sinon le G-code demanderait le même T
    pour deux fraises différentes) ; sinon elle garde le numéro. Retourne son identifiant."""
    from ..tools.model import ToolAssembly, ToolDefinition

    snap = proj.library
    key = tool_key(tool)
    same = next((t.id for t in snap.tools.values() if tool_key(t) == key), None)
    if same is not None:
        return same
    data = tool.to_dict()
    data.pop("id", None)
    copy = snap.add_tool(ToolDefinition.from_dict(data))
    names = set(op_name) if isinstance(op_name, (list, tuple, set)) else {op_name}  # [C151] plusieurs opérations
    in_use = any(rec.get("tool_id") == tool.id and name not in names for name, rec in proj.registry.items())
    for asm in user.assemblies_for_tool(tool.id):
        data = asm.to_dict()
        data.pop("id", None)
        data["tool_id"] = copy.id
        if in_use:  # [C135] sécurité machine : un numéro par fraise
            free = max([a.output.tool_number for a in snap.assemblies.values()] + [0]) + 1
            data["output"]["tool_number"] = free
            data["name"] = "T%d %s" % (free, tool.name)
        try:
            snap.add_assembly(ToolAssembly.from_dict(data))
        except ValueError:  # sortie trop courte pour les nouvelles cotes : assemblage par défaut (assembly_for)
            pass
    proj.update_library_snapshot(snap)
    return copy.id


def assembly_for(proj, tool_id, op_name=None):
    """Assemblage de l'outil dans l'instantané du projet (l'outil y est ajouté s'il le faut) ; None si
    l'outil est introuvable. ``op_name`` : opération modifiée (registre), dont l'outil va changer."""
    user = state.library()
    if tool_id in user.tools:
        if user.ensure_usable(tool_id, tr("New preset")):
            try:
                user.save()
            except (ValueError, OSError):
                pass
        proj.merge_library(user)
    lib = proj.library
    mine = user.tools.get(tool_id)
    if mine is not None and tool_id in lib.tools and tool_key(lib.tools[tool_id]) != tool_key(mine):
        tool_id = _edited_copy(proj, user, mine, op_name)  # modifié depuis sa copie dans le projet [C135]
        lib = proj.library
    else:
        tool_id = snapshot_tool_id(lib, mine) or tool_id
    asms = sorted(lib.assemblies_for_tool(tool_id), key=lambda a: a.output.tool_number)
    if not asms and tool_id in lib.tools:
        lib.ensure_usable(tool_id, tr("New preset"))
        proj.update_library_snapshot(lib)
        lib = proj.library
        asms = sorted(lib.assemblies_for_tool(tool_id), key=lambda a: a.output.tool_number)
    return asms[0].id if asms else None


def operations_using(proj, old):
    """[C151] Opérations du projet calculées avec l'outil ``old`` (version de la bibliothèque d'avant une
    modification) : même identifiant dans l'instantané, ou même nom, type et cotes. ``[(nom, libellé)]``."""
    lib = proj.library
    key = tool_key(old)
    out = []
    for name, rec in proj.registry.items():
        snap = lib.tools.get(rec.get("tool_id"))
        if snap is not None and (snap.id == old.id or tool_key(snap) == key):
            op = proj.doc.getObject(name)
            out.append((name, op.Label if op is not None else name))
    return out


def retool_operations(proj, tool_id, names):
    """[C151] Les opérations ``names`` passent à la version actuelle de l'outil ``tool_id`` de la bibliothèque
    (même préréglage, mêmes surcharges d'avance), sans recalcul. Toutes ensemble : elles gardent le numéro si
    aucune autre opération n'utilise l'ancienne version. Retourne le nombre d'opérations changées."""
    asm_id = assembly_for(proj, tool_id, tuple(names))
    if asm_id is None:
        return 0
    lib = proj.library
    tool = lib.tool(lib.assembly(asm_id).tool_id)
    done = 0
    for name in names:
        op = proj.doc.getObject(name)
        rec = proj.registry.get(name)
        if op is None or rec is None or rec.get("assembly_id") == asm_id:
            continue
        old = proj.library.tools.get(rec.get("tool_id"))
        old_name = next((p.name for p in old.presets if p.id == rec.get("preset_id")), None) if old else None
        overrides = rec.get("overrides")
        proj.change_operation_tool(op, asm_id, snapshot_preset_id(tool, rec.get("preset_id"), old_name))
        if overrides:
            proj.set_operation_feeds(op, overrides)
        done += 1
    return done


class ToolField(QtWidgets.QWidget):
    """Bloc « Outil » d'une opération, comme Aspire : pictogramme et nom de l'outil, « Choisir… » (bibliothèque
    en fenêtre libre) et « Modifier… », puis la liste des autres outils déjà utilisés dans ce document.
    ``currentData()`` : assemblage choisi (dans l'instantané du projet).

    ``on_chosen(preset_id)`` (facultatif, posé par la page) reçoit le préréglage choisi dans la bibliothèque
    après le changement d'outil et retourne ``(réussi, texte)`` : l'éditeur y applique et recalcule."""

    changed = QtCore.Signal()

    def __init__(self, proj, kind=None, parent=None, accept=None, others=True):
        super(ToolField, self).__init__(parent)
        self.proj = proj
        self.kind = kind
        self.others = others  # liste des autres outils du document (fenêtre 4 axes : le résumé suffit)
        self.accept = accept  # filtre propre au dialogue (fraise plate, V-bit...) ; sinon la stratégie
        self.reject_reason = None  # (outil) -> texte : pourquoi ``accept`` le refuse (None : raison générale)
        self._asm_id = None
        self.user_chose = False  # outil choisi par l'utilisateur : gardé quand la stratégie change
        self.on_chosen = None
        self.preset_id = None  # préréglage affiché par la page (``current_preset_id``)
        self.preset_usages = ()  # usages de préréglage qui conviennent à la stratégie, le meilleur d'abord
        self.target = ""  # ce que sert le champ (nom de l'opération), montré par la bibliothèque
        self.reopen = None  # champ qui le remplace quand la page est reconstruite (la bibliothèque le suit)
        self.op_name = None  # opération modifiée (clé du registre) : son ancien outil ne compte pas comme utilisé
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        head = QtWidgets.QHBoxLayout()
        self.icon = QtWidgets.QLabel()
        head.addWidget(self.icon)
        self.name_label = QtWidgets.QLabel()
        self.name_label.setWordWrap(True)
        self.name_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        head.addWidget(self.name_label, 1)
        lay.addLayout(head)
        row = QtWidgets.QHBoxLayout()
        self.select_button = QtWidgets.QPushButton(tr("Choose..."))
        self.select_button.setToolTip(tr("Open the tool library to choose the tool and its cutting preset"))
        self.select_button.clicked.connect(self.select)
        row.addWidget(self.select_button)
        self.edit_button = QtWidgets.QPushButton(tr("Modify..."))
        self.edit_button.setToolTip(tr("Open this tool in the tool library"))
        self.edit_button.clicked.connect(self.edit)
        row.addWidget(self.edit_button)
        row.addStretch(1)
        lay.addLayout(row)
        self.combo = QtWidgets.QComboBox()
        # un nom d'outil long ne doit pas élargir le panneau (contenu coupé à droite)
        self.combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setMinimumContentsLength(10)
        self.combo.setToolTip(tr("Tools already used in this document"))
        self.combo.activated.connect(self._on_combo)
        lay.addWidget(self.combo)

    # -- valeur ------------------------------------------------------------------------------------

    def currentData(self):
        return self._asm_id

    def tool(self):
        if not self._asm_id:
            return None
        lib = self.proj.library
        return lib.tool(lib.assembly(self._asm_id).tool_id)

    def type_icon(self):
        """Pictogramme du type de l'outil choisi (fraise plate, boule, V…), celui de la bibliothèque sans outil."""
        from .panels import TOOL_TYPE_ICONS

        tool = self.tool()
        return TOOL_TYPE_ICONS.get(tool.tool_type, "endmill-flat") if tool is not None else "cmd-tool-library"

    def current_preset_id(self):
        return self.preset_id

    def preferred_preset_id(self, tool):
        """Préréglage proposé pour ``tool`` : celui de la page s'il est à lui, sinon le premier dont l'usage convient
        à la stratégie (``preset_usages``, dans l'ordre : une ébauche prend un préréglage d'ébauche, jamais en
        silence un de finition placé avant), sinon le premier ; None si l'outil n'en a pas."""
        ids = [p.id for p in tool.presets]
        if self.preset_id in ids:
            return self.preset_id
        for usage in self.preset_usages:
            for p in tool.presets:
                if p.usage == usage:
                    return p.id
        return ids[0] if ids else None

    def target_text(self):
        return self.target or tr("this operation")

    def _used(self):
        """Assemblages des opérations du projet (dans l'ordre des numéros d'outil), sans doublon."""
        lib = self.proj.library
        ids = []
        for rec in (self.proj.registry if self.proj.has_job else {}).values():
            aid = rec.get("assembly_id")
            if aid and aid in lib.assemblies and aid not in ids:
                ids.append(aid)
        return sorted(ids, key=lambda aid: lib.assembly(aid).output.tool_number)

    def _fill(self):
        lib = self.proj.library
        ids = self._used()
        if self._asm_id and self._asm_id not in ids:
            ids.insert(0, self._asm_id)
        self.combo.blockSignals(True)
        self.combo.clear()
        for aid in ids:
            a = lib.assembly(aid)
            self.combo.addItem(tool_label(lib.tool(a.tool_id), a.output.tool_number), aid)
        idx = self.combo.findData(self._asm_id)
        self.combo.setCurrentIndex(idx)
        self.combo.blockSignals(False)
        self.combo.setVisible(self.others and len(ids) > 1)  # un autre outil du document à proposer ; sinon le nom suffit

    def set_assembly(self, asm_id):
        from .panels import TOOL_TYPE_ICONS

        self._asm_id = asm_id
        self._fill()
        tool = self.tool()
        self.edit_button.setEnabled(tool is not None)
        if tool is not None:
            number = self.proj.library.assembly(asm_id).output.tool_number
            self.name_label.setText("<b>%s</b><br>%s" % (tool_label(tool, number), tr(tool.type_label())))
            size = self.fontMetrics().height() * 2
            self.icon.setPixmap(theme.icon(TOOL_TYPE_ICONS.get(tool.tool_type, "endmill-flat")).pixmap(size, size))
        else:
            self.name_label.setText(tr("(no tool chosen)"))
            self.icon.clear()
        self.combo.setToolTip("%s - %s" % (tr(tool.name), tr(tool.type_label())) if tool is not None
                              else tr("Tools already used in this document"))
        self.changed.emit()

    def _on_combo(self, index):
        aid = self.combo.itemData(index)
        if aid and aid != self._asm_id:
            self.user_chose = True
            self.set_assembly(aid)

    def fits(self, tool):
        from ..project.operations import tool_fits

        if self.accept is not None:
            return bool(self.accept(tool))
        return tool_fits(self.kind, tool) if self.kind else True

    def set_kind(self, kind, pick_default=True):
        """Stratégie changée : garde l'outil choisi par l'utilisateur s'il convient ; sinon le type le plus
        adapté à la stratégie, de préférence un outil déjà utilisé dans le document."""
        from ..project.operations import tool_rank

        self.kind = kind
        tool = self.tool()
        if tool is not None and ((self.user_chose and self.fits(tool)) or not pick_default):
            return
        lib = self.proj.library
        used = set(self._used())
        fitting = [a for a in lib.assemblies.values() if self.fits(lib.tool(a.tool_id))]
        # le type le plus adapté d'abord (fraise à surfacer pour un surfaçage), puis un outil déjà utilisé
        fitting.sort(key=lambda a: (tool_rank(kind, lib.tool(a.tool_id)) if kind else 0, a.id not in used,
                                    a.output.tool_number))
        self.set_assembly(fitting[0].id if fitting else None)

    # -- boutons -----------------------------------------------------------------------------------

    def select(self):
        """« Choisir… » : la bibliothèque en fenêtre libre, sur l'outil actuel ; rend la main tout de suite."""
        from . import panels

        win = panels.show_tool_library(self)
        current = self.tool()
        if current is not None:
            win.focus_tool(current.id)
        return win

    def edit(self):
        """« Modifier… » : la même fenêtre, sur la fiche de l'outil actuel (filtre de la stratégie retiré)."""
        tool = self.tool()
        if tool is None:
            return None
        from . import panels

        return panels.show_tool_library(self, tool.id)

    def choose(self, tool_id, preset_id=None, preset_name=None):
        """Outil ``tool_id`` (et son préréglage ``preset_id``) choisi dans la bibliothèque : l'outil est ajouté
        à l'instantané du projet s'il le faut, puis ``on_chosen`` applique. Retourne ``(réussi, texte)``."""
        asm_id = assembly_for(self.proj, tool_id, self.op_name)
        if asm_id is None:
            return False, tr("This tool could not be added to the project.")
        self.user_chose = True
        self.set_assembly(asm_id)
        tool = self.tool()
        self.preset_id = snapshot_preset_id(tool, preset_id, preset_name)
        if self.on_chosen is not None:
            return self.on_chosen(self.preset_id)
        return True, tr("{tool} chosen for {target}.", tool=tr(tool.name), target=self.target_text())
