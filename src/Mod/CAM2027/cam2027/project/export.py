# SPDX-License-Identifier: LGPL-2.1-or-later
"""Export G-code, analyse du résultat et fiche de préparation.

L'export passe par ``Path.Post.Processor.PostProcessorFactory`` (les mêmes
postprocesseurs que l'atelier CAM de FreeCAD). Avant écriture, le G-code est
analysé : unités, codes utilisés, axes, repères, enveloppe XYZ. Les contrôles
qui dépendent de données machine inconnues sont signalés « non vérifiable ».

Aucune transmission à CNCjs n'est faite ici : l'utilisateur charge le fichier
lui-même.
"""

import datetime
import contextlib
import math
import os
import re

from .. import compat
from ..i18n import Msg, UserError

_WORD = re.compile(r"([A-Za-z])\s*([-+]?\d*\.?\d+)")
_COMMENT = re.compile(r"\(.*?\)")
#: ligne (commentaires ôtés) faite uniquement de mots « lettre + nombre » ; sinon GRBL : error:1 / error:2
_WORDS_ONLY = re.compile(r"(?:[A-Za-z]\s*[-+]?\d*\.?\d+\s*)*$")
#: ligne entière de commentaire du postprocesseur, numéro de ligne éventuel
_COMMENT_LINE = re.compile(r"^(\s*(?:N\d+\s*)?)\((.*)\)(\s*)$")

# codes acceptés par défaut pour un contrôleur GRBL (v1.1)
GRBL_ALLOWED = {
    "G0", "G1", "G2", "G3", "G4", "G10", "G17", "G18", "G19", "G20", "G21", "G28", "G30", "G38.2", "G38.3",
    "G38.4", "G38.5", "G40", "G43.1", "G49", "G53", "G54", "G55", "G56", "G57", "G58", "G59", "G61", "G80",
    "G90", "G91", "G91.1", "G92", "G92.1", "G93", "G94",
    "M0", "M1", "M2", "M30", "M3", "M4", "M5", "M8", "M9",
}
#: M7 (brouillard) et M56 (forçage du parking) : seulement avec ENABLE_M7 / ENABLE_PARKING_OVERRIDE_CONTROL à la
#: compilation de GRBL (désactivés par défaut, error:20) ; M7 accepté si le profil machine déclare « mist »
ALLOWED_BY_CONTROLLER = {"grbl": GRBL_ALLOWED}
#: tampon de ligne de GRBL 1.1 (``LINE_BUFFER_SIZE``), espaces et commentaires non comptés
GRBL_LINE_MAX = 80
#: extension du fichier proposé à l'export : le contenu est du G-code, quel que soit le nom (« .nc » et « .ngc »
#: restent acceptés ; un chemin déjà choisi dans un projet est gardé tel quel)
DEFAULT_EXTENSION = ".gcode"


def available_postprocessors():
    import Path.Preferences

    return sorted(Path.Preferences.allAvailablePostProcessors())


#: saut de A maximal dans un seul mouvement de coupe (l'enroulement découpe à 2°)
MAX_A_STEP_DEG = 45.0


@contextlib.contextmanager
def _identity_placement_passthrough():
    """FreeCAD 1.0 : ``PathUtils.getPathWithPlacement`` passe chaque commande dans ``Command.transform``,
    qui recompose A avec la rotation du placement et le replie dans ±180° même pour un placement
    neutre (A200 devient A-160 : la pièce tournerait de presque un tour pendant une coupe enroulée).
    FreeCAD 1.1 rend le parcours tel quel quand le placement est neutre ; même règle ici, seulement
    pendant l'appel au postprocesseur (aucun fichier FreeCAD modifié)."""
    try:
        from PathScripts import PathUtils
    except ImportError:  # pragma: no cover
        yield
        return
    original = PathUtils.getPathWithPlacement

    def passthrough(pathobj):
        placement = getattr(pathobj, "Placement", None)
        if pathobj.Path is not None and placement is not None and placement.isIdentity():
            return pathobj.Path
        return original(pathobj)

    PathUtils.getPathWithPlacement = passthrough
    try:
        yield
    finally:
        PathUtils.getPathWithPlacement = original


def _forget_closed_jobs():
    """FreeCAD 1.1 : ``Path.Post.Processor._TempObject.InList`` est une liste de classe où chaque export ajoute son
    job, jamais vidée. Après la fermeture d'un projet, son job supprimé reste en tête et les posts qui cherchent le
    job par ``findParentJob(objectslist[0])`` (fanuc, fangling, KineticNCBeamicon2, wedm) levaient
    ``ReferenceError`` jusqu'au redémarrage. Vidée avant chaque export (aucun fichier FreeCAD modifié)."""
    try:
        from Path.Post import Processor
    except ImportError:  # pragma: no cover
        return
    in_list = getattr(getattr(Processor, "_TempObject", None), "InList", None)
    if isinstance(in_list, list):
        del in_list[:]


@contextlib.contextmanager
def _post_arguments_guard(job):
    """Les postprocesseurs lisent leurs arguments avec argparse, qui appelle ``sys.exit(2)`` sur un argument mal
    tapé (« --precison=3 ») ou absent (``snapmaker`` exige ``--machine``), et ``sys.exit(0)`` sur ``--help`` :
    ``SystemExit`` traversait la page d'export et FreeCAD fermait l'application sans enregistrer. Converti en
    message ; la ligne d'erreur d'argparse (écrite sur stderr) est reprise dans le message."""
    import io
    import shutil
    import tempfile

    err = io.StringIO()
    # dynapath, rml, heidenhain, comparams écrivent aussi leur sortie dans un fichier « - » du dossier courant
    # (celui d'où Fraiz est lancé) : le post tourne dans un dossier temporaire, supprimé ensuite
    here = os.getcwd()
    scratch = tempfile.mkdtemp(prefix="fraiz-post-")
    try:
        os.chdir(scratch)
        with contextlib.redirect_stderr(err):
            yield
    except SystemExit:
        lines = [l.strip() for l in err.getvalue().splitlines() if l.strip()]
        detail = lines[-1].split("error: ", 1)[-1] if lines else ""
        for prefix, template in (("unrecognized arguments: ", "post-processor {post}: unknown argument {detail}"),
                                 ("the following arguments are required: ",
                                  "post-processor {post}: required argument missing: {detail}")):
            if detail.startswith(prefix):
                raise UserError(template, post=job.PostProcessor, detail=detail[len(prefix):])
        raise UserError("post-processor {post} rejected the arguments \"{args}\": {detail}", post=job.PostProcessor,
                        args=job.PostProcessorArgs, detail=detail or "-")
    finally:
        os.chdir(here)
        shutil.rmtree(scratch, ignore_errors=True)
        text = err.getvalue()
        if text:
            import sys

            sys.stderr.write(text)


def postprocess(job, post_name=None, post_args=None):
    """Retourne la liste ``[(nom_section, gcode), ...]`` produite par le postprocesseur."""
    previous = (job.PostProcessor, job.PostProcessorArgs)
    if post_name:
        job.PostProcessor = post_name
    if post_args is not None:
        job.PostProcessorArgs = post_args
    try:
        return _postprocess(job)
    except BaseException:  # post ou arguments refusés : le job (donc le projet enregistré) garde les anciens
        if (job.PostProcessor, job.PostProcessorArgs) != previous:
            job.PostProcessor, job.PostProcessorArgs = previous
        raise


def _postprocess(job):
    from Path.Post.Processor import PostProcessorFactory

    if not job.PostProcessor:
        raise UserError("no post-processor selected")
    z_short = _z_zero_short(job)
    _forget_closed_jobs()
    with _post_arguments_guard(job):
        processor = PostProcessorFactory.get_post_processor(job, job.PostProcessor)
        if processor is None:
            raise UserError("post-processor not found: {post}", post=job.PostProcessor)
        with _identity_placement_passthrough():
            sections = processor.export()
        if len(sections) == 1 and sections[0][1] is None and os.path.isfile("-"):
            # dynapath, rml, heidenhain : rien de renvoyé, le programme est seulement dans le fichier « - »
            with open("-", encoding="utf-8", errors="replace") as fp:
                sections = [(sections[0][0], fp.read())]
    out = []
    for name, gcode in sections:
        if not isinstance(gcode, str):
            gcode = str(gcode)
        out.append((name, drop_zero_moves(tool_change_stops(flat_comments(gcode), z_short)[0])))
    return out


_LINE_WORD = re.compile(r"([A-Za-z])\s*([-+]?\d*\.?\d+)")
_AXES = "XYZABC"
#: codes G qui déplacent ou décalent l'origine : la position suivie n'est plus sûre
_G_FORGET = {"10", "28", "30", "53", "54", "55", "56", "57", "58", "59", "91", "92"}


def drop_zero_moves(gcode):
    """Retire les G1 de longueur nulle (mêmes coordonnées que la position précédente, arrondies par le
    postprocesseur) : l'Adaptatif en écrivait des centaines. Sont gardées toutes les lignes qui portent autre chose
    qu'un déplacement (nouveau F, M, S, T, commentaire, numéro de ligne N), les arcs, les G0, tout le mode relatif
    ou temps inverse, et la ligne qui suit une position incertaine (G91, G92, G53...)."""
    pos, motion, feed, relative, inverse = {}, None, None, False, False
    out = []
    for line in gcode.splitlines(True):
        body = line.rstrip("\r\n")
        has_comment = "(" in body or ";" in body
        words = [(m.group(1).upper(), m.group(2)) for m in _LINE_WORD.finditer(_COMMENT.sub("", body.split(";")[0]))]
        gs = [v.lstrip("0") or "0" for k, v in words if k == "G"]
        gs = [g[:-2] if g.endswith(".0") else g for g in gs]
        for g in gs:
            if g in ("0", "1", "2", "3"):
                motion = g
            elif g == "90":
                relative = False
            elif g == "91":
                relative = True
            elif g == "93":
                inverse = True
            elif g == "94":
                inverse = False
        if any(g in _G_FORGET for g in gs):
            pos = {}
        axes = {k: float(v) for k, v in words if k in _AXES}
        others = [k for k, _v in words if k not in _AXES and k not in "GFN"]
        new_feed = next((float(v) for k, v in words if k == "F"), None)
        keep = True
        if axes and not relative and motion is not None:
            if (motion == "1" and not has_comment and not others and not inverse and not any(g in _G_FORGET for g in gs)
                    and [g for g in gs if g != "1"] == [] and all(pos.get(k) == v for k, v in axes.items())
                    and (new_feed is None or new_feed == feed)):
                keep = False
            else:
                pos.update(axes)
        elif axes:
            pos = {}  # relatif : position suivie perdue
        if new_feed is not None:
            feed = new_feed
        if keep:
            out.append(line)
    return "".join(out)


#: origine XY nommée comme dans « Dimensions du brut » (fractions de la longueur et de la largeur du brut)
_DATUM_NAMES = {
    (0.0, 1.0): "back left corner", (0.5, 1.0): "middle of the back edge", (1.0, 1.0): "back right corner",
    (0.0, 0.5): "middle of the left edge", (0.5, 0.5): "centre", (1.0, 0.5): "middle of the right edge",
    (0.0, 0.0): "front left corner", (0.5, 0.0): "middle of the front edge", (1.0, 0.0): "front right corner",
}


def zero_reference(bounds):
    """Où prendre le zéro, lu sur le brut placé (le G-code est écrit dans ce repère) : ``(zéro Z, origine XY)``
    en clair pour la fiche."""
    eps = 1e-3
    zmin, zmax = bounds["zmin"], bounds["zmax"]
    if abs(zmax) < eps:
        z = "top of the stock"
    elif abs(zmin) < eps:
        z = "bottom of the stock"
    elif zmin < 0 < zmax:
        z = "%.2f mm above the stock bottom" % -zmin
    elif zmin > 0:
        z = "%.2f mm below the stock bottom" % zmin
    else:
        z = "%.2f mm above the stock top" % -zmax
    dx, dy = -bounds["xmin"], -bounds["ymin"]
    for (fx, fy), name in _DATUM_NAMES.items():
        if abs(dx - fx * bounds["length"]) < eps and abs(dy - fy * bounds["width"]) < eps:
            return z, name + " of the stock"
    return z, "X0 %.2f mm from the left edge, Y0 %.2f mm from the front edge of the stock" % (dx, dy)


def _z_zero_short(job):
    """Zéro Z pour le commentaire du M0 de changement d'outil (court, sans parenthèse), None si autre."""
    from .stock import stock_bounds

    stock = getattr(job, "Stock", None)
    if stock is None or stock.Shape.isNull():
        return None
    bounds = stock_bounds(job)
    z = zero_reference(bounds)[0]
    if z == "bottom of the stock":  # the new tool is touched off on the top: the value to set there (night 7)
        return "on the stock bottom, stock top at Z%.2f" % bounds["zmax"]
    return {"top of the stock": "on the stock top"}.get(z)


def sheet_outputs(job):
    """Ligne « Output » d'une fiche faite sans export (fiche PDF) : le G-code du dernier export du job."""
    import glob

    path = job.PostProcessorOutputFile
    if not path or "%" in path:
        return ["(not exported yet)"]
    if os.path.isfile(path):
        return [path]
    root, ext = os.path.splitext(path)
    parts = sorted(glob.glob(glob.escape(root) + "-*" + ext))  # une section par fichier (``write_gcode``)
    return parts or ["(not exported yet)"]


def flat_comments(gcode):
    """Commentaire sans parenthèse intérieure : un libellé « Contour (copy) » donnait « (Begin operation: Contour
    (copy)) », que GRBL et CNCjs ferment à la première « ) » ; la « ) » restante est lue comme du G-code (error:1,
    programme arrêté). Les parenthèses intérieures deviennent des crochets."""
    starts = gcode.count("\n(") + gcode.startswith("(")
    # FreeCAD 26 : « (Registration holes dowels)) », la « ( » intérieure retirée mais pas la « ) »
    if gcode.count("(") == starts and gcode.count(")") == starts:
        return gcode  # cas courant : une parenthèse par ligne de commentaire, en début de ligne
    out = []
    for line in gcode.splitlines(True):
        body = line.rstrip("\r\n")
        m = _COMMENT_LINE.match(body)
        if m and ("(" in m.group(2) or ")" in m.group(2)):
            line = "%s(%s)%s%s" % (m.group(1), m.group(2).replace("(", "[").replace(")", "]"), m.group(3),
                                   line[len(body):])
        out.append(line)
    return "".join(out)


#: M6 mis en commentaire par le postprocesseur ``grbl`` (GRBL 1.1 refuse M6 : error:20)
_COMMENTED_M6 = re.compile(r"^\s*(?:N\d+\s+)?\(\s*M0?6\s+T(\d+)\s*\)\s*$", re.IGNORECASE)


def tool_change_stops(gcode, z_zero=None):
    """Changement d'outil manuel : le postprocesseur ``grbl`` met M6 en commentaire et le programme enchaînait
    l'opération suivante avec l'outil précédent (fraise plus grosse = entaille). Chaque M6 commenté qui change
    de numéro d'outil devient broche arrêtée (M5) + pause (M0, reprise par Départ cycle ; CNCjs suspend aussi
    l'envoi) ; le premier outil est celui de la fiche ; ``z_zero`` (« on the stock top ») dit où reprendre le
    zéro Z. Retourne ``(gcode, nombre de pauses)``."""
    upper = gcode.upper()
    if "M6" not in upper and "M06" not in upper:
        return gcode, 0  # aucun changement d'outil (programme à un seul outil sans M6 écrit)
    out, stops, current = [], 0, None
    for line in gcode.splitlines(True):
        m = _COMMENTED_M6.match(line)
        if m is None:
            out.append(line)
            continue
        number = int(m.group(1))
        out.append(line)
        if current is not None and number != current:
            again = "set Z zero again " + z_zero if z_zero else "set Z zero again"
            out.append("M5\n(Tool change: load T%d, %s, then resume)\nM0\n" % (number, again))
            stops += 1
        current = number
    return "".join(out), stops


#: marge au-dessus du rayon balayé pour raccourcir une rotation (rayon lu sur des arêtes échantillonnées)
A_TURN_MARGIN_MM = 1.0


def a_turn_limits(machine, job):
    """``(A min, A max, Z sûr)`` pour raccourcir les rotations rapides de A (``a_turn_offsets``), ``None`` si le
    profil ne le permet pas : axe A absent, centre ou plage inconnus, angle ramené à 0..360 par le firmware. Le Z
    sûr est au-dessus du brut balayé autour de l'axe (et du mandrin s'il est renseigné)."""
    from . import indexing

    rot = machine.rotary
    if not rot.present or rot.about != "X" or rot.center_offset_mm is None or rot.min_deg is None \
            or rot.max_deg is None or rot.angle_mode == "wrap_360" or job is None or getattr(job, "Stock", None) is None:
        return None
    cy, cz = (float(v) for v in rot.center_offset_mm)
    radius = indexing.stock_swept_radius(job, cy, cz)
    if rot.chuck_diameter_mm:
        radius = max(radius, 0.5 * float(rot.chuck_diameter_mm))
    if radius <= 0.0:
        return None
    return float(rot.min_deg), float(rot.max_deg), cz + radius + A_TURN_MARGIN_MM


def a_turn_offsets(moves, limits):
    """Décalages (multiples de 360°) à ajouter aux A d'une suite de mouvements ``(rapide, A, Z pendant la
    rotation ou None)`` : chaque rapide qui change A choisit l'angle équivalent le plus proche de l'angle courant
    (une passe ou une opération ne revient plus à l'angle brut du dessin par un tour presque complet), et tous les
    A qui suivent, jusqu'au prochain rapide qui change A, reçoivent le même décalage (même position de la pièce).
    Une entrée ``None`` (retour machine, décalage, palpage, changement de repère) remet le décalage à zéro et
    l'angle courant à inconnu : la suite est écrite comme dans le programme d'origine.

    Le choix n'est fait qu'avec la fraise au-dessus du Z sûr, et si la suite décalée reste dans la plage A du
    profil ; sinon le décalage courant est gardé : la rotation est alors exactement celle du programme d'origine."""
    n = len(moves)
    offsets = [0.0] * n
    if limits is None or not n:
        return offsets
    a_min, a_max, clear_z = limits
    # début de chaque bloc (rapide qui change A) et plage des A du bloc (jusqu'au bloc suivant ou à une remise à zéro)
    starts, ends, prev = [], [], None
    for i, m in enumerate(moves):
        if m is None:
            if len(ends) < len(starts):
                ends.append(i)
            prev = None
            continue
        rapid, a, _z = m
        if rapid and prev is not None and abs(a - prev) > 1e-9:
            if len(ends) < len(starts):
                ends.append(i)
            starts.append(i)
        prev = a
    ends += [n] * (len(starts) - len(ends))
    span = {}
    for i, j in zip(starts, ends):
        block = [m[1] for m in moves[i:j] if m is not None]
        span[i] = (min(block), max(block))
    off, prev_out = 0.0, None
    for i, m in enumerate(moves):
        if m is None:
            off, prev_out = 0.0, None
            continue
        _rapid, a, z = m
        if i in span and z is not None and z > clear_z + 1e-6:
            lo, hi = span[i]
            k_lo = math.ceil((a_min - lo) / 360.0 - 1e-9)  # tours qui gardent tout le bloc dans la plage
            k_hi = math.floor((a_max - hi) / 360.0 + 1e-9)
            if k_lo <= k_hi:
                off = 360.0 * min(max(round((prev_out - a) / 360.0), k_lo), k_hi)
        offsets[i] = off
        prev_out = a + off
    return offsets


_A_WORD = re.compile(r"(A\s*)([-+]?\d*\.?\d+)", re.IGNORECASE)
#: G qui changent le repère ou la position de travail sans rapide suivi : décalage remis à zéro après eux
_RESET_G = (10.0, 28.0, 30.0, 53.0, 92.0)


def shorten_a_rapids(gcode, limits):
    """G-code dont les rotations rapides de A vont à l'angle équivalent le plus proche (``a_turn_offsets``). Rien
    n'est changé si ``limits`` est None, en G91, avec des mots A hors position de travail (G92, G10, G28, G30, G53)
    ou du texte G-code après un commentaire : positions de A non suivies. Après un retour machine, un décalage, un
    palpage ou un changement de repère (G54...), la suite reprend les angles du programme d'origine."""
    if limits is None or not re.search(r"A\s*[-+]?\.?\d", gcode, re.IGNORECASE):
        return gcode
    lines = gcode.splitlines(True)
    moves, where = [], []  # (rapide, A, Z pendant la rotation) ou None (remise à zéro), indice de ligne
    motion, z = None, None
    for idx, raw in enumerate(lines):
        code = re.split(r"[(;]", raw, 1)[0]
        if ("(" in raw or ";" in raw) and _COMMENT.sub("", raw.split(";")[0]).strip() != code.strip():
            return gcode  # mots après ou dans un commentaire : non suivis
        values, gs = {}, []
        for letter, number in _WORD.findall(code):
            letter = letter.upper()
            if letter == "G":
                gs.append(float(number))
            else:
                values[letter] = float(number)
        z_new = values.get("Z", z)
        reset = False
        for g in gs:
            if g in (0.0, 1.0, 2.0, 3.0):
                motion = g
            elif g == 91.0 or (g in _RESET_G and "A" in values):
                return gcode
            elif g in _RESET_G or 38.0 < g < 39.0 or 54.0 <= g < 60.0:
                reset, z_new = True, None  # hauteur de travail et angle A inconnus ensuite
            elif g in (43.1, 49.0):
                z_new = None  # correction de longueur : Z de travail changé sans mouvement
        if reset:
            moves.append(None)
            where.append(idx)
        if "A" in values:
            moves.append((motion == 0.0, values["A"], None if z is None or z_new is None else min(z, z_new)))
            where.append(idx)
        z = z_new
    offsets = a_turn_offsets(moves, limits)
    if not any(offsets):
        return gcode
    for m, off, idx in zip(moves, offsets, where):
        if m is None or not off:
            continue
        raw = lines[idx]
        head, sep, rest = raw.partition("(") if "(" in raw else raw.partition(";")
        found = _A_WORD.search(head)
        decimals = len(found.group(2).split(".")[1]) if "." in found.group(2) else 0
        lines[idx] = head[:found.start(2)] + "%.*f" % (decimals, m[1] + off) + head[found.end(2):] + sep + rest
    return "".join(lines)


def shorten_sections(sections, machine, job):
    """Finalize A rapids and the selected rotary feed mode after post rounding."""
    limits = a_turn_limits(machine, job)
    out = []
    for name, gcode in sections:
        gcode = shorten_a_rapids(gcode, limits)
        if machine.rotary.present and machine.feed_mode_rotary == "G94":
            gcode = mixed_rotary_feed(gcode)
        out.append((name, gcode))
    return out


def limit_rotary_sections(sections, machine):
    """Apply machine limits before the duration-preserving G93/G94 conversion."""
    if not machine.rotary.present or machine.controller != "grbl":
        return sections
    return [(name, limit_rotary_feed(gcode, machine.rotary)) for name, gcode in sections]


def drop_null_moves(sections):
    """Night 7: feed moves (G1) that go nowhere (same X, Y, Z, A as the known position: 1884 in a waterline
    finishing of the figurine) are dropped; every other line is unchanged. In G94 an F written on a dropped line is
    carried to the next feed move without one (the feed is modal). Only plain lines (G1 and axis / F words) with an
    absolute known position are dropped. Returns ``(sections, dropped)``."""
    out, dropped = [], 0
    for name, gcode in sections:
        lines = gcode.splitlines(True)
        keep = []
        pos = dict.fromkeys("XYZA")
        inverse, relative, motion, carry = False, False, None, None
        for raw in lines:
            code = _COMMENT.sub("", raw).split(";")[0]
            words = [(k.upper(), float(v)) for k, v in _WORD.findall(code)]
            values = dict(words)
            gs = [v for k, v in words if k == "G"]
            for g in gs:
                if g in (0, 1, 2, 3):
                    motion = g
                elif g in (93, 94):
                    inverse = g == 93
                elif g in (90, 91):
                    relative = g == 91
            unknown = any(g == int(g) and str(int(g)) in _NOT_POSITION_G for g in gs)
            axes = [k for k in "XYZA" if k in values]
            plain = all(k in "GXYZAF" for k, _v in words) and all(g == 1 for g in gs)
            if (axes and motion == 1 and plain and not relative and not unknown
                    and all(pos[k] is not None and abs(values[k] - pos[k]) < 1e-9 for k in axes)):
                dropped += 1
                if "F" in values and not inverse:
                    carry = values["F"]
                continue
            if carry is not None and axes and motion in (1, 2, 3) and not inverse:
                if "F" not in values:
                    body = raw.rstrip("\r\n")
                    raw = body + " F%s" % _fmt_feed(carry) + raw[len(body):]
                carry = None
            elif "F" in values:
                carry = None
            if unknown or relative:
                pos = dict.fromkeys("XYZA")
            else:
                for k in axes:
                    pos[k] = values[k]
            keep.append(raw)
        out.append((name, "".join(keep)))
    return out, dropped


def _plunge_feeds(job):
    """Tool number -> plunge feed (mm/min) of the job's tool controllers."""
    out = {}
    for tc in getattr(getattr(job, "Tools", None), "Group", []) or []:
        try:
            feed = float(tc.VertFeed.getValueAs("mm/min"))
        except Exception:
            continue
        if feed > 0:
            out[int(tc.ToolNumber)] = min(feed, out.get(int(tc.ToolNumber), feed))
    return out


_TOOL_CHANGE = re.compile(r"\bM0?6\s*T(\d+)|\bT(\d+)\s*M0?6\b", re.IGNORECASE)


def adjust_spindle_and_plunges(sections, machine, job):
    """Night 7 decisions D1 and D2, at export:

    - a spindle speed below the machine minimum is raised to the minimum (never above the maximum);
    - a pure Z descent (G1, G94, X / Y / A unchanged) faster than the tool's plunge feed goes out at the plunge feed
      (FreeCAD 3D surface descends at the cutting feed); the cutting feed is written again on the next move.
    Ramps, XY cuts and inverse-time (G93) moves are left as they are. Returns ``(sections, issues)``."""
    lo, hi = machine.spindle_min_rpm, machine.spindle_max_rpm
    raise_s = lo is not None and lo > 0 and (hi is None or lo <= hi)
    plunges = _plunge_feeds(job)
    raised, slowed = set(), 0
    out = []
    for name, gcode in sections:
        lines = gcode.splitlines(True)
        pos = dict.fromkeys("XYZA")
        feed, inverse, relative, motion, tool, restore = None, False, False, None, None, None
        for idx, raw in enumerate(lines):
            m = _TOOL_CHANGE.search(raw)  # « ( M6 T1 ) » commented by the grbl post counts too
            if m:
                tool = int(m.group(1) or m.group(2))
            code = _COMMENT.sub("", raw).split(";")[0]
            words = [(k.upper(), float(v)) for k, v in _WORD.findall(code)]
            values = dict(words)
            line = raw
            if raise_s and "S" in values and 0 < values["S"] < lo - 1e-9:
                raised.add(values["S"])
                line = _rewrite_code_words(line, {"S": "S%g" % lo})
            gs = [v for k, v in words if k == "G"]
            for g in gs:
                if g in (0, 1, 2, 3):
                    motion = g
                elif g in (93, 94):
                    inverse = g == 93
                    feed = None
                elif g in (90, 91):
                    relative = g == 91
            if any(g == int(g) and str(int(g)) in _NOT_POSITION_G for g in gs):
                pos = dict.fromkeys("XYZA")
                lines[idx] = line
                continue
            axes = [k for k in "XYZA" if k in values]
            if axes and motion in (1, 2, 3) and restore is not None and not inverse:
                if "F" not in values:  # cutting feed again after the plunge
                    line = line.rstrip("\r\n") + " F%s\n" % _fmt_feed(restore)
                    values["F"] = restore
                restore = None
            elif "F" in values or inverse:
                restore = None
            if "F" in values:
                feed = values["F"]
            if (axes and motion == 1 and not inverse and not relative and feed and tool in plunges
                    and "Z" in values and pos["Z"] is not None and values["Z"] < pos["Z"] - 1e-9
                    and all(pos[k] is not None and abs(values[k] - pos[k]) < 1e-9 for k in "XYA" if k in values)
                    and feed > plunges[tool] + 1e-6):
                restore = feed
                plunge = plunges[tool]
                if "F" in values:
                    line = _rewrite_code_words(line, {"F": "F%s" % _fmt_feed(plunge)})
                else:
                    line = line.rstrip("\r\n") + " F%s\n" % _fmt_feed(plunge)
                feed = plunge
                slowed += 1
            for k in axes:
                pos[k] = None if relative else values[k]
            lines[idx] = line
        out.append((name, "".join(lines)))
    issues = []
    if raised:
        issues.append(("warning", Msg("spindle speed {s} rpm below the machine minimum: raised to {m:.0f} rpm",
                                      s=", ".join("%g" % s for s in sorted(raised)), m=lo)))
    if slowed:
        issues.append(("warning", Msg("{n} vertical descent(s) written at the cutting feed: brought down to the tool's plunge feed",
                                      n=slowed)))
    return out, issues


def _fmt_feed(f):
    return ("%.3f" % f).rstrip("0").rstrip(".")


def limit_rotary_feed(gcode, rotary):
    """Retiming only: cap post-rounded G93 A speed and smooth signed block velocities.

    Only when the profile gives both the A max rate ($113) and the A acceleration ($123); otherwise the
    G-code is returned unchanged.

    Junction speeds use forward/backward acceleration envelopes in degrees and seconds.
    Endpoints, reversals, rapids, pauses and non-rotary cuts start/end at rest. The controller
    still plans the physical acceleration; these are conservative nominal block durations.
    """
    code = re.sub(r";[^\r\n]*", "", _COMMENT.sub("", gcode))
    if not re.search(r"G0*93(?:\.0*)?(?![\d.])", code, re.IGNORECASE):
        return gcode
    limits = []
    for field in ("max_feed_deg_min", "acceleration_deg_s2"):
        value = getattr(rotary, field, None)
        if value is None:  # profil sans $113 ou sans $123 : G-code inchangé (décision de l'utilisateur)
            return gcode
        value = float(value)
        if not math.isfinite(value) or value <= 0.:
            raise UserError("A axis speed and acceleration limits must be finite and positive")
        limits.append(value)
    max_rate, accel = limits[0] / 60., limits[1]
    lines = gcode.splitlines(True)
    run = []

    def flush():
        if not run:
            return
        caps = [min(max_rate, abs(da) * f / 60.) for _idx, da, f in run]
        # A reversal has zero junction speed, without changing either endpoint angle.
        speeds = [0.] + [min(caps[i - 1], caps[i]) if run[i - 1][1] * run[i][1] > 0 else 0.
                         for i in range(1, len(run))] + [0.]
        for i, (_idx, da, _f) in enumerate(run):
            speeds[i + 1] = min(speeds[i + 1], math.sqrt(speeds[i] ** 2 + 2. * accel * abs(da)))
        for i in range(len(run) - 1, -1, -1):
            speeds[i] = min(speeds[i], math.sqrt(speeds[i + 1] ** 2 + 2. * accel * abs(run[i][1])))
        for i, (idx, da, old_f) in enumerate(run):
            distance = abs(da)
            total = speeds[i] + speeds[i + 1]
            if total > 0.:
                seconds = 2. * distance / total
            else:
                # Isolated segment: triangular speed profile (peak <= the nominal cap).
                seconds = max(2. * math.sqrt(distance / accel), 2. * distance / caps[i])
            # Grbl read_float keeps eight digits, including the leading zero of F0.x.
            f = math.floor(min(old_f, 60. / seconds) * 1e7) / 1e7
            if f <= 0.:
                raise UserError("rotary G93 feed is below GRBL numeric resolution: check A axis limits and segment length")
            lines[idx] = _rewrite_code_words(lines[idx], {"F": "F%.7f" % f})
        run.clear()

    pos = dict.fromkeys("XYZA")
    inverse, relative, inch, motion = False, False, False, None
    for idx, raw in enumerate(lines):
        words = [(k.upper(), float(v)) for k, v in _WORD.findall(_COMMENT.sub("", raw).split(";")[0])]
        values = dict(words)
        gs = [v for k, v in words if k == "G"]
        for g in gs:
            if g in (0, 1, 2, 3):
                motion = g
            elif g in (93, 94):
                inverse = g == 93
            elif g in (90, 91):
                relative = g == 91
            elif g in (20, 21):
                inch = g == 20
        barrier = any(str(int(g)) in _NOT_POSITION_G or 38 <= g < 39 or 54 <= g <= 59
                      or g in (43.1, 49) for g in gs)
        axes = [k for k in pos if k in values]
        if barrier or not inverse or any(k == "M" and v in (0, 1, 2, 6, 30) for k, v in words) or 4 in gs:
            flush()
        if inverse and axes and motion != 0:
            if barrier or relative or inch or motion != 1 or values.get("F", 0.) <= 0 or any(pos[k] is None for k in axes):
                raise UserError("cannot limit rotary feed: use absolute millimetre linear moves with a known start and an F word")
            da = values.get("A", pos["A"]) - pos["A"] if "A" in axes else 0.
            if da:
                run.append((idx, da, values["F"]))
            elif any(values[k] != pos[k] for k in axes):
                flush()  # a linear-only move holds A stationary
            # A duplicate point carries modal words, but consumes no controller motion time.
        elif axes:
            flush()
        if barrier or relative or inch:
            pos = dict.fromkeys("XYZA")
        else:
            for k in axes:
                pos[k] = values[k]
    flush()
    return "".join(lines)


def limit_g93_plunges(sections, machine):
    """Plongées G93 (Z seul : X, Y et A inchangés, comme les relit ``analyze_gcode``) plus rapides que le maximum Z du
    profil : F réduit à ce maximum, sur les coordonnées arrondies par le post (C154, décision Q6 : plafonner et
    avertir plutôt que refuser l'export). Retourne (sections, avertissements). Hors millimètres absolus : inchangé
    (le contrôle de l'export le signale)."""
    z_max = machine.max_feed_z_mm_min
    if not z_max or z_max <= 0.:
        return sections, []
    count, worst, out = 0, 0., []
    for name, gcode in sections:
        lines = gcode.splitlines(True)
        pos = dict.fromkeys("XYZA")
        inverse, relative, inch, motion = False, False, False, None
        for idx, raw in enumerate(lines):
            words = [(k.upper(), v) for k, v in _WORD.findall(_COMMENT.sub("", raw).split(";")[0])]
            values = dict((k, float(v)) for k, v in words)
            gs = [float(v) for k, v in words if k == "G"]
            for g in gs:
                if g in (0, 1, 2, 3):
                    motion = g
                elif g in (93, 94):
                    inverse = g == 93
                elif g in (90, 91):
                    relative = g == 91
                elif g in (20, 21):
                    inch = g == 20
            barrier = any(str(int(g)) in _NOT_POSITION_G or 38 <= g < 39 for g in gs)
            axes = [k for k in pos if k in values]
            plunge = inverse and motion == 1 and "Z" in values and pos["Z"] is not None and values.get("F", 0.) > 0.
            if plunge and not (barrier or relative or inch) and all(
                    pos[k] is not None and abs(values[k] - pos[k]) < 1e-6 for k in axes if k != "Z"):
                dz = abs(values["Z"] - pos["Z"])
                if dz * values["F"] > z_max + 1e-6:
                    f_txt = dict(words)["F"]
                    decimals = len(f_txt.split(".")[1]) if "." in f_txt else 0
                    f = math.floor(z_max / dz * 10. ** decimals) / 10. ** decimals
                    worst = max(worst, dz * values["F"])
                    count += 1
                    lines[idx] = _rewrite_code_words(raw, {"F": "F%.*f" % (decimals, f)})
            if barrier or relative or inch:
                pos = dict.fromkeys("XYZA")
            else:
                for k in axes:
                    pos[k] = values[k]
        out.append((name, "".join(lines)))
    if not count:
        return sections, []
    return out, [("warning", Msg("{n} inverse-time (G93) plunge(s) at up to {f:.0f} mm/min slowed to the machine Z maximum {m:.0f} mm/min",
                                 n=count, f=worst, m=z_max))]


def mixed_rotary_feed(gcode):
    """Convert generated G93 linear blocks to Grbl_ESP32's mixed mm/degree G94 vector.

    The generator already computes time from surface travel at the cutting radius, including
    Y offsets and the A speed limit. Keep that time: F94 = F93 * norm(delta X,Y,Z,A).
    Work on the post's rounded coordinates, never modulo A, and round F down. Unsupported
    coordinate changes fail closed rather than converting with an invented starting position.
    """
    pos = dict.fromkeys("XYZA")
    inverse, relative, inch, motion = False, False, False, None
    # Grbl forgets F when leaving G93; once G93 is rewritten as G94 the controller would silently reuse the last
    # mixed F, so a feed move before the next F word is refused here, as Grbl refuses it after a real G93.
    feed_defined, last_f = True, None
    out = []
    for raw in gcode.splitlines(True):
        code = _COMMENT.sub("", raw).split(";")[0]  # "(a; b)" is a comment, not the start of one
        words = [(k.upper(), float(v)) for k, v in _WORD.findall(code)]
        values = dict(words)
        gs = [v for k, v in words if k == "G"]
        was_inverse = inverse
        for g in gs:
            if g in (0, 1, 2, 3):
                motion = g
            elif g in (93, 94):
                inverse = g == 93
            elif g in (90, 91):
                relative = g == 91
            elif g in (20, 21):
                inch = g == 20
        if was_inverse and not inverse:
            feed_defined = False
        if "F" in values:
            feed_defined = True
        barrier = any(str(int(g)) in _NOT_POSITION_G or 38 <= g < 39 or 54 <= g <= 59 for g in gs)
        axes = [k for k in pos if k in values]
        if inverse and "F" in values and not (axes and motion != 0):
            raise UserError("cannot convert rotary feed to G94: use absolute millimetre linear moves with a known start and an F word")
        if not inverse and axes and motion in (1, 2, 3) and not feed_defined:
            raise UserError("cannot convert rotary feed to G94: use absolute millimetre linear moves with a known start and an F word")
        if inverse and axes and motion != 0:
            if barrier or relative or inch or motion != 1 or values.get("F", 0.) <= 0 or any(
                    pos[k] is None for k in axes):
                raise UserError("cannot convert rotary feed to G94: use absolute millimetre linear moves with a known start and an F word")
            distance = math.sqrt(sum((values[k] - pos[k]) ** 2 for k in axes))
            if distance < 1e-12:
                # duplicate point after rounding: nothing moves, but keep the block for its modal words (G1...)
                # with the feed already in force rather than an inverse-time value read as mm/min
                f = last_f or values["F"]
            else:
                f = math.floor(distance * values["F"] * 10000.) / 10000.
            if f <= 0:
                raise UserError("rotary G94 feed rounds to zero: increase post precision")
            last_f = f
            # Only replace executable words; comments must remain untouched.
            raw = _rewrite_code_words(raw, {"F": "F%.4f" % f})
        if 93 in gs:
            raw = _rewrite_code_words(raw, {"G93": "G94"})
        out.append(raw)
        if barrier or relative or inch:
            pos = dict.fromkeys("XYZA")
        else:
            for k in axes:
                pos[k] = values[k]
    return "".join(out)


def _rewrite_code_words(line, replacements):
    parts = re.split(r"(\([^)]*\)|;[^\r\n]*)", line)
    for i in range(0, len(parts), 2):
        def replace(m):
            letter, value = m.group(1).upper(), float(m.group(2))
            key = letter + "%g" % value if letter == "G" else letter
            return replacements.get(key, m.group(0))
        parts[i] = _WORD.sub(replace, parts[i])
    return "".join(parts)


def output_path(text, default_dir):
    """Fichier d'export saisi : un chemin absolu est gardé tel quel, un nom relatif va dans ``default_dir``.
    Refusé avant le post-traitement s'il ne peut pas être un fichier : deux chemins collés par une saisie au
    milieu du champ (« C:\\Users\\damoC:\\Users\\damou\\...\\astra-s3.ncu\\astra-s3.nc », Astra C032 : [Errno 22])."""
    path = os.path.expanduser((text or "").strip().strip('"').strip())
    if not path:
        raise UserError("choose the output file of the G-code")
    if not os.path.isabs(path):
        path = os.path.join(default_dir, path)
    path = os.path.normpath(path)
    rest = os.path.splitdrive(path)[1]
    if os.name == "nt" and any(c in rest for c in ':<>"|?*'):
        raise UserError("invalid output file: {path} (a Windows path cannot contain : < > | ? * after the drive letter)", path=path)
    if os.path.isdir(path):
        raise UserError("the output file is a folder: {path} (add a file name)", path=path)
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        raise UserError("the folder of the output file does not exist: {folder}", folder=folder)
    return path


def write_gcode(sections, path):
    """Écrit les sections dans ``path`` (plusieurs sections -> suffixes)."""
    written = []
    if len(sections) == 1:
        with open(path, "w", encoding="utf-8", newline="\n") as fp:
            fp.write(sections[0][1])
        written.append(path)
    else:
        root, ext = os.path.splitext(path)
        for idx, (name, gcode) in enumerate(sections):
            safe = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name)) or str(idx)
            p = "%s-%s%s" % (root, safe, ext)
            with open(p, "w", encoding="utf-8", newline="\n") as fp:
                fp.write(gcode)
            written.append(p)
    return written


#: G dont les mots d'axe ne sont pas une position de travail : G10 / G92 (décalages), G28 / G30 (point
#: intermédiaire, souvent en G91), G53 (repère machine)
_NOT_POSITION_G = ("10", "28", "30", "53", "92")
_AXES = frozenset("XYZABC")
#: (lettre, nombre écrit) -> code normalisé (« G01 » -> « G1 », « G38.20 » -> « G38.2 »)
_CODES = {}


#: plan d'arc -> (axe 1, axe 2, mot de centre 1, mot de centre 2)
_ARC_PLANES = {"17": ("X", "Y", "I", "J"), "18": ("Z", "X", "K", "I"), "19": ("Y", "Z", "J", "K")}


def _arc_error(pos, values, plane):
    """Écart (mm) qui fait refuser l'arc par GRBL 1.1, 0 s'il est accepté, ``None`` si la position de départ est
    inconnue. Règles de ``gc_execute_line`` : centre I/J/K, rayons de début et de fin à 0,005 mm et 0,1 % près
    (ou 0,5 mm), error:33 ; rayon R plus petit que la demi-corde, error:34 ; ni centre ni rayon, error:35."""
    a, b, ia, ib = _ARC_PLANES[plane]
    if pos[a] is None or pos[b] is None:
        return None
    sa, sb = pos[a], pos[b]
    ea, eb = values.get(a, sa), values.get(b, sb)
    if "R" in values:
        half = 0.5 * ((ea - sa) ** 2 + (eb - sb) ** 2) ** 0.5
        return half - abs(values["R"]) if half > abs(values["R"]) + 1e-9 else 0.0
    if ia not in values and ib not in values:
        return float("inf")
    ca, cb = sa + values.get(ia, 0.0), sb + values.get(ib, 0.0)
    r_start = ((sa - ca) ** 2 + (sb - cb) ** 2) ** 0.5
    r_end = ((ea - ca) ** 2 + (eb - cb) ** 2) ** 0.5
    delta = abs(r_end - r_start)
    return delta if delta > 0.5 or (delta > 0.005 and delta > 0.001 * r_end) else 0.0


def analyze_gcode(text):
    """Analyse statique d'un G-code : codes, axes, unités, repères, enveloppe, lignes."""
    codes = set()
    axes = set()
    bbox = {}
    units = None
    fixtures = set()
    lines = 0
    tool_changes = 0
    pauses = 0  # M0 (changements d'outil manuels)
    max_feed = 0.0
    max_feed_z = 0.0  # avance des plongées (G1 en Z seul), comparée à l'avance maximale Z du profil
    feed = None  # dernier F en G94 (modal)
    spindle = set()
    motion = None  # mode de déplacement modal (G0 / G1 / G2 / G3)
    a_feed_lines = 0  # lignes où A change pendant un mouvement de coupe hors G93 (avance ambiguë)
    a_positions = []  # valeurs successives de A (positionnements)
    inverse_time = False  # G93 actif (4e axe continu : F = 1 / durée du mouvement en minutes)
    a_wrap_lines = 0  # coupes avec A en G93 (enroulement)
    g93_missing_f = 0  # mouvements de coupe en G93 sans mot F (interdit : F n'est pas modal en G93)
    g93_arcs = 0  # arcs en G93 (non produits par CAM2027, non contrôlés)
    max_a_rate = 0.0  # vitesse angulaire maximale de A en G93 (deg/min)
    max_a_step = 0.0  # plus grand changement de A dans un seul mouvement de coupe (deg)
    max_feed_g93 = 0.0  # vitesse réelle X/Y/Z des coupes G93 (mm/min) : distance XYZ × F
    max_feed_z_g93 = 0.0  # vitesse réelle des plongées G93 (X et Y inchangés, mm/min)
    a_current = None
    relative = False  # G91 : positions inconnues (palpage relatif), hors enveloppe
    plane = "17"
    pos = {"X": None, "Y": None, "Z": None}  # position de travail courante (None : inconnue)
    bad_arcs = 0  # arcs refusés par GRBL 1.1 (error:33 / 34 / 35)
    feed_defined = False  # avance définie en G94 (GRBL : error:22 sinon ; perdue en passant de G93 à G94)
    undefined_feed = 0
    spindle_on = False
    program_end = False  # M2 / M30 rencontré
    speed = None  # dernier mot S (modal)
    cut_spindle_off = 0  # coupes broche arrêtée (avant M3, après M5, S0)
    max_arc_error = 0.0
    bad_lines = 0  # lignes avec autre chose que des mots G-code hors commentaires
    long_lines = 0  # lignes de plus de GRBL_LINE_MAX caractères hors espaces (GRBL 1.1 : error:11)
    fs = []  # mots F de la ligne
    for raw in text.splitlines():
        if ";" in raw:
            raw = raw.split(";")[0]
        if "(" in raw:
            raw = _COMMENT.sub("", raw)
        line = raw.strip()
        if not line:
            continue
        lines += 1
        if not _WORDS_ONLY.match(line):
            bad_lines += 1
        if len(line) > GRBL_LINE_MAX and len(line) - line.count(" ") > GRBL_LINE_MAX:
            long_lines += 1
        words = _WORD.findall(line)
        not_position = False  # mots d'axe qui ne sont pas une position de travail (décalages, repère machine, palpage)
        was_inverse = inverse_time
        values = {}  # un seul passage sur les mots : dernière valeur de chaque lettre
        gm = []  # codes G / M de la ligne, dans l'ordre
        coords = []  # mots d'axe (lettre, valeur), dans l'ordre
        for letter, number in words:
            letter = letter.upper()
            v = values[letter] = float(number)
            if letter in _AXES:
                coords.append((letter, v))
            elif letter == "G" or letter == "M":
                code = _CODES.get((letter, number))
                if code is None:
                    code = _CODES[(letter, number)] = letter + (number.rstrip("0").rstrip(".") if "." in number
                                                                else str(int(v)))
                gm.append(code)
                if letter == "G":
                    g = str(int(v)) if v.is_integer() else code[1:]
                    if g in ("0", "1", "2", "3"):
                        motion = code
                    elif g == "93":
                        inverse_time = True
                    elif g == "94":
                        inverse_time = False
                    elif g == "91":
                        relative = True
                    elif g == "90":
                        relative = False
                    elif g in ("17", "18", "19"):
                        plane = g
                    elif g in _NOT_POSITION_G or g.startswith("38."):
                        not_position = g
            elif letter == "F":
                fs.append(v)
            elif letter == "S":
                spindle.add(v)
                speed = v
        has_axis = "X" in values or "Y" in values or "Z" in values or "A" in values or "B" in values or "C" in values
        cutting = motion in ("G1", "G2", "G3")
        if was_inverse and not inverse_time:
            feed_defined = "F" in values
        elif "F" in values and not inverse_time:
            feed_defined = True
        if cutting and not inverse_time and not not_position and not feed_defined and has_axis:
            undefined_feed += 1
        if motion in ("G2", "G3") and not inverse_time and not relative and not not_position and (
                "X" in values or "Y" in values or "Z" in values or "I" in values or "J" in values or "K" in values
                or "R" in values):
            err = _arc_error(pos, values, plane)
            if err is not None and err > 0.0:
                bad_arcs += 1
                if err != float("inf"):  # arc sans centre : compté, sans écart
                    max_arc_error = max(max_arc_error, err)
        if inverse_time and cutting and has_axis:
            if "F" not in values:
                g93_missing_f += 1
            if motion in ("G2", "G3"):
                g93_arcs += 1
            elif "F" in values and not not_position:
                # F = 1 / durée (min) : la vitesse des axes linéaires est leur distance × F (G91 : distance écrite)
                d = [values[a] - (0.0 if relative else pos[a]) for a in "XYZ"
                     if a in values and (relative or pos[a] is not None)]
                if relative:
                    max_feed_g93 = max(max_feed_g93, sum(v * v for v in d) ** 0.5 * values["F"])
                elif all(a not in values or pos[a] is not None for a in "XYZ"):
                    max_feed_g93 = max(max_feed_g93, sum(v * v for v in d) ** 0.5 * values["F"])
                    # plongée : X, Y et A inchangés (Z qui suit la surface pendant que A tourne n'en est pas une)
                    if "Z" in values and all(a not in values or abs(values[a] - pos[a]) < 1e-6 for a in "XY") and (
                            "A" not in values or (a_current is not None and abs(values["A"] - a_current) < 1e-6)):
                        max_feed_z_g93 = max(max_feed_z_g93, abs(values["Z"] - pos["Z"]) * values["F"])
        mixed_feed = None
        if "A" in values:
            a_value = values["A"]
            if cutting:
                if a_current is not None:
                    max_a_step = max(max_a_step, abs(a_value - a_current))
                if inverse_time:
                    a_wrap_lines += 1
                    if a_current is not None and "F" in values:
                        max_a_rate = max(max_a_rate, abs(a_value - a_current) * values["F"])
                else:
                    a_feed_lines += 1
                    if a_current is not None and not relative and not not_position and all(
                            pos[k] is not None for k in "XYZ" if k in values):
                        da = abs(a_value - a_current)
                        linear = math.sqrt(sum((values[k] - pos[k]) ** 2 for k in "XYZ" if k in values))
                        length = math.hypot(linear, da)
                        f = values.get("F", feed) or 0.
                        if da > 1e-9 and length > 0:
                            mixed_feed = f * linear / length
                            max_a_rate = max(max_a_rate, f * da / length)
            else:
                a_positions.append(a_value)
            a_current = a_value
        for code in gm:
            codes.add(code)
            if code == "G20":
                units = "inch"
            elif code == "G21":
                units = "mm"
            elif code in ("G54", "G55", "G56", "G57", "G58", "G59"):
                fixtures.add(code)
            elif code == "M6":
                tool_changes += 1
            elif code == "M0":
                pauses += 1
            elif code in ("M3", "M4"):
                spindle_on, program_end = True, False
            elif code == "M5":
                spindle_on = False
            elif code in ("M2", "M30"):
                spindle_on, program_end = False, True
        if cutting and has_axis and not not_position and not (spindle_on and speed):
            cut_spindle_off += 1
        for letter, v in coords:
            axes.add(letter)
            if relative or not_position:
                continue
            span = bbox.get(letter)
            if span is None:
                bbox[letter] = (v, v)
            elif v < span[0]:
                bbox[letter] = (v, span[1])
            elif v > span[1]:
                bbox[letter] = (span[0], v)
        if fs and not inverse_time:  # en G93, F n'est pas une vitesse en mm/min
            max_feed = max(max_feed, max(fs) if mixed_feed is None else mixed_feed)
            feed = fs[-1]
        elif mixed_feed is not None:
            max_feed = max(max_feed, mixed_feed)
        if motion == "G1" and "Z" in values and feed and not inverse_time and not relative and not not_position \
                and (pos["Z"] is None or abs(values["Z"] - pos["Z"]) >= 1e-6) and all(
a not in values or (pos[a] is not None and abs(values[a] - pos[a]) < 1e-6) for a in "XY"):
            # plongée : X et Y absents ou répétés (le post grbl écrit « G1 X82.121 Y62.121 Z6 F600 »)
            max_feed_z = max(max_feed_z, feed if mixed_feed is None else mixed_feed)
        del fs[:]
        for axis in "XYZ":
            if axis not in values:
                continue
            if not_position in ("92", "10"):  # G92 / G10 L20 : la position courante prend cette valeur
                pos[axis] = values[axis] if (not_position == "92" or values.get("L") == 20) else None
            elif not_position:  # G28 / G30 / G53 / palpage : position de travail inconnue ensuite
                pos[axis] = None
            elif relative:
                pos[axis] = None if pos[axis] is None else pos[axis] + values[axis]
            else:
                pos[axis] = values[axis]
    return {
        "lines": lines,
        "codes": sorted(codes),
        "axes": sorted(axes),
        "units": units,
        "fixtures": sorted(fixtures),
        "bbox": bbox,
        "tool_changes": tool_changes,
        "pauses": pauses,
        "max_feed": max_feed,
        "max_feed_z": max_feed_z,
        "max_feed_g93": max_feed_g93,
        "max_feed_z_g93": max_feed_z_g93,
        "spindle_speeds": sorted(spindle),
        "a_feed_lines": a_feed_lines,
        "a_positions": a_positions,
        "a_wrap_lines": a_wrap_lines,
        "g93_missing_f": g93_missing_f,
        "g93_arcs": g93_arcs,
        "max_a_rate": max_a_rate,
        "max_a_step": max_a_step,
        "bad_arcs": bad_arcs,
        "cut_spindle_off": cut_spindle_off,
        "bad_lines": bad_lines,
        "long_lines": long_lines,
        "undefined_feed": undefined_feed,
        "spindle_on_at_end": spindle_on,
        "program_end": program_end,
        "max_arc_error": max_arc_error,
        "ends_in_g93": inverse_time,
        "probe": __import__("cam2027.project.probe", fromlist=["analyze"]).analyze(text),
    }


def verify(analysis, machine, stock_bounds=None):
    """Compare l'analyse au profil machine. Retourne une liste de (niveau, message).

    niveau : ``"error"``, ``"warning"`` ou ``"unverifiable"`` ; message : ``Msg`` (anglais, traduit à l'affichage).
    """
    issues = []
    if analysis["units"] != "mm":
        issues.append(("error", Msg("G-code units are not millimetres (no G21 found)") if analysis["units"] is None
                       else Msg("G-code units are inches (G20)")))
    allowed = ALLOWED_BY_CONTROLLER.get(machine.controller)
    if allowed is None:
        issues.append(("unverifiable", Msg("controller {c!r}: no allowed-code list, commands not checked",
                                           c=machine.controller)))
    else:
        if machine.controller == "grbl" and "mist" in (machine.coolant_options or []):
            allowed = allowed | {"M7"}
        bad = [c for c in analysis["codes"] if c not in allowed]
        if bad and machine.controller == "grbl" and any(c in ("G73", "G81", "G82", "G83") for c in bad):
            # refactored_grbl écrit les cycles de perçage tels quels sans --translate_drill (grbl les traduit)
            issues.append(("error", Msg("commands not supported by {c}: {codes} (drilling cycles: choose the grbl post-processor, or add --translate_drill to the post arguments)",
                                        c=machine.controller, codes=", ".join(bad))))
        elif bad:
            issues.append(("error", Msg("commands not supported by {c}: {codes}", c=machine.controller,
                                        codes=", ".join(bad))))
    rot = [a for a in analysis["axes"] if a in ("A", "B", "C")]
    if rot and not machine.rotary.present:
        issues.append(("error", Msg("rotary axis words {words} present but the machine has no rotary axis",
                                    words=", ".join(rot))))
    if "B" in rot or "C" in rot:
        issues.append(("error", Msg("B/C words present: only A (about X) is supported")))
    if "A" in rot and machine.rotary.present:
        issues.extend(_verify_rotary(analysis, machine))
    if analysis.get("g93_missing_f"):
        issues.append(("error", Msg("{n} inverse-time (G93) move(s) without an F word", n=analysis["g93_missing_f"])))
    if analysis.get("g93_arcs"):
        issues.append(("error", Msg("{n} arc(s) in inverse-time mode (G93): not checked, not supported",
                                    n=analysis["g93_arcs"])))
    if analysis.get("cut_spindle_off"):
        issues.append(("error", Msg("{n} cutting move(s) with the spindle stopped (before M3, after M5 or at S0)",
                                    n=analysis["cut_spindle_off"])))
    if analysis.get("long_lines") and machine.controller == "grbl":
        issues.append(("error", Msg("{n} line(s) longer than {m} characters (GRBL 1.1 error:11): lower the post precision",
                                    n=analysis["long_lines"], m=GRBL_LINE_MAX)))
    if analysis.get("bad_lines"):
        issues.append(("error", Msg("{n} line(s) with text that is not G-code words outside comments (GRBL error:1 or error:2)",
                                    n=analysis["bad_lines"])))
    if analysis.get("bad_arcs"):
        issues.append(("error", Msg("{n} arc(s) that GRBL rejects (error:33 to 35): end point off the circle by up to {d:.3f} mm, or no centre, or radius too small",
                                    n=analysis["bad_arcs"], d=analysis["max_arc_error"])))
    if analysis.get("undefined_feed"):
        issues.append(("error", Msg("{n} cutting move(s) without a feed rate (GRBL error:22; after G93 -> G94 the feed must be given again)",
                                    n=analysis["undefined_feed"])))
    if analysis.get("spindle_on_at_end"):
        issues.append(("warning", Msg("the spindle is still running at the end of the program (no M5)")))
    if analysis.get("lines") and not analysis.get("program_end", True):
        issues.append(("warning", Msg("no program end (M2 / M30): the controller keeps the last modal state")))
    if analysis.get("ends_in_g93"):
        issues.append(("error", Msg("the program ends in inverse-time mode (G93): G94 missing")))
    for axis, attr in (("X", "travel_x_mm"), ("Y", "travel_y_mm"), ("Z", "travel_z_mm")):
        travel = getattr(machine, attr)
        span = analysis["bbox"].get(axis)
        if span is None:
            continue
        if travel is None:
            issues.append(("unverifiable", Msg("{axis} travel unknown: envelope {lo:.2f}..{hi:.2f} mm not checked",
                                               axis=axis, lo=span[0], hi=span[1])))
        elif span[1] - span[0] > travel + 1e-6:
            issues.append(("error", Msg("{axis} envelope ({size:.2f} mm) exceeds travel ({travel:.2f} mm)",
                                        axis=axis, size=span[1] - span[0], travel=travel)))
    g93_feed = analysis.get("max_feed_g93", 0.0)
    if machine.max_feed_xy_mm_min is None:
        if analysis["max_feed"] or not g93_feed:  # programme tout en G93 : pas de « F0 non vérifiée »
            issues.append(("unverifiable", Msg("max feed unknown: F{f:.0f} not checked", f=analysis["max_feed"])))
        if g93_feed:
            issues.append(("unverifiable", Msg("max feed unknown: inverse-time (G93) moves up to {f:.0f} mm/min along X/Y/Z not checked",
                                               f=g93_feed)))
    else:
        if analysis["max_feed"] > machine.max_feed_xy_mm_min:
            issues.append(("error", Msg("feed F{f:.0f} exceeds machine maximum {m:.0f}", f=analysis["max_feed"],
                                        m=machine.max_feed_xy_mm_min)))
        if g93_feed > machine.max_feed_xy_mm_min + 1e-6:
            issues.append(("error", Msg("inverse-time (G93) moves reach {f:.0f} mm/min along X/Y/Z, above the machine maximum {m:.0f}",
                                        f=g93_feed, m=machine.max_feed_xy_mm_min)))
    if machine.max_feed_z_mm_min is not None and analysis.get("max_feed_z", 0.0) > machine.max_feed_z_mm_min:
        issues.append(("error", Msg("plunge feed F{f:.0f} exceeds machine Z maximum {m:.0f}", f=analysis["max_feed_z"],
                                    m=machine.max_feed_z_mm_min)))
    if machine.max_feed_z_mm_min is not None and analysis.get("max_feed_z_g93", 0.0) > machine.max_feed_z_mm_min + 1e-6:
        issues.append(("error", Msg("inverse-time (G93) plunges reach {f:.0f} mm/min, above the machine Z maximum {m:.0f}",
                                    f=analysis["max_feed_z_g93"], m=machine.max_feed_z_mm_min)))
    bad_range = machine.spindle_range_error()
    if bad_range:  # une seule erreur nommant la plage, pas un « au-dessus du maximum » par opération
        issues.append(("error", Msg("spindle range inconsistent in the machine profile: minimum {lo:.0f} > maximum {hi:.0f} rpm, correct it",
                                    lo=bad_range[0], hi=bad_range[1])))
    elif analysis["spindle_speeds"]:
        smax = max(analysis["spindle_speeds"])
        smin = min(s for s in analysis["spindle_speeds"] if s > 0) if any(s > 0 for s in analysis["spindle_speeds"]) else 0
        if machine.spindle_max_rpm is None or machine.spindle_min_rpm is None:
            issues.append(("unverifiable", Msg("spindle range unknown: S{lo:.0f}..S{hi:.0f} not checked", lo=smin, hi=smax)))
        else:
            if smax > machine.spindle_max_rpm:
                issues.append(("error", Msg("spindle S{s:.0f} above maximum {m:.0f}", s=smax, m=machine.spindle_max_rpm)))
            if 0 < smin < machine.spindle_min_rpm:
                issues.append(("error", Msg("spindle S{s:.0f} below minimum {m:.0f}", s=smin, m=machine.spindle_min_rpm)))
    if stock_bounds is not None:
        z = analysis["bbox"].get("Z")
        if z is not None and z[0] < stock_bounds["zmin"] - 1e-6:
            issues.append(("warning", Msg("Z goes {d:.2f} mm below the stock bottom", d=stock_bounds["zmin"] - z[0])))
    if not analysis["fixtures"]:
        issues.append(("warning", Msg("no work coordinate system (G54...) in the output")))
    from . import probe as probemod

    issues.extend(probemod.verify(analysis, machine))
    issues.extend(probemod.origin_issues(analysis, machine, stock_bounds))
    return issues


def _is_active(op):
    """Même règle que les postprocesseurs : ``Active`` de l'opération ou, à défaut, de sa base (habillage)."""
    import Path.Base.Util as PathUtil

    return PathUtil.opProperty(op, "Active") is not False


def has_active_machining(operations):
    """Au moins une opération active qui usine (les positionnements A seuls ne coupent rien)."""
    from . import indexing

    return any(_is_active(op) for op in operations if not indexing.is_index_op(op))


def exported_records(project):
    """Opérations du programme, dans l'ordre du job : ``([(libellé, enregistrement), ...] actives, [libellés
    désactivés])``. Clé du registre = opération sous les habillages ; entrées sans opération (supprimée dans
    l'arbre FreeCAD) et positionnements A sans outil ignorés."""
    from . import dressups

    reg = project.registry
    active, inactive = [], []
    for op in project.operations():
        base = dressups.base_operation(op)
        rec = reg.get(base.Name)
        if rec is None or not rec.get("assembly_id"):
            continue
        if _is_active(op):
            active.append((base.Label, rec))
        else:
            inactive.append(base.Label)
    return active, inactive


def tool_number_issues(project):
    """Deux outils différents sous le même numéro T dans les opérations actives : rien dans le G-code ne les
    distingue, le programme ne s'arrête donc pas pour changer d'outil (bibliothèque de démarrage T1..T8 et
    import Fusion T1..T11 dans la même bibliothèque). Liste de (niveau, message)."""
    lib = project.library
    by_number = {}
    for label, rec in exported_records(project)[0]:
        try:
            asm = lib.assembly(rec["assembly_id"])
            tool = lib.tool(asm.tool_id)
        except KeyError:
            continue
        by_number.setdefault(asm.output.tool_number, {}).setdefault(tool.id, (tool, []))[1].append(label)
    # chaque fraise avec son diamètre et ses opérations [C135] : deux copies d'un outil modifié ont le même nom
    return [("error", Msg("T{n} is used by several tools ({tools}): the program would not stop to change the tool. Give each tool its own number.",
                          n=n, tools="; ".join(sorted("%s Ø%.4g mm: %s" % (tool.name, tool.geometry.diameter,
                                                                          ", ".join(labels))
                                                      for tool, labels in tools.values()))))
            for n, tools in sorted(by_number.items()) if len(tools) > 1]


def _verify_rotary(analysis, machine):
    """Contrôles 4e axe : A en rapide (3+1) ou en coupe seulement en temps inverse G93 (continu), plage,
    vitesse angulaire, firmware."""
    rot = machine.rotary
    issues = []
    if rot.about != "X":
        issues.append(("error", Msg("rotary axis declared about {a}: only A about X is supported", a=rot.about)))
    if analysis.get("a_feed_lines") and machine.feed_mode_rotary != "G94":
        issues.append(("error", Msg("A changes during {n} cutting move(s) outside inverse-time mode (G93): the feed of a simultaneous X/Z/A move is ambiguous",
                                    n=analysis["a_feed_lines"])))
    if analysis.get("max_a_step", 0.0) > MAX_A_STEP_DEG:
        issues.append(("error", Msg("A jumps by {d:.1f} deg in a single cutting move: the part would spin during the cut",
                                    d=analysis["max_a_step"])))
    if analysis.get("a_wrap_lines") or analysis.get("a_feed_lines"):
        if rot.max_feed_deg_min is None:
            issues.append(("unverifiable", Msg("A axis max feed unknown: rotation up to {r:.0f} deg/min not checked",
                                               r=analysis["max_a_rate"])))
        elif analysis["max_a_rate"] > rot.max_feed_deg_min + 1e-6:
            issues.append(("error", Msg("A rotation {r:.0f} deg/min exceeds the A axis maximum {m:.0f} deg/min",
                                        r=analysis["max_a_rate"], m=rot.max_feed_deg_min)))
    lo, hi = analysis["bbox"].get("A", (None, None))
    if rot.min_deg is None or rot.max_deg is None:
        issues.append(("unverifiable", Msg("A range unknown: A{lo:.3f}..A{hi:.3f} not checked", lo=lo, hi=hi)))
    elif lo < rot.min_deg - 1e-6 or hi > rot.max_deg + 1e-6:
        issues.append(("error", Msg("A{lo:.3f}..A{hi:.3f} outside the A range {a:.3f}..{b:.3f} deg", lo=lo, hi=hi,
                                    a=rot.min_deg, b=rot.max_deg)))
    if machine.controller == "grbl":
        issues.append(("warning", Msg("standard GRBL 1.1 has no A axis: a 4-axis firmware (grblHAL, GRBL 4-axis fork) is required")))
    if rot.positive_direction is None:
        issues.append(("unverifiable", Msg("A positive direction not set in the machine profile")))
    return issues


def prep_sheet(project, sections, analysis, issues, out_paths):
    """Fiche de préparation (Markdown) : outils, brut, origine, post, contrôles."""
    job = project.job
    lib = project.library
    lines = []
    lines.append("# Setup sheet — %s" % project.doc.Label)
    lines.append("")
    lines.append("- Date: %s" % datetime.datetime.now().replace(microsecond=0).isoformat())
    lines.append("- Fraiz %s on FreeCAD %s" % (project.app_version, compat.freecad_version_string()))
    lines.append("- Machine: %s (controller: %s)" % (project.machine.name, project.machine.controller))
    lines.append("- Post processor: %s %s" % (job.PostProcessor, job.PostProcessorArgs))
    lines.append("- Output: %s" % ", ".join(out_paths))
    lines.append("- Work coordinate systems: %s" % ", ".join(job.Fixtures))
    sb = project.stock_bounds()
    z_zero, xy_origin = zero_reference(sb)
    lines.append("- Z zero: %s" % z_zero)
    lines.append("- XY origin: %s" % xy_origin)
    lines.append("- Stock: %.2f x %.2f x %.2f mm, X %.2f..%.2f, Y %.2f..%.2f, Z %.2f..%.2f"
                 % (sb["length"], sb["width"], sb["height"], sb["xmin"], sb["xmax"], sb["ymin"], sb["ymax"],
                    sb["zmin"], sb["zmax"]))
    lines.append("")
    lines.append("## Tools")
    lines.append("")
    lines.append("| T | Assembly | Tool | Type | D (mm) | Flutes | Stickout (mm) | Holder | Change |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    seen = set()
    records, inactive = exported_records(project)
    for _label, rec in records:
        asm = lib.assembly(rec["assembly_id"])
        if asm.id in seen:
            continue
        seen.add(asm.id)
        tool = lib.tool(asm.tool_id)
        holder = lib.holder(asm.holder_id).name if asm.holder_id else "-"
        lines.append("| %d | %s | %s | %s | %.3f | %d | %.1f | %s | %s |" % (
            asm.output.tool_number, asm.name, tool.name, tool.type_label(), tool.geometry.diameter,
            tool.flute_count, asm.stickout or 0.0, holder, "manual" if asm.output.manual_tool_change else "auto"))
    lines.append("")
    lines.append("## Operations")
    lines.append("")
    lines.append("| # | Operation | Strategy | T | Preset | Spindle (rpm) | Feed (mm/min) | Plunge (mm/min) |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for idx, (label, rec) in enumerate(records, 1):
        asm = lib.assembly(rec["assembly_id"])
        v = rec["values"]
        lines.append("| %d | %s | %s | %d | %s | %.0f | %.0f | %.0f |" % (
            idx, label, rec["kind"], asm.output.tool_number, v["preset_name"],
            v["spindle_rpm"], v["feed_mm_min"], v["plunge_feed_mm_min"]))
    if inactive:
        lines.append("")
        lines.append("Not in the G-code (inactive): %s" % ", ".join(inactive))
    lines.append("")
    try:
        lines.extend(timing_lines(project)[0])
    except Exception as exc:  # l'estimation ne bloque jamais l'export
        lines.extend(["## Estimated machining time", "", "- not estimated: %s" % exc, ""])
    lines.append("## G-code analysis")
    lines.append("")
    lines.append("- Lines: %d, units: %s, axes: %s" % (analysis["lines"], analysis["units"], " ".join(analysis["axes"])))
    lines.append("- Codes: %s" % " ".join(analysis["codes"]))
    for axis in ("X", "Y", "Z", "A"):
        if axis in analysis["bbox"]:
            lo, hi = analysis["bbox"][axis]
            lines.append("- %s: %.3f .. %.3f" % (axis, lo, hi))
    g93_feed = analysis.get("max_feed_g93", 0.0)
    feeds = ["F%.0f" % analysis["max_feed"]] if analysis["max_feed"] or not g93_feed else []  # pas de « F0 » en G93
    if g93_feed:
        feeds.append("inverse-time (G93) moves up to %.0f mm/min along X/Y/Z" % g93_feed)
    lines.append("- Max feed: %s, spindle: %s, tool changes (M6): %d, pauses (M0): %d" % (
        ", ".join(feeds),
        ", ".join("S%.0f" % s for s in analysis["spindle_speeds"]), analysis["tool_changes"],
        analysis.get("pauses", 0)))
    lines.append("")
    lines.extend(rotary_setup_lines(project.machine, analysis))
    lines.append("## Checks")
    lines.append("")
    if not issues:
        lines.append("- no issue found (checks limited to the items listed in the documentation)")
    for level, msg in issues:
        lines.append("- [%s] %s" % (level.upper(), msg))
    lines.append("")
    missing = project.machine.unknown_fields()
    if missing:
        lines.append("Machine data still to fill in: %s" % ", ".join(missing))
    lines.append("")
    return "\n".join(lines)


def rotary_setup_lines(machine, analysis):
    """Section « A axis » de la fiche (programme avec des mots A sur une machine à axe A) : où sont Y0 / Z0, ce
    qu'est A0, le sens, le mode d'avance, la plage et la vitesse de A face au profil, le firmware."""
    rot = machine.rotary
    if not rot.present or "A" not in analysis["axes"]:
        return []
    lines = ["## A axis", ""]
    if rot.center_offset_mm is None:
        lines.append("- A axis centre: not set in the machine profile")
    else:
        cy, cz = (float(v) for v in rot.center_offset_mm)
        if abs(cy) < 1e-9 and abs(cz) < 1e-9:
            lines.append("- Y0 and Z0 on the A axis (rotation centre of the machine profile)")
        else:
            lines.append("- A axis at Y %.3f, Z %.3f of the work coordinates (machine profile)" % (cy, cz))
    lines.append("- A0: the part as modelled; an unrolled drawing has its Y0 on top (towards +Z)")
    lines.append("- A positive direction: %s" % {
        "right_hand": "right-hand rule about +X (A = angle)",
        "left_hand": "left-hand rule about +X (A = -angle)"}.get(rot.positive_direction, "not set in the machine profile"))
    if analysis.get("a_wrap_lines"):
        lines.append("- Feed mode: moves with A in inverse time (G93), back to G94 afterwards")
    elif analysis.get("a_feed_lines"):
        lines.append("- Feed mode: G94 mixed X/Y/Z mm + A degrees; F corrected to preserve surface travel time")
    else:
        lines.append("- Feed mode: A positioned by rapid moves only (indexed 3+1)")
    lo, hi = analysis["bbox"].get("A", (0.0, 0.0))
    limits = ("A%.3f .. A%.3f" % (rot.min_deg, rot.max_deg) if rot.min_deg is not None and rot.max_deg is not None
              else "not set")
    lines.append("- A range used: A%.3f .. A%.3f (machine profile: %s)" % (lo, hi, limits))
    if analysis.get("max_a_rate"):
        lines.append("- A rotation while cutting: up to %.0f deg/min (machine profile: %s)" % (
            analysis.get("max_a_rate", 0.0), ("%.0f deg/min" % rot.max_feed_deg_min) if rot.max_feed_deg_min
            else "not set"))
    if machine.controller == "grbl":
        lines.append("- Firmware: a 4-axis firmware is required (standard GRBL 1.1 has no A axis)")
    lines.append("")
    return lines


def timing_lines(project):
    """Section « temps estimé » de la fiche (accélération du profil machine, voir ``timing``)."""
    from . import timing

    est = timing.estimate(project)
    lines = ["## Estimated machining time", ""]
    lines.append("- Total: %s (feed and rapid moves with acceleration %g mm/s², rapids at %g mm/min; tool changes not counted)"
                 % (timing.format_duration(est["total"]), est["acceleration"], est["rapid"]))
    lines.append("- Without acceleration (length / feed): %s" % timing.format_duration(est["without_accel"]))
    if est["assumed"]:
        lines.append("- Assumed (machine profile to fill in): %s" % ", ".join(est["assumed"]))
    lines.append("")
    lines.append("| Operation | Time |")
    lines.append("|---|---|")
    for label, t in est["operations"]:
        lines.append("| %s | %s |" % (label, timing.format_duration(t)))
    lines.append("")
    return lines, est


def write_pdf(markdown_text, path, title=""):
    """Fiche de préparation en PDF (A4) depuis le texte Markdown de ``prep_sheet`` : ``QTextDocument`` et
    ``QPdfWriter`` de Qt, sans dépendance. Exige une application Qt (interface) ; retourne le chemin."""
    try:
        from PySide6 import QtCore, QtGui
    except ImportError:  # pragma: no cover - FreeCAD 1.0 (Qt 5)
        from PySide2 import QtCore, QtGui
    if QtCore.QCoreApplication.instance() is None or not isinstance(QtCore.QCoreApplication.instance(), QtGui.QGuiApplication):
        raise RuntimeError("PDF setup sheet: a Qt GUI application is required")
    writer = QtGui.QPdfWriter(path)
    writer.setPageSize(QtGui.QPageSize(QtGui.QPageSize.A4))
    writer.setResolution(150)
    writer.setTitle(title or "Fraiz setup sheet")
    writer.setCreator("Fraiz")
    doc = QtGui.QTextDocument()
    font = doc.defaultFont()
    font.setPointSizeF(9.0)
    doc.setDefaultFont(font)
    doc.setMarkdown(markdown_text)
    # tableaux Markdown : bordures et marges (setMarkdown ne lit pas la feuille de style)
    for frame in doc.rootFrame().childFrames():
        if isinstance(frame, QtGui.QTextTable):
            tf = frame.format()
            tf.setBorder(0.5)
            tf.setCellPadding(3)
            tf.setCellSpacing(0)
            frame.setFormat(tf)
    if hasattr(doc, "print_"):
        doc.print_(writer)
    else:  # pragma: no cover
        doc.print(writer)
    return path


def _rapid_hit_only(last):
    """Rapide dans la matière noté seulement dans l'état du contrôle (contrôle rotatif : aucun événement)."""
    return not any(e[0] in ("rapid", "undrilled") for e in last["events"]) and last.get("status", {}).get("rapids") == "collision"


def export_summary(project, analysis, issues):
    """Récapitulatif avant export : liste de ``(libellé, valeur, niveau, paramètres)``.

    Niveau : ``ok`` / ``info`` / ``warning`` / ``unverifiable`` / ``error``. Les libellés sont
    en anglais (traduits par l'interface, ``valeur`` est un gabarit ``str.format`` sur ``paramètres``). Rien n'est présenté comme vérifié s'il ne l'a pas été :
    les contrôles non exécutés gardent leur niveau « non vérifiable ».
    """
    from .operations import COMPUTE_STATES

    job = project.job
    machine = project.machine
    rows = [
        ("Machine", "%s (%s)" % (machine.name, machine.controller), "info"),
        ("Post processor", "%s %s" % (job.PostProcessor, job.PostProcessorArgs or ""), "info"),
        ("Units", analysis.get("units") or "?", "ok" if analysis.get("units") == "mm" else "warning"),
        ("Work offsets", " ".join(analysis.get("fixtures") or []) or "none", "ok" if analysis.get("fixtures") else "warning"),
        ("Axes used", " ".join(analysis.get("axes") or []), "info"),
    ]
    for op in project.operations():
        state = project.operation_state(op)
        label, level = COMPUTE_STATES[state]
        rows.append(("Operation: %s" % op.Label, label, {"ok": "ok", "muted": "info", "todo": "warning",
                                                       "stale": "warning", "warning": "warning",
                                                       "error": "error"}.get(level, "info")))
    counts = {}
    for lvl, _msg in issues:
        counts[lvl] = counts.get(lvl, 0) + 1
    if counts.get("error"):
        rows.append(("Checks", "{n} blocking", "error", {"n": counts["error"]}))
    elif counts.get("unverifiable") or counts.get("warning"):
        rows.append(("Checks", "{w} warning(s), {u} not verifiable", "unverifiable",
                     {"w": counts.get("warning", 0), "u": counts.get("unverifiable", 0)}))
    else:
        rows.append(("Checks", "no issue among the checks performed", "ok"))
    last = project.last_check() if hasattr(project, "last_check") else None
    if last is None or last.get("fingerprint") != project._paths_fingerprint():
        rows.append(("Material and collision check", "not run for these toolpaths (Simulate > Material and collision check)",
                     "unverifiable"))
    elif last["events"] or (last["gouge_max"] > last["tolerance"]) or _rapid_hit_only(last):
        rows.append(("Material and collision check", "{n} problem(s) found", "error",
                     {"n": len(last["events"]) + (1 if last["gouge_max"] > last["tolerance"] else 0)
                      + (1 if _rapid_hit_only(last) else 0)}))
    elif last.get("not_run"):
        rows.append(("Material and collision check", "Verification incomplete: not simulated: {ops}", "warning",
                     {"ops": ", ".join(last["not_run"])}))
    elif last.get("status", {}).get("rapids") == "not_checked":
        # C219: no simulated operation, even if the empty check has no collision event.
        rows.append(("Material and collision check", "Verification incomplete: No operation simulated", "warning"))
    elif last.get("rotary") is None:  # contrôle enregistré avant que sa portée le soit
        rows.append(("Material and collision check", "done: no gouge or collision found", "ok"))
    elif last["rotary"]:
        rows.append(("Material and collision check", "done: no gouge or collision found (radius map around the A axis)",
                     "ok"))
    else:
        rows.append(("Material and collision check", "done: no gouge or collision found (height map, 3 axes)", "ok"))
    return [r if len(r) == 4 else r + ({},) for r in rows]
