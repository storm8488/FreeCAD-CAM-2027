# SPDX-License-Identifier: LGPL-2.1-or-later
"""[T1] Matrice de non-régression stratégies × pièces, version testée contre une référence (0.1.6).

    python run_matrix_t1.py --freecad <bin\\freecad.exe> --cur <module> --ref <module 0.1.6> --out <dossier>
                            [--parts plate;dome;C:\\...\\piece.stl] [--strategies a,b,stockrough@bullnose]
                            [--timeout 1200] [--force]

Chaque case (pièce, stratégie[@type d'outil]) tourne dans son propre ``freecad.exe`` (``t1_matrix_case.py``),
la version testée et la référence **en même temps** (mêmes conditions de charge). Un processus dépassant le
temps ou 6 Go est arrêté par son PID (jamais par nom d'image). Les cases déjà faites sont gardées (reprise),
sauf ``--force``. Rapport : ``report.md`` / ``report.json`` (``compare``).
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CASE = os.path.join(HERE, "t1_matrix_case.py")
STRATEGIES = ["profile", "contour2027", "pocket", "offsetpocket", "pocket2d", "adaptive", "drilling", "millface",
              "engrave", "vcarve", "helix", "slot", "stockrough", "stockrough@bullnose", "stockrough@ballend",
              "rough3d", "surface3d", "waterline", "threadmill", "chamfer", "flat3d", "pencil"]
MEM_LIMIT = 6 * 1024 ** 3


def working_set(pid):
    """Mémoire (octets) du processus, ou None s'il n'existe plus."""
    try:
        out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, timeout=20).stdout
    except Exception:
        return None
    line = out.strip().splitlines()[0] if out.strip() else ""
    if not line.startswith('"'):
        return None
    mem = line.split('","')[-1].strip('"').replace("\xa0", "").replace(" ", "").replace(",", "").replace(".", "")
    digits = "".join(ch for ch in mem if ch.isdigit())
    return int(digits) * 1024 if digits else None


def kill_tree(pid):
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)


def run_one(freecad, mod, part, strategy, out, timeout):
    """Une case ; reprise une fois si FreeCAD s'est arrêté avant d'exécuter le script (démarrage raté)."""
    res = _run_one(freecad, mod, part, strategy, out, timeout)
    if res["outcome"].startswith("CRASH") and not res.get("steps"):
        res = _run_one(freecad, mod, part, strategy, out, timeout)
        res["retried"] = True
        json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return res


def _run_one(freecad, mod, part, strategy, out, timeout):
    kind, _, tooltype = strategy.partition("@")
    for p in (out, out + ".fault.txt"):
        if os.path.exists(p):
            os.remove(p)
    home = tempfile.mkdtemp(prefix="t1-home-")
    env = dict(os.environ, FREECAD_USER_HOME=home, CAM2027_LANG="fr", T1_MOD=mod, T1_PART=part,
               T1_STRATEGY=kind, T1_TOOLTYPE=tooltype, T1_OUT=out)
    t0 = time.time()
    proc = subprocess.Popen([freecad, "-M", mod, CASE], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    peak, killed = 0, None
    while proc.poll() is None:
        time.sleep(3)
        mem = working_set(proc.pid) or 0
        peak = max(peak, mem)
        if mem > MEM_LIMIT:
            killed = "memory %.1f GB" % (mem / 1024 ** 3)
        elif time.time() - t0 > timeout:
            killed = "timeout %d s" % timeout
        if killed:
            kill_tree(proc.pid)
            proc.wait()
            break
    res = {}
    if os.path.isfile(out):
        try:
            res = json.load(open(out, encoding="utf-8"))
        except ValueError:
            res = {}
    res["wall_s"] = round(time.time() - t0, 1)
    res["peak_gb"] = round(peak / 1024 ** 3, 2)
    res["exit"] = proc.returncode
    if killed:
        res["outcome"] = "KILLED %s (last step: %s)" % (killed, (res.get("steps") or [["start"]])[-1][0])
    elif res.get("outcome") is None:
        res["outcome"] = "CRASH (exit %s)" % proc.returncode
        fault = out + ".fault.txt"
        if os.path.isfile(fault):
            res["fault"] = open(fault, encoding="utf-8", errors="replace").read()[:3000]
    json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return res


def tag(part, strategy):
    return "%s__%s" % (os.path.splitext(os.path.basename(part))[0][:24].replace(" ", "_"), strategy.replace("@", "-"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--freecad", required=True)
    ap.add_argument("--cur", required=True)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--parts", default="plate;dome;islands;slot;wall;tiny")
    ap.add_argument("--strategies", default=",".join(STRATEGIES))
    ap.add_argument("--timeout", type=int, default=1200)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--only", choices=("cur", "ref"), default=None)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    versions = [v for v in ("cur", "ref") if args.only in (None, v)]
    for part in [p for p in args.parts.split(";") if p]:
        for strategy in args.strategies.split(","):
            outs = {v: os.path.join(args.out, v, tag(part, strategy) + ".json") for v in versions}
            todo = [v for v in versions if args.force or not os.path.isfile(outs[v])]
            if strategy.startswith("contour2027") and "ref" in todo:  # pas dans la 0.1.6
                os.makedirs(os.path.dirname(outs["ref"]), exist_ok=True)
                json.dump({"outcome": "n/a"}, open(outs["ref"], "w"))
                todo.remove("ref")
            res = {}
            threads = []
            for v in todo:
                os.makedirs(os.path.dirname(outs[v]), exist_ok=True)
                mod = args.cur if v == "cur" else args.ref
                th = threading.Thread(target=lambda v=v, mod=mod: res.__setitem__(
                    v, run_one(args.freecad, mod, part, strategy, outs[v], args.timeout)))
                th.start()
                threads.append(th)
            for th in threads:
                th.join()
            for v in todo:
                r = res[v]
                print("%-4s %-26s %-20s %-28s %7.1fs cmds %-7s vol %-9s gouge %s" % (
                    v, os.path.basename(part)[:26], strategy, str(r.get("outcome"))[:28], r.get("wall_s", 0),
                    r.get("commands"), (r.get("check") or {}).get("removed_cm3"), (r.get("check") or {}).get("gouge_max")))
                sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
