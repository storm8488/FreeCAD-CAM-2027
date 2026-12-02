# SPDX-License-Identifier: LGPL-2.1-or-later
"""[F5] Faces de la surface 3D d'un gros maillage (``importers.mesh_to_surface``) construites en parallèle.

Sur la carpe koï (1 152 960 triangles), la construction des faces par OpenCascade (``makeShapeFromMesh``, par
blocs de ``importers.MESH_SURFACE_CHUNK`` triangles) prenait l'essentiel de l'import : environ 0,45 s de
processeur par bloc, 288 blocs, un seul cœur. Les blocs sont indépendants : ici, des processus Python de FreeCAD
(``bin/python.exe``) construisent chacun une suite de blocs avec la même fonction (``importers._surface_chunk``),
les rendent au format binaire d'OpenCascade (``exportBinary`` : coordonnées exactes, environ dix fois plus rapide
à relire qu'à construire), et FreeCAD les relit au fur et à mesure. Mêmes faces, mêmes sommets, même découpage en
blocs que la construction en série : ``sim._mesh_source`` les reconnaît de la même façon.

Petit maillage ou processus indisponibles : None, la construction se fait en série comme avant (petit : peu de
blocs ; FreeCAD sans ``python.exe`` : jamais dans Fraiz). Processus en échec (arrêté, tué, figé, résultat
incomplet) : ``WorkerFailure``, **jamais** de reprise en série dans le fil de l'interface (retour utilisateur nuit 6,
point 9 : une reprise en série avait figé Fraiz et fait perdre un projet) ; l'appelant affiche un message clair.
Le même fichier sert de programme aux processus (``python.exe parallel_surface.py tâche``).
"""

import json
import os
import subprocess
import sys
import tempfile
import time

#: désactive la construction parallèle (``0``)
ENV_SWITCH = "CAM2027_PARALLEL_SURFACE"
#: processus au plus (chacun relit le maillage : environ 0,5 Go par processus pour la carpe)
MAX_WORKERS = 8
#: en dessous, en série (démarrer les processus coûterait plus que les quelques blocs à construire)
MIN_FACETS = 100000
#: blocs par fichier rendu (FreeCAD relit les fichiers pendant que les processus continuent)
BATCH_CHUNKS = 4
#: sans nouveau fichier depuis ``STALL_S`` secondes : processus tenus pour figés (``WorkerFailure``)
STALL_S = 120.0
POLL_S = 0.02


class WorkerFailure(Exception):
    """Construction parallèle en échec (texte : la cause, en anglais, pour le message et le journal)."""


def _python():
    import FreeCAD

    exe = os.path.join(FreeCAD.getHomePath(), "bin", "python.exe")
    return exe if os.path.isfile(exe) else None


def _command(task):
    return [_python(), os.path.abspath(__file__), task]


def _keep_gui_alive():
    from .operations import keep_gui_alive

    keep_gui_alive()


def _batch_path(folder, k):
    return os.path.join(folder, "b%06d.bin" % k)


#: [P2] ``surface`` accepte ``keep`` (fichiers des blocs gardés : cache des surfaces rouvertes, ``importers``)
KEEPS_BATCHES = True


def surface(mesh, tolerance, keep=None):
    """``Part.Compound`` des blocs de faces de ``mesh`` (``Mesh.Mesh``), comme
    ``importers._surface_from_topology(*mesh.Topology, tolerance)``, construit dans des processus ; None si le
    maillage est petit ou si le calcul parallèle est indisponible (à faire en série) ; ``WorkerFailure`` si un
    processus échoue (rien à refaire en série ici). [P2] ``keep`` : dossier existant où les processus écrivent
    les fichiers des blocs (``b000000.bin``...), laissés en place : rien de plus à écrire pour l'interface."""
    from . import importers, workers

    if os.environ.get(ENV_SWITCH) == "0":
        return None
    facets = mesh.CountFacets
    chunk = importers.MESH_SURFACE_CHUNK
    if facets < MIN_FACETS or facets <= chunk:
        return None
    chunks = (facets + chunk - 1) // chunk
    count = max(1, min(MAX_WORKERS, (os.cpu_count() or 2) - 1, chunks))
    if count < 2 or _python() is None:
        return None
    import Part

    batches = [(s, min(s + BATCH_CHUNKS, chunks)) for s in range(0, chunks, BATCH_CHUNKS)]
    # suites contiguës de fichiers, réparties à parts égales
    shares = [list(range(len(batches)))[w * len(batches) // count:(w + 1) * len(batches) // count]
              for w in range(count)]
    tmp = tempfile.mkdtemp(prefix="cam2027-surface-")
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(os.path.dirname(here))  # dossier du module CAM2027 (paquet cam2027)
    procs = []
    try:
        source = os.path.join(tmp, "mesh.bms")  # format binaire de FreeCAD : points et facettes tels quels
        mesh.write(source)
        for w, share in enumerate(s for s in shares if s):
            task = os.path.join(tmp, "task%d.json" % w)
            with open(task, "w", encoding="utf-8") as fp:
                json.dump({"root": root, "mesh": source, "tolerance": tolerance, "chunk": chunk, "dir": keep or tmp,
                           "batches": [[k, batches[k][0], batches[k][1]] for k in share]}, fp)
            procs.append(workers.start(_command(task), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        parts = [None] * len(batches)
        left = set(range(len(batches)))
        last = time.time()
        while left:
            for k in sorted(left):
                path = _batch_path(keep or tmp, k)
                if not os.path.isfile(path):
                    continue
                shape = Part.Shape()
                shape.importBinary(path)
                kids = shape.childShapes()
                if len(kids) != batches[k][1] - batches[k][0]:
                    raise WorkerFailure("worker result %d has %d face blocks instead of %d"
                                        % (k, len(kids), batches[k][1] - batches[k][0]))
                parts[k] = kids
                left.discard(k)
                last = time.time()
                if keep is None:
                    os.remove(path)
                _keep_gui_alive()
            if not left:
                break
            dead = [p.returncode for p in procs if p.poll() not in (None, 0)]
            if dead:  # un processus arrêté, tué ou planté : inutile d'attendre les autres
                raise WorkerFailure("a worker process stopped with exit code %d" % dead[0])
            if all(p.poll() is not None for p in procs):
                if not any(os.path.isfile(_batch_path(keep or tmp, k)) for k in left):
                    raise WorkerFailure("the worker processes ended without building %d face blocks" % len(left))
                continue
            if time.time() - last > STALL_S:
                raise WorkerFailure("no worker progress for %.0f s" % STALL_S)
            _keep_gui_alive()
            time.sleep(POLL_S)
        return Part.Compound([c for kids in parts for c in kids])
    except WorkerFailure:
        raise
    except Exception as exc:  # fichier temporaire, lecture d'un résultat... : même message, sans série
        raise WorkerFailure("%s: %s" % (type(exc).__name__, exc))
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
        for p in procs:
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


def _worker(task):
    bindir = os.path.dirname(sys.executable)
    for d in (bindir, os.path.join(os.path.dirname(bindir), "lib")):
        if os.path.isdir(d):
            sys.path.insert(0, d)
            os.add_dll_directory(d)
    with open(task, encoding="utf-8") as fp:
        t = json.load(fp)
    sys.path.insert(0, t["root"])
    kept = dict(globals())  # FreeCAD 26 : cet import retire json, os... des globales du script
    import FreeCAD  # noqa: F401
    globals().update((k, v) for k, v in kept.items() if k not in globals())
    import Mesh
    import Part
    import numpy

    from cam2027.project.importers import _surface_chunk

    points, facets = Mesh.Mesh(t["mesh"]).Topology
    chunk = t["chunk"]
    for k, first, end in t["batches"]:
        shapes = []
        for c in range(first, end):
            block = numpy.asarray(facets[c * chunk:(c + 1) * chunk], dtype=numpy.int64).reshape(-1, 3)
            shapes.append(_surface_chunk(points, block, t["tolerance"]))
        out = _batch_path(t["dir"], k)
        Part.Compound(shapes).exportBinary(out + ".part")
        os.replace(out + ".part", out)


if __name__ == "__main__":
    _worker(sys.argv[1])
