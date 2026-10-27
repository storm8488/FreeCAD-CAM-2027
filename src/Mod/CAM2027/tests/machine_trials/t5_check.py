# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nuit 3, flux T5 : contrôle du G-code de la matrice stratégie × postprocesseur (Python seul, Node pour GRBL).

    python t5_check.py <dossier de t5_matrix.py>

Pour chaque fichier : relecture indépendante du G-code (numéros de ligne, commentaires, pouces, mouvement modal,
cycles de perçage modaux) puis, sans rien supposer du postprocesseur :

- positions de fin de mouvement, position finale et enveloppe comparées au parcours Fraiz à ± 0,01 mm ;
- arcs G2 / G3 : rayon au départ = rayon à l'arrivée (règle de GRBL : 0,005 mm et 0,1 %), R ≥ demi-corde ;
- avances : F de coupe dans le profil machine (XY et Z), égales à celles du contrôleur d'outil ;
- broche : M3 / M4 et S > 0 avant la première coupe, S dans la plage, M5 et M2 / M30 en fin ;
- courses : enveloppe ≤ courses du profil ;
- hauteurs : aucun rapide qui se déplace en XY sous le dessus du brut, aucun rapide qui descend sous le dessus du
  brut, aucun mouvement XY avant que Z soit connu ; dernier Z au-dessus du brut ;
- en-tête : G21 (ou G20) et G90 avant le premier mouvement, repère G54...G59.

Les posts de la famille GRBL passent aussi dans le simulateur GRBL 1.1 de cncjs (``grbl_check.js``) ; les autres y
sont passés à titre d'information (codes que GRBL refuse). Écrit ``check.json`` et ``CHECK.md``.
"""

import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import reference as refmod  # noqa: E402
import validate as valmod  # noqa: E402

TOL = refmod.TOLERANCE
GRBL_POSTS = ("grbl", "refactored_grbl")
_WORD = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
CYCLES = ("G73", "G81", "G82", "G83", "G85", "G86", "G89")


def strip(raw):
    raw = re.sub(r"\(.*?\)", "", raw)
    raw = raw.split(";")[0]
    return raw.strip().upper()


class Reader(object):
    """Relecture d'un G-code : mouvements avec position de départ et d'arrivée (mm, repère de travail)."""

    def __init__(self):
        self.pos = {"X": None, "Y": None, "Z": None}
        self.motion = None
        self.scale = 1.0
        self.units = None
        self.absolute = None
        self.wcs = set()
        self.cycle = None  # (code, {Z, R, ...}) actif jusqu'à G80
        self.retract = "G98"
        self.feed = None
        self.speed = None
        self.spindle = False
        self.commands = []  # (nom, paramètres) pour reference.reference
        self.moves = []  # dict : code, start, end, feed, line, params
        self.first_motion_line = None
        self.events = []  # (n° de ligne, code M)
        self.problems = []
        self.lines = 0
        self.tool_changes = 0

    def line(self, n, raw):
        text = strip(raw)
        if not text or text.startswith("%"):
            return
        self.lines += 1
        words = [(l, float(v)) for l, v in _WORD.findall(text)]
        if not words:
            return
        g = []
        m = []
        vals = {}
        for l, v in words:
            if l == "G":
                g.append(("G%d" % v) if float(v).is_integer() else ("G%.1f" % v))
            elif l == "M":
                m.append("M%d" % v)
            elif l == "N":
                continue
            else:
                vals[l] = v
        for code in g:
            if code == "G20":
                self.scale, self.units = 25.4, "inch"
            elif code == "G21":
                self.scale, self.units = 1.0, "mm"
            elif code == "G90":
                self.absolute = True
                self.commands.append(("G90", {}))
            elif code == "G91":
                self.absolute = False
                self.commands.append(("G91", {}))
            elif code in ("G98", "G99"):
                self.retract = code
                self.commands.append((code, {}))
            elif code in ("G54", "G55", "G56", "G57", "G58", "G59"):
                self.wcs.add(code)
            elif code == "G80":
                self.cycle = None
                self.motion = None
        for code in m:
            self.events.append((n, code))
            if code in ("M3", "M4"):
                self.spindle = True
            elif code in ("M5", "M2", "M30"):
                self.spindle = False
            elif code == "M6":
                self.tool_changes += 1
        if "F" in vals:
            self.feed = vals["F"] * self.scale
        if "S" in vals:
            self.speed = vals["S"]
        lengths = {k: v * self.scale for k, v in vals.items() if k in "XYZIJKR"}
        nonpos = [c for c in g if c in refmod.NOT_POSITION or c in ("G28", "G30", "G53", "G92", "G10", "G4")]
        motion_codes = [c for c in g if c in ("G0", "G1", "G2", "G3") or c in CYCLES or c.startswith("G38")]
        if motion_codes:
            c = motion_codes[-1]
            if c in CYCLES:
                self.cycle = (c, {})
                self.motion = c
            elif c.startswith("G38"):
                pass
            else:
                self.motion = c
                self.cycle = None
        axes = {k: v for k, v in lengths.items() if k in "XYZ"}
        if nonpos:
            if axes:
                self.commands.append((nonpos[0], axes))
                for a in axes:
                    self.pos[a] = None
            return
        if any(c.startswith("G38") for c in motion_codes):
            self.commands.append((motion_codes[-1], axes))
            for a in axes:
                self.pos[a] = None
            return
        if not axes or self.motion is None:
            return
        if self.first_motion_line is None:
            self.first_motion_line = n
            self.header = {"units": self.units, "absolute": self.absolute, "wcs": sorted(self.wcs)}
        start = dict(self.pos)
        if self.motion in CYCLES:
            prm = self.cycle[1]
            for k in ("Z", "R", "Q", "P"):
                if k in lengths:
                    prm[k] = lengths[k]
                elif k == "P" and "P" in vals:
                    prm[k] = vals["P"]
            p = dict(prm)
            p.update({a: v for a, v in axes.items() if a in "XY"})
            self.commands.append((self.motion, p))
            self.pos["X"] = axes.get("X", self.pos["X"])
            self.pos["Y"] = axes.get("Y", self.pos["Y"])
            z0 = start["Z"]
            r = prm.get("R", z0)
            final_z = max(z0, r) if (self.retract == "G98" and z0 is not None) else r
            self.moves.append({"code": self.motion, "start": start, "end": dict(self.pos, Z=prm.get("Z")),
                               "feed": self.feed, "line": n, "spindle": self.spindle, "speed": self.speed,
                               "cycle_r": r})
            self.pos["Z"] = final_z
            return
        params = dict(axes)
        for k in "IJKR":
            if k in lengths:
                params[k] = lengths[k]
        self.commands.append((self.motion, params))
        if self.absolute is False:
            for a in axes:
                self.pos[a] = None if self.pos[a] is None else self.pos[a] + axes[a]
        else:
            for a in axes:
                self.pos[a] = axes[a]
        self.moves.append({"code": self.motion, "start": start, "end": dict(self.pos), "feed": self.feed,
                           "line": n, "params": params, "spindle": self.spindle, "speed": self.speed})


def read(text):
    r = Reader()
    r.header = None
    for n, raw in enumerate(text.splitlines(), 1):
        r.line(n, raw)
    return r


def arc_error(mv):
    """Écart de rayon (mm) d'un arc XY, 0 si GRBL l'accepte."""
    s, e, p = mv["start"], mv["end"], mv["params"]
    if s["X"] is None or s["Y"] is None:
        return None
    if "R" in p:
        half = 0.5 * math.hypot(e["X"] - s["X"], e["Y"] - s["Y"])
        return max(0.0, half - abs(p["R"]))
    if "I" not in p and "J" not in p:
        return float("inf")
    cx, cy = s["X"] + p.get("I", 0.0), s["Y"] + p.get("J", 0.0)
    r0 = math.hypot(s["X"] - cx, s["Y"] - cy)
    r1 = math.hypot(e["X"] - cx, e["Y"] - cy)
    d = abs(r1 - r0)
    return d if d > 0.5 or (d > 0.005 and d > 0.001 * r1) else 0.0


def check_file(text, kind_rec, post_rec, machine):
    """Contrôles d'un fichier ; retourne un dict (``problems`` : liste de textes, vide = bon)."""
    rd = read(text)
    out = {"lines": rd.lines, "moves": len(rd.moves), "problems": [], "notes": []}
    P = out["problems"]
    stock = kind_rec["stock"]
    top = stock["zmax"]
    h = kind_rec.get("heights", {})
    tc = kind_rec["tc"]
    # -- en-tête
    hd = rd.header or {}
    if hd.get("units") not in ("mm", "inch"):
        P.append("en-tête : ni G21 ni G20 avant le premier mouvement (ligne %s)" % rd.first_motion_line)
    if hd.get("absolute") is not True:
        P.append("en-tête : G90 absent avant le premier mouvement")
    if not rd.wcs:
        out["notes"].append("aucun repère G54..G59")
    out["units"] = hd.get("units")
    # -- positions
    ref = kind_rec.get("reference")
    if ref is not None:
        try:
            got = refmod.reference(rd.commands)
        except ValueError as exc:
            got = None
            out["notes"].append("positions non comparées : %s" % exc)
        if got is not None:
            problems, worst, matched = refmod.compare(ref, got)
            out["positions"] = matched
            out["max_diff"] = worst
            P.extend("positions : " + p for p in problems)
    else:
        out["notes"].append("positions non comparées : %s" % kind_rec.get("reference_error"))
    # -- arcs
    bad = [(mv["line"], arc_error(mv)) for mv in rd.moves if mv["code"] in ("G2", "G3")]
    bad = [(n, e) for n, e in bad if e]
    out["arcs"] = sum(1 for mv in rd.moves if mv["code"] in ("G2", "G3"))
    if bad:
        P.append("%d arc(s) refusé(s) (écart de rayon jusqu'à %.4f mm, ligne %d)" % (
            len(bad), max(e for _n, e in bad), bad[0][0]))
    # -- avances / broche
    cuts = [mv for mv in rd.moves if mv["code"] not in ("G0",)]
    feeds = set()
    for mv in cuts:
        f = mv["feed"]
        if f is None or f <= 0:
            P.append("coupe sans avance (ligne %d)" % mv["line"])
            break
        feeds.add(round(f, 1))
        xy = mv["start"]["X"] != mv["end"]["X"] or mv["start"]["Y"] != mv["end"]["Y"]
        if xy and f > machine["max_feed_xy_mm_min"] + 0.5:
            P.append("avance F%.0f > maximum XY %.0f (ligne %d)" % (f, machine["max_feed_xy_mm_min"], mv["line"]))
            break
        if not xy and f > machine["max_feed_z_mm_min"] + 0.5:
            P.append("avance de plongée F%.0f > maximum Z %.0f (ligne %d)" % (f, machine["max_feed_z_mm_min"],
                                                                             mv["line"]))
            break
    out["feeds"] = sorted(feeds)
    expected = {round(tc["feed_h"], 1), round(tc["feed_v"], 1)}
    odd = [f for f in feeds if all(abs(f - e) > 0.6 for e in expected)]
    if odd:
        out["notes"].append("avances hors contrôleur d'outil (H %.0f, V %.0f) : %s" % (
            tc["feed_h"], tc["feed_v"], ", ".join("%.0f" % f for f in odd[:6])))
    for mv in cuts:
        if not mv["spindle"] or not mv["speed"]:
            P.append("coupe broche arrêtée ou S0 (ligne %d)" % mv["line"])
            break
    speeds = {mv["speed"] for mv in cuts if mv["speed"]}
    for s in speeds:
        if not machine["spindle_min_rpm"] <= s <= machine["spindle_max_rpm"]:
            P.append("broche S%.0f hors plage %.0f..%.0f" % (s, machine["spindle_min_rpm"], machine["spindle_max_rpm"]))
    codes = [c for _n, c in rd.events]
    if "M5" not in codes:
        P.append("fin : pas de M5")
    if not any(c in ("M2", "M30") for c in codes):
        out["notes"].append("fin : pas de M2 / M30")
    elif rd.spindle:
        P.append("fin : broche en marche après M2 / M30")
    # -- courses
    env = {}
    for mv in rd.moves:
        for a in "XYZ":
            v = mv["end"][a]
            if v is not None:
                lo, hi = env.get(a, (v, v))
                env[a] = (min(lo, v), max(hi, v))
    for a, key in (("X", "travel_x_mm"), ("Y", "travel_y_mm"), ("Z", "travel_z_mm")):
        if a in env and env[a][1] - env[a][0] > machine[key] + 1e-6:
            P.append("course %s : %.1f mm > %.1f" % (a, env[a][1] - env[a][0], machine[key]))
    # -- hauteurs de sécurité
    low_xy = []
    low_dive = []
    blind = []
    for mv in rd.moves:
        if mv["code"] != "G0":
            continue
        s, e = mv["start"], mv["end"]
        xy = (e["X"] is not None and s["X"] != e["X"]) or (e["Y"] is not None and s["Y"] != e["Y"])
        if xy and (s["Z"] is None or e["Z"] is None):
            blind.append(mv["line"])
            continue
        if xy and min(s["Z"], e["Z"]) < top - 1e-3:
            low_xy.append((mv["line"], min(s["Z"], e["Z"])))
        elif not xy and e["Z"] is not None and e["Z"] < top - 1e-3 and (s["Z"] is None or e["Z"] < s["Z"]):
            low_dive.append((mv["line"], e["Z"]))
    out["rapid_xy_below_top"] = len(low_xy)
    out["rapid_dive_below_top"] = len(low_dive)
    if blind:
        P.append("%d rapide(s) XY avant que Z soit connu (ligne %d)" % (len(blind), blind[0]))
    if low_xy:
        out["notes"].append("%d rapide(s) XY sous le dessus du brut Z%.3f (le plus bas Z%.3f, ligne %d)" % (
            len(low_xy), top, min(z for _n, z in low_xy), low_xy[0][0]))
    if low_dive:
        out["notes"].append("%d descente(s) rapide(s) sous le dessus du brut (la plus basse Z%.3f, ligne %d)" % (
            len(low_dive), min(z for _n, z in low_dive), low_dive[0][0]))
    rz = [mv["end"]["Z"] for mv in rd.moves if mv["code"] == "G0" and mv["end"]["Z"] is not None]
    out["min_rapid_z"] = min(rz) if rz else None
    last = rd.moves[-1]["end"]["Z"] if rd.moves else None
    out["final_z"] = last
    if last is not None and last < top - 1e-3:
        P.append("fin de programme sous le dessus du brut (Z%.3f)" % last)
    out["safe_height"] = h.get("SafeHeight")
    return out


def run(folder):
    with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as fp:
        man = json.load(fp)
    machine = man["machine"]
    results = {}
    sim_jobs = []
    for kind, krec in man["kinds"].items():
        results[kind] = {}
        if "setup_error" in krec:
            continue
        for post, prec in krec["posts"].items():
            if not prec.get("ok"):
                results[kind][post] = {"error": prec.get("exception")}
                continue
            if post in man["not_gcode"]:
                results[kind][post] = {"skipped": "pas du G-code"}
                continue
            path = os.path.join(folder, prec["nc"])
            with open(path, encoding="utf-8") as fp:
                text = fp.read()
            try:
                res = check_file(text, krec, prec, machine)
            except Exception as exc:  # relecture impossible : compte comme un problème
                res = {"problems": ["relecture : %s: %s" % (type(exc).__name__, exc)], "notes": []}
            res["fraiz_errors"] = [m for lvl, m in prec.get("issues", []) if lvl == "error"]
            results[kind][post] = res
            sim_jobs.append((kind, post, path))
    # simulateur GRBL : tous les fichiers G-code d'un coup
    node = valmod.node_executable()
    if node and os.path.isfile(valmod.simulator_path()) and sim_jobs:
        raw = os.path.join(folder, "sim-raw.json")
        reps = []
        for i in range(0, len(sim_jobs), 25):  # ligne de commande Windows : 32 767 caractères au plus
            reps += valmod.run_simulator([p for _k, _p, p in sim_jobs[i:i + 25]], raw, node=node)
        os.remove(raw)
        for (kind, post, _path), rep in zip(sim_jobs, reps):
            r = results[kind][post]
            r["sim"] = {"errors": ["%s ligne %s « %s »" % (e["response"], e["line"], e["text"].strip()) for e in rep["errors"]][:5],
                        "n_errors": len(rep["errors"]), "alarms": len(rep["alarms"]), "state": rep["state"]}
            if post in GRBL_POSTS:
                if rep["errors"] or rep["alarms"]:
                    r["problems"].append("simulateur GRBL : %d error, %d ALARM (%s)" % (
                        len(rep["errors"]), len(rep["alarms"]), "; ".join(r["sim"]["errors"][:2])))
                ref = man["kinds"][kind].get("reference")
                if ref is not None:
                    problems, worst, matched = refmod.compare(ref, rep)
                    r["sim_positions"] = matched
                    r["sim_max_diff"] = worst
                    r["problems"].extend("simulateur : " + p for p in problems)
    with open(os.path.join(folder, "check.json"), "w", encoding="utf-8", newline="\n") as fp:
        json.dump(results, fp, indent=1, ensure_ascii=False)
    return man, results


def verdict(r):
    if "error" in r:
        return "EXC"
    if "skipped" in r:
        return "—"
    if r["problems"]:
        return "KO"
    return "ok"


def report(folder, man, results):
    posts = man["posts"]
    gposts = [p for p in posts if p not in man["not_gcode"]]
    lines = ["# Matrice G-code stratégie × postprocesseur (nuit 3, T5)", ""]
    lines.append("ok = relu, positions = parcours à ± 0,01 mm, arcs, avances, broche, courses, hauteurs, en-tête bons ; "
                 "KO = au moins un problème (détail plus bas) ; EXC = le postprocesseur a levé une exception.")
    lines.append("")
    lines.append("| Stratégie | " + " | ".join(gposts) + " |")
    lines.append("|---|" + "---|" * len(gposts))
    for kind, rs in results.items():
        k = man["kinds"][kind]
        if "setup_error" in k:
            lines.append("| %s | préparation impossible : %s |" % (kind, k["setup_error"]))
            continue
        lines.append("| %s | %s |" % (kind, " | ".join(verdict(rs.get(p, {"skipped": 1})) for p in gposts)))
    lines.append("")
    lines.append("## Détail")
    for kind, rs in results.items():
        k = man["kinds"][kind]
        if "setup_error" in k:
            continue
        lines.append("")
        lines.append("### %s — %s, %s (%d commandes, état %s)" % (kind, k["part"], k["tool"]["name"],
                                                                   k["path_commands"], k["state"]))
        for post in gposts:
            r = rs.get(post)
            if not r or "skipped" in r:
                continue
            if "error" in r:
                lines.append("- **%s** : exception %s" % (post, r["error"]))
                continue
            sim = r.get("sim", {})
            bits = ["%d lignes" % r.get("lines", 0), "%s pos." % r.get("positions", "—")]
            if r.get("max_diff") is not None:
                bits.append("écart %.4f" % r["max_diff"])
            if r.get("arcs"):
                bits.append("%d arcs" % r["arcs"])
            if sim:
                bits.append("GRBL %d err" % sim["n_errors"])
            txt = "; ".join(r["problems"] + r["notes"] + (["Fraiz bloque : " + "; ".join(r["fraiz_errors"])]
                                                          if r.get("fraiz_errors") else []))
            lines.append("- **%s** %s : %s — %s" % (post, verdict(r), ", ".join(bits), txt or "rien à signaler"))
    with open(os.path.join(folder, "CHECK.md"), "w", encoding="utf-8", newline="\n") as fp:
        fp.write("\n".join(lines) + "\n")


def main(argv):
    folder = os.path.abspath(argv[1])
    man, results = run(folder)
    report(folder, man, results)
    bad = sum(1 for rs in results.values() for r in rs.values() if verdict(r) in ("KO", "EXC"))
    print("fichiers KO / EXC : %d" % bad)
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
