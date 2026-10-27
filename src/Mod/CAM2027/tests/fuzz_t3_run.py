# SPDX-License-Identifier: LGPL-2.1-or-later
"""[T3] Lanceur de ``fuzz_t3.py`` : relance FreeCADCmd après un plantage ou un gel, au cas suivant.

    python fuzz_t3_run.py <FreeCADCmd.exe> <dossier du module> <journal.jsonl> [random|limits]

Un ``start`` sans ``end`` dans le journal = le cas a planté (code de retour gardé) ou gelé (``timeout`` du
cas, ou mémoire au-delà de ``T3_MAX_GB`` : processus arrêté par son PID). Variables ``T3_*`` transmises.
"""

import json
import os
import subprocess
import sys
import time


def last_state(log):
    started, ended, done = None, set(), False
    if os.path.exists(log):
        for line in open(log, encoding="utf-8"):
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("ev") == "start":
                started = ev["i"]
            elif ev.get("ev") in ("end", "crash"):
                ended.add(ev["i"])
            elif ev.get("ev") == "done":
                done = True
    return started, ended, done


def rss_gb(pid):
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-c", "(Get-Process -Id %d).WorkingSet64" % pid],
                             capture_output=True, text=True, timeout=20).stdout.strip()
        return int(out) / 1e9 if out else 0.0
    except Exception:
        return 0.0


def main(fc, mod, log, mode="random"):
    max_gb = float(os.environ.get("T3_MAX_GB", "6"))
    first = 0
    while True:
        started, ended, done = last_state(log)
        if done:
            return
        if started is not None and started not in ended:
            first = started + 1
        elif started is not None:
            first = started + 1
        env = dict(os.environ, T3_LOG=log, T3_MODE=mode, T3_FIRST=str(first))
        t0 = time.time()
        proc = subprocess.Popen([fc, "-M", mod, os.path.join(mod, "tests", "fuzz_t3.py")], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        peak, killed = 0.0, None
        while proc.poll() is None:
            time.sleep(5)
            gb = rss_gb(proc.pid)
            peak = max(peak, gb)
            if gb > max_gb:
                killed = "memory %.1f GB" % gb
                proc.kill()  # par PID, jamais par nom d'image
            # gel sans retour à Python (le minuteur du cas ne peut pas tourner) : journal immobile
            idle = time.time() - os.path.getmtime(log) if os.path.exists(log) else 0.0
            if idle > float(os.environ.get("T3_CASE_TIMEOUT", "150")) + 90 and time.time() - t0 > 120:
                killed = "no progress for %.0f s" % idle
                proc.kill()
        code = proc.wait()
        started, ended, done = last_state(log)
        if started is not None and started not in ended:
            with open(log, "a", encoding="utf-8") as fp:
                fp.write(json.dumps({"ev": "crash", "i": started, "code": code, "killed": killed,
                                     "peak_gb": round(peak, 2), "seconds": round(time.time() - t0, 1)}) + "\n")
        elif not done and code != 0:
            with open(log, "a", encoding="utf-8") as fp:
                fp.write(json.dumps({"ev": "abort", "after": started, "code": code}) + "\n")
            if started is None:
                return


if __name__ == "__main__":
    main(*sys.argv[1:])
