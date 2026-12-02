# SPDX-License-Identifier: LGPL-2.1-or-later
"""Processus de calcul parallèle (niveaux de l'ébauche 3D, poche, adaptative, Z constant, maillage du brut).

Deux défauts vus par T3 (nuit 3) :

- un processus peut rester figé sans jamais finir : un processus de niveaux immobile 10 min (1 s de processeur,
  31 fils en attente) pendant que les autres avaient fini ; relancé seul sur la même tâche il finit en 1 s.
  L'appelant attendait sans limite : calcul gelé en console, « Arrêter » seul recours dans l'interface. ``wait``
  arrête un processus encore là longtemps après le premier fini de son lot ; l'appelant refait le calcul en série
  (le chemin de référence), avec le même résultat ;
- FreeCAD arrêté pendant un calcul (plantage, fermeture, processus tué) laissait ses processus de calcul
  tourner seuls : 7 orphelins figés à 3 Go chacun, 19 Go de mémoire virtuelle pris jusqu'à ce qu'on les tue.
  ``start`` les rattache à un objet « job » Windows fermé avec FreeCAD (``KILL_ON_JOB_CLOSE``).
"""

import os
import subprocess
import time

#: un processus est tenu pour figé au-delà de ``STALL_MIN_S`` + ``STALL_FACTOR`` x le temps du premier fini (le
#: travail est réparti en parts égales entre les processus)
STALL_FACTOR = 4.0
STALL_MIN_S = 30.0

_JOB = []  # poignée de l'objet job Windows, créé au premier processus
_LIVE = []  # processus lancés par ``start`` (``live``, ``stop_all``)


def _job():
    if _JOB:
        return _JOB[0]
    _JOB.append(None)
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", ctypes.c_uint64 * 6),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        handle = k32.CreateJobObjectW(None, None)
        info = Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if handle and k32.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):  # Extended...
            _JOB[0] = (k32, handle)
    except Exception:  # pas de job : les processus ne sont pas rattachés, comme avant
        _JOB[0] = None
    return _JOB[0]


PARAMS = "User parameter:BaseApp/Preferences/CAM2027"


def low_priority():
    """Réglage « processus de calcul en priorité basse » (faux par défaut)."""
    try:
        import FreeCAD

        return FreeCAD.ParamGet(PARAMS).GetBool("LowPriorityWorkers", False)
    except Exception:
        return False


def set_low_priority(value):
    import FreeCAD

    FreeCAD.ParamGet(PARAMS).SetBool("LowPriorityWorkers", bool(value))


def full_speed(handle=None):
    """Retire le processus ``handle`` (Fraiz lui-même si None) du « mode efficacité » de Windows 11
    (``ProcessPowerThrottling``, EcoQoS) : Fraiz en arrière-plan (l'utilisateur dans un jeu ou une autre fenêtre
    pendant un long calcul), Windows le cantonnait aux cœurs lents avec ses propres processus de calcul ; son fil
    d'interface, prêt mais sans processeur, faisait « Ne répond pas » (mesuré nuit 6 : 2 % d'un cœur). Vrai si fait."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class State(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.SetProcessInformation.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        state = State(1, 0x1, 0x0)  # EXECUTION_SPEED géré, non bridé
        h = k32.GetCurrentProcess() if handle is None else wintypes.HANDLE(handle)
        return bool(k32.SetProcessInformation(h, 4, ctypes.byref(state), ctypes.sizeof(state)))  # ProcessPowerThrottling
    except Exception:
        return False


def start(args, **kw):
    """``subprocess.Popen(args, **kw)`` sans fenêtre, rattaché au job de FreeCAD (arrêté avec lui)."""
    kw.setdefault("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0))
    # priorité normale par défaut : en « inférieure à la normale », toute charge normale (un jeu, d'autres calculs)
    # les affamait (3 s de processeur en 2,5 min, mesure de l'utilisateur, nuit 6) ; l'interface reste servie par
    # ``full_speed``. Réglage ``low_priority`` : pour garder la machine fluide pendant un long calcul.
    if low_priority():
        kw["creationflags"] |= getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    # un seul fil OpenBLAS (sauf valeur déjà choisie) : importer numpy engageait 2,9 Go par processus (tampons par
    # fil), la mémoire de Windows saturait avec 8 processus ; les calculs des processus n'en dépendent pas
    env = dict(os.environ if kw.get("env") is None else kw["env"])
    env.setdefault("OPENBLAS_NUM_THREADS", "1")
    kw["env"] = env
    proc = subprocess.Popen(args, **kw)
    _LIVE[:] = [p for p in _LIVE if p.poll() is None] + [proc]
    full_speed(int(proc._handle) if os.name == "nt" else None)  # priorité basse, mais pas bridés par Windows
    job = _job()
    if job is not None:
        try:
            import ctypes
            from ctypes import wintypes

            k32, handle = job
            k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
            k32.AssignProcessToJobObject(handle, int(proc._handle))
        except Exception:
            pass
    return proc


def _ui():
    from .operations import _gui_up

    return _gui_up()


class WorkerFailed(Exception):
    """Calcul annulé : un processus de calcul est sorti en échec ou figé (dans l'interface)."""


def _failure(template, **params):
    """Erreur affichée à l'utilisateur (``UserError``) ; dit où le projet a été enregistré avant le calcul
    (``recovery``)."""
    from ..i18n import UserError
    from . import recovery

    cls = type("WorkerFailedError", (UserError, WorkerFailed), {})
    if recovery.LAST.get("path"):
        return cls(template + " A copy of the project was saved before the computation: {path}",
                   path=recovery.LAST["path"], **params)
    return cls(template, **params)


def failed(proc):
    """Processus de calcul ``proc`` sorti en échec (tué, plantage, mémoire) : dans l'interface, le calcul est annulé
    par une erreur claire (``UserError``) ; avant, l'appelant le refaisait en série dans le fil de l'interface
    (« Ne répond pas » de longues minutes, retour de l'utilisateur, point 9 de la nuit 6). En console : None,
    l'appelant calcule en série comme avant."""
    if not _ui():
        return None
    raise _failure("A computation process stopped unexpectedly (exit code {code}): the computation was cancelled "
                   "so that Fraiz stays responsive. Run the computation again; if this happens again, close other "
                   "programs to free memory.", code=proc.returncode)


def live():
    """Processus de calcul lancés par ``start`` encore vivants."""
    _LIVE[:] = [p for p in _LIVE if p.poll() is None]
    return list(_LIVE)


def kill_workers(procs, timeout=5.0):
    """Arrête les processus ``procs`` encore vivants : tous d'abord, puis l'attente de leur fin (``timeout`` en
    tout). Jamais interrompu par « Arrêter le calcul » (``operations.GuiTicker.PROTECTED``) : avant, l'arrêt répété
    toutes les 0,3 s tombait dans l'attente du 1er processus tué (1 Go à libérer) et les 7 autres continuaient
    (retour de l'utilisateur, carpe koï, nuit 6)."""
    alive = [p for p in procs if p.poll() is None]
    for p in alive:
        try:
            p.kill()
        except OSError:
            pass
    end = time.time() + timeout
    for p in alive:
        try:
            p.wait(max(0.0, end - time.time()))
        except Exception:
            pass


def stop_all():
    """Arrête tous les processus de calcul encore vivants : ceux d'un calcul précédent (arrêté, interrompu) quand
    un nouveau calcul commence, et ceux d'un calcul qu'on vient d'arrêter. Protégé comme ``kill_workers``."""
    kill_workers(live())
    live()


def wait(procs, stop=None, poll=0.05, label="parallel computation"):
    """Attend la fin des processus ``procs`` (``subprocess.Popen``) en gardant l'interface vivante.

    Retourne True quand tous ont fini ; False si un processus figé a été arrêté (calcul à refaire en série) ;
    None si ``stop()`` devient vrai (« Arrêter le calcul »)."""
    import FreeCAD

    from .operations import keep_gui_alive

    t0 = time.time()
    first = None
    while True:
        alive = [p for p in procs if p.poll() is None]
        if not alive:
            return True
        if stop is not None and stop():
            return None
        dead = [p for p in procs if p.returncode not in (None, 0)]
        if dead and _ui():  # un processus tué ou planté : calcul annulé tout de suite, les autres arrêtés
            kill_workers(procs)
            failed(dead[0])
        elapsed = time.time() - t0
        if first is None and len(alive) < len(procs):
            first = elapsed
        if first is not None and elapsed > STALL_MIN_S + STALL_FACTOR * first:
            kill_workers(alive)
            if _ui():  # jamais refait en série dans le fil de l'interface
                FreeCAD.Console.PrintWarning("CAM2027 %s: %d process(es) stalled after %.0f s, computation "
                                             "cancelled\n" % (label, len(alive), elapsed))
                raise _failure("A computation process stopped responding: the computation was cancelled so that "
                               "Fraiz stays responsive. Run the computation again.")
            FreeCAD.Console.PrintWarning("CAM2027 %s: %d process(es) stalled after %.0f s (others done in %.1f s), "
                                         "computed again in series\n" % (label, len(alive), elapsed, first))
            return False
        keep_gui_alive()
        time.sleep(poll)
