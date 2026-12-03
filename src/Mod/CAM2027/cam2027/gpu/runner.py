# SPDX-License-Identifier: LGPL-2.1-or-later
"""Côté Fraiz du calcul GPU (``drop.py``) : un processus à part garde le contexte OpenCL et la pièce d'un appel à
l'autre ; ``rotary_heights`` lui confie les hauteurs de la finition 3D rotative et rend None (calcul CPU actuel)
dès que la carte n'est pas utilisable : interrupteur, pyopencl absent, pas de GPU double précision, auto-test
faux, pilote planté (processus mort), délai dépassé, erreur du noyau. Après un échec, le GPU est coupé pour la
session (pas de boucle d'essais) et la raison est écrite dans le journal.

Activation : ``CAM2027_GPU=1`` / ``0`` impose (tests, essais) ; sinon la préférence « Utiliser la carte graphique »
(``CAM2027/UseGpu`` : ``1`` / ``0`` ; absente = automatique : active seulement si la carte a été reconnue et son
auto-test réussi par la détection ci-dessous). ``CAM2027_GPU_SITE`` : dossier de pyopencl ; sinon celui installé par
``install.py`` (``install.default_site``)."""

import io
import os
import queue
import subprocess
import sys
import threading
import time

ENV_SWITCH = "CAM2027_GPU"
ENV_SITE = "CAM2027_GPU_SITE"
#: secondes sans nouvelle du processus GPU au-delà desquelles il est arrêté (démarrage compris : import de
#: pyopencl, compilation du noyau, grille de la pièce)
STALL_S = 60.0
#: en dessous (facettes × angles), le CPU suffit (démarrage du processus GPU : 2 à 5 s)
MIN_TRIANGLE_ANGLES = 200000

PARAM = "User parameter:BaseApp/Preferences/CAM2027"
PREF_KEY = "UseGpu"

#: détection (sonde dans un processus à part, une fois par dossier de pyopencl) : état idle / checking / ok / none ;
#: ``code`` de l'échec : no_site, no_gpu, failed
_DETECT = {"state": "idle", "site": None, "name": "", "code": "", "text": "", "thread": None}

#: ``sent`` / ``recv`` / ``answers`` : requêtes numérotées au processus GPU, qui répond dans l'ordre ; un calcul
#: lancé pendant l'attente d'un autre (interface rafraîchie, recalcul automatique) attend son tour sans prendre
#: la réponse du premier. ``files`` : numéro des pièces envoyées (jamais réutilisé). Échanges par les tubes du
#: processus (``_send`` / ``_reader``), sans fichier.
_STATE = {"proc": None, "lines": None, "device": None, "disabled": None, "models": {},
          "sent": 0, "recv": 0, "answers": {}, "files": 0}


def _log(text):
    try:
        import FreeCAD

        FreeCAD.Console.PrintLog("CAM2027 GPU: %s\n" % text)
    except Exception:
        pass


def _warn(text):
    try:
        import FreeCAD

        FreeCAD.Console.PrintWarning("CAM2027 GPU: %s\n" % text)
    except Exception:
        pass


def status():
    """``(actif, texte)`` : état du calcul GPU pour la session (journal, essais)."""
    if _STATE["disabled"]:
        return False, _STATE["disabled"]
    return bool(_STATE["device"]), _STATE["device"] or "not started"


def reset():
    """Oublie un échec et arrête le processus GPU (essais)."""
    try:
        _await_prestart()  # démarrage anticipé en cours : fini avant l'arrêt (sinon publié après lui)
    except RuntimeError:
        pass
    _stop()
    _STATE["disabled"] = None
    _STATE["device"] = None


def _stall_s():
    """Délai fini et positif (``CAM2027_GPU_STALL_S`` ; sinon ``STALL_S``) : un processus figé est toujours arrêté."""
    import math

    try:
        v = float(os.environ.get("CAM2027_GPU_STALL_S", STALL_S))
    except ValueError:
        return STALL_S
    return v if math.isfinite(v) and v > 0.0 else STALL_S


def site_dir():
    """Dossier de pyopencl : ``CAM2027_GPU_SITE`` s'il est posé (même vide : rien), sinon celui livré avec Fraiz
    (``<dossier de Fraiz>/gpu/site``, copie autonome), sinon celui installé par ``install.py`` pour l'utilisateur,
    sinon ``""``."""
    if ENV_SITE in os.environ:
        return os.environ[ENV_SITE]
    from . import install

    for site in (install.bundled_site(), install.default_site()):
        if site and install.installed(site):
            return site
    return ""


def preference():
    """Préférence « Utiliser la carte graphique » : True, False, ou None (automatique, pas encore choisie)."""
    try:
        import FreeCAD

        value = FreeCAD.ParamGet(PARAM).GetString(PREF_KEY, "")
    except Exception:
        return None
    return {"1": True, "0": False}.get(value)


def set_preference(on):
    """Enregistre le choix de l'utilisateur (True / False) ; None : retour à l'automatique."""
    import FreeCAD

    FreeCAD.ParamGet(PARAM).SetString(PREF_KEY, "" if on is None else ("1" if on else "0"))


def _probe(site):
    """Sonde (bloquante, dans le fil de ``start_detection``) : ``(ok, nom de la carte ou code, texte)``. Lance le
    processus GPU (``drop.py``, qui fait son auto-test) puis l'arrête : aucun calcul."""
    if not site or not os.path.isdir(os.path.join(site, "pyopencl")):
        return False, "no_site", "pyopencl is not installed (scripts\\install-gpu.ps1)"
    exe = _python()
    if exe is None:
        return False, "failed", "no Python to start the GPU process"
    from ..project import workers

    here = os.path.dirname(os.path.abspath(__file__))
    p = None
    try:
        p = workers.start([exe, "-I", os.path.join(here, "drop.py"), site], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        q = queue.Queue()
        threading.Thread(target=_reader, args=(p.stdout, q), daemon=True).start()
        line = q.get(timeout=_stall_s())
    except Exception as e:  # délai, processus mort
        return False, "failed", "%s: %s" % (type(e).__name__, e)
    finally:
        if p is not None:
            workers.kill_workers([p])
    if line and line.startswith("R "):
        return True, line[2:], ""
    text = line[2:] if line and line.startswith("E ") else "the GPU process stopped"
    return False, ("no_gpu" if "double precision" in text else "failed"), text


def start_detection(force=False):
    """Lance la détection sans bloquer (fil + processus à part) ; ne fait rien si elle est faite ou en cours pour le
    même dossier de pyopencl (résultat gardé en mémoire pour la session). Retourne l'état."""
    site = site_dir()
    d = _DETECT
    if d["state"] in ("checking", "ok", "none") and d["site"] == site and not force:
        return d["state"]
    d.update(state="checking", site=site, name="", code="", text="")

    def run():
        try:
            ok, name_or_code, text = _probe(site)
        except Exception as e:
            ok, name_or_code, text = False, "failed", "%s: %s" % (type(e).__name__, e)
        if d["site"] != site:  # dossier changé entre-temps : résultat périmé
            return
        if ok:
            d.update(state="ok", name=name_or_code)
        else:
            d.update(state="none", code=name_or_code, text=text)

    t = threading.Thread(target=run, name="fraiz-gpu-detect", daemon=True)
    d["thread"] = t
    t.start()
    return "checking"


def detection():
    """Copie du résultat de détection (état idle / checking / ok / none, name, code, text)."""
    return {k: v for k, v in _DETECT.items() if k != "thread"}


def reset_detection():
    _DETECT.update(state="idle", site=None, name="", code="", text="", thread=None)


def status_text():
    """Texte (traduit) de l'état : carte détectée ou raison de l'absence, et réglage de l'utilisateur."""
    from ..i18n import tr

    d = _DETECT
    if d["state"] == "ok":
        card = tr("Graphics card: {name}", name=d["name"])
    elif d["state"] == "checking":
        card = tr("Graphics card: checking...")
    elif d["state"] == "none":
        if d["code"] == "no_site":
            card = tr("Graphics card: not usable, pyopencl is not installed (run scripts/install-gpu.ps1)")
        elif d["code"] == "no_gpu":
            card = tr("Graphics card: not usable, no OpenCL card with double precision")
        else:
            card = tr("Graphics card: not usable ({reason})", reason=d["text"])
    else:
        card = tr("Graphics card: not checked yet")
    pref = preference()
    if pref is None:
        mode = tr("Use of the graphics card: automatic (on only if the card is usable)")
    else:
        mode = tr("Use of the graphics card: on") if pref else tr("Use of the graphics card: off")
    return card + "\n" + mode


def enabled():
    """Le calcul GPU est-il voulu ? Variable d'environnement (``1`` / ``0``) d'abord, puis préférence ; en
    automatique : seulement si la détection a réussi (lancée au besoin, sans attendre : CPU d'ici là)."""
    env = os.environ.get(ENV_SWITCH)
    if env in ("0", "1"):
        return env == "1"
    pref = preference()
    if pref is not None:
        return pref
    start_detection()
    return _DETECT["state"] == "ok"


def cutter_shape(cutter):
    """``(kind, R, params)`` du noyau GPU (``drop.cutter_params``) pour une fraise OpenCamLib ; None : fraise non
    prise en charge (calcul CPU). Boule et plate : rayon lu sur la fraise ; torique et boule-cône : paramètres
    exacts posés par ``rotary.cutter_from_spec`` (``cam2027_shape``), OpenCamLib ne les rend pas."""
    from . import drop

    name = type(cutter).__name__
    if name == "BallCutter":
        return drop.KINDS["ball"], float(cutter.getRadius()), []
    if name == "CylCutter":
        return drop.cutter_params("cyl", float(cutter.getDiameter()))
    spec = getattr(cutter, "cam2027_shape", None)
    if not spec or abs(float(cutter.getDiameter()) - float(spec[2 if spec[0] == "ballcone" else 1])) > 1e-12:
        return None
    if name == "BullCutter" and spec[0] == "drop":
        return drop.cutter_params("bull", float(spec[1]), float(spec[2]))
    if name == "BallConeCutter" and spec[0] == "ballcone":
        return drop.cutter_params("ballcone", float(spec[1]), float(spec[2]), float(spec[3]))
    return None


def wanted(model, jobs, cutter):
    try:
        return _wanted(model, jobs, cutter)
    except Exception as e:  # modèle ou fraise inattendus : CPU, sans couper le GPU pour la session
        _log("not for the GPU (%s: %s): computing on the processor" % (type(e).__name__, e))
        return False


def _wanted(model, jobs, cutter):
    if _STATE["disabled"] or not jobs or not enabled():
        return False
    if any(getattr(model, k, None) is None for k in ("v", "f", "y", "z", "_r_all")):
        return False  # pas un maillage RotaryModel (modèle factice, autre modèle) : CPU
    shape = cutter_shape(cutter)
    if shape is None:  # boule, plate, torique, boule-cône (T11) ; autres fraises : CPU
        return False
    from . import drop

    # torique : sur la carte par défaut depuis le noyau en deux passes (``drop_bull``) ; ``CAM2027_GPU_BULL=0`` la
    # renvoie sur le CPU
    if shape[0] == drop.KINDS["bull"] and os.environ.get("CAM2027_GPU_BULL") == "0":
        return False
    try:
        mini = int(os.environ.get("CAM2027_GPU_MIN", MIN_TRIANGLE_ANGLES))
    except ValueError:
        mini = MIN_TRIANGLE_ANGLES
    return len(model.f) * len(jobs) >= mini


def _python():
    try:
        import FreeCAD

        exe = os.path.join(FreeCAD.getHomePath(), "bin", "python.exe")
        if os.path.isfile(exe):
            return exe
    except Exception:
        pass
    return sys.executable if os.path.basename(sys.executable).lower().startswith("python") else None


class _Data(str):
    """Ligne ``D taille`` du processus GPU ; ``data`` : contenu du résultat (.npy / .npz) lu à sa suite."""

    data = b""


def _reader(stream, q):
    """Sortie binaire du processus GPU : lignes (texte) dans ``q`` ; ``D taille`` suivie du résultat : ``_Data``."""
    try:
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith("D "):
                try:
                    n = int(line[2:])
                except ValueError:
                    n = -1
                if n >= 0:
                    data = stream.read(n)
                    if len(data) < n:  # sortie coupée : processus mort
                        break
                    line = _Data(line)
                    line.data = data
            q.put(line)
    except (OSError, ValueError):
        pass
    q.put(None)  # fin : processus mort


def _writer(stream, q):
    """Envoi des tâches dans l'ordre, sans bloquer l'appelant quand le processus GPU calcule (tube plein)."""
    try:
        while True:
            item = q.get()
            if item is None:
                return
            stream.write(item)
            stream.flush()
    except (OSError, ValueError):  # processus mort : vu par la lecture (fin de sortie)
        pass


def _send(proc, fields):
    """Tâche ``fields`` (tableaux) au processus GPU par son entrée : ``T taille`` puis le .npz."""
    import numpy as np

    buf = io.BytesIO()
    np.savez(buf, **fields)
    data = buf.getvalue()
    if os.environ.get("CAM2027_GPU_TEST_CORRUPT") == str(fields.get("task")):  # essai : message abîmé
        data = b"broken"
    out = getattr(proc, "fraiz_out", None)
    if out is None:
        out = proc.fraiz_out = queue.Queue()
        threading.Thread(target=_writer, args=(proc.stdin, out), name="fraiz-gpu-send", daemon=True).start()
    out.put(b"T %d\n" % len(data) + data)


def _load(line):
    """Résultat d'une ligne ``D`` : tableau (.npy) ou archive (.npz)."""
    import numpy as np

    return np.load(io.BytesIO(line.data))


def _stop():
    p = _STATE["proc"]
    _STATE["proc"] = None
    if p is not None:
        out = getattr(p, "fraiz_out", None)
        if out is not None:
            out.put(None)  # fin du fil d'envoi
        try:
            from ..project import workers

            workers.kill_workers([p])
        except Exception:
            try:
                p.kill()
            except OSError:
                pass


def _next(q, stall, tick=None, done=None):
    """Ligne suivante du processus GPU ; ``RuntimeError`` si rien pendant ``stall`` secondes ou s'il est mort.
    ``done()`` vrai après ``tick`` (réponse déjà lue par un calcul imbriqué) : None."""
    end = time.monotonic() + stall
    while True:
        try:
            line = q.get(timeout=0.05)
        except queue.Empty:
            if tick is not None:
                t = time.monotonic()
                tick()
                end += time.monotonic() - t  # temps rendu à l'interface (calcul imbriqué compris) : pas une attente
                if done is not None and done():
                    return None
            if time.monotonic() > end:
                raise RuntimeError("no answer from the GPU process for %.0f s (driver hang?)" % stall)
            continue
        if line is None:
            code = "?"
            if _STATE["proc"] is not None:
                try:
                    code = _STATE["proc"].wait(2.0)
                except Exception:
                    pass
            raise RuntimeError("the GPU process stopped (exit code %s)" % code)
        return line


def _ensure(tick=None):
    _await_prestart(tick)
    p = _STATE["proc"]
    if p is not None and p.poll() is None:
        return
    site = site_dir()
    exe = _python()
    if exe is None:
        raise RuntimeError("no Python to start the GPU process")
    if site and not os.path.isdir(os.path.join(site, "pyopencl")):
        raise RuntimeError("pyopencl not found in %s" % site)
    from ..project import workers

    here = os.path.dirname(os.path.abspath(__file__))
    p = workers.start([exe, "-I", os.path.join(here, "drop.py"), site], stdin=subprocess.PIPE,
                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    q = queue.Queue()
    threading.Thread(target=_reader, args=(p.stdout, q), daemon=True).start()
    _STATE["proc"], _STATE["lines"] = p, q
    _STATE["models"] = {}
    _STATE["sent"], _STATE["recv"], _STATE["answers"] = 0, 0, {}
    _STATE["starting"] = True  # un calcul relancé pendant ce démarrage (tick) passe sur le CPU
    try:
        line = _next(q, _stall_s(), tick)
    finally:
        _STATE["starting"] = False
    if not line.startswith("R "):
        raise RuntimeError(line[2:] if line.startswith("E ") else line)
    _STATE["device"] = line[2:]
    _log("device %s" % _STATE["device"])


def _model_fields(model):
    """Champs de la pièce pour une tâche : son nom, et ses tableaux (``m_*``) seulement la première fois (le
    processus la garde en mémoire)."""
    import numpy as np

    key = id(model)
    hit = _STATE["models"].get(key)
    if hit is not None and hit[0] is model:
        return {"model": np.array(hit[1])}
    _STATE["files"] += 1
    name = "model%d" % _STATE["files"]
    _STATE["models"] = {key: (model, name)}
    return {"model": np.array(name), "m_v": model.v, "m_f": model.f, "m_y": model.y, "m_z": model.z,
            "m_r_all": np.array(model._r_all())}


def _keep_alive(gui):
    """Interface vivante pendant l'attente du GPU (Fraiz) : elle peut y relancer un calcul (recalcul automatique)."""
    if gui:
        from ..project.operations import keep_gui_alive

        keep_gui_alive()


def rotary_heights(model, jobs, cutter, bodies=None):
    """Hauteurs ``model.heights(theta, xs, cutter, reach, dy, bodies)`` de chaque job par la carte graphique ;
    None : calcul CPU (GPU indisponible ou en échec, coupé pour la session)."""
    if not wanted(model, jobs, cutter):
        return None
    if _STATE.get("starting"):  # relancé par l'interface pendant le démarrage du processus GPU (moins d'une seconde)
        _log("nested call while the GPU process starts: computing on the processor")
        return None
    import numpy as np

    from ..project import progress

    gui = False
    try:
        import FreeCAD

        gui = bool(FreeCAD.GuiUp)
    except Exception:
        pass

    def tick():
        _keep_alive(gui)

    t0 = time.time()
    try:
        _ensure(tick)
        q, proc = _STATE["lines"], _STATE["proc"]
        xs = [np.asarray(j[1], dtype=float) for j in jobs]
        kind, radius, params = cutter_shape(cutter)
        _send(proc, dict(_model_fields(model), R=np.array(radius), kind=np.array(kind),
                         params=np.array(params, dtype=float),
                         bodies=np.array([tuple(map(float, b)) for b in bodies or ()], dtype=float).reshape(-1, 2),
                         thetas=np.array([j[0] for j in jobs], dtype=float),
                         dys=np.array([j[2] if len(j) > 2 else 0.0 for j in jobs], dtype=float),
                         sizes=np.array([len(x) for x in xs], dtype=np.int64),
                         xs=np.concatenate(xs) if xs else np.zeros(0)))
        ticket = _STATE["sent"]
        _STATE["sent"] += 1
        base = progress.current()["done"] if progress.active() else 0
        progress.ensure_work(len(jobs))
        answers = _STATE["answers"]
        while ticket not in answers:
            if _STATE["proc"] is not proc:  # arrêté par un calcul imbriqué (échec, arrêt) pendant l'attente
                raise RuntimeError("the GPU process was stopped during another computation")
            line = _next(q, _stall_s(), tick, lambda: ticket in answers or _STATE["proc"] is not proc)
            if line is None:  # réponse lue par un calcul imbriqué, ou processus arrêté par lui : vu en haut
                continue
            if line.startswith("P "):
                if _STATE["recv"] == ticket:  # avancement de la requête en cours de calcul : la nôtre
                    done, total = (int(v) for v in line.split()[1:3])
                    if total:
                        progress.advance(base + int(len(jobs) * done / total))
                continue
            answers[_STATE["recv"]] = line  # réponse de la plus ancienne requête : la nôtre ou une autre en attente
            _STATE["recv"] += 1
        line = answers.pop(ticket)
        if not line.startswith("D "):
            raise RuntimeError(line[2:] if line.startswith("E ") else line)
        z = _load(line)
        progress.advance(base + len(jobs))
        sizes = np.array([len(x) for x in xs], dtype=np.int64)
        out = np.split(z, np.cumsum(sizes)[:-1])
        _log("%d lines, %d points in %.2f s" % (len(jobs), int(sizes.sum()), time.time() - t0))
        return out
    except Exception as e:  # tout échec du GPU (y compris mémoire, fichier tronqué) : calcul CPU
        _stop()
        _STATE["disabled"] = "%s: %s" % (type(e).__name__, e)
        _warn("disabled for this session, computing on the processor: %s" % _STATE["disabled"])
        return None
    except BaseException:  # « Arrêter le calcul » : le processus GPU est arrêté, l'arrêt remonte
        _stop()
        raise


# -- démarrage anticipé (nuit 7 E) ------------------------------------------------------------------------------


def _prestart_wanted():
    """GPU voulu sans rien lancer ni attendre : variable, préférence, ou détection déjà réussie en automatique."""
    env = os.environ.get(ENV_SWITCH)
    if env in ("0", "1"):
        return env == "1"
    pref = preference()
    if pref is not None:
        return pref
    return _DETECT["state"] == "ok"


def _prestart_auto():
    """Mode automatique (ni variable ni préférence) sans détection faite pour ce dossier de pyopencl : le
    démarrage anticipé la lance d'abord (décision du 03/12)."""
    if os.environ.get(ENV_SWITCH) in ("0", "1") or preference() is not None:
        return False
    return _DETECT["state"] in ("idle", "checking") or _DETECT["site"] != site_dir()


def prestart():
    """Démarre le processus GPU dans un fil (Python, pyopencl, contexte OpenCL, auto-test : ~0,9 s), sans attendre,
    quand le GPU est voulu : le premier calcul le trouve prêt (``_ensure`` attend la fin d'un démarrage en cours au
    lieu d'en lancer un second). En automatique, la détection de la carte passe d'abord (dans ce fil) ; carte non
    reconnue : rien. Un échec coupe le GPU pour la session, comme au premier calcul. True : lancé."""
    p, t = _STATE["proc"], _STATE.get("prestart")
    if (p is not None and p.poll() is None) or (t is not None and t.is_alive()) or _STATE["disabled"]:
        return False
    detect = _prestart_auto()
    if not detect and not _prestart_wanted():
        return False
    site = site_dir()
    exe = _python()
    if exe is None or (site and not os.path.isdir(os.path.join(site, "pyopencl"))):
        return False
    if detect:  # automatique, carte pas encore vue : détection en fond (~1 s), puis démarrage si reconnue
        start_detection()
        detect = _DETECT["thread"]
    else:
        detect = None

    def run():
        from ..project import workers

        if detect is not None:
            detect.join()
            if _DETECT["state"] != "ok":  # carte absente ou inutilisable : calcul CPU, ce n'est pas un échec
                return
        proc = None
        try:
            here = os.path.dirname(os.path.abspath(__file__))
            proc = workers.start([exe, "-I", os.path.join(here, "drop.py"), site], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            q = queue.Queue()
            threading.Thread(target=_reader, args=(proc.stdout, q), daemon=True).start()
            line = _next(q, _stall_s())
            if not line.startswith("R "):
                raise RuntimeError(line[2:] if line.startswith("E ") else line)
        except Exception as e:
            if proc is not None:
                try:
                    workers.kill_workers([proc])
                except Exception:
                    pass
            _STATE["disabled"] = "%s: %s" % (type(e).__name__, e)
            _warn("disabled for this session, computing on the processor: %s" % _STATE["disabled"])
            return
        # publié d'un coup, prêt : personne n'utilise le processus GPU pendant ce fil (``_ensure`` l'attend)
        _STATE["models"] = {}
        _STATE["sent"], _STATE["recv"], _STATE["answers"] = 0, 0, {}
        _STATE["lines"], _STATE["device"], _STATE["proc"] = q, line[2:], proc
        _log("device %s (started in advance)" % _STATE["device"])

    t = threading.Thread(target=run, name="fraiz-gpu-prestart", daemon=True)
    _STATE["prestart"] = t
    t.start()
    return True


def _await_prestart(tick=None):
    """Attend un démarrage anticipé en cours (interface vivante par ``tick`` ; un calcul relancé par elle pendant
    l'attente passe sur le CPU, comme pendant un démarrage normal). ``RuntimeError`` s'il a échoué."""
    t = _STATE.get("prestart")
    if t is None or t is threading.current_thread():
        return
    if t.is_alive():
        _STATE["starting"] = True
        try:
            while t.is_alive():
                t.join(0.05)
                if tick is not None:
                    tick()
        finally:
            _STATE["starting"] = False
    _STATE["prestart"] = None
    if _STATE["disabled"]:
        raise RuntimeError(_STATE["disabled"])
#: contrôle matière 4 axes : en dessous (couples position-cellule candidats d'une tranche), le CPU suffit
#: (``CAM2027_GPU_CELLS_MIN``)
MIN_CELL_CANDIDATES = 200000


def cells_wanted(win):
    """Le contrôle matière 4 axes de la tranche ``win`` (``RadialStock._windows``) passe-t-il par la carte
    graphique ? (interrupteur, pas d'échec dans la session, assez de couples, constantes du noyau)."""
    if _STATE["disabled"] or _STATE.get("starting") or not enabled():
        return False
    try:
        mini = int(os.environ.get("CAM2027_GPU_CELLS_MIN", MIN_CELL_CANDIDATES))
    except ValueError:
        mini = MIN_CELL_CANDIDATES
    tot = int(win[8].sum())
    if not tot or tot < mini:
        return False
    from ..project import sim_rotary

    return (sim_rotary.SAMPLES, sim_rotary.BISECT, sim_rotary.PEAK) == (8, 14, 30)  # constantes du noyau


def _gpu_failed(e):
    _stop()
    _STATE["disabled"] = "%s: %s" % (type(e).__name__, e)
    _warn("disabled for this session, computing on the processor: %s" % _STATE["disabled"])


def _gui_tick():
    gui = False
    try:
        import FreeCAD

        gui = bool(FreeCAD.GuiUp)
    except Exception:
        pass
    return lambda: _keep_alive(gui)


def cells_submit(stock, win, a, b, profile):
    """Envoie au processus GPU les positions ``a..b`` de la tranche ``win`` contre la surface ``r`` du moment
    (``rotary_cells.pack``), sans attendre : la carte calcule pendant que le CPU applique la vague d'avant.
    Ticket pour ``cells_fetch`` ; None : calcul CPU (fraise non prise en charge, échec : coupé pour la session)."""
    import numpy as np

    from ..project import sim_rotary
    from . import rotary_cells as rc

    if _STATE["disabled"]:
        return None
    try:
        data = rc.pack(stock, win, a, b, profile, sim_rotary.SAMPLES)
    except Exception as e:
        _gpu_failed(e)
        return None
    if data is None:
        return None if rc.profile_params(profile) is None else {"empty": True, "a": a}
    tick = _gui_tick()
    try:
        _ensure(tick)
        proc = _STATE["proc"]
        _send(proc, data)  # ``CAM2027_GPU_TEST_CORRUPT=cells`` : message abîmé (essai du repli)
        ticket = _STATE["sent"]
        _STATE["sent"] += 1
        return {"ticket": ticket, "proc": proc, "a": a, "t0": time.time()}
    except Exception as e:
        _gpu_failed(e)
        return None
    except BaseException:  # « Arrêter le calcul »
        _stop()
        raise


def cells_fetch(handle):
    """Réponse d'un ``cells_submit`` : dictionnaire ``pe`` (indice dans la tranche), ``cell``, ``sb``, ``smin``,
    ``key`` (sur-ensemble trié, voir ``RadialStock._gpu_wave``) ; None : calcul CPU (échec : coupé pour la
    session)."""
    import numpy as np

    if handle is None:
        return None
    if handle.get("empty"):
        z = np.zeros(0)
        return {"pe": np.zeros(0, dtype=np.int64), "cell": np.zeros(0, dtype=np.int64), "sb": z, "smin": z,
                "key": z}
    tick = _gui_tick()
    ticket, proc = handle["ticket"], handle["proc"]
    try:
        q = _STATE["lines"]
        answers = _STATE["answers"]
        while ticket not in answers:
            if _STATE["proc"] is not proc:
                raise RuntimeError("the GPU process was stopped during another computation")
            line = _next(q, _stall_s(), tick, lambda: ticket in answers or _STATE["proc"] is not proc)
            if line is None or line.startswith("P "):
                continue
            answers[_STATE["recv"]] = line
            _STATE["recv"] += 1
        line = answers.pop(ticket)
        if not line.startswith("D "):
            raise RuntimeError(line[2:] if line.startswith("E ") else line)
        with _load(line) as z:
            out = {k: z[k] for k in ("pe", "cell", "sb", "smin", "key")}
        out["pe"] = out["pe"] + handle["a"]
        return out
    except Exception as e:  # tout échec du GPU : calcul CPU (même résultat)
        _gpu_failed(e)
        return None
    except BaseException:  # « Arrêter le calcul »
        _stop()
        raise




# -- contrôle matière 3 axes (carte de hauteur, ``heightmap.py``) ----------------------------------------------------

#: en dessous (paires segment-cellule, ou cellules × forme de fraise), le CPU suffit : une requête au processus GPU
#: coûte quelques dizaines de ms (fichiers d'échange), son démarrage 2 à 5 s
ZMAP_MIN_WORK = 3000000


def heightmap_wanted(work):
    """Calcul de carte de hauteur de ``work`` unités confié au GPU ? Même interrupteur et même préférence que la
    finition rotative ; seuil ``CAM2027_GPU_ZMAP_MIN`` (sinon ``ZMAP_MIN_WORK``)."""
    if _STATE["disabled"] or not enabled():
        return False
    p = _STATE["proc"]
    if p is not None and p.poll() is None and "CAM2027_GPU_ZMAP_MIN" not in os.environ:
        return True  # processus déjà démarré : même un petit calcul y gagne (03/12 : 1 mm ×1,2, 0,5 mm ×1,7)
    try:
        mini = float(os.environ.get("CAM2027_GPU_ZMAP_MIN", ZMAP_MIN_WORK))
    except ValueError:
        mini = ZMAP_MIN_WORK
    return work >= mini


def heightmap_task(fields):
    """Tâche ``fields`` (``task`` : ``zsweep`` / ``zclose``, voir ``heightmap.py``) au processus GPU : tableau
    résultat, ou None (calcul CPU ; GPU en échec, coupé pour la session comme ``rotary_heights``)."""
    if _STATE.get("starting"):
        _log("nested call while the GPU process starts: computing on the processor")
        return None
    import numpy as np

    gui = False
    try:
        import FreeCAD

        gui = bool(FreeCAD.GuiUp)
    except Exception:
        pass

    def tick():
        _keep_alive(gui)

    t0 = time.time()
    try:
        _ensure(tick)
        q, proc = _STATE["lines"], _STATE["proc"]
        _send(proc, fields)
        ticket = _STATE["sent"]
        _STATE["sent"] += 1
        answers = _STATE["answers"]
        while ticket not in answers:
            if _STATE["proc"] is not proc:  # arrêté par un calcul imbriqué pendant l'attente
                raise RuntimeError("the GPU process was stopped during another computation")
            line = _next(q, _stall_s(), tick, lambda: ticket in answers or _STATE["proc"] is not proc)
            if line is None or line.startswith("P "):
                continue
            answers[_STATE["recv"]] = line  # réponse de la plus ancienne requête : la nôtre ou une autre
            _STATE["recv"] += 1
        line = answers.pop(ticket)
        if not line.startswith("D "):
            raise RuntimeError(line[2:] if line.startswith("E ") else line)
        out = _load(line)
        _STATE["zmap_tasks"] = _STATE.get("zmap_tasks", 0) + 1
        _log("%s in %.3f s" % (fields.get("task"), time.time() - t0))
        return out
    except Exception as e:  # tout échec du GPU : calcul CPU, GPU coupé pour la session
        _stop()
        _STATE["disabled"] = "%s: %s" % (type(e).__name__, e)
        _warn("disabled for this session, computing on the processor: %s" % _STATE["disabled"])
        return None
    except BaseException:  # « Arrêter le calcul » : le processus GPU est arrêté, l'arrêt remonte
        _stop()
        raise
