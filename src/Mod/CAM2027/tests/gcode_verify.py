# SPDX-License-Identifier: LGPL-2.1-or-later
"""Independent check of an exported G-code program for a Grbl_ESP32 machine (pure Python, no FreeCAD).

Written for the night-7 G-code audit: every Fraiz operation type is generated, exported and read back here, line by
line, with its own interpreter (not the exporter's ``analyze_gcode``), so a defect shared by the exporter and its
own check is still seen.

    from tests.gcode_verify import verify
    findings = verify(text, context)      # [(level, code, message)], level in ("error", "warning", "info")

``context`` (all optional):
    machine   : MachineProfile.to_dict() (travel, feeds, spindle range, rotary)
    tools     : {number: {"diameter", "type", "name", "feed", "plunge", "rpm"}}
    stock     : {"xmin", "xmax", "ymin", "ymax", "zmin", "zmax"} (or with "radius" for a round stock along X)
    check     : Fraiz material check summary {"gouge_max", "gouge_at", "rapid_hits", "rapid_hit_at", "events",
                "tolerance", "error"}
    rotary    : True when the program drives A

Command line: ``python gcode_verify.py program.nc [context.json]`` prints the findings.
"""

import json
import math
import re
import sys

#: Grbl_ESP32 1.1f G/M codes (``GCode.cpp``) ; M6 accepted with a tool-change macro, refused otherwise
GRBL_ESP32_G = {"0", "1", "2", "3", "4", "10", "17", "18", "19", "20", "21", "28", "28.1", "30", "30.1", "38.2", "38.3",
                "38.4", "38.5", "40", "43.1", "49", "53", "54", "55", "56", "57", "58", "59", "61", "80", "90", "90.1",
                "91", "91.1", "92", "92.1", "93", "94"}
GRBL_ESP32_M = {"0", "1", "2", "3", "4", "5", "7", "8", "9", "30", "56", "62", "63", "64", "65", "67", "68"}
WORD_LETTERS = set("GMXYZABCIJKRFSTPLN")
#: Grbl_ESP32 ``LINE_BUFFER_SIZE`` (256, end of line included) ; mainline GRBL 1.1: 80
LINE_MAX = 255
LINE_MAX_GRBL11 = 80
MODAL_GROUPS = {"motion": {"0", "1", "2", "3", "38.2", "38.3", "38.4", "38.5", "80"}, "plane": {"17", "18", "19"},
                "distance": {"90", "91"}, "feed": {"93", "94"}, "units": {"20", "21"},
                "wcs": {"54", "55", "56", "57", "58", "59"}}
ARC_PLANE_WORDS = {"17": ("X", "Y", "I", "J", "K"), "18": ("Z", "X", "K", "I", "J"), "19": ("Y", "Z", "J", "K", "I")}
NUMBER = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)$")
TOKEN = re.compile(r"([A-Za-z])\s*([^A-Za-z\s]*)")


class _Out(object):
    """Findings grouped by code: first line numbers and a count, so a defect repeated 10 000 times is one line."""

    def __init__(self):
        self.items = {}

    def add(self, level, code, line_no, text):
        item = self.items.setdefault((level, code), {"count": 0, "lines": [], "text": text})
        item["count"] += 1
        if len(item["lines"]) < 5:
            item["lines"].append(line_no)

    def result(self):
        out = []
        for (level, code), item in self.items.items():
            where = ", ".join(str(n) for n in item["lines"])
            more = " (x%d)" % item["count"] if item["count"] > 1 else ""
            out.append((level, code, "%s%s, line %s" % (item["text"], more, where)))
        order = {"error": 0, "warning": 1, "info": 2}
        return sorted(out, key=lambda f: (order[f[0]], f[1]))


def strip_comments(line):
    """Line without ``( )`` and ``;`` comments ; ``None`` when a parenthesis is not closed (Grbl error)."""
    out, depth = [], 0
    for ch in line:
        if ch == "(":
            if depth:
                return None  # nested comment: Grbl refuses
            depth = 1
        elif ch == ")":
            if not depth:
                return None
            depth = 0
        elif ch == ";" and not depth:
            break
        elif not depth:
            out.append(ch)
    return None if depth else "".join(out)


def _fmt(v):
    return "%.3f" % v


def verify(text, context=None):
    ctx = context or {}
    machine = ctx.get("machine") or {}
    rot = machine.get("rotary") or {}
    tools = {int(k): v for k, v in (ctx.get("tools") or {}).items()}
    stock = ctx.get("stock") or {}
    out = _Out()

    spindle_lo = machine.get("spindle_min_rpm")
    spindle_hi = machine.get("spindle_max_rpm")
    feed_xy = machine.get("max_feed_xy_mm_min")
    feed_z = machine.get("max_feed_z_mm_min")
    feed_a = rot.get("max_feed_deg_min")
    a_min, a_max = rot.get("min_deg"), rot.get("max_deg")
    center = rot.get("center_offset_mm") or (0.0, 0.0)

    pos = {"X": None, "Y": None, "Z": None, "A": None}
    modal = {"motion": "0", "plane": "17", "distance": "90", "feed": "94", "units": None}
    feed = None  # modal F in G94 ; never modal in G93
    spindle_on = False
    rpm = None
    tool = None  # last T word
    active_tool = None
    m6_pending = False
    first_motion = None
    cut_moves = 0
    ended = False
    zero_moves = 0
    bounds = {k: [math.inf, -math.inf] for k in "XYZA"}
    last_cut_line = 0
    last_z_before_end = None
    spindle_stop_after_last_cut = False
    seen_g21 = seen_g90 = False
    probed_z = False
    lines = text.splitlines()

    for no, raw in enumerate(lines, 1):
        comment_tool = re.search(r"\(\s*(?:M0?6\s+)?T(\d+)\b[^)]*\)", raw)
        if comment_tool and re.search(r"(?i)\bM0?6\b", raw):
            # manual tool change commented by the grbl post: counts as the tool change
            tool = int(comment_tool.group(1))
            active_tool = tool
        if any(ord(ch) > 126 for ch in raw):
            out.add("warning", "non-ascii", no, "non-ASCII character (Grbl_ESP32 serial input is ASCII)")
        body = strip_comments(raw)
        if body is None:
            out.add("error", "comment", no, "unbalanced or nested parenthesis comment (Grbl error:2x)")
            continue
        compact = re.sub(r"\s+", "", body)
        if len(compact) > LINE_MAX:
            out.add("error", "line-too-long", no, "line longer than %d characters (Grbl_ESP32 line buffer)" % LINE_MAX)
        elif len(compact) > LINE_MAX_GRBL11:
            out.add("info", "line-gt-80", no, "line longer than 80 characters (fine for Grbl_ESP32, not for GRBL 1.1)")
        if not compact:
            continue
        if compact.startswith("%") or compact.startswith("$"):
            if compact.startswith("$"):
                out.add("error", "dollar", no, "'$' system command inside the program")
            continue
        if ended:
            out.add("warning", "after-end", no, "command after the program end (M2/M30)")
        words = []
        bad = False
        for m in TOKEN.finditer(compact):
            letter, value = m.group(1).upper(), m.group(2)
            if letter not in WORD_LETTERS:
                out.add("error", "word", no, "word %s not accepted by Grbl_ESP32" % letter)
                bad = True
                continue
            if not NUMBER.match(value):
                out.add("error", "number", no, "malformed number %r after %s (NaN, inf, empty...)" % (value, letter))
                bad = True
                continue
            words.append((letter, value))
        if bad:
            continue
        if re.sub(r"[A-Za-z][-+]?(\d+\.?\d*|\.\d+)", "", compact):
            out.add("error", "garbage", no, "characters outside words")
            continue

        gcodes, mcodes, vals = [], [], {}
        for letter, value in words:
            if letter == "G":
                g = value.lstrip("0") or "0"
                if g.startswith("."):
                    g = "0" + g
                if g not in GRBL_ESP32_G:
                    out.add("error", "gcode", no, "G%s not accepted by Grbl_ESP32" % value)
                gcodes.append(g)
            elif letter == "M":
                mm = value.lstrip("0") or "0"
                if mm == "6":
                    out.add("error", "m6", no, "M6 written as a command (Grbl_ESP32 without tool-change macro: error:20)")
                elif mm not in GRBL_ESP32_M:
                    out.add("error", "mcode", no, "M%s not accepted by Grbl_ESP32" % value)
                mcodes.append(mm)
            elif letter == "N":
                continue
            else:
                if letter in vals:
                    out.add("error", "repeated-word", no, "word %s twice on one line (Grbl error:25)" % letter)
                vals[letter] = float(value)
        groups = {}
        for g in gcodes:
            for name, members in MODAL_GROUPS.items():
                if g in members:
                    if name in groups:
                        out.add("error", "modal-group", no, "two G codes of the %s group on one line" % name)
                    groups[name] = g
        if any(g in ("53", "28", "30", "4", "10", "92", "28.1", "30.1") for g in gcodes):
            non_modal = True
        else:
            non_modal = False
        for name, g in groups.items():
            if name == "units":
                modal["units"] = g
                if g == "20":
                    out.add("error", "inch", no, "G20 (inches): Fraiz programs are in millimetres")
                else:
                    seen_g21 = True
            elif name == "distance":
                modal["distance"] = g
                if g == "91":
                    out.add("info", "g91", no, "G91 incremental mode")  # probing moves; positions tracked
                else:
                    seen_g90 = True
            elif name == "feed":
                if modal["feed"] != g:
                    feed = None  # Grbl: F undefined after G93 <-> G94
                modal["feed"] = g
            elif name == "plane":
                modal["plane"] = g
            elif name == "motion":
                modal["motion"] = g
        if "F" in vals:
            if vals["F"] <= 0:
                out.add("error", "feed-zero", no, "F <= 0")
            if modal["feed"] == "94":
                feed = vals["F"]
        if "S" in vals:
            rpm = vals["S"]
            if spindle_hi is not None and rpm > spindle_hi + 1e-6:
                out.add("error", "s-max", no, "S%g above the spindle maximum %g" % (rpm, spindle_hi))
            if spindle_lo is not None and 0 < rpm < spindle_lo - 1e-6:
                out.add("error", "s-min", no, "S%g below the spindle minimum %g" % (rpm, spindle_lo))
        if "T" in vals:
            tool = int(vals["T"])
            if tools and tool not in tools:
                out.add("error", "tool-unknown", no, "T%d not in the tool list of the project" % tool)
        for mm in mcodes:
            if mm in ("3", "4"):
                if rpm is None or rpm <= 0:
                    out.add("error", "m3-no-s", no, "M3/M4 without a spindle speed S")
                spindle_on = True
            elif mm == "5":
                spindle_on = False
                if cut_moves:
                    spindle_stop_after_last_cut = True
            elif mm in ("2", "30"):
                ended = True
                last_z_before_end = pos["Z"]
                if spindle_on:
                    out.add("warning", "end-spindle-on", no, "program end with the spindle on (M5 missing)")
        if comment_tool and re.search(r"(?i)\bM0?6\b", raw):
            active_tool = tool
            if spindle_on:
                out.add("error", "toolchange-spindle", no, "tool change while the spindle turns (M5 missing before)")

        axes = {k: vals[k] for k in "XYZA" if k in vals}
        if any(g.startswith("38.") for g in gcodes) and "Z" in axes:
            probed_z = True
        if any(k in vals for k in "BC"):
            out.add("error", "bc-axis", no, "B or C word (the machine has X Y Z A)")
        if non_modal:
            if "10" in gcodes and vals.get("L") == 20 and "Z" in axes and probed_z:
                # Z touch-off on the probe plate lying on the stock top: work Z there = stock top + plate thickness
                plate = (machine.get("probe") or {}).get("plate_thickness_mm")
                top = stock.get("zmax") if "radius" not in stock else None
                if plate is not None and top is not None and abs(axes["Z"] - (top + plate)) > 0.01:
                    out.add("error", "probe-z-origin", no, "probing sets Z%s on the plate, the program expects "
                            "Z%s there (stock top %s + plate %s): every cut shifted by %s mm"
                            % (_fmt(axes["Z"]), _fmt(top + plate), _fmt(top), _fmt(plate), _fmt(top + plate - axes["Z"])))
                probed_z = False
            if "28" in gcodes or "30" in gcodes:
                out.add("info", "g28", no, "G28/G30 (needs the home position set)")
            continue
        motion = groups.get("motion", modal["motion"]) if (axes or "motion" in groups) else None
        if motion is None or not axes:
            if "motion" in groups and groups["motion"] in ("2", "3") and not axes:
                out.add("error", "arc-no-axis", no, "arc without end point")
            continue
        if motion == "80":
            out.add("error", "g80-axis", no, "axis words with G80")
            continue
        if modal["distance"] == "91":
            target = {k: (pos[k] or 0.0) + axes.get(k, 0.0) for k in pos}
        else:
            target = {k: axes.get(k, pos[k]) for k in pos}
        if first_motion is None:
            first_motion = no
            if not seen_g21:
                out.add("error", "units-missing", no, "first move before G21 (units left to the controller)")
            if not seen_g90:
                out.add("warning", "g90-missing", no, "first move before G90")
        unknown = [k for k in "XYZ" if k not in axes and pos[k] is None]
        cutting = motion in ("1", "2", "3")
        if cutting:
            if not spindle_on:
                out.add("error", "cut-spindle-off", no, "cutting move with the spindle off (M3 missing)")
            if modal["feed"] == "93" and "F" not in vals:
                out.add("error", "g93-no-f", no, "G93 move without F (F is not modal in inverse time)")
            if modal["feed"] == "94" and feed is None:
                out.add("error", "no-feed", no, "cutting move without a defined feed (Grbl error:22)")
            if tools and active_tool is None and tool is None:
                out.add("error", "cut-no-tool", no, "cutting move before any tool")
            cut_moves += 1
            last_cut_line = no
            spindle_stop_after_last_cut = False
            if unknown:
                out.add("error", "cut-unknown-start", no, "cutting move from an unknown position (%s)" % "".join(unknown))
        for k in "XYZA":
            v = target[k]
            if v is None:
                continue
            if not math.isfinite(v):
                out.add("error", "nan", no, "non-finite %s" % k)
                continue
            bounds[k][0] = min(bounds[k][0], v)
            bounds[k][1] = max(bounds[k][1], v)
        if "A" in axes and a_min is not None and a_max is not None:
            if not (a_min - 1e-6 <= target["A"] <= a_max + 1e-6):
                out.add("error", "a-range", no, "A%s outside the A range [%g, %g]" % (_fmt(target["A"]), a_min, a_max))
        known = all(pos[k] is not None for k in "XYZ") and all(target[k] is not None for k in "XYZ")
        if known:
            d = {k: (target[k] - pos[k]) for k in "XYZ"}
            da = (target["A"] - pos["A"]) if (target["A"] is not None and pos["A"] is not None) else 0.0
            lin = math.sqrt(d["X"] ** 2 + d["Y"] ** 2 + d["Z"] ** 2)
            if cutting and motion == "1" and lin < 1e-6 and abs(da) < 1e-6:
                zero_moves += 1
            if motion == "0" and "radius" in stock and (math.hypot(d["X"], d["Y"]) > 1e-6 or abs(da) > 1e-6):
                # round stock: a rapid that turns A or travels with the tip inside the stock cylinder
                cy, cz = center[0], center[1]
                r_tip = min(math.hypot(pos["Y"] - cy, pos["Z"] - cz), math.hypot(target["Y"] - cy, target["Z"] - cz))
                if r_tip < stock["radius"] - 1e-3:
                    out.add("warning", "rapid-in-cylinder", no, "rapid with the tool tip %s mm inside the stock "
                            "radius (only safe where the material is already removed)" % _fmt(stock["radius"] - r_tip))
            if motion in ("2", "3"):
                _check_arc(out, no, modal["plane"], pos, target, vals, motion)
            if motion == "1" and abs(da) > 360.0 + 1e-6:
                out.add("error", "a-jump", no, "feed move of more than one turn of A (%s deg)" % _fmt(da))
            if cutting and motion == "1":
                _check_feed(out, no, modal["feed"], vals.get("F"), feed, d, da, pos, target, center, tools.get(
                    active_tool if active_tool is not None else tool), feed_xy, feed_z, feed_a, bool(ctx.get("rotary")))
        pos = target
        if cut_moves and not cutting:
            last_z_before_end = pos["Z"]

    if zero_moves > max(50, 0.01 * max(cut_moves, 1)):
        out.add("warning", "null-moves", 0, "%d zero-length feed moves" % zero_moves)
    if first_motion is None:
        out.add("error", "no-motion", 0, "no motion in the program")
    if not cut_moves:
        out.add("error", "no-cut", 0, "no cutting move")
    if not ended:
        out.add("error", "no-end", len(lines), "no program end (M2/M30)")
    if cut_moves and not spindle_stop_after_last_cut:
        out.add("error", "no-m5", len(lines), "spindle not stopped (M5) after the last cut")
    if modal["feed"] == "93":
        out.add("error", "end-g93", len(lines), "program ends in G93 (inverse time)")
    _check_envelope(out, bounds, machine, stock, ctx)
    if stock and pos["Z"] is not None:
        top = stock.get("zmax")
        if "radius" in stock:
            top = stock.get("cz", 0.0) + stock["radius"]
        if top is not None and pos["Z"] < top - 1e-6:
            out.add("error", "end-z-low", len(lines), "program ends with the tool at Z%s, below the stock top %s"
                    % (_fmt(pos["Z"]), _fmt(top)))
    _check_material(out, ctx.get("check"))
    return out.result()


def _check_arc(out, no, plane, start, end, vals, motion):
    a0, a1, ci, cj, other = ARC_PLANE_WORDS[plane]
    if abs(vals.get(other, 0.0)) > 1e-9:  # Grbl clears I, J and K of an arc: a non-zero one is ignored
        out.add("warning", "arc-plane", no, "arc offset %s outside the G%s plane (ignored by Grbl)" % (other, plane))
    if start[a0] is None or start[a1] is None:
        out.add("error", "arc-unknown-start", no, "arc from an unknown position")
        return
    if "R" in vals:
        r = abs(vals["R"])
        chord = math.hypot(end[a0] - start[a0], end[a1] - start[a1])
        if chord < 1e-9:
            out.add("error", "arc-r-full", no, "R arc with identical start and end (full circle impossible with R)")
        elif chord > 2.0 * r + 0.005:
            out.add("error", "arc-r", no, "R arc chord %s longer than the diameter %s" % (_fmt(chord), _fmt(2 * r)))
        return
    if ci not in vals and cj not in vals:
        out.add("error", "arc-no-offset", no, "arc without %s/%s nor R" % (ci, cj))
        return
    c0 = start[a0] + vals.get(ci, 0.0)
    c1 = start[a1] + vals.get(cj, 0.0)
    r0 = math.hypot(start[a0] - c0, start[a1] - c1)
    r1 = math.hypot(end[a0] - c0, end[a1] - c1)
    dr = abs(r0 - r1)
    if r0 < 1e-6:
        out.add("error", "arc-zero-radius", no, "arc of zero radius")
    elif dr > 0.005 and (dr > 0.5 or dr > 0.001 * r1):
        out.add("error", "arc-radius", no, "arc end radius differs by %s mm (Grbl error:33)" % _fmt(dr))
    elif dr > 0.002:
        out.add("warning", "arc-radius-small", no, "arc end radius differs by %s mm" % _fmt(dr))


def _check_feed(out, no, mode, f_word, f_modal, d, da, start, end, center, tool, feed_xy, feed_z, feed_a, rotary):
    """Axis speeds against the machine limits ; inverse time and mixed G94 A moves read back as real speeds."""
    f = f_word if mode == "93" else f_modal
    if f is None or f <= 0:
        return
    lin2 = d["X"] ** 2 + d["Y"] ** 2 + d["Z"] ** 2
    if mode == "93":
        minutes = 1.0 / f
    else:
        # Grbl / Grbl_ESP32: F is applied to the whole vector, A degrees counted as millimetres
        length = math.sqrt(lin2 + da * da)
        if length < 1e-9:
            return
        minutes = length / f
    if minutes <= 0:
        return
    rate = {k: abs(d[k]) / minutes for k in "XYZ"}
    if feed_xy and max(rate["X"], rate["Y"]) > feed_xy * 1.001:
        out.add("error", "feed-xy", no, "X/Y speed %s mm/min above the machine limit %g" % (_fmt(max(rate["X"], rate["Y"])), feed_xy))
    if feed_z and rate["Z"] > feed_z * 1.001:
        if abs(d["X"]) < 1e-6 and abs(d["Y"]) < 1e-6 and abs(da) < 1e-6:
            out.add("error", "feed-z", no, "plunge at %s mm/min above the machine Z limit %g" % (_fmt(rate["Z"]), feed_z))
        else:  # Grbl slows the whole move down to the Z limit: longer than planned, not dangerous
            out.add("warning", "feed-z-mixed", no, "Z component %s mm/min above the machine Z limit %g (Grbl slows "
                    "the move down)" % (_fmt(rate["Z"]), feed_z))
    if abs(da) > 0:
        a_rate = abs(da) / minutes
        if feed_a and a_rate > feed_a * 1.001:
            out.add("error", "feed-a", no, "A speed %s deg/min above the machine limit %g" % (_fmt(a_rate), feed_a))
        # real surface speed of the tool point (A about X)
        cy, cz = center[0], center[1]
        r = 0.5 * (math.hypot(start["Y"] - cy, start["Z"] - cz) + math.hypot(end["Y"] - cy, end["Z"] - cz))
        surf = math.sqrt(lin2 + (r * math.radians(da)) ** 2) / minutes
        if tool and tool.get("feed"):
            limit = max(tool["feed"], tool.get("plunge") or 0.0)
            if surf > limit * 1.10 + 1.0:
                out.add("error", "surface-feed", no, "real feed at the tool point %s mm/min above the tool feed %g "
                        "(rotary feed conversion)" % (_fmt(surf), limit))
    elif tool and tool.get("plunge") and d["Z"] < -1e-6 and abs(d["X"]) < 1e-6 and abs(d["Y"]) < 1e-6 and not rotary:
        if rate["Z"] > tool["plunge"] * 1.01 + 1.0:
            out.add("warning", "plunge-feed", no, "plunge at %s mm/min above the tool plunge feed %g"
                    % (_fmt(rate["Z"]), tool["plunge"]))


def _check_envelope(out, bounds, machine, stock, ctx):
    for k, travel in (("X", machine.get("travel_x_mm")), ("Y", machine.get("travel_y_mm")),
                      ("Z", machine.get("travel_z_mm"))):
        lo, hi = bounds[k]
        if travel and math.isfinite(lo) and hi - lo > travel + 1e-6:
            out.add("error", "travel-" + k.lower(), 0, "%s span %s mm larger than the machine travel %g mm"
                    % (k, _fmt(hi - lo), travel))
    if not stock:
        return
    margin = float(ctx.get("envelope_margin", 60.0))  # tool radius, leads, clearance: beyond = wild coordinate
    if "radius" in stock:
        box = {"X": (stock["xmin"], stock["xmax"]), "Y": (-stock["radius"], stock["radius"]),
               "Z": (-stock["radius"], stock["radius"])}
    else:
        box = {k: (stock[k.lower() + "min"], stock[k.lower() + "max"]) for k in "XYZ"}
    for k in "XYZ":
        lo, hi = bounds[k]
        if not math.isfinite(lo):
            continue
        if lo < box[k][0] - margin or hi > box[k][1] + margin:
            out.add("warning", "far-" + k.lower(), 0, "%s goes from %s to %s, more than %g mm outside the stock "
                    "(%s..%s)" % (k, _fmt(lo), _fmt(hi), margin, _fmt(box[k][0]), _fmt(box[k][1])))
    zmax = bounds["Z"][1]
    travel_z = machine.get("travel_z_mm")
    top = box["Z"][1]
    if travel_z and math.isfinite(zmax) and zmax - top > travel_z:
        out.add("error", "z-clearance", 0, "clearance %s mm above the stock, more than the Z travel" % _fmt(zmax - top))


def _check_material(out, check):
    if not check:
        out.add("info", "no-material-check", 0, "material check not run")
        return
    if check.get("error"):
        out.add("warning", "material-check-error", 0, "material check failed: %s" % check["error"])
        return
    tol = check.get("tolerance") or 0.02
    g = check.get("gouge_max")
    if g is not None and g > tol:
        out.add("error", "gouge", 0, "gouge %s mm in the part at %s (Fraiz material check)" % (_fmt(g), check.get("gouge_at")))
    if check.get("rapid_hits"):
        out.add("error", "rapid-material", 0, "%s rapid move(s) through material at %s (Fraiz material check)"
                % (check["rapid_hits"], check.get("rapid_hit_at")))
    for kind, n in sorted((check.get("events") or {}).items()):
        level = "error" if kind in ("rapid", "holder", "clamp", "flute_length", "undrilled", "chuck") else "warning"
        out.add(level, "event-" + kind, 0, "%d %s event(s) in the Fraiz material check" % (n, kind))


def verdict(findings):
    if any(f[0] == "error" for f in findings):
        return "ERREUR"
    if any(f[0] == "warning" for f in findings):
        return "AVERTISSEMENT"
    return "OK"


if __name__ == "__main__":
    text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
    ctx = json.load(open(sys.argv[2], encoding="utf-8")) if len(sys.argv) > 2 else {}
    for f in verify(text, ctx):
        print("%-7s %-20s %s" % f)
