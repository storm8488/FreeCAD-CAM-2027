# SPDX-License-Identifier: LGPL-2.1-or-later
"""Palpage de l'origine (Fusion *Probe WCS*) : surface Z, coin, centre de trou, en G-code GRBL.

Le programme commence à la position où l'opérateur a amené le palpeur (au-dessus de la pièce, près du coin
pour un coin, dans le trou pour un centre de trou) ; tous les déplacements avant que l'axe soit connu sont
relatifs (G91). Chaque contact (``G38.2``, alarme GRBL si rien n'est touché sur la course) fixe un axe du
repère de travail : ``G10 L20 P<n>`` (repère G54..G59 enregistré) ou ``G92`` (décalage temporaire), en tenant
compte du rayon de la pointe et de l'épaisseur de la plaque de touche. Broche arrêtée (M5) avant de palper.

GRBL n'a ni variables ni calculs : le centre d'un trou ne peut pas être la moyenne de deux contacts. Le centre
est donc fixé par un contact par axe et le diamètre nominal du trou. Un contact X pris hors de l'axe Y du trou
touche la paroi plus près du centre (départ à 3 mm de l'axe d'un trou Ø10, pointe Ø2 : 1,4 mm d'erreur) : le
programme fait donc deux passes X puis Y, la seconde partant presque centrée (erreur < 0,01 mm pour un départ
jusqu'à 3 mm du centre dans ce trou ; au-delà, le retour en G0 au premier centre trouvé frôle la paroi), plus la
moitié de l'écart de diamètre.

Coin extérieur : le palpeur part de ``inset`` mm à l'intérieur des deux bords (± ``clearance``) ; la descente à
côté du bord est un palpage ``G38.3`` (pas un rapide) : si la pièce est dessous (départ trop loin du bord), il
s'arrête dessus et le palpage latéral suivant part en alarme GRBL au lieu d'écraser le palpeur.

Profil machine (``MachineProfile.probe``) : ``present``, ``tip_diameter_mm``, ``plate_thickness_mm``,
``feed_mm_min``, ``travel_mm`` (course de recherche), ``tool_number``. ``verify`` refuse un programme qui
palpe sur un profil sans palpeur, broche en marche ou sans avance.
"""

import re

from ..i18n import Msg, UserError

MODES = ("z", "corner", "hole", "inner_corner")
#: coin -> (sens X vers l'extérieur, sens Y vers l'extérieur) ; « front » = Y min, « left » = X min. Coin
#: intérieur (poche, butée d'un montage) : « front-left » = coin X min / Y min de la poche, palpé de l'intérieur
CORNERS = {"front-left": (-1, -1), "front-right": (1, -1), "back-left": (-1, 1), "back-right": (1, 1)}
WCS = ("G54", "G55", "G56", "G57", "G58", "G59")
DEFAULTS = {"feed_mm_min": 100.0, "travel_mm": 25.0, "plate_thickness_mm": 0.0, "tool_number": 99}
PREFIX = "CAM2027Probe"
KIND = "probe"


class ProbeError(UserError):
    pass


def settings(machine):
    """Réglages du palpeur du profil, complétés des valeurs par défaut ; ``None`` si le profil n'a pas de palpeur."""
    p = dict(getattr(machine, "probe", None) or {})
    if not p.get("present"):
        return None
    for k, v in DEFAULTS.items():
        if p.get(k) is None:
            p[k] = v
    return p


def _f(v):
    return ("%.3f" % v).rstrip("0").rstrip(".") if abs(v) >= 5e-4 else "0"


def probe_gcode(machine, mode, corner="front-left", hole_diameter=None, inset=10.0, clearance=5.0, depth=3.0,
                retract=2.0, wcs="G54", offset_mode="G10", stock=None):
    """Lignes de G-code du palpage ``mode`` (« z », « corner », « hole ») ; voir le docstring du module.

    ``stock`` : limites du brut dans le repère du job (``Project.stock_bounds``). La surface touchée est le dessus
    du brut et le coin palpé est un coin du brut : les valeurs posées sont celles du programme (dessus du brut à
    Z12 pour un job dont l'origine est en bas : Z = 12 + plaque, pas Z = plaque, qui décalait toutes les coupes de
    12 mm ; nuit 7). Sans ``stock`` : dessus du brut à Z0 et coin en X0 Y0 (comme avant). Le centre de trou et le
    coin intérieur posent toujours 0 sur le trou / les parois : l'origine du job doit y être."""
    p = settings(machine)
    if p is None:
        raise ProbeError("The machine profile has no probe: enter the tip diameter in Machining > Probe the origin.")
    if mode not in MODES:
        raise ProbeError("Unknown probing mode: {m}", m=mode)
    if wcs not in WCS:
        raise ProbeError("Unknown work offset: {w}", w=wcs)
    if offset_mode not in ("G10", "G92"):
        raise ProbeError("Unknown offset mode: {m}", m=offset_mode)
    tip = p.get("tip_diameter_mm")
    if mode != "z" and not tip:
        raise ProbeError("Probe tip diameter unknown: enter it in the machine profile.")
    r = 0.5 * float(tip or 0.0)
    feed, travel, plate = float(p["feed_mm_min"]), float(p["travel_mm"]), float(p["plate_thickness_mm"])
    index = WCS.index(wcs) + 1
    top = float(stock["zmax"]) if stock else 0.0  # dessus du brut, où la plaque de touche est posée

    def setaxis(axis, value):
        if offset_mode == "G92":
            return "G92 %s%s" % (axis, _f(value))
        return "G10 L20 P%d %s%s" % (index, axis, _f(value))

    out = ["(Fraiz probe origin: %s%s)" % (mode, " " + corner if mode in ("corner", "inner_corner") else ""),
           "M5", "G21", "G90", wcs]
    if mode == "z":
        out += ["G91", "G38.2 Z-%s F%s" % (_f(travel), _f(feed)), setaxis("Z", top + plate), "G0 Z%s" % _f(retract),
                "G90"]
        return out
    if mode == "hole":
        if not hole_diameter or float(hole_diameter) <= 2 * r:
            raise ProbeError("The hole must be wider than the probe tip.")
        half = 0.5 * float(hole_diameter)
        # deux passes : la seconde part du centre trouvé par la première (voir le docstring du module)
        for last in (False, True):
            out += ["G91", "G38.2 X%s F%s" % (_f(half + clearance), _f(feed)), setaxis("X", half - r),
                    "G90", "G0 X0",
                    "G91", "G38.2 Y%s F%s" % (_f(half + clearance), _f(feed)), setaxis("Y", half - r),
                    "G90", "G0 X0 Y0" if last else "G0 Y0"]
        return out
    if corner not in CORNERS:
        raise ProbeError("Unknown corner: {c}", c=corner)
    sx, sy = CORNERS[corner]
    if mode == "inner_corner":
        # palpeur déjà descendu dans la poche à ``inset`` des deux parois : X puis Y vers les parois, Z non touché ;
        # retour au départ (le centre du palpeur ne peut pas aller au coin : il toucherait les deux parois)
        reach = inset + clearance
        out += ["G91",
                "G38.2 X%s F%s" % (_f(sx * reach), _f(feed)), setaxis("X", -sx * r),
                "G0 X%s" % _f(-sx * clearance),
                "G90", "G0 X%s" % _f(-sx * inset),
                "G91",
                "G38.2 Y%s F%s" % (_f(sy * reach), _f(feed)), setaxis("Y", -sy * r),
                "G0 Y%s" % _f(-sy * clearance),
                "G90", "G0 X%s Y%s" % (_f(-sx * inset), _f(-sy * inset))]
        return out
    down = retract + depth
    # bords du brut touchés au coin (sx, sy : côté extérieur), dans le repère du job
    ex = (float(stock["xmax"]) if sx > 0 else float(stock["xmin"])) if stock else 0.0
    ey = (float(stock["ymax"]) if sy > 0 else float(stock["ymin"])) if stock else 0.0
    # plage de départ : la descente passe à côté du bord et le contact latéral l'atteint
    out[0] = "(Fraiz probe origin: %s %s, start %s to %s mm inside both edges)" % (
        mode, corner, _f(max(0.0, inset - clearance - r)), _f(inset + clearance))
    out += ["G91",
            "G38.2 Z-%s F%s" % (_f(travel), _f(feed)), setaxis("Z", top + plate), "G0 Z%s" % _f(retract),
            # X : hors de la pièce, descente sous le dessus, contact vers la pièce
            "G0 X%s" % _f(sx * (inset + r + clearance)), "G38.3 Z-%s F%s" % (_f(down), _f(feed)),
            "G38.2 X%s F%s" % (_f(-sx * (2 * clearance + r)), _f(feed)), setaxis("X", ex + sx * r),
            "G0 X%s" % _f(sx * clearance), "G0 Z%s" % _f(down),
            "G90", "G0 X%s" % _f(ex - sx * inset),
            "G91",
            "G0 Y%s" % _f(sy * (inset + r + clearance)), "G38.3 Z-%s F%s" % (_f(down), _f(feed)),
            "G38.2 Y%s F%s" % (_f(-sy * (2 * clearance + r)), _f(feed)), setaxis("Y", ey + sy * r),
            "G0 Y%s" % _f(sy * clearance), "G0 Z%s" % _f(down),
            "G90", "G0 X%s Y%s" % (_f(ex), _f(ey))]
    return out


# -- vérification à l'export -------------------------------------------------------------------------------

_WORD = re.compile(r"([A-Za-z])\s*([-+]?\d*\.?\d+)")


def analyze(text):
    """Palpages d'un G-code : nombre, sans avance, broche en marche, G10 mal formés, courses (mode relatif)."""
    count = no_feed = spindle_on = bad_g10 = 0
    upper = text.upper()
    if "G38" not in upper and "G10" not in upper:  # programme sans palpage : pas de seconde passe (400 000 lignes : 1 s)
        return {"count": 0, "no_feed": 0, "spindle_on": 0, "bad_g10": 0, "max_travel": 0.0, "sets": []}
    feed = None
    mode = None  # « (Fraiz probe origin: z / corner ...) » : quel palpage pose les G10 qui suivent
    last_dir = {}  # axe -> sens du dernier palpage G38.2 (+1 / -1)
    sets = []  # (mode, axe, valeur posée, sens du palpage)
    spindle = False
    max_travel = 0.0
    relative = False
    for raw in text.splitlines():
        m = re.search(r"\(Fraiz probe origin: (\w+)", raw)
        if m:
            mode, last_dir = m.group(1), {}
        line = re.sub(r"\(.*?\)", "", raw.split(";")[0]).strip().upper()
        if not line:
            continue
        words = _WORD.findall(line)
        gs = [n for letter, n in words if letter == "G"]
        if "91" in gs:
            relative = True
        if "90" in gs:
            relative = False
        for letter, n in words:
            if letter == "M" and n in ("3", "4", "03", "04"):
                spindle = True
            elif letter == "M" and n in ("5", "05", "2", "30"):
                spindle = False
            elif letter == "F":
                feed = float(n)
        if any(g.startswith("38.") for g in gs):
            count += 1
            if feed is None:
                no_feed += 1
            if spindle:
                spindle_on += 1
            for letter, n in words:
                if letter in "XYZ" and relative and float(n) != 0.0:
                    last_dir[letter] = 1 if float(n) > 0 else -1
            if relative and any(abs(float(g) - 38.2) < 1e-9 for g in gs):  # course = recherche en Z ; latéraux et descente G38.3 : longueurs de Fraiz
                max_travel = max([max_travel] + [abs(float(n)) for letter, n in words if letter == "Z"])
        if "10" in gs:
            ls = [float(n) for letter, n in words if letter == "L"]
            ps = [float(n) for letter, n in words if letter == "P"]
            if not ls or ls[0] not in (2.0, 20.0) or not ps or ps[0] not in (1, 2, 3, 4, 5, 6):
                bad_g10 += 1
            elif ls[0] == 20.0:
                for letter, n in words:
                    if letter in "XYZ" and letter in last_dir:
                        sets.append((mode, letter, float(n), last_dir[letter]))
    return {"count": count, "no_feed": no_feed, "spindle_on": spindle_on, "bad_g10": bad_g10,
            "max_travel": max_travel, "sets": sets}


def origin_issues(analysis, machine, stock):
    """Garde-fou (nuit 7) : un palpage Z ou de coin qui pose l'origine ailleurs que là où le programme l'a.
    Avertissement (pas une erreur : les anciens tests exportent de tels programmes ; décision de l'utilisateur à venir).

    La plaque de touche est posée sur le dessus du brut : la valeur Z posée doit être le Z du dessus du brut dans le
    repère du job + l'épaisseur de la plaque (Z10 posé sur un job dont le dessus est à Z12 : toutes les coupes 12 mm
    trop haut). Coin : le centre de la pointe s'arrête à un rayon à l'extérieur du bord touché du brut. Alerte
    avec le décalage ; centre de trou et coin intérieur non contrôlés (le trou / les parois ne sont pas
    connus). Niveau avertissement : voir la ligne ci-dessous."""
    a = (analysis or {}).get("probe") or {}
    p = settings(machine)
    if not stock or p is None or not a.get("sets"):
        return []
    plate = float(p.get("plate_thickness_mm") or 0.0)
    r = 0.5 * float(p.get("tip_diameter_mm") or 0.0)
    issues = []
    for mode, axis, value, direction in a["sets"]:
        if mode not in ("z", "corner"):
            continue
        if axis == "Z":
            expected = float(stock["zmax"]) + plate
        elif mode == "corner":
            low, high = float(stock[axis.lower() + "min"]), float(stock[axis.lower() + "max"])
            expected = high + r if direction < 0 else low - r  # palpage vers -X : bord X maxi touché
        else:
            continue
        if abs(value - expected) > 0.01:
            issues.append(("warning", Msg("the job origin is not on the probed surface: {axis} offset of {d:.2f} mm (probing sets {axis}{v:.3f}, the program has {axis}{e:.3f} there): put the job origin on the probed surface (stock top, stock corner) or probe again",  # noqa: E501
                                        axis=axis, d=abs(expected - value), v=value, e=expected)))
    return issues


def verify(analysis, machine):
    """Contrôles du palpage (liste de (niveau, message)) ; rien si le programme ne palpe pas."""
    a = analysis.get("probe") or {}
    if not a.get("count"):
        if a.get("bad_g10"):
            return [("error", Msg("{n} G10 line(s) without L2/L20 and P1..P6", n=a["bad_g10"]))]
        return []
    issues = []
    p = settings(machine)
    if p is None:
        issues.append(("error", Msg("{n} probing move(s) (G38.2) but the machine profile has no probe", n=a["count"])))
    else:
        if not p.get("tip_diameter_mm"):
            issues.append(("unverifiable", Msg("probe tip diameter unknown: probed X / Y origins not checked")))
        if a.get("max_travel", 0.0) > float(p["travel_mm"]) + 1e-6:
            issues.append(("warning", Msg("probing move of {d:.1f} mm longer than the probe travel {t:.1f} mm",
                                          d=a["max_travel"], t=float(p["travel_mm"]))))
    if a.get("spindle_on"):
        issues.append(("error", Msg("{n} probing move(s) with the spindle running", n=a["spindle_on"])))
    if a.get("no_feed"):
        issues.append(("error", Msg("{n} probing move(s) without a feed rate", n=a["no_feed"])))
    if a.get("bad_g10"):
        issues.append(("error", Msg("{n} G10 line(s) without L2/L20 and P1..P6", n=a["bad_g10"])))
    return issues


# -- opération dans le projet ------------------------------------------------------------------------------


def is_probe_op(obj):
    return obj.Name.startswith(PREFIX)


def probe_tool(proj):
    """(assemblage, outil, préréglage) du palpeur dans l'instantané du projet, créés au besoin : la fiche de
    préparation et le registre les traitent comme un outil (« Touch probe », T du profil, broche arrêtée)."""
    from . import docobjects
    from ..tools.model import ToolDefinition, ToolAssembly, CuttingPreset

    p = settings(proj.machine)
    tip = float(p.get("tip_diameter_mm") or 2.0)
    number = int(p["tool_number"])
    lib = proj.library
    for asm in lib.assemblies.values():
        tool = lib.tools.get(asm.tool_id)
        if (tool is not None and tool.name == "Touch probe" and asm.output.tool_number == number
                and abs(tool.geometry.diameter - tip) < 1e-6):
            return asm, tool, tool.presets[0]
    tool = lib.add_tool(ToolDefinition("Touch probe", "endmill", dict(diameter=tip, shank_diameter=6.0,
                                                                      overall_length=50.0, flute_length=5.0),
                                       flute_count=1))
    tool.add_preset(CuttingPreset("Probing", usage="general", material="any", spindle_rpm=0,
                                  feed_mm_min=float(p["feed_mm_min"]), plunge_feed_mm_min=float(p["feed_mm_min"])))
    asm = lib.add_assembly(ToolAssembly("T%d Touch probe" % number, tool.id, None, stickout=40.0,
                                        output={"tool_number": number, "manual_tool_change": True}))
    docobjects.ProjectInfo.set_json(proj.info, "LibrarySnapshot", lib.snapshot())
    proj._library = None
    lib = proj.library
    tool = lib.tools[tool.id]
    asm = [a for a in lib.assemblies.values() if a.tool_id == tool.id][0]
    return asm, tool, tool.presets[0]


def add_probe(proj, mode, label=None, **kw):
    """Opération « Palper l'origine » (FreeCAD *Custom*, G-code ci-dessus) placée en tête du programme ;
    contrôleur d'outil du palpeur (numéro du profil, broche arrêtée). Retourne l'opération."""
    import FreeCAD
    import Path.Op.Custom as Custom
    from ..i18n import tr
    from ..tools import bridge
    from . import wrap as wrapmod

    # sans G20 / G21 : FreeCAD les efface en relisant un parcours enregistré (29 commandes, 28 après réouverture) ;
    # le postprocesseur écrit G21 en tête du programme
    kw.setdefault("stock", proj.stock_bounds() if proj.has_job else None)  # valeurs du repère du job
    lines = [l for l in probe_gcode(proj.machine, mode, **kw) if l not in ("G20", "G21")]
    job = proj.job
    asm, tool, preset = probe_tool(proj)
    values = preset.resolve(tool)
    toolbit, _w = bridge.create_toolbit(proj.doc, tool, label="%s (T%d)" % (tool.name, asm.output.tool_number))
    tc, _ = bridge.create_tool_controller(proj.doc, asm, tool, values, toolbit=toolbit, label="TC: probe")
    tc.SpindleSpeed = 0.0
    if "None" in tc.getEnumerationsOfProperty("SpindleDir"):
        tc.SpindleDir = "None"
    job.Proxy.addToolController(tc)
    previous = FreeCAD.ActiveDocument
    FreeCAD.setActiveDocument(proj.doc.Name)
    try:
        op = Custom.Create(PREFIX, parentJob=job)
    finally:
        if previous is not None and previous.Name != proj.doc.Name:
            FreeCAD.setActiveDocument(previous.Name)
    # sans parenthèses : FreeCAD met le libellé en commentaire du parcours, « (Probe the origin (corner)) » est
    # relu autrement à la réouverture (et fermé à la première « ) » par GRBL)
    label = label or tr("Probe the origin: {mode}", mode=tr(MODE_LABELS[mode]).split(" (")[0])
    op.Label = label.replace("(", "[").replace(")", "]")
    op.ToolController = tc
    if "Source" in op.PropertiesList:
        op.Source = "Text"
    op.Gcode = wrapmod.path_gcode(lines)  # F en unité interne de Path (mm/s)
    reg = proj.registry
    reg[op.Name] = {"kind": KIND, "label": op.Label, "order": -1, "assembly_id": asm.id, "tool_id": tool.id,
                    "holder_id": None, "preset_id": preset.id, "values": values, "tool_controller": tc.Name,
                    "toolbit": toolbit.Name, "params": dict({k: v for k, v in kw.items() if k != "stock"}, mode=mode), "ignored_params": [], "warnings": [],
                    "index_deg": None}
    proj._save_registry(reg)
    proj.move_operation_to(op, 0)
    proj.doc.recompute()
    return op


MODE_LABELS = {"z": "Z surface", "corner": "corner", "hole": "hole centre", "inner_corner": "inner corner (probe lowered into the pocket, 10 mm from both walls)"}
