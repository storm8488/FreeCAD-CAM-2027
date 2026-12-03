# SPDX-License-Identifier: LGPL-2.1-or-later
"""Libellés communs des listes d'outils et de préréglages."""

import html
import re

from ..i18n import tr

#: zones laissées d'un avertissement (« (X 134.3..144.8, A 100..260°, 5.5 mm; X 135.1..145.3, …) »,
#: ``flutelimit.describe``) : sorties du texte et listées une par ligne
_ZONES = re.compile(r" ?\((X -?\d[\d.]*\.\.[^()]*)\)")


def import_message(names):
    """Confirmation with at most five object names (C262: large SVG imports)."""
    objects = ", ".join(names[:5]) or "-"
    if len(names) > 5:
        objects += " " + tr("… and {n} more", n=len(names) - 5)
    return tr("Imported: {objects}", objects=objects)


def v_angle(tool):
    """Angle de pointe d'un outil en V (fraise en V, à graver, à chanfreiner), sinon None. Astra C102 : la fraise
    en V 60° d'une gravure se lisait « Ø12.7 » (diamètre de son corps), prise pour une fraise trop grosse."""
    angle = getattr(getattr(tool, "geometry", None), "tip_included_angle_deg", None)
    if tool is not None and getattr(tool, "tool_type", None) in ("vbit", "engrave", "chamfer") and angle:
        return angle
    return None


def warnings_html(texts):
    """Avertissements (textes traduits) en liste lisible : un par puce, les zones « X …, A …, … mm » qu'un
    avertissement entasse entre parenthèses en sous-liste, une zone par ligne (constat C042 : tout dans un petit
    paragraphe dense)."""
    items = []
    for text in texts:
        zones = []

        def _cut(m):
            zones.extend(z.strip() for z in m.group(1).split(";") if z.strip())
            return ""
        body = html.escape(_ZONES.sub(_cut, text), quote=False)
        if zones:
            body += "<br>%s<ul>%s</ul>" % (html.escape(tr("Areas (X, A, depth left):"), quote=False),
                                           "".join("<li>%s</li>" % html.escape(z, quote=False) for z in zones))
        items.append("<li style='margin-bottom:6px'>%s</li>" % body)
    head = html.escape(tr("Computed with {n} warning(s):", n=len(items)), quote=False)
    return "<p><b>%s</b></p><ul>%s</ul>" % (head, "".join(items))


def asm_label(a):
    """« T1 - fraise… » ; sans doubler le numéro quand le nom de l'assemblage commence déjà par « T1 »."""
    prefix = "T%d" % a.output.tool_number
    name = a.name[len(prefix):].lstrip(" -") if a.name.startswith(prefix + " ") else a.name
    return "%s - %s" % (prefix, tr(name))  # nom de démarrage traduit à l'affichage ; nom enregistré inchangé


def preset_label(p):
    """Nom traduit s'il est au catalogue (préréglages de démarrage, C006), sinon tel que l'utilisateur l'a tapé ; le
    nom enregistré ne change pas."""
    return "%s (%s, %s)" % (tr(p.name), tr(p.usage), tr(p.material) if p.material else "-")


def cautious_preset_id(tool, kind):
    """Préréglage d'ébauche prudent de ``tool`` (fraise conique à pointe fine, T11) quand ``kind`` est une
    ébauche (3 axes ou 4 axes) : choisi d'office [M2] ; None sinon (finition, autre outil : choix inchangé)."""
    from ..tools import library

    if tool is None or kind not in library.ROUGHING_KINDS:
        return None
    return next((p.id for p in tool.presets if library.is_cautious_preset(tool, p)), None)


def cautious_preset_note(tool, preset_id):
    """Note orange sous la liste des préréglages quand le préréglage choisi est l'ébauche prudente, sinon ''."""
    from ..tools import library

    p = next((p for p in tool.presets if p.id == preset_id), None) if tool is not None else None
    if not library.is_cautious_preset(tool, p):
        return ""
    return tr("Cautious roughing preset for this very small tip (reduced feeds, small step down), derived from the finishing preset: to check on the machine before real cutting.")  # noqa: E501
