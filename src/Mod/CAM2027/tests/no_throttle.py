# SPDX-License-Identifier: LGPL-2.1-or-later
"""Coupe le bridage d'énergie de Windows 11 (EcoQoS) pour le processus courant.

Un FreeCADCmd sans fenêtre est bridé après quelques secondes : le temps réel devient 5 à 15 fois le temps
processeur, ce qui fausse les durées des tests et des bancs. À appeler au début de ``run_all.py`` et des bancs
sans interface, avant toute mesure de durée.
"""

import os

PROCESS_POWER_THROTTLING = 4  # ProcessPowerThrottling (PROCESS_INFORMATION_CLASS)
EXECUTION_SPEED = 0x1  # PROCESS_POWER_THROTTLING_EXECUTION_SPEED


def _api():
    import ctypes
    from ctypes import wintypes

    class State(ctypes.Structure):
        _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    for name in ("SetProcessInformation", "GetProcessInformation"):
        getattr(k32, name).argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        getattr(k32, name).restype = wintypes.BOOL
    return ctypes, k32, State


def disable():
    """Retire le bridage de vitesse d'exécution ; ``True`` si Windows l'a accepté (``False`` ailleurs)."""
    if os.name != "nt":
        return False
    try:
        ctypes, k32, State = _api()
        state = State(1, 0, 0)
        k32.GetProcessInformation(k32.GetCurrentProcess(), PROCESS_POWER_THROTTLING, ctypes.byref(state),
                                  ctypes.sizeof(state))  # autres réglages (résolution du minuteur) gardés
        state.Version = 1
        state.ControlMask |= EXECUTION_SPEED  # contrôlé par nous, état « non bridé »
        state.StateMask &= ~EXECUTION_SPEED
        return bool(k32.SetProcessInformation(k32.GetCurrentProcess(), PROCESS_POWER_THROTTLING,
                                              ctypes.byref(state), ctypes.sizeof(state)))
    except Exception:  # Windows trop ancien : rien à couper
        return False


def state():
    """``(ControlMask, StateMask)`` du processus courant, ou ``None`` si Windows ne sait pas le dire."""
    if os.name != "nt":
        return None
    try:
        ctypes, k32, State = _api()
        st = State(1, 0, 0)
        if not k32.GetProcessInformation(k32.GetCurrentProcess(), PROCESS_POWER_THROTTLING, ctypes.byref(st),
                                         ctypes.sizeof(st)):
            return None
        return st.ControlMask, st.StateMask
    except Exception:
        return None
