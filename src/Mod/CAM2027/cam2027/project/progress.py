# SPDX-License-Identifier: LGPL-2.1-or-later
"""Avancement réel d'un long calcul de parcours (4 axes, finition 3D rotative) et temps restant estimé.

Le calcul compte son travail en unités (un angle calculé par OpenCamLib dans un processus de calcul ou en
série) : ``begin`` (total prévu, estimation d'avant le lancement), ``advance`` (unités faites), ``add_work``
(travail de plus découvert en route : subdivisions, passes inclinées), ``end``. L'interface lit ``current()``
(ou s'abonne par ``add_listener``) et affiche ``text(état)`` ; ce module n'affiche rien lui-même et ne rend pas la
main à l'interface (``operations.keep_gui_alive`` le fait).

Temps restant : durée totale = (1 - f) x estimation + f x durée mesurée (temps passé / f), ``f`` la part faite ;
l'estimation d'avant le lancement compte seule au début, la vitesse mesurée seule à la fin.

Part affichée (``shown``, N6 FZ8, constats C041/C044) : le calcul a plusieurs étapes (passes radiales,
subdivisions, passe inclinée) dont le travail dépasse parfois le plan ; ``done / total`` reculait alors (82 % ->
73 %, 99 % -> 79 %). La part affichée part de sa valeur au moment où le travail grandit et va jusqu'à 1 sur le
travail restant : elle ne recule jamais, et n'atteint 100 % qu'à ``finish``. ``phase(nom)`` nomme l'étape en cours
dans le texte ; ``phase(nom, busy=True)`` : étape sans unités (maillage allégé, carte de la matière restante),
affichée avec son temps écoulé au lieu d'un « 0 % » figé (C038, C043).
"""

import math
import time

_clock = time.monotonic
_STATE = {}
_LISTENERS = []


def begin(label, total, estimate=None):
    """Nouveau calcul ``label`` de ``total`` unités, ``estimate`` secondes prévues (None : inconnue)."""
    _STATE.clear()
    _STATE.update(label=label, done=0, total=max(0, int(total)), estimate=estimate, t0=_clock(), f0=0.0, d0=0,
                  phase=None, busy=False, finished=False, waited=0.0)
    _STATE["phase_t0"] = _STATE["t0"]
    _notify()


def phase(name, busy=False):
    """Étape ``name`` (texte anglais, traduit à l'affichage) ; ``busy`` : sans unités, temps écoulé affiché."""
    if _STATE:
        _leave_busy()
        _STATE.update(phase=name, busy=bool(busy), phase_t0=_clock())
        _notify()


def relabel(label):
    """Opération suivante d'un calcul de plusieurs opérations (``rotary.batch_progress``) : son nom, étape
    effacée ; travail, durée estimée et temps restant restent ceux de tout le lot."""
    if _STATE:
        _leave_busy()
        _STATE.update(label=label, phase=None, busy=False, phase_t0=_clock())
        _notify()


def _leave_busy():
    """Fin d'une étape sans unités : son temps ne compte pas dans la vitesse mesurée (ni dans l'estimation, qui ne
    le prévoit pas : la carte de la matière restante de la reprise n'y est pas)."""
    if _STATE.get("busy"):
        _STATE["waited"] += max(0.0, _clock() - _STATE["phase_t0"])
        _STATE["busy"] = False


def active():
    return bool(_STATE)


def advance(done):
    """``done`` unités faites en tout (jamais en arrière) ; le total suit s'il est dépassé."""
    if not _STATE:
        return
    done = max(int(done), _STATE["done"])
    if done == _STATE["done"]:
        return
    if done > _STATE["total"]:
        _rebase()
        _STATE["total"] = done
    _STATE["done"] = done
    _leave_busy()
    _notify()


def step(n=1):
    """``n`` unités de plus faites."""
    if _STATE:
        advance(_STATE["done"] + n)


def add_work(n):
    """``n`` unités de plus à faire que prévu."""
    if _STATE and n > 0:
        _rebase()
        _STATE["total"] += int(n)
        _notify()


def ensure_work(n):
    """Au moins ``n`` unités restant à faire (le calcul en demande autant maintenant)."""
    if _STATE:
        missing = _STATE["done"] + int(n) - _STATE["total"]
        if missing > 0:
            add_work(missing)


def finish():
    """Tout le travail fait (100 %), avant ``end``."""
    if _STATE:
        advance(max(_STATE["done"], _STATE["total"]))
        _STATE["finished"] = True
        _notify()


def _shown():
    """Part affichée : de ``f0`` (au dernier agrandissement du travail, ``d0`` unités faites) à 1 sur le reste ;
    au plus 99 % avant ``finish``."""
    f0, d0, done, total = _STATE["f0"], _STATE["d0"], _STATE["done"], _STATE["total"]
    if _STATE["finished"]:
        return 1.0
    f = f0 + (1.0 - f0) * (done - d0) / float(total - d0) if total > d0 else f0
    return min(f, 0.99)


def _rebase():
    """Avant que le travail grandisse : la part affichée repart d'ici."""
    _STATE["f0"], _STATE["d0"] = _shown(), _STATE["done"]


def end():
    _STATE.clear()


def current():
    """État ``{label, done, total, fraction, elapsed, remaining, estimate}`` (secondes ; ``remaining`` None si
    inconnu) ; None hors calcul."""
    if not _STATE:
        return None
    done, total, est = _STATE["done"], _STATE["total"], _STATE["estimate"]
    elapsed = max(0.0, _clock() - _STATE["t0"])
    waited = _STATE["waited"] + (max(0.0, _clock() - _STATE["phase_t0"]) if _STATE["busy"] else 0.0)
    work = max(0.0, elapsed - waited)  # temps des unités : sans les étapes sans unités
    f = min(1.0, done / float(total)) if total else 0.0
    if f >= 1.0:
        remaining = 0.0
    elif f > 0.0:
        measured = work / f
        whole = measured if est is None else (1.0 - f) * est + f * measured
        remaining = max(0.0, whole - work)
    elif est is not None:
        remaining = max(0.0, est - work)
    else:
        remaining = None
    return {"label": _STATE["label"], "done": done, "total": total, "fraction": f, "elapsed": elapsed,
            "remaining": remaining, "estimate": est, "shown": _shown(), "phase": _STATE["phase"],
            "busy": _STATE["busy"], "phase_elapsed": max(0.0, _clock() - _STATE["phase_t0"])}


def text(state=None):
    """« Reprise : Passes radiales : 42 % fait, environ 3 min restantes » (opération, étape ; texte traduit) ;
    vide hors calcul."""
    from ..i18n import tr

    state = state if state is not None else current()
    if not state:
        return ""
    name = state.get("phase")
    if state.get("busy") and name:
        out = tr("{phase}... ({t} so far)", phase=tr(name), t=duration(state.get("phase_elapsed", 0.0)))
    else:
        out = _done_text(state, name)
    # opération nommée : « Calculer » enchaîne les opérations, chacune repart de 0 %
    return tr("{phase}: {rest}", phase=state["label"], rest=out) if state.get("label") else out


def _done_text(state, name):
    from ..i18n import tr

    pct = int(math.floor(100.0 * state.get("shown", state["fraction"]) + 1e-9))
    if state["remaining"] is None:
        out = tr("{p} % done", p=pct)
    else:
        out = tr("{p} % done, about {t} left", p=pct, t=duration(state["remaining"]))
    return tr("{phase}: {rest}", phase=tr(name), rest=out) if name else out


def duration(seconds):
    """Durée lisible : « 40 s », « 3 min », « 1 h 20 min »."""
    from ..i18n import tr

    if seconds < 60:
        return tr("{n} s", n=int(max(5, round(seconds / 5.0) * 5)))
    minutes = int(round(seconds / 60.0))
    if minutes < 60:
        return tr("{n} min", n=minutes)
    return tr("{h} h {m} min", h=minutes // 60, m=minutes % 60)


def add_listener(fn):
    """``fn(état)`` appelé à chaque changement (dans le fil du calcul)."""
    if fn not in _LISTENERS:
        _LISTENERS.append(fn)


def remove_listener(fn):
    if fn in _LISTENERS:
        _LISTENERS.remove(fn)


def _notify():
    state = current()
    for fn in list(_LISTENERS):
        try:
            fn(state)
        except Exception:
            pass
