# SPDX-License-Identifier: LGPL-2.1-or-later
"""G-code audit: every Fraiz operation type x suitable cutters, generated headless, exported, then verified.

    python src\\Mod\\CAM2027\\tests\\gcode_audit.py --library <copy.cam2027tools> --machine <copy.json>
        [--freecadcmd ...\\FreeCADCmd.exe] [--mod <worktree>\\src\\Mod\\CAM2027] [--out folder] [--jobs 3]
        [--only regex] [--skip-heavy] [--verify-only] [--timeout 900]

Each case runs ``gcode_case.py`` in its own FreeCADCmd (a crash or a hang only loses that case) with a temporary
``FREECAD_USER_HOME`` (the user's profile is never read nor written). ``--verify-only`` re-reads the programs already
generated in ``--out`` (fast loop while fixing the verifier or reading the results). Output: ``audit.md`` (French
table operation x cutter x verdict with the reason) and ``audit.json`` in ``--out``.

``--mod`` selects the Fraiz code to audit: a worktree, or the ``Mod\\CAM2027`` folder of an installed version
(final pass on the delivered version).
"""

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gcode_verify  # noqa: E402

NOTES = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Claude-Data", "claude_pzs8sxrjxfjjc", "side-session-notes",
                     "local_1b6a2a22-0ca4-416f-bece-1ed370ba0168")
FREECADCMD = os.path.join(os.environ.get("LOCALAPPDATA", ""), "CAM2027", "FreeCAD-1.1.4",
                          "FreeCAD_1.1.4-Windows-x86_64-py311", "bin", "FreeCADCmd.exe")

R4 = {"stepover": 3.0, "sample": 1.0, "step_down": 3.0}
F4 = {"stepover": 2.0, "sample": 1.0}
W4 = {"depth": -1.0, "step_down": 0.5}

#: (part, operation, [T numbers], params, heavy) ; parts: gui_scenarios files (tray, sign), the pipeline plate, the
#: dome, the user's figurine and carp (3 axes and lying on the A axis), a cylinder for the wrapped operations
MATRIX = [
    ("tray", "millface", [9, 1], None, False),
    ("tray", "offsetpocket", [1, 2], None, False),
    ("tray", "pocket", [1, 2], None, False),
    ("tray", "pocket2d", [2], None, False),
    ("tray", "adaptive", [1, 2], None, False),
    ("tray", "contour2027", [1, 3], None, False),
    ("tray", "profile", [1, 4], None, False),
    ("tray", "chamfer", [5, 6], None, False),
    ("tray", "engrave", [6], None, False),
    ("tray", "stockrough", [1, 3], None, False),
    ("tray", "flat3d", [1, 9], None, False),
    ("plate", "drilling", [7, 1], None, False),
    ("plate", "helix", [2], None, False),
    ("plate", "threadmill", [8], None, False),
    ("dome", "rough3d", [1, 3], None, False),
    ("dome", "stockrough", [1], None, False),
    ("dome", "surface3d", [3, 10, 11], None, False),
    ("dome", "waterline", [3, 11], None, False),
    ("dome", "scallop", [3], None, False),
    ("dome", "pencil", [3], None, False),
    ("sign", "profile", [1], None, False),
    ("sign", "contour2027", [2], None, False),
    ("sign", "pocket2d", [2], None, False),
    ("sign", "offsetpocket", [1], None, False),
    ("sign", "vcarve", [5, 6], None, False),
    ("sign", "engrave", [5, 6], None, False),
    ("sign", "chamfer", [6], None, False),
    ("sign", "texture", [3, 5], None, False),
    ("sign", "prism", [5, 6], None, False),
    ("sign", "fluting", [3, 5], None, False),
    ("sign", "moulding", [3], None, False),
    ("sign", "inlay", [5], None, False),
    ("sign", "flatclear", [5], None, False),
    ("sign", "photo", [5], None, False),
    ("tray", "probe", [1], {"_machine": {"probe": {"present": True, "tip_diameter_mm": 2.0, "plate_thickness_mm": 10.0,
                                                   "feed_mm_min": 100.0, "travel_mm": 20.0, "tool_number": 99}}},
     False),
    ("cyl4", "indexed", [5, 6], None, False),
    ("figurine3", "rough3d", [1], None, True),
    ("figurine3", "stockrough", [3], None, True),
    ("figurine3", "surface3d", [3, 11], None, True),
    ("figurine3", "waterline", [3], None, True),
    ("figurine3", "pencil", [3], None, True),
    ("carpe3", "rough3d", [1], None, True),
    ("carpe3", "surface3d", [3], None, True),
    ("cyl4", "wrap_contour", [1, 2, 3], W4, False),
    ("cyl4", "wrap_pocket", [1, 2], W4, False),
    ("cyl4", "wrap_engrave", [5, 6], {"depth": -0.5, "step_down": 0.5}, False),
    ("cyl4", "rotary3d", [3, 5], F4, False),
    ("cyl4", "wrap_contour", [1], dict(W4, _machine={"feed_mode_rotary": "G94"}), False),
    ("cyl4", "rotary3d", [3], dict(F4, _machine={"feed_mode_rotary": "G94"}), False),
    ("twist4", "rotary4_rough", [1, 3], R4, False),
    ("twist4", "rotary4_finish", [3, 11], F4, False),
    ("twist4", "rotary4_rest", [11], F4, False),
    ("twist4", "rotary3d", [6], F4, False),
    ("figurine4", "rotary4_rough", [1, 3], R4, True),
    ("figurine4", "rotary4_finish", [3, 10, 11], F4, True),
    ("figurine4", "rotary4_rest", [11], F4, True),
    ("figurine4", "rotary3d", [3, 11], F4, True),
    ("carpe4", "rotary4_rough", [1], R4, True),
    ("carpe4", "rotary4_finish", [3, 11], F4, True),
]

#: findings expected by construction of the case (not defects): (case id regex, finding code, why, in French)
EXPECTED = [
    (r"^tray__(chamfer|engrave)__", "gouge", "attendu : chanfrein / gravure sur les arêtes du modèle, la matière enlevée "
                                             "est dans la pièce par définition"),
    (r"^plate__threadmill__", "event-undrilled", "attendu : filetage sans perçage avant dans ce cas isolé"),
    (r"^plate__threadmill__", "rapid-material", "attendu : filetage sans perçage avant dans ce cas isolé"),
    (r"^sign__", "gouge", "D3 confiée à la boucle : contrôle matière d'un job dessin 2D (faux positif probable)"),
]

KIND_FR = {
    "millface": "Surfaçage", "offsetpocket": "Poche", "pocket": "Poche (moteur FreeCAD)", "pocket2d": "Poche 2D",
    "adaptive": "Adaptative", "contour2027": "Contour", "profile": "Contour (FreeCAD)", "chamfer": "Chanfrein",
    "engrave": "Gravure", "stockrough": "Ébauche brut", "rough3d": "Ébauche 3D", "flat3d": "Finition des plats",
    "drilling": "Perçage", "helix": "Perçage hélicoïdal", "threadmill": "Filetage", "slot": "Rainure",
    "surface3d": "Finition 3D", "waterline": "Z constant", "scallop": "Crête constante", "pencil": "Reprise de coins",
    "vcarve": "V-carving", "wrap_contour": "Contour enroulé", "wrap_pocket": "Poche enroulée",
    "wrap_engrave": "Gravure enroulée", "rotary3d": "Finition 3D rotative", "rotary4_rough": "Ébauche 4 axes",
    "rotary4_finish": "Finition 4 axes", "rotary4_rest": "Reprise 4 axes",
    "texture": "Texture", "prism": "Prisme", "fluting": "Cannelures", "moulding": "Moulure",
    "inlay": "Incrustation (femelle)", "flatclear": "V-carving + fond plat",
    "photo": "Photo V-carve", "probe": "Palpage + contour", "indexed": "Gravure indexée A90 (3+1)",
}
PART_FR = {"tray": "plateau (STEP)", "plate": "plaque percée (STEP)", "dome": "dôme (STEP)", "sign": "enseigne (SVG)",
           "figurine3": "figurine 3 axes", "carpe3": "carpe 3 axes", "cyl4": "cylindre 4 axes",
           "figurine4": "figurine 4 axes", "twist4": "barre tordue 4 axes", "carpe4": "carpe 4 axes (Ø49)"}


def cases(args):
    out = []
    for part, kind, tools, params, heavy in MATRIX:
        for t in tools:
            cid = "%s__%s__T%d" % (part, kind, t)
            if params and params.get("_machine"):
                cid += "__" + "_".join(k if isinstance(v, dict) else str(v) for k, v in params["_machine"].items())
            if args.only and not re.search(args.only, cid):
                continue
            if heavy and args.skip_heavy:
                continue
            out.append({"id": cid, "part": part, "kind": kind, "tool": t, "params": params or {}, "heavy": heavy})
    return out


def run_case(case, args):
    case = dict(case, out=args.out, library=args.library, machine=args.machine,
                parts={"figurine": args.figurine, "carpe": args.carpe}, resolution=args.resolution)
    spec = os.path.join(args.out, case["id"] + ".case.json")
    with open(spec, "w", encoding="utf-8") as fp:
        json.dump(case, fp, indent=1)
    for ext in (".json", ".nc"):
        p = os.path.join(args.out, case["id"] + ext)
        if os.path.exists(p):
            os.remove(p)
    home = tempfile.mkdtemp(prefix="fraiz-gcode-home-")
    env = dict(os.environ, FREECAD_USER_HOME=home, CAM2027_GCODE_CASE=spec, CAM2027_LANG="en",
               CAM2027_GPU=args.gpu, OPENBLAS_NUM_THREADS="1", CAM2027_GCODE_MOD=args.mod,
               PYTHONDONTWRITEBYTECODE="1")  # never write __pycache__ into an audited installed version
    t0 = time.time()
    log = open(os.path.join(args.out, case["id"] + ".log"), "w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen([args.freecadcmd, "-M", args.mod, os.path.join(HERE, "gcode_case.py")],
                            env=env, stdout=log, stderr=log)
    try:
        proc.wait(timeout=args.timeout_heavy if case["heavy"] else args.timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        # the whole tree: the 4-axis workers are child processes of FreeCADCmd
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        proc.wait()
        timed_out = True
    finally:
        log.close()
    res_path = os.path.join(args.out, case["id"] + ".json")
    res = json.load(open(res_path, encoding="utf-8")) if os.path.isfile(res_path) else {"outcome": "crash"}
    if timed_out:
        res["outcome"] = "timeout"
    res["wall"] = round(time.time() - t0, 1)
    with open(res_path, "w", encoding="utf-8") as fp:
        json.dump(res, fp, ensure_ascii=False, indent=1, default=str)
    return case["id"]


def verify_case(case, out):
    res_path = os.path.join(out, case["id"] + ".json")
    if not os.path.isfile(res_path):
        return {"id": case["id"], "verdict": "NON LANCÉ", "reasons": []}
    res = json.load(open(res_path, encoding="utf-8"))
    row = {"id": case["id"], "part": case["part"], "kind": case["kind"], "tool": case["tool"],
           "seconds": res.get("seconds") or res.get("wall"), "states": res.get("states"),
           "blocked": res.get("blocked"), "export_issues": res.get("export_issues", [])}
    outcome = res.get("outcome")
    if outcome != "exported":
        why = res.get("error") or outcome or "unfinished (last step: %s)" % (res.get("steps") or [["none"]])[-1][0]
        refused = outcome == "exception" and "UserError" in (res.get("error") or "")
        row.update(verdict="REFUS" if refused else "ÉCHEC", reasons=[why], findings=[])
        if outcome == "failed":
            row["reasons"] = ["calcul en échec : %s" % "; ".join("%s %s" % (o, w) for o, w in res.get("op_warnings", []))]
        return row
    text = open(res["gcode"], encoding="utf-8", errors="replace").read()
    findings = gcode_verify.verify(text, res.get("context") or {})
    notes = []
    for pattern, code, why in EXPECTED:
        if re.search(pattern, case["id"]) and any(f[1] == code and f[0] != "info" for f in findings):
            findings = [("info", f[1], f[2]) if f[1] == code else f for f in findings]
            notes.append(why)
    if res.get("blocked"):
        findings.append(("error", "export-blocked", "export blocked by Fraiz: %s" % "; ".join(
            m for lvl, m in res["export_issues"] if lvl == "error")))
    row.update(verdict=gcode_verify.verdict(findings), findings=findings,
               reasons=[f[2] for f in findings if f[0] in ("error", "warning")] + sorted(set(notes)))
    return row


def report(rows, out):
    lines = ["| Pièce | Opération | Fraise | Verdict | Raison | Durée (s) |", "|---|---|---|---|---|---|"]
    for r in rows:
        reasons = "; ".join(r.get("reasons") or []) or "—"
        if len(reasons) > 400:
            reasons = reasons[:400] + "…"
        lines.append("| %s | %s | T%s | %s | %s | %s |" % (
            PART_FR.get(r.get("part"), r.get("part")), KIND_FR.get(r.get("kind"), r.get("kind")), r.get("tool"),
            r["verdict"], reasons.replace("|", "/"), r.get("seconds", "")))
    counts = {}
    for r in rows:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    head = "Bilan : " + ", ".join("%s %d" % (k, v) for k, v in sorted(counts.items()))
    text = head + "\n\n" + "\n".join(lines) + "\n"
    with open(os.path.join(out, "audit.md"), "w", encoding="utf-8") as fp:
        fp.write(text)
    with open(os.path.join(out, "audit.json"), "w", encoding="utf-8") as fp:
        json.dump(rows, fp, ensure_ascii=False, indent=1, default=str)
    return text


def _exported(out, cid):
    path = os.path.join(out, cid + ".json")
    try:
        return json.load(open(path, encoding="utf-8")).get("outcome") == "exported"
    except (OSError, ValueError):
        return False


def seconds_left(deadline):
    """Seconds until ``HH:MM`` today (None without a deadline)."""
    if not deadline:
        return None
    now = time.localtime()
    h, m = (int(x) for x in deadline.split(":"))
    return (h * 3600 + m * 60) - (now.tm_hour * 3600 + now.tm_min * 60 + now.tm_sec)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--freecadcmd", default=FREECADCMD)
    ap.add_argument("--mod", default=os.path.dirname(HERE))
    ap.add_argument("--library", required=True)
    ap.add_argument("--machine", required=True)
    ap.add_argument("--figurine", default=os.path.join(NOTES, "figurine.stl"))
    ap.add_argument("--carpe", default=os.path.join(os.environ.get("USERPROFILE", ""), "Documents",
                                                    "Carpes_Koi_V3_D29_L200.stl"))
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "fraiz-gcode-audit"))
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--only", default="")
    ap.add_argument("--skip-heavy", action="store_true")
    ap.add_argument("--verify-only", action="store_true")
    ap.add_argument("--skip-done", action="store_true", help="do not regenerate cases already exported in --out")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--timeout-heavy", type=int, default=3600)
    ap.add_argument("--resolution", type=float, default=None)
    ap.add_argument("--gpu", default="0")
    ap.add_argument("--deadline", default="", help="HH:MM: no heavy case started after it, a running one is stopped")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    todo = cases(args)
    if not args.verify_only:
        if args.skip_done:
            todo_run = [c for c in todo if not _exported(args.out, c["id"])]
        else:
            todo_run = todo
        light = [c for c in todo_run if not c["heavy"]]
        # the user's own 4-axis chain first (figurine: roughing T3 then finishing T11 ; carp: T1 then T3), then the
        # other 4-axis cases, then 3 axes
        first = ["figurine4__rotary4_rough__T3", "figurine4__rotary4_finish__T11", "carpe4__rotary4_rough__T1",
                 "carpe4__rotary4_finish__T3"]
        heavy = sorted((c for c in todo_run if c["heavy"]), key=lambda c: (
            first.index(c["id"]) if c["id"] in first else len(first), not c["part"].endswith("4")))
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            for cid in pool.map(lambda c: run_case(c, args), light):
                print("done", cid, flush=True)
        for c in heavy:  # one at a time: 4-axis cases already use every core (workers)
            left = seconds_left(args.deadline)
            if left is not None and left < 120:
                print("deadline reached, not started:", c["id"], flush=True)
                continue
            if left is not None:
                args.timeout_heavy = min(args.timeout_heavy, int(left))
            print("done", run_case(c, args), flush=True)
    rows = [verify_case(c, args.out) for c in todo]
    text = report(rows, args.out)
    sys.stdout.buffer.write(text.encode("utf-8"))


if __name__ == "__main__":
    main()
