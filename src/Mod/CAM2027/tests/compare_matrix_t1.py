# SPDX-License-Identifier: LGPL-2.1-or-later
"""[T1] Tableau de comparaison des résultats de ``run_matrix_t1.py`` (version testée contre la référence).

    python compare_matrix_t1.py <dossier de sortie>   ->  report.md, report.json

Écarts relevés : issue différente, entaille > 0,05 mm, rapide dans la matière, collision nouvelle, volume
enlevé différent de plus de 5 %, temps total (calcul + contrôle) plus de 30 % plus long (et plus de 2 s),
G-code différent (md5) avec le même nombre de commandes ou non.
"""

import glob
import json
import os
import sys


def load(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return None


def cell(r):
    if r is None:
        return {"outcome": "missing"}
    c = r.get("check") or {}
    return {"outcome": r.get("outcome"), "tool": r.get("tool"), "commands": r.get("commands"), "md5": r.get("md5"),
            "compute_s": r.get("compute_s"), "check_s": r.get("check_s"), "gouge": c.get("gouge_max"),
            "removed": c.get("removed_cm3"), "events": c.get("events") or [], "rapids_in": c.get("rapids_in_material"),
            "check_error": c.get("error"), "msgs": [m[1][:140] for m in r.get("messages") or []],
            "peak_gb": r.get("peak_gb"), "states": r.get("states"), "traceback": (r.get("traceback") or "")[-600:]}


def issues(cur, ref):
    out = []
    o, oref = cur["outcome"], ref["outcome"]
    if o != "computed" and o not in ("refused", "no-tool") or (o != oref and oref != "n/a"):
        out.append("issue %s (0.1.6 : %s)" % (o, oref))
    if (cur.get("gouge") or 0) > 0.05:
        out.append("entaille %.2f mm (0.1.6 : %s)" % (cur["gouge"], ref.get("gouge")))
    if cur.get("rapids_in"):
        out.append("rapide dans la matière (0.1.6 : %s)" % ref.get("rapids_in"))
    new = sorted(set(cur.get("events") or []) - set(ref.get("events") or []))
    if new:
        out.append("collisions nouvelles %s" % new)
    if cur.get("check_error"):
        out.append("contrôle : %s" % cur["check_error"])
    if o == "computed" and oref == "computed":
        a, b = cur.get("removed") or 0, ref.get("removed") or 0
        if max(a, b) > 0 and abs(a - b) > 0.05 * max(a, b):
            out.append("volume %.2f contre %.2f cm³ (%+.0f %%)" % (a, b, 100.0 * (a - b) / b if b else 100))
        ta = (cur.get("compute_s") or 0) + (cur.get("check_s") or 0)
        tb = (ref.get("compute_s") or 0) + (ref.get("check_s") or 0)
        if ta > 1.3 * tb and ta - tb > 2.0:
            out.append("temps %.1f contre %.1f s (%+.0f %%)" % (ta, tb, 100.0 * (ta - tb) / tb if tb else 100))
    return out


def main(folder):
    rows = []
    for path in sorted(glob.glob(os.path.join(folder, "cur", "*.json"))):
        name = os.path.basename(path)[:-5]
        cur = cell(load(path))
        ref = cell(load(os.path.join(folder, "ref", name + ".json")))
        same = cur.get("md5") is not None and cur.get("md5") == ref.get("md5")
        rows.append({"case": name, "cur": cur, "ref": ref, "same_gcode": same, "issues": issues(cur, ref)})
    json.dump(rows, open(os.path.join(folder, "report.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    def t(c):
        if c.get("compute_s") is None:
            return "-"
        return "%.1f+%.1f" % (c["compute_s"], c.get("check_s") or 0)

    lines = ["| case | issue | outil | cmds (0.1.6) | G-code | calcul+contrôle s (0.1.6) | volume cm³ (0.1.6) | entaille | rapides mat. | écarts |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        c, f = r["cur"], r["ref"]
        lines.append("| %s | %s | %s | %s (%s) | %s | %s (%s) | %s (%s) | %s | %s | %s |" % (
            r["case"], c["outcome"], (c.get("tool") or "-").replace("|", "/"), c.get("commands"), f.get("commands"),
            "identique" if r["same_gcode"] else ("—" if f["outcome"] in ("n/a", "missing") else "différent"),
            t(c), t(f), c.get("removed"), f.get("removed"), c.get("gouge"), c.get("rapids_in"),
            "; ".join(r["issues"]) or "ok"))
    bad = [r for r in rows if r["issues"]]
    lines.append("")
    lines.append("%d cases, %d G-code identiques à la 0.1.6, %d avec écart" % (
        len(rows), sum(r["same_gcode"] for r in rows), len(bad)))
    open(os.path.join(folder, "report.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines[-1:]))
    for r in bad:
        print(r["case"], "|", "; ".join(r["issues"]))


if __name__ == "__main__":
    main(sys.argv[1])
