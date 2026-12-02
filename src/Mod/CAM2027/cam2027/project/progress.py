# SPDX-License-Identifier: LGPL-2.1-or-later
"""Avancement réel d'un long calcul de parcours (4 axes, finition 3D rotative) et temps restant estimé.

Le calcul compte son travail en unités (un angle calculé par OpenCamLib dans un processus de calcul ou en
série) : ``begin`` (total prévu, estimation d'avant le lancement), ``advance`` (unités faites), ``add_work``
(travail de plus découvert en route : subdivisions, passes inclinées), ``end``. L'interface lit ``current()``
(ou s'abonne par ``add_listener``) et affiche ``text(état)`` ; ce module n'affiche rien lui-même et ne rend pas la
main à l'interface (``operations.keep_gui_alive`` le fait).

Temps restant : durée totale = (1 - f) x estimation + f x durée mesurée (temps passé / f), ``f`` la part faite ;
l'estimation d'avant le lancement compte seule au début, la vitesse mesurée seule à la fin.
"""

import time

_clock = time.monotonic
_STATE = {}
_LISTENERS = []


def begin(label, total, estimate=None):
    """Nouveau calcul ``label`` de ``total`` unités, ``estimate`` secondes prévues (None : inconnue)."""
    _STATE.clear()
    _STATE.update(label=label, done=0, total=max(0, int(total)), estimate=estimate, t0=_clock())
    _notify()


def active():
    return bool(_STATE)


def advance(done):
    """``done`` unités faites en tout (jamais en arrière) ; le total suit s'il est dépassé."""
    if not _STATE:
        return
    done = max(int(done), _STATE["done"])
    if done == _STATE["done"]:
        return
    _STATE["done"] = done
    _STATE["total"] = max(_STATE["total"], done)
    _notify()


def step(n=1):
    """``n`` unités de plus faites."""
    if _STATE:
        advance(_STATE["done"] + n)


def add_work(n):
    """``n`` unités de plus à faire que prévu."""
    if _STATE and n > 0:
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


def end():
    _STATE.clear()


def current():
    """État ``{label, done, total, fraction, elapsed, remaining, estimate}`` (secondes ; ``remaining`` None si
    inconnu) ; None hors calcul."""
    if not _STATE:
        return None
    done, total, est = _STATE["done"], _STATE["total"], _STATE["estimate"]
    elapsed = max(0.0, _clock() - _STATE["t0"])
    f = min(1.0, done / float(total)) if total else 0.0
    if f >= 1.0:
        remaining = 0.0
    elif f > 0.0:
        measured = elapsed / f
        whole = measured if est is None else (1.0 - f) * est + f * measured
        remaining = max(0.0, whole - elapsed)
    elif est is not None:
        remaining = max(0.0, est - elapsed)
    else:
        remaining = None
    return {"label": _STATE["label"], "done": done, "total": total, "fraction": f, "elapsed": elapsed,
            "remaining": remaining, "estimate": est}


def text(state=None):
    """« 42 % — environ 3 min restantes » (texte traduit) ; vide hors calcul."""
    from ..i18n import tr

    state = state if state is not None else current()
    if not state:
        return ""
    pct = int(round(100.0 * state["fraction"]))
    if state["remaining"] is None:
        return tr("{p} % done", p=pct)
    return tr("{p} % done, about {t} left", p=pct, t=duration(state["remaining"]))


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
