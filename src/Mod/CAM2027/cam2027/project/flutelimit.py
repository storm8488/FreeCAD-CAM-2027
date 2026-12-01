# SPDX-License-Identifier: LGPL-2.1-or-later
"""Profondeur bornée à la longueur de coupe (goujures) des parcours 4 axes et enroulés.

Choix de l'utilisateur : « alerter et limiter ». Un générateur qui descendrait plus bas que la goujure sous la
matière restante borne la coupe à la goujure (``rotary.rotary_moves(flute=...)``...) ; ce module résume la zone
laissée (où, quelle profondeur), propose une fraise plus longue de la bibliothèque et donne l'avertissement de
l'opération et celui de l'export (jamais bloquant)."""

import math

from ..i18n import Msg

#: écart en X (mm) au-delà duquel deux points bornés appartiennent à deux zones différentes
ZONE_GAP = 2.0
#: zones données dans le message (les plus profondes)
ZONES_SHOWN = 3
#: fraises proposées au plus
TOOLS_SHOWN = 3

WARN_TOOLS = ("the part goes {n:.1f} mm deep, deeper than its cutting length {f:.1f} mm: cut limited to the cutting "
              "length, up to {d:.1f} mm of material left ({zones}); longer tool in the library: {tools}")
WARN_NO_TOOL = ("the part goes {n:.1f} mm deep, deeper than its cutting length {f:.1f} mm: cut limited to the "
                "cutting length, up to {d:.1f} mm of material left ({zones}); no longer tool of this type in the "
                "library: rough the part first or use a longer tool")
EXPORT_TOOLS = "operation {op}: " + WARN_TOOLS
EXPORT_NO_TOOL = "operation {op}: " + WARN_NO_TOOL
STEP_CAPPED = "4-axis roughing: step down {s:.1f} mm reduced to the cutting length {f:.1f} mm of the tool"


def _np():
    import numpy

    return numpy


def _angle_span(deg):
    """Plus petit arc (début, fin en degrés, fin ≥ début, début dans [0, 360)) qui contient tous les angles."""
    np = _np()
    a = np.unique(np.mod(np.asarray(deg, dtype=float), 360.0))
    if len(a) == 1:
        return float(a[0]), float(a[0])
    gaps = np.diff(np.r_[a, a[0] + 360.0])
    k = int(np.argmax(gaps))  # le plus grand vide : l'arc commence juste après lui
    start = float(a[(k + 1) % len(a)])
    return start, start + 360.0 - float(gaps[k])


def summarize(x, theta, missing, flute, gap=ZONE_GAP):
    """Zone laissée par la borne : ``x`` (mm), ``theta`` (rad, repère pièce), ``missing`` (mm de matière laissée
    au-dessus de ce que le parcours aurait coupé). None si rien n'est borné ; sinon un dict JSON
    ``{flute, depth, needed, points, zones: [{x0, x1, a0, a1, depth}]}`` (zones les plus profondes d'abord)."""
    np = _np()
    x, theta, missing = (np.asarray(v, dtype=float).ravel() for v in (x, theta, missing))
    keep = np.isfinite(x) & np.isfinite(theta) & np.isfinite(missing) & (missing > 1e-6)
    if not keep.any():
        return None
    x, theta, missing = x[keep], theta[keep], missing[keep]
    order = np.argsort(x, kind="stable")
    x, theta, missing = x[order], theta[order], missing[order]
    cuts = np.nonzero(np.diff(x) > gap)[0] + 1
    zones = []
    for idx in np.split(np.arange(len(x)), cuts):
        a0, a1 = _angle_span(np.degrees(theta[idx]))
        zones.append({"x0": float(x[idx[0]]), "x1": float(x[idx[-1]]), "a0": round(a0, 3), "a1": round(a1, 3),
                      "depth": float(missing[idx].max())})
    zones.sort(key=lambda z: -z["depth"])
    depth = float(missing.max())
    return {"flute": float(flute), "depth": depth, "needed": float(flute) + depth, "points": int(len(x)),
            "zones": zones}


def merge(*limits):
    """Réunit plusieurs résumés (passe radiale, reprise inclinée) ; None s'il n'y en a aucun."""
    limits = [lim for lim in limits if lim]
    if not limits:
        return None
    if len(limits) == 1:
        return limits[0]
    zones = sorted((z for lim in limits for z in lim["zones"]), key=lambda z: -z["depth"])
    depth = max(lim["depth"] for lim in limits)
    flute = limits[0]["flute"]
    return {"flute": flute, "depth": depth, "needed": flute + depth,
            "points": sum(lim["points"] for lim in limits), "zones": zones}


def mirrored(lim):
    """Angles des zones pour un axe A de sens inverse (A = - angle de la pièce)."""
    if not lim:
        return lim
    out = dict(lim)
    out["zones"] = []
    for z in lim["zones"]:
        a0 = math.fmod(360.0 - z["a1"], 360.0)
        a0 = a0 + 360.0 if a0 < 0 else a0
        out["zones"].append(dict(z, a0=round(a0, 3), a1=round(a0 + z["a1"] - z["a0"], 3)))
    return out


def describe(lim):
    """« X -20.0..20.0, A 150..210°, 5.0 mm » pour les zones les plus profondes (texte sans mot à traduire)."""
    parts = []
    for z in lim["zones"][:ZONES_SHOWN]:
        a1 = z["a1"] % 360.0 if z["a1"] - z["a0"] < 359.5 else z["a1"]
        parts.append("X %.1f..%.1f, A %.0f..%.0f°, %.1f mm" % (z["x0"], z["x1"], z["a0"], a1, z["depth"]))
    more = len(lim["zones"]) - ZONES_SHOWN
    if more > 0:
        parts.append("+%d" % more)
    return "; ".join(parts)


def longer_tools(library, tool, needed):
    """Fraises de la bibliothèque du même type que ``tool`` dont la goujure atteint ``needed`` (mm) : diamètre le
    plus proche d'abord, puis la goujure la plus courte (la plus rigide)."""
    d = tool.geometry.diameter
    found = [t for t in library.tools.values()
             if t.id != tool.id and t.tool_type == tool.tool_type
             and (t.geometry.flute_length or 0.0) >= needed - 1e-6]
    found.sort(key=lambda t: (abs(t.geometry.diameter - d), t.geometry.flute_length, t.name.lower()))
    return found


def _tools_text(tools):
    return ", ".join("%s (D%g, %g mm)" % (t.name, t.geometry.diameter, t.geometry.flute_length)
                     for t in tools[:TOOLS_SHOWN])


def warning(lim, tool, library, op=None):
    """Avertissement (``Msg``) d'une opération bornée à la goujure ; ``op`` : nom de l'opération (export)."""
    tools = longer_tools(library, tool, lim["needed"])
    params = dict(n=lim["needed"], f=lim["flute"], d=lim["depth"], zones=describe(lim))
    if op is not None:
        params["op"] = op
    if tools:
        return Msg(EXPORT_TOOLS if op is not None else WARN_TOOLS, tools=_tools_text(tools), **params)
    return Msg(EXPORT_NO_TOOL if op is not None else WARN_NO_TOOL, **params)


def export_warnings(project):
    """Avertissements d'export (jamais bloquants) des opérations rotatives actives bornées à la goujure."""
    from .export import _is_active

    if not project.has_job:
        return []
    out = []
    reg = project.registry
    for op in project.job.Operations.Group:
        rec = reg.get(op.Name)
        lim = rec.get("flute_limit") if rec else None
        if not lim or not _is_active(op):
            continue
        try:
            tool = project.library.tool(rec["tool_id"])
        except KeyError:
            continue
        out.append(("warning", warning(lim, tool, project.library, op=op.Label)))
    return out
