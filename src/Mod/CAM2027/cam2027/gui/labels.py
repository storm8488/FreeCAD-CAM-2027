# SPDX-License-Identifier: LGPL-2.1-or-later
"""Libellés communs des listes d'outils et de préréglages."""

from ..i18n import tr


def asm_label(a):
    """« T1 - fraise… » ; sans doubler le numéro quand le nom de l'assemblage commence déjà par « T1 »."""
    prefix = "T%d" % a.output.tool_number
    name = a.name[len(prefix):].lstrip(" -") if a.name.startswith(prefix + " ") else a.name
    return "%s - %s" % (prefix, tr(name))  # nom de démarrage traduit à l'affichage ; nom enregistré inchangé


def preset_label(p):
    """Nom traduit s'il est au catalogue (préréglages de démarrage, C006), sinon tel que l'utilisateur l'a tapé ; le
    nom enregistré ne change pas."""
    return "%s (%s, %s)" % (tr(p.name), tr(p.usage), tr(p.material) if p.material else "-")
