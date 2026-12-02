# SPDX-License-Identifier: LGPL-2.1-or-later
"""Hauteurs de la finition 3D rotative (``rotary.RotaryModel.heights``, une par angle) dans des processus à part.

Pour chaque angle, la pièce est tournée, ses facettes sous la fraise forment une surface OpenCamLib et
``BatchDropCutter`` y pose la fraise : la surface ne peut pas être construite une fois pour toutes (la fraise
descend toujours selon -Z, c'est la pièce qui tourne). Sur la figurine (578 258 triangles, brut R 40) : 0,3 s par
angle, près de 480 angles, dont de longs appels C++ (``setSTL``, ``run``) qui ne rendent pas la main à
l'interface. Ici les angles sont répartis entre des processus Python de FreeCAD (``bin/python.exe``) qui
reçoivent la pièce une fois ; l'interface attend en gardant la main, « Arrêter le calcul » les arrête aussitôt.
Même fonction, mêmes triangles, même fraise : mêmes hauteurs qu'en série.

Le même fichier sert de programme aux processus (``python.exe parallel_rotary.py tâche.npz résultat.npy``).
"""

import os
import subprocess
import sys
import tempfile

#: désactive le calcul parallèle (``0``) ; ``1`` l'impose aussi en console
ENV_SWITCH = "CAM2027_PARALLEL_ROTARY"
MAX_WORKERS = 8
#: en dessous, en série (le démarrage des processus, 1 s environ, coûterait plus qu'il ne rapporte)
MIN_TRIANGLE_ANGLES = 2000000


def _python():
    import FreeCAD

    exe = os.path.join(FreeCAD.getHomePath(), "bin", "python.exe")
    return exe if os.path.isfile(exe) else None


def _gui_up():
    try:
        import FreeCAD

        return bool(FreeCAD.GuiUp)
    except Exception:
        return False


def wanted(model, jobs):
    mode = os.environ.get(ENV_SWITCH)
    if mode == "0" or not jobs:
        return False
    return mode == "1" or (_gui_up() and len(model.f) * len(jobs) >= MIN_TRIANGLE_ANGLES)


def heights(model, jobs, spec, reach, stop=None, bodies=None):
    """Hauteurs ``model.heights(theta, xs, fraise(spec), reach, dy, bodies)`` de chaque ``(theta, xs)`` ou
    ``(theta, xs, dy)`` de ``jobs``, dans l'ordre ; None si le calcul parallèle est indisponible ou en échec
    (l'appelant calcule en série)."""
    import numpy as np

    from . import workers

    exe = _python()
    if exe is None:
        return None
    n = max(1, min(MAX_WORKERS, (os.cpu_count() or 2) - 1, len(jobs)))
    chunks = [list(range(len(jobs)))[k::n] for k in range(n)]  # en alternance : charge équilibrée
    tmp = tempfile.mkdtemp(prefix="cam2027-rotary-")
    model_path = os.path.join(tmp, "model.npz")
    np.savez(model_path, v=model.v, f=model.f, y=model.y, z=model.z, r_all=np.array(model._r_all()))
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(os.path.dirname(here))  # dossier du module CAM2027 (paquet cam2027)
    procs = []
    results = [None] * len(jobs)
    # un seul fil OpenBLAS : importer numpy engageait 2,9 Go par processus (tampons par fil) pour des calculs
    # élément par élément (8 processus ≈ 23 Go sur la figurine, mémoire de Windows saturée)
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1")
    try:
        for w, idx in enumerate(chunks):
            task = os.path.join(tmp, "task%d.npz" % w)
            out = os.path.join(tmp, "out%d.npz" % w)
            xs = [np.asarray(jobs[i][1], dtype=float) for i in idx]
            np.savez(task, model=np.array(model_path), root=np.array(root), spec=np.array(repr(tuple(spec))),
                     reach=np.array(float(reach)), thetas=np.array([jobs[i][0] for i in idx], dtype=float),
                     dys=np.array([jobs[i][2] if len(jobs[i]) > 2 else 0.0 for i in idx], dtype=float),
                     bodies=np.array(repr(tuple(tuple(map(float, b)) for b in bodies or ()))),
                     sizes=np.array([len(x) for x in xs], dtype=np.int64),
                     xs=np.concatenate(xs) if xs else np.zeros(0))
            procs.append((workers.start([exe, "-I", os.path.abspath(__file__), task, out], env=env,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL), idx, out))
        from . import progress

        base = progress.current()["done"] if progress.active() else 0
        progress.ensure_work(len(jobs))

        def check():
            """Appelée à chaque tour de l'attente : angles faits par les processus (avancement), puis l'arrêt."""
            progress.advance(base + sum(_done(o) for _p, _i, o in procs))
            return bool(stop is not None and stop())

        if not workers.wait([p for p, _i, _o in procs], check, label="rotary 3D finishing"):
            return None
        progress.advance(base + len(jobs))
        for p, idx, out in procs:
            if p.returncode != 0 or not os.path.isfile(out):
                return None
            data = np.load(out)
            z, sizes = data["z"], data["sizes"]
            for i, a, b in zip(idx, np.cumsum(sizes) - sizes, np.cumsum(sizes)):
                results[i] = z[a:b]
    finally:
        for p, _i, _o in procs:
            if p.poll() is None:
                p.kill()
                try:
                    p.wait(5)
                except Exception:
                    pass
        for name in os.listdir(tmp):
            try:
                os.remove(os.path.join(tmp, name))
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass
    return results


def _done(out):
    """Angles déjà faits par le processus qui écrit ``out`` (fichier d'avancement), 0 s'il n'y en a pas."""
    try:
        with open(out[:-4] + ".progress", "r") as f:
            return int(f.read() or 0)
    except (OSError, ValueError):
        return 0


def _report(out, n):
    """Avancement du processus : ``n`` angles faits (fichier remplacé d'un coup : jamais lu à moitié)."""
    path = out[:-4] + ".progress"
    try:
        with open(path + ".tmp", "w") as f:
            f.write(str(n))
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def _worker(task, out):
    import ast

    bindir = os.path.dirname(sys.executable)
    for d in (bindir, os.path.join(os.path.dirname(bindir), "lib")):
        if os.path.isdir(d):
            sys.path.insert(0, d)
            os.add_dll_directory(d)
    import numpy as np

    t = np.load(task)
    sys.path.insert(0, str(t["root"]))
    kept = dict(globals())  # FreeCAD 26 : cet import retire des globales du script (comme parallel_levels)
    import FreeCAD  # noqa: F401
    globals().update((k, v) for k, v in kept.items() if k not in globals())
    from cam2027.project import rotary

    m = np.load(str(t["model"]))
    model = rotary.RotaryModel.__new__(rotary.RotaryModel)
    model.v, model.f, model.y, model.z = m["v"], m["f"], m["y"], m["z"]
    model.r_all = float(m["r_all"])
    bodies = ast.literal_eval(str(t["bodies"]))
    cutter = rotary.cutter_from_spec(ast.literal_eval(str(t["spec"])))
    reach = float(t["reach"])
    sizes = t["sizes"]
    xs_all = t["xs"]
    zs = []
    for theta, dy, a, b in zip(t["thetas"].tolist(), t["dys"].tolist(), (np.cumsum(sizes) - sizes).tolist(),
                               np.cumsum(sizes).tolist()):
        zs.append(model.heights(theta, xs_all[a:b], cutter, reach, dy, bodies))
        _report(out, len(zs))
    part = out[:-4] + ".part.npz"
    np.savez(part, z=np.concatenate(zs) if zs else np.zeros(0), sizes=sizes)
    os.replace(part, out)  # le fichier n'apparaît qu'entier


if __name__ == "__main__":
    _worker(sys.argv[1], sys.argv[2])
