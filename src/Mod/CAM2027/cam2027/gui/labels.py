# SPDX-License-Identifier: LGPL-2.1-or-later
"""Libellés communs des listes d'outils et de préréglages."""

import html
import re

from ..i18n import tr

#: zones laissées d'un avertissement (« (X 134.3..144.8, A 100..260°, 5.5 mm; X 135.1..145.3, …) »,
#: ``flutelimit.describe``) : sorties du texte et listées une par ligne
_ZONES = re.compile(r" ?\((X -?\d[\d.]*\.\.[^()]*)\)")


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
