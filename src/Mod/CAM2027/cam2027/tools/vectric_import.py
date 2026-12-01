# SPDX-License-Identifier: LGPL-2.1-or-later
"""Import des fraises d'une base d'outils Vectric (Aspire, VCarve : ``tools.vtdb``, SQLite).

La base est ouverte en **lecture seule** (``mode=ro``) : rien n'y est jamais écrit. Seule la géométrie
(table ``tool_geometry``) et le nom affiché sont repris ; les conditions de coupe Vectric (dépendantes de la
machine et de la matière) ne le sont pas : un préréglage prudent est créé (``ToolLibrary.ensure_usable``).

Décodage des types Vectric (colonne ``tool_type``), vérifié sur une base réelle (Aspire 12.5) :

====  =======================  =============================================================================
type  fraise Vectric           géométrie -> outil Fraiz
====  =======================  =============================================================================
0     boule (Ball Nose)        ``diameter`` -> ``ballend``
1     droite (End Mill)        ``diameter`` -> ``endmill``
2     torique (Radiused)       ``diameter``, ``tip_radius`` -> ``bullnose`` (rayon de coin)
3     V (V-Bit)                ``diameter``, ``included_angle`` -> ``vbit``
4     gravure (Engraving)      ``diameter``, ``included_angle``, ``flat_diameter`` -> ``engrave`` (V à méplat)
5     conique à bout rond      ``diameter`` (en haut du cône), ``included_angle`` (angle **inclus** du cône :
                               « 5,4° » par côté = 10,8), ``tip_radius`` (rayon de la boule) -> ``taperedball``
6     foret (Drill)            ``diameter``, ``included_angle`` -> ``drill``
9     traçage diamant (Drag)   pointe fixe qui ne tourne pas : non importée (raison dans le rapport)
====  =======================  =============================================================================

Les angles stockés sont des angles inclus (base réelle : conique « R0,5 5,4° » -> ``included_angle`` = 10,8).
Unités (``units``) : 0 = mm, 1 = pouces. Vectric ne stocke pas la longueur de coupe : elle est déduite de la
forme (hauteur du cône pour une V, montée du cône jusqu'au diamètre de queue pour une conique, 3 diamètres
sinon) ; la longueur totale ajoute 25 mm de queue, la sortie d'outil 5 mm au-dessus de la coupe ; ces
valeurs déduites sont signalées (rapport d'import, description, étiquette ``ESTIMATED_TAG``) et chaque parcours rotatif
avec une telle fraise avertit que le dégagement de la queue et du porte-outil n'est pas vérifié.
"""

import math
import os
import pathlib
import sqlite3

from ..i18n import UserError
from .model import ToolDefinition, ToolGeometry
from .fusion_import import ConversionReport, _same_tool_key

#: type Vectric -> libellé (rapport, noms générés)
VECTRIC_TYPES = {
    0: "Ball Nose",
    1: "End Mill",
    2: "Radiused End Mill",
    3: "V-Bit",
    4: "Engraving",
    5: "Tapered Ball Nose",
    6: "Drill",
    9: "Diamond Drag",
}
#: queue au-dessus de la longueur de coupe (mm), Vectric ne la donne pas
SHANK_LENGTH = 25.0
#: sortie d'outil au-dessus de la longueur de coupe (mm), assemblage créé à l'import
STICKOUT_MARGIN = 5.0
#: étiquette des fraises dont la longueur de coupe (et donc la sortie d'outil) est déduite, pas lue dans la base
ESTIMATED_TAG = "lengths-estimated"
_COLUMNS = ("tool_type", "units", "diameter", "included_angle", "flat_diameter", "num_flutes", "flute_length",
            "tip_radius")


def _text(raw):
    """Texte d'une colonne lue en octets : UTF-8, sinon Windows-1252 (noms saisis dans Aspire en français)."""
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def connect_ro(path):
    """Connexion SQLite en lecture seule à la base ``path`` : URI ``file:`` encodée (« # », « ? », « % » du chemin
    ne coupent pas ``mode=ro``), base jamais créée ni modifiée ; ``ValueError`` si elle ne s'ouvre pas."""
    if not os.path.isfile(path):
        raise ValueError("base Vectric introuvable : %s" % path)
    uri = pathlib.Path(path).resolve().as_uri() + "?mode=ro"
    try:
        return sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise ValueError("base Vectric illisible : %s" % exc)


def read_vtdb(path):
    """Géométries de la base ``path`` (lecture seule) : liste de dicts (colonnes ``_COLUMNS`` + ``name``)."""
    con = connect_ro(path)
    try:
        con.text_factory = bytes
        cols = ", ".join("g." + c for c in _COLUMNS)
        try:
            rows = con.execute("SELECT %s, g.name_format, e.name FROM tool_geometry g LEFT JOIN tool_tree_entry e "
                               "ON e.tool_geometry_id = g.id ORDER BY e.sibling_order, g.rowid" % cols).fetchall()
        except sqlite3.Error as exc:
            raise ValueError("base Vectric illisible (pas de table tool_geometry) : %s" % exc)
    finally:
        con.close()
    out = []
    for row in rows:
        d = dict(zip(_COLUMNS, row[:len(_COLUMNS)]))
        name = _text(row[-1]) or _text(row[-2])
        d["name"] = name
        out.append(d)
    return out


def _f(raw, key):
    v = raw.get(key)
    return None if v is None else float(v)


def tool_name(raw):
    """Nom affiché : celui saisi dans Aspire, ou généré depuis le gabarit (« {Tool Type} (...) »)."""
    name = (raw.get("name") or "").strip()
    if name and "{" not in name:
        return name
    label = VECTRIC_TYPES.get(raw.get("tool_type"), "Vectric tool")
    scale = 25.4 if raw.get("units") == 1 else 1.0
    text = "%s %g mm" % (label, round(float(raw.get("diameter") or 0.0) * scale, 3))
    if raw.get("included_angle"):
        text += " %g°" % float(raw["included_angle"])
    return text


def geometry_of(raw):
    """Fraise Vectric (dict d'une ligne ``tool_geometry``) -> ``(type Fraiz, champs de ToolGeometry, notes)``.
    ``ValueError`` pour un type sans équivalent (laser, outil de forme, filetage...)."""
    if raw.get("tool_type") is None:
        raise ValueError("tool type missing")
    t = int(raw["tool_type"])
    scale = 25.4 if raw.get("units") == 1 else 1.0
    d = (_f(raw, "diameter") or 0.0) * scale
    angle = _f(raw, "included_angle")
    flat = (_f(raw, "flat_diameter") or 0.0) * scale
    tip_r = (_f(raw, "tip_radius") or 0.0) * scale
    flute = _f(raw, "flute_length")
    flute = flute * scale if flute else None
    estimated = flute is None
    notes = []
    if d <= 0:
        raise ValueError("diameter missing")
    if t == 0:
        kind, g = "ballend", {"diameter": d}
    elif t == 1:
        kind, g = "endmill", {"diameter": d}
    elif t == 2:  # rayon nul : fraise plate (une torique de rayon 0 n'a pas de fraise OpenCamLib)
        kind, g = ("bullnose", {"diameter": d, "corner_radius": min(tip_r, d / 2.0)}) if tip_r > 0 else             ("endmill", {"diameter": d})
    elif t == 9:  # pointe fixe : aucune opération de fraisage (broche en rotation) ne doit la proposer
        raise ValueError("diamond drag tool (does not spin): not a milling cutter")
    elif t in (3, 4, 6):
        if not angle or not 0 < angle < 180:
            raise ValueError("included angle missing")
        kind = {3: "vbit", 4: "engrave", 6: "drill"}[t]
        g = {"diameter": d, "tip_included_angle_deg": angle}
        if t == 4:
            g["tip_diameter"] = min(flat, d)
        cone = (d - g.get("tip_diameter", 0.0)) / 2.0 / math.tan(math.radians(angle / 2.0))
        flute = flute or (math.ceil(cone * 10.0) / 10.0 if t != 6 else 3.0 * d)
    elif t == 5:
        if not angle or tip_r <= 0:
            raise ValueError("taper angle or tip radius missing")
        half = angle / 2.0
        a = math.radians(half)
        if tip_r * math.cos(a) >= d / 2.0:
            raise ValueError("tip radius larger than the tool")
        kind = "taperedball"
        # Vectric : ``diameter`` = haut du cône (queue) ; Fraiz : diamètre de la boule, queue à part
        g = {"diameter": 2.0 * tip_r, "corner_radius": tip_r, "taper_half_angle_deg": half, "shank_diameter": d}
        # longueur où le cône atteint le diamètre de queue (``model.tapered_ball_cutter``)
        rise = (d / 2.0 - tip_r * math.cos(a)) / math.tan(a) + tip_r * (1.0 - math.sin(a)) if a > 0 else 3.0 * d
        flute = flute or math.ceil(rise * 10.0) / 10.0
    else:
        raise ValueError("Vectric tool type %d has no Fraiz equivalent" % t)
    flute = flute or 3.0 * d
    g["flute_length"] = flute
    g["overall_length"] = flute + SHANK_LENGTH
    g["body_length"] = flute + STICKOUT_MARGIN  # sortie d'outil par défaut des assemblages
    if estimated:
        notes.append("cutting length %g mm, overall length %g mm and stickout %g mm estimated (not in the Vectric "
                     "database): check them before trusting the shank and holder clearance"
                     % (flute, g["overall_length"], g["body_length"]))
    return kind, g, notes


def vectric_tool(raw):
    """Outil Fraiz d'une ligne ``tool_geometry`` (sans préréglage ni assemblage)."""
    kind, g, notes = geometry_of(raw)
    flutes = raw.get("num_flutes")
    estimated = not raw.get("flute_length")
    return ToolDefinition(tool_name(raw), kind, ToolGeometry(**g), flute_count=int(flutes) if flutes else 2,
                          vendor="Vectric", tags=["aspire"] + ([ESTIMATED_TAG] if estimated else []),
                          description="; ".join(notes))


def import_vectric_library(path, library):
    """Ajoute les fraises de la base Vectric ``path`` à ``library`` (une fraise identique n'est pas réimportée) ;
    chacune reçoit un préréglage prudent et un assemblage. Retourne un ``ConversionReport``."""
    report = ConversionReport()
    existing = {_same_tool_key(t) for t in library.tools.values()}
    for index, raw in enumerate(read_vtdb(path), 1):
        name = "#%d" % index
        try:
            if raw.get("diameter"):
                name = tool_name(raw)
            _kind, _g, notes = geometry_of(raw)
            tool = vectric_tool(raw)
        except (ValueError, TypeError, UserError) as exc:  # ligne incomplète ou abîmée : les autres continuent
            report.skipped.append((name, str(exc)))
            continue
        if _same_tool_key(tool) in existing:
            report.skipped.append((name, "already in the library"))
            continue
        library.add_tool(tool)
        library.ensure_usable(tool.id)
        existing.add(_same_tool_key(tool))
        report.imported.append(tool.name)
        report.warnings += ["%s: %s" % (tool.name, n) for n in notes]
    return report
