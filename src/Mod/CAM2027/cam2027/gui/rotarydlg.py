# SPDX-License-Identifier: LGPL-2.1-or-later
"""Dialogue « Usinage rotatif (4e axe continu) » : contour, poche enroulés, finition 3D rotative, ébauche et
finition 4 axes (X Y Z A)."""

import math

from ..i18n import tr, tr_msg
from .labels import cautious_preset_note, preset_label
from ..project import progress
from ..project import rotary
from ..project import wrap as wrapmod
from . import theme
from .qt import QtWidgets
from .wrapdlg import drawing_candidates

#: stratégie -> genre d'outil proposé par défaut (stratégie CAM2027 la plus proche)
TOOL_KIND = {"wrap_contour": "pocket", "wrap_pocket": "pocket", "rotary3d": "surface3d",
             "rotary4_rough": "rough3d", "rotary4_finish": "surface3d", "rotary4_rest": "surface3d"}
#: stratégie -> usages de préréglage qui lui conviennent, le meilleur d'abord (C051 : une ébauche 4 axes ne prend
#: jamais en silence un préréglage de finition)
PRESET_USAGES = {"rotary4_rough": ("roughing", "adaptive", "general", "slotting"),
                 "rotary4_finish": ("finishing", "general"), "rotary4_rest": ("finishing", "general")}
#: stratégies sur la pièce 3D (pas de dessin déroulé)
SURFACE_KINDS = ("rotary3d",) + tuple(rotary.KINDS4)
#: 4 axes : pourquoi la bibliothèque refuse un outil
TOOL_REASON4 = {"rotary4_rough": "4-axis roughing needs a milling cutter (flat, ball, bull nose, V, engraving or tapered)",
                "rotary4_finish": "4-axis finishing needs a milling cutter (flat, ball, bull nose, V, engraving or tapered)",
                "rotary4_rest": "4-axis rest machining needs a ball, V or tapered ball end mill"}
#: contour et poche enroulés : une fraise conique est décalée de son rayon réel à la profondeur finale
WRAP_TOOL_NOTE = ("Wrapped contour and pocket: a V-bit, engraving or tapered cutter is offset by its real radius at "
                  "the final depth (sloped walls, V grooves left on a pocket floor).")
#: contour et poche enroulés : pourquoi la bibliothèque refuse un outil (foret, fraise à fileter...)
WRAP_TOOL_REASON = "wrapped contour and pocket need a milling cutter (flat, ball, bull nose, V, engraving or tapered)"
#: tolérance du maillage allégé pour le calcul (``meshlod``)
MESH_TOL_TIP = ("An imported mesh is lightened for the computation, never further than this distance from its surface "
                "(checked on every triangle). 0 = whole mesh (slower). The material check uses the whole mesh.")


class RotaryDialog(QtWidgets.QDialog):
    """Création (``op`` None) ou modification d'une opération rotative continue."""

    def __init__(self, proj, parent=None, selected=(), op=None, kind=None):
        super(RotaryDialog, self).__init__(parent)
        theme.apply(self)
        self.proj = proj
        self.op = op
        rec = proj.registry.get(op.Name) if op is not None else None
        form = QtWidgets.QFormLayout(self)
        self.kind = QtWidgets.QComboBox()
        for key, label in list(rotary.KINDS.items()) + list(rotary.KINDS4.items()):
            self.kind.addItem(tr(label), key)
        kind = rec["kind"] if rec else (kind or "wrap_pocket")
        self.kind.setCurrentIndex(max(0, self.kind.findData(kind)))
        form.addRow(tr("Strategy"), self.kind)
        self.setWindowTitle(tr(dict(rotary.KINDS, **rotary.KINDS4)[self.current_kind()]))  # le titre suit la stratégie
        self.name = QtWidgets.QLineEdit(op.Label if op is not None else "")
        form.addRow(tr("Name"), self.name)
        self.drawing = QtWidgets.QComboBox()
        for obj in drawing_candidates(proj, selected):
            self.drawing.addItem(obj.Label, obj.Name)
        if rec and rec.get("wrap_base"):
            self.drawing.setCurrentIndex(max(0, self.drawing.findData(rec["wrap_base"][0][0])))
        self._drawing0 = self.drawing.currentData()  # modification : dessin remplacé seulement si choisi
        form.addRow(tr("Unrolled drawing"), self.drawing)
        from .toolpicker import ToolField

        self.asm = ToolField(proj, TOOL_KIND[kind], accept=self._tool_fits, others=False)
        self.asm.reject_reason = self._tool_reason
        self.asm.preset_usages = PRESET_USAGES.get(kind, ())
        self.asm.on_chosen = self._tool_chosen
        self.asm.op_name = op.Name if op is not None else None  # [C135]
        self.preset = QtWidgets.QComboBox()
        self.preset_note = QtWidgets.QLabel()
        self.preset_note.setWordWrap(True)
        theme.set_role(self.preset_note, "warning")
        self.preset_note.setVisible(False)
        self._preset_user = bool(rec)  # préréglage choisi par l'utilisateur (gardé quand la stratégie change)
        self.asm.changed.connect(self._fill_presets)
        if rec:
            self.asm.set_assembly(rec["assembly_id"])
        else:
            self.asm.set_kind(TOOL_KIND[kind])
        self._fill_presets()
        if rec:
            self.preset.setCurrentIndex(max(0, self.preset.findData(rec["preset_id"])))
            self._preset_changed()
            # outil, préréglage et dessin : modifiables, « OK » recalcule ; la stratégie non (autres réglages)
            self.kind.setEnabled(False)
            self.kind.setToolTip(tr("The strategy of an existing operation cannot be changed: its settings and checks are those of this strategy. Create a new operation for another one."))  # noqa: E501
        form.addRow(tr("Tool"), self.asm)
        self.tool_note = QtWidgets.QLabel(tr(WRAP_TOOL_NOTE))
        self.tool_note.setWordWrap(True)
        theme.set_role(self.tool_note, "muted")
        form.addRow(self.tool_note)
        form.addRow(tr("Cutting preset"), self.preset)
        form.addRow(self.preset_note)
        self.preset.currentIndexChanged.connect(lambda _i: self._preset_changed())
        self.preset.activated.connect(self._preset_picked)
        p = dict(rotary.defaults(kind), **(rec["params"] if rec else {}))
        self.depth = self._spin(0.01, 100.0, -p.get("depth", -1.0))
        self.step_down = self._spin(0.0, 50.0, p.get("step_down", 0.5))
        self.side = QtWidgets.QComboBox()
        for key, label in (("outside", "Outside"), ("inside", "Inside"), ("on", "On the line")):
            self.side.addItem(tr(label), key)
        self.side.setCurrentIndex(max(0, self.side.findData(p.get("side", "outside"))))
        self.stepover = self._spin(0.01, 100.0, p.get("stepover", 0.4) * (100.0 if kind == "wrap_pocket" else 1.0))
        self.stepover.setDecimals(6)
        self.stepover.setMinimum(0.000001)
        self.stepover.setValue(p.get("stepover", 0.4) * (100.0 if kind == "wrap_pocket" else 1.0))
        self.scallop = self._spin(0.0001, 10.0, p.get("scallop_height", 0.01))
        self.scallop.setDecimals(4)
        self.scallop.setValue(p.get("scallop_height", 0.01))
        self.manual_stepover = QtWidgets.QCheckBox(tr("Manual stepover"))
        mode = rec["params"].get("stepover_mode", "manual") if rec else p.get("stepover_mode", "scallop")
        self.manual_stepover.setChecked(mode == "manual")
        self._manual_step = self.stepover.value()
        self._step_is_manual = True
        self.scallop_note = QtWidgets.QLabel()
        self.scallop_note.setWordWrap(True)
        theme.set_role(self.scallop_note, "muted")
        self.sample = self._spin(0.01, 5.0, p.get("sample", 0.25))
        self.leave = self._spin(0.0, 10.0, p.get("leave", 0.0))
        self.safe = self._spin(0.5, 200.0, p.get("safe_margin", 5.0))
        # maillage importé allégé pour le calcul, à cet écart près de sa surface (0 : maillage entier)
        self.mesh_tol = self._spin(0.0, 1.0, p.get("mesh_tol", rotary.meshlod.DEFAULT_TOL))
        self.mesh_tol.setToolTip(tr(MESH_TOL_TIP))
        self.spiral = QtWidgets.QComboBox()
        self.spiral.addItem(tr("Lines along the axis"), False)
        self.spiral.addItem(tr("Spiral (A turns continuously)"), True)
        self.spiral.setCurrentIndex(1 if p.get("spiral") else 0)
        # [C4] parois radiales (Y avec A) : cochée par défaut pour une nouvelle opération, fraise plate seulement
        self.radial = QtWidgets.QCheckBox(tr("Radial walls (Y moves with A, flat end mill)"))
        self.radial.setToolTip(tr("The side of the tool stays parallel to the radial plane of each wall: X, Y, Z and A move together. Without it the tool points at the axis and the walls lean (a step at the top of each level)."))  # noqa: E501
        self.radial.setChecked(bool(p.get("radial_walls")) if rec else True)
        # finition 4 axes : brut de départ (ébauche 4 axes du programme), reprise inclinée
        self.from_rough = QtWidgets.QComboBox()
        self.from_rough.addItem(tr("None (whole round stock)"), "")
        roughs = self._roughings()
        for name, label, _active in roughs:
            self.from_rough.addItem(label, name)
        if rec:
            name = p.get("from_rough") or ""
            if self.from_rough.findData(name) < 0:  # ébauche disparue, déplacée après : gardée, l'export le dira
                self.from_rough.addItem(tr("{name} (not before this operation)", name=name), name)
            self.from_rough.setCurrentIndex(self.from_rough.findData(name))
        else:  # la dernière ébauche active du programme
            active = [name for name, _l, a in roughs if a]
            self.from_rough.setCurrentIndex(self.from_rough.findData(active[-1]) if active else 0)
        self.tilt = QtWidgets.QCheckBox(tr("Tilted rest pass (X, Y, Z and A move together)"))
        self.tilt.setToolTip(tr("After the radial pass, the tool tilts by the angle on each side (A turned, Y offset) and recuts only where it goes deeper than the radial pass: hidden flanks, hollows between reliefs, steep walls."))  # noqa: E501
        self.tilt.setChecked(bool(p.get("tilt", True)))
        self.tilt_deg = self._spin(0.01, rotary.MAX_TILT_DEG, p.get("tilt_deg", rotary.TILT_DEG))
        self.rest = self._spin(0.0, 100.0, p.get("rest_threshold", rotary.REST_THRESHOLD))
        # reprise 4 axes : surépaisseur laissée par les opérations d'avant à partir de laquelle une zone est reprise
        self.excess = self._spin(0.0, 50.0, p.get("excess_min", rotary.EXCESS_MIN))
        self.excess.setToolTip(tr(rotary.REST4_EXCESS_TIP))
        self.tilt.toggled.connect(self.tilt_deg.setEnabled)
        self.tilt.toggled.connect(self.rest.setEnabled)
        self.tilt_deg.setEnabled(self.tilt.isChecked())
        self.rest.setEnabled(self.tilt.isChecked())
        self.rows = {}
        for key, label, widget in (
                ("from_rough", "Start from the roughing", self.from_rough),
                ("depth", "Depth below the surface (mm)", self.depth),
                ("step_down", "Step down (mm)", self.step_down),
                ("side", "Side", self.side),
                ("radial", "Walls", self.radial),
                ("spiral", "Pattern", self.spiral),
                ("scallop", "Scallop height (mm)", self.scallop),
                ("manual_stepover", "Spacing mode", self.manual_stepover),
                ("stepover", "Stepover", self.stepover),
                ("scallop_note", "Computed stepover", self.scallop_note),
                ("sample", "Sample interval (mm)", self.sample),
                ("leave", "Stock to leave (mm)", self.leave),
                ("excess", "Minimum excess stock (mm)", self.excess),
                ("tilt", "Rest pass", self.tilt),
                ("tilt_deg", "Tilt angle (deg)", self.tilt_deg),
                ("rest", "Rest threshold (mm)", self.rest),
                ("safe", "Safe height above the surface (mm)", self.safe),
                ("mesh_tol", "Mesh tolerance (mm)", self.mesh_tol)):
            lab = QtWidgets.QLabel(tr(label))
            form.addRow(lab, widget)
            self.rows[key] = (lab, widget)
        self.info = QtWidgets.QLabel()
        self.info.setWordWrap(True)
        theme.set_role(self.info, "muted")
        form.addRow(self.info)
        # durée estimée du calcul, avant de le lancer (gros maillages : plusieurs minutes)
        self.estimate = QtWidgets.QLabel()
        self.estimate.setWordWrap(True)
        theme.set_role(self.estimate, "muted")
        form.addRow(self.estimate)
        self.buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self._shown_kind = kind  # stratégie dont les champs « Pas » et « Passe » portent les valeurs
        self.kind.currentIndexChanged.connect(self._update)
        self.scallop.valueChanged.connect(self._update_scallop)
        self.manual_stepover.toggled.connect(self._update_scallop)
        self.spiral.currentIndexChanged.connect(self._update_scallop)
        self.asm.changed.connect(self._update_scallop)
        for spin in (self.stepover, self.sample, self.mesh_tol, self.scallop):
            spin.valueChanged.connect(self._update_estimate)
        self.manual_stepover.toggled.connect(self._update_estimate)
        self.asm.changed.connect(self._update_estimate)
        self._update()

    @staticmethod
    def _spin(lo, hi, value):
        s = QtWidgets.QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(3)
        s.setValue(value)
        return s

    def current_kind(self):
        return self.kind.currentData()

    def _update(self):
        kind = self.current_kind()
        if kind != self._shown_kind:
            # « Pas » : % du diamètre (poche) ou mm (finition 3D) ; « Passe » : ébauche de la finition 3D (0 =
            # finition seule) ou passe des gravures : valeurs par défaut de la nouvelle stratégie, pas reprises
            d = rotary.defaults(kind)
            self.stepover.setValue(d.get("stepover", 0.4) * (100.0 if kind == "wrap_pocket" else 1.0))
            self._manual_step = self.stepover.value()
            self._step_is_manual = True
            self.manual_stepover.setChecked(d.get("stepover_mode", "manual") == "manual")
            if "rotary3d" in (kind, self._shown_kind):
                self.step_down.setValue(d.get("step_down", 0.5))
            if kind in rotary.KINDS4 or self._shown_kind in rotary.KINDS4:  # passe, échantillon, surépaisseur
                for key, spin in (("step_down", self.step_down), ("sample", self.sample), ("leave", self.leave)):
                    spin.setValue(d.get(key, rotary.defaults("rotary3d")[key]))
            self._shown_kind = kind
        shown = {"wrap_contour": ("depth", "step_down", "side", "radial", "safe"),
                 "wrap_pocket": ("depth", "step_down", "stepover", "radial", "safe"),
                 "rotary3d": ("spiral", "step_down", "scallop", "manual_stepover", "scallop_note", "stepover",
                              "sample", "leave", "safe", "mesh_tol"),
                 "rotary4_rough": ("step_down", "stepover", "sample", "leave", "safe", "mesh_tol"),
                 "rotary4_finish": ("from_rough", "scallop", "manual_stepover", "scallop_note", "stepover",
                                    "sample", "tilt", "tilt_deg", "rest", "safe", "mesh_tol"),
                 "rotary4_rest": ("excess", "stepover", "sample", "tilt", "tilt_deg", "rest", "safe",
                                  "mesh_tol")}[kind]
        for key, (lab, widget) in self.rows.items():
            lab.setVisible(key in shown)
            widget.setVisible(key in shown)
        self.rows["stepover"][0].setText(tr("Stepover (% of the diameter)") if kind == "wrap_pocket"
                                         else tr("Stepover along the surface (mm)"))
        self.rows["step_down"][0].setText(tr("Roughing step down (mm, 0 = finishing only)") if kind == "rotary3d"
                                          else tr("Step down (mm)"))
        self.drawing.setVisible(kind not in SURFACE_KINDS)
        self.tool_note.setVisible(kind not in SURFACE_KINDS)
        self.asm.preset_usages = PRESET_USAGES.get(kind, ())
        if self.op is None:  # outil choisi gardé s'il convient à la nouvelle stratégie (fraise V : finition 3D)
            if not self._preset_user:  # préréglage proposé (pas choisi) : celui qui convient à la stratégie
                self.asm.preset_id = None
            self.asm.set_kind(TOOL_KIND[kind])
            self._fill_presets()
        else:
            self._preset_changed()
        labels = dict(rotary.KINDS, **rotary.KINDS4)
        self.setWindowTitle(tr(labels[kind]))
        if not self.name.text().strip() or self.name.text() in [tr(l) for l in labels.values()]:
            self.name.setText(tr(labels[kind]))
        ok = True
        try:
            radius = wrapmod.radius_of_stock(self.proj.job)
            d = "%g" % round(2.0 * radius, 2)  # brut rond donné au diamètre, comme partout (nuit 6 F4)
            if kind == "rotary3d":
                text = tr("Round stock Ø{d} mm. Lines along the A axis follow the part (OpenCamLib), the tool pointing at the axis; X, Z and A move together in inverse-time feed (G93).",  # noqa: E501
                          d=d)
            elif kind == "rotary4_rough":
                text = tr("Round stock Ø{d} mm. Radial levels around the part, bounded by the material left (OpenCamLib); X, Z and A move together in inverse-time feed (G93). The tool shank and holder, the chuck and the tailstock are checked.",  # noqa: E501
                          d=d)
            elif kind == "rotary4_finish":
                text = tr("Round stock Ø{d} mm. Radial pass, then the tilted rest pass where X, Y, Z and A move together (G93). Starting from the roughing, the tool only cuts the material it left.",  # noqa: E501
                          d=d)
            elif kind == "rotary4_rest":
                text = tr(rotary.REST4_INFO, d=d)
            else:
                text = tr("Round stock Ø{d} mm. Draw unrolled: X along the A axis, Y = arc length from 0 to {c} mm (A 0 to 360 deg). The tool radius is compensated at the radius of each depth.",  # noqa: E501
                          d=d, c="%.2f" % (2 * math.pi * radius))
                ok = self.drawing.count() > 0
        except ValueError as exc:
            text, ok = tr_msg(exc), False
        self.info.setText(text)
        self.buttons.button(QtWidgets.QDialogButtonBox.Ok).setEnabled(ok)
        self._update_scallop()
        self._update_estimate()

    def _update_estimate(self, *_args):
        """Durée estimée du calcul (finition 3D rotative et 4 axes), mise à jour avec les réglages."""
        text = ""
        try:
            tool = self.asm.tool() if self.asm.currentData() is not None else None
            sec = rotary.estimate_seconds(self.proj, self.current_kind(), self.params(), tool) if tool else None
            if sec is not None:
                text = tr("Estimated computation time: about {t}", t=progress.duration(sec))
        except (ValueError, AttributeError, KeyError):
            text = ""
        self.estimate.setText(text)
        self.estimate.setVisible(bool(text))

    def _update_scallop(self, *_args):
        from ..project.rotary_scallop import resolve_stepover

        finishing = self.current_kind() in ("rotary3d", "rotary4_finish")
        manual = not finishing or self.manual_stepover.isChecked()
        if self._step_is_manual and not manual:
            self._manual_step = self.stepover.value()
        elif not self._step_is_manual and manual:
            self.stepover.setValue(self._manual_step)
        self._step_is_manual = manual
        self.stepover.setEnabled(manual)
        self.scallop.setEnabled(finishing and not manual)
        if not finishing:
            return
        try:
            radius = wrapmod.radius_of_stock(self.proj.job)
            rec = self.proj.registry.get(self.op.Name, {}) if self.op is not None else {}
            radius = rec.get("info", {}).get("scallop_radius", radius)
            spec, _r = rotary.cutter_spec(self.asm.tool())
            p = {"stepover_mode": "scallop", "scallop_height": self.scallop.value(),
                 "spiral": self.current_kind() == "rotary3d" and bool(self.spiral.currentData())}
            step = resolve_stepover(spec, p, radius)
            if not manual:
                self.stepover.setValue(step)
            self.scallop_note.setText(tr("{s:.6f} mm on cylinder R {r:.3f} mm. Recalculated on the part when computing; the scallop target assumes a local cylinder.", s=step, r=radius))  # noqa: E501
        except (ValueError, AttributeError) as exc:
            self.scallop_note.setText(tr_msg(exc))

    def _tool_fits(self, tool):
        """Fraises pour le contour et la poche enroulés ; la finition 3D accepte aussi les fraises coniques."""
        kind = self.current_kind()
        if kind == "rotary3d":
            return tool.tool_type in rotary.WRAP_TOOLS + rotary.CONE_TOOLS
        if kind == "rotary4_rough":
            return tool.tool_type in rotary.ROUGH4_TOOLS
        if kind == "rotary4_finish":
            return tool.tool_type in rotary.FINISH4_TOOLS
        if kind == "rotary4_rest":
            return tool.tool_type in rotary.REST4_TOOLS
        return tool.tool_type in rotary.WRAP_TOOLS + rotary.CONE_TOOLS

    def _tool_reason(self, tool):
        """Pourquoi la bibliothèque refuse ``tool`` pour cette stratégie (None : raison générale)."""
        kind = self.current_kind()
        if kind in TOOL_REASON4:
            return tr(TOOL_REASON4[kind])
        if kind != "rotary3d":
            return tr(WRAP_TOOL_REASON)
        return None

    def _roughings(self):
        """Ébauches 4 axes du programme ``(nom, libellé, active)``, dans l'ordre ; en modification, celles d'avant
        l'opération seulement (la finition part du brut qu'elles laissent)."""
        from ..project.export import _is_active

        if not self.proj.has_job:
            return []
        reg = self.proj.registry
        out = []
        for obj in self.proj.job.Operations.Group:
            if self.op is not None and obj.Name == self.op.Name:
                break
            if reg.get(obj.Name, {}).get("kind") == "rotary4_rough":
                out.append((obj.Name, obj.Label, _is_active(obj)))
        return out

    def _flat_tool(self):
        if self.asm.currentData() is None:
            return False
        lib = self.proj.library
        return lib.tool(lib.assembly(self.asm.currentData()).tool_id).tool_type == "endmill"

    def _fill_presets(self):
        self.preset.blockSignals(True)  # vidée sans effacer le préréglage retenu par le champ Outil
        self.preset.clear()
        self.preset.blockSignals(False)
        if self.asm.currentData() is None:
            self._preset_changed()
            return
        lib = self.proj.library
        tool = lib.tool(lib.assembly(self.asm.currentData()).tool_id)
        self.preset.blockSignals(True)
        for p in tool.presets:
            self.preset.addItem(preset_label(p), p.id)
        # préréglage choisi dans la bibliothèque, sinon celui de l'usage de la stratégie [C051]
        self.preset.setCurrentIndex(max(0, self.preset.findData(self.asm.preferred_preset_id(tool))))
        self.preset.blockSignals(False)
        self._preset_changed()

    def _tool_chosen(self, preset_id):
        """« Choisir » dans la bibliothèque : l'outil est déjà dans le champ ; son préréglage est repris ici."""
        idx = self.preset.findData(preset_id)
        if idx >= 0:
            self._preset_user = True
            self.preset.setCurrentIndex(idx)
        return True, tr("{tool} chosen for {target}.", tool=tr(self.asm.tool().name), target=self.asm.target_text())

    def _preset_picked(self, _index):
        self._preset_user = True
        self._preset_changed()

    def _preset_changed(self):
        """Préréglage affiché : retenu par le champ Outil (la bibliothèque le propose) ; un préréglage d'un autre
        usage que la stratégie (finition pour une ébauche : l'outil n'en a pas d'autre) est signalé [C051]."""
        self.asm.preset_id = self.preset.currentData()
        usages = PRESET_USAGES.get(self.current_kind(), ())
        tool = self.asm.tool()
        p = next((p for p in tool.presets if p.id == self.preset.currentData()), None) if tool is not None else None
        bad = p is not None and bool(usages) and p.usage not in usages
        if bad:
            labels = dict(rotary.KINDS, **rotary.KINDS4)
            self.preset_note.setText(tr("{usage} preset: this tool has no preset for {strategy}. Its feeds and speeds are used as they are; add a suitable preset in the tool library (Cutting data tab) if needed.", usage=tr(p.usage), strategy=tr(labels[self.current_kind()])))  # noqa: E501
        else:  # ébauche prudente de T11 : à vérifier sur la machine [M2]
            self.preset_note.setText(cautious_preset_note(tool, self.preset.currentData()))
            bad = bool(self.preset_note.text())
        self.preset_note.setVisible(bad)

    def params(self):
        kind = self.current_kind()
        spacing = {"scallop_height": self.scallop.value(),
                   "stepover_mode": "manual" if self.manual_stepover.isChecked() else "scallop"}
        step = self.stepover.value() if self.manual_stepover.isChecked() else self._manual_step
        if kind == "rotary4_finish":
            # "" : aucune ébauche (``update_operation`` ignore les None : un None ne l'enlèverait pas)
            return dict(spacing, **{"safe_margin": self.safe.value(), "stepover": step,
                    "mesh_tol": self.mesh_tol.value(),
                    "sample": self.sample.value(), "tilt": self.tilt.isChecked(), "tilt_deg": self.tilt_deg.value(),
                    "rest_threshold": self.rest.value(), "from_rough": self.from_rough.currentData() or ""})
        if kind == "rotary4_rest":
            return {"safe_margin": self.safe.value(), "stepover": self.stepover.value(),
                    "sample": self.sample.value(), "tilt": self.tilt.isChecked(), "tilt_deg": self.tilt_deg.value(),
                    "rest_threshold": self.rest.value(), "excess_min": self.excess.value(),
                    "mesh_tol": self.mesh_tol.value()}
        p = {"safe_margin": self.safe.value(), "step_down": self.step_down.value()}
        if kind == "rotary4_rough":
            p.update(stepover=self.stepover.value(), sample=self.sample.value(), leave=self.leave.value(),
                     mesh_tol=self.mesh_tol.value())
        elif kind == "rotary3d":
            p.update(spacing)
            p.update(stepover=step, sample=self.sample.value(), leave=self.leave.value(),
                     spiral=bool(self.spiral.currentData()), mesh_tol=self.mesh_tol.value())
        else:
            p["depth"] = -self.depth.value()
            p["radial_walls"] = self.radial.isChecked() and self._flat_tool()
            if kind == "wrap_contour":
                p["side"] = self.side.currentData()
            else:
                p["stepover"] = self.stepover.value() / 100.0
        return p

    def apply(self):
        """Crée ou met à jour l'opération ; retourne l'opération."""
        if self.op is not None:
            self.op.Label = self.name.text().strip() or self.op.Label
            base = None
            chosen = self.drawing.currentData()
            if self.current_kind() not in SURFACE_KINDS and chosen not in (None, self._drawing0):
                base = [(self.proj.doc.getObject(chosen), [])]
            rotary.update_operation(self.proj, self.op, assembly_id=self.asm.currentData(),
                                    preset_id=self.preset.currentData(), base=base, **self.params())
            return self.op
        kind = self.current_kind()
        base = None
        if kind not in SURFACE_KINDS:
            base = [(self.proj.doc.getObject(self.drawing.currentData()), [])]
        label = dict(rotary.KINDS, **rotary.KINDS4)[kind]
        op, _rec = rotary.add_operation(self.proj, kind, self.name.text().strip() or tr(label),
                                        self.asm.currentData(), self.preset.currentData(), base=base,
                                        params=self.params())
        return op
